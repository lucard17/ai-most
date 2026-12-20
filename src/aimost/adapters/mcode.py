"""The ``mcode`` adapter (MiniMax Code): a closed role is woken by the detached ACP worker ``aimost mcode-acp run``,
and a live window by a nudge.

Modelled on the ``codex`` adapter: mcode's hook input and output are the same shape (``turn_id``, ``session_id``,
``additionalContext``, ``decision: block``), so the codex flow of ``hooks`` serves it with ``--harness mcode``. A hook
runs with a scrubbed environment, so the role comes from the session's directory (``role_of``). The session map is the
adapter's own, written by the session's first hook (delivery spec: "``mcode`` is a bundled adapter in the Codex family",
"A closed ``mcode`` role is woken over the agent-client protocol")."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple

from .. import oslock, paths

NAME = "mcode"
MODEL_FLAG = "--model"
# The harness's provider and credential variables (names and prefixes): the dispatcher does not pass them on to a launch,
# and the start-up line names those the dispatcher's own environment carries. ``MINIMAX_`` covers the MiniMax plan's
# subscription key (``MINIMAX_SUB_KEY``, kept in ``~/.config/minimax/key.env``) and the provider's other variables.
PROVIDER_ENV = ("MINIMAX_",)
WAKE_DETACHED = True   # the wake is the ACP worker (a turn can outlast a synchronous launch); `live` still answers
LIFECYCLE = ("compact", "wake-up", "self-compact")

LABEL_ORIGIN = {"owner": "owner", "chat": "owner_chat", "peer": "peer"}


def _tool_path(key: str):
    def fn(tool_input: object, cwd: Optional[str]) -> Optional[List[str]]:
        p = tool_input.get(key) if isinstance(tool_input, dict) else None
        if not isinstance(p, str) or not p:
            return None
        return [os.path.join(cwd, p) if cwd and not os.path.isabs(p) else p]
    return fn


# ``write`` carries ``path``, ``edit`` carries ``file_path``; ``run_code`` (programmatic tool calling) runs code that can
# do anything, so its paths cannot be read — the guard refuses it in a peer's turn. The tool names are lower case.
WRITE_TOOLS = {"bash": "shell", "write": _tool_path("path"), "edit": _tool_path("file_path"), "run_code": lambda ti, cwd: None}
READ_TOOLS = ("read", "glob", "grep")
CODE_TOOLS = {"run_code": "code"}   # a batch script: the confirm guard reads its text like a command


def roles_file() -> Path:
    return paths.config_dir() / "mcode-roles.json"


def registry_roles() -> dict:
    """role → its launch args, for each entry of the wake registry that runs on mcode: its own ``adapter``, or the
    installation's ``AIMOST_DEFAULT_ADAPTER`` where it names none (the dispatcher's rule)."""
    from .. import wake_registry
    default = (os.environ.get("AIMOST_DEFAULT_ADAPTER") or "").strip() or "claude"
    r = wake_registry.load(paths.wake_list(), {"adapter": default, "relaunch": "warn"})
    return {role: [str(a) for a in (e.get("args") or [])] for role, e in r.entries.items() if e.get("adapter") == NAME}


def _registry_dirs() -> dict:
    """directory → role, from the wake registry: an mcode entry launched with ``--cwd <dir>`` owns that directory; of two
    entries with one directory the first in registry order keeps it."""
    out: dict = {}
    for role, args in registry_roles().items():
        d = pinned_dir(args)
        if d:
            out.setdefault(os.path.realpath(os.path.expanduser(d)), role)
    return out


def role_of(hook_input: dict) -> Optional[str]:
    """mcode runs a hook with a scrubbed environment (no ``AIMOST_*`` variable reaches it), so the role is found by the
    session's directory or the nearest directory above it: the ``--cwd`` of an mcode entry of the wake registry, then the optional hand-kept
    ``<config>/mcode-roles.json`` (directory → role), which wins on a clash. ``AIMOST_ROLE`` wins over both."""
    if os.environ.get("AIMOST_ROLE"):
        return os.environ["AIMOST_ROLE"]
    try:
        if not hook_input.get("cwd"):
            return None   # no directory is no role: realpath("") would be the hook's own
        cwd = os.path.realpath(str(hook_input["cwd"]))
        m = _registry_dirs()
        try:
            for d, r in json.loads(roles_file().read_text(encoding="utf-8")).items():
                m[os.path.realpath(os.path.expanduser(str(d)))] = str(r)
        except (OSError, ValueError, AttributeError):
            pass
        if cwd in m:
            return m[cwd]
        broad = {os.path.realpath(os.path.expanduser("~")), os.sep}   # a role there must not swallow the whole tree
        d = cwd
        while True:   # a subdirectory of a role's directory belongs to the role: the nearest owner wins
            if d in m and d not in broad:
                return m[d]
            parent = os.path.dirname(d)
            if parent == d:
                return None
            d = parent
    except (OSError, ValueError, AttributeError, TypeError):
        return None


MCODE_ENV_PREFIX = "__MAVIS_MCODE_TOOLS_"


def role_by_cwd() -> Optional[str]:
    """The role of an ``mcode`` session whose shell runs this process: the command tools of ``mcode`` carry their own
    variables (``__MAVIS_MCODE_TOOLS_*``) into the shell, a terminal outside it carries none. Elsewhere — no role: a
    plain shell started in a role's directory is not that role."""
    if not any(k.startswith(MCODE_ENV_PREFIX) for k in os.environ):
        return None
    try:
        cwd = os.getcwd()
    except OSError:
        return None
    return role_of({"cwd": cwd})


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
    return "", reason + "\n", 2   # exit 2 denies a PreToolUse and the model sees stderr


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
    """What the owner does to make the role wakeable, naming the one thing that is missing: a directory in the role's
    entry, or a session that has not yet run a hook in it."""
    add = (f"`aimost wake add {name} --adapter mcode --args --cwd --args <dir> --args --no-ptc --relaunch on` (without "
           "`--no-ptc` a turn's commands reach the guards as one `run_code` call that the peer guard refuses whole)")
    d = next((d for d, r in _registry_dirs().items() if r == name), None)
    if d and not find(name):
        return f"`mcode` once in {d}, the directory of its entry (its first hook then joins the map this adapter resumes by)"
    return f"`mcode` once in the directory its entry names, and {add}" if not d else add


def pinned_dir(args: List[str]) -> Optional[str]:
    """The directory of the entry's ``--cwd`` argument (``--cwd <dir>`` or ``--cwd=<dir>``); None without one."""
    for i, a in enumerate(args):
        if a == "--cwd" and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--cwd="):
            return a[6:]
    return None


def record_usage(hook_input: dict) -> int:
    """Record the token usage of the session the hook input names, when its directory names a role; never raises."""
    try:
        role = role_of(hook_input)
        if not role:
            return 0
        from .. import mcode_usage
        return mcode_usage.record(role, str(hook_input.get("session_id") or ""))
    except Exception:
        return 0


def wake(name: str, *, model: Optional[str], args: List[str], flags: dict, unread: int) -> Optional[Tuple[List[str], str]]:
    """The detached ACP worker of the role (``mcode_acp``): it reads the entry's args itself and resumes the session
    over ``mcode acp``; the dispatcher starts it detached (``WAKE_DETACHED``) and judges it by the inbox cursor."""
    sid = find(name)
    d = pinned_dir([str(x) for x in args])
    if not sid or not d:
        return None
    binary = mcode_bin()
    if shutil.which(binary) is None:
        raise RuntimeError(f"the mcode binary {binary!r} is not on PATH")
    argv = [sys.executable, "-m", "aimost", "mcode-acp", "run", name, "--unread", str(unread)]
    if model:
        argv += [MODEL_FLAG, model]
    return argv, os.path.expanduser(d)


# ── a live TUI in a tmux window named like the role: liveness and the nudge ─────────────────────────────────────────────
def tmux_session() -> str:
    return os.environ.get("AIMOST_MCODE_TMUX_SESSION") or "agents"


def _tmux(*args: str) -> Optional[str]:
    try:
        r = subprocess.run(["tmux", *args], capture_output=True, text=True, timeout=5)
    except FileNotFoundError:
        return ""   # no tmux binary: there can be no window here — an answered no-window
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode == 0:
        return r.stdout
    err = (r.stderr or "").lower()
    if "no server running" in err or "can't find session" in err or "no sessions" in err:
        return ""   # no tmux server or session: an answered no-window
    return None


def _pane_query(name: str) -> Tuple[bool, Optional[str]]:
    """(answered, pane id): answered False when tmux did not answer (timed out or failed); pane None when it answered
    and no window of the session is named like the role (no tmux binary, server or session included)."""
    out = _tmux("list-windows", "-t", tmux_session() + ":", "-F", "#{window_name}\t#{pane_id}")
    if out is None:
        return False, None
    for line in out.splitlines():
        w, _, pane = line.partition("\t")
        if w == name and pane:
            return True, pane
    return True, None


def _pane(name: str) -> Optional[str]:
    """The pane id of the tmux window named like the role, in the session ``tmux_session()``; None where there is none."""
    return _pane_query(name)[1]


BUSY_RE = re.compile(r"Esc stop|(Running|Loading|Thinking)\s+\d+s")
PROMPT_RE = re.compile(r"Ask Mcode to do anything|^\s*›", re.M)


def live(name: str) -> Optional[str]:
    """``none`` (no window — no tmux binary, server, session or matching window), ``busy`` (an ACP worker holds the
    role's lock, or a window's turn runs: its footer offers ``Esc stop``), ``idle`` (the input line is free), None when
    the tmux query did not answer (timed out or failed)."""
    from .. import mcode_acp   # late: mcode_acp imports this module
    if mcode_acp.running(name):
        return "busy"
    answered, pane = _pane_query(name)
    if not answered:
        return None
    if not pane:
        return "none"
    text = _tmux("capture-pane", "-p", "-t", pane)
    if text is None:
        return None
    if BUSY_RE.search(text):
        return "busy"
    return "idle" if PROMPT_RE.search(text) else None


def nudge(name: str, text: str, *, fallback: bool = False):
    """Type the line into the role's window as the person would: the TUI runs it as a turn and its own hooks hand the
    inbox. ``fallback=True`` (the dispatcher's second ask after a ``fault``) runs nothing and answers ``fault``: the
    tmux window is the only way."""
    if fallback:
        return "fault", "tmux send-keys is the only way"
    answered, pane = _pane_query(name)
    if not answered:
        return "fault", f"tmux did not answer for the session {tmux_session()}"
    if not pane:
        return "target", f"no tmux window named {name} in the session {tmux_session()}"
    if _tmux("send-keys", "-t", pane, "-l", " ".join(str(text).split())) is None or _tmux("send-keys", "-t", pane, "Enter") is None:
        return "fault", "tmux send-keys failed"
    return "ok"
