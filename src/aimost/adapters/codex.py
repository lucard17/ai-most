"""The bundled ``codex`` adapter: a closed session is resumed with ``codex exec resume <session> <prompt>``, a live
idle one is nudged through ``codex queue``.

The role resolves to a session only through the adapter's own map under the bridge's state directory
(``adapters/codex-sessions.json``), never through what Codex recorded last (``--last`` is a stranger's session). The map
has two writers: a session joins it when it first speaks to the bridge through its hook, which names the session and the
role (``note_session``, called by the hook); a resume this adapter launches keeps the entry it resolved through.
A codex session is recorded in the directory it started in, so the entry pins it in ``args`` (``-C <dir>``); with none
pinned the role has no session of its name.

Liveness comes from Codex's own thread writer lock (``$CODEX_HOME/thread-writer-locks/<session>.lock``): held while an
open terminal, the desktop app, its ``codex app-server`` daemon or a running ``codex exec resume`` writes the session,
free or gone otherwise. While it is held, the tail of the session's rollout (``$CODEX_HOME/sessions/…/rollout-*``)
says whether a turn runs: ``task_started`` — ``busy``, ``task_complete`` or ``turn_aborted`` — ``idle``. A live idle
session is nudged by queueing the wake prompt into the session (``codex queue --thread <id> --message <text>``): the
open session, or the daemon still holding it, runs it as the next turn, and the session's own hooks hand the inbox.
A wake launch is declared ``WAKE_DETACHED``: the dispatcher starts it detached and judges it by the inbox cursor, as
before.

The guards' facts: ``Bash`` and ``apply_patch`` write (a patch's paths read from its headers), and the turn source is the
*turn label* ``<marks>/<role>.turn`` = ``{"turn_id", "source"}`` that the bridge's own ``UserPromptSubmit`` hook writes
(``hooks.inbox_hook``); a label of another turn, or none, answers ``unknown`` and leaves the guards on the marks.
A resume Codex refuses because another process holds the session ("active writer": an open terminal or the desktop app
keeps it through ``codex app-server``) is a live session, not a failed wake: the launch keeps Codex's stderr in
``adapters/codex-wake/<role>.err``, and ``held`` reads it for the dispatcher."""

from __future__ import annotations

from .. import oslock
import glob
import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from .. import paths

NAME = "codex"
MODEL_FLAG = "-m"
# The harness's provider and credential variables (names and prefixes): the dispatcher does not pass them on to a launch,
# and the start-up line names those the dispatcher's own environment carries. ``OPENAI_`` covers the OpenAI provider's
# key and endpoint (``OPENAI_API_KEY``, ``OPENAI_BASE_URL``); ``LLM_API_KEY`` is the ``env_key`` of the model provider
# the integration stand's ``config.toml`` names (and of a like OpenAI-compatible provider).
PROVIDER_ENV = ("OPENAI_", "LLM_API_KEY")
# The launch is `codex exec resume`, a whole turn: the dispatcher starts it detached and judges the inbox cursor.
WAKE_DETACHED = True
# ``compact`` is the harness's; ``wake-up`` and ``self-compact`` are the plugin's, typed into any pane.
LIFECYCLE = ("compact", "wake-up", "self-compact")

PATCH_HEADERS = ("*** Add File:", "*** Update File:", "*** Delete File:", "*** Move to:")


def patch_paths(tool_input: object, cwd: Optional[str]) -> Optional[List[str]]:
    """The paths an ``apply_patch`` call writes: every ``Add``, ``Update``, ``Delete`` and ``Move to`` header of the patch
    text in ``tool_input["command"]`` (where the stand recorded it, 08.12), resolved against ``cwd`` (a relative one stays
    relative without it, which the guard refuses). None when there is no patch text or no header with a path."""
    text = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(text, str):
        return None
    got: List[str] = []
    for line in text.splitlines():
        for h in PATCH_HEADERS:
            if line.startswith(h):
                p = line[len(h):].strip()
                if not p:
                    return None
                got.append(os.path.join(cwd, p) if cwd and not os.path.isabs(p) else p)
    return got or None


# The facts the authority guards read (a hook reads them from this module without calling a discovered adapter).
WRITE_TOOLS = {"Bash": "shell", "apply_patch": patch_paths}
# No Codex tool has been recorded as never writing (the probe saw ``Bash`` and ``apply_patch``): any other tool is
# refused in a peer turn until the owner names it in ``<config>/peer-tools``.
READ_TOOLS = ()

# a turn label's source → the answer of ``turn_origin``; ``wake`` is not yet known, so it is ``unknown``; ``listed`` — a
# text a tool typed and listed started the turn, not the owner's word
LABEL_ORIGIN = {"owner": "owner", "chat": "owner_chat", "peer": "peer", "listed": "system"}


def role_of(hook_input: dict) -> Optional[str]:
    """``AIMOST_ROLE``: the variable its hook already uses to name the role to the bridge."""
    return os.environ.get("AIMOST_ROLE") or None


def turn_origin(hook_input: dict, since: float) -> str:
    """From the turn label the bridge's own prompt hook wrote: the answer of the label whose ``turn_id`` is the input's;
    ``unknown`` for a ``wake`` label, no label, a label of another turn and anything that cannot be read."""
    try:
        role, tid = role_of(hook_input), hook_input.get("turn_id")
        if not role or not isinstance(tid, str) or not tid or "/" in role:
            return "unknown"
        d = json.loads((paths.marks_dir() / f"{role}.turn").read_text(encoding="utf-8"))
        if not isinstance(d, dict) or d.get("turn_id") != tid:
            return "unknown"
        return LABEL_ORIGIN.get(d.get("source"), "unknown")   # type: ignore[arg-type]
    except Exception:
        return "unknown"


def refuse(reason: str) -> Tuple[str, str, int]:
    """Exit code 2 with the reason on stderr."""
    return "", reason + "\n", 2


_dropped_logged = False


def codex_bin() -> str:
    return os.environ.get("AIMOST_CODEX_BIN") or "codex"


def map_file() -> Path:
    return paths.state_dir() / "adapters" / "codex-sessions.json"


def _read() -> Dict[str, str]:
    try:
        d = json.loads(map_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}


@contextmanager
def _locked() -> Iterator[None]:
    d = paths.private_dir(map_file().parent)
    with open(d / "codex-sessions.lock", "a") as lf:
        oslock.flock(lf, oslock.LOCK_EX)
        yield


def note_session(role: str, session_id: str) -> None:
    """A codex session names its role to the bridge through its hook: it joins the map (the first to speak keeps the
    entry — a second session naming the same role does not take the role over). Never raises: the hook must not fail."""
    if not role or not session_id:
        return
    try:
        if role in _read():
            return
        with _locked():
            m = _read()
            if role in m:
                return
            m[role] = session_id
            f = map_file()
            tmp = f.with_name(f.name + ".tmp")
            tmp.write_text(json.dumps(m, sort_keys=True), encoding="utf-8")
            tmp.replace(f)
    except OSError:
        pass


def find(name: str) -> Optional[str]:
    return _read().get(name)


def hint(name: str) -> str:
    return (f"`codex` in its directory with `AIMOST_ROLE={name}` set so its hook names the role (it then joins the map "
            f"this adapter resumes by), and `aimost wake add {name} --adapter codex --args -C --args <dir> --relaunch on`")


def _pinned_dir(args: List[str]) -> Optional[str]:
    for i, a in enumerate(args):
        if a in ("-C", "--cd") and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--cd="):
            return a[5:]
    return None


def _log(msg: str) -> None:
    from .. import dispatch
    dispatch.log(msg)


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path(os.path.expanduser("~")) / ".codex")


def _writer_held(sid: str) -> Optional[bool]:
    """True while Codex's thread writer lock of the session is held by another process (an open terminal or desktop
    app, its app-server daemon, or a running ``codex exec resume``); False when the lock file is absent or free; None
    when the probe cannot tell (the file cannot be read, or the flock fails for another reason). The file is opened
    read-only (on Windows the byte lock needs a writable descriptor) and is never created here."""
    p = codex_home() / "thread-writer-locks" / f"{sid}.lock"
    try:
        f = open(p, "rb" if os.name != "nt" else "r+b")
    except FileNotFoundError:
        return False
    except OSError:
        return None
    try:
        try:
            oslock.flock(f, oslock.LOCK_SH | oslock.LOCK_NB)
        except BlockingIOError:
            return True
        except OSError:
            return None
        try:
            oslock.flock(f, oslock.LOCK_UN)
        except OSError:
            pass
        return False
    finally:
        f.close()


TAIL = 64 * 1024
TAIL_CAP = 1024 * 1024


def _rollout_file(sid: str) -> Optional[str]:
    root = glob.escape(str(codex_home() / "sessions"))
    hits = glob.glob(os.path.join(root, "*", "*", "*", f"rollout-*{glob.escape(sid)}.jsonl"))
    if not hits:
        hits = glob.glob(os.path.join(root, "**", f"rollout-*{glob.escape(sid)}.jsonl"), recursive=True)
    best: Optional[str] = None
    best_t = -1.0
    for h in hits:
        try:
            t = os.path.getmtime(h)
        except OSError:
            continue               # gone between the glob and the stat
        if t > best_t:
            best, best_t = h, t
    return best


def _tail_lines(path: str) -> List[str]:
    with open(path, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
        n = TAIL
        while True:
            f.seek(max(0, size - n))
            data = f.read(n)
            lines = data.decode("utf-8", "replace").splitlines()
            if size <= n or n >= TAIL_CAP or len(lines) > 1:
                break
            n *= 2
        return lines


def _rollout_state(sid: str) -> Optional[str]:
    """``busy`` while the last task event of the session's rollout is ``task_started``; ``idle`` after ``task_complete``
    or ``turn_aborted``; None when there is no rollout, it is unreadable or holds no task event."""
    try:
        p = _rollout_file(sid)
        if not p:
            return None
        lines = _tail_lines(p)
    except OSError:
        return None
    for ln in reversed(lines):
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        if not isinstance(d, dict) or d.get("type") != "event_msg":
            continue
        payload = d.get("payload") if isinstance(d.get("payload"), dict) else {}
        kind = payload.get("type")
        if kind == "task_started":
            return "busy"
        if kind in ("task_complete", "turn_aborted"):
            return "idle"
    return None


def live(name: str) -> Optional[str]:
    """``none`` when no process holds the role's session (the writer lock is free or gone); ``busy`` or ``idle`` from
    the rollout tail while one does; None when the lock cannot be probed or, being held, the rollout cannot tell."""
    sid = find(name)
    if not sid:
        return "none"
    held = _writer_held(sid)
    if held is None:
        return None
    if not held:
        return "none"
    return _rollout_state(sid)


NEW_IN_RE = re.compile(r": (\d+) new in inbox")
QUEUE_TIMEOUT_S = 20


def nudge(name: str, text: str, *, fallback: bool = False):
    """Queue the wake prompt into the role's session (``codex queue``): an open session, or the daemon still holding
    it, runs it as the next turn. ``ok`` when queued, ``target`` when there is no session to queue into, ``fault``
    when ``codex queue`` fails for another reason. ``fallback=True`` (the dispatcher's second ask after a ``fault``)
    runs nothing and answers ``fault``: the queue is the only way."""
    if fallback:
        return "fault", "codex queue is the only way"
    sid = find(name)
    if not sid:
        return "target", "no session in the adapter map for this role"
    binary = codex_bin()
    if shutil.which(binary) is None:
        return "fault", f"the codex binary {binary!r} is not on PATH"
    message = text
    m = NEW_IN_RE.search(text)
    if m:
        from .. import dispatch
        message = dispatch.wake_prompt(name, int(m.group(1)))
    try:
        r = subprocess.run([binary, "queue", "--thread", sid, "--message", message],
                           capture_output=True, text=True, encoding="utf-8", errors="replace",
                           stdin=subprocess.DEVNULL, timeout=QUEUE_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        return "fault", f"codex queue: {type(e).__name__}: {e}"
    if r.returncode == 0:
        return "ok"
    line = " ".join((r.stderr or r.stdout or "").split())[:200] or f"codex queue exited {r.returncode}"
    if "no rollout found" in line or "invalid thread" in line:
        return "target", line
    return "fault", line


def wake(name: str, *, model: Optional[str], args: List[str], flags: dict, unread: int) -> Optional[Tuple[List[str], str]]:
    global _dropped_logged
    sid = find(name)
    d = _pinned_dir([str(x) for x in args])
    if not sid or not d:
        return None   # never the harness's most recent session; no pinned directory = a guess, reported as no session
    binary = codex_bin()
    if shutil.which(binary) is None:   # the one synchronous failure a detached launch can report
        raise RuntimeError(f"the codex binary {binary!r} is not on PATH")
    if (flags.get("args") or flags.get("settings")) and not _dropped_logged:
        _dropped_logged = True
        _log("codex adapter: the owner's session flags (AIMOST_WAKE_ARGS, --settings) are Claude's and are not applied")
    from .. import dispatch
    argv = [binary, "exec"] + [str(x) for x in args]
    if model:
        argv += [MODEL_FLAG, model]
    argv += ["resume", sid, dispatch.wake_prompt(name, unread)]
    err = _err_file(name)
    try:
        paths.private_dir(err.parent)
        err.unlink(missing_ok=True)   # a note of an earlier launch never speaks for this one
    except OSError:
        return argv, os.path.expanduser(d)
    return ["/bin/sh", "-c", _KEEP_STDERR, "aimost-codex-wake", str(err)] + argv, os.path.expanduser(d)


# Runs the resume with its stderr kept in a file (then passed on), so ``held`` can tell a session another process holds.
_KEEP_STDERR = 'f=$1; shift; "$@" 2>"$f"; rc=$?; cat "$f" >&2; exit $rc'
HELD_TEXT = "active writer"


def _err_file(name: str) -> Path:
    return paths.state_dir() / "adapters" / "codex-wake" / f"{name}.err"


def held(name: str) -> Optional[str]:
    """The session the role's last resume found held by another process (Codex refused it with "active writer": an open
    terminal or the desktop app keeps it), or None. Read once: the note is removed."""
    f = _err_file(name)
    try:
        text = f.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    if HELD_TEXT not in text:
        return None
    try:
        f.unlink()
    except OSError:
        pass
    return find(name) or "its session"
