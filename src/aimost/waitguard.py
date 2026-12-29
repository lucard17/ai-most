"""Stop guard: a turn does not end waiting for the owner's answer without a question card (authority spec).

When the last assistant message of the turn says in the first person that the session waits for the owner's answer,
word or decision — or that it waits until the owner answers — and the role has no open question card to the owner
and no live confirmation card, the Stop hook blocks the stop once per turn: no question — no answer.

What counts as waiting: a first-person phrase in Russian or English about an answer, word, decision, confirmation,
choice or approval, tied to the owner (``l17``, ``владелец``, ``owner``, ``тебя``/``твой``/``ваш``, ``you``/``your``)
or naming nobody; a wait for another named actor (``от ai-plan``, ``from ai-plan``, ``for ai-plan's answer``) is not
it, a negated wait is not it, and quoted or code text is not read. A question card is an open ask record of the role
whose addressee includes the owner of its connection; a live confirmation is an unused, unwithdrawn confirmation mark
of the role — its card still waits for the owner's press. Once per turn: ``<marks>/<role>.wait-asked`` holds the id of
the turn's first record, like ``stale-asked``.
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
_WAIT_RU = re.compile(r"(?<![\w-])(?:я\s+|мы\s+)?(?P<verb>жду|ждём|ждем|ожидаю|ожидаем|дожидаюсь|подожду|дождусь)\b", re.I)
_OBJECT_RU = re.compile(r"(?<![\w-])(?:ответ(?:а|у|ом|е|ов|ы)?|слов(?:а|у|ом|е|о|ам|ах)?|решени\w*|подтвержден\w*"
                        r"|одобрени\w*|выбор(?:а|у|ом|е|ов|ы)?|указани\w*|отмашк\w*|вердикт\w*|разрешени\w*|согласи\w*"
                        r"|согласовани\w*)(?![\w-])", re.I)
_WAIT_EN = re.compile(r"(?<![\w-])(?:(?P<subj>i(?:['\u2019]m|\s+am)?|we(?:['\u2019]re|\s+are)?)\s+)?"
                      r"(?P<verb>waiting|wait|await(?:ing)?)(?:\s+(?:for|on|until)\b)?", re.I)
_OBJECT_EN = re.compile(r"(?<![\w-])(answer|word|decision|confirmation|repl(?:y|ies)|response|choice|approval|verdict"
                        r"|go-ahead)s?(?![\w-])", re.I)
# "пока владелец не ответит", "until the owner answers"
_UNTIL = re.compile(r"(?<![\w-])(?:пока|until)\s+(?:the\s+)?(?:владелец|l17|owner|ты|вы|you)\s+(?:не\s+)?"
                    r"(?:ответит|ответишь|скажет|скажешь|скаж[её]т|решит|решишь|подтвердит|подтвердишь|даст\s+слово|напишет"
                    r"|answers?|replies?|decides?|confirms?)\b", re.I)
# waiting for the inbox, not for a person: events are not a question to the owner
_NOT_OWNER = re.compile(r"(?<![\w-])(?:в\s+ящик\w*|inbox|событи\w*|events?)(?![\w-])", re.I)
# a third-person subject before the English verb ("the job is waiting")
_THIRD = {"is", "are", "was", "were", "be", "been", "being"}
_NEG_RU = re.compile(r"(?<![\w-])не\s+$", re.I)
_NEG_EN = re.compile(r"(?:not|n['\u2019]t)\s+$", re.I)
_PRE_SPLIT = re.compile(r"[,;:]|\s+(?:и|and|но|but)\s+|\s+[\u2014\u2013-]\s+")

MAX_QUOTE = 120


def _own_word(text: str) -> str:
    """The text as the session's own word: without fenced blocks, inline code and quoted phrases."""
    t = _FENCED.sub(" ", text or "")
    t = _INLINE.sub(" ", t)
    return _QUOTED.sub(" ", t)


def _preceding_word(s: str, at: int) -> str:
    m = re.search(r"([\w'\u2019-]+)\s+$", s[:at])
    return m.group(1) if m else ""


def _third_person(word: str) -> bool:
    """A third-person subject before the English verb: "the job is waiting", "he's waiting"."""
    w = word.lower()
    return w in _THIRD or w.endswith(("'s", "\u2019s"))


def _actors(scope: str) -> List[str]:
    named = [x.group(1).rstrip(".") for x in _OTHER.finditer(scope)] + \
            [x.group(1).rstrip(".") for x in _OTHER_EN.finditer(scope)]
    return [x for x in named if x.lower() not in _ARTICLE]


def waiting_for_owner(text: str) -> Optional[str]:
    """The clause where the message waits for the owner's answer/word/decision, or None."""
    own = _own_word(text)
    for sent in re.split(r"(?<=[.!?…])\s+|\n+", own):
        s = sent.strip()
        if not s:
            continue
        for pat, obj in ((_WAIT_RU, _OBJECT_RU), (_WAIT_EN, _OBJECT_EN)):
            for m in pat.finditer(s):
                tail = s[m.end(): m.end() + 140]
                if not obj.search(tail):
                    continue
                segs = _PRE_SPLIT.split(tail)
                clause = segs[0] if segs[0].strip() else (segs[1] if len(segs) > 1 else "")
                pre = _PRE_SPLIT.split(s[max(0, m.start() - 60):m.start()])[-1]
                if _NEG_RU.search(pre) or _NEG_EN.search(pre):
                    continue                       # "не жду", "not waiting"
                if pat is _WAIT_EN and not m.groupdict().get("subj") and _third_person(_preceding_word(s, m.start())):
                    continue                       # "the job is waiting"
                named = _actors(pre + m.group(0) + clause)
                if named and not any(_OWNER.fullmatch(x) for x in named):
                    continue                       # another actor is named: not the owner
                if not named and not _OWNER.search(s) and _NOT_OWNER.search(tail):
                    continue                       # waiting for the inbox, not for a person
                return s[:MAX_QUOTE].strip()
        for _ in _UNTIL.finditer(s):
            named = _actors(s)
            if named and not any(_OWNER.fullmatch(x) for x in named):
                continue
            if _NOT_OWNER.search(s):
                continue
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


def message(role: str, phrase: str, how: str = "") -> str:
    way = how or "`/ask` skill or `aimost post --ask \"<question>\" \"<option>\" \"<option>\"`"
    return ("🛑 aimost wait-guard: the turn ends waiting for the owner's answer («" + phrase + "»), but session «" + role +
            "» has no open question card to the owner — no question, no answer: until the card is asked, nobody waits for "
            "an answer.\nAsk with a card and end the turn: " + way + " (several questions — a .json spec). "
            "Text in a thread is not a question: the owner may never see it. This block comes once per turn; a live "
            "confirmation card counts as a card.")


def reminder(role: str, inp: dict, now: Optional[float] = None, how: str = "") -> Optional[str]:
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
        if inp.get("stop_hook_active"):
            return None                       # the mark cannot be kept: the harness flag is all there is
    return message(role, phrase, how)
