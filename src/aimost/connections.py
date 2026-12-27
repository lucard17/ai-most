"""Connections to chat servers and admission of sessions.

A connection is ``<config>/connections/<name>.env`` (KEY=VALUE, mode 0600). Keys used by the core:

    URL, OWNER, TEAM                    server, the owner's login, team name
    EDGE_SECRET, EDGE_KEY_ID            the owner's button key and its id (edge spec)
    SESSIONS        names or patterns (``review-*``, ``*``), comma-separated — admitted explicitly
    SESSIONS_CWD    absolute directory — sessions started in it or below are admitted
    EXCLUDE         names never admitted (exceptions to SESSIONS_CWD)
    BOT_SHARED      ``<pattern>:<bot role>,…`` — sessions matching the pattern post with that role's bot
    THREAD_ROUTE    ``<bot role>=<command>,…`` — the command maps a thread root id to the session that owns the thread
    RELAY           a relay bot role: an admitted session without a bot posts through it, only to the owner's DM, signed
    CO_OWNERS       ``<role>:<login>,…`` — the login's words weigh as the owner's for that role only
    CONFIRMERS      ``<role>:<login>[+<login>],…`` — who else may press that role's confirmation
    PLUGINS, PLUGINS_OFF  extensions spec
    SOURCES_OWNER   plugins whose source events weigh as the owner's (default: peer)
    GITLAB_GROUP, MR_CREATE_PATTERNS   the built-in GitLab plugin (gitlab-mr spec)
    EDGE_PUBLIC     where Mattermost reaches the edge for button actions (``host:port`` or URL)
    EDGE_ACCOUNT    login of the account the edge runs as (a bot or a person); ``aimost setup`` resolves it once to an id
                    and the bridge accepts a button press or a command post only from that id (spec: authority)
    ASK_RELAY_ROLE_<role>   the mediator of a role that has no bot and no relay: another role that asks the owner for it. The
                    ask guard names it when it refuses the role's terminal question (``aimost inbox put <mediator>``).
                    Read from the role's own connection, else from the default one (spec: authority)
    ASK_BUTTON      ``on`` — the edge's confirmation and question cards get a "❓" button; its text reaches the session as a
                    ``question`` event, never as an answer (spec: edge); off unless set
    PRIVATE_GUARD   ``on`` — outgoing text is checked against ``<config>/private-patterns`` (text spec)
    BOT_OWNERS, BOT_SERVICE   agent directory: ``<prefix>:<login>`` owners, service bots listed apart
    PROGRESS, PROGRESS_STEPS, WAIT_NOTIFY_AS   activity (status spec)
    HOURS    working hours of the roles: ``mon-fri 10-19`` or ``mon-fri 10-19;review:*`` (bot-hours spec)
    WAITING_POST, WAITING_REMIND_AFTER_H, WAITING_REMIND_REPEAT_H, WAITING_DIGEST_AT   the "Waiting for you" pin
    BACKFILL_DAYS, BACKFILL_SNOOZE_DAYS   questions spec: registry backfill at start

Bot tokens: ``<config>/bots/<connection>/<role>`` (one token per file, 0600). A session is admitted to exactly the
connections that name it; its *own* connection is the default one (``<config>/default``) if that admits it, otherwise the
first that names it in SESSIONS, otherwise the first that admits it by directory. Every event carries ``via=<connection>``,
and the answer goes back to the same connection.
"""

from __future__ import annotations

import fnmatch
import getpass
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import claude_store, paths

Connection = Dict[str, str]

# Admission plugins (extensions spec): fn(connection, role) -> True to admit, None to abstain.
ADMISSION: List[Callable[[Connection, str], Optional[bool]]] = []
# Bot plugins: fn(connection, role) -> bot role whose token to use, or None.
BOT_RESOLVERS: List[Callable[[Connection, str], Optional[str]]] = []


def _split(value: str) -> List[str]:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def read_env(path: Path) -> Connection:
    out: Connection = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "=" in line:
            k, v = line.split("=", 1)
            out[k.strip()] = v.strip()
    return out


def connections() -> Dict[str, Connection]:
    out: Dict[str, Connection] = {}
    for p in sorted((paths.config_dir() / "connections").glob("*.env")):
        c = read_env(p)
        c["NAME"] = p.name[:-4]
        out[c["NAME"]] = c
    return out


def default_name() -> Optional[str]:
    try:
        return (paths.config_dir() / "default").read_text().strip() or None
    except FileNotFoundError:
        return None


def default_connection() -> Optional[Connection]:
    """The default connection; without one (``<config>/default`` absent or naming no connection) the first by name."""
    conns = connections()
    d = default_name()
    return conns.get(d if d in conns else next(iter(sorted(conns)), ""))


# ── where a session was started ────────────────────────────────────────────────────────────────────────────────────────
CWD_TTL_S = int(os.environ.get("AIMOST_CWD_TTL_S", "3600"))
_cwd_mem: Dict[str, tuple] = {}


def _cwd_cache_file() -> Path:
    base = os.environ.get("XDG_RUNTIME_DIR") or ("/tmp" if os.name != "nt" else tempfile.gettempdir())
    who = os.getuid() if hasattr(os, "getuid") else getpass.getuser()   # Windows has no uid; its temp dir is per user
    return Path(os.environ.get("AIMOST_CWD_CACHE") or Path(base) / f"aimost-session-cwd-{who}.json")


def _cwd_disk() -> dict:
    try:
        return json.loads(_cwd_cache_file().read_text())
    except (OSError, ValueError):
        return {}


def session_cwd(role: str) -> Optional[str]:
    """Start directory of a session: a live one from the registry, a closed one from the map of roles or its newest
    transcript (``claude_store.session_of``). Closed lookups are cached in memory and on disk (shared by short-lived
    processes) for ``CWD_TTL_S``."""
    live = claude_store.live_cwd(role)
    if live:
        return live
    hit = _cwd_mem.get(role) or _cwd_disk().get(role)
    if hit and time.time() - hit[0] < CWD_TTL_S:
        _cwd_mem[role] = tuple(hit)
        return hit[1]
    got = claude_store.session_of(role)
    cwd = (got[1] or claude_store.transcript_cwd(got[0])) if got else None
    _cwd_mem[role] = (time.time(), cwd)
    d = _cwd_disk()
    d[role] = [time.time(), cwd]
    try:
        f = _cwd_cache_file()
        tmp = f.with_name(f"{f.name}.{os.getpid()}")
        tmp.write_text(json.dumps(d))
        paths.replace(tmp, f)
    except OSError:
        pass
    return cwd


# ── admission ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def admitted(conn: Connection, role: str, cwd: Optional[str] = None) -> bool:
    if role in _split(conn.get("EXCLUDE", "")):
        return False
    for fn in ADMISSION:
        try:
            if fn(conn, role):
                return True
        except Exception:
            pass
    names = _split(conn.get("SESSIONS", ""))
    if "*" in names or role in names or any("*" in n and fnmatch.fnmatchcase(role, n) for n in names):
        return True
    root = conn.get("SESSIONS_CWD")
    if root:
        cwd = cwd if cwd is not None else session_cwd(role)
        if cwd and (cwd == root or cwd.startswith(root.rstrip("/") + "/")):
            return True
    return False


def own_connection(role: str, cwd: Optional[str] = None) -> Optional[Connection]:
    """The session's own connection. The default connection goes first: alphabetical order would send posts without
    ``--via`` to whichever server sorts first."""
    conns = connections()
    d = default_name()
    if d in conns:
        conns = {d: conns[d], **{k: v for k, v in conns.items() if k != d}}
    for c in conns.values():
        if role in _split(c.get("SESSIONS", "")):
            return c
    for c in conns.values():
        if admitted(c, role, cwd):
            return c
    return None


# ── people with weight ─────────────────────────────────────────────────────────────────────────────────────────────────
def _role_pairs(value: str):
    for x in (value or "").replace(" ", "").split(","):
        role, _, logins = x.partition(":")
        if role and logins:
            yield role, logins


def owners(conn: Connection, role: str) -> List[str]:
    """Logins whose words count as the owner's for this role: OWNER, then the role's CO_OWNERS."""
    own = conn.get("OWNER")
    out = [own] if own else []
    for pat, login in _role_pairs(conn.get("CO_OWNERS", "")):
        if fnmatch.fnmatchcase(role or "", pat) and login not in out:
            out.append(login)
    return out


def confirmers(conn: Connection, role: str) -> List[str]:
    """Logins whose ✅ the role's confirmation accepts: owners and the role's CONFIRMERS (``+`` joins several)."""
    out = owners(conn, role)
    for pat, logins in _role_pairs(conn.get("CONFIRMERS", "")):
        if fnmatch.fnmatchcase(role or "", pat):
            out += [x for x in logins.split("+") if x and x not in out]
    return out


# ── bots ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def bots(conn: Connection) -> Dict[str, str]:
    """Agent roles of a connection: role → bot token."""
    out: Dict[str, str] = {}
    d = paths.config_dir() / "bots" / conn["NAME"]
    for p in sorted(d.glob("*")) if d.is_dir() else []:
        t = p.read_text().strip()
        if t:
            out[p.name] = t
    return out


def bot_role(conn: Connection, role: str) -> Optional[str]:
    """Which bot the session posts with: its own, a shared one by BOT_SHARED, or one named by a bot plugin."""
    own = bots(conn)
    if role in own:
        return role
    for pair in _split(conn.get("BOT_SHARED", "")):
        pat, _, emp = pair.partition(":")
        if pat and emp and fnmatch.fnmatchcase(role, pat) and emp in own:
            return emp
    for fn in BOT_RESOLVERS:
        try:
            emp = fn(conn, role)
        except Exception:
            emp = None
        if emp and emp in own:
            return emp
    return None


def bot(conn: Connection, role: str) -> Optional[str]:
    """Token of the session's bot (see ``bot_role``), or None."""
    emp = bot_role(conn, role)
    return bots(conn)[emp] if emp else None


def bot_connection(role: str) -> Optional[Connection]:
    """The connection where the role has a bot: one that admits it and gives it a bot — its own connection first, then the
    default one, then by name. None — a role without a bot (authority spec). The guards and the mirror ask only here."""
    own = own_connection(role)
    if own and bot(own, role):
        return own
    conns = connections()
    d = default_name()
    for name in ([d] if d in conns else []) + sorted(k for k in conns if k != d):
        if bot(conns[name], role) and admitted(conns[name], role):
            return conns[name]
    return None


def mediator(role: str) -> str:
    """``ASK_RELAY_ROLE_<role>`` of the role's own connection, else of the default one; "" — not set."""
    for c in (own_connection(role), default_connection()):
        v = (c or {}).get(f"ASK_RELAY_ROLE_{role}", "").strip()
        if v:
            return v
    return ""


def asking_name(role: Optional[str]) -> Optional[str]:
    """The connection a role's request goes through without ``--via``: the default one when the role has its bot there,
    else the first connection where it has one, else the default — a machine with several servers must not send the
    request through a server where the asking role has no bot."""
    d = default_name()
    if not role:
        return d
    conns = connections()
    for name in ([d] if d in conns else []) + sorted(k for k in conns if k != d):
        if bot(conns[name], role):
            return name
    return d


def has_bot(role: str) -> bool:
    c = own_connection(role)
    return bool(c and bot(c, role))


def relay(conn: Connection, role: str) -> Optional[str]:
    """Relay bot token for an admitted session that has no bot of its own (nor a shared one). ``bot()`` never returns it:
    the relay may post only to the owner's DM and only signed — the post command enforces that."""
    emp = conn.get("RELAY", "").strip()
    if not emp or not role or role == emp or bot(conn, role):
        return None
    tok = bots(conn).get(emp)
    return tok if tok and admitted(conn, role) else None


def thread_route(conn: Connection, bot_name: str, root: str) -> Optional[str]:
    """The session that owns a thread of a shared bot (THREAD_ROUTE), or None (then the bot's own role gets it)."""
    for pair in _split(conn.get("THREAD_ROUTE", "")):
        emp, _, cmd = pair.partition("=")
        if emp == bot_name and cmd and root:
            try:
                r = subprocess.run(cmd.split() + [root], capture_output=True, text=True, timeout=20)
            except (OSError, subprocess.TimeoutExpired):
                return None
            name = r.stdout.strip()
            return name if r.returncode == 0 and name and admitted(conn, name) else None
    return None
