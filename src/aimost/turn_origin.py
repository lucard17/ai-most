"""Reading a Claude Code transcript: who started the current turn, whether the turn has ended, whether the owner typed
into the terminal mid-turn. Used by the delivery hook, the peer guard, the stale-questions reminder and the dispatcher.

Turn start — the last ``type=user`` record whose ``origin.kind`` is ``human`` or ``peer``, or whose ``turnOrigin`` names a
prompt nobody typed (a schedule, a program, the harness itself). Records that do not start a turn: tool results (no
``turnOrigin``), and the ``turnOrigin`` values in ``CONTINUES`` without ``origin.kind`` human or peer — a task
notification, the "limit reset, continue" prompt (``auto_continuation``: it goes on with the interrupted turn, so the
turn stays whoever's it was, the owner's included), the output of the owner's ``!`` command and a compaction summary
(``human`` or ``peer`` with no ``origin``). Any other ``turnOrigin`` — ``system``, ``sdk``, a value of a later release — is
never silently the owner's:

    human  input typed into the session (by the owner, or an automatic prompt typed into the pane) — except a wake-up;
           it only ever *clears* a peer mark set before the turn, it grants nothing;
    wake   an inbox wake-up: input exactly ``/inbox`` or ``/ai-most:inbox`` (or that command, as ``claude --resume …
           /ai-most:inbox`` writes it), or a message of another session whose body *starts* with ``aimost dispatch →``
           (a search anywhere in the text would let a pasted line turn the owner's turn into a wake-up);
    peer   a message of another session;
    scheduled  a prompt the harness fired on a schedule (``CronCreate``, ``/loop``): not the owner's word, whoever set
           the schedule;
    system a prompt the harness or a program put in (``turnOrigin`` ``system`` — a cross-session delivery notice —,
           ``sdk`` — ``claude -p`` —, or one not known here): not the owner's word either; ``/inbox`` from it is a wake;
    none   no transcript or no turn start.

Only the tail of the transcript is read (transcripts can be hundreds of MB).
"""

from __future__ import annotations

import calendar
import functools
import hashlib
import json
import os
import re
import time
from pathlib import Path
from typing import List, Optional, Tuple

from . import claude_store, paths

TAIL_LINES = 4000
WAKE_PREFIX = "aimost dispatch →"
# ``turnOrigin`` values whose record, without ``origin.kind`` human or peer, goes on with the turn instead of starting one
CONTINUES = {"human", "peer", "task_notification", "auto_continuation"}
# Records that do not tell whether a turn is running: queue bookkeeping of background work, metadata.
_NOISE = {"queue-operation", "pr-link", "file-history-snapshot", "file-history-delta", "custom-title", "summary", "mode",
          "permission-mode", "atis-latch", "last-prompt", "tag", "agent-setting",
          # newer Claude Code keeps appending these while background agents run after the turn: without them the turn
          # never looks ended, and the dispatcher never wakes an idle session that has background work
          "data-flow-records", "api-request", "api-request-blob", "api-request-shape", "agent-name", "session-owner",
          "cost-state", "ai-title"}


_TURN_TYPES = {"user", "assistant", "system", "attachment"}


def ts(rec: dict) -> int:
    """Unix time of a record's ``timestamp`` (UTC, ISO 8601); 0 if absent or broken."""
    v = str(rec.get("timestamp") or "")
    try:
        return calendar.timegm(time.strptime(v[:19], "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return 0


def tail(path: str, lines: int = TAIL_LINES) -> List[dict]:
    """The last records of a transcript, parsed; broken lines (a cut in the middle of a character) are skipped."""
    return claude_store.tail_records(path, lines)


def _text(rec: dict) -> str:
    c = (rec.get("message") or {}).get("content")
    if isinstance(c, str):
        return c
    return " ".join(x.get("text", "") for x in c or [] if isinstance(x, dict))


def _kind(rec: dict) -> Optional[str]:
    if rec.get("type") != "user":
        return None
    t = rec.get("turnOrigin")
    if t == "scheduled":   # before ``origin``: a scheduled prompt is never the owner's typing
        return "scheduled"
    k = (rec.get("origin") or {}).get("kind")
    if k in ("human", "peer"):
        return k
    if not t or t in CONTINUES:
        return None
    return "system"        # a prompt nobody typed, a future kind included: not the owner's


def turn_start(recs: List[dict]) -> Optional[int]:
    """Index of the record that started the current turn, or None."""
    for i in range(len(recs) - 1, -1, -1):
        if _kind(recs[i]):
            return i
    return None


def classify(rec: dict) -> str:
    k = _kind(rec)
    t = _text(rec).strip()
    if k in ("human", "system") and (t in ("/inbox", "/ai-most:inbox")
                         or t.startswith(("<command-message>inbox</command-message>",
                                          "<command-message>ai-most:inbox</command-message>",
                                          "<command-name>/inbox</command-name>", "<command-name>/ai-most:inbox</command-name>"))):
        return "wake"
    if k == "peer":
        body = re.sub(r"^.*?<cross-session-message[^>]*>\s*", "", t, count=1, flags=re.S)
        return "wake" if body.startswith(WAKE_PREFIX) else "peer"
    if k in ("scheduled", "system"):
        return k
    return "human" if k == "human" else "none"


def origin(path: str) -> Tuple[str, int]:
    """(who started the current turn, its start time): human | wake | peer | scheduled | system | none."""
    recs = tail(path)
    i = turn_start(recs)
    if i is None:
        return "none", 0
    return classify(recs[i]), ts(recs[i])


def owner_typed_since(path: str, since: float) -> bool:
    """The owner typed into the terminal mid-turn at or after ``since``: Claude Code merges such input into the running
    turn as an ``attachment`` of type ``queued_command`` with ``origin.kind=human`` (messages of sessions are ``peer``).
    A chat post cannot produce such a record; a text a tool typed (``typed-auto.jsonl``) is not the owner's."""
    auto: Optional[List[Tuple[str, float]]] = None
    for r in tail(path):
        a = r.get("attachment") or {}
        if r.get("type") == "attachment" and a.get("type") == "queued_command" \
                and (a.get("origin") or {}).get("kind") == "human" and ts(r) >= int(since):
            auto = _typed_auto(Path(path).stem) if auto is None else auto
            if not _by_tool(a.get("prompt"), ts(r), auto):
                return True
    return False


def tool_started(path: str) -> bool:
    """The current turn was started by a text a tool typed into the pane (``typed-auto.jsonl``): ``origin`` calls it
    ``human``, as the transcript does, and a guard that asks for the owner's words must not take it for them."""
    recs = tail(path)
    i = turn_start(recs)
    return i is not None and _by_tool((recs[i].get("message") or {}).get("content"), ts(recs[i]),
                                      _typed_auto(Path(path).stem))


# Session-lifecycle commands that tools print into the pane (a restart prints /wake-up, self-compaction /compact and
# /wake-up): typed by a program, not the owner's word to the session. The commands are the harness's own — the module
# constant ``LIFECYCLE`` of its bundled adapter, read without calling the adapter and never from a shadowing one — and
# the owner's setting adds to them: ``<config>/lifecycle`` (one command name per line) and ``AIMOST_LIFECYCLE``
# (space-separated), both added; a broken or empty file adds nothing.
DEFAULT_LIFECYCLE = ("wake-up", "compact", "self-compact")
# Printed bare: ``/wake-up please do X`` is the owner's own sentence, ``/compact keep pointers`` is the tool's.
_BARE = {"wake-up"}


def _harness_words(harness: str) -> Tuple[str, ...]:
    """The bundled adapter's ``LIFECYCLE``; the three defaults when it names none or the harness is not a bundled one."""
    import importlib
    from . import adapters
    if harness not in adapters.BUNDLED:
        return DEFAULT_LIFECYCLE
    try:
        words = getattr(importlib.import_module(f"{adapters.__name__}.{harness}"), "LIFECYCLE")
        return tuple(str(w).lstrip("/") for w in words if str(w).lstrip("/")) or DEFAULT_LIFECYCLE
    except (ImportError, AttributeError, TypeError):
        return DEFAULT_LIFECYCLE


def _owner_words() -> Tuple[str, ...]:
    out = [w.lstrip("/") for w in os.environ.get("AIMOST_LIFECYCLE", "").split() if w.lstrip("/")]
    try:
        lines = (paths.config_dir() / "lifecycle").read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return tuple(out)
    out += [w for w in (ln.strip().lstrip("/") for ln in lines) if w and " " not in w]
    return tuple(out)


@functools.lru_cache(maxsize=None)
def lifecycle_pattern(harness: str = "claude") -> "re.Pattern[str]":
    """The pattern of lifecycle commands of one harness, built once per process and harness."""
    alts = []
    for w in dict.fromkeys(_harness_words(harness) + _owner_words()):
        n = re.escape(w)
        alts.append(rf"/{n}\s*$" if w in _BARE else rf"/{n}\b")
        alts.append(rf"<command-message>{n}</command-message>")
        alts.append(rf"<command-name>/{n}</command-name>")
    return re.compile(r"^\s*(?:" + "|".join(alts) + ")")


# Free text a tool types into a pane looks like the owner's in the transcript. The tool that types it lists it, one JSON line
# per typing: ``{"session": <id>, "at": <unix seconds>, "sha16": <first 16 hex digits of the text's sha256>}``. The bridge only
# reads the file; its writer trims it.
TYPED_AUTO = "typed-auto.jsonl"
TYPED_AUTO_S = 30        # an input this near a listed typing of the same text is that typing


def _typed_auto(session: str) -> List[Tuple[str, float]]:
    """(text hash, time) of each text a tool typed into the session; a file or a line that cannot be read is skipped."""
    out: List[Tuple[str, float]] = []
    try:
        lines = (paths.marks_dir() / TYPED_AUTO).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return out
    for ln in lines:
        try:
            d = json.loads(ln)
            if d["session"] == session:
                out.append((str(d["sha16"]), float(d["at"])))
        except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
            continue
    return out


def _sha16(content: object) -> str:
    """The hash of a typed text as its writer makes it: the text (the text parts joined with a newline), its trailing
    whitespace dropped. Anything that is neither a text nor a list of parts (a number, an object) is no text."""
    if isinstance(content, str):
        text = content
    elif isinstance(content, (list, tuple)):
        text = "\n".join(str(x.get("text") or "") for x in content
                          if isinstance(x, dict) and x.get("type") == "text")
    else:
        text = ""
    return hashlib.sha256(text.rstrip().encode("utf-8", "replace")).hexdigest()[:16]


def _by_tool(content: object, at: int, auto: List[Tuple[str, float]]) -> bool:
    """The input is one of the typings ``auto`` a tool listed: the same text, at most ``TYPED_AUTO_S`` apart."""
    if not auto:
        return False
    sha = _sha16(content)
    return any(h == sha and abs(at - t) <= TYPED_AUTO_S for h, t in auto)


def tool_typed(session: str, text: object, at: float) -> bool:
    """``text`` is a typing a tool listed for ``session`` in ``typed-auto.jsonl``, at most ``TYPED_AUTO_S`` from ``at``."""
    return bool(session) and _by_tool(text, at, _typed_auto(session))


def typed_in_turn(path: str, harness: str = "claude") -> int:
    """When the owner last typed into the session in the current turn (epoch; 0 — not in this turn): the turn start when it
    is ``human``, else the newest mid-turn ``queued_command`` of ``origin.kind=human`` after it. A wake-up or a session's
    message starting the turn, typing in an earlier turn, a lifecycle command a tool printed (the harness's lifecycle commands) and a
    text a tool typed (``typed-auto.jsonl``) do not count."""
    recs = tail(path)
    i = turn_start(recs)
    return 0 if i is None else _latest(recs[i:], path, harness)


def _typed(r: dict, harness: str, auto: List[Tuple[str, float]]) -> int:
    """The record's time when it is the owner's typing (a ``human`` turn start or mid-turn input), else 0. ``auto`` — the
    texts a tool typed into this session."""
    a = r.get("attachment") or {}
    if _kind(r) == "human" and classify(r) == "human":
        text, content = _text(r), (r.get("message") or {}).get("content")
    elif r.get("type") == "attachment" and a.get("type") == "queued_command" and (a.get("origin") or {}).get("kind") == "human":
        text, content = str(a.get("prompt") or ""), a.get("prompt")
    else:
        return 0
    if lifecycle_pattern(harness).match(text):
        return 0
    return 0 if _by_tool(content, ts(r), auto) else ts(r)


def _latest(recs: List[dict], path: str, harness: str, until: Optional[float] = None) -> int:
    auto = _typed_auto(Path(path).stem)    # a transcript is named by its session's id
    return max([at for at in (_typed(r, harness, auto) for r in recs) if until is None or at <= until] or [0])


def last_typed(path: str, harness: str = "claude", until: Optional[float] = None) -> int:
    """When the owner last typed into the session in any turn within the tail (epoch; 0 — never); a time after ``until``
    is passed over."""
    return _latest(tail(path), path, harness, until)


def quiet_for(path: str, now: Optional[float] = None) -> Optional[int]:
    """Seconds since the last record of the conversation itself (user, assistant, system, attachment) — not the file's
    mtime: background agents keep appending bookkeeping records, so the file never goes quiet while they run, and a turn
    that ended with an empty reply (no end-of-turn record) stays "busy" with the owner's message unread. None — no such
    record with a time in the tail."""
    last = None
    for r in tail(path, lines=2000):
        if r.get("type") in _NOISE or r.get("type") not in _TURN_TYPES:
            continue
        last = r
    if not last or not ts(last):
        return None
    return int((time.time() if now is None else now) - ts(last))


def turn_ended(path: str) -> bool:
    """The session's turn is over: the last meaningful record is the end-of-turn system record. ``claude agents`` keeps
    a session "busy" while background work runs after the turn, and that work's queue records keep the transcript
    changing — they are skipped."""
    last = None
    for r in tail(path, lines=2000):
        # Claude Code keeps adding bookkeeping record types ("tools-used", "api-request-route" after the turn's end); a
        # list of them is always one release behind, and the turn then never looks ended. Only the records that make or
        # start a turn count: user, assistant, system and attachment.
        if r.get("type") in _NOISE or r.get("type") not in _TURN_TYPES:
            continue
        last = r
    return bool(last) and last.get("type") == "system" and last.get("subtype") in ("turn_duration", "stop_hook_summary")
