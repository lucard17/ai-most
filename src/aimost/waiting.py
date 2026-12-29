"""Question upkeep on the bridge side (questions spec): answers from the edge's marks, the "Waiting for you" pin, reminders,
snoozes, "not relevant", discussions in a DM, deadlines and the registry backfill.

The bridge (``aimost link``) calls two things:

* ``on_post(conn, post)`` — for every new version of a post written by one of the connection's bots, or of a *card* the edge
  account drew at one of their requests (``attest.card_of``): the edge leaves its marks in the post's props
  (``aimost_answers``, ``aimost_declined``, ``aimost_waiting_drop``, ``aimost_waiting_snooze``, ``aimost_discuss``) and a
  *press record* in the post's thread, authored by the edge account (``attest``). This module acts once on what the
  records say and never on the props: the props are written by the post's author, a bot, which may put anything there
  ("the owner answered"). A claim in the props with no record leaves one ``not-routed`` record, ``press-not-attested``.
* ``tick(conn)`` — every loop: deadlines (``--ttl``), the pin, reminders. Cheap when nothing changed.

``backfill(conn, days)`` records into the registry open button questions asked past it (``aimost link backfill-asks``).

Connection keys: ``WAITING_POST`` — the bot role that keeps the pin and writes reminders (off when empty),
``WAITING_REMIND_AFTER_H`` (1), ``WAITING_REMIND_REPEAT_H`` (2), ``WAITING_DIGEST_AT`` (``10:00,18:00``, local time),
``BACKFILL_DAYS`` (14), ``BACKFILL_SNOOZE_DAYS`` (7).

Answer sinks (extensions spec): registered by plugins in ``plugins.ANSWER_SINKS`` (interface there). Only the owner's
press reaches a sink; a sink switched off for the connection counts as not installed.

State — ``paths.link_state_dir()``: ``<conn>.answered.json``, ``<conn>.waiting.json``, ``<conn>.remind.json``; snoozes and
discussions — ``askstore``.
"""

from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import askstore, attest, cardreq, connections, inbox, mattermost, mirror, paths, plugins, questions, trace
from .linkctx import Ctx, _ctx, context  # noqa: F401  (the per-connection context lives with the bridge)
from .names import P

MARK_PROPS = (P("answers"), P("declined"), P("waiting_drop"), P("waiting_snooze"), P("discuss"))
PIN_PROP = P("waiting")
CHAT_SECTION = "Chat questions"
READBACK = (f"\n{inbox.FREE_TEXT_MARK} — before acting, retell it in the thread by its consequences: what changes, what "
            "does not, an example; with buttons “✅ right” / “✏️ not so” (`aimost post --thread <thread> --to <who> "
            "--ask …`)")
SNOOZE_LOCK = threading.Lock()      # <conn>.snooze.json: the main loop and the backfill thread


SinkRefused = plugins.SinkRefused


def log(msg: str) -> None:
    import sys
    sys.stderr.write("aimost link: " + msg + "\n")
    sys.stderr.flush()


def _f(conn: dict, key: str, default: float) -> float:
    try:
        return float(conn.get(key) or default)
    except ValueError:
        log(f"[{conn.get('NAME')}] {key}={conn.get(key)!r} is not a number, using {default:g}")
        return float(default)


def _jload(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def _jsave(p: Path, obj) -> None:
    paths.private_dir(p.parent)
    tmp = p.with_name("." + p.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    paths.replace(tmp, p)


def _now_ms() -> int:
    return int(time.time() * 1000)


def age(ms: float, now_ms: float) -> str:
    m = max(0, int((now_ms - ms) / 60000))
    return f"{m} min" if m < 60 else f"{m // 60} h" if m < 48 * 60 else f"{m // 1440} d"


# ── per-connection context ─────────────────────────────────────────────────────────────────────────────────────────────
def put_event(to_role: str, text: str, **kw) -> None:
    """An event of the bridge's chat paths (answers, questions about a card, confirmation presses): marked
    ``src: chat``, so the dialog database records it."""
    kw["extra"] = dict(kw.get("extra") or {}, src="chat")
    try:
        inbox.Inbox(to_role).put(text, **kw)
    except Exception as e:
        log(f"{to_role}: event not written: {e}")


def cancel_in_place(ctx: Ctx, who: str, post: dict, why: str) -> int:
    """Cancel the card of a question of role ``who``: the edge closes its own card on that bot's request (``cardreq``) —
    no bot edits a card. → the time the edge wrote on it."""
    cardreq.change(lambda m, p, b=None: ctx.api(m, p, b, who=who), ctx.c, post,
                   {"kind": "close", "outcome": "cancelled", "why": why}, props={"agent": who})
    got = ctx.api("GET", f"/posts/{post['id']}", who=who)
    return int(((got.get("props") or {}).get(P("cancelled")) or {}).get("at") or _now_ms())


def own_card(ctx: Ctx, post: dict) -> Optional[str]:
    """The role whose bot asked for this card of the edge account, None — not a card of this connection's bots."""
    card = attest.card_of(post, ctx.edge_id())
    return next((n for n, i in ctx.ids.items() if i == card["requester"]), None) if card else None


# ── marks of the edge on a post ────────────────────────────────────────────────────────────────────────────────────────
def on_post(conn: dict, post: dict, who: Optional[str] = None, force: bool = False) -> None:
    """Act on the edge's presses on a post. Only posts written by the connection's own bots, and cards the edge drew at
    their request, count; ``force`` — look at the records although the props show no mark (a question about a card leaves
    only a record)."""
    props = post.get("props") or {}
    if not force and not any(props.get(k) for k in MARK_PROPS + (attest.PRESSES,)):   # a card's own records, too
        return
    ctx = context(conn)
    if not ctx.bots:
        return
    if attest.card_of(post, ctx.edge_id()):
        mine = own_card(ctx, post)
        if not mine:
            return
        who = who or mine
    elif post.get("user_id") not in ctx.ids.values():
        return
    else:
        who = who or next((n for n, i in ctx.ids.items() if i == post.get("user_id")), None)
    try:
        recs = ctx.presses(post["id"], who)
    except Exception as e:
        log(f"[{ctx.name}] post {post.get('id', '')[:6]}: presses not read ({type(e).__name__}) — nothing counted")
        return
    for keys, fn in (((P("answers"), P("declined")), on_answers), ((P("waiting_drop"),), on_waiting_drop),
                     ((P("waiting_snooze"),), on_waiting_snooze), ((P("discuss"),), on_discuss)):
        if any(props.get(k) for k in keys):
            try:
                fn(ctx, post, who, recs)
            except Exception as e:
                log(f"[{ctx.name}] post {post.get('id', '')[:6]}: {keys[0]}: {e}")
    try:
        on_questions(ctx, post, who, recs)
    except Exception as e:
        log(f"[{ctx.name}] post {post.get('id', '')[:6]}: questions about the card: {e}")
    unattested(ctx, post, recs)


def _claimed(props: dict) -> Dict[str, set]:
    """What the props claim, by the kind of press that would stand behind it (a ``done`` answer is the plugin's own)."""
    ans = attest.claimed(props, P("answers"))
    return {"answer": {k for k, a in ans.items() if not a.get("done")},
            "waiting-drop": set(attest.claimed(props, P("waiting_drop"))),
            "waiting-snooze": {str(m.get("key") or k) for k, m in attest.claimed(props, P("waiting_snooze")).items()},
            "discuss": set((props.get(P("discuss")) or {}) if isinstance(props.get(P("discuss")), dict) else ())}


def _recorded(recs: List[dict]) -> Dict[str, set]:
    out: Dict[str, set] = {"answer": set(), "waiting-drop": set(), "waiting-snooze": set(), "discuss": set()}
    for r in recs:
        k = r.get("kind")
        if k == "answer":
            out[k].add(str(r.get("part")))
        elif k == "waiting-drop":
            out[k].add(str(r.get("q")))
        elif k == "waiting-snooze":
            out[k].add(str(r.get("key")))
        elif k == "discuss":
            out[k].add(str(r.get("user_id")))
    return out


def unattested(ctx: Ctx, post: dict, recs: List[dict]) -> None:
    """A post whose props claim a press that the edge has no record of: one ``not-routed`` record (``press-not-attested``)
    per post, no answer."""
    props = post.get("props") or {}
    have = _recorded(recs)
    if not any(v - have[k] for k, v in _claimed(props).items()):
        return
    path = ctx.state("unattested")
    seen = _jload(path, [])
    if post["id"] in seen:
        return
    _jsave(path, (seen + [post["id"]])[-2000:])
    asker = props.get("agent") or ""
    trace.record("not-routed", src="link", role=asker or None, conn=ctx.name, post=post["id"],
                 thread=post.get("root_id") or post["id"],
                 why="the post's properties claim a button press that the edge has no record of — not counted",
                 data={"rule": "press-not-attested"})
    log(f"[{ctx.name}] post {post['id'][:6]}: a press is claimed in the properties and the edge has no record of it — "
        "not counted")


def _shown(parts: list, part: int, a: dict) -> str:
    if a.get("text"):
        return a["text"]
    if 0 < part <= len(parts):
        opts = parts[part - 1].get("options") or []
        if 0 < int(a.get("option") or 0) <= len(opts):
            return opts[a["option"] - 1]
    return f"option {a.get('option')}"


def plugin_recorded(ctx: Ctx, asker: str, plugin: str, post_id: str, part: str, ref: str = "") -> dict:
    """What a sink's plugin says about the answer to the part of the post: ``{"user_id": …}`` and the option or text it
    recorded when it names one; {} — it says no, errors, does not answer in 5 s, or names another question. The plugin is
    named by the answer's ``done`` mark, which a bot could write: the bridge asks the plugin over the server
    (``GET /plugins/<id>/answer?post=<post id>&part=<n>`` → ``{"recorded": true, "user_id": …, "option": …, "q": …}``,
    through ``aimost api``, so the plugin must be in ``<config>/api-plugins``). A reply that carries ``q`` — the question it
    recorded the answer for, as the plugin knows it (``<plan>/Q-<n>``) — counts only when that is this question's ``ref`` in
    the registry; a reply without ``q`` is taken as before. A plugin that cannot be asked — the call is refused (not in
    ``<config>/api-plugins``, no bot, another connection), no answer in 5 s, an HTTP status other than 200, a body that is
    not JSON — leaves a line in the log, so that this is told apart from the plugin's own "no answer recorded"."""
    from . import cli_api
    # the plugin's name and the part come from a done mark a bot may write: the log line is kept on one line, bounded
    where = f"[{ctx.name}] {' '.join(str(plugin).split())[:40]}: post {post_id[:6]} part {str(part)[:12]} cannot be checked: "
    try:
        status, raw = cli_api.call(asker, ctx.name, "GET", f"/plugins/{plugin}/answer?post={post_id}&part={part}",
                                   None, 5.0)
    except cli_api.Refused as e:
        log(where + f"the call is refused ({' '.join(str(e).split())[:200]})")
        return {}
    except (OSError, ValueError) as e:
        log(where + f"the call failed ({' '.join(str(e).split())[:200]})")
        return {}
    if status != 200:
        log(where + f"HTTP {status}")
        return {}
    try:
        d = json.loads(raw.decode("utf-8", "replace"))
    except (ValueError, RecursionError):
        log(where + "the answer is not JSON")
        return {}
    if not (isinstance(d, dict) and d.get("recorded") is True and isinstance(d.get("user_id"), str)):
        return {}                                # the plugin's own word: it recorded no answer for this part
    if "q" in d and d["q"] != ref:
        log(f"[{ctx.name}] {plugin}: its answer is for {str(d['q'])[:60]!r}, not for this question — not counted")
        return {}
    return {x: d[x] for x in ("user_id", "option", "text") if x in d}


def asked_here(ctx: Ctx, p: dict) -> Optional[tuple]:
    """(the asking role, the question id, the role's record of it) when a role of this connection asked a question in this
    very post — by the role's own record (``askstore``), written when it asked — and the post is a question card of the edge
    account whose requester is that role's bot (or the relay's); None otherwise. A question card a bot drew is none, and the
    props of the post (``agent``, ``aimost_question``, ``sink``) name nobody."""
    card = attest.card_of(p, ctx.edge_id())
    if not card or card.get("kind") != "ask":
        return None
    for role in askstore.ask_roles():
        for q, r in askstore.asks(role).items():
            if r.get("post") != p["id"] or r.get("via") != ctx.name or card.get("q") != q:
                continue
            bots = {ctx.ids.get(connections.bot_role(ctx.c, role) or ""), ctx.ids.get(ctx.c.get("RELAY", "").strip())}
            if card["requester"] in bots - {None}:
                return role, q, r
    return None


def _may_answer_ids(ctx: Ctx, asker: str, to) -> set:
    """Who may answer a question of role ``asker``: its addressees and the role's owner, co-owners and confirmers."""
    return ctx.owner_ids(asker) | ctx.ids_of(to) | ctx.ids_of(connections.confirmers(ctx.c, asker))


def on_answers(ctx: Ctx, p: dict, who: Optional[str], recs: Optional[List[dict]] = None) -> None:
    """Answers pressed or typed through the edge: its records (``attest``), once each, only from those allowed — the
    addressees and the asking role's owner, co-owners and confirmers; a sink question — only the owner. A sink plugin
    that took the press itself marks the answer ``done`` in the props; that counts only when the plugin, asked over the
    server, says it recorded the answer for this post and part and names an allowed user. An answer given after the
    question was cancelled or declined
    does not count. The owner's "🚫 Decline" (an ``answer`` record with ``declined`` and no option) closes the question: one
    ``answer`` event marked ``declined``, no option, and the registry says so. The answer goes to the asking session as an
    ``answer`` event."""
    recs = ctx.presses(p["id"], who) if recs is None else recs
    props = p.get("props") or {}
    asked = asked_here(ctx, p)
    if not asked:
        log(f"[{ctx.name}] post {p['id'][:6]}: no question of any role was asked in it — its properties are not proof")
        return
    asker, q, reg = asked
    # the question is what the role itself recorded when it asked; the post's properties only draw it (parts, options)
    spec = dict(props.get(P("ask")) or {}, to=reg.get("to") or [])
    spec.pop("sink", None)
    if reg.get("sink"):
        spec["sink"] = reg["sink"]
        spec["ref"] = reg.get("ref") or spec.get("ref") or ""
    else:
        spec.pop("ref", None)
    sink = spec.get("sink") or ""
    allowed = {ctx.owner} if sink else _may_answer_ids(ctx, asker, spec.get("to"))
    rec = askstore.asks(asker).get(q)
    gone = [((props.get(P("cancelled")) or {}).get("at")), (rec or {}).get("cancelled_at")]
    gone = min([x for x in gone if x], default=None)
    # a decline by someone allowed to answer closes the question from its record on: what was recorded after it does not count
    declines = [r for r in recs if r.get("kind") == "answer" and r.get("declined") and r.get("user_id") in allowed]
    first_decline = min(declines, key=lambda r: (r["record_at"], r["record"]), default=None)
    ap = ctx.state("answered")
    answered = set(_jload(ap, []))
    parts = spec.get("parts") or []
    # a mirror of a terminal question: its answer names the dialog (``mirror``), and a relay's mirror reaches its role on
    # the registry's proof — the hook asked for it — whether or not this connection admits the role (questions spec)
    mirrored = reg.get("asked") == "terminal"
    mark = {"mirror": reg["tool"], "q": q} if mirrored and reg.get("tool") else {}
    reaches = connections.admitted(ctx.c, asker) or mirrored
    redraw = False
    # a one-part question is pressed on the text the role posted (the registry keeps its hash); a question of several parts
    # is redrawn after each part, so no single text stands for it
    one_text = reg.get("hash") if len(spec.get("parts") or []) == 1 else None
    items = [(str(r.get("part")), {x: r[x] for x in ("option", "text", "by", "user_id", "at", "record_at", "batch")
                                   if x in r}, "")
             for r in complete(recs) if r.get("kind") == "answer" and not r.get("declined")
             and (not one_text or r.get("hash") == one_text)]
    if sink:
        for part, c in sorted(attest.claimed(props, P("answers")).items()):
            if c.get("done") and isinstance(c["done"], str) and part.isdigit():
                said = plugin_recorded(ctx, asker, c["done"], p["id"], part, spec.get("ref") or "")
                if said:
                    items.append((part, dict(c, **said), c["done"]))
    items.sort(key=lambda x: (int(x[0]) if x[0].isdigit() else 0, x[1].get("at") or 0))
    sent: Dict[str, List[tuple]] = {}     # a batch ("📨 Send answers") → its parts: one event for all of them
    for part, a, done in items:
        k = f"{p['id']}:{part}:{a.get('at')}"
        # ``done`` — the sink's own side took the press and recorded the answer (its plugin said so over the server):
        # nothing is passed to the sink; that side checked the rights, and the user it names must still be allowed
        ok = (ctx.owner_ids(asker) | ctx.ids_of(spec.get("to"))) if done else allowed
        if k in answered or a.get("user_id") not in ok:
            continue
        answered.add(k)
        _jsave(ap, sorted(answered)[-5000:])
        if gone and (a.get("at") or 0) >= gone:
            log(f"[{ctx.name}] {q} item {part}: the question was cancelled — the answer does not count")
            continue
        if first_decline and a.get("record_at", 0) >= first_decline["record_at"]:
            log(f"[{ctx.name}] {q} item {part}: the question was declined — the answer does not count")
            continue
        n = int(part)
        title = parts[n - 1].get("title", "") if 0 < n <= len(parts) else ""
        shown = _shown(parts, n, a)
        by = ctx.user(a["user_id"])["username"]
        thread = p.get("root_id") or p["id"]
        if done:
            redraw = True
            text = f"answer to {q} item {part} «{title}» → {sink}: {shown}, recorded by {done}"
            role = "owner" if a["user_id"] == ctx.owner else "person"
        elif sink:
            text = _to_sink(ctx, sink, q, n, a, title, p, thread, who, spec.get("ref") or "")
            if text is None:
                continue
            role = "owner"
        elif a.get("batch"):
            sent.setdefault(a["batch"], []).append((part, title, shown, a))
            continue
        else:
            rparts = ((reg.get("spec") or {}).get("parts") or []) if mirrored else []
            if a.get("text") and 0 < n <= len(rparts):         # a mirror's multiple choice typed as numbers: the labels
                shown = "«" + mirror.map_multi(rparts[n - 1], a["text"]) + "»"
            text = f"answer to {q} item {part} «{title}»: {shown}" + (READBACK if a.get("text") else "")
            role = "owner" if a["user_id"] in ctx.owner_ids(asker) else "person"
        if reaches:
            put_event(asker, text, sender=by, kind="answer", via=ctx.name, role=role, thread=thread,
                      extra=dict(mark, parts=[part]) if mark else None)
        log(f"[{ctx.name}] {q} item {part} → {asker}")
    for got in sent.values():
        a = got[0][3]
        by = ctx.user(a["user_id"])["username"]
        text = f"answers to {q}, sent together:\n" + "\n".join(f"item {part} «{title}»: {shown}"
                                                                 for part, title, shown, _ in got) + \
            (READBACK if any(x[3].get("text") for x in got) else "")
        if reaches:
            put_event(asker, text, sender=by, kind="answer", via=ctx.name, thread=p.get("root_id") or p["id"],
                      role="owner" if a["user_id"] in ctx.owner_ids(asker) else "person",
                      extra=dict(mark, parts=[x[0] for x in got]) if mark else None)
        log(f"[{ctx.name}] {q} items {','.join(x[0] for x in got)} → {asker}, one event")
    if first_decline and not gone:
        k = f"{p['id']}:declined:{first_decline['record']}"
        if k not in answered:
            answered.add(k)
            _jsave(ap, sorted(answered)[-5000:])
            by = ctx.user(first_decline["user_id"])["username"]
            title = " ".join(questions.title(spec).split()) or q
            if reaches:
                put_event(asker, f"question {q} «{title}» declined by @{by} — there is no answer to wait for",
                          sender=by, kind="answer", via=ctx.name, declined=True, thread=p.get("root_id") or p["id"],
                          role="owner" if first_decline["user_id"] in ctx.owner_ids(asker) else "person")
            askstore.ask_record(asker, {"q": q, "state": "declined", "declined_at": first_decline["record_at"]})
            log(f"[{ctx.name}] {q} → {asker}: declined by @{by}")
        return
    if redraw and not gone:
        _redraw(ctx, p, q, spec, who)
    if rec and rec.get("post") == p["id"] and rec.get("state", "open") == "open" and not gone \
            and askstore.ask_state(p, answered=len({part for part, _, _ in items})) == "answered":
        given: Dict[str, str] = {}
        for part, a, _ in items:
            n = int(part) if part.isdigit() else 0
            given.setdefault(part, _shown(parts, n, a))
        first = min((a for _, a, _ in items), key=lambda a: a.get("at") or 0, default={})
        who = ctx.user(first["user_id"])["username"] if first.get("user_id") else ""
        with askstore.locked(asker):          # the one-answer rule: an answer recorded meanwhile elsewhere stays
            if not (askstore.asks(asker).get(q) or {}).get("where"):
                askstore.ask_record(asker, {"q": q, "state": "answered", "where": "chat", "answer": given, "by": who,
                                            "answered_at": _now_ms()})


def complete(recs: List[dict]) -> List[dict]:
    """The records without those of an unfinished "📨 Send answers": a record naming a ``batch`` counts only when the
    records of every part its ``batch_parts`` names are there (the edge posts them one by one; one may be missing)."""
    have: Dict[str, set] = {}
    for r in recs:
        if r.get("batch"):
            have.setdefault(str(r["batch"]), set()).add(str(r.get("part")))
    return [r for r in recs if not r.get("batch") or
            {str(x) for x in (r.get("batch_parts") or [])} <= have.get(str(r["batch"]), set())]


def ask_state(ctx: Ctx, post: dict, who: Optional[str] = None, unread: str = "") -> str:
    """``askstore.ask_state`` with the answered parts counted from the edge's records, not from the post's claim. When the
    records cannot be read: raises, or answers ``unread`` if one is given."""
    n = 0
    if (post.get("props") or {}).get(P("answers")):
        try:
            n = len({str(r.get("part")) for r in complete(ctx.presses(post["id"], who))
                     if r.get("kind") == "answer" and not r.get("declined")})
        except Exception:
            if unread:
                return unread
            raise
    return askstore.ask_state(post, answered=n)


def _redraw(ctx: Ctx, p: dict, q: str, spec: dict, who: Optional[str]) -> None:
    """A question whose answer marks a sink's plugin wrote: the edge draws its card again — the chosen answer instead of the
    buttons — on the asking bot's request."""
    try:
        cardreq.change(lambda m, path, b=None: ctx.api(m, path, b, who=who), ctx.c, p, {"kind": "redraw"},
                       props={"agent": who})
    except Exception as e:
        log(f"[{ctx.name}] {q}: not redrawn: {e}")


def _to_sink(ctx: Ctx, sink: str, q: str, part: int, a: dict, title: str, p: dict, thread: str,
             who: Optional[str], ref: str = "") -> Optional[str]:
    s = plugins.sink(ctx.c, sink)
    try:
        if s is None:
            raise SinkRefused("not installed")
        # ``ref`` — the question's id on the sink's side, passed only when there is one: sinks without it keep working
        result = s.answer(ctx.c, q, part, a, title, **({"ref": ref} if ref else {}))
    except Exception as e:
        msg = str(e)[:300] or type(e).__name__
        log(f"[{ctx.name}] {q}: {sink} refused: {msg}")
        try:
            ctx.api("POST", "/posts", {"channel_id": p["channel_id"], "root_id": thread,
                                       "message": f"⚠️ {sink} refused: {msg}"}, who=who)
        except Exception as x:
            log(f"[{ctx.name}] {q}: refusal not posted: {x}")
        return None
    return f"answer to {q} item {part} «{title}» → {sink}: {result}"


def on_waiting_drop(ctx: Ctx, p: dict, who: Optional[str], recs: Optional[List[dict]] = None) -> None:
    """"not relevant" in the pin (the edge's record: {q, asker, user_id, at}): the owner's press cancels the question in
    place with the asking session's bot, the registry says cancelled, the session gets ``cancelled``."""
    props = p.get("props") or {}
    if not props.get(PIN_PROP):
        return
    recs = ctx.presses(p["id"], who) if recs is None else recs
    marks = {str(r.get("q")): r for r in recs if r.get("kind") == "waiting-drop"}
    for q, m in sorted(marks.items()):
        asker = m.get("asker") or ""
        if m.get("user_id") != ctx.owner or not asker:
            continue
        rec = askstore.asks(asker).get(q)
        if not rec or rec.get("state", "open") != "open" or rec.get("via") != ctx.name:
            continue
        if asker not in ctx.bots:
            continue
        why = f"dropped by @{ctx.c.get('OWNER')} from Waiting for you"
        try:
            post = ctx.api("GET", f"/posts/{rec['post']}", who=asker)
            at = cancel_in_place(ctx, asker, post, why)
        except Exception as e:
            log(f"[{ctx.name}] {q}: not relevant — not cancelled ({e})")
            continue
        askstore.ask_record(asker, {"q": q, "state": "cancelled", "cancelled_at": at, "why": why})
        put_event(asker, f"question {q} «{rec.get('title', '')}» cancelled by the owner from Waiting for you — not "
                         "relevant", sender=ctx.c.get("OWNER", ""), kind="cancelled", via=ctx.name, role="owner",
                  thread=rec.get("thread") or rec["post"])
        log(f"[{ctx.name}] {q} ({asker}): {why}")


def on_waiting_snooze(ctx: Ctx, p: dict, who: Optional[str], recs: Optional[List[dict]] = None) -> None:
    """"snooze…" / "bring back…" in the pin (the edge's record: {key, value, asker, user_id, at}; value — 1d | 7d |
    forever | back:<key>): the owner's press goes into the snooze file once (its ``at`` is remembered), the asking
    session gets ``snoozed``."""
    props = p.get("props") or {}
    if not props.get(PIN_PROP):
        return
    recs = ctx.presses(p["id"], who) if recs is None else recs
    marks = {str(r.get("key")): r for r in recs if r.get("kind") == "waiting-snooze"}
    if not marks:
        return
    with SNOOZE_LOCK:
        _snooze_marks(ctx, marks)


def _snooze_marks(ctx: Ctx, marks: dict) -> None:
    path = askstore.snooze_path(ctx.name)
    d = _jload(path, {})
    items, done = d.setdefault("items", {}), d.setdefault("marks", {})
    changed = False
    for k, m in sorted(marks.items()):
        v, at = str(m.get("value") or ""), m.get("at") or 0
        if v.startswith("back:"):
            k, v = v[5:], "back"
        if m.get("user_id") != ctx.owner or not k or done.get(k, 0) >= at:
            continue
        done[k], changed = at, True
        prev = items.get(k) or {}
        if v == "back":
            if items.pop(k, None) is None:
                continue
            text = "brought back into Waiting for you"
        elif v in ("1d", "7d", "forever"):
            until = None if v == "forever" else at + (1 if v == "1d" else 7) * 86400 * 1000
            items[k] = {"until": until, "by": ctx.c.get("OWNER"), "at": at, "asker": m.get("asker") or ""}
            text = "snoozed in Waiting for you " + ("until they say" if until is None else
                                                    "until " + time.strftime("%d.%m %H:%M", time.localtime(until / 1000)))
        else:
            continue
        asker = m.get("asker") or prev.get("asker") or ""
        rec = askstore.asks(asker).get(k) if asker else None
        if rec:
            put_event(asker, f"@{ctx.c.get('OWNER')} {text} question {k} «{rec.get('title', '')}»"
                             + (" — it is out of the pin and reminders while snoozed" if v != "back" else ""),
                      sender=ctx.c.get("OWNER", ""), kind="snoozed", via=ctx.name, role="owner",
                      thread=rec.get("thread") or rec.get("post") or "")
        log(f"[{ctx.name}] {k}: {text}")
    if changed:
        now = _now_ms()
        d["items"] = {k: v for k, v in items.items() if v.get("until") is None or v["until"] > now}
        d["marks"] = dict(sorted(done.items(), key=lambda x: x[1])[-500:])
        _jsave(path, d)


def on_discuss(ctx: Ctx, p: dict, who: Optional[str], recs: Optional[List[dict]] = None) -> None:
    """"💬 discuss in DM" (the edge's record, one per person pressing): for an addressee, or an owner, co-owner or
    confirmer of the asking role — a thread "Discussion: …" in their DM with the session's bot, a line in the original
    thread, a ``discuss`` event. One thread per person and post."""
    props = p.get("props") or {}
    recs = ctx.presses(p["id"], who) if recs is None else recs
    asked = asked_here(ctx, p)
    if not asked or not connections.admitted(ctx.c, asked[0]):
        return
    asker, q = asked[0], asked[1]
    spec = dict(props.get(P("ask")) or {}, to=asked[2].get("to") or [])
    tok = connections.bot(ctx.c, asker)
    if not tok:
        return
    allowed = _may_answer_ids(ctx, asker, spec.get("to"))
    state = askstore.discussions(ctx.name)
    done = {(v.get("post"), v.get("user_id")) for v in state.values()}

    def api(method, path, body=None):
        return mattermost.api(ctx.c, method, path, body, token=tok)

    for uid in sorted({str(r.get("user_id")) for r in recs if r.get("kind") == "discuss"}):
        if uid not in allowed or (p["id"], uid) in done:
            continue
        user = ctx.user(uid)["username"]
        title = " ".join(questions.title(spec).split()) or q
        dmc = api("POST", "/channels/direct", [api("GET", "/users/me")["id"], uid])["id"]
        root = api("POST", "/posts", {"channel_id": dmc, "props": {"agent": asker},
                                      "message": f"💬 Discussion: {title} — [original post]({ctx.link(p['id'])})"})["id"]
        thread = p.get("root_id") or p["id"]
        state[root] = {"asker": asker, "q": q, "post": p["id"], "thread": thread, "channel": p["channel_id"],
                       "user": user, "user_id": uid, "dm_channel": dmc, "at": _now_ms()}
        _jsave(askstore.discussions_path(ctx.name), state)
        api("POST", "/posts", {"channel_id": p["channel_id"], "root_id": thread, "props": {"agent": asker},
                               "message": f"💬 discussion moved to DM with @{user}"})
        put_event(asker, f"discussion of question {q} «{title}» — @{user} opened it in a DM: talk in this thread; the "
                         f"outcome — `aimost post --via {ctx.name} --conclude {root} \"<outcome>\"` (one line into the "
                         "original thread)",
                  sender=user, kind="discuss", via=ctx.name, channel="dm", thread=root, post=root,
                  role="owner" if uid in ctx.owner_ids(asker) else "person")
        log(f"[{ctx.name}] {q}: discussion in DM with @{user} → {asker}")


def on_questions(ctx: Ctx, p: dict, who: Optional[str], recs: Optional[List[dict]] = None) -> None:
    """The "❓" button of a card (the edge's record of kind ``question``, one per submitted text): a ``question`` event with the
    text, the card and the thread into the asking session's inbox, with the presser's weight — the owner and the role's
    co-owners weigh as the owner, a confirmer or an addressee as a person; anyone else is not told. It is not an answer or
    a confirmation: no reader of presses counts it, and the card stays open. Once per record."""
    recs = ctx.presses(p["id"], who) if recs is None else recs
    todo = [r for r in recs if r.get("kind") == "question" and isinstance(r.get("text"), str) and r["text"].strip()]
    if not todo:
        return
    card = attest.card_of(p, ctx.edge_id()) or {}
    asked = asked_here(ctx, p) if card.get("kind") == "ask" else None
    asker = asked[0] if asked else (who if card.get("kind") == "confirm" else None)
    if not asker or not connections.admitted(ctx.c, asker):
        return
    props = p.get("props") or {}
    to = asked[2].get("to") if asked else (props.get(P("ask")) or {}).get("to")
    allowed = _may_answer_ids(ctx, asker, to) if asked else (
        ctx.owner_ids(asker) | ctx.ids_of(connections.confirmers(ctx.c, asker)))
    sp = ctx.state("questions")
    done = set(_jload(sp, []))
    thread = p.get("root_id") or p["id"]
    for r in todo:
        if r["record"] in done or r.get("user_id") not in allowed:
            continue
        done.add(r["record"])
        _jsave(sp, sorted(done)[-5000:])
        by = ctx.user(r["user_id"])["username"]
        put_event(asker, r["text"].strip(), sender=by, kind="question", via=ctx.name, thread=thread, post=p["id"],
                  role="owner" if r["user_id"] in ctx.owner_ids(asker) else "person")
        log(f"[{ctx.name}] a question about card {p['id'][:6]} from @{by} → {asker}")


# ── deadlines ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def expire_asks(ctx: Ctx, now_ms: Optional[float] = None) -> None:
    """``--ttl <hours>``: unanswered by the deadline — cancelled with "deadline N h passed". Only this connection's
    questions; the server is asked only about the expired ones."""
    now = _now_ms() if now_ms is None else now_ms
    for who in askstore.ask_roles():
        for q, r in askstore.asks(who).items():
            if r.get("state", "open") != "open" or r.get("via") != ctx.name or not r.get("ttl") \
                    or now < (r.get("at") or 0) + float(r["ttl"]) * 3600 * 1000:
                continue
            if who not in ctx.bots:
                continue
            try:
                post = ctx.api("GET", f"/posts/{r['post']}", who=who)
                st = "gone" if post.get("delete_at") else ask_state(ctx, post, who)
                if st == "open":
                    why = f"deadline {float(r['ttl']):g} h passed"
                    at = cancel_in_place(ctx, who, post, why)
                    askstore.ask_record(who, {"q": q, "state": "cancelled", "cancelled_at": at, "why": why})
                    log(f"[{ctx.name}] {q} ({who}): {why} — cancelled")
                else:
                    askstore.ask_record(who, {"q": q, "state": st})
            except urllib.error.HTTPError as e:
                if e.code in (403, 404):
                    askstore.ask_record(who, {"q": q, "state": "gone"})
                else:
                    log(f"[{ctx.name}] {q}: deadline — not cancelled ({e})")
            except Exception as e:
                log(f"[{ctx.name}] {q}: deadline — not cancelled ({e})")


# ── what waits for the owner ───────────────────────────────────────────────────────────────────────────────────────────
def _sink_rows(ctx: Ctx) -> List[dict]:
    rows = []
    for key, s in sorted(plugins.sinks(ctx.c).items()):
        fn: Optional[Callable] = getattr(s, "rows", None)
        if not fn:
            continue
        try:
            for r in fn(ctx.c) or []:
                rows.append({"blocking": bool(r.get("blocking")), "at": r.get("at") or _now_ms(), "who": key,
                             "title": " ".join(str(r.get("title") or r.get("key")).split())[:100],
                             "link": r.get("link") or "", "key": f"{key}:{r.get('key')}", "section": key})
        except Exception as e:
            log(f"[{ctx.name}] {key}: open questions not read: {e}")
    return rows


def waiting_rows(ctx: Ctx, snoozed: bool = False, now_ms: Optional[float] = None) -> List[dict]:
    """Open questions to the owner from every session of this connection (the registry) and from answer sinks; 🔴 on
    top, then the longest waiting. Snoozed ones are not here (``snoozed=True`` — only them, with ``until``)."""
    owner, now = ctx.c.get("OWNER"), _now_ms() if now_ms is None else now_ms
    rows = []
    for who in askstore.ask_roles():
        for q, r in askstore.asks(who).items():
            if r.get("state", "open") != "open" or r.get("via") != ctx.name or owner not in (r.get("to") or []) \
                    or not r.get("post"):          # a question without a card has nothing to show in chat
                continue
            rows.append({"blocking": bool(r.get("blocking")), "at": r.get("at") or now, "who": who,
                         "title": r.get("title") or q, "link": ctx.link(r.get("post")), "q": q, "asker": who,
                         "key": q, "section": r.get("sink") or CHAT_SECTION})
    rows += _sink_rows(ctx)
    for root, m in _jload(ctx.state("loops"), {}).items():   # the edge's loop arbiter paused a thread of my bots
        rows.append({"blocking": False, "at": m.get("at") or now, "who": " ↔ ".join(m.get("authors") or []),
                     "title": "loop in a thread — bots answered each other without a person", "link": ctx.link(root),
                     "key": "loop:" + root, "loop": root, "section": CHAT_SECTION})
    sn = askstore.snoozes(ctx.name, now_ms=now)
    if snoozed:
        rows = [dict(r, until=sn[r["key"]].get("until")) for r in rows if r["key"] in sn]
    else:
        rows = [r for r in rows if r["key"] not in sn]
    rows.sort(key=lambda x: (not x["blocking"], x["at"]))
    return rows


def render_pin(ctx: Ctx, rows: List[dict], later: List[dict], now_ms: float):
    """(message, attachments) of the "Waiting for you" pin: sections, per line "not relevant" (chat questions only — a
    sink's question is dropped in the sink) and "snooze…"; "💤 snoozed: N" with "bring back…". Action ids are unique per
    line: Mattermost finds the pressed action by id and takes the first match."""
    url, own = questions.action_url(ctx.c), [ctx.c.get("OWNER")]
    auth = questions.client_auth(ctx.c)

    def menu(r, name, options, i):
        return {"id": f"snooze{i}", "name": name, "type": "select",
                "options": [{"text": t, "value": v} for t, v in options],
                "integration": {"url": url, "context": {"kind": "waiting-snooze", "key": r["key"],
                                                        "asker": r.get("asker") or "", "to": own, **auth}}}

    atts = []
    for i, r in enumerate(rows):
        acts = []
        if r.get("q"):
            acts.append({"id": f"drop{i}", "name": "not relevant", "type": "button", "integration": {
                "url": url, "context": {"kind": "waiting-drop", "q": r["q"], "asker": r["asker"], "to": own, **auth}}})
        if r.get("loop"):
            acts.append({"id": f"loop{i}", "name": "continue", "type": "button", "integration": {
                "url": url, "context": {"kind": "loop-continue", "root": r["loop"], "to": own, **auth}}})
        acts.append(menu(r, "snooze…", [("a day", "1d"), ("a week", "7d"), ("until I say", "forever")], i))
        atts.append({"text": ("🔴 " if r["blocking"] else "") + f"{r['who']} · {r['title'][:100]}", "actions": acts})
    atts = atts[:19]
    if later:
        atts.append({"text": f"💤 snoozed: {len(later)}", "actions": [menu(
            {"key": ""}, "bring back…", [(f"{r['who']} · {r['title'][:60]}", "back:" + r["key"]) for r in later[:100]],
            "back")]})

    def line(r):
        return "- " + ("🔴 " if r["blocking"] else "") + f"{r['who']} · {r['title'][:100]} · waiting {age(r['at'], now_ms)}" \
            + (f" · [post]({r['link']})" if r["link"] else "")

    sections: Dict[str, List[dict]] = {}
    for r in rows:
        sections.setdefault(r["section"], []).append(r)
    order = ([CHAT_SECTION] if CHAT_SECTION in sections else []) + sorted(k for k in sections if k != CHAT_SECTION)
    parts = [f"**{k} — {len(sections[k])}**\n" + "\n".join(map(line, sections[k])) for k in order]
    msg = (f"📋 Waiting for you — {len(rows)}\n" + "\n".join(parts) if rows else "📋 Waiting for you — nothing ✅") \
        + (f"\n💤 snoozed: {len(later)}" if later else "") \
        + "\n_Updates itself. Answer in the question's post; 🔴 — work stops without the answer; “snooze…” — out of the " \
          "list for a while._"
    return msg, atts


def waiting_update(ctx: Ctx, now: Optional[float] = None, _marks_done: bool = False) -> None:
    """One pinned post of the ``WAITING_POST`` bot in the owner's DM, edited in place when its contents change (at most
    every ``AIMOST_WAITING_EVERY_S``, 30 s); the ages are refreshed hourly. The pin's own marks are applied first: a
    redraw replaces props whole and would wipe an unprocessed press."""
    emp = ctx.c.get("WAITING_POST")
    if not emp or emp not in ctx.bots or not ctx.owner:
        return
    sp = ctx.state("waiting")
    st = _jload(sp, {})
    now = time.time() if now is None else now
    rows, later = waiting_rows(ctx, now_ms=now * 1000), waiting_rows(ctx, snoozed=True, now_ms=now * 1000)
    key = json.dumps([[r["who"], r["title"], r["blocking"], r["link"]] for r in rows] + [r["key"] for r in later],
                     ensure_ascii=False)
    if st.get("post") and st.get("key") == key and now - st.get("at", 0) < 3600:
        return
    if now - st.get("at", 0) < float(os.environ.get("AIMOST_WAITING_EVERY_S", "30")):
        return
    if st.get("post") and not _marks_done:
        try:
            pin = ctx.api("GET", f"/posts/{st['post']}", who=emp)
            pp = pin.get("props") or {}
            if pp.get(P("waiting_drop")) or pp.get(P("waiting_snooze")):
                on_waiting_drop(ctx, pin, emp)
                on_waiting_snooze(ctx, pin, emp)
                return waiting_update(ctx, now, _marks_done=True)
        except urllib.error.HTTPError as e:
            if e.code != 404:
                log(f"[{ctx.name}] Waiting for you: pin marks not read, redraw next pass: {e}")
                return
        except Exception as e:
            log(f"[{ctx.name}] Waiting for you: pin marks not read, redraw next pass: {e}")
            return
    msg, atts = render_pin(ctx, rows, later, now * 1000)
    props = {"agent": emp, PIN_PROP: 1, "attachments": atts}
    try:
        if st.get("post"):
            try:
                ctx.api("PUT", f"/posts/{st['post']}/patch", {"message": msg, "props": props}, who=emp)
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                st.pop("post", None)
        if not st.get("post"):
            ch = ctx.api("POST", "/channels/direct", [ctx.ids[emp], ctx.owner], who=emp)["id"]
            pid = ctx.api("POST", "/posts", {"channel_id": ch, "message": msg, "props": props}, who=emp)["id"]
            ctx.api("POST", f"/posts/{pid}/pin", who=emp)
            st["post"] = pid
        st.update(key=key, at=now)
        _jsave(sp, st)
    except Exception as e:
        log(f"[{ctx.name}] Waiting for you not updated: {e}")


def waiting_remind(ctx: Ctx, now: Optional[float] = None) -> None:
    """Reminders in the owner's DM by the ``WAITING_POST`` bot: a 🔴 question waiting longer than
    ``WAITING_REMIND_AFTER_H`` — one post with a link, repeated at most every ``WAITING_REMIND_REPEAT_H``; at
    ``WAITING_DIGEST_AT`` (within an hour of the slot) — a digest and the three oldest; nothing waiting — no digest."""
    emp = ctx.c.get("WAITING_POST")
    if not emp or emp not in ctx.bots or not ctx.owner:
        return
    after = _f(ctx.c, "WAITING_REMIND_AFTER_H", 1) * 3600
    every = _f(ctx.c, "WAITING_REMIND_REPEAT_H", 2) * 3600
    now = time.time() if now is None else now
    lt = time.localtime(now)
    sp = ctx.state("remind")
    st = _jload(sp, {})
    st0 = json.dumps(st, sort_keys=True)
    sent, digests = st.setdefault("asks", {}), st.setdefault("digests", [])
    rows = waiting_rows(ctx, now_ms=now * 1000)

    def line(r):
        return ("🔴 " if r["blocking"] else "") + f"{r['who']} · «{r['title'][:100]}» · waiting {age(r['at'], now * 1000)}" \
            + (f" · [post]({r['link']})" if r.get("link") else "")

    out = []
    for r in rows:
        if not r.get("blocking") or not r.get("q") or now * 1000 - r["at"] < after * 1000:
            continue
        if now - sent.get(r["q"], 0) < every:
            continue
        sent[r["q"]] = now
        out.append((f"⏰ Waiting for an answer, work stops without it: {line(r)}", {P("remind"): r["q"]}))
    live = {r.get("q") for r in rows}
    st["asks"] = {q: t for q, t in sent.items() if q in live}
    for slot in [x.strip() for x in (ctx.c.get("WAITING_DIGEST_AT", "10:00,18:00") or "").split(",") if x.strip()]:
        try:
            h, m = (int(x) for x in slot.split(":"))
        except ValueError:
            log(f"[{ctx.name}] WAITING_DIGEST_AT: {slot!r} is not hh:mm")
            continue
        start = time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, m, 0, 0, 0, -1))
        key = time.strftime("%Y-%m-%d ", lt) + slot
        if not (start <= now < start + 3600) or key in digests:
            continue
        digests.append(key)
        del digests[:-10]
        if not rows:
            continue
        old = sorted(rows, key=lambda x: x["at"])[:3]
        out.append((f"📋 Digest: {len(rows)} waiting, {sum(1 for r in rows if r['blocking'])} of them 🔴. The oldest:\n"
                    + "\n".join(f"{i}. {line(r)}" for i, r in enumerate(old, 1))
                    + "\n_The whole list — in the pinned “Waiting for you”._", {P("digest"): key}))
    try:
        if out:
            ch = ctx.api("POST", "/channels/direct", [ctx.ids[emp], ctx.owner], who=emp)["id"]
            for msg, props in out:
                ctx.api("POST", "/posts", {"channel_id": ch, "message": msg, "props": {"agent": emp, **props}}, who=emp)
    except Exception as e:
        log(f"[{ctx.name}] reminder not sent: {e}")
        return                                   # state not written — retried next pass
    if json.dumps(st, sort_keys=True) != st0:
        _jsave(sp, st)


def waiting_notify(ctx: Ctx, now: Optional[float] = None) -> None:
    """Offer the open questions to every enabled notify channel (extensions spec). The channel decides what to send
    and keeps its own state; one that raises is logged by name — never with its payload — and skipped, the rest go on.
    Nothing here posts in chat: the in-chat pin and reminders are the whole chat story."""
    chans = plugins.notify_channels(ctx.c)
    if not chans:
        return
    rows = waiting_rows(ctx, now_ms=None if now is None else now * 1000)
    for name in sorted(chans):
        try:
            chans[name].notify(ctx.c, rows, now=now)
        except Exception as e:
            log(f"[{ctx.name}] notify {name}: {type(e).__name__}")


def tick(conn: dict, now: Optional[float] = None) -> None:
    """One bridge loop pass for a connection: deadlines, the pin, reminders, notify channels. Never raises."""
    try:
        ctx = context(conn)
        if not ctx.bots:
            return
        expire_asks(ctx, None if now is None else now * 1000)
        waiting_update(ctx, now)
        waiting_remind(ctx, now)
        waiting_notify(ctx, now)
    except Exception as e:
        log(f"[{conn.get('NAME')}] waiting: {e}")


# ── registry backfill ──────────────────────────────────────────────────────────────────────────────────────────────────
def backfill(conn: dict, days: Optional[float] = None) -> int:
    """Open button questions of the connection's bots within ``days`` (``BACKFILL_DAYS``, 14) missing from the
    registry — into it; older than ``BACKFILL_SNOOZE_DAYS`` (7) — snoozed "until I say" right away. Returns the count."""
    ctx = context(conn)
    days = _f(conn, "BACKFILL_DAYS", 14) if days is None else float(days)
    start = _now_ms()
    since = int(start - days * 86400 * 1000)
    old_ms = _f(conn, "BACKFILL_SNOOZE_DAYS", 7) * 86400 * 1000
    known = {q for who in askstore.ask_roles() for q in askstore.asks(who)}
    seen, n, old = set(), 0, []
    for bot in ctx.bots:
        try:
            chans = ctx.api("GET", f"/users/{ctx.ids[bot]}/channels", who=bot)
        except Exception as e:
            log(f"[{ctx.name}] backfill {bot}: channels — {e}")
            continue
        for ch in chans:
            try:
                r = ctx.api("GET", f"/channels/{ch['id']}/posts?since={since}", who=bot)
            except Exception as e:
                log(f"[{ctx.name}] backfill {bot}: channel {ch['id'][:6]} — {e}")
                continue
            for pid in r.get("order", []):
                p = r["posts"][pid]
                pr = p.get("props") or {}
                q = str(pr.get(P("question")) or "")
                card = attest.card_of(p, ctx.edge_id())
                if pid in seen or not q.startswith("ask-") or not card or card.get("kind") != "ask" \
                        or card["requester"] != ctx.ids[bot]:
                    continue
                seen.add(pid)
                if q in known or p.get("delete_at") or ask_state(ctx, p, bot, unread="unread") != "open" \
                        or (p.get("create_at") or 0) >= start:
                    continue
                ask = pr.get(P("ask")) or {}
                who = pr.get("agent") or bot
                if q in askstore.asks(who):           # recorded meanwhile — the pass takes minutes
                    known.add(q)
                    continue
                try:
                    p = ctx.api("GET", f"/posts/{pid}", who=bot)
                except Exception:
                    continue
                if p.get("delete_at") or ask_state(ctx, p, bot, unread="unread") != "open":
                    continue
                to = ask.get("to") or ([conn.get("OWNER")] if ch.get("type") == "D" else [])
                askstore.ask_record(who, {"q": q, "post": pid, "via": ctx.name, "thread": p.get("root_id") or pid,
                                          "at": p.get("create_at"), "title": questions.title(ask) or q, "to": to,
                                          "blocking": False, "state": "open", "backfill": True,
                                          **({"sink": ask["sink"]} if ask.get("sink") else {})})
                known.add(q)
                n += 1
                if start - (p.get("create_at") or start) > old_ms:
                    old.append((q, who))
                log(f"[{ctx.name}] backfill {q} ({who})")
    if old:
        with SNOOZE_LOCK:
            path = askstore.snooze_path(ctx.name)
            d = _jload(path, {})
            items = d.setdefault("items", {})
            for q, who in old:
                items.setdefault(q, {"until": None, "by": "backfill", "at": start, "asker": who})
            _jsave(path, d)
    return n
