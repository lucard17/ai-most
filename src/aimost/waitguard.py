"""Stop guard: a turn does not end waiting for the owner's answer without a question card (authority spec).

When the last assistant message of the turn says in the first person that the session waits for the owner's answer,
word or decision — or that it waits until the owner answers — and the role has no open question card to the owner
and no live confirmation card, the Stop hook blocks the stop once per turn: no question — no answer.

What counts as waiting: a first-person phrase in Russian or English about an answer, word, decision, confirmation
or choice, tied to the owner (``l17``, ``владелец``, ``owner``, ``тебя``/``твой``/``ваш``, ``you``/``your``) or naming
nobody; a wait for another named actor (``от ai-plan``, ``from ai-plan``) is not it, and quoted or code text is not
read. A question card is an open ask record of the role whose addressee includes the owner of its connection; a live
confirmation is an unused, unwithdrawn confirmation mark of the role — its card still waits for the owner's press.
Once per turn: ``<marks>/<role>.wait-asked`` holds the id of the turn's first record, like ``stale-asked``.
"""

from __future__ import annotations

import re
import time
from typing import List, Optional

from . import askstore, confirm, connections, inbox, paths, turn_origin

# quoted and code text is not the session's own word
_FENCED = re.compile(r"```.*?```", re.S)
_INLINE = re.compile(r"`[^`\n]*`")
_QUOTED = re.compile(r"«[^»]*»|“[^”]*”|\"[^\"\n]*\"")

_OWNER = re.compile(r"(?<![\w-])(l17|владел\w*|owner|хозя\w*|тебя|тебе|тобой|твой|твоя|твоё|твое|твоего|твоею|твоей"
                    r"|твоим|твоих|твою|вас|вам|вами|ваш\w*|you|your|yours)(?![\w-])", re.I)
# the addressee named after "от"/"from" and "for X's answer": another role is not the owner
_OTHER = re.compile(r"(?<![\w-])(?:от|from)\s+@?([A-Za-z0-9][A-Za-z0-9_.-]*)", re.I)
_OTHER_EN = re.compile(r"(?<![\w-])(?:for|from|of)\s+(?:the\s+)?@?([A-Za-z0-9][A-Za-z0-9_.-]*)['\u2019]?s?\s+"
                       r"(?:answer|word|decision|confirmation|reply|response|choice|approval|verdict|go-ahead)", re.I)
_ARTICLE = {"the", "a", "an", "this", "that", "these", "those", "his", "her", "its", "their", "them"}

# first-person waits (Russian and English); the tail is the words that follow, where the object stands
_WAIT_RU = re.compile(r"(?<![\w-])(?:я\s+|мы\s+)?(?:жду|ждём|ждем|ожидаю|ожидаем|дожидаюсь|подожду|дождусь)\b([^.!?\n]{0,140})", re.I)
_OBJECT_RU = re.compile(r"(?<![\w-])(ответ|слов|решени|подтвержден|выбор|указани|отмашк|вердикт|разрешени|согласи)", re.I)
_WAIT_EN = re.compile(r"(?<![\w-])(?:i(?:['’]m|\s+am)?\s+|we(?:['’]re|\s+are)?\s+)?(?:waiting|wait|await(?:ing)?)"
                      r"(?:\s+(?:for|on|until))?\b([^.!?\n]{0,140})", re.I)
_OBJECT_EN = re.compile(r"(?<![\w-])(answer|word|decision|confirmation|reply|response|choice|approval|verdict|go-ahead)"
                        r"(?![\w-])", re.I)
# "пока владелец не ответит", "until the owner answers"
_UNTIL = re.compile(r"(?<![\w-])(?:пока|until)\s+(?:владелец|l17|owner|ты|вы|you)\s+(?:не\s+)?"
                    r"(?:ответит|скажет|скаж[её]т|решит|подтвердит|даст\s+слово|напишет|отве[тч]ит"
                    r"|answers?|replies?|decides?|confirms?)\b", re.I)
# waiting for the inbox, not for a person: events are not a question to the owner
_NOT_OWNER = re.compile(r"(?<![\w-])(?:в\s+ящик\w*|inbox|событи\w*|events?)(?![\w-])", re.I)

MAX_QUOTE = 120


def _own_word(text: str) -> str:
    """The text as the session's own word: without fenced blocks, inline code and quoted phrases."""
    t = _FENCED.sub(" ", text or "")
    t = _INLINE.sub(" ", t)
    return _QUOTED.sub(" ", t)


def waiting_for_owner(text: str) -> Optional[str]:
    """The clause where the message waits for the owner's answer/word/decision, or None."""
    own = _own_word(text)
    for sent in re.split(r"(?<=[.!?…])\s+|\n+", own):
        s = sent.strip()
        if not s:
            continue
        for pat, obj in ((_WAIT_RU, _OBJECT_RU), (_WAIT_EN, _OBJECT_EN)):
            m = pat.search(s)
            if not m or not obj.search(m.group(1)):
                continue
            tail, span = m.group(1), s[m.start():]
            named = [x.group(1).rstrip(".") for x in _OTHER.finditer(span)] + \
                    [x.group(1).rstrip(".") for x in _OTHER_EN.finditer(span)]
            named = [x for x in named if x.lower() not in _ARTICLE]
            if named and not any(_OWNER.fullmatch(x) for x in named):
                continue                      # another actor is named: not the owner
            if not named and not _OWNER.search(s) and _NOT_OWNER.search(tail):
                continue                      # waiting for the inbox, not for a person
            return s[:MAX_QUOTE].strip()
        if _UNTIL.search(s):
            return s[:MAX_QUOTE].strip()
    return None


def last_assistant_text(recs: List[dict]) -> str:
    """The text blocks of the last assistant record of the transcript tail."""
    for rec in reversed(recs):
        if rec.get("type") != "assistant":
            continue
        c = (rec.get("message") or {}).get("content")
        if isinstance(c, str):
            t = c
        else:
            t = "\n".join(str(x.get("text") or "") for x in (c or [])
                          if isinstance(x, dict) and x.get("type") in (None, "text"))
        return t
    return ""


def _live_confirmations(role: str, now: float) -> List[str]:
    """Confirmations of the role whose card still waits for the owner's press: unused, not withdrawn and within its life."""
    out: List[str] = []
    d = paths.marks_dir() / inbox.valid_name(role)
    try:
        files = sorted(d.glob("*.json"))
    except OSError:
        return out
    for f in files:
        if not confirm.ID_RE.match(f.stem):
            continue
        rec = confirm.peek(role, f.stem)
        if not isinstance(rec, dict) or rec.get("used") is not False or rec.get("withdrawn"):
            continue
        if not rec.get("post"):
            continue
        try:
            at = float(rec.get("at") or 0)
        except (TypeError, ValueError):
            continue
        if now - at <= confirm.life_of(rec):
            out.append(str(rec.get("id") or f.stem))
    return out


def open_cards(role: str, now: Optional[float] = None) -> List[str]:
    """Cards that still wait for the owner: open ask records addressed to the owner of their connection, and live
    confirmations."""
    now = time.time() if now is None else now
    conns = connections.connections()
    out: List[str] = []
    for q, r in askstore.asks(role).items():
        if r.get("state", "open") != "open" or not r.get("post"):
            continue
        owner = (conns.get(r.get("via") or "") or {}).get("OWNER")
        if owner and owner in (r.get("to") or []):
            out.append(q)
    out += _live_confirmations(role, now)
    return out


def message(role: str, phrase: str) -> str:
    return ("🛑 aimost wait-guard: the turn ends waiting for the owner's answer («" + phrase + "»), but session «" + role +
            "» has no open question card to the owner — no question, no answer: until the card is asked, nobody waits for "
            "an answer.\nAsk with a card and end the turn: the ask skill (`/ask`), or `aimost post --thread <thread> "
            "--to <owner> --ask \"<question>\" \"<option>\" \"<option>\"` (several questions — a .json spec; without "
            "--thread it goes to the owner's DM). Text in a thread is not a question: the owner may never see it. "
            "This block comes once per turn; a live confirmation card counts as a card.")


def reminder(role: str, inp: dict, now: Optional[float] = None) -> Optional[str]:
    """The Stop-hook reason when the turn ends waiting for the owner without a card; None otherwise."""
    tp = str(inp.get("transcript_path") or "")
    recs = turn_origin.tail(tp) if tp else []
    text = last_assistant_text(recs) if recs else ""
    if not text.strip():
        text = str(inp.get("last_assistant_message") or "")
    if not text.strip():
        return None
    phrase = waiting_for_owner(text)
    if not phrase:
        return None
    now = time.time() if now is None else now
    if open_cards(role, now):
        return None
    turn = ""
    if recs:
        i = turn_origin.turn_start(recs)
        if i is not None:
            first = recs[i]
            turn = str(first.get("uuid") or turn_origin.ts(first) or "")
    mark = paths.marks_dir() / f"{role}.wait-asked"
    if turn:
        try:
            if mark.read_text(encoding="utf-8", errors="replace").strip() == turn:
                return None                   # once per turn
        except OSError:
            pass
    elif inp.get("stop_hook_active"):
        return None                           # no turn id to remember: the harness says we blocked already
    try:
        paths.private_dir(paths.marks_dir())
        mark.write_text(turn or str(int(now)), encoding="utf-8")
    except OSError:
        pass
    return message(role, phrase)
