"""Agent directory: which agent bots exist in the chat, whose they are, what they do (status spec).

The source is the description in each bot's profile — the directory is built from it, never kept by hand. Published as a
pinned post (prop ``aimost_agents``) that is edited in place; when nothing changed, nothing is written.

A directory is a pinned post with the mark written by the edge account or by a bot; a person's marked post is not one,
and no publication touches it. A channel holds at most one: the edge keeps its own (``edge_publish``, when the edge's
``EDGE_AGENTS_CHANNEL`` names the channel) and unpins the copies of bots; a client (``publish``) edits only its own and
refuses next to another account's.

Connection keys: ``BOT_OWNERS`` — ``<prefix>:<login>,…`` (a bot named ``<prefix>-…`` belongs to the login; without a
prefix the bot is shared), ``BOT_SERVICE`` — service bots (buttons, webhooks) listed apart, ``PRIVATE_GUARD=on`` — the
text is checked against the private patterns before it is published, ``AGENTS_CHANNEL`` — the channel a client
publishes into when ``--channel`` is not given. The edge reads "Whose" from the server (``owner_id``) instead.
"""

from __future__ import annotations

import re
from typing import Callable, Dict, List, Optional, Tuple

from .connections import Connection, _split
from .names import P

MARK = P("agents")
SHARED = "shared"
DESC_MAX = 180

Api = Callable[..., object]


def bots(conn: Connection, api: Api) -> List[dict]:
    """Active bots in the connection's team (deleted ones excluded)."""
    team = api("GET", f"/teams/name/{conn['TEAM']}")
    out: List[dict] = []
    page = 0
    while True:
        part = api("GET", f"/users?in_team={team['id']}&per_page=200&page={page}") or []
        out += [u for u in part if u.get("is_bot") and not u.get("delete_at")]
        if len(part) < 200:
            return out
        page += 1


def owner_of(name: str, conn: Connection) -> str:
    pref: Dict[str, str] = {}
    for x in _split(conn.get("BOT_OWNERS", "").replace(" ", "")):
        p, _, login = x.partition(":")
        if p and login:
            pref[p] = login
    for p, login in sorted(pref.items(), key=lambda kv: -len(kv[0])):
        if name.startswith(p + "-"):
            return "@" + login
    return SHARED


def clean(text: Optional[str]) -> str:
    t = re.sub(r"\s+", " ", text or "").strip().replace("|", "/")
    return (t[:DESC_MAX] + "…") if len(t) > DESC_MAX else t


def render(users: List[dict], whose: Callable[[dict], str], service) -> str:
    """The directory's text: shared bots first, then by owner and login; ``service`` bots named apart."""
    service = set(service)
    rows, svc = [], []
    key: Callable[[dict], Tuple] = lambda u: (whose(u) != SHARED, whose(u), u["username"])
    for u in sorted(users, key=key):
        if u["username"] in service:
            svc.append("@" + u["username"])
            continue
        desc = clean(u.get("bot_description")) or "no description"
        rows.append(f"| @{u['username']} | {whose(u)} | {desc} |")
    text = ("📇 **Agents in this chat** — built from the bots' profiles\n\n"
            "| Bot | Whose | What it does |\n| --- | --- | --- |\n" + "\n".join(rows) + "\n\n"
            "**How to reach one:** mention the bot in a thread or write to it directly — the message goes to its session, "
            "the answer comes back to the same thread. A request to someone else's agent is a request, not an order: "
            "merges, deploys and production work happen only on its owner's word.")
    if svc:
        text += "\n\n_Service bots (buttons, notifications; they do not answer):_ " + ", ".join(svc)
    return text


def table(conn: Connection, users: List[dict]) -> str:
    return render(users, lambda u: owner_of(u["username"], conn), _split(conn.get("BOT_SERVICE", "")))


def _pinned_marked(api: Api, channel_id: str) -> List[dict]:
    """The channel's pinned posts with the mark, newest first."""
    pinned = api("GET", f"/channels/{channel_id}/pinned") or {}
    out = [p for p in (pinned.get("posts") or {}).values() if (p.get("props") or {}).get(MARK) and not p.get("delete_at")]
    return sorted(out, key=lambda p: (-(p.get("create_at") or 0), p.get("id") or ""))


class Taken(Exception):
    """A client's publication refused: the channel's directory is another account's."""


def publish(conn: Connection, api: Api, channel: str, text: str, edge_id: str = "") -> Tuple[str, str]:
    """Pin the directory in a channel: edit our pinned post in place, or create and pin one. A directory of the edge
    account (``edge_id``) or of another bot there is not doubled: ``Taken``. Returns (outcome, post id), outcome —
    unchanged | updated | created."""
    team = api("GET", f"/teams/name/{conn['TEAM']}")
    ch = api("GET", f"/teams/{team['id']}/channels/name/{channel}")
    me = api("GET", "/users/me")["id"]
    marked = _pinned_marked(api, ch["id"])
    if edge_id and any(p.get("user_id") == edge_id for p in marked):
        raise Taken(f"the edge keeps the directory in ~{channel} — nothing to publish")
    mine = []
    for p in marked:
        if p.get("user_id") == me:
            mine.append(p)
            continue
        u = api("GET", f"/users/{p['user_id']}") or {}
        if u.get("is_bot"):
            raise Taken(f"~{channel} has the directory of @{u.get('username') or p['user_id']} pinned — a second one is "
                        "not published; ask its owner, or the edge keeps one (EDGE_AGENTS_CHANNEL)")
    if mine:
        p = mine[0]
        if p.get("message") == text:
            return "unchanged", p["id"]
        api("PUT", f"/posts/{p['id']}/patch", {"message": text})
        return "updated", p["id"]
    p = api("POST", "/posts", {"channel_id": ch["id"], "message": text, "props": {MARK: True}})
    api("POST", f"/posts/{p['id']}/pin")
    return "created", p["id"]


# ── the edge keeps the directory (status spec, "The edge keeps the agent directory") ──────────────────────────────────
def team_bots(api: Api, team_id: str) -> List[dict]:
    """The active members of a team that are bots, page by page."""
    out: List[dict] = []
    for page in range(50):
        part = api("GET", f"/users?in_team={team_id}&active=true&page={page}&per_page=200") or []
        out += [u for u in part if u.get("is_bot") and not u.get("delete_at")]
        if len(part) < 200:
            break
    return out


def bot_owners(api: Api) -> Dict[str, str]:
    """``user_id`` → ``owner_id`` of every bot of the server (``GET /bots`` says nothing of teams)."""
    out: Dict[str, str] = {}
    for page in range(50):
        part = api("GET", f"/bots?page={page}&per_page=200") or []
        out.update({b["user_id"]: b.get("owner_id") or "" for b in part if b.get("user_id")})
        if len(part) < 200:
            break
    return out


def server_text(api: Api, me: str, team_id: str, shared=(), service=()) -> str:
    """The directory as the edge writes it: "Whose" is the bot owner the server records (``owner_id``); "shared" for a
    bot the edge account owns, a bot listed in ``shared``, or one whose owner is no person."""
    users = [u for u in team_bots(api, team_id) if u.get("id") != me]       # the edge account is no agent
    owners, logins = bot_owners(api), {}
    shared = set(shared)

    def whose(u: dict) -> str:
        oid = owners.get(u["id"]) or ""
        if u["username"] in shared or not oid or oid == me or oid == u["id"]:
            return SHARED
        if oid not in logins:
            try:
                o = api("GET", f"/users/{oid}") or {}
            except Exception:
                o = {}
            logins[oid] = "" if o.get("is_bot") or o.get("delete_at") else (o.get("username") or "")
        return "@" + logins[oid] if logins[oid] else SHARED
    return render(users, whose, service)


def edge_publish(api: Api, me: str, channel_id: str, shared=(), service=(),
                 journal: Callable[..., object] = lambda **_: None) -> Tuple[str, str]:
    """The edge's publication: its newest pinned marked post is the directory, edited in place (an unchanged text writes
    nothing); without one, a new post is made and pinned. Then its older marked posts are deleted and the marked posts
    bots pinned there are unpinned — never deleted; a person's marked post is left alone. Every post deleted or
    unpinned gets a journal line. Returns (outcome, post id)."""
    ch = api("GET", f"/channels/{channel_id}") or {}
    text = server_text(api, me, ch["team_id"], shared, service)
    marked = _pinned_marked(api, channel_id)
    own = [p for p in marked if p.get("user_id") == me]
    if own:
        post = own[0]
        outcome = "unchanged"
        if post.get("message") != text:
            api("PUT", f"/posts/{post['id']}/patch", {"message": text})
            outcome = "updated"
    else:
        post = api("POST", "/posts", {"channel_id": channel_id, "message": text, "props": {MARK: True}})
        api("POST", f"/posts/{post['id']}/pin")
        outcome = "created"
    for p in own[1:]:
        api("DELETE", f"/posts/{p['id']}")
        journal(target=p["id"], author=me, channel=channel_id, result="deleted", directory=post["id"])
    for p in marked:
        if p.get("user_id") == me:
            continue
        u = api("GET", f"/users/{p['user_id']}") or {}
        if not u.get("is_bot"):
            continue                                       # a person's marked post is not a directory
        api("POST", f"/posts/{p['id']}/unpin")
        journal(target=p["id"], author=u.get("username") or p["user_id"], channel=channel_id, result="unpinned",
                directory=post["id"])
    return outcome, post["id"]
