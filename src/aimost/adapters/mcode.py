"""PROTOTYPE of the ``mcode`` adapter (MiniMax Code): ``mcode exec --session <id> <prompt>``, fire-and-forget.

Modelled on the ``codex`` adapter: mcode's hook input and output are the same shape (``turn_id``, ``session_id``,
``additionalContext``, ``decision: block`` all verified live on 0.8.8, 16.12), so the codex flow of ``hooks`` serves it
with ``--harness mcode``. The session map is the adapter's own, written by the session's first hook."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from .. import oslock, paths

NAME = "mcode"
MODEL_FLAG = "--model"
LIFECYCLE = ("compact", "wake-up", "self-compact")

LABEL_ORIGIN = {"owner": "owner", "chat": "owner_chat", "peer": "peer"}


def _tool_path(key: str):
    def fn(tool_input: object, cwd: Optional[str]) -> Optional[List[str]]:
        p = tool_input.get(key) if isinstance(tool_input, dict) else None
        if not isinstance(p, str) or not p:
            return None
        return [os.path.join(cwd, p) if cwd and not os.path.isabs(p) else p]
    return fn


# Recorded on 0.8.8: ``write`` carries ``path``, ``edit`` carries ``file_path``; ``run_code`` (programmatic tool calling)
# runs code that can do anything, so its paths cannot be read — the guard refuses it in a peer's turn.
WRITE_TOOLS = {"bash": "shell", "write": _tool_path("path"), "edit": _tool_path("file_path"), "run_code": lambda ti, cwd: None}
READ_TOOLS = ("read", "glob", "grep")


def roles_file() -> Path:
    return paths.config_dir() / "mcode-roles.json"


def _registry_dirs() -> dict:
    """directory → role, from the wake registry: an mcode entry launched with ``--cwd <dir>`` owns that directory."""
    from .. import wake_registry
    out = {}
    for role, e in wake_registry.load(paths.wake_list()).entries.items():
        args = [str(a) for a in (e.get("args") or [])]
        if e.get("adapter") == NAME and "--cwd" in args[:-1]:
            out[args[args.index("--cwd") + 1]] = role
    return out


def role_of(hook_input: dict) -> Optional[str]:
    """mcode runs a hook with a scrubbed environment (probe 16.12: no ``AIMOST_*`` variable reaches it), so the role
    is found by the session's directory: the wake registry's ``--cwd`` of an mcode entry, then the optional hand-kept
    ``<config>/mcode-roles.json`` (directory → role). ``AIMOST_ROLE`` still wins where a future version passes it."""
    if os.environ.get("AIMOST_ROLE"):
        return os.environ["AIMOST_ROLE"]
    try:
        cwd = os.path.realpath(str(hook_input.get("cwd") or ""))
        m = dict(_registry_dirs())
        try:
            m.update(json.loads(roles_file().read_text(encoding="utf-8")))
        except (OSError, ValueError):
            pass
        return next((str(r) for d, r in m.items() if os.path.realpath(os.path.expanduser(d)) == cwd), None)
    except (OSError, ValueError, AttributeError, TypeError):
        return None


def turn_origin(hook_input: dict, since: float) -> str:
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
    return "", reason + "\n", 2   # exit 2 denies a PreToolUse and the model sees stderr (verified live)


def mcode_bin() -> str:
    return os.environ.get("AIMOST_MCODE_BIN") or "mcode"


def map_file() -> Path:
    return paths.state_dir() / "adapters" / "mcode-sessions.json"


def _read() -> Dict[str, str]:
    try:
        d = json.loads(map_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}


@contextmanager
def _locked() -> Iterator[None]:
    d = paths.private_dir(map_file().parent)
    with open(d / "mcode-sessions.lock", "a") as lf:
        oslock.flock(lf, oslock.LOCK_EX)
        yield


def note_session(role: str, session_id: str) -> None:
    """The first session that names a role to the bridge keeps the entry. Never raises."""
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
    return (f"`mcode` in its directory with `AIMOST_ROLE={name}` set so its hook names the role, and "
            f"`aimost wake add {name} --adapter mcode --args --cwd --args <dir>`")


def _pinned_dir(args: List[str]) -> Optional[str]:
    for i, a in enumerate(args):
        if a in ("--cwd", "-C") and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--cwd="):
            return a[6:]
    return None


def wake(name: str, *, model: Optional[str], args: List[str], flags: dict, unread: int) -> Optional[Tuple[List[str], str]]:
    sid = find(name)
    d = _pinned_dir([str(x) for x in args])
    if not sid or not d:
        return None
    binary = mcode_bin()
    if shutil.which(binary) is None:
        raise RuntimeError(f"the mcode binary {binary!r} is not on PATH")
    from .. import dispatch
    argv = [binary, "exec"] + [str(x) for x in args]
    if model:
        argv += [MODEL_FLAG, model]
    rec = shutil.which("mcode-usage")
    if rec:   # the turn's usage goes to the journal of ``mcode-usage``; the run's output passes through
        argv += ["--output-format", "stream-json"]
    argv += ["--session", sid, dispatch.wake_prompt(name, unread)]
    if rec:
        used = next((str(args[i + 1]) for i, a in enumerate(args) if a == "--model" and i + 1 < len(args)), model or "")
        argv = ["/bin/sh", "-c", 'role=$1; model=$2; rec=$3; shift 3; "$@" | "$rec" record "$role" "$model" >/dev/null',
                "aimost-mcode-wake", name, used, rec] + argv
    return argv, os.path.expanduser(d)


# ── a live TUI in a tmux window named like the role: liveness and the nudge ─────────────────────────────────────────────
def tmux_session() -> str:
    return os.environ.get("AIMOST_MCODE_TMUX_SESSION") or "agents"


def _tmux(*args: str) -> Optional[str]:
    try:
        r = subprocess.run(["tmux", *args], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout if r.returncode == 0 else None


def _pane(name: str) -> Optional[str]:
    """The pane id of the tmux window named like the role, in the session ``tmux_session()``; None where there is none."""
    out = _tmux("list-windows", "-t", tmux_session() + ":", "-F", "#{window_name}\t#{pane_id}")
    for line in (out or "").splitlines():
        w, _, pane = line.partition("\t")
        if w == name and pane:
            return pane
    return None


BUSY_RE = re.compile(r"Esc stop|(Running|Loading|Thinking)\s+\d+s")
PROMPT_RE = re.compile(r"Ask Mcode to do anything|^\s*›", re.M)


def live(name: str) -> Optional[str]:
    """``none`` (no window), ``busy`` (a turn runs: its footer offers ``Esc stop``), ``idle`` (the input line is free)."""
    pane = _pane(name)
    if not pane:
        return "none"
    text = _tmux("capture-pane", "-p", "-t", pane)
    if text is None:
        return None
    if BUSY_RE.search(text):
        return "busy"
    return "idle" if PROMPT_RE.search(text) else None


def nudge(name: str, text: str, *, fallback: bool = False):
    """Type the line into the role's window as the person would: the TUI runs it as a turn and its own hooks hand the inbox."""
    pane = _pane(name)
    if not pane:
        return "target", f"no tmux window named {name} in the session {tmux_session()}"
    if _tmux("send-keys", "-t", pane, "-l", " ".join(str(text).split())) is None or _tmux("send-keys", "-t", pane, "Enter") is None:
        return "fault", "tmux send-keys failed"
    return "ok"
