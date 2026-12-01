"""The per-connection context the bridge and question upkeep share: the connection's bots (admitted roles and the relay),
their user ids and usernames, the owner's id, the co-owners of a role, a user cache.

A bot whose token the server refuses as invalid (401/403 — a retired bot's file left behind) is skipped: a warning names
it, the role waits in ``dead``, the rest of the connection comes up (delivery spec). Any other probe failure is not
"dead" — it raises, the connection genuinely is not up and belongs in the retry queue.
"""

from __future__ import annotations

import sys
import urllib.error
from pathlib import Path
from typing import Dict, Optional

from . import connections, mattermost, paths


def _wanted(conn: dict) -> set:
    relay = conn.get("RELAY", "").strip()
    return {n for n in connections.bots(conn) if n == relay or connections.admitted(conn, n)}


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
        self.owner = self.user_by_name(conn["OWNER"])["id"] if self.bots and conn.get("OWNER") else None
        self._owner_ids: Dict[str, set] = {}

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


_ctx: Dict[tuple, Ctx] = {}


def context(conn: dict) -> Ctx:
    """Cached per connection and config location; rebuilt when either or its bots change (``aimost bot add``)."""
    key = (conn["NAME"], str(paths.config_dir()))
    c = _ctx.get(key)
    if c is None or c.c != conn or c.wanted != _wanted(conn):
        c = _ctx[key] = Ctx(conn)
    return c
