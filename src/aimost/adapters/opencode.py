"""The bundled ``opencode`` adapter: OpenCode V2's shared background service speaks HTTP (loopback, Basic auth), so a
live session is asked of the service and a live idle one is nudged by posting the wake prompt into its inbox.
A closed session is resumed by ``opencode run --session <id> <prompt>``, a whole turn: the dispatcher starts it
detached and judges the inbox cursor (``WAKE_DETACHED``).

The role resolves to a session only through the adapter's own map under the bridge's state directory
(``adapters/opencode-sessions.json``, ``{role: "ses_..."}``), never through the newest session of the harness. The map
has writers besides those the bridge's hooks call (``note_session``: the first session to speak keeps the role): the
agent engine that creates a role's session through the service API writes its id there as well; the adapter only reads.

The service is discovered the way the CLI discovers it: ``<state>/opencode/service.json`` (``$XDG_STATE_HOME`` or
``~/.local/state``), fields ``url`` and ``password``; the HTTP API takes Basic auth ``opencode:<password>``. Service
and password are never printed. The server's own surface is described at ``/openapi.json`` (V2 2.6.6): ``GET
/api/session/active`` lists running executions as ``{sessionID: {"type": "running"}}``; a pending permission
(``GET /api/session/{id}/permission``) or an open form (``GET /api/session/{id}/form``) is what ``waiting`` means;
anything else that exists is ``idle``; a query that does not answer is ``None``. ``POST /api/session/{id}/prompt``
returns at once (the turn runs in the service), so the nudge's verdict is the service's answer.

The guards' facts: ``shell``, ``write`` (the path in ``path``) and ``edit`` (the path in ``path``) write; ``read``,
``glob``, ``grep``, ``webfetch``, ``websearch`` and ``question`` never do; ``subagent``, ``execute`` and ``skill`` (a
skill may run scripts, as on Claude Code) are in neither list, so a peer turn is refused them until the owner names
them in ``<config>/peer-tools``. The role comes from
``AIMOST_ROLE`` or, for a hook run inside the shared service where no such variable arrives, from the session id of the
hook input looked up in the map. ``turn_origin`` reads the same turn label ``<marks>/<role>.turn`` as Codex's hooks
write. ``refuse`` answers the reason on stderr with exit code 2, for the plugin that turns a refusal into a thrown
error of its ``execute.before`` hook."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import urllib.error
import urllib.request
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional, Tuple
from urllib.parse import quote, urlsplit

from .. import oslock, paths

NAME = "opencode"
MODEL_FLAG = "-m"
# The harness's own variables: its API key (``OPENCODE_API_KEY``), password and the like.
PROVIDER_ENV = ("OPENCODE_",)
# `opencode run --session` is a whole turn through the shared service: the dispatcher starts it detached and judges the
# inbox cursor, as for Codex.
WAKE_DETACHED = True

OP_USER = "opencode"
LIVE_TIMEOUT_S = 3.0
PROMPT_TIMEOUT_S = 15.0
NEW_IN_RE = re.compile(r": (\d+) new in inbox")


def _paths_of(key: str):
    """A path reader for a writing tool whose input names the file under ``key``; None when it does not."""
    def read(tool_input: object, cwd: Optional[str]) -> Optional[List[str]]:
        v = tool_input.get(key) if isinstance(tool_input, dict) else None
        return [v] if isinstance(v, str) and v else None
    return read


# The facts the authority guards read (a hook reads them from this module without calling a discovered adapter).
WRITE_TOOLS = {"shell": "shell", "write": _paths_of("path"), "edit": _paths_of("path")}
READ_TOOLS = ("read", "glob", "grep", "webfetch", "websearch", "question")

LABEL_ORIGIN = {"owner": "owner", "chat": "owner_chat", "peer": "peer"}


def note_session(role: str, session_id: str) -> None:
    """A session names its role to the bridge (a hook, a plugin, the engine that created it): it joins the map, the
    first to speak keeps the role — a second session naming the same role does not take it over. Never raises: a hook
    must not fail on it."""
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


def map_file() -> Path:
    return paths.state_dir() / "adapters" / "opencode-sessions.json"


def _read() -> Dict[str, str]:
    try:
        d = json.loads(map_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {str(k): str(v) for k, v in d.items()} if isinstance(d, dict) else {}


@contextmanager
def _locked() -> Iterator[None]:
    d = paths.private_dir(map_file().parent)
    with open(d / "opencode-sessions.lock", "a") as lf:
        oslock.flock(lf, oslock.LOCK_EX)
        yield


def find(name: str) -> Optional[str]:
    return _read().get(name)


def role_of(hook_input: dict) -> Optional[str]:
    """``AIMOST_ROLE``, else the role whose session the hook input names by its session id in the map. The shared
    service runs sessions without the role's environment, so no variable of the bridge reaches a hook there."""
    try:
        r = os.environ.get("AIMOST_ROLE")
        if r:
            return r
        hid = hook_input if isinstance(hook_input, dict) else {}
        sid = hid.get("session_id") or hid.get("sessionID") or hid.get("sessionId")
        if isinstance(sid, str) and sid:
            for role, val in _read().items():
                if val == sid:
                    return role
        return None
    except Exception:
        return None


def turn_origin(hook_input: dict, since: float) -> str:
    """From the turn label the bridge's plugin writes: the answer of the label whose ``turn_id`` is the input's;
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
    """Exit code 2 with the reason on stderr; the plugin turns it into a denied permission."""
    return "", reason + "\n", 2


def opencode_bin() -> str:
    return os.environ.get("AIMOST_OPENCODE_BIN") or "opencode2"


def opencode_state_dir() -> Path:
    d = os.environ.get("AIMOST_OPENCODE_STATE_DIR")
    if d:
        return Path(d)
    base = os.environ.get("XDG_STATE_HOME") or str(Path(os.path.expanduser("~")) / ".local" / "state")
    return Path(base) / "opencode"


def service_file() -> Path:
    return opencode_state_dir() / "service.json"


def _service() -> Optional[Tuple[str, str]]:
    """``(url, password)`` of the shared service from its discovery file; None when the file is absent or unreadable or
    does not name a loopback http(s) URL with a password."""
    try:
        d = json.loads(service_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    url, pw = d.get("url"), d.get("password")
    if not isinstance(url, str) or not isinstance(pw, str) or not pw:
        return None
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme not in ("http", "https") or host not in ("127.0.0.1", "localhost", "::1"):
        return None
    return url.rstrip("/"), pw


# The service is on loopback: the environment's proxy variables (kept for another harness) are never consulted and the
# Basic password never leaves the machine through them.
_LOOPBACK_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _api(method: str, path: str, body: object = None,
         timeout: float = LIVE_TIMEOUT_S) -> Optional[Tuple[int, object]]:
    """``(status, json)`` of a service call; None when there is no service to ask or it did not answer."""
    svc = _service()
    if svc is None:
        return None
    url, pw = svc
    data = json.dumps(body).encode("utf-8") if body is not None else None
    try:
        req = urllib.request.Request(url + path, data=data, method=method)
    except ValueError:
        return None
    if data is not None:
        req.add_header("Content-Type", "application/json")
    req.add_header("Authorization", "Basic " + base64.b64encode(f"{OP_USER}:{pw}".encode()).decode())
    try:
        with _LOOPBACK_OPENER.open(req, timeout=timeout) as r:
            raw, status = r.read(), r.status
    except urllib.error.HTTPError as e:
        try:
            raw, status = e.read(), e.code
        except Exception:
            raw, status = b"", e.code
        try:
            e.close()
        except Exception:
            pass
    except Exception:
        return None
    try:
        payload = json.loads(raw.decode("utf-8")) if raw else None
    except (ValueError, UnicodeDecodeError):
        payload = None
    return status, payload


def _sid_path(sid: str, tail: str = "") -> str:
    return "/api/session/" + quote(sid, safe="") + tail


def _pending(sid: str, tail: str) -> Optional[bool]:
    """Whether the list at ``/api/session/{id}<tail>`` (pending permissions, open forms) is not empty; None when the
    query did not answer or answered in a shape the service does not document."""
    r = _api("GET", _sid_path(sid, tail))
    if r is None or r[0] != 200 or not isinstance(r[1], dict):
        return None
    data = r[1].get("data")
    if not isinstance(data, list):
        return None
    return len(data) > 0


def live(name: str) -> Optional[str]:
    """``none`` when the role has no session (not in the map, or the service answers 404 for it); ``waiting`` while a
    permission request or an open form of the session waits for a person; ``busy`` while the session is in
    ``/api/session/active``; ``idle`` otherwise; None when the service is absent or any query fails or answers in a
    shape the service does not document."""
    sid = find(name)
    if not sid:
        return "none"
    if _service() is None:
        return None
    one = _api("GET", _sid_path(sid))
    if one is None:
        return None
    if one[0] == 404:
        return "none"
    if one[0] != 200 or not isinstance(one[1], dict) or not isinstance(one[1].get("data"), dict):
        return None
    for tail in ("/permission", "/form"):
        pending = _pending(sid, tail)
        if pending is None:
            return None
        if pending:
            return "waiting"
    active = _api("GET", "/api/session/active")
    if active is None or active[0] != 200 or not isinstance(active[1], dict):
        return None
    data = active[1].get("data")
    if not isinstance(data, dict):
        return None
    return "busy" if sid in data else "idle"


def nudge(name: str, text: str, *, fallback: bool = False):
    """Post the wake prompt into the role's live session through the service (``POST /api/session/{id}/prompt``): the
    service runs it as the next turn. ``ok`` when accepted; ``target`` when the role has no session or the service has
    no such session (404); ``fault`` when the service is absent, does not answer or refuses the request otherwise.
    ``fallback=True`` (the dispatcher's second ask after a ``fault``) runs nothing and answers ``fault``: the prompt
    API is the only way."""
    if fallback:
        return "fault", "the OpenCode prompt API is the only way"
    sid = find(name)
    if not sid:
        return "target", "no session in the adapter map for this role"
    message = text
    m = NEW_IN_RE.search(text)
    if m:   # OpenCode has no `/inbox` command: the wake text is the full one (read the inbox, answer in the threads)
        from .. import dispatch
        message = dispatch.wake_prompt(name, int(m.group(1)))
    # metadata carries the role to the bridge's plugin (it runs in the shared service, where no role's environment is)
    r = _api("POST", _sid_path(sid, "/prompt"),
             {"text": message, "delivery": "queue", "metadata": {"role": name}}, timeout=PROMPT_TIMEOUT_S)
    if r is None:
        return "fault", "the OpenCode service did not answer"
    status, payload = r
    if 200 <= status < 300:
        return "ok"
    line = ""
    if isinstance(payload, dict):
        line = " ".join(str(payload.get("message") or payload.get("_tag") or "").split())
    line = line[:200] or f"the OpenCode service answered HTTP {status}"
    if status == 404:
        return "target", line
    return "fault", line


def pinned_dir(args: List[str]) -> Optional[str]:
    """The directory of the entry's ``--cwd`` argument (``--cwd <dir>`` or ``--cwd=<dir>``); None without one."""
    for i, a in enumerate(args):
        if a == "--cwd" and i + 1 < len(args):
            return args[i + 1]
        if a.startswith("--cwd="):
            return a[6:]
    return None


def _run_args(args: List[str]) -> List[str]:
    """The entry's args for ``opencode run``: ``--cwd`` is the launch directory and is not a flag of ``run``."""
    out: List[str] = []
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if a == "--cwd":
            skip = True
            continue
        if a.startswith("--cwd="):
            continue
        out.append(a)
    return out


def hint(name: str) -> str:
    return (f"`aimost wake add {name} --adapter opencode --args --cwd --args <dir> --relaunch on`, and a session of "
            f"the role in the map this adapter resumes by (`<state>/adapters/opencode-sessions.json`): the agent "
            f"engine writes it when it creates the session, and with `aimost setup --opencode` the bridge's plugin "
            f"joins a session whose title or metadata role is the role's name")


_dropped_logged = False


def _log(msg: str) -> None:
    from .. import dispatch
    dispatch.log(msg)


def wake(name: str, *, model: Optional[str], args: List[str], flags: dict, unread: int) -> Optional[Tuple[List[str], str]]:
    """``None`` without a session in the map or without a directory pinned in the entry's ``args`` (``--cwd <dir>``);
    never the harness's most recent session. Then the binary must be on ``PATH`` (``RuntimeError`` otherwise), and the
    launch is ``<opencode> run --session <id> <entry args without --cwd> [-m <model>] <wake prompt>`` from the pinned
    directory, started detached and judged by the inbox cursor."""
    global _dropped_logged
    sid = find(name)
    d = pinned_dir([str(x) for x in args])
    if not sid or not d:
        return None
    binary = opencode_bin()
    if shutil.which(binary) is None:   # the one synchronous failure a detached launch can report
        raise RuntimeError(f"the opencode binary {binary!r} is not on PATH")
    if (flags.get("args") or flags.get("settings")) and not _dropped_logged:
        _dropped_logged = True
        _log("opencode adapter: the owner's session flags (AIMOST_WAKE_ARGS, --settings) are Claude's and are not applied")
    from .. import dispatch
    extra = _run_args([str(x) for x in args])
    argv = [binary, "run", "--session", sid] + extra
    has_model = any(a in ("-m", "--model") or a.startswith("--model=") for a in extra)
    if model and not has_model:
        argv += [MODEL_FLAG, model]
    argv.append(dispatch.wake_prompt(name, unread))
    return argv, os.path.expanduser(d)
