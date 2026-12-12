"""The bridge side of the edge's cards (spec: edge, "The edge publishes a card on its bot's request"; see ``edgecards``).

A role's bot never draws a confirmation or a question card: it posts a *card request* (``aimost_card_request``) and calls the
slash command ``/agent card <request post id>`` with the same bot through the chat server's command API, naming the team —
the chat server calls the edge, which publishes the card as the edge account and answers ``card <post id>``. The session
never opens a connection to the edge. The card is taken as the bot's own only when its author is the edge account (the id the
server resolves for ``EDGE_ACCOUNT``), its ``request`` is the request post just written and its ``requester`` is this bot.

``ask`` — a new card (kinds ``confirm`` and ``ask``); ``change`` — an existing card of this bot closed or redrawn by the edge
(kinds ``close`` and ``redraw``). With the edge not answering, or answering without the card, ``EdgeDown`` is raised, the
request post is deleted and nothing is left for the owner to press; when the edge refused, its reason is the message,
whole (``the edge refused: <reason>``, no "retry later"). ``ASK_BUTTON=on`` in the connection asks for the "❓"
button on the cards (``ask_button``).
"""

from __future__ import annotations

import re
import urllib.error
from typing import Callable, Optional

from . import attest

REQUEST_TEXT = "🗂 card request — the edge draws it"
DOWN = "the edge did not answer — nothing to press; retry later"
REFUSED = "the edge refused: "
Api = Callable[..., object]


class EdgeDown(Exception):
    """The edge gave no card: the command failed, the edge refused (``refused``), or the card is not the edge's."""

    def __init__(self, text: str, refused: bool = False):
        super().__init__(text)
        self.refused = refused


def ask_button(conn: dict) -> bool:
    return (conn.get("ASK_BUTTON") or "").strip().lower() == "on"


def _drop(api: Api, post_id: str) -> None:
    try:
        api("DELETE", f"/posts/{post_id}")        # a bot may delete its own post; the edge serves a request once anyway
    except Exception:
        pass


def _edge_dm(api: Api, me: str, edge: str) -> str:
    """The direct message of the bot with the edge account: the request is written there, where it notifies no person
    (a post where people read notifies them, and the request is deleted a second later)."""
    return api("POST", "/channels/direct", [me, edge])["id"]


def _member(api: Api, channel_id: str, me: str) -> None:
    """The bot is a member of the card's channel — else the 403 a post there would get, so the caller names the fix."""
    try:
        api("GET", f"/channels/{channel_id}/members/{me}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise urllib.error.HTTPError(e.filename, 403, "not a member of the channel", e.hdrs, None)
        raise


def command(api: Api, conn: dict, channel_id: str, text: str, root_id: str = "") -> str:
    """The text of the ephemeral answer to the slash command ``text`` called through the chat server's command API."""
    team = api("GET", f"/teams/name/{conn.get('TEAM', '')}")["id"]
    body = {"channel_id": channel_id, "team_id": team, "command": text}
    if root_id:
        body["root_id"] = root_id
    return str((api("POST", "/commands/execute", body) or {}).get("text") or "").strip()


def _execute(api: Api, conn: dict, channel_id: str, root_id: str, request_id: str) -> str:
    return command(api, conn, channel_id, f"/agent card {request_id}", root_id)


def _answer(text: str) -> str:
    m = re.fullmatch(r"card (\S+)", text)
    if m:
        return m.group(1)
    if text.startswith("refused: "):            # the edge's word, whole: a retry changes nothing, the reason names the fix
        raise EdgeDown(REFUSED + text[len("refused: "):].strip(), refused=True)
    raise EdgeDown(DOWN)


def edge_info(api: Api, conn: dict, me: str, edge: str) -> str:
    """The answer of ``/agent edge`` to this bot, called in its direct message with the edge account — the edge's version
    and props prefix (``edge <version> prefix <prefix>``) from an edge that knows the command."""
    return command(api, conn, _edge_dm(api, me, edge), "/agent edge")


def ask(api: Api, conn: dict, edge: str, me: str, channel_id: str, payload: dict, root_id: str = "",
        props: Optional[dict] = None) -> dict:
    """The edge's card for ``payload`` (kind ``confirm`` or ``ask``), read from the server. A failure to write the request
    (the bot is not in the channel) is the caller's; every other failure is ``EdgeDown``."""
    _member(api, channel_id, me)
    place = {"channel_id": channel_id, **({"root_id": root_id} if root_id else {})}
    dm = _edge_dm(api, me, edge)
    post = {"channel_id": dm, "message": REQUEST_TEXT,
            "props": dict(props or {}, **{attest.CARD_REQUEST: dict(payload, place=place)})}
    req = api("POST", "/posts", post)
    try:
        card_id = _answer(_execute(api, conn, dm, "", req["id"]))
        card = api("GET", f"/posts/{card_id}") or {}
        meta = attest.card_of(card, edge)
        if not (meta and meta.get("request") == req["id"] and meta["requester"] == me):
            raise EdgeDown(DOWN + " (the post it named is not its card for this request)")
    except EdgeDown:
        _drop(api, req["id"])
        raise
    except (OSError, ValueError, KeyError, TypeError):
        _drop(api, req["id"])
        raise EdgeDown(DOWN)
    _drop(api, req["id"])
    return card


def change(api: Api, conn: dict, card: dict, payload: dict, props: Optional[dict] = None) -> None:
    """The edge closes or redraws its own card of this bot (``payload`` kind ``close`` or ``redraw``); the request goes into
    the card's thread and is deleted after. ``EdgeDown`` when the edge does not answer or refuses."""
    me = (api("GET", "/users/me") or {})["id"]
    dm = _edge_dm(api, me, card["user_id"])          # the card's author is the edge account
    post = {"channel_id": dm, "message": REQUEST_TEXT,
            "props": dict(props or {}, **{attest.CARD_REQUEST: dict(payload, card=card["id"])})}
    req = api("POST", "/posts", post)
    try:
        got = _answer(_execute(api, conn, dm, "", req["id"]))
        if got != card["id"]:
            raise EdgeDown(DOWN)
    except EdgeDown:
        raise
    except (OSError, ValueError, KeyError, TypeError):
        raise EdgeDown(DOWN)
    finally:
        _drop(api, req["id"])
