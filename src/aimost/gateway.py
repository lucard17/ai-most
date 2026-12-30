"""The read gateway for a role without a bot (spec: extensions, authority; change role-without-bot).

A role admitted by a connection but having no bot of its own there reads through the connection's gateway bot:
``aimost api GET`` calls a plugin route the owner's read rules allow, carrying a role assertion signed by the bridge;
``aimost thread`` reads a thread of the role's own dialogs. The role is the one of the recorded Claude Code session
(``CLAUDE_CODE_SESSION_ID``, the transcript's latest title, the session map), never ``AIMOST_ROLE``.
Read rules: ``<config>/api-read``, one ``<role> <plugin> <path>`` per line. Audit: ``<state>/api-gateway.jsonl``.
Every refusal before the network is ``Refused`` (exit 3).
"""

from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import re
import sys
import time
import urllib.error
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import claude_store, connections, dialogs, inbox, mattermost, paths, post

ROLE_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}\Z")
PLUGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")

Rule = Tuple[str, str, str]     # role, plugin, path


class Refused(Exception):
    """A gateway call refused before the network (exit 3)."""


def read_file() -> Path:
    return paths.config_dir() / "api-read"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ── the owner's read rules ───────────────────────────────────────────────────────────────────────────────────────────────
def parse(text: str) -> Tuple[List[Rule], List[str]]:
    """(rules, problems): one ``<role> <plugin> <path>`` per line in any white space; blank lines and lines starting
    with ``#`` are ignored. A malformed line allows nothing and is named in ``problems``."""
    rules: List[Rule] = []
    problems: List[str] = []
    for n, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 3:
            problems.append(f"line {n}: expected <role> <plugin> <path>")
            continue
        role, plugin, path = parts
        if not ROLE_RE.match(role):
            problems.append(f"line {n}: {role!r} is not a role name")
        elif not PLUGIN_RE.match(plugin):
            problems.append(f"line {n}: {plugin!r} is not a plugin id")
        elif not path.startswith("/") or "?" in path or "#" in path:
            problems.append(f"line {n}: {path!r} is not a plugin path (start with /, no query, no fragment)")
        else:
            rules.append((role, plugin, path))
    return rules, problems


def read() -> Tuple[List[Rule], List[str], bool]:
    """(rules, problems, readable). A missing file is an empty list, not a failure; a file that cannot be read allows
    nothing and is not readable."""
    try:
        text = read_file().read_text(encoding="utf-8")
    except FileNotFoundError:
        return [], [], True
    except (OSError, ValueError):
        return [], [], False
    rules, problems = parse(text)
    return rules, problems, True


def subpath(plugin: str, path: str) -> str:
    """The plugin-relative request path without its query: ``/plugins/ai-playbooks/api/v1/runs?x=1`` →
    ``/api/v1/runs``."""
    return path.split("?", 1)[0][len("/plugins/") + len(plugin):]


def match_path(rule_path: str, sub: str) -> bool:
    """A request path (no query) against a rule's path: equal or under it; a rule path ending in ``/`` matches every
    path that starts with it."""
    if rule_path.endswith("/"):
        return sub.startswith(rule_path)
    return sub == rule_path or sub.startswith(rule_path + "/")


def allowed(role: str, plugin: str, sub: str) -> bool:
    """Whether the owner's read rules allow this role, plugin and plugin-relative path (no query)."""
    rules, _, ok = read()
    if not ok:
        raise Refused(f"{read_file()} cannot be read, so no read rule allows {role} {plugin} {sub}")
    if not any(r == role and p == plugin and match_path(rp, sub) for r, p, rp in rules):
        raise Refused(f"no read rule allows {role} {plugin} {sub}")
    return True


# ── identity: only a recorded session names a role ────────────────────────────────────────────────────────────────────────
def identity() -> Tuple[str, str]:
    """(role, session id) of the calling Claude Code session: the process carries ``CLAUDE_CODE_SESSION_ID``, the latest
    title of that session's transcript is the role, and the role's entry in the session map holds that session id.
    Refused otherwise; ``AIMOST_ROLE`` and an argument never name the role."""
    sid = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "").strip()
    if not sid:
        raise Refused("no CLAUDE_CODE_SESSION_ID: only a recorded session makes a gateway call")
    title = claude_store.title(sid)
    role = inbox.role_name(title)
    if not role:
        raise Refused(f"session {sid} has no role title (its latest title is {title!r})")
    entry = claude_store.session_map().get(role)
    if not entry or entry.get("sid") != sid:
        raise Refused(f"session {sid} is not the recorded session of role {role} (session map)")
    return role, sid


# ── the gateway bot and its key ──────────────────────────────────────────────────────────────────────────────────────────
def settings(conn) -> Tuple[str, str]:
    """(gateway bot token, installation key) of a connection. Refused when the connection names no gateway bot, has no
    key for it, or has no bot token for that role."""
    name = conn.get("NAME", "")
    gw = (conn.get("API_GATEWAY") or "").strip()
    if not gw:
        raise Refused(f"connection {name} names no API_GATEWAY — the gateway is not set up")
    key = (conn.get("API_GATEWAY_KEY") or "").strip()
    if not key:
        raise Refused(f"connection {name} has no API_GATEWAY_KEY — the gateway is not set up")
    token = connections.bot(conn, gw)
    if not token:
        raise Refused(f"connection {name} has no bot token for API_GATEWAY {gw}")
    return token, key


# ── the signed role assertion (shared contract of change role-without-bot) ──────────────────────────────────────────────
def signed_string(method: str, path: str, role: str, ts: str, body: Optional[bytes]) -> str:
    return "\n".join((method, path, role, ts, hashlib.sha256(body or b"").hexdigest()))


def assertion(key: str, method: str, path: str, role: str, body: Optional[bytes] = None,
              ts: Optional[int] = None) -> Dict[str, str]:
    """The three assertion headers over the exact method, path with its query, role, timestamp and body sent."""
    stamp = str(int(time.time()) if ts is None else int(ts))
    sig = hmac.new(key.encode("utf-8"), signed_string(method, path, role, stamp, body).encode("utf-8"),
                   hashlib.sha256).hexdigest()
    return {"X-Aimost-Role": role, "X-Aimost-Ts": stamp, "X-Aimost-Sig": sig}


# ── audit ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def audit_file() -> Path:
    return paths.state_dir() / "api-gateway.jsonl"


def audit(entry: dict) -> None:
    """Append one JSON line (mode 0600); a failure never changes the call's outcome."""
    try:
        paths.private_dir(paths.state_dir())
        line = json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n"
        fd = os.open(str(audit_file()), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            os.write(fd, line.encode("utf-8"))
        finally:
            os.close(fd)
        try:
            os.chmod(audit_file(), 0o600)
        except OSError:
            pass
    except Exception:
        pass


def _connection(role: str, via: Optional[str]):
    """The connection a gateway call goes through: ``via``, else the role's own; the role must be admitted there."""
    if via:
        conn = connections.connections().get(via)
        if not conn:
            raise Refused(f"no connection {via!r} in {paths.config_dir() / 'connections'}")
        if not connections.admitted(conn, role):
            raise Refused(f"session {role} is not admitted by connection {via}")
        return conn
    conn = connections.own_connection(role)
    if not conn:
        raise Refused(f"session {role} is not admitted by any connection")
    return conn


def _claim_audit(claimed: Optional[str], via: Optional[str], method: str, path: str) -> dict:
    ev = {"at": now_iso(), "method": method, "path": path}
    if claimed:
        ev["claimed"] = claimed
    sid = (os.environ.get("CLAUDE_CODE_SESSION_ID") or "").strip()
    if sid:
        ev["sid"] = sid
    if via:
        ev["conn"] = via
    return ev


# ── the calls ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def call(claimed: Optional[str], via: Optional[str], plugin: str, method: str, path: str,
         body: Optional[bytes], content_type: str, timeout: float) -> Tuple[int, bytes]:
    """One gateway plugin call (``aimost api`` of a role without a bot). ``(status, body)``; ``Refused`` before the
    network; ``OSError`` when there is no answer. Every outcome is one audit line."""
    ev = _claim_audit(claimed, via, method, path)

    def refuse(msg: str):
        ev["reason"] = msg
        audit(ev)
        raise Refused(msg)

    if method != "GET":
        refuse("the gateway reads only: GET")
    try:
        role, sid = identity()
    except Refused as e:
        refuse(str(e))
    ev["role"], ev["sid"] = role, sid
    try:
        conn = _connection(role, via)
    except Refused as e:
        refuse(str(e))
    ev["conn"] = conn["NAME"]
    token = connections.bot(conn, role)
    if token:       # a role with a bot of its own is never sent through the gateway
        try:
            status, resp = mattermost.raw(conn, method, path, body, content_type, token, timeout)
        except (OSError, http.client.HTTPException) as e:
            ev["reason"] = "network error: " + str(getattr(e, "reason", e))[:200]
            audit(ev)
            raise
        ev["status"] = status
        audit(ev)
        return status, resp
    try:
        gw_token, key = settings(conn)
        allowed(role, plugin, subpath(plugin, path))
    except Refused as e:
        refuse(str(e))
    headers = assertion(key, method, path, role, body)
    try:
        status, resp = mattermost.raw(conn, method, path, body, content_type, gw_token, timeout, headers=headers)
    except (OSError, http.client.HTTPException) as e:
        ev["reason"] = "network error: " + str(getattr(e, "reason", e))[:200]
        audit(ev)
        raise
    ev["status"] = status
    audit(ev)
    return status, resp


class ChatReader(post.Poster):
    """Reading chat with the gateway bot token; every read is one audit line."""

    def __init__(self, role: str, conn, token: str, sid: str, claimed: Optional[str] = None):
        self.role, self.conn, self.token, self.relay = role, conn, token, None
        self.warn = lambda m: print(f"aimost thread: {m}", file=sys.stderr)
        self._me, self.deadline = None, None
        self.keep_dialogs, self.why, self._where_ch, self._card = False, "", {}, None
        self.sid, self.claimed = sid, claimed

    def api(self, method: str, path: str, body: object = None):
        ev = {"at": now_iso(), "role": self.role, "sid": self.sid, "conn": self.conn["NAME"],
              "method": method, "path": path}
        if self.claimed:
            ev["claimed"] = self.claimed
        try:
            r = mattermost.api(self.conn, method, path, body, token=self.token)
        except urllib.error.HTTPError as e:
            ev["status"] = e.code
            audit(ev)
            raise
        except (OSError, http.client.HTTPException) as e:
            ev["reason"] = "network error: " + str(getattr(e, "reason", e))[:200]
            audit(ev)
            raise
        ev["status"] = 200
        audit(ev)
        return r


def thread_reader(claimed: Optional[str], via: Optional[str], thread: str) -> post.Poster:
    """(Poster) for reading a thread of the role's own dialogs with the gateway bot; ``post.PostError`` (code 3)
    otherwise. The role is the recorded session's; the dialog database must hold a row for it, the connection and the
    thread; the gateway must be set up."""
    path = f"/posts/{thread}/thread"
    ev = _claim_audit(claimed, via, "GET", path)

    def refuse(msg: str) -> None:
        ev["reason"] = msg
        audit(ev)
        raise post.PostError(msg, 3)

    try:
        role, sid = identity()
    except Refused as e:
        refuse(str(e))
    ev["role"], ev["sid"] = role, sid
    try:
        conn = _connection(role, via)
    except Refused as e:
        refuse(str(e))
    ev["conn"] = conn["NAME"]
    own = connections.bot(conn, role)
    if own:         # a role with its own bot reads with it, as before; the reads are audited like any gateway call
        return ChatReader(role, conn, own, sid, claimed)
    try:
        token, _key = settings(conn)
    except Refused as e:
        refuse(str(e))
    known = dialogs.has_dialog(role, conn["NAME"], thread)
    if known is not True:
        why = (f"thread {thread} is not a dialog of {role} in connection {conn['NAME']}" if known is False
               else f"thread {thread}: the dialog database is off or unreadable")
        refuse(why)
    return ChatReader(role, conn, token, sid, claimed)
