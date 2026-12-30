"""Mirror cards of terminal questions and the one answer of every question (questions spec: "A question asked in the
terminal gets a mirror card", "One answer closes the question everywhere"; authority: "A panel answer is the owner's word
only without a card").

A question the session asks in the terminal dialog is written into the question registry (``askstore``, ``asked:
terminal``) by the ask guard's hook before the dialog opens, and gets a *mirror card* — the same question as a card in
chat — where the session can reach chat:

    own bot        the connection where the role has its bot (its own one first); the place is ``ASK_MIRROR_ROLES``
                   (``<pattern>=<place>,…``, the first match wins), else ``ASK_MIRROR``, else ``auto`` — keys of that connection
    no own bot     the relay bot of the connection ``ASK_MIRROR_VIA`` names (a key of the default connection; the default
                   connection itself when unset), signed with the role's name, by the same rule; a channel thread only
                   where the relay is already a member, else the owner's direct message with a link to the thread. The
                   role need not be admitted there: one shared relay mirrors every agent without a bot
    neither        the registry only (``mirror: no-connection``)

Places: ``auto`` — the role's chat thread, else the direct message; ``dm``; ``thread`` — the role's chat thread only
(``no-thread`` without one); ``channel:<name>`` — a new thread in that channel, to the owner; ``off``. The role's chat
thread is the thread of its latest inbox event that came from chat, through the posting connection, younger than
``AIMOST_MIRROR_THREAD_H`` hours (24); an older or other-server thread is linked from the direct message instead.

The card request gets at most ``AIMOST_MIRROR_TIMEOUT_S`` seconds (5); a failure never stops the dialog and leaves its
reason in ``mirror`` (``edge-down``, ``refused: <why>``). A card the edge draws after the timeout is found by its ask id on
the dispatcher's pass (``pass_once``): an open record adopts it, an answered or cancelled one has it closed.

``answer`` is the one road of an answer given outside chat (D4): under the registry's lock the first recorded answer wins;
a question with a card first reads the card's attested presses (chat came first and owns the question); a panel may not
answer a question that has a card; the card of an accepted answer is closed with the edge's answered request.
"""

from __future__ import annotations

import fnmatch
import getpass
import json
import os
import re
import sys
import time
import urllib.error
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import askstore, attest, cardreq, connections, inbox, paths, questions
from .names import P

CONTEXT = "asked in the terminal of session {role} — a press here reaches the session when its dialog closes"
ORPHAN = "the terminal question was closed without an answer"
PLACES = ("auto", "dm", "thread", "off")
WHERE = ("chat", "terminal", "panel")
ADOPT_S = 3600            # a late card is looked for within this after the question was asked


class MirrorError(Exception):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def log(msg: str) -> None:
    sys.stderr.write("aimost mirror: " + msg + "\n")


def _env_f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return default


def timeout_s() -> float:
    return _env_f("AIMOST_MIRROR_TIMEOUT_S", 5)


# ── the dialog as a card ─────────────────────────────────────────────────────────────────────────────────────────────
def _one_line(t: object, limit: int) -> str:
    t = " ".join(str(t or "").split())
    return t if len(t) <= limit else t[:limit - 1] + "…"


def dialog_spec(tool_input: dict) -> dict:
    """The Claude Code question dialog (``AskUserQuestion``'s ``questions``) as an ask spec: per question a part — the
    header as the title, the question as the text, each option's label and description as the button and its meaning.
    Every part takes a free-text answer (the edge's "own answer" button, as the dialog's "Other"); a ``multiSelect``
    question becomes a part marked ``multi``, its options listed in its text, answered by option numbers (``1,3``)."""
    parts = []
    for x in (tool_input or {}).get("questions") or []:
        if not isinstance(x, dict):
            continue
        q, head = str(x.get("question") or "").strip(), _one_line(x.get("header"), questions.TITLE_MAX)
        labels, explain = [], []
        for o in x.get("options") or []:
            label = str((o.get("label") if isinstance(o, dict) else o) or "").strip()
            mean = str((o.get("description") if isinstance(o, dict) else "") or "").strip()
            if len(label) > questions.OPTION_MAX:        # a button is short: the whole label goes into its meaning
                mean = label + (" — " + mean if mean else "")
                label = label[:questions.OPTION_MAX - 1] + "…"
            labels.append(label)
            explain.append(mean)
        part = {"title": head or _one_line(q, questions.TITLE_MAX), "text": q if head else "", "options": labels}
        if any(explain):
            part["explain"] = explain
        if x.get("multiSelect"):
            part["multi"] = True
            part["text"] = (part["text"] + "\n\n" if part["text"] else "") + \
                "Several may be chosen: type their numbers with ✍️ own answer, e.g. 1,3.\n" + \
                "\n".join(f"• {n} — {lab}" for n, lab in enumerate(labels, 1))
        parts.append(part)
    return {"context": "", "parts": parts}


def map_multi(part: dict, text: str) -> str:
    """An answer of a ``multi`` part typed as option numbers (``1,3``) → the labels (``a, c``); any other text as it is."""
    if not part.get("multi") or not re.fullmatch(r"\s*\d+(\s*,\s*\d+)*\s*", text or ""):
        return text
    opts = part.get("options") or []
    nums = [int(n) for n in text.split(",")]
    if not all(1 <= n <= len(opts) for n in nums):
        return text
    return ", ".join(str(opts[n - 1]) for n in nums)


def answers_of(spec: dict, tool_input: dict, tool_response: object) -> Dict[str, str]:
    """The dialog's answers per part (``{"1": "<label or text>"}``), from the tool response (``answers`` keyed by the
    question's text), the input's ``answers``, or the result line ``"<question>"="<answer>"``."""
    qs = [str(x.get("question") or "") for x in (tool_input or {}).get("questions") or [] if isinstance(x, dict)]
    got: Dict[str, str] = {}
    for src in (tool_response if isinstance(tool_response, dict) else {}, tool_input or {}):
        a = src.get("answers")
        if isinstance(a, dict):
            for n, q in enumerate(qs, 1):
                if q in a and str(n) not in got:
                    v = a[q]
                    got[str(n)] = ", ".join(map(str, v)) if isinstance(v, list) else str(v)
    text = tool_response if isinstance(tool_response, str) else \
        json.dumps(tool_response, ensure_ascii=False) if tool_response is not None else ""
    for n, q in enumerate(qs, 1):
        if str(n) in got:
            continue
        m = re.search(re.escape(f'"{q}"="') + r'(.*?)"(?:[,.]|\s|$)', text)
        if m:
            got[str(n)] = m.group(1)
    return got


# ── where it goes ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _valid_place(v: str) -> bool:
    return v in PLACES or (v.startswith("channel:") and bool(v[8:].strip()))


def place_of(conn: dict, role: str) -> str:
    """The mirror's place for the role by the connection's keys; a bad value reads as ``auto`` and is logged."""
    for pair in [x.strip() for x in (conn.get("ASK_MIRROR_ROLES") or "").split(",") if x.strip()]:
        pat, _, v = pair.partition("=")
        if pat.strip() and fnmatch.fnmatchcase(role, pat.strip()):
            v = v.strip()
            if _valid_place(v):
                return v
            log(f"[{conn.get('NAME')}] ASK_MIRROR_ROLES {pair!r}: {v!r} is not a place — read as auto")
            return "auto"
    v = (conn.get("ASK_MIRROR") or "").strip()
    if not v:
        return "auto"
    if _valid_place(v):
        return v
    log(f"[{conn.get('NAME')}] ASK_MIRROR={v!r} is not a place — read as auto")
    return "auto"


def via_name() -> Optional[str]:
    """The connection whose relay mirrors a role without a bot: ``ASK_MIRROR_VIA`` of the default connection, else the
    default connection."""
    d = connections.default_connection()
    if not d:
        return None
    v = (d.get("ASK_MIRROR_VIA") or "").strip()
    return v if v in connections.connections() else d["NAME"]


def role_thread(role: str, now: Optional[float] = None) -> Tuple[str, str, bool]:
    """(thread, connection, fresh) of the role's latest inbox event that came from chat with a thread; fresh — younger
    than ``AIMOST_MIRROR_THREAD_H`` hours. ("", "", False) — none."""
    try:
        lines = inbox.Inbox(role)._lines()
    except Exception:
        return "", "", False
    now = time.time() if now is None else now
    for line in reversed(lines):
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if not (isinstance(e, dict) and e.get("via") and e.get("thread")) or e.get("kind") == "reminder" \
                or e.get("mirror"):
            continue
        try:
            at = datetime.fromisoformat(str(e.get("at"))).timestamp()
        except ValueError:
            at = 0
        return str(e["thread"]), str(e["via"]), now - at < _env_f("AIMOST_MIRROR_THREAD_H", 24) * 3600
    return "", "", False


def _thread_link(thread: str, via: str) -> str:
    c = connections.connections().get(via)
    if not c or not thread:
        return ""
    from .post import permalink
    return permalink(c, thread)


def poster_of(role: str, via: Optional[str] = None, warn: Callable[[str], None] = None):
    """The handle that posts (and closes) the role's mirror: its own bot where it has one (or in ``via``), else the relay of
    the mirror's connection (no admission needed). None — no connection reaches the role."""
    from .post import Poster
    conns = connections.connections()
    warn = warn or (lambda m: None)
    if via:
        c = conns.get(via)
        if not c:
            return None
        tok = connections.bot(c, role)
        if tok:
            return Poster.with_token(role, c, tok, warn=warn)
        return _relay(role, c, warn)
    c = connections.bot_connection(role)
    if c:
        return Poster.with_token(role, c, connections.bot(c, role), warn=warn)
    v = via_name()
    return _relay(role, conns[v], warn) if v else None


def _relay(role: str, c: dict, warn):
    from .post import Poster
    emp = (c.get("RELAY") or "").strip()
    tok = connections.bots(c).get(emp) if emp and role != emp else None
    return Poster.with_token(role, c, tok, relay=emp, warn=warn) if tok else None


def _relay_may_post_in(poster, thread: str) -> Optional[str]:
    """The channel of ``thread`` when the relay may post its mirror there: a channel thread where the relay already is a
    member (it never joins one), or its own direct message with the owner. None otherwise."""
    try:
        root = poster.api("GET", f"/posts/{thread}")
        cid = root["channel_id"]
        poster.api("GET", f"/channels/{cid}/members/{poster.me['id']}")
        if poster.api("GET", f"/channels/{cid}").get("type") in ("D", "G") and cid != poster.dm_with(poster.conn["OWNER"]):
            return None
        return cid
    except Exception:
        return None


def _where(poster, role: str) -> Tuple[Optional[dict], str, str, str]:
    """(place {channel_id, thread, auto_thread} or None, the record's ``mirror``, ``to`` for the card, a link line)."""
    c = poster.conn
    setting = place_of(c, role)
    if setting == "off":
        return None, "off", "", ""
    thread, tvia, fresh = role_thread(role)
    ok = bool(thread) and tvia == c["NAME"] and fresh
    link = _thread_link(thread, tvia) if thread and not ok else ""
    owner = c.get("OWNER", "")

    def dm(extra_link: str = "") -> Tuple[dict, str, str, str]:
        return {"channel_id": poster.dm_with(owner), "thread": "", "auto_thread": False}, "dm", "", extra_link

    if setting == "dm":
        return dm(link or (_thread_link(thread, tvia) if thread else ""))
    if setting.startswith("channel:"):
        if poster.relay:                      # the relay posts a new thread only into the owner's direct message
            return dm(link)
        name = setting[8:].strip()
        return poster.resolve(name, "", True), setting, owner, ""
    if not ok:
        if setting == "thread":
            return None, "no-thread", "", ""
        return dm(link)
    if poster.relay:
        cid = _relay_may_post_in(poster, thread)
        if not cid:
            return dm(_thread_link(thread, tvia))
        root = poster.api("GET", f"/posts/{thread}")
        return {"channel_id": cid, "thread": root.get("root_id") or root["id"], "auto_thread": False}, "thread", \
            ("" if cid == poster.dm_with(owner) else owner), ""
    where = poster.resolve("dm", thread)
    typ = poster.api("GET", f"/channels/{where['channel_id']}").get("type")
    return where, "thread", ("" if typ == "D" else owner), ""


# ── the record and the card ────────────────────────────────────────────────────────────────────────────────────────────
def _marker(role: str):
    return askstore.asks_dir() / f"{role}.terminal"


def _mark_open(role: str) -> None:
    """``<asks>/<role>.terminal`` exists while the role has an open terminal dialog (``open_dialogs``): the hooks of every
    tool call look for it before they read the registry."""
    open_ = open_dialogs(role)
    try:
        if open_:
            paths.private_dir(askstore.asks_dir())
            _marker(role).write_text(" ".join(r["q"] for r in open_) + "\n")
        else:
            _marker(role).unlink()
    except OSError:
        pass


def any_open() -> bool:
    try:
        return any(askstore.asks_dir().glob("*.terminal"))
    except OSError:
        return False


def open_terminal(role: str) -> List[dict]:
    """The role's terminal questions not answered or closed yet."""
    return [r for r in askstore.asks(role).values()
            if r.get("asked") == "terminal" and r.get("state", "open") == "open"]


def _returned(role: str) -> set:
    try:
        return set(_returned_file(role).read_text().split())
    except OSError:
        return set()


def open_dialogs(role: str) -> List[dict]:
    """The role's terminal dialogs still open: a record ``asked: terminal`` with a ``tool`` is open until that tool's
    PostToolUse (or its failure) was seen, the dialog was found ended, or the question was cancelled — whether or not chat
    or a panel answered it meanwhile: the session still sits in the dialog."""
    back = _returned(role)
    return [r for r in askstore.asks(role).values()
            if r.get("asked") == "terminal" and r.get("tool") and r.get("tool") not in back
            and r.get("dialog") != "closed" and r.get("state") != "cancelled"]


def close_dialog(role: str, r: dict) -> bool:
    """A dialog that ended without its answer hook (interrupted, denied, its session gone): an unanswered question is
    cancelled as an orphan; the dialog is closed either way. → whether the question was cancelled."""
    cancelled = False
    if r.get("state", "open") == "open":
        try:
            cancel(role, r["q"], ORPHAN)
            cancelled = True
        except Exception as e:
            log(f"{r['q']}: orphan not cancelled ({e})")
    askstore.ask_record(role, {"q": r["q"], "dialog": "closed"})
    _mark_open(role)
    return cancelled


_TRANSCRIPT_SEEN: Dict[tuple, tuple] = {}   # (transcript, tool) → (size, mtime) read last; this process only


def dialog_max_s() -> float:
    return _env_f("AIMOST_MIRROR_DIALOG_MAX_H", 12) * 3600


def _ended_in_transcript(r: dict) -> bool:
    """The session's transcript holds a result for the dialog's tool use — an answer or the trace of an interrupt."""
    tp = r.get("transcript")
    if not tp or not r.get("tool"):
        return False
    try:
        st = os.stat(tp)
    except OSError:
        return False
    key, seen = (tp, r["tool"]), (st.st_size, st.st_mtime_ns)
    if _TRANSCRIPT_SEEN.get(key) == seen:      # unchanged since the last pass found no end: not read again
        return False
    try:
        from . import claude_store
        lines = claude_store.tail_lines(Path(tp), 4_000_000)
    except Exception:
        return False
    _TRANSCRIPT_SEEN[key] = seen
    for ln in lines:
        if r["tool"] not in ln:
            continue
        try:
            d = json.loads(ln)
        except ValueError:
            continue
        content = ((d.get("message") or {}).get("content")) if isinstance(d, dict) else None
        for c in content if isinstance(content, list) else []:
            if isinstance(c, dict) and c.get("type") == "tool_result" and c.get("tool_use_id") == r["tool"]:
                return True
    return False


def new(role: str, spec: dict, *, asked: str = "terminal", session: str = "", tool: str = "", local: bool = False,
        transcript: str = "", warn: Callable[[str], None] = None) -> dict:
    """Write a question into the registry and, unless ``local``, post its card as the mirror rules decide. Never raises
    for the card: the record keeps why there is none. → the record as written."""
    spec = questions.check(questions.norm_rec(json.loads(json.dumps(spec))), strict=False)
    q = questions.new_id()
    from .post import asked_spec
    rec = {"q": q, "post": None, "asked": "local" if local else asked, "spec": asked_spec(spec), "state": "open",
           "at": int(time.time() * 1000), "title": questions.title(spec), "to": [], "blocking": True,
           **({"session": session} if session else {}), **({"tool": tool} if tool else {}),
           **({"transcript": transcript} if transcript else {})}
    if local:
        rec["mirror"] = "off"
        askstore.ask_record(role, rec)
        return rec
    poster = poster_of(role, warn=warn)
    if poster is None:
        rec["mirror"] = "no-connection"
        askstore.ask_record(role, rec)
        _mark_open(role)
        return rec
    rec["via"] = poster.conn["NAME"]
    rec["to"] = [poster.conn.get("OWNER", "")]
    askstore.ask_record(role, rec)        # first: a card that comes late is adopted by this record
    _mark_open(role)
    poster.deadline = time.monotonic() + timeout_s()
    where, place = None, ""
    try:
        where, place, to, link = _where(poster, role)
        if where is None:
            askstore.ask_record(role, {"q": q, "mirror": place})
            return askstore.asks(role)[q]
        spec["context"] = CONTEXT.format(role=role) + (f"\nthe session's thread: {link}" if link else "")
        poster.ask_at(spec, where, to=to, q=q, record={"asked": rec["asked"], "spec": rec["spec"], "mirror": place,
                                                       "blocking": True,
                                                       **({"session": session} if session else {}),
                                                       **({"tool": tool} if tool else {})})
    except Exception as e:
        from .post import PostError
        down = isinstance(e, (OSError, TimeoutError, urllib.error.URLError, cardreq.EdgeDown)) or \
            (isinstance(e, PostError) and e.edge_down)
        why = "edge-down" if down else "refused: " + " ".join(str(e).split())[:200]
        askstore.ask_record(role, {"q": q, "mirror": why,
                                   **({"channel": where["channel_id"], "thread": where["thread"] or None,
                                       "mirror_place": place} if where else {})})
    return askstore.asks(role)[q]


# ── one answer ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def find(q: str) -> Tuple[Optional[str], Optional[dict]]:
    """(role, record) of an ask id in any role's registry."""
    for role in askstore.ask_roles():
        r = askstore.asks(role).get(q)
        if r:
            return role, r
    return None, None


def by_of(role: str) -> str:
    c = connections.own_connection(role)
    return (c or {}).get("OWNER") or getpass.getuser()


def _part_title(rec: dict, n: str) -> str:
    parts = (rec.get("spec") or {}).get("parts") or []
    i = int(n) if str(n).isdigit() else 0
    return str(parts[i - 1].get("title") or "") if 0 < i <= len(parts) else ""


def show_answer(ans: dict) -> str:
    """``{"1": "now"}`` → ``now``; several parts → ``1: now; 2: later``."""
    if len(ans) == 1:
        return str(next(iter(ans.values())))
    return "; ".join(f"{k}: {v}" for k, v in sorted(ans.items(), key=lambda kv: int(kv[0]) if kv[0].isdigit() else 0))


def _attested(poster, card: dict, edge: str, rec: dict) -> Tuple[Dict[str, str], str, bool]:
    """({part: shown}, who, declined) of the edge's records of presses on the card (not the card's own claim)."""
    from .waiting import complete
    parts = (card.get("props") or {}).get(P("ask")) or rec.get("spec") or {}
    got: Dict[str, str] = {}
    who, declined = "", False
    for r in complete(attest.presses(poster.api, edge, card["id"])):
        if r.get("kind") != "answer":
            continue
        if r.get("declined"):
            declined, who = True, who or str(r.get("by") or "")
            continue
        n = str(r.get("part"))
        if n in got:
            continue
        ps = parts.get("parts") or []
        part = ps[int(n) - 1] if n.isdigit() and 0 < int(n) <= len(ps) else {}
        if r.get("option"):
            opts = part.get("options") or []
            m = int(r["option"])
            got[n] = str(opts[m - 1]) if 0 < m <= len(opts) else str(m)
        else:
            got[n] = map_multi(part, str(r.get("text") or ""))
        who = who or str(r.get("by") or "")
    return got, who, declined


def _pending(rec: dict, ans: Dict[str, str]) -> List[str]:
    n = len((rec.get("spec") or {}).get("parts") or [])
    return [str(i) for i in range(1, n + 1) if str(i) not in ans]


def _close(poster, card: dict, why: str, outcome: str = "cancelled", where: str = "") -> bool:
    """Ask the edge to close the card: ``outcome`` cancelled (with the reason ``why``) or answered (the answer ``why``,
    answered in ``where``: terminal or panel). An edge older than ``answered`` refuses it; the card is then closed as
    cancelled with the old reason, so it does not stay open for presses."""
    def send(body):
        cardreq.change(poster.api, poster.conn, card, body, props=poster._props())

    try:
        try:
            send({"kind": "close", "outcome": outcome, "why": why, **({"where": where} if where else {})})
            return True
        except cardreq.EdgeDown as e:
            if outcome != "answered" or not e.refused:
                raise
            send({"kind": "close", "outcome": "cancelled",
                  "why": f"answered in the {where or 'terminal'}: {why}"})
            return True
    except Exception as e:
        log(f"card {card.get('id')}: not closed ({type(e).__name__}: {e})")
        return False


def _already(rec: dict) -> dict:
    out = {"result": "already", "where": rec.get("where"), "by": rec.get("by"), "answer": rec.get("answer") or {}}
    pend = rec.get("pending") or []
    if pend:
        out["pending"] = pend
    return out


def answer(role: str, q: str, parts: Dict[str, str], where: str, tool: str = "",
           told: Optional[List[str]] = None) -> dict:
    """D4: ``{result: accepted|already|refused, where, by, answer, link?, why?, pending?}``. ``where`` is ``terminal``
    (the dialog's hook) or ``panel`` (the command); ``by`` is the owner of the role's connection, or the user of the
    operating system without one."""
    if where not in ("terminal", "panel"):
        raise MirrorError(f"--where {where!r}: an answer outside chat is the terminal's (the hook) or a panel's")
    with askstore.locked(role):
        rec = askstore.asks(role).get(q)
        if not rec:
            raise MirrorError(f"{q} is not among the questions of session {role}")
        if rec.get("where"):
            return _already(rec)
        if rec.get("state", "open") not in ("open", "answered", "declined") or \
                (rec.get("state", "open") != "open" and not rec.get("post")):
            return {"result": "refused", "why": f"the question is {rec.get('state')}" +
                    (f": {rec['why']}" if rec.get("why") else ""), "where": None, "by": None, "answer": {}}
        poster, card, edge = None, None, ""
        if rec.get("post"):
            poster = poster_of(role, rec.get("via"))
            if poster is not None:
                poster.deadline = time.monotonic() + timeout_s() * 2
                try:
                    edge = poster.edge_id()
                    card = poster.api("GET", f"/posts/{rec['post']}")
                    got, who, declined = _attested(poster, card, edge, rec)
                except Exception as e:
                    log(f"{q}: the card was not read ({type(e).__name__}: {e})")
                    got, who, declined, card = {}, "", False, None
                if got or declined:
                    return _chat_first(role, q, rec, got, who, declined)
        if rec.get("post") and where == "panel":
            link = _link(rec)
            return {"result": "refused", "where": None, "by": None, "answer": {}, "link": link,
                    "why": "the question has a card in chat — it is answered only on the card" +
                           (f": {link}" if link else "")}
        by = by_of(role)
        closed = None
        if card is not None:
            closed = _close(poster, card, show_answer(parts), outcome="answered", where=where)
            try:                               # a press the edge recorded a moment before the close: chat was first
                got, who, declined = _attested(poster, poster.api("GET", f"/posts/{card['id']}"), edge, rec)
            except Exception:
                got, who, declined = {}, "", False
            if got or declined:
                return _chat_first(role, q, rec, got, who, declined)
        done = {"q": q, "state": "answered", "where": where, "answer": dict(parts), "by": by,
                "answered_at": int(time.time() * 1000),
                "told": sorted(parts) if told is None else list(told)}
        if rec.get("post"):
            done["closed"] = bool(closed)
        askstore.ask_record(role, done)
    _mark_open(role)
    if where == "panel":
        text = f"answer to {q} from the panel: " + "; ".join(
            f"item {n} «{_part_title(rec, n)}»: {v}" for n, v in sorted(parts.items()))
        inbox.Inbox(role).put(text, sender=by, kind="answer", role="owner", extra={"q": q})
    return {"result": "accepted", "where": where, "by": by, "answer": dict(parts)}


def _chat_first(role: str, q: str, rec: dict, got: Dict[str, str], who: str, declined: bool) -> dict:
    """An attested press of any part: chat came first and owns the question; the parts not pressed wait on the card."""
    ans = dict(got) if got else {}
    pend = _pending(rec, ans) if not declined else []
    askstore.ask_record(role, {"q": q, "state": "declined" if declined and not got else "answered", "where": "chat",
                               "answer": ans if got else {"declined": "declined"}, "by": who,
                               "answered_at": int(time.time() * 1000), "pending": pend, "told": sorted(ans)})
    _mark_open(role)
    return _already(askstore.asks(role)[q])


def _link(rec: dict) -> str:
    c = connections.connections().get(rec.get("via") or "")
    if not c or not rec.get("post"):
        return ""
    from .post import permalink
    return permalink(c, rec["post"])


def already_text(res: dict, rec: dict) -> str:
    """What the dialog's hook tells the session when chat (or a panel) answered first."""
    t = f"answered first in {res.get('where')}: {show_answer(res.get('answer') or {})} — act on that answer, not on " \
        "the dialog's"
    pend = res.get("pending") or []
    if pend:
        t += "; still waiting on the card: " + ", ".join(f"part {n} «{_part_title(rec, n)}»" for n in pend) + \
             " — a press there comes as an answer event"
    return t


def cancel(role: str, q: str, why: str) -> dict:
    """Close a question: its card through the edge's cancel request (the role's bot or the relay that asked for it), the
    record cancelled. A question without a card only gets the record. An answered one is left as it is."""
    why = " ".join((why or "").split())
    if not why:
        raise MirrorError('cancel <q> "<why>" — the reason is required')
    with askstore.locked(role):
        rec = askstore.asks(role).get(q)
        if not rec:
            raise MirrorError(f"{q} is not among the questions of session {role}")
        if rec.get("state", "open") != "open":
            return {"result": "already", "state": rec.get("state"), "where": rec.get("where")}
        if rec.get("post"):
            poster = poster_of(role, rec.get("via"))
            if poster is None:
                raise MirrorError(f"{q}: no bot of session {role} reaches its card", 3)
            poster.deadline = time.monotonic() + timeout_s() * 2
            card = poster.api("GET", f"/posts/{rec['post']}")
            if not _close(poster, card, why):
                raise MirrorError(f"{q}: the edge did not close the card — retry later", 3)
        askstore.ask_record(role, {"q": q, "state": "cancelled", "cancelled_at": int(time.time() * 1000), "why": why})
    _mark_open(role)
    return {"result": "cancelled", "state": "cancelled", "why": why}


# ── orphans and late cards ─────────────────────────────────────────────────────────────────────────────────────────────
def sweep(role: str, running: str = "") -> List[str]:
    """The session's own next hook: its open dialogs other than the one now running have ended without their answer
    hook (interrupted, denied after the mirror was posted) — closed, an unanswered question cancelled. Only records with
    a ``tool``. → the ask ids cancelled. Never raises."""
    if not _marker(role).exists():
        return []
    out = []
    for r in open_dialogs(role):
        if running and r.get("tool") == running:
            continue
        try:
            if close_dialog(role, r):
                out.append(r["q"])
        except Exception as e:
            log(f"{r['q']}: dialog not closed ({e})")
    _mark_open(role)
    return out


def pass_once(live: Callable[[str], Optional[str]]) -> None:
    """The dispatcher's pass: the open terminal questions of a role whose session is gone (``live`` says ``none``) are
    cancelled; a card drawn after the hook's timeout is adopted or closed; an answered question whose card could not be
    closed is closed again. Never raises."""
    now = time.time() * 1000
    for role in askstore.ask_roles():
        try:
            recs = askstore.asks(role)
        except Exception:
            continue
        dialogs = open_dialogs(role) if recs else []
        if dialogs:
            try:
                st = live(role)
            except Exception:
                st = None
            for r in dialogs:
                # an interrupted dialog leaves the session idle: its end is read from the transcript, else its age
                if st == "none" or _ended_in_transcript(r) or now - (r.get("at") or now) > dialog_max_s() * 1000:
                    try:
                        close_dialog(role, r)
                    except Exception as e:
                        log(f"{r['q']}: dialog not closed ({e})")
        elif _marker(role).exists():
            _mark_open(role)
        for q, r in askstore.asks(role).items():
            try:
                if not r.get("post") and r.get("mirror") == "edge-down" and r.get("channel") and r.get("via") \
                        and now - (r.get("at") or 0) < ADOPT_S * 1000:
                    _adopt(role, q, r)
                elif r.get("post") and r.get("where") in ("terminal", "panel") and r.get("closed") is False:
                    _reclose(role, q, r)
            except Exception as e:
                log(f"{q}: late card not handled ({type(e).__name__}: {e})")


def _adopt(role: str, q: str, r: dict) -> None:
    poster = poster_of(role, r["via"])
    if poster is None:
        return
    edge = poster.edge_id()
    got = poster.api("GET", f"/channels/{r['channel']}/posts?since={int(r.get('at') or 0)}") or {}
    for p in (got.get("posts") or {}).values():
        card = attest.card_of(p, edge)
        if not card or card.get("kind") != "ask" or card.get("q") != q or card.get("requester") != poster.me["id"] \
                or p.get("delete_at"):
            continue
        with askstore.locked(role):
            cur = askstore.asks(role)[q]
            if cur.get("state", "open") == "open" and not cur.get("where"):
                askstore.ask_record(role, {"q": q, "post": p["id"], "thread": p.get("root_id") or p["id"],
                                           "mirror": cur.get("mirror_place") or "adopted",
                                           "hash": attest.text_hash(p.get("message") or "")})
                log(f"{q} ({role}): a late card adopted")
                return
            if cur.get("where"):
                answer = show_answer(cur.get("answer") or {})
                why = f"answered in the {cur['where']}: {answer}"
                ok = _close(poster, p, answer, outcome="answered", where=cur["where"])
            else:
                why = cur.get("why") or ORPHAN
                ok = _close(poster, p, why)
            if not ok:
                log(f"{q} ({role}): a late card not closed — a later pass tries again")
                return
            askstore.ask_record(role, {"q": q, "mirror": "late-closed"})
            log(f"{q} ({role}): a late card closed — {why}")
        return


def _reclose(role: str, q: str, r: dict) -> None:
    poster = poster_of(role, r.get("via"))
    if poster is None:
        return
    card = poster.api("GET", f"/posts/{r['post']}")
    props = card.get("props") or {}
    where = r.get("where") if r.get("where") in ("terminal", "panel") else "terminal"
    if props.get(P("cancelled")) or props.get(P("answered")) or \
            _close(poster, card, show_answer(r.get("answer") or {}), outcome="answered", where=where):
        askstore.ask_record(role, {"q": q, "closed": True})


# ── the inbox side ────────────────────────────────────────────────────────────────────────────────────────────────────
def _returned_file(role: str):
    return paths.marks_dir() / f"{role}.dialogs"


def dialog_returned(role: str, tool: str) -> None:
    """The dialog ``tool`` has returned (its PostToolUse): kept for the inbox's readers, the last 50."""
    if not tool:
        return
    try:
        f = _returned_file(role)
        paths.private_dir(f.parent)
        old = f.read_text().split() if f.exists() else []
        f.write_text("\n".join((old + [tool])[-50:]) + "\n")
    except OSError:
        pass
    for r in askstore.asks(role).values():     # on the record itself: the list above is only a fast path, and keeps 50
        if r.get("tool") == tool and r.get("dialog") != "closed":
            askstore.ask_record(role, {"q": r["q"], "dialog": "closed"})
    _mark_open(role)


def told_already(role: str, e: dict) -> bool:
    """An ``answer`` event of a mirror whose dialog has returned and whose parts that dialog's hook already told the
    session: dropped unread. Before the hook wrote what it told (the two PostToolUse hooks run side by side), every such
    event of the returned dialog is dropped — the hook tells them."""
    tool = e.get("mirror")
    if not tool or e.get("kind") != "answer":
        return False
    try:
        if tool not in _returned_file(role).read_text().split():
            return False
    except OSError:
        return False
    rec = askstore.asks(role).get(str(e.get("q") or ""))
    told = (rec or {}).get("told")
    if told is None:
        return True
    return {str(x) for x in e.get("parts") or []} <= {str(x) for x in told}
