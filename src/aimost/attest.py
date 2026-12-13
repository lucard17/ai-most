"""What the chat server attests (spec: authority, "The owner's word comes only from what the chat server attests").

The owner's word reaches the bridge in three ways the server vouches for: a post authored by the owner's account, a reaction
by the owner's account, and a *press record* — a post authored by the edge account that says who pressed which button. A
bot can write none of them: the properties of its own posts are not proof (it may patch them), and neither is a signature
made with a key the session can read, a file in the state directory or the session's inbox.

The edge account is named by the connection setting ``EDGE_ACCOUNT=<login>``. ``aimost setup`` (and the bridge's first
start) resolves it once to an id and keeps it beside the owner's (``<state>/link/<connection>.edge.json``); ids are
compared, never logins. The account may be a bot or a person.

A press record is the post's props ``aimost_press`` = {post, kind, user_id, by, at, hash, author, …}:

    kind answer         part, option | text                      one button or one typed answer of a question part
    kind confirm        id, answer yes|no, block, rule           block — the commands the owner saw, verbatim; rule — the
                                                                 italic last line (which merge requests it names)
    kind waiting-drop   q, asker      kind waiting-snooze   key, value, asker      kind discuss

``hash`` is the hash of the pressed post's text as the edge read it from the server at press time, ``author`` the id of that
post's author — what the owner pressed on, not what a button says. Every reader goes through ``presses``.

A *card* — a confirmation or a question with buttons — is a post of the edge account, never of a role's bot (spec: edge, "The
edge publishes a card on its bot's request"): its props ``aimost_card`` = {kind ask|confirm, id | q, requester (the id of the
bot that asked), request (the request post's id), agent, nonce, at}. A bot may change the props of its own posts but not those
of another account, so what a card says about its buttons is the edge's. The record of a press on a card carries ``requester``
too, and kind ``question`` (text) for the "❓" button; an ``answer`` record with ``declined: true`` and no option is a decline.
"""

from __future__ import annotations

import hashlib
import json
import os
import urllib.error
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

from . import mattermost, paths
from .names import P

PRESS = P("press")
PRESSES = P("presses")              # a card's own list of press records (EDGE_PRESS_POSTS=off)
CARD = P("card")                    # props of a card the edge account published (below)
ADMIN_STATUS = P("admin_status")    # props of the edge's status line of an admin request (aimost_admin)
CARD_REQUEST = P("card_request")    # props of the post a bot writes to ask the edge for a card
_CACHE: Dict[tuple, str] = {}        # (connection, login, remembered id) → the id the server confirmed; this process only
UNREACHABLE = "chat unreachable, retry later"
TIMEOUT_S = 5.0


def forget() -> None:
    _CACHE.clear()


def text_hash(message: str) -> str:
    return hashlib.sha256((message or "").strip().encode("utf-8")).hexdigest()


def _file(conn: dict) -> Path:
    return paths.link_state_dir() / f"{conn['NAME']}.edge.json"


def remembered_edge(conn: dict) -> str:
    """The id the connection's ``EDGE_ACCOUNT`` was resolved to, or "" — a memory of another login is none."""
    login = (conn.get("EDGE_ACCOUNT") or "").strip().lstrip("@")
    if not login:
        return ""
    try:
        m = json.loads(_file(conn).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ""
    return (m.get("id") or "") if isinstance(m, dict) and m.get("login") == login else ""


def remember_edge(conn: dict, uid: str) -> None:
    f = _file(conn)
    try:
        paths.private_dir(f.parent)
        tmp = f.with_name(f.name + ".tmp")
        tmp.write_text(json.dumps({"login": (conn.get("EDGE_ACCOUNT") or "").strip().lstrip("@"), "id": uid}),
                       encoding="utf-8")
        paths.replace(tmp, f)
    except OSError:
        pass


def resolve_edge(conn: dict, call: Callable[[str, str], object]) -> str:
    """The id of the account ``EDGE_ACCOUNT`` names, as the chat server says it: the remembered id (a file the session's
    user can write) is only a hint, and counts when the server says that id belongs to that login; else the server is
    asked for the login, and the file is put right. What the server said is kept in this process only. ``call(method,
    path)`` is an API call with any bot's token. "" — no setting, or the server does not know the login. A server that
    does not answer raises: nothing is attested then."""
    login = (conn.get("EDGE_ACCOUNT") or "").strip().lstrip("@")
    if not login:
        return ""
    hint = remembered_edge(conn)
    key = (conn.get("NAME"), conn.get("URL"), login.lower(), hint)
    if key in _CACHE:
        return _CACHE[key]
    uid = ""
    if hint:
        try:
            who = (call("GET", f"/users/{hint}") or {}).get("username") or ""
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            who = ""
        uid = hint if who.lower() == login.lower() else ""
    if not uid:
        try:
            u = call("GET", f"/users/username/{login}") or {}
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return ""
            raise
        uid = u.get("id") or ""
        if uid and (u.get("username") or "").lower() == login.lower():
            remember_edge(conn, uid)
        else:
            uid = ""
    if uid:
        _CACHE[key] = uid
    return uid


def records(posts: Iterable[dict], edge: str, post_id: str) -> List[dict]:
    """The attested presses of a post among the posts of its thread: those authored by the edge account (its id), whose
    ``aimost_press`` names the post; oldest first. Each is the record's content plus ``record`` (the record post's id) and
    ``record_at`` (the server's time of it, ms). A card of the edge account adds the records of its own list (``in_card``).
    Nothing is attested without an edge id."""
    out = []
    if not edge:
        return out
    for x in posts:
        if x.get("user_id") != edge or x.get("delete_at"):
            continue
        rec = (x.get("props") or {}).get(PRESS)
        if isinstance(rec, dict) and rec.get("post") == post_id:
            out.append(dict(rec, record=x.get("id"), record_at=x.get("create_at") or 0))
        if x.get("id") == post_id and card_of(x, edge):
            out += in_card(x)
    return sorted(out, key=lambda r: (r["record_at"], r["record"] or ""))


def in_card(card: dict) -> List[dict]:
    """The records an edge card keeps in its own ``aimost_presses`` (EDGE_PRESS_POSTS=off), as ``records`` gives them: the
    id ``<card>:<n>`` (n from 1) and the edge's ``at`` as the time. The caller has checked that the edge wrote the post."""
    lst = (card.get("props") or {}).get(PRESSES)
    if not isinstance(lst, list):
        return []
    return [dict(r, record=f"{card['id']}:{n}", record_at=r.get("at") or 0) for n, r in enumerate(lst, 1)
            if isinstance(r, dict) and r.get("post") == card["id"]]


def thread_of(call: Callable[..., object], post_id: str) -> List[dict]:
    """The posts of the thread the post belongs to (the server answers a reply's id with the whole thread)."""
    r = call("GET", f"/posts/{post_id}/thread") or {}
    return list((r.get("posts") or {}).values())


def presses(call: Callable[..., object], edge: str, post_id: str) -> List[dict]:
    """The attested presses of the post, read from the server now. A failed read raises (the caller decides)."""
    if not edge or not post_id:
        return []
    return records(thread_of(call, post_id), edge, post_id)


def is_press_post(post: dict, edge: str) -> bool:
    """A post that is a press record: it carries one and the edge account (its id) wrote it. The same shape from any other
    author is an ordinary post."""
    return bool(edge) and post.get("user_id") == edge and isinstance((post.get("props") or {}).get(PRESS), dict)


def card_of(post: dict, edge: str) -> Optional[dict]:
    """The ``aimost_card`` of a post when the edge account (its id) wrote it, else None: the same props on any other author's
    post are an ordinary post's. A card names its requester; the readers check it against the bot they are."""
    if not edge or post.get("user_id") != edge:
        return None
    card = (post.get("props") or {}).get(CARD)
    return card if isinstance(card, dict) and isinstance(card.get("requester"), str) and card["requester"] else None


def is_card(post: dict, edge: str, requester: str, kind: str = "") -> bool:
    """A card of the edge account asked for by that bot (of this ``kind``, when one is given)."""
    card = card_of(post, edge)
    return bool(card and requester and card["requester"] == requester and (not kind or card.get("kind") == kind))


def is_status_post(post: dict, edge: str) -> bool:
    """The edge's status line of an admin request: the edge account (its id) wrote it with ``<prefix>_admin_status``. The
    asking bot reads it through the API; it is the edge's service line, not a message to any role."""
    return bool(edge) and post.get("user_id") == edge and isinstance((post.get("props") or {}).get(ADMIN_STATUS), dict)


def is_edge_post(post: dict, edge: str) -> bool:
    """A post the edge account wrote about a press, a card or an admin request (a record, a card, a status line): none is
    a person taking part in a thread, nor a bot's post."""
    return is_press_post(post, edge) or card_of(post, edge) is not None or is_status_post(post, edge)


def by_reader(conn: dict, token: str, timeout: float = TIMEOUT_S) -> Callable[..., object]:
    """An API caller with a bot's token and a short timeout, for a hook (it must not hang a command)."""
    def call(method: str, path: str, body: object = None) -> object:
        return mattermost.api(conn, method, path, body, token=token, timeout=timeout)
    return call


def claimed(props: Dict[str, object], key: str) -> Dict[str, dict]:
    """What a post's properties *claim* under ``key`` (``aimost_answers``, …): a dict of dicts, nothing else."""
    v = props.get(key)
    return {k: x for k, x in v.items() if isinstance(x, dict)} if isinstance(v, dict) else {}
