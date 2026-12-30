"""Storage shared by questions, the bridge and the Stop hook: the question registry, snoozes and DM discussions.

Question registry — ``<state>/asks/<role>.jsonl``, append-only; records with the same ask id fold into one (last field
wins). Needed because the server cannot find a post by ask id: ``--cancel ask-…``, ``--open-asks`` and ``--ttl`` work from
here. Fields: ``q`` (ask id), ``post``, ``via``, ``thread``, ``at`` (ms), ``title``, ``ttl`` (hours), ``to`` (addressees),
``blocking``, ``state`` (open | cancelled | answered | declined | gone), ``cancelled_at``, ``why``, ``sink`` (answer-sink key),
``ref`` (the question's id on the sink's side), ``hash`` (the text of the edge's card as it was drawn).

Every question the session asks the owner is here (questions spec, "Every question is in the registry"): ``asked`` —
``chat`` (``aimost post --ask``), ``terminal`` (the terminal dialog, mirrored) or ``local`` (``aimost ask new --local``);
``spec`` — the question as asked (``parts`` with ``title``, ``text``, ``options``, ``rec``, ``multi``); ``session`` and
``tool`` — the session id and the dialog's tool-use id of a terminal question; ``mirror`` — the mirror's place or why there
is none; ``channel`` — where a mirror was asked for when its card did not come back in time. ``post`` is null for a
question without a card. The accepted answer: ``where`` (chat | terminal | panel), ``answer`` ({part: text}), ``by``,
``answered_at``; ``told`` — the parts the dialog's hook told the session, ``closed`` — the card was closed after an answer
outside chat. A record that has ``where`` keeps its state and its answer whatever is folded in after it: the answer
accepted first stays the answer (``locked`` orders two places that answer at once).

``post`` is the id of the question's card: a post of the edge account that names the asking bot as its ``requester``
(``attest.card_of``) — the bot posts a card request, the edge draws the card.

Post props of a question (written by the edge on its card, read by the edge and the bridge):
``aimost_question`` (ask id), ``aimost_ask`` (spec with ``parts``), ``aimost_answers`` ({part: answer}),
``aimost_cancelled`` ({why, at, by}), ``aimost_answered`` ({where, answer, at, by}), ``aimost_declined`` ({by}),
``agent`` (asking role), ``relay`` (relay bot posted it).
"""

from __future__ import annotations

import json
import os
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Dict, Iterator, List, Optional

from . import oslock, paths
from .names import P

ANSWER_FIELDS = ("state", "where", "answer", "by", "answered_at")   # fixed once a record has ``where``


def asks_dir() -> Path:
    return Path(os.environ.get("AIMOST_ASKS_DIR") or paths.state_dir() / "asks")


def ask_record(role: str, rec: dict) -> None:
    d = paths.private_dir(asks_dir())
    p = d / f"{role}.jsonl"
    with open(p, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    os.chmod(p, 0o600)


def asks(role: str) -> Dict[str, dict]:
    """The role's questions: ask id → folded record, in the order they were asked."""
    out: Dict[str, dict] = {}
    try:
        with open(asks_dir() / f"{role}.jsonl", encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except (ValueError, RecursionError):
                    continue
                if not isinstance(r, dict) or not isinstance(r.get("q"), str) or not r["q"]:
                    continue                     # a line that is not a record or names no question: skipped, not fatal
                cur = out.setdefault(r["q"], {})
                if cur.get("where"):         # answered first: reconciliation never reopens or changes it
                    r = {k: v for k, v in r.items() if k not in ANSWER_FIELDS}
                cur.update(r)
    except OSError:
        pass
    return out


@contextmanager
def locked(role: str) -> Iterator[None]:
    """The role's registry held for one answer or close: two places that answer at once are ordered."""
    d = paths.private_dir(asks_dir())
    with open(d / f"{role}.lock", "a") as lk:
        oslock.flock(lk, oslock.LOCK_EX)
        try:
            yield
        finally:
            oslock.flock(lk, oslock.LOCK_UN)


def open_asks(role: str) -> List[dict]:
    return [r for r in asks(role).values() if r.get("state", "open") == "open"]


def ask_roles() -> List[str]:
    return sorted(p.name[:-6] for p in asks_dir().glob("*.jsonl"))


def ask_state(post: dict, answered: Optional[int] = None) -> str:
    """State of a question post: cancelled | declined | answered | open. ``answered`` — answered on every part the
    edge's records attest (``attest``; without it the post's own claim in ``aimost_answers`` is counted, which a bot
    may have written — the bridge passes the attested count wherever the state decides something), or closed as
    answered outside chat (the ``aimost_answered`` mark)."""
    props = post.get("props") or {}
    if props.get(P("answered")):
        return "answered"
    if props.get(P("cancelled")):
        return "cancelled"
    if props.get(P("declined")):
        return "declined"
    parts = (props.get(P("ask")) or {}).get("parts")
    n = len(props.get(P("answers")) or {}) if answered is None else answered
    if parts and n >= len(parts):
        return "answered"
    return "open"


# Snoozed lines of "Waiting for you": key (ask id, or "<sink>:<id>" for a sink question) → {until (ms; null — until
# brought back), by, at, asker}. Written by the bridge; read by the pin, reminders and the Stop hook.
def snooze_path(conn_name: str) -> Path:
    return paths.link_state_dir() / f"{conn_name}.snooze.json"


def snoozes(conn_name: str, now_ms: Optional[float] = None) -> Dict[str, dict]:
    """Snoozed now: key → record; an expired snooze is not snoozed."""
    now_ms = time.time() * 1000 if now_ms is None else now_ms
    try:
        d = json.loads(snooze_path(conn_name).read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in (d.get("items") or {}).items() if v.get("until") is None or v["until"] > now_ms}


# Discussions of questions in a DM ("💬 discuss in DM"): DM thread → question. Written by the bridge, read by
# ``aimost post --conclude``.
def discussions_path(conn_name: str) -> Path:
    return paths.link_state_dir() / f"{conn_name}.discuss.json"


def discussions(conn_name: str) -> dict:
    try:
        return json.loads(discussions_path(conn_name).read_text())
    except (OSError, ValueError):
        return {}
