"""The per-connection context the bridge and question upkeep share: the connection's bots (admitted roles and the relay),
their user ids and usernames, the owner's id, the co-owners of a role, a user cache.

A bot whose token the server refuses as invalid (401/403 — a retired bot's file left behind) is skipped: a warning names
it, the role waits in ``dead``, the rest of the connection comes up (delivery spec). Any other probe failure is not
"dead" — it raises, the connection genuinely is not up and belongs in the retry queue.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
from pathlib import Path
from typing import Dict, Optional

from . import attest, connections, mattermost, paths


def _wanted(conn: dict) -> set:
    relay = conn.get("RELAY", "").strip()
    return {n for n in connections.bots(conn) if n == relay or connections.admitted(conn, n)}


class OwnerGone(RuntimeError):
    """The owner remembered for ``OWNER`` is no longer on the server (404): the bridge cannot tell whose words are the
    owner's, and the login must not take the memory's place — another person may hold it."""


class OwnerNotTheirs(OwnerGone):
    """``OWNER`` answers a person made after the connection's bots, which the admin token's own account made: that
    account is more likely the owner whose login the person took, so the bridge stops. ``holder`` is its login."""

    def __init__(self, msg: str, holder: str = ""):
        super().__init__(msg)
        self.holder = holder


class Ctx:
    """The connection's bots (admitted roles and the relay), their user ids, the owner's id, small caches."""

    def __init__(self, conn: dict):
        self.c, self.name = conn, conn["NAME"]
        relay = conn.get("RELAY", "").strip()
        wanted = {n: t for n, t in connections.bots(conn).items() if n == relay or connections.admitted(conn, n)}
        self.wanted = set(wanted)          # remembered so a skipped role does not rebuild the context every call
        self.bots: Dict[str, str] = {}
        self.ids: Dict[str, str] = {}
        self.handle: Dict[str, str] = {}   # role → its bot's username (a role ``hash`` may post as ``@me-hash``)
        self.dead: Dict[str, str] = {}     # role → why its token was refused; the file is the owner's to remove
        for n, t in wanted.items():
            try:
                me = mattermost.api(conn, "GET", "/users/me", token=t)
            except urllib.error.HTTPError as e:
                if e.code not in (401, 403):
                    raise
                self.dead[n] = f"HTTP {e.code}"
                sys.stderr.write(f"aimost link: [{self.name}] {n}: the token is refused ({e}) — the role is skipped; "
                                 f"if its bot was retired, `aimost bot rm {n} --forget` removes the file here\n")
                sys.stderr.flush()
                continue
            self.bots[n] = t
            self.ids[n], self.handle[n] = me["id"], me.get("username") or n
        self.users: Dict[str, dict] = {}
        self.owner = self._find_owner() if self.bots and conn.get("OWNER") else None
        self.owner_login = self.user(self.owner).get("username") or conn.get("OWNER", "") if self.owner else ""
        self._owner_ids: Dict[str, set] = {}
        self.edge = self._find_edge()

    def _find_edge(self) -> str:
        """The edge account's id (``EDGE_ACCOUNT``, resolved once and remembered next to the owner's), "" — none: no press
        and no command post is attested then. A server that does not answer now costs this start the id, not the bridge."""
        if not self.bots or not self.c.get("EDGE_ACCOUNT"):
            return ""
        try:
            return attest.resolve_edge(self.c, self.api)
        except Exception as e:
            sys.stderr.write(f"aimost link: [{self.name}] EDGE_ACCOUNT not resolved ({type(e).__name__}) — presses and "
                             "command posts are not attested until it is\n")
            sys.stderr.flush()
            return ""

    def edge_id(self) -> str:
        """The edge account's id; asked again when an earlier start could not resolve it."""
        if not self.edge:
            self.edge = self._find_edge()
        return self.edge

    def presses(self, post_id: str, who: Optional[str] = None) -> list:
        """The attested presses of a post (``attest``), read from the server now."""
        self.edge_id()
        return attest.presses(lambda m, p, b=None: self.api(m, p, b, who=who), self.edge, post_id)

    def _person_by_login(self, login: str) -> Optional[dict]:
        try:
            u = self.user_by_name(login)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
        return None if u.get("is_bot") else u

    def _bots_read(self) -> tuple:
        """What the admin token of this machine reads of the connection's bots named under ``OWNER``
        (``GET /bots/{id}``; shared bots — no prefix — left out): (the set of their owner ids, the earliest ``create_at``
        among them in ms or None, the token holder's id and login). Empty owners and no age when there is no admin token
        or no bot is read. A bot's own token reads no bot record (design Q13), so only the admin token can say."""
        from . import botadmin
        tok = botadmin.admin_token(self.c)
        if not tok:
            return set(), None, ("", "")
        pre, found, born = self.c["OWNER"] + "-", set(), []
        for n, uid in self.ids.items():
            if not self.handle[n].startswith(pre):
                continue
            try:
                b = mattermost.api(self.c, "GET", f"/bots/{uid}?include_deleted=true", token=tok)
            except urllib.error.HTTPError:
                continue
            found.add(b.get("owner_id") or "")
            if isinstance(b.get("create_at"), int) and b["create_at"] > 0:
                born.append(b["create_at"])
        found.discard("")
        holder = ("", "")
        try:
            me = mattermost.api(self.c, "GET", "/users/me", token=tok)
            holder = (me.get("id") or "", me.get("username") or "")
        except urllib.error.HTTPError:
            pass
        return found, (min(born) if born else None), holder

    def _find_owner(self) -> str:
        """The owner's id, by the first of these:
        1. The id remembered for this ``OWNER`` login — the login may have changed on the server, or the old one may be
           another person's now.
        2. The person ``OWNER`` answers as (remembered from then on). The bots' owner read with the admin token never
           takes the place away: an earlier admin's ownership, or bots made before the account existed, say nothing about
           whose words are the owner's. The one stop: the admin token's own holder made every one of those bots, is
           another person, and the account ``OWNER`` answers as is younger than the bots — the holder is then the owner
           whose login that account took (``OwnerNotTheirs``).
        3. ``OWNER`` answering nobody: the one id other than the holder that owns the bots; else the 404 raises, as before.
        Accepted: without a memory, a stranger holding the stale login passes as the owner unless step 2's stop catches
        it (no admin token, bots of another account than the holder's, or a stranger older than the bots)."""
        login = self.c["OWNER"]
        mem = remembered_owner(self.c)
        if mem:
            try:
                if not self.user(mem).get("is_bot"):
                    return mem
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                raise OwnerGone(f"the owner remembered for OWNER={login} ({mem}) is not on the server any more")
        u = self._person_by_login(login)
        owners, born, (hid, hlogin) = self._bots_read()
        if u:
            younger = bool(born and isinstance(u.get("create_at"), int) and u["create_at"] > born)
            if hid and owners == {hid} and u["id"] != hid and younger:
                raise OwnerNotTheirs(f"OWNER={login} answers a person made after the connection's bots, and the admin "
                                     f"token's own account ({hlogin}) made them", hlogin)
            found = u["id"]
        else:
            rest = owners - {hid}
            found = rest.pop() if len(rest) == 1 else self.user_by_name(login)["id"]
        remember_owner(self.c, found)
        return found

    def api(self, method: str, path: str, body: object = None, who: Optional[str] = None):
        tok = self.bots[who] if who else next(iter(self.bots.values()))
        return mattermost.api(self.c, method, path, body, token=tok)

    def user(self, uid: str) -> dict:
        if uid not in self.users:
            self.users[uid] = self.api("GET", f"/users/{uid}")
        return self.users[uid]

    def user_by_name(self, login: str) -> dict:
        return self.api("GET", f"/users/username/{login}")

    def ids_of(self, logins) -> set:
        out = set()
        for login in logins or []:
            try:
                out.add(self.user_by_name(login)["id"])
            except Exception:
                pass
        return out

    def owner_ids(self, role: str) -> set:
        """The owner and the role's co-owners (CO_OWNERS) — chat ids."""
        if role not in self._owner_ids:
            self._owner_ids[role] = {self.owner} | self.ids_of(x for x in connections.owners(self.c, role)
                                                                if x != self.c.get("OWNER"))
        return self._owner_ids[role]

    def state(self, suffix: str) -> Path:
        return paths.link_state_dir() / f"{self.name}.{suffix}.json"

    def link(self, post_id: str) -> str:
        return self.c.get("URL", "").rstrip("/") + "/" + self.c.get("TEAM", "") + "/pl/" + str(post_id)


def _owner_file(conn: dict) -> Path:
    return paths.link_state_dir() / f"{conn['NAME']}.owner.json"


def remembered_owner(conn: dict) -> str:
    """The id the bridge resolved for this connection's ``OWNER`` login, or "" — a memory of another login is none."""
    try:
        m = json.loads(_owner_file(conn).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return m.get("id") or "" if isinstance(m, dict) and m.get("login") == conn.get("OWNER") else ""


def remember_owner(conn: dict, uid: str) -> None:
    f = _owner_file(conn)
    try:
        paths.private_dir(f.parent)
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps({"login": conn.get("OWNER", ""), "id": uid}), encoding="utf-8")
        paths.replace(tmp, f)
    except OSError:
        pass        # a memory that cannot be kept only costs the next login change its by-id start


_ctx: Dict[tuple, Ctx] = {}


def context(conn: dict) -> Ctx:
    """Cached per connection and config location; rebuilt when either or its bots change (``aimost bot add``)."""
    key = (conn["NAME"], str(paths.config_dir()))
    c = _ctx.get(key)
    if c is None or c.c != conn or c.wanted != _wanted(conn):
        c = _ctx[key] = Ctx(conn)
    return c
