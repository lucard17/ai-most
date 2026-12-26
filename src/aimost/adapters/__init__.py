"""Harness adapters (spec: delivery — "A harness adapter owns the way its sessions launch").

An adapter is a module, duck-typed — no base class, no version pin. It may define:

    NAME = "claude"                  the adapter's name (informational; the file or bundled name is what is looked up)
    MODEL_FLAG = "--model"           how its harness names the model flag (informational for the dispatcher)
    wake(name, *, model, args, flags, unread) -> (argv, cwd) | None
                                     the command that resumes the role's session and the directory to run it in;
                                     ``model`` and ``args`` are the registry entry's, ``flags`` is
                                     ``{"args": [owner's AIMOST_WAKE_ARGS...], "settings": "<resolved --settings>"}``,
                                     ``unread`` the number of unread events; the adapter composes the launch text itself.
                                     None = no session behind that role's name (the "nobody to wake" case, not a failure);
                                     raising = a failure of the wake (an ``adapter`` failure of the role).
    live(name) -> str | None         optional; "none" | "idle" | "busy" | "waiting", None = the query did not answer.
                                     An adapter without it is fire-and-forget: absence of liveness is a shape, not a failure.
    WAKE_DETACHED = True             optional; an adapter whose launch runs detached although it has ``live`` (a long
                                     turn): the dispatcher starts the launch detached and judges it by the inbox cursor,
                                     as for an adapter without ``live``, while ``live`` still tells an open session.
    find(name) -> str | None         optional; the harness session the role resolves to
    hint(name) -> str                optional; the command that starts the role (the "nobody to wake" DM)
    held(name) -> str | None         optional, for a fire-and-forget adapter; the session its last launch found held by
                                     another process (the harness refused a session open elsewhere): a launch not read
                                     in the check window is then one log line, no wake failure

A launch that runs detached gets the role in ``AIMOST_ROLE`` from the dispatcher, and an adapter's command must keep it
in the environment of the session it starts, because the session's hook names its role by it.

Anything else a module carries is ignored by the dispatcher. Discovery order: ``$AIMOST_ADAPTERS_DIR``, then
``~/.config/aimost/adapters/``, then the bundled ones. A module that fails to import or raises unwakes only its role,
with a one-line reason in the dispatch log, and feeds the wake-failure streak (kind ``adapter``).
"""

from __future__ import annotations

import importlib
import importlib.util
import os
import shlex
import threading
from pathlib import Path
from types import ModuleType
from typing import Callable, Dict, List, Optional, Tuple

from .. import inbox

BUNDLED = ("claude", "codex", "mcode", "opencode")
KIND = "adapter"


class AdapterError(Exception):
    """An adapter that cannot load or build a wake; the message is the one-line reason."""


def _one_line(s: object) -> str:
    return " ".join(str(s).split())[:300]


def search_dirs() -> List[Path]:
    dirs: List[Path] = []
    if os.environ.get("AIMOST_ADAPTERS_DIR"):
        dirs.append(Path(os.environ["AIMOST_ADAPTERS_DIR"]))
    dirs.append(Path(os.path.expanduser("~")) / ".config" / "aimost" / "adapters")
    return dirs


def load(name: str) -> ModuleType:
    """The adapter module called ``name``; AdapterError (one line) when it is unknown or cannot be imported."""
    if not isinstance(name, str) or not inbox.NAME_RE.match(name):
        raise AdapterError(f"adapter {name!r} is not a valid adapter name")
    for d in search_dirs():
        f = d / f"{name}.py"
        if not f.is_file():
            continue
        try:
            spec = importlib.util.spec_from_file_location(f"aimost_adapter_{name}", str(f))
            if spec is None or spec.loader is None:
                raise ImportError("no loader")
            mod = importlib.util.module_from_spec(spec)
            from .. import dispatch
            bounded(spec.loader.exec_module, dispatch.wake_timeout(), "the import", mod)   # type: ignore[union-attr]
        except (Exception, SystemExit) as e:   # a module that cannot import is no adapter, whatever it raised
            raise AdapterError(f"adapter {name!r} ({f}) failed to import: {type(e).__name__}: {_one_line(e)}")
        return mod
    if name in BUNDLED:
        return importlib.import_module(f"{__name__}.{name}")
    raise AdapterError(f"adapter {name!r} not found (looked in {', '.join(map(str, search_dirs()))} and the bundled ones)")


def bounded(fn: Callable, timeout: float, what: str, *args, **kw):
    """``fn(*args, **kw)`` in a daemon thread, awaited at most ``timeout`` s: an adapter call that never returns cannot
    hang the dispatcher's loop. Raises AdapterError on the timeout (the thread is abandoned — it cannot be killed) and
    re-raises what ``fn`` raised."""
    box: Dict[str, object] = {}

    def run() -> None:
        try:
            box["v"] = fn(*args, **kw)
        except BaseException as e:   # handed to the caller's thread
            box["e"] = e
    t = threading.Thread(target=run, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        raise AdapterError(f"{what} did not return within {timeout:g} s")
    if "e" in box:
        raise box["e"]   # type: ignore[misc]
    return box.get("v")


def has_live(mod: ModuleType) -> bool:
    return callable(getattr(mod, "live", None))


def fire_and_forget(mod: ModuleType) -> bool:
    """An adapter whose launch the dispatcher starts detached and judges by the inbox cursor: one without ``live``, or
    one that declares ``WAKE_DETACHED`` (its ``live`` still tells an open session, the launch is not awaited)."""
    return (not has_live(mod)) or getattr(mod, "WAKE_DETACHED", False) is True


def sessions_of(mod: ModuleType, timeout: float) -> Optional[list]:
    """The current rows of the adapter's ``sessions()``, bounded: [] when it has none (a shape of its harness — no bot
    status, no waiting reminder, no ``chat`` default); None when it did not answer (raised, hung, or not a list). A row
    that is not a dict with a name is dropped, and so is a row carrying ``superseded_in`` — a live process whose
    conversation was continued in another live session is not current (the adapter's own ``sessions()`` still lists
    it, marked), so every consumer counts one session per role. Fields the bridge does not know ride along unread."""
    fn = getattr(mod, "sessions", None)
    if not callable(fn):
        return []
    try:
        got = bounded(fn, timeout, "sessions()")
    except (Exception, SystemExit):
        return None
    if not isinstance(got, list):
        return None
    return [r for r in got if isinstance(r, dict) and isinstance(r.get("name"), str) and r["name"]
            and not r.get("superseded_in")]


def resolve(name: str) -> Optional[Dict[str, bool]]:
    """What the writer needs to know: ``{"live": bool}`` for an adapter that loads, else None."""
    try:
        return {"live": has_live(load(name))}
    except AdapterError:
        return None


def hint_of(mod: Optional[ModuleType], name: str) -> str:
    """The adapter's start hint for a role (a default naming the registry writer when it has none)."""
    try:
        h = getattr(mod, "hint", None)
        if callable(h):
            from .. import dispatch
            return str(bounded(h, dispatch.wake_timeout(), "hint()", name))
    except Exception:
        pass
    return f"start `{name}` in its harness, or `aimost wake add {name}` with an adapter that can resume it"


def owner_flags(settings: str = "") -> Dict[str, object]:
    return {"args": shlex.split(os.environ.get("AIMOST_WAKE_ARGS", "")), "settings": settings}


class Plan:
    """The outcome of asking an adapter for a closed launch: ``kind`` is ``launch`` (``argv``, ``cwd``, ``live``),
    ``nobody`` (no session of that name; ``hint`` is the start command) or ``failed`` (``reason``; already logged and
    fed to the streak by ``attempt``)."""

    def __init__(self, kind: str, argv: Optional[List[str]] = None, cwd: str = "", reason: str = "", hint: str = "",
                 live: bool = False, module: Optional[ModuleType] = None, detached: bool = False):
        self.kind, self.argv, self.cwd, self.reason, self.hint, self.live, self.module, self.detached = \
            kind, argv or [], cwd, reason, hint, live, module, detached

    def __repr__(self) -> str:
        return f"Plan({self.kind}, argv={self.argv}, cwd={self.cwd!r}, reason={self.reason!r})"


def attempt(box: "inbox.Inbox", entry: dict, unread: int, flags: Optional[Dict[str, object]] = None,
            mod: Optional[ModuleType] = None) -> Plan:
    """Build the closed launch of ``box``'s role through the adapter its registry entry names (``claude`` when none).
    ``mod`` is the module the caller already loaded and decided policy on (loaded here only when not given).
    Never raises: a module that fails to load or raises, or an adapter that cannot start (no binary), is logged in one
    line and counted as an ``adapter`` failure of this role — other roles and the loop are untouched."""
    from .. import dispatch
    name = box.name
    aname = entry.get("adapter") or "claude"
    try:
        mod = mod if mod is not None else load(str(aname))
        w: Optional[Callable] = getattr(mod, "wake", None)
        # no ``wake`` at all is the shape of a harness that cannot be resumed: nobody to wake, not a failure
        got = None if not callable(w) else bounded(
            w, dispatch.wake_timeout(), "wake()", name, model=entry.get("model"), args=list(entry.get("args") or []),
            flags=flags if flags is not None else owner_flags(), unread=unread)
        if got is None:
            return Plan("nobody", hint=hint_of(mod, name), module=mod, live=has_live(mod),
                        reason="no session of that name")
        argv, cwd = got
        argv = [str(x) for x in argv]
        if not argv:
            raise AdapterError("the adapter returned an empty command")
        return Plan("launch", argv=argv, cwd=str(cwd), module=mod, live=has_live(mod),
                    detached=getattr(mod, "WAKE_DETACHED", False) is True)
    except (Exception, SystemExit) as e:
        reason = _one_line(e) if isinstance(e, AdapterError) else f"adapter {aname!r} raised {type(e).__name__}: {_one_line(e)}"
        dispatch.log(f"wake {name} — adapter wake failed ({reason}), the role is not woken")
        dispatch.wake_failed(name, KIND, box, unread)
        return Plan("failed", reason=reason, module=mod)


def feed_streak(box: "inbox.Inbox", mod: Optional[ModuleType], read: bool, unread: int = 0) -> bool:
    """The cursor verdict of a launched wake. Only a fire-and-forget adapter (no ``live``, or ``WAKE_DETACHED``) is
    fed: its cursor that did not move is an ``adapter`` failure of the role toward the streak, a read one ends the
    streak. A liveness harness's NOT-read resume never counts (only a failed launch does). Returns True when a failure
    was counted."""
    from .. import dispatch
    if mod is None or not fire_and_forget(mod):
        return False
    if read:
        dispatch.wake_ok(box.name, KIND)
        return False
    dispatch.wake_failed(box.name, KIND, box, unread)
    return True
