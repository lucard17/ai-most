"""The edge draws the cards (spec: edge, "The edge publishes a card on its bot's request"; "No role's bot can change a card").

A *card* is a confirmation or a question with buttons. It is a post of the edge account, because a button carries a hidden
context that the chat server shows to nobody and the press callback does not say which button was pressed: whoever wrote the
buttons decides what each of them means. A role's bot therefore never draws one. It posts a short *card request*
(``aimost_card_request``: kind ``confirm`` | ``ask`` | ``close`` | ``redraw``) as itself and calls the existing slash command
``/agent card <request post id>`` with the same bot; the chat server calls the edge, which reads the request from the server,
checks it, draws the card, publishes it in the request's channel and thread and answers ``card <post id>``. A refused request
is answered ``refused: <reason>``.

What the edge checks of a request: the caller is a bot and the request post's author is that caller; the post is in the channel
the command was called in, not deleted, at most 60 seconds old and not served before (the served ids are kept a day); the
content passes the checks the bridge uses (``confirm_spec.check``, ``questions.check``), and the addressees are people the
server knows, not bots. ``close`` and ``redraw`` act only on a card of the edge whose requester is the caller.

A card's buttons are signed with a key only the edge holds (``EDGE_CARD_SECRET``, else derived from ``EDGE_MASTER``; never
``EDGE_SECRET``, which a session can read) and carry the card's nonce, which ``aimost_card`` repeats. A press counts only on a
post of the edge account whose ``edit_at`` is the one the edge's own last write left: every write the edge makes to its card
goes through the posts API and its ``edit_at`` is kept (``<data dir>/edge-cards.json``). With the server's default permissions
a bot cannot edit or delete another account's post; ``aimost setup --check`` fails on a bot that could.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import re
import threading
import time
import urllib.error
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

from . import attest, confirm, confirm_spec, heartbeat, names, paths, questions
from .names import P

if TYPE_CHECKING:  # pragma: no cover
    from .commands import Call
    from .edge import Edge

REQUEST_MAX_AGE_MS = 60_000
SERVED_KEEP_MS = 86_400_000
EDITS_KEEP = 5000
KINDS = ("confirm", "ask", "close", "redraw")
DECLINE = "🚫 Decline"
ASK_ABOUT = "❓"
NOT_A_CARD = "This card was not drawn by the edge — your press does not count."
EDITED = "This card was changed by someone other than the edge — your press does not count."
ANSWERED = "This confirmation has already been answered."
DECLINED_TEXT = "🚫 The question was declined — the answer is not taken. If it still matters, write in the thread."


class Refused(Exception):
    """A request the edge does not serve; the text goes to the bot that asked."""


# ── the edge-only key ────────────────────────────────────────────────────────────────────────────────────────────────────
def card_key(edge: "Edge") -> str:
    """The key that signs the buttons of cards: ``EDGE_CARD_SECRET``, else derived from ``EDGE_MASTER``. Never
    ``EDGE_SECRET``: a session may read that one. "" — the edge has none, and draws no card."""
    if edge.card_secret:
        return edge.card_secret
    if edge.master:
        return hmac.new(edge.master.encode(), b"card", hashlib.sha256).hexdigest()
    return ""


def _canon(ctx: dict) -> bytes:
    return ("card|" + json.dumps({k: v for k, v in ctx.items() if k != "csig"}, sort_keys=True, ensure_ascii=False,
                                 separators=(",", ":"))).encode()


def sign(edge: "Edge", ctx: dict) -> str:
    return hmac.new(card_key(edge).encode(), _canon(ctx), hashlib.sha256).hexdigest()


PLUGIN_ID = re.compile(r"p\d+s\d+")      # the id ``questions.sink_actions`` gives a sink's button; the edge draws no other


def points_at_edge(edge: "Edge", url) -> bool:
    """An extra layer: a URL that names the edge's own host and port, in the spellings of scheme, case, path and trailing
    slash — not an IP address of it, nor a host with a trailing dot. What protects is the id rule of ``seal``: a sink's
    button is never signed, whatever it points at."""
    u = str(url or "").strip()
    host = urllib.parse.urlsplit(u if "://" in u else "//" + u)
    mine = urllib.parse.urlsplit(edge.action_url)
    return (host.hostname or "").lower() == (mine.hostname or "").lower() and \
        (host.port or (443 if host.scheme == "https" else 80)) == (mine.port or (443 if mine.scheme == "https" else 80))


def seal(edge: "Edge", atts: List[dict], nonce: str) -> List[dict]:
    """The attachments with each of the edge's own buttons carrying the card's nonce and a signature of its context. A
    plugin's buttons — the sink's, whatever URL they carry — are left as the plugin gave them: never signed."""
    for att in atts:
        for a in att.get("actions") or []:
            i = a.get("integration") or {}
            if i.get("url") != edge.action_url or PLUGIN_ID.fullmatch(str(a.get("id") or "")):
                continue
            ctx = dict(i.get("context") or {}, card=nonce)
            ctx["csig"] = sign(edge, ctx)
            i["context"] = ctx
    return atts


def sealed(edge: "Edge", ctx: dict, meta: dict) -> bool:
    """A button context the edge made for this card: its signature holds and it names the card's nonce."""
    key = card_key(edge)
    return bool(key and isinstance(ctx.get("csig"), str) and ctx.get("card") and ctx.get("card") == meta.get("nonce")
                and hmac.compare_digest(ctx["csig"].encode(), sign(edge, ctx).encode()))


# ── what the edge keeps: the requests it served and the last edit it made to each card ───────────────────────────────────
def _file(edge: "Edge") -> Path:
    return edge.data_dir / "edge-cards.json"


def _load(edge: "Edge") -> dict:
    try:
        d = json.loads(_file(edge).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    if not isinstance(d, dict):
        d = {}
    d.setdefault("served", {})
    d.setdefault("edits", {})
    d.setdefault("specs", {})
    d.setdefault("snaps", {})
    return d


def _save(edge: "Edge", d: dict) -> None:
    now = int(time.time() * 1000)
    d["served"] = {k: v for k, v in d["served"].items() if now - v < SERVED_KEEP_MS}
    for key in ("edits", "snaps", "specs"):
        keep = dict(list(d[key].items())[-EDITS_KEEP:])
        if key == "edits":
            for gone in sorted(set(d[key]) - set(keep)):
                edge.log(f"card {gone}: the record of the edge's last write is dropped (cap {EDITS_KEEP}) — a press on it "
                         "is refused as edited")
        d[key] = keep
    f = _file(edge)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = Path(f"{f}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(d), encoding="utf-8")
    paths.replace(tmp, f)


def _spec_hash(spec) -> str:
    return hashlib.sha256(json.dumps(spec, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def remember_spec(edge: "Edge", post_id: str, spec: dict) -> None:
    """What the edge published of a question: a redraw is drawn only from a spec that still hashes to this."""
    d = _load(edge)
    d["specs"][post_id] = _spec_hash(spec)
    _save(edge, d)


def _content_hash(post: dict) -> str:
    """The card's text and props without ``aimost_answers`` — what only the edge writes."""
    props = {k: v for k, v in (post.get("props") or {}).items() if k != P("answers")}
    return hashlib.sha256(json.dumps([post.get("message") or "", props], sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _answers(post: dict) -> dict:
    a = (post.get("props") or {}).get(P("answers"))
    return a if isinstance(a, dict) else {}


def remember_edit(edge: "Edge", post_id: str, edit_at: int, post: Optional[dict] = None) -> None:
    """The ``edit_at`` of the edge's own write, and — from the post as the server holds it — what the edge wrote: a hash of the
    content and the answers (``unedited`` lets a plugin's ``done`` mark through, nothing else)."""
    d = _load(edge)
    d["edits"].pop(post_id, None)
    d["edits"][post_id] = int(edit_at or 0)
    d["snaps"].pop(post_id, None)
    if post is not None:
        d["snaps"][post_id] = {"content": _content_hash(post), "answers": _answers(post)}
    _save(edge, d)


def _only_done_marks_added(was: dict, now: dict) -> bool:
    """``now`` differs from ``was`` only by new entries a plugin marked ``done``: an entry once written — an answer the
    edge took or an earlier ``done`` mark — is neither removed nor changed (a reader takes the option from the card when
    the plugin's reply names only the person)."""
    if any(k not in now or now[k] != v for k, v in was.items()):
        return False
    return all(isinstance(v, dict) and v.get("done") for k, v in now.items() if k not in was)


def unedited(edge: "Edge", post: dict) -> bool:
    """The post is as the edge's own last write left it: its ``edit_at`` is that write's, or it is newer only because a sink's
    plugin on the server added ``done`` marks to ``aimost_answers`` (spec: authority) — content, spec and every answer the
    edge took are as written (none written: the post was never edited)."""
    d = _load(edge)
    pid = post.get("id")
    at = int(post.get("edit_at") or 0)
    if at == int(d["edits"].get(pid, 0)):
        return True
    snap = d["snaps"].get(pid)
    now = _answers(post)
    ok = bool(snap and snap.get("content") == _content_hash(post) and now != (snap.get("answers") or {})
              and _only_done_marks_added(snap.get("answers") or {}, now))
    if ok:
        remember_edit(edge, pid, at, post)   # the marks seen are now fixed: a later change of one is an edit
    return ok


def write(edge: "Edge", post_id: str, message: Optional[str], props: dict) -> dict:
    """Every change to a card, through the posts API; the ``edit_at`` the server answers with is kept."""
    body: dict = {"props": props}
    if message is not None:
        body["message"] = message
    out = edge.api("PUT", f"/posts/{post_id}/patch", body) or {}
    if not out.get("edit_at") or "props" not in out:
        out = edge.api("GET", f"/posts/{post_id}") or {}
    remember_edit(edge, post_id, out.get("edit_at") or 0, out)
    return out


# ── the request ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _post(edge: "Edge", post_id: str, what: str) -> dict:
    try:
        return edge.api("GET", f"/posts/{post_id}") or {}
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            raise Refused(f"{what} not found")
        raise


def _people(edge: "Edge", logins, what: str, need: bool = False) -> List[str]:
    out = []
    for x in logins or []:
        login = str(x).strip().lstrip("@")
        if not login:
            continue
        try:
            u = edge.api("GET", f"/users/username/{login}") or {}
        except urllib.error.HTTPError as e:
            if e.code == 404:
                raise Refused(f"{what} @{login} is not on the server")
            raise
        if u.get("is_bot"):
            raise Refused(f"{what} @{login} is a bot — buttons are pressed by people")
        out.append(login)
    if need and not out:
        raise Refused(f"no {what}")
    return list(dict.fromkeys(out))


def _label(req: dict, bot: dict) -> str:
    a = (req.get("props") or {}).get("agent")
    a = " ".join(a.split())[:64] if isinstance(a, str) else ""
    return a or bot.get("username") or ""


def _head(mention: List[str], bot: dict) -> str:
    """The first line: who is told, and which bot asks — the chat shows the edge account as the author."""
    return " ".join([f"@{u}" for u in mention] + [f"🗂 for @{bot.get('username') or '?'}"])


def serve(call: "Call") -> str:
    """``/agent card <request post id>`` → ``card <post id>`` or ``refused: <reason>``."""
    try:
        return "card " + _serve(call.edge, call)
    except Refused as r:
        call.edge.log(f"card: request {call.args[0] if call.args else '?'} refused: {r}")
        return f"refused: {r}"


def _serve(edge: "Edge", call: "Call") -> str:
    if not card_key(edge):
        raise Refused("the edge has no card key (EDGE_MASTER or EDGE_CARD_SECRET)")
    rid = call.args[0]
    req = _post(edge, rid, "the request")
    if not call.caller.get("is_bot"):
        raise Refused("a card is asked for by a bot")
    if req.get("user_id") != call.user_id:
        raise Refused("the request was written by another account than the caller")
    if not call.channel_id or req.get("channel_id") != call.channel_id:
        raise Refused("the request is not in the channel of the call")
    if req.get("delete_at"):
        raise Refused("the request is deleted")
    if int(time.time() * 1000) - int(req.get("create_at") or 0) > REQUEST_MAX_AGE_MS:
        raise Refused("the request is older than 60 seconds")
    body = (req.get("props") or {}).get(attest.CARD_REQUEST)
    foreign = names.mismatch(req.get("props"), "card_request")    # the key under another prefix only
    if foreign:
        raise Refused(foreign)                # before serve_once: not marked served
    if not isinstance(body, dict) or body.get("kind") not in KINDS:
        raise Refused("the post is not a card request")
    if _edge_dm(edge, call.channel_id, call.user_id):
        if body["kind"] in ("confirm", "ask"):    # the card goes to the place the request names, out of the request's sight
            req = dict(req, **_place(edge, body.get("place"), call.user_id))
    serve_once(edge, rid)
    bot = call.caller
    if body["kind"] == "confirm":
        return _confirm(edge, req, body, bot)
    if body["kind"] == "ask":
        return _ask(edge, req, body, bot)
    return _change(edge, body, bot)


def _edge_dm(edge: "Edge", channel_id: str, uid: str) -> bool:
    """The channel is the direct message of ``uid`` with the edge account — where a request notifies nobody."""
    try:
        if (edge.api("GET", f"/channels/{channel_id}") or {}).get("type") != "D":
            return False
        for who in (uid, edge.me()):
            edge.api("GET", f"/channels/{channel_id}/members/{who}")
    except Exception:
        return False
    return True


def _place(edge: "Edge", place, uid: str) -> dict:
    """``place`` of a card request: a channel the caller is a member of and, when given, a thread of that channel."""
    cid = place.get("channel_id") if isinstance(place, dict) else None
    if not isinstance(cid, str) or not re.fullmatch(r"[\w-]{1,64}", cid):
        raise Refused("the request names no place — {channel_id, root_id?} where the card goes")
    try:
        edge.api("GET", f"/channels/{cid}/members/{uid}")
    except Exception:
        raise Refused("the caller is not a member of the request's place")
    root = place.get("root_id") or ""
    if not root:
        return {"channel_id": cid, "root_id": ""}
    if not isinstance(root, str) or not re.fullmatch(r"\w{1,64}", root):
        raise Refused("the place's root_id is a post id")
    try:
        rp = edge.api("GET", f"/posts/{root}") or {}
    except Exception:
        raise Refused("the place's thread is not found")
    if rp.get("channel_id") != cid or rp.get("delete_at"):
        raise Refused("the place's thread is not in the place's channel")
    return {"channel_id": cid, "root_id": rp.get("root_id") or rp["id"]}


def serve_once(edge: "Edge", rid: str) -> None:
    """Mark a request post served; ``Refused`` when it was served before (the ids are kept a day). Shared with the admin
    plugin's ``/agent admin``: a post is one request, whichever verb it was sent with."""
    d = _load(edge)
    if rid in d["served"]:
        raise Refused("the request was served before")
    d["served"][rid] = int(time.time() * 1000)
    _save(edge, d)


def _publish(edge: "Edge", req: dict, message: str, props: dict) -> str:
    post = {"channel_id": req["channel_id"], "message": message, "props": props}
    if req.get("root_id"):
        post["root_id"] = req["root_id"]
    made = edge.api("POST", "/posts", post) or {}
    remember_edit(edge, made["id"], made.get("edit_at") or 0, made)
    return made["id"]


def _meta(kind: str, ident: dict, bot: dict, req: dict, nonce: str, agent: str) -> dict:
    return dict({"kind": kind, "requester": bot["id"], "request": req["id"], "agent": agent, "nonce": nonce,
                 "at": int(time.time() * 1000)}, **ident)


def _extra_buttons(edge: "Edge", ctx: dict, decline: bool, ask: bool) -> List[dict]:
    acts = []
    if decline:
        acts.append({"id": "decline", "name": DECLINE, "type": "button",
                     "integration": {"url": edge.action_url, "context": dict(ctx, kind="decline")}})
    if ask:
        acts.append({"id": "askabout", "name": ASK_ABOUT, "type": "button",
                     "integration": {"url": edge.action_url, "context": dict(ctx, kind="ask-about")}})
    return [{"text": "", "actions": acts}] if acts else []


def _cards(v) -> List[dict]:
    """The merge request lines the bridge's plugins gave, as strings only."""
    out = []
    for c in (v if isinstance(v, list) else [])[:confirm_spec.MRS_MAX]:
        if isinstance(c, dict) and isinstance(c.get("ref"), str):
            out.append({k: (str(c[k])[:300] if c.get(k) is not None else None) for k in
                        ("ref", "url", "title", "state", "sha", "ci") if k in c})
    return out


def _confirm(edge: "Edge", req: dict, body: dict, bot: dict) -> str:
    cid = body.get("id")
    if not isinstance(cid, str) or not confirm.ID_RE.match(cid):
        raise Refused("the confirmation id is eight hex digits")
    spec, errs = confirm_spec.check(body.get("spec"))
    if errs:
        raise Refused("the description does not pass: " + "; ".join(errs[:3]))
    to = _people(edge, body.get("to"), "who may press", need=True)
    mention = _people(edge, body.get("mention"), "mentioned person")
    life = body.get("life_s", confirm.TTL_S)   # a bridge older than the life setting sends none: the default life
    if not isinstance(life, (int, float)) or confirm.parse_life(life) is None:
        raise Refused(f"the life of the confirmation (life_s) is a positive number of seconds, at most {confirm.LIFE_MAX_S}")
    agent, nonce = _label(req, bot), secrets.token_hex(8)
    msg, atts = confirm.render_confirm_spec(cid, spec, _cards(body.get("cards")), agent, edge.action_url, {}, to=to,
                                            life=float(life))
    ctx = {"kind": "confirm", "v": 2, "id": cid, "agent": agent, "to": to}
    atts += _extra_buttons(edge, ctx, False, bool(body.get("ask_button")))
    atts = seal(edge, atts, nonce)
    props = {"attachments": atts, "agent": agent, P("confirm_request"): cid,
             attest.CARD: _meta("confirm", {"id": cid}, bot, req, nonce, agent)}
    return _publish(edge, req, _head(mention, bot) + "\n" + msg, props)


CHOICES = P("choices")     # the choices of a question of several parts not sent yet: display only, no record (spec: edge)
NOT_ALL_CHOSEN = "Not every question has a choice yet — choose one in each, then send."
ALREADY_SENT = "These answers were already sent."
SEND_LOCK = threading.Lock()   # one 📨 at a time: the second reads the card the first wrote


def draw_question(edge: "Edge", q: str, spec: dict, answers: dict, agent: str, nonce: str, ask_button: bool,
                  bot_name: str, choices: Optional[dict] = None) -> Tuple[str, list]:
    """The message and the sealed attachments of a question card, for the answers given so far and the choices not sent."""
    msg, atts = questions.render(q, spec, answers, agent, {}, edge.action_url, tag=False, drafts=choices)
    if len(answers) < len(spec["parts"]):
        atts += _extra_buttons(edge, {"q": q, "agent": agent, "to": spec.get("to")}, True, ask_button)
    return _head(spec.get("mention") or [], {"username": bot_name}) + "\n" + msg, seal(edge, atts, nonce)


def _ask(edge: "Edge", req: dict, body: dict, bot: dict) -> str:
    q = body.get("q")
    if not isinstance(q, str) or not q.startswith("ask-") or len(q) > 40 or any(c.isspace() for c in q):
        raise Refused("the question id is ask-<hex>")
    try:
        # strict=False: a numbered list that is not plainly its buttons' is the asking bridge's to refuse — an older
        # bridge did not, and its question is drawn as it was sent
        spec = questions.check(questions.norm_rec(json.loads(json.dumps(body.get("spec")))), strict=False)
        for n, part in enumerate(spec["parts"], 1):
            if part.get("actions"):
                part["actions"] = questions.sink_actions(part["actions"], n)
                if any(points_at_edge(edge, a["integration"]["url"]) for a in part["actions"]):
                    raise Refused(f"item {n}: a plugin button may not point at the edge — the edge draws its own buttons")
    except (questions.AskError, TypeError, ValueError, AttributeError, KeyError) as e:
        raise Refused(f"the question does not pass: {e}"[:300])
    spec["to"] = _people(edge, spec.get("to"), "addressee", need=True)
    spec["mention"] = _people(edge, spec.get("mention"), "mentioned person")
    agent, nonce = _label(req, bot), secrets.token_hex(8)
    ask_button = bool(body.get("ask_button"))
    msg, atts = draw_question(edge, q, spec, {}, agent, nonce, ask_button, bot.get("username") or "")
    props = {"attachments": atts, "agent": agent, P("question"): q, P("ask"): spec,
             attest.CARD: _meta("ask", {"q": q, "ask_button": ask_button}, bot, req, nonce, agent)}
    relay = (req.get("props") or {}).get("relay")
    if isinstance(relay, str) and relay:
        props["relay"] = relay[:64]
    post_id = _publish(edge, req, msg, props)
    remember_spec(edge, post_id, spec)
    return post_id


def _own_card(edge: "Edge", card_id, bot: dict) -> Tuple[dict, dict]:
    """The edge's own card of this requester: (the post, its ``aimost_card``)."""
    if not isinstance(card_id, str) or not card_id:
        raise Refused("no card named")
    post = _post(edge, card_id, "the card")
    meta = attest.card_of(post, edge.me())
    if not meta or meta["requester"] != bot["id"] or post.get("delete_at"):
        raise Refused("not a card of the edge asked for by the caller")
    return post, meta


def _change(edge: "Edge", body: dict, bot: dict) -> str:
    """``close`` (expired | cancelled | answered) and ``redraw``: the edge writes its own card, nothing else is touched."""
    post, meta = _own_card(edge, body.get("card"), bot)
    if not unedited(edge, post):
        raise Refused("the card was edited after the edge's last write — nothing is changed")
    props = dict(post.get("props") or {})
    if body["kind"] == "close":
        why = " ".join(str(body.get("why") or "").split())[:300]
        outcome = body.get("outcome")
        if outcome not in ("expired", "cancelled", "answered"):
            raise Refused("close: the outcome is expired, cancelled or answered")
        if meta.get("kind") == "confirm":
            if outcome == "answered":
                raise Refused("close: answered is for a question card, not a confirmation")
            if props.get(confirm.CLOSED):
                return post["id"]                          # closed already: a second close changes nothing
            mark = {"outcome": outcome, "why": why, "by": bot.get("username") or "", "at": int(time.time() * 1000)}
            done = props.get(P("confirm"))
            if done:
                if outcome != "cancelled" or not isinstance(done, dict) or done.get("answer") != "yes":
                    return post["id"]                      # pressed meanwhile: nothing to close
                # its requester withdraws a ✅: the outcome line stays, the withdrawal is added (spec: edge)
                props[confirm.CLOSED] = dict(mark, outcome="withdrawn")
                write(edge, post["id"], (post.get("message") or "").rstrip() + f"\n\n⏹ withdrawn: {why}", props)
                return post["id"]
            props["attachments"], props[confirm.CLOSED] = [], mark
            write(edge, post["id"], confirm.without_rule(post.get("message") or "") +
                  ("\n\n⌛ expired without an answer" if outcome == "expired" else f"\n\n⏹ cancelled: {why}"), props)
        elif outcome == "answered":
            where = body.get("where")
            if where not in ("terminal", "panel"):
                raise Refused("close: answered takes where terminal or panel")
            if not why:
                raise Refused("close: answered takes the answer")
            if props.get(P("cancelled")) or props.get(P("declined")) or props.get(P("answered")):
                return post["id"]
            if props.get(P("answers")):
                return post["id"]                          # chat answered a part first: the card keeps its press
            patch = questions.answered_patch(post, where, why, by=bot.get("username"))
            write(edge, post["id"], patch["message"], patch["props"])
        else:
            if props.get(P("cancelled")) or props.get(P("declined")) or props.get(P("answered")):
                return post["id"]
            patch = questions.cancelled_patch(post, why or "cancelled", by=bot.get("username"))
            write(edge, post["id"], patch["message"], patch["props"])
        return post["id"]
    if meta.get("kind") != "ask":
        raise Refused("redraw: a question card")
    if props.get(P("cancelled")) or props.get(P("declined")) or props.get(P("answered")):
        raise Refused("the question is closed — no buttons are drawn again")
    spec = props.get(P("ask")) or {}
    if _load(edge)["specs"].get(post["id"]) != _spec_hash(spec):
        raise Refused("the spec on the card is not the one the edge published")
    msg, atts = draw_question(edge, meta["q"], spec, _given(props), meta.get("agent") or "", meta["nonce"],
                              bool(meta.get("ask_button")), bot.get("username") or "", _choices(props))
    props["attachments"] = atts
    write(edge, post["id"], msg, props)
    return post["id"]


def _given(props: dict) -> dict:
    """The answers the card shows: ``aimost_answers`` as ``render`` takes them."""
    marks = props.get(P("answers")) or {}
    return {k: {**({"option": m["option"]} if m.get("option") else {"text": m.get("text", "")}), "by": m["by"]}
            for k, m in marks.items() if isinstance(m, dict) and m.get("by")}


def _choices(props: dict) -> dict:
    c = props.get(CHOICES)
    return {k: v for k, v in c.items() if isinstance(v, dict)} if isinstance(c, dict) else {}


# ── a press on a card ────────────────────────────────────────────────────────────────────────────────────────────────────
def press(edge: "Edge", body: dict):
    """A button of a card: only the edge's own card, whose ``edit_at`` is the edge's last write, and a button the edge signed."""
    from .edge import RETRY, answered_text, gone_text
    ctx = body.get("context") or {}
    post_id = body.get("post_id")
    if not post_id or not body.get("user_id"):
        return 403, {"ephemeral_text": "aimost edge: foreign request"}
    try:
        post = edge.api("GET", f"/posts/{post_id}") or {}
        me = edge.me()
    except Exception as x:
        edge.log(f"post {post_id}: not read ({type(x).__name__})")
        return 200, {"ephemeral_text": RETRY}
    meta = attest.card_of(post, me)
    if not meta:
        edge.log(f"press on {post_id}: not a card of the edge")
        return 200, {"ephemeral_text": NOT_A_CARD}
    if not sealed(edge, ctx, meta):
        edge.log(f"press on {post_id}: the button is not one the edge signed for this card")
        return 403, {"ephemeral_text": "aimost edge: foreign request"}
    if not unedited(edge, post):
        edge.log(f"press on {post_id}: the card was edited after the edge's last write — not recorded")
        return 200, {"ephemeral_text": EDITED}
    uid = body["user_id"]
    user = edge.username(uid)
    kind = ctx.get("kind")
    props = dict(post.get("props") or {})
    if kind == "confirm":
        return _press_confirm(edge, post, props, ctx, uid, user)
    if kind == "ask-about":
        return _press_ask_about(edge, post, meta, ctx, body, uid, user, ctx.get("to"))
    spec = props.get(P("ask")) or {}
    if not spec:
        return 200, {"ephemeral_text": RETRY}
    to = spec.get("to")
    if not _may_press_ask(edge, meta, to, uid, user):
        verb = "decline it" if kind == "decline" else "answer it"
        return 200, {"ephemeral_text": f"This question is for {', '.join('@' + x for x in to)}: only they may {verb}. "
                                       "Write your opinion in the thread."}
    if props.get(P("cancelled")):
        return 200, {"ephemeral_text": gone_text(props[P("cancelled")])}
    if props.get(P("answered")):
        return 200, {"ephemeral_text": answered_text(props[P("answered")])}
    if props.get(P("declined")):
        return 200, {"ephemeral_text": DECLINED_TEXT}
    if kind == "discuss":
        return _press_discuss(edge, post, props, uid, user)
    if kind == "decline":
        return _press_decline(edge, post, props, spec, meta, uid, user)
    if kind == "send":
        return _press_send(edge, post, props, spec, meta, uid, user)
    return _press_part(edge, post, props, spec, meta, ctx, body, uid, user)


def _press_confirm(edge: "Edge", post: dict, props: dict, ctx: dict, uid: str, user: str):
    from .edge import NOT_RECORDED
    closed = props.get(confirm.CLOSED)
    if isinstance(closed, dict):                           # a stale screen: no record, no change (spec: edge)
        return 200, {"ephemeral_text": f"⏹ This confirmation is closed: {closed_why(closed)} — the press is not taken"}
    to = ctx.get("to")
    if to and user not in to:
        return 200, {"ephemeral_text": f"Confirmed by {' or '.join('@' + x for x in to)} — your press does not count. "
                                       "Write your opinion in the thread."}
    if props.get(P("confirm")):
        return 200, {"ephemeral_text": ANSWERED}
    rec = edge.record_press(post["id"], uid, user, "confirm", props, id=ctx["id"], answer=ctx["answer"])
    if not rec:
        return 200, {"ephemeral_text": NOT_RECORDED}
    done = {"answer": ctx["answer"], "by": user, "user_id": uid, "id": ctx["id"], "at": rec["at"]}
    props["attachments"], props[P("confirm")] = [], done
    write(edge, post["id"], confirm.confirm_done(post.get("message") or "", done), props)
    return 200, {}


def closed_why(mark: dict) -> str:
    """The reason a closed confirmation names to a press on it."""
    if mark.get("outcome") == "expired":
        return "expired without an answer"
    return " ".join(str(mark.get("why") or mark.get("outcome") or "closed").split())[:300]


def _press_discuss(edge: "Edge", post: dict, props: dict, uid: str, user: str):
    from .edge import NOT_RECORDED
    dm = dict(props.get(P("discuss")) or {})
    if uid in dm:
        return 200, {"ephemeral_text": "The discussion is already open — in your DM with the session's bot."}
    rec = edge.record_press(post["id"], uid, user, "discuss", props)
    if not rec:
        return 200, {"ephemeral_text": NOT_RECORDED}
    dm[uid] = {"at": rec["at"], "by": user}
    props[P("discuss")] = dm
    write(edge, post["id"], None, props)
    return 200, {"ephemeral_text": "💬 The discussion opens in your DM with the session's bot in a few seconds."}


def _press_decline(edge: "Edge", post: dict, props: dict, spec: dict, meta: dict, uid: str, user: str):
    from .edge import NOT_RECORDED
    rec = edge.record_press(post["id"], uid, user, "answer", props, declined=True)
    if not rec:
        return 200, {"ephemeral_text": NOT_RECORDED}
    props["attachments"] = []
    props[P("declined")] = {"by": user, "user_id": uid, "at": rec["at"]}
    shown = {k: v for k, v in spec.items() if k != "mention"}
    head = post.get("message", "").split("\n", 1)[0]
    write(edge, post["id"], f"{head}\n❓ {questions.title(shown) or meta.get('q')}\n\n🚫 declined — @{user}", props)
    return 200, {}


def _ask_confirmers(edge: "Edge", meta: dict) -> List[str]:
    """Chat ids of the role's owner, co-owners and confirmers, read from the asking bot's heartbeat; [] when there is
    none, it is stale or it cannot be read — then only the addressees may press (an older bridge lists none)."""
    if meta.get("kind") != "ask":
        return []
    try:
        hb = heartbeat.fetch(edge.api, meta.get("requester") or "")
    except Exception as x:
        edge.log(f"heartbeat of {meta.get('requester')}: not read ({type(x).__name__})")
        return []
    if not hb or heartbeat.offline(hb):
        return []
    return [x for x in (hb.get("confirmers") or []) if isinstance(x, str)]


def _may_press_ask(edge: "Edge", meta: dict, to, uid: str, user: str) -> bool:
    """A press on a question card is taken from an addressee or from the asking role's owner, co-owner or confirmer."""
    return not to or user in to or uid in _ask_confirmers(edge, meta)


def _press_ask_about(edge: "Edge", post: dict, meta: dict, ctx: dict, body: dict, uid: str, user: str, to):
    if not _may_press_ask(edge, meta, to, uid, user):
        return 200, {"ephemeral_text": f"Only {', '.join('@' + x for x in to)} may ask about this card."}
    from .edge import MOBILE_HINT
    state = {k: v for k, v in ctx.items() if k not in ("secret", "sig", "csig")}
    state.update(post_id=post["id"], kind="ask-about")
    state["sig"] = edge.state_sig(state)
    edge.api("POST", "/actions/dialogs/open", {
        "trigger_id": body.get("trigger_id"), "url": edge.dialog_url,
        "dialog": {"callback_id": "ask-about", "title": "Ask about this card", "submit_label": "Ask",
                   "introduction_text": "Your question reaches the session as a question, not as an answer: the card "
                                       "stays open.\n\n" + MOBILE_HINT,
                   "state": json.dumps(state),
                   "elements": [{"display_name": "Question", "name": "question", "type": "textarea",
                                 "max_length": 2000}]}})
    return 200, {"ephemeral_text": MOBILE_HINT}


def _press_part(edge: "Edge", post: dict, props: dict, spec: dict, meta: dict, ctx: dict, body: dict, uid: str, user: str):
    from .edge import MOBILE_HINT, NOT_RECORDED
    try:
        n = int(ctx["part"])
        part = spec["parts"][n - 1]
        if n < 1:
            raise IndexError
    except (KeyError, ValueError, IndexError, TypeError):
        return 200, {"ephemeral_text": NOT_RECORDED}
    if ctx.get("custom"):
        state = {k: v for k, v in ctx.items() if k not in ("secret", "sig", "csig")}
        state["post_id"] = post["id"]
        state["sig"] = edge.state_sig(state)
        edge.api("POST", "/actions/dialogs/open", {
            "trigger_id": body.get("trigger_id"), "url": edge.dialog_url,
            "dialog": {"callback_id": "custom", "title": f"{ctx['q']} · {part['title']}"[:24], "submit_label": "Answer",
                       "introduction_text": "".join(x + "\n\n" for x in (part.get("text"), questions.legend(part))
                                                    if x) + MOBILE_HINT,
                       "state": json.dumps(state),
                       "elements": [{"display_name": "Answer", "name": "answer", "type": "textarea",
                                     "max_length": 2000}]}})
        return 200, {"ephemeral_text": MOBILE_HINT}
    try:
        m = int(ctx["option"])
        if not 1 <= m <= len(part["options"]):
            raise ValueError
    except (KeyError, ValueError, TypeError):
        return 200, {"ephemeral_text": NOT_RECORDED}
    if questions.choosing(spec):
        _choose(edge, post, props, spec, meta, str(n), {"option": m}, uid, user)
        return 200, {}
    rec = edge.record_press(post["id"], uid, user, "answer", props, part=str(n), option=m)
    if not rec:
        return 200, {"ephemeral_text": NOT_RECORDED}
    _answered(edge, post, props, spec, meta, str(n), {"option": m}, uid, user, rec)
    return 200, {}


def _choose(edge: "Edge", post: dict, props: dict, spec: dict, meta: dict, part: str, what: dict, uid: str,
            user: str) -> None:
    """A question of several parts (``questions.choosing``): a press is a choice, not an answer — the card shows it with ✅,
    it can change, and nothing is recorded or reaches the session until "📨 Send answers"."""
    choices = _choices(props)
    choices[part] = dict(what, by=user, user_id=uid)
    props[CHOICES] = choices
    _redraw_own(edge, post, props, spec, meta)


def _redraw_own(edge: "Edge", post: dict, props: dict, spec: dict, meta: dict) -> None:
    msg, atts = draw_question(edge, meta["q"], spec, _given(props), meta.get("agent") or "", meta["nonce"],
                              bool(meta.get("ask_button")), edge.username(meta["requester"]), _choices(props))
    props["attachments"] = atts
    write(edge, post["id"], msg, props)


def _press_send(edge: "Edge", post: dict, props: dict, spec: dict, meta: dict, uid: str, user: str):
    """"📨 Send answers": every chosen part becomes an answer at once. Each part is recorded as a press of its own (an
    ``answer`` record, as a single press is), all naming the same ``batch`` and its ``batch_parts``, so the bridge puts
    them into the session's inbox as one event; the presser of 📨 is who answers."""
    from .edge import NOT_RECORDED, RETRY, _now_ms
    if not questions.choosing(spec):
        return 200, {"ephemeral_text": NOT_RECORDED}
    with SEND_LOCK:
        try:                    # the card as it is now, not as this press read it: a 📨 just before may have sent it
            post = edge.api("GET", f"/posts/{post['id']}") or {}
        except Exception as x:
            edge.log(f"post {post.get('id')}: not read ({type(x).__name__})")
            return 200, {"ephemeral_text": RETRY}
        if not unedited(edge, post):
            return 200, {"ephemeral_text": EDITED}
        return _send(edge, post, dict(post.get("props") or {}), spec, meta, uid, user, NOT_RECORDED, _now_ms)


def _send(edge: "Edge", post: dict, props: dict, spec: dict, meta: dict, uid: str, user: str, not_recorded: str,
          now_ms) -> Tuple[int, dict]:
    given, choices = _given(props), _choices(props)
    todo = [str(n) for n in range(1, len(spec["parts"]) + 1) if str(n) not in given]
    if not todo:
        return 200, {"ephemeral_text": ALREADY_SENT}
    if any(k not in choices for k in todo):
        return 200, {"ephemeral_text": NOT_ALL_CHOSEN}
    batch = f"{post['id']}:{now_ms()}"
    marks = dict(props.get(P("answers")) or {})
    for k in todo:
        what = {x: choices[k][x] for x in ("option", "text") if choices[k].get(x)}
        rec = edge.record_press(post["id"], uid, user, "answer", props, part=k, batch=batch, batch_parts=todo, **what)
        if not rec:
            return 200, {"ephemeral_text": not_recorded}
        marks[k] = dict(what, by=user, user_id=uid, at=rec["at"])
    props[P("answers")] = marks
    props.pop(CHOICES, None)
    _redraw_own(edge, post, props, spec, meta)
    return 200, {}


def _answered(edge: "Edge", post: dict, props: dict, spec: dict, meta: dict, part: str, what: dict, uid: str, user: str,
              rec: dict) -> None:
    """The card shows the choice: the answers so far, the part redrawn, written by the edge through the posts API."""
    marks = dict(props.get(P("answers")) or {})
    marks[part] = dict(what, by=user, user_id=uid, at=rec["at"])
    answers = {k: {**({"option": m["option"]} if m.get("option") else {"text": m.get("text", "")}), "by": m["by"]}
               for k, m in marks.items() if isinstance(m, dict) and m.get("by")}
    bot = edge.username(meta["requester"])
    msg, atts = draw_question(edge, meta["q"], spec, answers, meta.get("agent") or "", meta["nonce"],
                              bool(meta.get("ask_button")), bot)
    props["attachments"], props[P("answers")] = atts, marks
    write(edge, post["id"], msg, props)


def dialog(edge: "Edge", st: dict, body: dict):
    """The submission of a dialog the edge opened on a card: the typed answer of a part, or a question about the card."""
    from .edge import NOT_RECORDED, RETRY, answered_text, gone_text
    post_id = st.get("post_id")
    try:
        post = edge.api("GET", f"/posts/{post_id}") or {}
        me = edge.me()
    except Exception as x:
        edge.log(f"post {post_id}: not read ({type(x).__name__})")
        return 200, {"errors": {"answer": RETRY}}
    meta = attest.card_of(post, me)
    if not meta or st.get("card") != meta.get("nonce"):
        return 403, {}
    props = dict(post.get("props") or {})
    uid = body["user_id"]
    user = edge.username(uid)
    if not unedited(edge, post):
        return 200, {"errors": {"answer": EDITED}}
    sub = body.get("submission") or {}
    if st.get("kind") == "ask-about":
        to = (props.get(P("ask")) or {}).get("to") or st.get("to")
        text = (sub.get("question") or "").strip()
        if not _may_press_ask(edge, meta, to, uid, user):
            return 200, {"errors": {"question": f"only {', '.join('@' + x for x in to)} may ask about this card"}}
        if not text:
            return 200, {"errors": {"question": "empty question"}}
        if not edge.record_press(post_id, uid, user, "question", props, text=text):
            return 200, {"errors": {"question": NOT_RECORDED}}
        if not edge.press_posts:
            write(edge, post_id, None, props)          # the record in the card is the only change a question makes
        return 200, {}
    spec = props.get(P("ask")) or {}
    if not spec:
        return 200, {"errors": {"answer": RETRY}}
    to = spec.get("to")
    if not _may_press_ask(edge, meta, to, uid, user):
        return 200, {"errors": {"answer": f"the question is for {', '.join('@' + x for x in to)}"}}
    if props.get(P("cancelled")):
        return 200, {"errors": {"answer": gone_text(props[P("cancelled")])}}
    if props.get(P("answered")):
        return 200, {"errors": {"answer": answered_text(props[P("answered")])}}
    if props.get(P("declined")):
        return 200, {"errors": {"answer": DECLINED_TEXT}}
    text = (sub.get("answer") or "").strip()
    if not text:
        return 200, {"errors": {"answer": "empty answer"}}
    part = str(st["part"])
    if questions.choosing(spec):
        _choose(edge, post, props, spec, meta, part, {"text": text}, uid, user)
        return 200, {}
    rec = edge.record_press(post_id, uid, user, "answer", props, part=part, text=text)
    if not rec:
        return 200, {"errors": {"answer": NOT_RECORDED}}
    _answered(edge, post, props, spec, meta, part, {"text": text}, uid, user, rec)
    return 200, {}
