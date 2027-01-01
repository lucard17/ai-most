"""Wake dispatcher: policy only — whom to wake and when (spec: delivery — "Waking an idle or closed session", "A
resumed session is the same session", "The wake log records reading, not launching", "A harness adapter owns the way its
sessions launch", session mode).

The delivery hook hands events to a session that is running a turn; the dispatcher covers the rest, every pass. The
closed launch, the liveness and the nudge are a harness adapter's (``adapters``: the command that resumes the role's
session, ``live``: ``none`` | ``idle`` | ``busy`` | ``waiting`` | None, ``nudge``); what stays here is the policy around
them. The dispatcher reads no session list and no transcript, and runs no harness's program to deliver a message:

    two or more live sessions named after the role (the adapter's ``sessions()``) → nothing is woken, the owner gets one
        message from the role's bot per batch of new events telling the sessions apart (decision log ``ambiguous``);
    live and idle (the adapter's word) → the adapter's ``nudge`` with "N new in inbox — /inbox" — for every harness
        alike; an adapter without ``nudge`` leaves its live session to its own hooks. ``target`` (the session is not
        there) is the wake's failure of kind ``-p``; ``fault`` (the adapter's way is broken) is a failure of kind
        ``courier`` and the same pass goes on with ``nudge(..., fallback=True)`` when the adapter's signature takes the
        keyword; that the nudge was read is the inbox cursor's word, never the adapter's;
    live and busy → nothing (the hook delivers); an adapter that knows a busy session's turn has ended says ``idle``
        (the bundled ``claude`` one does, with AIMOST_BUSY_QUIET_S);
    live and waiting for a person (a permission prompt) → nothing: it needs a person, not a message;
    closed, in the registry → the entry's own ``cmd`` (a black box: env AIMOST_WAKE_ROLE, AIMOST_WAKE_COUNT,
        AIMOST_WAKE_PROMPT; 60 s), or the command its adapter returns, as the entry's ``relaunch`` allows: ``on`` resumes,
        ``off`` leaves the events waiting (a log line at most once an hour, no DM), ``warn`` (absent) launches nothing and
        tells the owner once per batch of new events; an adapter without liveness is fire-and-forget — started detached,
        once per batch, the inbox cursor is the whole verdict;
    closed, no registry entry or no session behind the name → the owner gets "nobody to wake" in a DM from the role's
        bot, once per batch, with the start hint of the adapter.

The registry (``paths.wake_list()``, TOML; the old line format is still read) is read by ``wake_registry``; an entry with
fields this bridge does not know is not woken and the owner is told. When an adapter's ``live`` does not answer, that
harness's roles are left alone for the pass (never resumed blind) while ``cmd`` and other-adapter wakes go on.

A session is woken at most once per AIMOST_WAKE_MIN_S (120 s) unless it has read its inbox since the last wake, and only for
inbox lines that arrived since the last wake —
except a closed session of a harness that reports its end, with unread events, that was last woken by a message (it ended
meanwhile): it is resumed, a repeated resume at most every AIMOST_RESUME_RETRY_S (900 s); a fire-and-forget role is
re-fired only per batch of new events. A session in CLI mode is woken only for an unread local peer message, a reminder, an
answer or the owner's words in the thread of a question the role has open, and only when it is live and idle (never launched). Due reminders (``reminders``) are put into their inboxes at the start
of each pass; one unread AIMOST_REMIND_ALERT_S (600 s) after it was written is told to the owner, once per firing. A wake that failed to launch is retried on
the next pass; a launched wake is never retried by itself — the log says whether the inbox cursor moved within
AIMOST_WAKE_VERIFY_S (300 s); a resume of a liveness adapter is also asked once, on the first pass AIMOST_WAKE_SETTLE_S
(60 s) after it: ``none`` with the cursor not moved is a role that could not start, reported at once (``_gone``). The same kind failing AIMOST_WAKE_ALERT_N (5) times in a row per role is a defect, not bad
luck: one ``ALERT`` log line and one DM to the owner per streak (re-alert at earliest every AIMOST_WAKE_ALERT_COOLDOWN_S,
3600 s; the streak survives restarts in ``wake-failures.json``). Wakes run in their own systemd scope where a user
systemd exists, not inside the dispatcher's service cgroup (its memory cap would kill the woken session): under
AIMOST_WAKE_MEM where the command is the session (a detached launch is a transient unit with the same cap), without a cap
for an adapter that declares ``HANDS_OFF`` (its command only hands the session to the harness's daemon and exits). Every
adapter launch gets one environment, ``launch_env``.

State next to the inboxes: ``<role>.woke`` "<lines> <time> [mode]", ``<role>.verify`` "<time> <cursor> <mode>",
``<role>.cli-log``, ``<role>.relaunch-log``; log — ``dispatch.log``.
"""

from __future__ import annotations

import contextlib
import hashlib
import inspect
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

from . import activity, adapters, askstore, claude_store, connections, inbox, notices, paths, quiet, trace, turn_origin

MODEL_RE = re.compile(r"^[a-z0-9][a-z0-9.-]*$")


def _env_f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def wake_timeout() -> float:
    """The bound of one launch and of every call into an adapter (AIMOST_WAKE_TIMEOUT_S, 60 s)."""
    return _env_f("AIMOST_WAKE_TIMEOUT_S", 60)


def claude_bin() -> str:
    return os.environ.get("AIMOST_CLAUDE_BIN") or "claude"


_mute = threading.local()


@contextlib.contextmanager
def muted():
    """Within this block, in this thread, ``log`` writes nothing: a read-only command may call an adapter that logs."""
    was = getattr(_mute, "on", False)
    _mute.on = True
    try:
        yield
    finally:
        _mute.on = was


def log(msg: str) -> None:
    if getattr(_mute, "on", False):
        return
    d = paths.private_dir(paths.inbox_dir())
    with open(d / "dispatch.log", "a", encoding="utf-8") as f:
        f.write(f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} {msg}\n")


# ── wake list ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _cmd_text(cmd: List[str]) -> str:
    """An entry's ``cmd`` argv as the one shell text the closed-wake path runs (``sh -c``): the legacy ``sh -c <text>``
    gives its text back verbatim, any other argv is quoted element by element — no element is ever shell syntax."""
    if len(cmd) == 3 and cmd[:2] == ["sh", "-c"]:
        return cmd[2]
    return " ".join(shlex.quote(x) for x in cmd)


def _write_json(f: Path, obj) -> None:
    """Atomically (a torn file would read as "no state" and repeat the DM)."""
    try:
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps(obj), encoding="utf-8")
        tmp.replace(f)
    except OSError:
        pass


def _read_json(f: Path) -> dict:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


_DM_RETRY_S = 600   # an unsent registry DM is tried again after this pause, not every 5-second pass


def _alert_state_file() -> Path:
    return paths.private_dir(paths.inbox_dir()) / "registry-alert.json"


def _unreadable_registry(p: Path, r) -> None:
    """A registry the bridge cannot read at all is an owner-level failure, not a role's: one ALERT line and one owner
    notice per change of the file's content (a hash, not the mtime, which a touching writer resets for nothing)."""
    try:
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        digest = "unreadable"
    f = _alert_state_file()
    st = _read_json(f)
    now = time.time()
    same = st.get("hash") == digest
    if same and (st.get("sent") or now - float(st.get("tried") or 0) < _DM_RETRY_S):
        return
    if not same:
        log(f"ALERT wake registry {p} does not load — nobody is woken: {r.error}")
    text = (f"🔁 The wake registry {p} cannot be read, so the dispatcher wakes nobody: {r.error}. "
            "Fix the file (`aimost wake show` says what it sees); this message comes again only after the file changes.")
    sent = _dm_owner(text, key="registry-unreadable", now=now)
    if not sent:
        log("wake registry: the DM to the owner did not go out (no relay bot, or the post failed), tried again later")
    _write_json(f, {"hash": digest, "sent": sent, "tried": now})   # after the DM: an unsent one is tried again


def _dm_owner(text: str, key: str = "registry", now: Optional[float] = None) -> bool:
    """An owner notice through the first connection that has a relay bot (the registry's failures belong to no role,
    so no role's bot can speak)."""
    for name, c in sorted(connections.connections().items()):
        relay = (c.get("RELAY") or "").strip()
        if not relay or not connections.bots(c).get(relay):
            continue
        try:
            notices.tell(key, text, via=name, role=relay, now=now)
            return True
        except Exception as e:
            log(f"notice {key}: relay DM through {name}: {type(e).__name__}: {e}")
            return False
    return False


def _clear_registry_alert() -> None:
    notices.close("registry-unreadable")
    try:
        _alert_state_file().unlink()
    except OSError:
        pass


def _unknown_state_file() -> Path:
    return paths.private_dir(paths.inbox_dir()) / "registry-unknown.json"


def _tell_unknown_fields(p: Path, unknown: Dict[str, dict]) -> None:
    """Entries with fields this bridge does not know are not woken — silence over them is a half-configuration. The
    telling is not a per-pass message: one ALERT line per role at most once an hour, one owner notice per role — edited
    when the file's content (a hash, not the mtime) changes and closed when the entry is gone."""
    f = _unknown_state_file()
    for key in notices.keys("registry-unknown:"):
        if key.split(":", 1)[1] not in unknown:
            notices.close(key)
    if not unknown:
        try:
            f.unlink()
        except OSError:
            pass
        return
    try:
        digest = hashlib.sha256(p.read_bytes()).hexdigest()
    except OSError:
        digest = "unreadable"
    old = _read_json(f)
    st = json.loads(json.dumps(old))
    if st.get("hash") != digest:
        st["hash"], st["dm"], st["tried"] = digest, [], {}
    dm = [r for r in st.get("dm") or [] if r in unknown]
    tried = {k: v for k, v in (st.get("tried") or {}).items() if k in unknown}
    alerts = {k: v for k, v in (st.get("alert") or {}).items() if k in unknown}
    now = time.time()
    for role, e in sorted(unknown.items()):
        fields = ", ".join(str(x) for x in e.get("unknown_fields") or [])
        if now - float(alerts.get(role, 0)) >= 3600:
            alerts[role] = now
            log(f"ALERT wake registry {p}: the entry {role!r} has fields this bridge does not know ({fields}) — "
                f"{role} is not woken")
        if role not in dm and now - float(tried.get(role, 0)) >= _DM_RETRY_S:
            text = (f"🔁 The wake registry {p} has an entry for {role} with fields this bridge does not know ({fields}), "
                    f"so {role} is not woken. Update the bridge or remove the field (`aimost wake show` says what it "
                    "sees); this message comes again only after the file changes.")
            if _dm_owner(text, key=f"registry-unknown:{role}", now=now):
                dm.append(role)   # remembered only once it went out: an unsent DM is tried again
                tried.pop(role, None)
            else:
                tried[role] = now
                log("wake registry: the DM to the owner did not go out (no relay bot, or the post failed), tried again later")
    st["dm"], st["alert"], st["tried"] = dm, alerts, tried
    if st != old:
        _write_json(f, st)


def _load_registry() -> Tuple[Dict[str, dict], Set[str], bool]:
    """(role → wake entry, roles whose entry carries unknown fields, registry unreadable) from ``wake_registry.load``;
    a registry that does not load wakes nobody and reaches the owner once, not every role."""
    from . import wake_registry
    p = paths.wake_list()
    r = wake_registry.load(p, {"adapter": _default_adapter(), "relaunch": _default_relaunch()})
    if r.error:
        _unreadable_registry(p, r)
        _tell_unknown_fields(p, {})
        return {}, set(), True
    _clear_registry_alert()
    for w in r.warnings:
        log(f"wake registry {p}: {w}")
    _tell_unknown_fields(p, r.unknown_field_entries)
    out: Dict[str, dict] = {}
    for role, e in r.entries.items():
        cmd = e.get("cmd")
        out[role] = {"listed": not cmd, "model": e.get("model"), "cmd": _cmd_text(cmd) if cmd else None,   # type: ignore[arg-type]
                     "argv": list(cmd) if cmd else None,   # type: ignore[call-overload]
                     "adapter": e.get("adapter") or _default_adapter(), "args": list(e.get("args") or []),   # type: ignore[call-overload]
                     "relaunch": e.get("relaunch") or "warn"}
    return out, set(r.unknown_field_entries), False


def wake_entries() -> Dict[str, dict]:
    """role → {"listed": bool (an adapter entry, not a ``cmd``), "model", "cmd": str|None, "argv": the ``cmd`` argv,
    "adapter", "args", "relaunch"}, from the registry (the old line format loads as before)."""
    return _load_registry()[0]


# ── sessions ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def agents_list(timeout: float = 20) -> Optional[list]:
    """``claude agents --json`` (read by ``claude_store``; this name stays for the many callers that ask the dispatcher);
    [] without Claude Code (only command wakes then), None if it did not answer."""
    return claude_store.agents_list(claude_bin(), timeout)


def live(agents: list, name: str) -> List[dict]:
    """Entries of the role that are alive and current: a finished background session stays listed without a status; a
    session whose conversation was continued in another live one (``superseded_in``) is not current."""
    return [a for a in agents if isinstance(a, dict) and a.get("name") == name and a.get("status") is not None
            and not a.get("superseded_in")]


def cli_refusal(role: str, rows: Optional[list] = None) -> Optional[str]:
    """The one reason a role's live session may not be labelled ``cli``, or None. A background session has no terminal
    anybody reads; a session that is not live is nobody's to judge, so the label stays the owner's. Both doors —
    ``aimost inbox mode`` and ``/agent mode`` — ask here, and read the ``background`` of the adapter's session rows."""
    if rows is None:
        rows = _session_list() or []
    if any(r.get("name") == role and r.get("background") for r in rows):
        return f"refused: {role} is a background session — in cli mode nobody reads its terminal."
    return None


def is_background(role: str, rows: Optional[list] = None) -> bool:
    """The fact ``inbox.mode_of`` takes: the role is live in the background — its adapter's ``sessions()`` row says
    ``background`` or ``role_session``. Read on every call; nothing is written."""
    if rows is None:
        rows = _session_list() or []
    return any(r.get("name") == role and (r.get("background") or r.get("role_session")) for r in rows)


def status(agents: list, name: str) -> str:
    st = [a.get("status") for a in live(agents, name)]
    if not st:
        return "none"
    if "waiting" in st:
        return "waiting"
    return "idle" if "idle" in st else "busy"


# ── running a wake ─────────────────────────────────────────────────────────────────────────────────────────────────────
_scope_ok: Optional[bool] = None


def _scope_available() -> bool:
    global _scope_ok
    if os.environ.get("AIMOST_WAKE_NO_SCOPE"):
        return False
    if _scope_ok is None:
        _scope_ok = bool(shutil.which("systemd-run")) and subprocess.run(
            ["systemctl", "--user", "show-environment"], capture_output=True).returncode == 0 \
            if shutil.which("systemctl") else False
    return _scope_ok


def wake_run(name: str, argv: List[str], cwd: str, timeout: Optional[float] = None,
             env: Optional[dict] = None, capped: bool = True) -> int:
    """Run a wake command in its own scope, out of the dispatcher's service cgroup, under the memory cap AIMOST_WAKE_MEM
    (4G) — except ``capped=False``, the launch of a hands-off adapter (``HANDS_OFF``): its command only hands the
    session to a harness daemon, so a cap on the scope would bound the client and nothing else. Returns the exit code
    (124 on timeout)."""
    if _scope_available():
        unit = f"aimost-wake-{re.sub(r'[^A-Za-z0-9_-]', '_', name)}-{time.time_ns()}"
        cap = ["-p", f"MemoryMax={os.environ.get('AIMOST_WAKE_MEM', '4G')}", "-p", "MemorySwapMax=0"] if capped else []
        argv = ["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unit}"] + cap + ["--"] + argv
    try:
        with open(paths.inbox_dir() / "dispatch.log", "a") as logf:
            return subprocess.run(argv, cwd=cwd, timeout=timeout, env=env, stdin=subprocess.DEVNULL,
                                  stdout=logf, stderr=logf).returncode
    except subprocess.TimeoutExpired:
        return 124
    except OSError:
        return 127


_children: List["subprocess.Popen"] = []


def _reap() -> None:
    _children[:] = [c for c in _children if c.poll() is None]


_LISTED_NAMES = ("PATH", "PYTHONPATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "TZ", "TMPDIR", "SSH_AUTH_SOCK",
                 "DBUS_SESSION_BUS_ADDRESS", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "HTTP_PROXY", "HTTPS_PROXY",
                 "NO_PROXY")
_LISTED_PREFIXES = ("AIMOST_", "LC_", "XDG_")


def _names(value: str) -> Tuple[Tuple[str, ...], Tuple[str, ...]]:
    """An owner's name list (commas or spaces; a trailing ``*`` is a prefix) → (exact names, prefixes)."""
    items = [x for x in re.split(r"[,\s]+", value or "") if x]
    return (tuple(x for x in items if not x.endswith("*")), tuple(x[:-1] for x in items if x.endswith("*") and x[:-1]))


def _hit(key: str, names: Tuple[str, ...], prefixes: Tuple[str, ...]) -> bool:
    return key in names or (bool(prefixes) and key.startswith(prefixes))


def _provider_env(known: Optional[Dict[str, object]] = None) -> Tuple[str, ...]:
    """The names and prefixes of the provider and credential variables of the adapters in use (the default one and those
    the registry names): what each adapter's ``PROVIDER_ENV`` says. ``known`` maps names to modules the caller already
    loaded (not loaded again). The dispatcher knows no harness's names itself."""
    try:
        used = {_default_adapter()} | {str(e.get("adapter")) for e in wake_entries().values() if e.get("adapter")}
    except Exception:
        used = {"claude"}
    out: List[str] = []
    for a in sorted(used):
        try:
            m = (known or {}).get(a) or adapters.load(a)
            out += [x for x in (getattr(m, "PROVIDER_ENV", ()) or ()) if isinstance(x, str) and x]
        except adapters.AdapterError:
            continue
    return tuple(out)


def _adapter_drop_env(name: str, known: Optional[Dict[str, object]] = None) -> Tuple[str, ...]:
    """The variables the adapter of role ``name`` asks never to receive — its ``DROP_ENV`` (names or prefixes, matched
    in either case): a proxy the dispatcher's unit carries for another harness, say. Empty when the adapter declares
    none or does not load."""
    try:
        ent = wake_entries().get(name) or {}
        a = str(ent.get("adapter") or _default_adapter())
        m = (known or {}).get(a) or adapters.load(a)
        return tuple(x.upper() for x in (getattr(m, "DROP_ENV", ()) or ()) if isinstance(x, str) and x)
    except Exception:
        return ()


def launch_env(name: str, known: Optional[Dict[str, object]] = None) -> Dict[str, str]:
    """What every launch of an adapter gets, closed or detached, on every path (a scope, a transient unit, the plain
    child), by the owner's rule ``AIMOST_LAUNCH_ENV``: ``all`` (default) — the dispatcher's whole environment; ``listed`` —
    the bridge's own variables, the owner's session environment and ``AIMOST_LAUNCH_ENV_KEEP``. ``AIMOST_LAUNCH_ENV_DROP``
    removes names in ``all``. In both, the provider and credential variables of the adapters in use are never passed (the
    provider of a session is the role's settings), and neither are the variables the role's own adapter names in its
    ``DROP_ENV`` (even when a keep list names them); ``AIMOST_ROLE`` names the role, by which the resumed session's hook
    names its role. ``known``: adapter modules the caller has loaded, by name."""
    provider = _provider_env(known)
    if (os.environ.get("AIMOST_LAUNCH_ENV") or "all").strip() == "listed":
        kn, kp = _names(os.environ.get("AIMOST_LAUNCH_ENV_KEEP", ""))
        keep = {k: v for k, v in os.environ.items()
                if k in _LISTED_NAMES or k.upper() in _LISTED_NAMES or k.startswith(_LISTED_PREFIXES) or _hit(k, kn, kp)}
    else:
        dn, dp = _names(os.environ.get("AIMOST_LAUNCH_ENV_DROP", ""))
        keep = {k: v for k, v in os.environ.items() if not _hit(k, dn, dp)}
    keep = {k: v for k, v in keep.items() if not (provider and k.startswith(provider))}
    drop = _adapter_drop_env(name, known)
    if drop:
        keep = {k: v for k, v in keep.items() if not k.upper().startswith(drop)}
    keep["AIMOST_ROLE"] = name
    keep.update(_session_env(name, known))
    return keep


def _session_env(name: str, known: Optional[Dict[str, object]] = None) -> Dict[str, str]:
    """What a closed launch of the role needs to find its session: the bundled claude adapter's session that lives in
    a configuration directory other than the main ``~/.claude`` is resumed in that directory (its config dir variable).
    Empty when the session is in the main directory, the adapter is not the bundled claude one (a shadowing claude
    adapter is its own harness: the bridge reads no Claude stores for it), or the lookup fails."""
    try:
        ent = wake_entries().get(name) or {}
        if str(ent.get("adapter") or _default_adapter()) != "claude":
            return {}
        mod = (known or {}).get("claude") or adapters.load("claude")
        if getattr(mod, "__name__", "") != "aimost.adapters.claude":
            return {}
        from . import claude_store
        return claude_store.session_env(name)
    except Exception:
        return {}


def wake_detached(name: str, argv: List[str], cwd: str) -> int:
    """Start a detached launch (a fire-and-forget adapter, or one declaring ``WAKE_DETACHED``) and do not await it: no
    exit code to judge, no timeout (the inbox cursor is the verdict). With a user systemd it is a transient unit with
    the same memory cap (a detached launch cannot ride ``systemd-run --scope``, which stays attached to the
    dispatcher); the return code is only that of the hand-off — 0 enqueued/started, 124 the hand-off did not answer
    (the unit may be queued: the caller does not launch again), 127 not startable."""
    env = launch_env(name)
    if _scope_available():
        unit = f"aimost-wake-{re.sub(r'[^A-Za-z0-9_-]', '_', name)}-{time.time_ns()}"
        argv = ["systemd-run", "--user", "--quiet", "--collect", f"--unit={unit}", f"--working-directory={cwd}"] + \
            [f"--setenv={k}={v}" for k, v in sorted(env.items())] + \
            ["-p", f"MemoryMax={os.environ.get('AIMOST_WAKE_MEM', '4G')}", "-p", "MemorySwapMax=0", "--"] + argv
        try:
            return subprocess.run(argv, stdin=subprocess.DEVNULL, capture_output=True, timeout=30).returncode
        except subprocess.TimeoutExpired:
            return 124
        except OSError:
            return 127
    _reap()
    try:
        with open(paths.inbox_dir() / "dispatch.log", "a") as logf:
            _children.append(subprocess.Popen(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, stdout=logf,
                                              stderr=logf, start_new_session=True))
        return 0
    except OSError:
        return 127


# ── per-role state ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _read(p: Path) -> List[str]:
    try:
        return p.read_text().split()
    except OSError:
        return []


# ── the decision log (``trace``): every helper swallows everything, none is on the path of a wake ────────────────────────
_wake_memo: Dict[str, tuple] = {}      # role → (code, first, last) of the batch already told; one skip per unread batch


def _range(box: inbox.Inbox) -> Optional[List[int]]:
    """The unread lines of the role: the line after the cursor to the last one."""
    last = len(box._lines())
    return [box.cursor() + 1, last] if last > box.cursor() else None


def _skip(box: inbox.Inbox, reason: str, **data: object) -> None:
    """A wake the dispatcher did not make, with the reason — once per role and unread batch (the memo is by reason and
    range, so a five-second pass over the same batch writes nothing)."""
    try:
        rng = _range(box)
        key = (reason, tuple(rng or ()), data.get("source"))
        if _wake_memo.get(box.name) == key:
            return
        _wake_memo[box.name] = key
        trace.record("wake-skipped", src="dispatch", role=box.name, lines=rng, data=dict(data, reason=reason))
    except Exception:
        pass


def _sent(box: inbox.Inbox, kind: str, adapter: str, rc: Optional[int] = 0, result: Optional[str] = None) -> None:
    """A wake the dispatcher made: its kind, the adapter and how the call ended (never the command line). Held events that
    the opening of the hours hands over are named first (``released``, through the inbox's one writer)."""
    try:
        _wake_memo.pop(box.name, None)
        res = result or ("ok" if rc == 0 else "timeout" if rc == 124 else "failed")
        held = [i for i, e in box._visible() if e.get("held")] if box.hours_open() else []
        if held:
            box.trace_released(min(held), max(held), "dispatch")
        trace.record("wake-sent", src="dispatch", role=box.name, lines=_range(box),
                     data={"kind": kind, "adapter": adapter, "result": res})
    except Exception:
        pass


def _unread_hint(mode: str) -> Optional[dict]:
    """What the adapter that sent a nudge (mode ``message:<adapter>``) says an unread one may mean: its ``UNREAD_HINT``
    (``key`` for the decision log, ``text`` for the log line); None when it has none or does not load."""
    if not mode.startswith("message:"):
        return None
    try:
        h = getattr(adapters.load(mode[len("message:"):]), "UNREAD_HINT", None)
    except adapters.AdapterError:
        return None
    return h if isinstance(h, dict) and h.get("key") and h.get("text") else None


def _verdict(box: inbox.Inbox, mode: str, seconds: int, read: bool) -> None:
    try:
        kind = "launch" if mode.startswith("adapter:") else "message" if mode.startswith("message:") else mode
        d: Dict[str, object] = {"result": "read" if read else "not-read", "seconds": seconds, "kind": kind}
        h = None if read else _unread_hint(mode)
        if h:
            d["hint"] = str(h["key"])
        trace.record("wake-verdict", src="dispatch", role=box.name, data=d)
    except Exception:
        pass


def _write(p: Path, *fields) -> None:
    p.write_text(" ".join(str(x) for x in fields) + "\n")


def armed(box: inbox.Inbox, mode: str) -> None:
    # a launch still waiting for its verdict is judged by the cursor now, before this one overwrites it: with events
    # outpacing the window every launch would otherwise lose its verdict, and the streak never grows
    verify(box, final=True)
    _write(box.dir / f"{box.name}.verify", int(time.time()), box.cursor(), mode)


def verify(box: inbox.Inbox, final: bool = False) -> None:
    """Did the wake land: only a moved cursor proves it (a launched ``claude -p`` may be held by the permission mode).
    The verdict of a fire-and-forget adapter launch (mode ``adapter:<name>``) also feeds the failure streak — for it the
    cursor is the only evidence."""
    vf = box.dir / f"{box.name}.verify"
    v = _read(vf)
    if not v:
        return
    t0, cur0, mode = int(v[0]), int(v[1]) if len(v) > 1 else 0, v[2] if len(v) > 2 else "?"
    age = int(time.time()) - t0
    fed = mode.startswith("adapter:")
    shown = "adapter" if fed else "message" if mode.startswith("message:") else mode
    if box.cursor() > cur0:
        log(f"wake {box.name} — read within {age} s ({shown})")
        _verdict(box, mode, age, True)
        vf.unlink(missing_ok=True)
        if fed:
            _feed_streak(box, mode[len("adapter:"):], True)
    elif final or age >= _env_f("AIMOST_WAKE_VERIFY_S", 300):
        held = _held(mode[len("adapter:"):], box.name) if fed else None
        if held:   # the harness refused the resume because the session is open elsewhere: live, not a failed wake
            log(f"wake {box.name} — not read within {age} s: the session {held} is held by another process (an open "
                "terminal or app); the events stay unread, not a failed wake")
            _verdict(box, mode, age, False)
            vf.unlink(missing_ok=True)
            return
        # a message wake can also die silently in the receiver: the adapter that sent it may know why
        h = _unread_hint(mode)
        hint = f" — {h['text']}" if h else ""
        log(f"wake {box.name} — NOT read within {age} s ({shown}): the wake did not land{hint}")
        _verdict(box, mode, age, False)
        vf.unlink(missing_ok=True)
        if fed:
            _feed_streak(box, mode[len("adapter:"):], False)


def settle(box: inbox.Inbox) -> None:
    """A resume of a liveness adapter, judged once a settle time later (``AIMOST_WAKE_SETTLE_S``, 60 s) on the first pass
    after it: the adapter's ``live`` says ``none`` and the cursor has not moved — the session was stopped at once, a
    resume failure reported now (``_gone``). A live session (idle, busy, waiting), a cursor that moved, or a query that
    does not answer is no verdict of death: the check window (``verify``) judges as before."""
    sf = box.dir / f"{box.name}.settle"
    v = _read(sf)
    if len(v) < 3:
        if v:
            sf.unlink(missing_ok=True)
        return
    try:
        t0, cur0, aname = int(v[0]), int(v[1]), v[2]
    except ValueError:
        sf.unlink(missing_ok=True)
        return
    if box.cursor() > cur0:
        sf.unlink(missing_ok=True)
        wake_ok(box.name, "resume")
        return
    if time.time() - t0 < _env_f("AIMOST_WAKE_SETTLE_S", 60):
        return
    sf.unlink(missing_ok=True)
    try:
        mod = adapters.load(aname)
        if not adapters.has_live(mod):
            return
        st = adapters.bounded(mod.live, wake_timeout(), "live()", box.name)
    except (Exception, SystemExit):
        return   # no answer: no verdict
    if st in ("idle", "busy", "waiting"):
        wake_ok(box.name, "resume")
    elif st == "none":
        _gone(box, mod, aname, int(time.time()) - t0)


def _gone(box: inbox.Inbox, mod, aname: str, seconds: int) -> None:
    """A role that could not start: the resume is a failure of the streak and is reported at once — in the thread of
    every unread chat post, from the role's own bot, and in a DM to the owner with the adapter's start hint; a role
    without a bot of its own tells the owner through the relay. Said once per batch of events (a mark with the line count),
    so the retries every ``AIMOST_RESUME_RETRY_S`` stay silent until something new arrives."""
    name = box.name
    n, total = box.count(), len(box._lines())
    log(f"wake {name} — resume ({aname}) did not start: no live session {seconds} s later and the inbox is unread")
    try:
        trace.record("wake-verdict", src="dispatch", role=name, data={"result": "gone", "seconds": seconds, "kind": "launch"})
    except Exception:
        pass
    (box.dir / f"{name}.verify").unlink(missing_ok=True)   # this verdict stands for the window's
    wake_failed(name, "resume", box, n)
    mark = box.dir / f"{name}.gone"
    done = _read(mark)
    if done and total <= int(done[0] if done[0].isdigit() else 0):
        return
    unread = [e for _, e in box._visible()]
    chat = [e for e in unread if e.get("via") and (e.get("thread") or e.get("post"))]
    first = (chat or unread or [{}])[0]
    who = str(first.get("from") or first.get("role") or "someone")
    said = " ".join(str(first.get("text") or "").split())
    said = said[:120] + ("…" if len(said) > 120 else "")
    hint = os.environ.get("AIMOST_WAKE_HINT") or adapters.hint_of(mod, name)
    text = (f"✋ {name} could not start: its session was stopped right after the dispatcher resumed it, "
            f"{n} unread in the inbox. The post it could not answer — {who}: “{said}”. "
            f"Start it by hand: {hint.replace('{role}', name)}.")
    if connections.has_bot(name):
        roots: Dict[str, str] = {}
        for e in chat:
            roots.setdefault(str(e.get("thread") or e.get("post")), str(e["via"]))
        for root, via in roots.items():
            try:
                r = subprocess.run(post_argv() + ["--via", via, "--thread", root, "--plain",
                                                  f"{name} could not start — its owner is told"],
                                   capture_output=True, timeout=30, env=dict(os.environ, AIMOST_ROLE=name))
                if r.returncode != 0:
                    log(f"wake {name}: the reply in thread {root[:8]} did not go out")
            except (OSError, subprocess.TimeoutExpired):
                log(f"wake {name}: the reply in thread {root[:8]} did not go out")
        _alert_owner(name, box, text, key=f"gone:{name}")
    else:
        try:
            sent = _dm_owner(text, key=f"gone:{name}")
        except Exception:
            sent = False
        if not sent:
            log(f"wake {name}: the DM to the owner did not go out (no relay bot answered)")
    _write(mark, total)


def _held(aname: str, name: str) -> Optional[str]:
    """The session the adapter's last launch found held by another process (its optional ``held(name)``), or None —
    also when the adapter has none, does not load, raises or does not answer."""
    try:
        fn = getattr(adapters.load(aname), "held", None)
        if not callable(fn):
            return None
        got = adapters.bounded(fn, wake_timeout(), "held()", name)
    except (Exception, SystemExit):
        return None
    return str(got) if got else None


def _feed_streak(box: inbox.Inbox, aname: str, read: bool) -> None:
    try:
        mod = adapters.load(aname)
    except adapters.AdapterError:
        return
    adapters.feed_streak(box, mod, read, box.count())


def wake_prompt(name: str, n: int) -> str:
    return (f"{turn_origin.WAKE_PREFIX} {name}: {n} new in the inbox. Read them with `aimost inbox unread {name} --ack` and "
            f"answer in the thread of each event (`AIMOST_ROLE={name} aimost post --via <via> --thread <thread> …`).")


def command_argv(text: str) -> List[str]:
    """A command given in a setting: its words in shell quoting. On Windows a backslash there is a path separator, not an
    escape, and the path of a program as it stands (with its spaces) is that program."""
    if os.name != "nt":
        return shlex.split(text)
    if os.path.isfile(text):
        return [text]
    return [w[1:-1] if len(w) > 1 and w[0] == w[-1] and w[0] in "'\"" else w for w in shlex.split(text, posix=False)]


def post_argv() -> List[str]:
    b = os.environ.get("AIMOST_POST_BIN")
    return command_argv(b) if b else [sys.executable, "-m", "aimost", "post"]


def orphan(box: inbox.Inbox, n: int, why: str, hint: Optional[str] = None, reason: str = "nobody") -> None:
    """Events wait and nobody can be woken — one owner notice from the role's bot (no bot or connection — log only)."""
    log(f"wake {box.name} ({n}): nobody to wake — {why}")
    _skip(box, reason)
    via = _last_via(box)
    if not via:
        return
    # the owner's own words about starting win over the adapter's hint
    hint = os.environ.get("AIMOST_WAKE_HINT") or hint or \
        "`claude -n {role}` in its directory, or `aimost wake add {role}`"
    text = (f"✋ {box.name}: {n} unread in the inbox, but there is nobody to wake — {why}. Start it: "
            + hint.replace("{role}", box.name) + ".")
    try:
        notices.tell(f"nobody:{box.name}", text, via=via, role=box.name)
    except Exception as e:
        log(f"wake {box.name}: the DM to the owner did not go out: {type(e).__name__}: {e}")


def _close_role_notices(name: str, box: Optional[inbox.Inbox] = None) -> None:
    """A role's standing notices whose cause is no longer seen: it is live or woken, read its inbox, or got one session."""
    for key in (f"nobody:{name}", f"ambiguous:{name}", f"gone:{name}"):
        notices.close(key)
    notices.close_prefix(f"alert:{name}:")
    if box is not None:
        try:
            (box.dir / f"{name}.ambiguous").unlink(missing_ok=True)
        except OSError:
            pass


def _last_via(box: inbox.Inbox) -> str:
    via = ""
    for _, e in box._events(max(0, len(box._lines()) - 50), len(box._lines())):
        via = str(e.get("via") or via)
    return via


# ── failure streak ───────────────────────────────────────────────────────────────────────────────────────────────────
def _streaks() -> dict:
    try:
        return json.loads((paths.private_dir(paths.inbox_dir()) / "wake-failures.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_alerted_in_pass: set = set()   # the roles the owner was already told, in this pass, that events are not delivered
_pending_courier: dict = {}     # name -> (box, kind, streak, note): a courier alert waits for the end of the pass


def wake_ok(name: str, kind: str) -> None:
    st = _streaks()
    if st.pop(f"{name}{kind}", None) is not None:
        _save_streaks(st)
    notices.close(f"alert:{name}:{kind}")
    notices.close(f"gone:{name}")
    notices.close(f"nobody:{name}")


def wake_failed(name: str, kind: str, box: inbox.Inbox, n: int, note: str = "", adapter: str = "") -> None:
    """One failure is ordinary and stays in the log; a streak of the same kind is a defect — one DM per streak: from the
    role's bot, or, when it cannot speak (no connection named, the post failed), the relay DM of the registry alerts.
    ``note`` is added to the alert text (the adapter's word on why its nudge broke), ``adapter`` names the adapter whose
    nudge it is."""
    key = f"{name}{kind}"
    st = _streaks()
    rec = st.setdefault(key, {"streak": 0, "alerted": 0})
    rec["streak"] += 1
    now = time.time()
    if rec["streak"] >= int(_env_f("AIMOST_WAKE_ALERT_N", 5)) and now - rec.get("alerted", 0) >= _env_f(
            "AIMOST_WAKE_ALERT_COOLDOWN_S", 3600):
        if kind == "courier":
            # whether the model messenger really delivers is known only when the pass is over: the alert waits for it
            _pending_courier[name] = (box, key, rec["streak"], note, adapter)
        elif name in _alerted_in_pass:   # not stamped: nothing was sent
            log(f"ALERT wake {name}: {rec['streak']} failures in a row ({kind}) — events are not delivered")
            log(f"wake {name}: no second alert in this pass (the first one covers it)")
        else:
            rec["alerted"] = now
            _alerted_in_pass.add(name)
            _pending_courier.pop(name, None)   # "events are not delivered" says more than "the courier is at fault"
            log(f"ALERT wake {name}: {rec['streak']} failures in a row ({kind}) — events are not delivered")
            _alert_owner(name, box, _alert_text(name, kind, rec["streak"], note, adapter), key=f"alert:{name}:{kind}")
    _save_streaks(st)


def _flush_courier_alerts() -> None:
    """The end of a pass: a courier alert whose role had no worse alert in the pass goes out and is stamped."""
    pending = dict(_pending_courier)
    _pending_courier.clear()
    for name, (box, key, streak, note, adapter) in pending.items():
        if name in _alerted_in_pass:
            continue
        st = _streaks()
        rec = st.setdefault(key, {"streak": streak, "alerted": 0})
        rec["alerted"] = time.time()
        _save_streaks(st)
        log(f"ALERT wake {name}: {streak} failures in a row (courier) — the way of the nudge is at fault"
            + (f", {note}" if note else ""))
        _alert_owner(name, box, _alert_text(name, "courier", streak, note, adapter), key=f"alert:{name}:courier")


def _alert_text(name: str, kind: str, streak: int, note: str, adapter: str = "") -> str:
    if kind == "courier":
        text = (f"🔁 {name}: the way of the {adapter or 'adapter'} nudge ({kind}) has failed {streak} in a row; "
                "details in dispatch.log.")
    else:
        text = (f"🔁 {name}: the dispatcher's wake ({kind}) has failed {streak} in a row — unread events "
                "are not delivered. Check the harness, the wake registry and the wake environment; details in dispatch.log.")
    return text + (f" {note[:1].upper()}{note[1:]}." if note else "")


def _alert_owner(name: str, box: inbox.Inbox, text: str, key: str = "", now: Optional[float] = None) -> bool:
    """An owner notice from the role's bot first (it needs a connection named by the role's last event); when it cannot
    speak, the relay notice — an alert is never left only in the log. Whether it went out."""
    key = key or f"alert:{name}"
    sent = False
    via = _last_via(box)
    if via:
        try:
            notices.tell(key, text, via=via, role=name, now=now)
            sent = True
        except Exception as e:
            log(f"wake {name}: the notice through {via}: {type(e).__name__}: {e}")
    if not sent:
        try:
            sent = _dm_owner(text, key=key, now=now)
        except Exception:
            sent = False
    if not sent:
        log(f"wake {name}: the alert did not go out (the role's bot cannot speak and no relay bot answered)")
    return sent


def _save_streaks(st: dict) -> None:
    d = paths.private_dir(paths.inbox_dir())
    try:
        tmp = d / "wake-failures.json.tmp"
        tmp.write_text(json.dumps(st), encoding="utf-8")
        tmp.replace(d / "wake-failures.json")
    except OSError:
        pass


def _mode(name: str) -> str:
    return inbox.mode_of(name)[0]


# ── one pass ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def pass_once() -> None:
    try:
        _pass_once()
    finally:
        _flush_courier_alerts()


def _pass_once() -> None:
    d = paths.inbox_dir()
    if not d.is_dir():
        return
    _reap()
    _alerted_in_pass.clear()
    _reminders()
    try:
        notices.sweep()
    except Exception as e:
        log(f"notices: sweep failed: {type(e).__name__}: {e}")
    rows = _session_list()
    from . import services
    if rows is None:
        pass   # the roles of that harness are left alone by their own `live` (None), the pass goes on for the rest
    elif rows or services.served():
        for fn in ("status_sync", "waiting_notify"):
            try:
                getattr(activity, fn)(rows)
            except Exception:
                pass
    wl, unknown, unreadable = _load_registry()
    served = services.served()
    with claude_store.one_pass():   # admission and the adapter's find ask for the same role: one lookup a role
        _mirrors(wl)
        _roles(d, wl, unknown, unreadable, served, rows)


def _mirrors(wl: Dict[str, dict]) -> None:
    """Mirror cards of terminal questions (questions spec): the open questions of a role whose session is gone are
    cancelled, late cards adopted or closed. A role's liveness is its adapter's ``live``; no answer — left alone."""
    from . import mirror

    def live(name: str) -> Optional[str]:
        entry = wl.get(name) or {}
        if entry.get("argv") is not None:
            return None
        try:
            mod = adapters.load(str(entry.get("adapter") or _default_adapter(say=False)))
        except adapters.AdapterError:
            return None
        if not adapters.has_live(mod):
            return None
        try:
            return adapters.bounded(mod.live, wake_timeout(), "live()", name)
        except (Exception, SystemExit):
            return None
    try:
        mirror.pass_once(live)
    except Exception as e:
        log(f"mirror: pass failed: {type(e).__name__}: {e}")


def _in_dialog(box: inbox.Inbox) -> bool:
    """The session has an open terminal question: it sits in the question dialog, where typed text would land in the
    dialog's "Other" — no wake and no nudge is typed into its pane (questions spec)."""
    from . import mirror
    try:
        if mirror.open_dialogs(box.name):
            _skip(box, "terminal-question")
            return True
    except Exception:
        pass
    return False


def _roles(d: Path, wl: Dict[str, dict], unknown: Set[str], unreadable: bool, served: dict,
           rows: Optional[list]) -> None:
    for f in sorted(d.glob("*.jsonl")):
        name = f.stem
        try:
            box = inbox.Inbox(name)
        except inbox.InboxError:
            continue
        verify(box)
        settle(box)
        n = box.count()
        if n <= 0:
            _wake_memo.pop(name, None)
            _close_role_notices(name, box)
            continue
        if name in served or name in unknown:   # a served role reads its own inbox; an unknown-field entry was told
            _close_role_notices(name, box)
            _skip(box, "served" if name in served else "unknown-fields")
            continue
        try:
            _one(box, n, rows, wl.get(name) or {"listed": False, "model": None, "cmd": None,
                                              "unreadable": unreadable})
        except Exception as e:   # one role's failure must not stop the pass for the others
            _role_bug(box, n, e)


def _reminders() -> None:
    """Fire the due reminders (their inboxes are then handled by this pass as any), and tell the owner of the unread."""
    from . import reminders
    try:
        for f in reminders.fire_due(log=log):
            log(f"reminder {f['role']} {f['id']} fired" + (f", {int(f['late_s'] // 60)} min late" if f["late_s"] >= 60 else ""))
    except Exception as e:
        log(f"reminders: firing failed — {type(e).__name__}: {e}")
    try:
        for role, f in reminders.unread_reports():
            key = f"reminder:{role}:{f.get('key') or f.get('id')}"
            if _alert_owner(role, inbox.Inbox(role), reminders.unread_text(role, f), key=key):
                reminders.reported(role, str(f.get("key")))
                log(f"reminder {role} {f.get('id')}: unread, the owner was told")
                trace.record("reminder-unread", src="dispatch", role=role, line=f.get("line"), data={"id": f.get("id")})
            else:
                log(f"reminder {role} {f.get('id')}: unread, the report did not go out — tried again later")
    except Exception as e:
        log(f"reminders: the unread check failed — {type(e).__name__}: {e}")


def _session_list() -> Optional[list]:
    """The rows of the default adapter's ``sessions()`` — what the bot status, the waiting reminder, the
    ``chat`` default and the ``cli`` refusal read. [] when that adapter has no ``sessions`` (a shape: none of those);
    None when it did not answer."""
    try:
        return adapters.sessions_of(adapters.load(_default_adapter()), wake_timeout())
    except (Exception, SystemExit):
        return None


_told: Set[str] = set()


def _told_once(key: str, msg: str) -> None:
    if key not in _told:
        _told.add(key)
        log(msg)


def _default_adapter(say: bool = True) -> str:
    """The adapter of an unlisted role and of an entry that names none: ``AIMOST_DEFAULT_ADAPTER``, ``claude`` when it
    is not set — or when it names an adapter that does not load (said in the log once)."""
    name = (os.environ.get("AIMOST_DEFAULT_ADAPTER") or "").strip()
    if not name or name == "claude":
        return "claude"
    try:
        adapters.load(name)
    except adapters.AdapterError as e:
        if say:
            _told_once(f"adapter:{name}", f"AIMOST_DEFAULT_ADAPTER={name!r} does not load ({e}) — using claude")
        return "claude"
    return name


def _default_relaunch(say: bool = True) -> str:
    """The ``relaunch`` of an entry that sets none: ``AIMOST_DEFAULT_RELAUNCH`` (``on``, ``warn``, ``off``); ``warn``
    when it is not set or is anything else (said in the log once). Never applied to an unlisted role."""
    v = (os.environ.get("AIMOST_DEFAULT_RELAUNCH") or "").strip()
    if not v:
        return "warn"
    if v not in ("on", "warn", "off"):
        if say:
            _told_once(f"relaunch:{v}", f"AIMOST_DEFAULT_RELAUNCH={v!r} is not on, warn or off — read as warn")
        return "warn"
    return v


def known(role: str) -> dict:
    """What the bridge knows of ``role`` and whether a closed session of it would be resumed — reading only: no file is
    written (nothing is logged, no owner is told), nothing is launched. Keys: ``role``, ``inbox``, ``in_registry``,
    ``relaunch`` (the entry's, default applied; None when not in the registry), ``adapter``, ``has_resume_session``
    (the adapter's ``find``, bounded; None when it has none, raised or did not answer), ``live`` (the adapter's ``live``,
    bounded the same way and muted — ``idle``|``busy``|``waiting``|``none``; None when it has none, raised, hung or
    answered otherwise), ``wakes_closed``, and ``hint``
    (the adapter's start hint, for the text form)."""
    from . import wake_registry
    inbox.valid_name(role)
    aname, rel = _default_adapter(False), _default_relaunch(False)
    r = wake_registry.load(paths.wake_list(), {"adapter": aname, "relaunch": rel})
    entry = None if r.error else r.entries.get(role)
    adapter = str((entry or {}).get("adapter") or aname)
    relaunch = str((entry or {}).get("relaunch") or "warn") if entry is not None else None
    resume: Optional[bool] = None
    live: Optional[str] = None
    hint = ""
    mod = None
    try:
        mod = adapters.load(adapter)
        hint = adapters.hint_of(mod, role)
        fn = getattr(mod, "find", None)
        if callable(fn):
            resume = bool(adapters.bounded(fn, wake_timeout(), "find()", role))
    except (Exception, SystemExit):
        resume = None
    if mod is not None and adapters.has_live(mod):
        def ask():
            with muted():   # the adapter's live may log a note of its own: this command writes nothing
                return mod.live(role)
        try:
            got = adapters.bounded(ask, wake_timeout(), "live()")
            live = got if got in ("idle", "busy", "waiting", "none") else None
        except (Exception, SystemExit):
            live = None
    return {"role": role, "inbox": (paths.inbox_dir() / f"{role}.jsonl").is_file(), "in_registry": entry is not None,
            "relaunch": relaunch, "adapter": adapter, "has_resume_session": resume,
            "live": live, "wakes_closed": entry is not None and relaunch == "on" and resume is True, "hint": hint}


def _role_bug(box: inbox.Inbox, n: int, e: Exception) -> None:
    """A bug while handling one role: one log line, a streak failure, and the wake floor stamped — so it is not repeated
    every 5-second pass (nor a DM sent before the failure repeated)."""
    name = box.name
    log(f"wake {name}: failed — {type(e).__name__}: {' '.join(str(e).split())[:200]}")
    try:
        w = _read(box.dir / f"{name}.woke")
        _write(box.dir / f"{name}.woke", int(w[0]) if w else 0, int(time.time()))
        wake_failed(name, "internal", box, n)
    except Exception:
        pass


def _hourly(p: Path) -> bool:
    """True (and stamps the file) when the note behind ``p`` was not made within the last hour."""
    try:
        if time.time() - p.stat().st_mtime < 3600:
            return False
    except OSError:
        pass
    p.touch()
    return True


def _open_roots(role: str) -> Set[Tuple[str, str]]:
    """(connection, thread) of the role's open questions: the question's thread and the card's own post. A registry that
    cannot be read opens none — the owner's words beside a question then wake nobody, the other waking kinds still do."""
    try:
        return {(str(r.get("via")), str(t)) for r in askstore.open_asks(role)
                for t in (r.get("thread"), r.get("post")) if t}
    except Exception:
        return set()


def _peer_lines(box: inbox.Inbox) -> List[int]:
    """Line numbers of the unread local peer events: kind ``message`` (or none), no ``via`` (put on this machine by
    another session — a chat event carries the connection), not held; and every ``reminder`` and ``answer``, with or
    without ``via`` — the session asked in chat because nobody sat at its terminal, and waits for that answer (one its
    dialog already told is not among ``_visible``). So do the owner's words (``message``, ``question``) in the thread of a
    question the role has open: a person often answers with words. A card at the root of a channel or a direct message is
    itself the root of its thread, so its post id counts too. The question registry is read only when such words are
    there."""
    asked: Optional[Set[Tuple[str, str]]] = None
    out = []
    for i, e in box._visible():
        kind, via = e.get("kind", "message"), e.get("via")
        if e.get("held"):
            continue
        if kind in ("reminder", "answer") or (kind == "message" and not via):
            out.append(i)
        elif kind in ("message", "question") and e.get("role") == "owner" and via and e.get("thread"):
            if asked is None:
                asked = _open_roots(box.name)
            if (str(via), str(e["thread"])) in asked:
                out.append(i)
    return out


def _floor(box: inbox.Inbox, last: int, now: int) -> bool:
    """The wake floor holds: less than AIMOST_WAKE_MIN_S since the last wake, and the session has not read its inbox since
    that wake. The floor keeps an unread nudge from being repeated; a session that read the wake and went idle is woken
    for the next event at once — the owner waits for an answer, not for a timer."""
    if now - last >= _env_f("AIMOST_WAKE_MIN_S", 120):
        return False
    try:
        return int(box._f(".cursor").stat().st_mtime) <= last   # a read in the wake's own second is not after it
    except OSError:
        return True


def _cli_peer_wake(box: inbox.Inbox, peers: List[int], ask, source: str = "") -> None:
    """A `cli` session with unread events of ``_peer_lines``: woken only when it is live and idle — never launched, resumed or
    reported as an orphan (a hand-started session that is closed is normal). ``ask(prev, now)`` is the role's adapter's
    ``live`` with the adapter and its name (``silent`` when it did not answer; the skip is already recorded)."""
    name = box.name
    w = _read(box.dir / f"{name}.woke")
    prev, last = (int(w[0]) if w else 0), (int(w[1]) if len(w) > 1 else 0)
    now = int(time.time())
    if _floor(box, last, now) or max(peers) <= prev:
        return
    st, mod, aname = ask(prev, now)
    if st == "silent":
        return
    if st == "none":
        if _hourly(box.dir / f"{name}.cli-log"):
            log(f"{name}: cli, {len(peers)} unread peer message(s), answer(s) or words beside a question, no live session — leaving it alone")
        _skip(box, "cli-no-live", source=source)
        return
    if st == "waiting":
        _skip(box, "waiting")
        return
    if st == "busy":
        _skip(box, "busy")
        return
    if _in_dialog(box):
        return
    _nudge_idle(box, len(peers), mod, aname, prev, len(box._lines()), now, box.dir / f"{name}.woke")


def _one(box: inbox.Inbox, n: int, rows: Optional[list], entry: dict) -> None:
    name = box.name
    if quiet.is_quiet(name):
        _skip(box, "quiet")
        return  # the session compacts itself: no nudge, no resume — its messages wait for the next pass after it
    # A live role or background session in auto is chat while it is so: an idle one never runs its hook, so the
    # adapter's rows give the fact. Nothing is written — the owner's mode file is the owner's.
    mode, mode_source = inbox.mode_of(name, background=is_background(name, rows or []))   # once per pass: each call reads the registry
    if mode == "cli":
        notices.close(f"nobody:{name}")
        peers = _peer_lines(box)
        if peers:
            _cli_peer_wake(box, peers, lambda prev, now: _ask_live(box, n, entry, prev, now), mode_source)
            return
        cl = box.dir / f"{name}.cli-log"
        try:
            fresh = time.time() - cl.stat().st_mtime < 3600
        except OSError:
            fresh = False
        if not fresh:
            log(f"{name}: cli, {n} in the inbox — not waking")
            cl.touch()
        _skip(box, "mode-cli", source=mode_source)
        return
    total = len(box._lines())
    w = _read(box.dir / f"{name}.woke")
    prev, last, wmode = (int(w[0]) if w else 0), (int(w[1]) if len(w) > 1 else 0), (w[2] if len(w) > 2 else "")
    now = int(time.time())
    woke = box.dir / f"{name}.woke"
    if _floor(box, last, now):
        return
    cmd = entry.get("argv")   # a black-box entry: its own command, no liveness, no adapter
    registered = bool(entry.get("listed"))   # an adapter entry of the registry
    aname = str(entry.get("adapter") or _default_adapter())
    mod = None
    if cmd is None:
        try:
            mod = adapters.load(aname)   # an unlisted role is a session of the default harness: the same lookup
        except adapters.AdapterError:
            mod = None   # `adapters.attempt` names it in the log and feeds the streak
    # a role of an adapter without liveness is treated closed
    has_live = mod is not None and adapters.has_live(mod)
    if cmd is None and has_live and _ambiguous(box, mod, aname, total):
        return   # two live sessions carry the name: none is woken, the owner was told which is which
    if cmd is not None or not has_live:
        st = "none"
    else:
        st = _adapter_live(box, n, mod, aname, prev, now)
    if st == "silent":
        return   # a harness whose liveness query is silent waits for the next pass; `_adapter_live` told it
    # an adapter that does not load cannot say whether it has liveness: only an explicit `off` is still honoured for it
    broken_off = registered and cmd is None and mod is None and entry.get("relaunch") == "off"
    relaunch = str(entry.get("relaunch") or "warn") if (registered and (has_live or broken_off)) else "on"
    if total <= prev:
        # the 15-minute resume floor is for harnesses that report their end; a fire-and-forget role is re-fired only per
        # batch of new events
        if not (cmd is None and registered and has_live and relaunch == "on" and st == "none"
                and (wmode != "resume" or now - last >= _env_f("AIMOST_RESUME_RETRY_S", 900))):
            return
    if st == "waiting" and cmd is None:
        notices.close(f"nobody:{name}")
        _skip(box, "waiting")
        return
    if cmd is not None:
        notices.close(f"nobody:{name}")
        env = dict(os.environ, AIMOST_WAKE_ROLE=name, AIMOST_WAKE_COUNT=str(n), AIMOST_WAKE_PROMPT=wake_prompt(name, n))
        rc = wake_run(name, [str(x) for x in cmd], cwd=os.path.expanduser("~"), timeout=60, env=env)
        if rc == 0:
            log(f"wake {name} ({n}) — own command")
            wake_ok(name, "cmd")
            _sent(box, "cmd", "cmd", 0)
            _write(woke, total, now)
            armed(box, "cmd")
        else:
            log(f"wake {name} — own command failed (code {rc}), retry on the next pass")
            wake_failed(name, "cmd", box, n)
            _sent(box, "cmd", "cmd", rc)
            _write(woke, prev, now)
        return
    if st != "none" and not callable(getattr(mod, "nudge", None)):
        notices.close(f"nobody:{name}")
        return   # a live session of a harness with no nudge: its own hooks deliver
    if st == "busy":
        notices.close(f"nobody:{name}")
        _skip(box, "busy")
        return
    if st == "idle":
        notices.close(f"nobody:{name}")
        if _in_dialog(box):
            return
        _nudge_idle(box, n, mod, aname, prev, total, now, woke)
        return
    # nobody alive: launch through the entry's adapter as `relaunch` allows, or tell the owner
    if not registered:
        if entry.get("unreadable"):   # the registry's alert is the one signal; "not in the list" would be a wrong reason
            return
        orphan(box, n, "it is not in the wake list", _default_hint(name))
        _write(woke, total, now, "orphan")
        return
    if (has_live or broken_off) and relaunch != "on":
        if relaunch == "off":   # the owner chose this silence: no DM, no hint asked, the log says so once an hour
            notices.close(f"nobody:{name}")
            if _hourly(box.dir / f"{name}.relaunch-log"):
                log(f"{name}: closed, {n} in the inbox — relaunch is off for it, leaving it alone")
            _skip(box, "relaunch-off")
            return
        # warn: nothing launched, the owner told once per batch of new events (never by a timer)
        orphan(box, n, "its session is closed and the registry does not let the dispatcher resume it "
                       "(`relaunch` is not `on` for the entry; `aimost wake add " + name + " --relaunch on` lets it)",
               adapters.hint_of(mod, name), reason="relaunch-warn")
        _write(woke, total, now, "orphan")
        return
    notices.close(f"nobody:{name}")
    plan = adapters.attempt(box, entry, n, adapters.owner_flags(_role_settings(name)), mod=mod)
    if plan.kind == "failed":   # logged and fed to the streak by `attempt`; retried on the next pass
        _skip(box, "adapter-error")
        _write(woke, prev, now)
        return
    if plan.kind == "nobody":
        orphan(box, n, "no session with this name exists", plan.hint)
        _write(woke, total, now, "orphan")
        return
    if plan.live and not plan.detached:
        hands_off = getattr(plan.module, "HANDS_OFF", False) is True
        unit = getattr(plan.module, "DAEMON_UNIT", None)
        if hands_off and isinstance(unit, str) and unit and _scope_available():
            from . import bgdaemon
            bgdaemon.ensure(unit, log)
        rc = wake_run(name, plan.argv, cwd=plan.cwd, timeout=wake_timeout(), env=launch_env(name, {aname: mod}), capped=not hands_off)
        notices.close(f"nobody:{name}")
        if rc == 0:
            log(f"wake {name} ({n}) — resume ({aname})")
            # the client's exit code proves nothing for a session the harness may stop at once: the settle check
            # (`settle`) is the verdict, and it ends or grows the streak
            _write(box.dir / f"{name}.settle", int(time.time()), box.cursor(), aname)
        elif rc == 124:   # a launch that never returns (no `--bg`): the adapter's defect, not the harness's
            log(f"wake {name} — resume ({aname}) timed out after {wake_timeout():g} s, the command did not return")
            wake_failed(name, adapters.KIND, box, n)
        else:
            log(f"wake {name} — resume ({aname}) failed")
            wake_failed(name, "resume", box, n)
        _sent(box, "resume", aname, rc)
        _write(woke, total, now, "resume")
        armed(box, "resume")
        return
    # fire-and-forget: started, not awaited — the cursor verdict (`verify`) is the whole proof
    notices.close(f"nobody:{name}")
    rc = wake_detached(name, plan.argv, plan.cwd)
    _sent(box, "launch", aname, rc)
    if rc in (0, 124):   # 124: the hand-off did not answer and the unit may be queued — never launched twice
        log(f"wake {name} ({n}) — {aname} launched detached" + (" (the hand-off did not answer in time)" if rc else ""))
        # a detached launch of an adapter with `live` (`WAKE_DETACHED`) keeps the resume floor: an unread batch is
        # launched again no more often than AIMOST_RESUME_RETRY_S (900 s), not on every pass; the settle check asks
        # its `live` once at AIMOST_WAKE_SETTLE_S, so a session that died at once is reported then, not at the window
        if plan.live:
            _write(box.dir / f"{name}.settle", int(time.time()), box.cursor(), aname)
        _write(woke, total, now, "resume" if plan.live else "launch")
        armed(box, f"adapter:{aname}")
    else:
        log(f"wake {name} — {aname} launch failed to start, retry on the next pass")
        wake_failed(name, adapters.KIND, box, n)
        _write(woke, prev, now)


def _when(v: object) -> str:
    try:
        return datetime.fromtimestamp(float(v)).strftime("%Y-%m-%d %H:%M")   # type: ignore[arg-type]
    except (TypeError, ValueError, OverflowError, OSError):
        return str(v)


def ambiguous_text(name: str, mine: List[dict], n: int) -> str:
    """The owner's message about a name that two live sessions carry: one line per session — its id, background or terminal,
    directory, start and last activity, as far as the adapter's rows give them — and which one to keep."""
    def active(r: dict) -> float:
        v = r.get("last_active_at")
        return float(v) if isinstance(v, (int, float)) else -1.0
    ordered = sorted(mine, key=active, reverse=True)
    lines = []
    for r in ordered:
        bits = [str(r.get("session_id") or "no id"), "background" if r.get("background") else "terminal"]
        if r.get("cwd"):
            bits.append(str(r["cwd"]))
        if r.get("started_at") is not None:
            bits.append(f"started {_when(r['started_at'])}")
        if r.get("last_active_at") is not None:
            bits.append(f"last active {_when(r['last_active_at'])}")
        lines.append("- " + " · ".join(bits))
    newest = ordered[0] if active(ordered[0]) >= 0 else None
    advice = (f"Keep {newest.get('session_id') or 'the first'} (active last) and stop the others." if newest
              else "Keep the one you work in and stop the others.")
    return (f"✋ {name}: {len(mine)} live sessions carry this name, so nothing is woken — a message could reach the wrong "
            f"one. {n} unread wait in the inbox; a live session reads them on its next turn.\n" + "\n".join(lines)
            + "\n" + advice)


def _ambiguous(box: inbox.Inbox, mod, aname: str, total: int) -> bool:
    """More than one current live session of the adapter named after the role (a superseded row does not count, dropped
    by ``sessions_of``): True — nothing is nudged or resumed, the decision log says ``ambiguous``, and the owner gets one
    message from the role's bot per batch of new events. An adapter without ``sessions()`` cannot tell (False); neither
    can one that does not answer."""
    name = box.name
    rows = adapters.sessions_of(mod, wake_timeout())
    mine = [r for r in rows or [] if r.get("name") == name]
    if len(mine) < 2:
        mark = box.dir / f"{name}.ambiguous"
        if mark.exists():
            mark.unlink(missing_ok=True)
            notices.close(f"ambiguous:{name}")
        return False
    _skip(box, "ambiguous")
    mark = box.dir / f"{name}.ambiguous"
    notices.close(f"nobody:{name}")
    done = _read(mark)
    if done and done[0].isdigit() and total <= int(done[0]):
        return True
    log(f"wake {name} — {len(mine)} live sessions carry the name, none is woken ({aname}); the owner is told")
    _alert_owner(name, box, ambiguous_text(name, mine, box.count()), key=f"ambiguous:{name}")
    _write(mark, total)
    return True


def _role_settings(name: str) -> str:
    """The ``--settings`` file the owner's resolver (``AIMOST_WAKE_SETTINGS``) names for a role, or empty — for the launches
    that talk to a provider (the model messenger and the closed-session ones), never for the courier."""
    if not os.environ.get("AIMOST_WAKE_SETTINGS"):
        return ""
    try:
        r = subprocess.run(command_argv(os.environ["AIMOST_WAKE_SETTINGS"]) + [name], capture_output=True,
                           text=True, timeout=10)
        return r.stdout.strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def nudge_text(name: str, n: int) -> str:
    """The line a nudge carries to a live idle session (the turn-origin prefix marks it as the bridge's wake)."""
    return f"{turn_origin.WAKE_PREFIX} {name}: {n} new in inbox — /inbox"


def _accepts_fallback(fn) -> bool:
    try:
        params = inspect.signature(fn).parameters
    except (TypeError, ValueError):
        return False
    return "fallback" in params or any(p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values())


def _ask_nudge(box: inbox.Inbox, n: int, mod, aname: str, text: str, fallback: bool, prev: int, now: int
               ) -> Optional[Tuple[str, str]]:
    """The adapter's ``nudge``, bounded and never fatal: ``(verdict, note)`` with the verdict ``ok``, ``target`` or
    ``fault``; None when it raised, hung or answered nothing known — logged in one line and counted as an ``adapter``
    failure of this role, the wake floor stamped so the repeat is spaced."""
    name = box.name
    kw = {"fallback": True} if fallback else {}
    try:
        got = adapters.bounded(mod.nudge, max(wake_timeout(), 120) + 10, "nudge()", name, text, **kw)
        v, note = (got, "") if isinstance(got, str) else (got[0], str(got[1])) if isinstance(got, (tuple, list)) \
            and len(got) == 2 else (None, "")
        if v not in ("ok", "target", "fault"):
            raise adapters.AdapterError(f"nudge() answered {got!r}, not ok, target or fault")
        return v, " ".join(note.split())[:300]
    except (Exception, SystemExit) as e:
        why = str(e) if isinstance(e, adapters.AdapterError) else \
            f"nudge() raised {type(e).__name__}: {' '.join(str(e).split())[:200]}"
        log(f"wake {name} — adapter {aname!r} {why}, the role is not nudged")
        _skip(box, "adapter-error")
        wake_failed(name, adapters.KIND, box, n)
        _write(box.dir / f"{name}.woke", prev, now)
        return None


def _nudge_idle(box: inbox.Inbox, n: int, mod, aname: str, prev: int, total: int, now: int, woke: Path) -> None:
    """The message to a live idle session, by the adapter's ``nudge``. The dispatcher keeps the policy: a ``target`` ends
    the attempt as a failure of kind ``-p``; a ``fault`` is a failure of kind ``courier`` and is followed, when the
    adapter's ``nudge`` accepts the keyword, by ``nudge(..., fallback=True)``, whose failure is a ``-p`` one. That the
    nudge was read is the inbox cursor's word (``armed``), never the adapter's."""
    name = box.name
    text = nudge_text(name, n)
    got = _ask_nudge(box, n, mod, aname, text, False, prev, now)
    if got is None:
        return
    verdict, note = got
    via_fallback = False
    if verdict == "fault":
        wake_failed(name, "courier", box, n, note=note, adapter=aname)
        if not _accepts_fallback(mod.nudge):
            log(f"wake {name} ({n}) — {aname} nudge fault, retry on the next pass")
            _sent(box, "message", aname, result="failed")
            _write(woke, prev, now)
            return
        got = _ask_nudge(box, n, mod, aname, text, True, prev, now)
        if got is None:
            return
        verdict, note = got
        via_fallback = True
    if verdict == "ok":
        wake_ok(name, "-p")
        if not via_fallback:
            wake_ok(name, "courier")
        _sent(box, "message", aname, 0)
        log(f"wake {name} ({n}) — message")
        _write(woke, total, now)
        armed(box, f"message:{aname}")
        return
    if not via_fallback and verdict == "target":
        wake_ok(name, "courier")   # the way did its whole turn; the refusal is the target's
    log(f"wake {name} ({n}) — {aname} nudge failed" + (f" ({note})" if note else "") + ", retry on the next pass")
    wake_failed(name, "-p", box, n, adapter=aname)
    _sent(box, "message", aname, result="failed")
    _write(woke, prev, now)


def _ask_live(box: inbox.Inbox, n: int, entry: dict, prev: int, now: int) -> Tuple[str, Optional[object], str]:
    """The liveness of a role by its entry's adapter (the default adapter for an unlisted role) with the adapter and its
    name: ``none`` for a role that has no way to say, ``silent`` for a live one the bridge cannot nudge, else
    `_adapter_live`'s answer."""
    aname = str(entry.get("adapter") or _default_adapter())
    if entry.get("argv") is not None:
        return "none", None, aname
    try:
        mod = adapters.load(aname)
    except adapters.AdapterError:
        return "none", None, aname
    if not adapters.has_live(mod):
        return "none", mod, aname
    st = _adapter_live(box, n, mod, aname, prev, now)
    if st not in ("none", "silent") and not callable(getattr(mod, "nudge", None)):
        return "silent", mod, aname   # no nudge for that harness: its own hooks deliver
    return st, mod, aname


def _adapter_live(box: inbox.Inbox, n: int, mod, aname: str, prev: int, now: int) -> str:
    """An adapter's ``live()``, bounded and never fatal: its answer, or ``silent`` — a raise or a hang is
    logged in one line and counted as an ``adapter`` failure of this role (other roles go on), no answer is logged
    hourly and counts nothing."""
    name = box.name
    try:
        st = adapters.bounded(mod.live, wake_timeout(), "live()", name)
    except (Exception, SystemExit) as e:
        why = str(e) if isinstance(e, adapters.AdapterError) else \
            f"live() raised {type(e).__name__}: {' '.join(str(e).split())[:200]}"
        log(f"wake {name} — adapter {aname!r} {why}, the role is not woken")
        _skip(box, "adapter-error")
        wake_failed(name, adapters.KIND, box, n)
        _write(box.dir / f"{name}.woke", prev, now)   # the wake floor spaces the repeats
        return "silent"
    if st not in ("none", "idle", "busy", "waiting"):
        if _hourly(box.dir / f"{name}.live-log"):
            log(f"wake {name} — adapter {aname!r} live() did not answer, the role is left alone")
        _skip(box, "silent")
        return "silent"
    return st


def _default_hint(name: str) -> Optional[str]:
    """The start hint of the default adapter for a role (the name is historical)."""
    try:
        return adapters.hint_of(adapters.load(_default_adapter()), name)
    except adapters.AdapterError:
        return None


def note_provider_env() -> None:
    """One log line at the dispatcher's start: the provider and credential variables (an adapter's ``PROVIDER_ENV``, names
    and prefixes) that the dispatcher's own environment carries, for the adapters in use — names, never values. Silent
    when there are none. Launches of adapters do not pass them on (``launch_env``)."""
    try:
        spec = _provider_env()
        names = sorted(k for k in os.environ if spec and k.startswith(spec))
        if names:
            log(f"the dispatcher's environment carries provider variables: {', '.join(names)} — launches do not pass "
                "them on; a role's provider is its settings")
    except Exception:
        pass


def serve() -> None:
    note_provider_env()
    every = _env_f("AIMOST_DISPATCH_EVERY_S", 5)
    while True:
        try:
            pass_once()
        except Exception as e:  # one bad pass must not stop the service
            try:
                log(f"pass failed: {type(e).__name__}: {e}")
            except OSError:
                pass
        time.sleep(every)
