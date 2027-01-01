"""Session inbox: an append-only event queue per role, with a read cursor.

Sources (the link daemon, other sessions, plugins) append events; the delivery hook and the dispatcher hand them to the
session. Storage, all under ``paths.inbox_dir()`` (mode 0700, the trust boundary — only this unix user can write):

    <role>.jsonl    events, one JSON object per line, only appended
    <role>.cursor   how many lines have been handed out
    <role>.lock     flock target: two readers never hand out the same event twice
    <role>.mode     "auto|chat|cli <epoch>" — the session mode the owner set; a missing file reads as auto
    .global-mode    "auto|chat|cli <epoch>" — the global session mode over every role: auto keeps each role's own,
                    chat or cli puts every session there (a live background session stays in chat under cli); a
                    missing file is off — no global mode is set
    <role>.mute     thread ids that do not wake the role (a mention still does)
    <role>.follow   foreign thread ids the role gets in full
    <role>.ids      ids of forwarded events already taken (a repeated send is not stored twice)
    <role>.held     line numbers of held events the cursor passed while the hours were closed (bot-hours spec)
    <role>.released the last range of held lines told as released in the decision log (told once)

An event: ``{"at", "from", "kind", "text"}`` plus optional ``thread``, ``channel``, ``via`` (connection), ``role``
(sender role: owner / peer / person), ``post`` (chat post id), ``held`` (put outside the hours by a non-owner — waits
for the opening), ``src`` (``chat`` — put by the bridge's own chat paths; the dialog database records such events).
A ``reminder`` event (reminders spec) also has ``reminder`` (its id), ``fire`` (the firing) and, set in a peer's turn,
``peers``; its ``role`` is its weight, with or without ``via``. Specs: delivery, authority, bot-hours, reminders, dialogs.
"""

from __future__ import annotations

from . import oslock
import glob
import json
import os
import re
import time
import uuid
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple

from . import claude_store, connections, dialogs, forward, hours, paths, trace

NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,80}$")
THREAD_RE = re.compile(r"^[a-z0-9]{20,32}$")
DEFAULT_URGENT = "answer message reaction discuss"
DEFAULT_EVENT_MAX = 1000
# Marker the questions module puts into a free-text answer; such an answer counts as the owner's words.
FREE_TEXT_MARK = "↩️ free-text answer"
BOT_CACHE_S = 600
IDS_KEEP = 2000   # forwarded event ids remembered per role, to take a repeated send once

FORWARD_FAILED = 4   # exit code of a send to a remote role the far side did not take

Event = Dict[str, object]


class InboxError(Exception):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code


def valid_name(name: str) -> str:
    if not NAME_RE.match(name or ""):
        raise InboxError(f"bad role name {name!r}")
    return name


def role_name(title: Optional[str]) -> Optional[str]:
    """A session title as a role name, None — the title cannot name an inbox, so the session is not a role. Titles are
    free text; hooks take a session through this and pass it by when it is not a role, instead of failing on it."""
    return title if title and NAME_RE.match(title) else None


def is_peer(e: Event) -> bool:
    """A chat post from someone who is not the owner, or a reminder set in a peer's turn."""
    if e.get("kind") == "reminder":
        return e.get("role") == "peer"
    return e.get("role") in ("peer", "person") and bool(e.get("via"))


def is_peer_trigger(e: Event) -> bool:
    """A peer post that makes the turn it starts read-only (peer guard): every peer post but one of a trusted bot —
    a bot of the connection itself, or a bot the owner named in ``<config>/peer-bots`` (the link marks such an event
    ``trusted_bot``). The post is still a peer's for delivery: it waits for a turn of its own in the owner's turn."""
    return is_peer(e) and not e.get("trusted_bot")


def trusted_bots() -> Set[str]:
    """Logins (lower case, without ``@``) the owner listed in ``<config>/peer-bots``: per line, blank lines and
    ``#`` comments ignored. A file that cannot be read names none (the connection's own bots stay trusted)."""
    try:
        text = (paths.config_dir() / "peer-bots").read_text(encoding="utf-8")
    except (OSError, ValueError):      # an unreadable or not-UTF-8 file names no bot
        return set()
    out: Set[str] = set()
    for line in text.splitlines():
        name = line.split("#", 1)[0].strip().lstrip("@").lower()
        if name:
            out.add(name)
    return out


def is_owner_chat(e: Event) -> bool:
    """The owner's chat message — or a reminder the owner set from the chat: the turn is "from chat"."""
    if e.get("kind") == "reminder":
        return e.get("role") == "owner"
    return e.get("role") == "owner" and bool(e.get("via")) and e.get("kind") == "message"


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# Called after events are acknowledged: fn(role, acked_events). Receipts (👀) and activity ("typing…") register here.
AckListener = Callable[[str, List[Event]], None]
ACK_LISTENERS: List[AckListener] = []


class Inbox:
    def __init__(self, name: str, directory: Optional[Path] = None):
        self.name = valid_name(name)
        self.dir = paths.private_dir(Path(directory) if directory else paths.inbox_dir())

    # ── files ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def _f(self, suffix: str) -> Path:
        return self.dir / f"{self.name}{suffix}"

    @contextmanager
    def _locked(self) -> Iterator[None]:
        with open(self._f(".lock"), "a") as lk:
            oslock.flock(lk, oslock.LOCK_EX)
            try:
                yield
            finally:
                oslock.flock(lk, oslock.LOCK_UN)

    def _lines(self) -> List[str]:
        try:
            with open(self._f(".jsonl"), encoding="utf-8") as f:
                return f.read().splitlines()
        except FileNotFoundError:
            return []

    def cursor(self) -> int:
        try:
            return int(self._f(".cursor").read_text().strip() or 0)
        except (FileNotFoundError, ValueError):
            return 0

    def _set_cursor(self, n: int) -> None:
        tmp = self._f(".cursor.tmp")
        tmp.write_text(f"{n}\n")
        paths.replace(tmp, self._f(".cursor"))

    def _held_lines(self) -> List[int]:
        """Line numbers of held events the cursor passed while the hours were closed — they wait for the opening."""
        try:
            return sorted({int(x) for x in self._f(".held").read_text().split()})
        except (FileNotFoundError, ValueError):
            return []

    def _set_held_lines(self, lines: List[int]) -> None:
        if not lines:
            self._f(".held").unlink(missing_ok=True)
            return
        tmp = self._f(".held.tmp")
        tmp.write_text("".join(f"{i}\n" for i in lines))
        paths.replace(tmp, self._f(".held"))

    def hours_open(self) -> bool:
        """Whether the role's schedule lets delivery run now (bot-hours spec). No connection, no HOURS key, a bad
        key, any error — open: hours must never silently cut delivery (fail open)."""
        try:
            c = connections.own_connection(self.name)
            if not c:
                return True
            open_, _, _ = hours.is_open(c.get("HOURS", ""), self.name, paths.state_dir())
            return open_
        except Exception:
            return True

    def _events(self, start: int, end: int) -> List[Tuple[int, Event]]:
        """Events with 1-based line numbers (the number ``show`` takes)."""
        out = []
        for i, line in enumerate(self._lines()[start:end], start + 1):
            try:
                out.append((i, json.loads(line)))
            except json.JSONDecodeError:
                out.append((i, {"kind": "broken", "text": line}))
        return out

    # ── writing ────────────────────────────────────────────────────────────────────────────────────────────────────
    def put(self, text: str, *, sender: str = "", kind: str = "message", via: str = "", role: str = "",
            channel: str = "", thread: str = "", post: str = "", held: bool = False, declined: bool = False,
            extra: Optional[Event] = None) -> Event:
        if not text:
            raise InboxError("empty text")
        e: Event = {"at": now_iso(), "from": sender, "kind": kind or "message", "text": text}
        for k, v in (("thread", thread), ("channel", channel), ("via", via), ("role", role), ("post", post)):
            if v:
                e[k] = v
        if held:
            e["held"] = True
        if declined:
            e["declined"] = True        # an ``answer`` of the owner's "🚫 Decline": no option, the question is closed
        for k, v in (extra or {}).items():
            e.setdefault(k, v)
        try:
            cfg = forward.config(self.name)
            if cfg:
                # a remote role: the event goes to its own machine and is not kept here (delivery spec)
                e["id"] = uuid.uuid4().hex
                forward.send(self.name, e, cfg)
                return e
        except forward.ForwardError as err:
            raise InboxError(str(err), code=FORWARD_FAILED)
        self.append(e)
        return e

    def append(self, e: Event) -> bool:
        """Write a ready event into this machine's inbox. An event with an ``id`` (a forwarded one) already taken is not
        written again — False. The ids taken are the last IDS_KEEP, in ``<role>.ids``."""
        with self._locked():
            eid = str(e.get("id") or "")
            if eid:
                taken = self._taken_ids()
                if eid in taken:
                    return False
            with open(self._f(".jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(e, ensure_ascii=False, separators=(",", ":")) + "\n")
            if eid:                         # after the write: a failed write must not leave the id taken
                taken.append(eid)
                self._save_ids(taken[-IDS_KEEP:])
            line = self._line_count()
        os.chmod(self._f(".jsonl"), 0o600)
        self._trace_written(e, line)
        dialogs.record_in(self.name, e)     # after the lock: a chat event with a thread (spec: dialogs); never raises
        return True

    def _taken_ids(self) -> List[str]:
        try:
            return self._f(".ids").read_text().split()
        except FileNotFoundError:
            return []

    def _save_ids(self, ids: List[str]) -> None:
        tmp = self._f(".ids.tmp")
        tmp.write_text("".join(f"{i}\n" for i in ids))
        paths.replace(tmp, self._f(".ids"))

    def _line_count(self) -> Optional[int]:
        """Lines in the file — the number of the event just written, which the lock keeps ours. Only for the decision log:
        None on any failure, so that a delivery never depends on it."""
        try:
            if not trace.enabled():
                return None
            with open(self._f(".jsonl"), "rb") as f:
                return f.read().count(b"\n")
        except Exception:
            return None

    def _trace_written(self, e: Event, line: Optional[int]) -> None:
        try:
            trace.record("event-written", src="inbox", role=self.name, conn=e.get("via"), post=e.get("post"),
                         thread=e.get("thread"), channel=e.get("channel"), from_=e.get("from"), sender=e.get("role"),
                         line=line, preview=None if e.get("kind") == "reminder" else e.get("text"), data={"held": True} if e.get("held") else None)
        except Exception:
            pass

    # ── reading ────────────────────────────────────────────────────────────────────────────────────────────────────
    def _deferred_events(self, deferred: List[int]) -> List[Tuple[int, Event]]:
        return [p for i in deferred for p in self._events(i - 1, i)]

    def _visible(self) -> List[Tuple[int, Event]]:
        """Unread events delivery can hand out now (bot-hours spec): while the hours are closed a held event waits and
        the deferred ones are not visible either; once open, the deferred ones come first, in order."""
        c, n = self.cursor(), len(self._lines())
        deferred, rest = self._held_lines(), self._events(c, n)
        if not self.hours_open():
            return self._untold([(i, e) for i, e in rest if not e.get("held")])
        return self._untold(self._deferred_events(deferred) + rest)

    def _untold(self, events: List[Tuple[int, Event]]) -> List[Tuple[int, Event]]:
        """Without the ``answer`` events of a mirror card whose dialog has returned and already told the session those
        parts (questions spec: the session must not act twice). Read past, never handed."""
        if not any(e.get("mirror") for _, e in events):
            return events
        from . import mirror
        return [(i, e) for i, e in events if not mirror.told_already(self.name, e)]

    def count(self) -> int:
        """Unread the role could be woken for now — outside the hours this excludes held events."""
        return len(self._visible())

    def unread(self, ack: bool = False, before_peer: bool = False, reader: str = "service") -> List[Tuple[int, Event]]:
        """Unread events; ``ack`` moves the cursor past them. ``before_peer`` stops at the first peer post: the cursor is
        linear, so a peer post and everything after it wait for the end of the owner's turn. Held events (bot-hours
        spec): while the hours are closed they are skipped, and a later non-held event is still handed at once — the
        passed held lines wait in ``<role>.held`` and go out, in order, as soon as the hours open. ``reader`` — who reads
        (``hook``, ``cli``, ``service``), for the decision log."""
        with self._locked():
            c, n = self.cursor(), len(self._lines())
            deferred = self._held_lines()
            rest = self._events(c, n)
            events = (self._deferred_events(deferred) + rest) if self.hours_open() \
                else [(i, e) for i, e in rest if not e.get("held")]
            last = events[-1][0] if events else None
            events = self._untold(events)
            if before_peer:
                k = next((j for j, (_, e) in enumerate(events) if is_peer(e)), -1)
                if k >= 0:
                    events = events[:k]
                if not events:
                    return []
            if ack:
                ends = [events[-1][0]] if events else []
                if last is not None and not before_peer:
                    ends.append(last)          # a dropped event at the end is read past too
                new_c = max([c] + ends)
                done = {i for i, _ in events}
                passed = {i for i, e in rest if e.get("held") and c < i <= new_c} - done
                self._set_held_lines(sorted((set(deferred) - done) | passed))
                self._set_cursor(new_c)
        if ack:
            self._trace_read(events, reader)
            acked = [e for _, e in events]
            write_turn_marks(self.name, acked)
            for fn in list(ACK_LISTENERS):
                try:
                    fn(self.name, acked)
                except Exception:  # a listener (receipt, activity) must never break delivery
                    pass
        return events

    def ack_one(self, line: int, reader: str = "service") -> bool:
        """Acknowledge one event by its 1-based line, only when it is the single visible unread event: the cursor is
        linear, so beside any other unread event nothing is passed and False is returned; no other event is consumed.
        For the worker of an mcode turn, which takes its answer event alone and leaves it for the session's own read
        when anything else is unread. ``reader`` — for the decision log, as in ``unread``."""
        with self._locked():
            events = self._visible()
            if len(events) != 1 or events[0][0] != line:
                return False
            c, n = self.cursor(), len(self._lines())
            deferred = self._held_lines()
            done = {line}
            rest = self._events(c, n)
            new_c = max(c, line)
            passed = {i for i, e in rest if e.get("held") and c < i <= new_c} - done
            self._set_held_lines(sorted((set(deferred) - done) | passed))
            self._set_cursor(new_c)
        self._trace_read(events, reader)
        acked = [e for _, e in events]
        write_turn_marks(self.name, acked)
        for fn in list(ACK_LISTENERS):
            try:
                fn(self.name, acked)
            except Exception:  # a listener (receipt, activity) must never break delivery
                pass
        return True

    def trace_released(self, lo: int, hi: int, src: str) -> None:
        """The one writer of ``released`` (the dispatcher's wake and a reader both come here): a range already told — a
        file of the inbox remembers it across processes — is not told twice. Never raises."""
        try:
            if not trace.enabled():
                return
            f = self._f(".released")
            try:
                old = [int(x) for x in f.read_text().split()]
            except (OSError, ValueError):
                old = []
            if len(old) == 2 and old[1] > len(self._lines()):
                old = []                      # a range beyond the inbox is a former role's: start over
            if len(old) == 2 and old[0] <= lo and hi <= old[1]:
                return
            f.write_text(f"{lo} {hi}\n")
            trace.record("released", src=src, role=self.name, lines=[lo, hi],
                         why="the working hours opened: held events go to the session")
        except Exception:
            pass

    def _trace_read(self, events: List[Tuple[int, Event]], reader: str) -> None:
        """``released`` (held events handed out: the hours opened) and ``read`` — after the cursor moved, outside the lock."""
        try:
            if not events:
                return
            held = [i for i, e in events if e.get("held")]
            if held:
                self.trace_released(min(held), max(held), "inbox")
            trace.record("read", src="inbox", role=self.name, lines=[min(i for i, _ in events), max(i for i, _ in events)],
                         data={"reader": reader})
        except Exception:
            pass

    def urgent(self, kinds: Optional[Sequence[str]] = None) -> bool:
        kinds = list(kinds) if kinds is not None else os.environ.get("AIMOST_URGENT_KINDS", DEFAULT_URGENT).split()
        return any((e.get("kind") or "message") in kinds for _, e in self._visible())

    def peer_pending(self) -> Optional[Tuple[int, List[str]]]:
        peers = [e for _, e in self._visible() if is_peer(e)]
        if not peers:
            return None
        return len(peers), sorted({str(e.get("from") or "") for e in peers})

    def show(self, i: int) -> Optional[Event]:
        lines = self._lines()
        if not 1 <= i <= len(lines):
            return None
        return json.loads(lines[i - 1])

    # ── thread subscriptions ───────────────────────────────────────────────────────────────────────────────────────
    def subscribe(self, cmd: str, thread: str) -> None:
        """mute — the thread does not wake the role (a mention still does); follow — get a foreign thread in full.
        The two lists exclude each other; un* removes from its list."""
        if cmd not in ("mute", "unmute", "follow", "unfollow"):
            raise InboxError(f"unknown command {cmd!r}")
        if not THREAD_RE.match(thread or ""):
            raise InboxError("thread id?")
        base = cmd[2:] if cmd.startswith("un") else cmd
        own = self._f("." + base)
        other = self._f(".follow" if base == "mute" else ".mute")
        for p in (own, other):
            p.touch(exist_ok=True)

        def ids(p: Path) -> List[str]:
            return [x for x in p.read_text().splitlines() if x]

        if cmd.startswith("un"):
            own.write_text("".join(f"{x}\n" for x in ids(own) if x != thread))
        else:
            if thread not in ids(own):
                with open(own, "a") as f:
                    f.write(thread + "\n")
            other.write_text("".join(f"{x}\n" for x in ids(other) if x != thread))

    def threads(self, kind: str) -> List[str]:
        try:
            return [x for x in self._f("." + kind).read_text().splitlines() if x]
        except FileNotFoundError:
            return []


# ── turn marks (read by the guard hooks) ───────────────────────────────────────────────────────────────────────────────
def write_turn_marks(role: str, acked: List[Event]) -> None:
    """Marks for the guards, from the events just handed out:
    <role>.chat        the owner's chat message — the turn is "from chat" (confirmation guard);
    <role>.owner-words the owner spoke not by a button (stale-questions reminder);
    <role>.peer        a peer's chat post — the turn is read-only (peer guard). Set even when the batch also holds the
                       owner's message: the cursor is linear, an owner's message in any thread must not clear it;
    <role>.owner-at    "<epoch> <via> <thread>" — the owner's latest chat word handed out (a message, an answer, a reaction):
                       where an unlabelled session asks the owner (``ask_place``)."""
    owner = [e for e in acked if e.get("role") == "owner" and e.get("via")]
    peers = sorted({str(e.get("peers") or e.get("from") or "") for e in acked if is_peer_trigger(e)})
    md = None

    def mark(suffix: str, content: str) -> None:
        nonlocal md
        md = md or paths.private_dir(paths.marks_dir())
        (md / f"{role}{suffix}").write_text(content + "\n")

    if any(is_owner_chat(e) for e in acked):
        mark(".chat", str(int(time.time())))
    if any(e.get("kind") == "message" or (e.get("kind") == "answer" and FREE_TEXT_MARK in str(e.get("text") or ""))
           for e in owner):
        mark(".owner-words", str(int(time.time())))
    if peers:
        mark(".peer", ", ".join(peers))
    spoke = [e for e in owner if e.get("kind") in ("message", "answer", "reaction")]
    if spoke:
        last = spoke[-1]
        mark(".owner-at", f"{int(time.time())} {last.get('via')} {last.get('thread') or ''}".rstrip())


def owner_at(role: str) -> Tuple[int, str, str]:
    """(epoch, via, thread) of the owner's latest chat word handed to the role; (0, "", "") — none."""
    try:
        at, via, *thread = (paths.marks_dir() / f"{valid_name(role)}.owner-at").read_text().split()
        return int(at), via, (thread[0] if thread else "")
    except (FileNotFoundError, ValueError):
        return 0, "", ""


class AskPlace(NamedTuple):
    """Where a role asks the owner (``ask_place``)."""
    place: str            # "terminal" | "chat"
    sits: bool            # the owner sits in the session
    via: str              # chat: the connection the question goes through ("" — none reaches the owner for this role)
    thread: str           # chat: the thread of the owner's latest chat word ("" — the DM)
    typed_at: int         # the owner's latest typing into the session, 0 — none found
    chat_at: int          # the owner's latest chat word handed to the role, 0 — none
    bot: Optional[dict]   # the connection where the role has its bot, None — a role without a bot


def ask_window_s() -> float:
    """How long after their last typing the owner counts as sitting in the session; a value that is not a positive finite
    number reads as the default."""
    try:
        v = float(os.environ.get("AIMOST_ASK_TERMINAL_S") or 600)
    except ValueError:
        return 600.0
    return v if 0 < v < float("inf") else 600.0


def ask_place(role: str, transcript: str = "", harness: str = "claude") -> AskPlace:
    """Where the ask guard sends the role's question to the owner (authority spec). The owner *sits* in the session while
    less than AIMOST_ASK_TERMINAL_S (600 s) has passed since they last typed into it, in whatever turn; a running turn does
    not extend it. The terminal: a role without a bot, or labelled ``cli`` — where the owner sits; ``auto`` with a bot —
    where they sit and typed after their latest chat word; ``chat`` with a bot — never. Reads files only."""
    from . import connections, mirror, turn_origin
    # a typing more than a minute ahead was written before the clock stepped back: when it was is not known
    now = time.time()
    typed = turn_origin.last_typed(transcript, harness, until=now + 60) if transcript else 0
    sits = bool(typed) and now - typed < ask_window_s()
    at, via, thread = owner_at(role)
    conn, label = connections.bot_connection(role), mode_value(role)[0]
    if sits and (not conn or label == "cli" or (label == "auto" and typed > at)):
        return AskPlace("terminal", sits, "", "", typed, at, conn)
    if not conn:
        c = connections.connections().get(mirror.via_name() or "")
        return AskPlace("chat", sits, c["NAME"] if c and connections.relay(c, role) else "", "", typed, at, None)
    word = connections.connections().get(via)
    if label == "chat" or not word or not (connections.bot(word, role) and connections.admitted(word, role)):
        via, thread = conn["NAME"], ""     # the word came where the role has no bot: its thread is out of reach
    return AskPlace("chat", sits, via, thread, typed, at, conn)


# ── formatting ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def handles() -> Dict[str, str]:
    """role → its bot's username, from the link daemon's state (a role named ``hash`` may post as ``@me-hash``)."""
    out: Dict[str, str] = {}
    for p in sorted(glob.glob(str(paths.link_state_dir() / "*.handles.json"))):
        try:
            out.update(json.loads(Path(p).read_text()))
        except (OSError, ValueError):
            pass
    return out


def format_event(i: int, e: Event, role: str, known: Dict[str, str], max_len: int = DEFAULT_EVENT_MAX) -> str:
    t = e.get("text")
    if t is None:
        t = e.get("answer")
    if t is None:
        t = json.dumps(e, ensure_ascii=False, separators=(",", ":"))
    t = str(t)
    sender = str(e.get("from") or "")
    s = f"· #{i} {str(e.get('at') or '')[11:16]} {sender or '?'}"
    h = known.get(sender) if sender else None
    if h and h != sender:
        s += f" (@{h})"
    s += f" [{e.get('kind') or 'message'}]"
    if e.get("role"):
        s += f" ({e['role']})"
    for k, label in (("via", "via"), ("channel", "channel"), ("thread", "thread")):
        if e.get(k):
            s += f" {label}={e[k]}"
    if e.get("q"):
        s += f" {e['q']}" + (f" part {e['part']}" if e.get("part") else "")
    if len(t) > max_len:
        t = f"{t[:max_len]} … (+{len(t) - max_len} chars; full: aimost inbox show {role} {i})"
    return f"{s}: {t}"


# ── session mode ───────────────────────────────────────────────────────────────────────────────────────────────────────
def _has_bot_default(role: str) -> bool:
    try:
        from . import connections  # ported later; until then nobody has a bot
    except ImportError:
        return False
    return connections.has_bot(role)


def _registry_names(role: str) -> Tuple[bool, str]:
    """(role is named in the wake registry, why the registry could not say). Needs only the name: a registry that does
    not load keeps the names a line scan recovers; when none recovers the role is unlisted and the reason names the
    file — the owner must be able to see why the role is cut off."""
    from . import wake_registry   # late: that module imports NAME_RE from here
    p = paths.wake_list()
    r = wake_registry.load(p)
    if r.shape == "absent":
        return False, ""
    if not r.error:
        return role in r.entries or role in r.unknown_field_entries, ""
    if role in wake_registry.recover_names(p):
        return True, ""
    return False, f"wake registry {p} does not load ({r.error}) - nothing is woken from it"


def _bot_file_exists(role: str) -> bool:
    """A token file of the role in any connection — the cheap, local part of "has its own bot"."""
    try:
        return any((d / role).is_file() for d in (paths.config_dir() / "bots").iterdir() if d.is_dir())
    except OSError:
        return False


MODES = ("auto", "chat", "cli")
GLOBAL_MODES = ("off", "cli", "auto", "chat")
GLOBAL_MODE_FILE = ".global-mode"   # no role mode file ends with "-mode", so this name cannot collide with one


def global_mode_value(directory: Optional[Path] = None) -> Tuple[str, Optional[int]]:
    """(value, epoch it was set): what the global mode file holds — ``off`` (no global mode is set), ``auto``, ``chat``
    or ``cli``. A missing, empty, unreadable or unknown file is ``off`` (epoch None): no global mode is set and every
    role keeps its own mode."""
    d = Path(directory) if directory else paths.inbox_dir()
    try:
        m, *rest = (d / GLOBAL_MODE_FILE).read_text().split()
    except (OSError, ValueError):
        return "off", None
    if m not in MODES:
        return "off", None
    return m, (int(rest[0]) if rest and rest[0].isdigit() else None)


def set_global_mode(value: str, directory: Optional[Path] = None) -> None:
    """Write the global mode: ``off`` — no global mode is set (the file is removed); ``auto`` — every role keeps its
    own mode, written with the time; ``chat`` or ``cli`` — every session's effective mode is that value (a live
    background session stays in chat under ``cli``). No role's mode file is touched, so ``off`` and ``auto`` return
    every role to its own mode."""
    if value not in GLOBAL_MODES:
        raise InboxError("mode is off|cli|auto|chat")
    d = paths.private_dir(Path(directory) if directory else paths.inbox_dir())
    if value == "off":
        try:
            (d / GLOBAL_MODE_FILE).unlink()
        except FileNotFoundError:
            pass
        except OSError as e:
            raise InboxError("cannot remove %s: %s" % (GLOBAL_MODE_FILE, e.strerror or e))
        return
    tmp = d / (GLOBAL_MODE_FILE + ".tmp")
    tmp.write_text(f"{value} {int(time.time())}\n")
    paths.replace(tmp, d / GLOBAL_MODE_FILE)


def _global_source(at: Optional[int]) -> str:
    return "global" + (" since " + datetime.fromtimestamp(at).strftime("%d.%m %H:%M") if at else "")


def global_mode_line(directory: Optional[Path] = None) -> str:
    """The line ``aimost inbox global-mode`` prints: the value first; off means no global mode is set; auto, chat and
    cli name when they were set and what the value does to every role."""
    g, at = global_mode_value(directory)
    if g == "off":
        return "off (no global mode — each role uses its own mode)"
    if g == "auto":
        since = datetime.fromtimestamp(at).strftime("%d.%m %H:%M") if at else ""
        return f"auto (since {since}; each role uses its own mode)" if since else "auto (each role uses its own mode)"
    since = datetime.fromtimestamp(at).strftime("%d.%m %H:%M") if at else ""
    what = "every session in chat" if g == "chat" else "every session in cli, live background sessions in chat"
    return f"{g} (since {since}; {what})" if since else f"{g} ({what})"


def mode_value(role: str, directory: Optional[Path] = None) -> Tuple[str, Optional[int]]:
    """(value, epoch it was set): what the role's mode file holds — ``auto``, ``chat`` or ``cli``. A missing, empty or
    unreadable file is ``auto`` (epoch None): auto is the default, written or not."""
    d = Path(directory) if directory else paths.inbox_dir()
    try:
        m, *rest = (d / f"{valid_name(role)}.mode").read_text().split()
    except (OSError, ValueError):
        return "auto", None
    if m not in MODES:
        return "auto", None
    return m, (int(rest[0]) if rest and rest[0].isdigit() else None)


def mode_of(role: str, directory: Optional[Path] = None,
            has_bot: Callable[[str], bool] = _has_bot_default, read_only: bool = False,
            background: bool = False) -> Tuple[str, str]:
    """(effective mode, source). chat — the inbox wakes the session and delivers mid-turn; cli — the session is cut off:
    no waking, events wait for /inbox. A global mode ``chat`` or ``cli`` wins over everything (source ``global …``),
    save that a session live in the background stays in chat under a global ``cli`` (source ``background``). ``chat``
    and ``cli`` written in the role's mode file win over derivation (source ``label …``). ``auto`` (also no global
    mode — ``off`` or a missing file) derives: ``background`` — the caller's fact that the session is live in the
    background (its hook's environment, the adapter's session rows) — then the wake list, then an own bot, else cli.
    Nothing is written for the fact: it is the caller's to give on every read. The effective mode never decides where
    a question goes.
    ``read_only`` (``aimost trace``): writes nothing — no bot cache, no directory — and asks no chat server and no
    transcript: the bot cache whatever its age, else the role's token file."""
    d = Path(directory) if directory else paths.inbox_dir()
    g, gat = global_mode_value(d)
    if g in ("chat", "cli"):
        if g == "cli" and background:
            return "chat", "background"
        return g, _global_source(gat)
    value, at = mode_value(role, d)
    if value in ("chat", "cli"):
        return value, "label" + (" since " + datetime.fromtimestamp(at).strftime("%d.%m %H:%M") if at else "")
    if background:
        return "chat", "background"
    listed, broken = _registry_names(role)
    if listed:
        return "chat", "wake list"
    cache = d / ".modes" / role
    if read_only:
        try:
            bot = cache.read_text() == "bot"
        except OSError:
            bot = _bot_file_exists(role)
        return ("chat", "own bot") if bot else ("cli", f"default; {broken}" if broken else "default")
    try:
        fresh = time.time() - cache.stat().st_mtime < BOT_CACHE_S
    except FileNotFoundError:
        fresh = False
    if fresh:
        bot = cache.read_text() == "bot"
    else:
        try:
            bot = bool(has_bot(role))
        except Exception:
            bot = False
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text("bot" if bot else "nobot")
    if bot:
        return "chat", "own bot"
    return "cli", f"default; {broken}" if broken else "default"


def mode_line(role: str, directory: Optional[Path] = None, has_bot: Callable[[str], bool] = _has_bot_default,
              background: bool = False) -> str:
    """The line ``aimost inbox mode <role>`` prints: the value first; for ``auto`` an arrow and the effective mode with
    its source; for ``chat`` and ``cli`` when it was set and where questions go. While the global mode is ``chat`` or
    ``cli`` the line shows the global value and the role's own value beside it."""
    g, gat = global_mode_value(directory)
    value, at = mode_value(role, directory)
    if g in ("chat", "cli"):
        since = datetime.fromtimestamp(gat).strftime("%d.%m %H:%M") if gat else ""
        gs = f"global since {since}" if since else "global"
        m, src = mode_of(role, directory, has_bot=has_bot, background=background)
        if m != g:
            return f"{g} ({gs}) → {m} ({src}; own {value})"
        return f"{g} ({gs}; own {value})"
    if value != "auto":
        since = datetime.fromtimestamp(at).strftime("%d.%m %H:%M") if at else ""
        where = "questions in the terminal while the owner sits there, else in chat; woken when idle by a session's " \
                "message, a reminder, an answer or the owner's words beside an open question" if value == "cli" else "questions in chat"
        return f"{value} (since {since}; {where})" if since else f"{value} ({where})"
    m, src = mode_of(role, directory, has_bot=has_bot, background=background)
    if m == "cli":
        return f"auto \u2192 cli ({src})"
    at_, _via, thread = owner_at(role)
    last = (f"; owner's latest chat word {time.strftime('%d.%m %H:%M', time.localtime(at_))} "
            f"{('thread ' + thread) if thread else 'DM'}") if at_ else ""
    return (f"auto \u2192 chat ({src}; questions where the owner spoke last \u2014 the terminal while the "
            f"owner sits there, else chat{last})")


def set_mode(role: str, value: str, if_unset: bool = False, directory: Optional[Path] = None) -> None:
    if value not in MODES:
        raise InboxError("mode is cli|chat|auto")
    d = paths.private_dir(Path(directory) if directory else paths.inbox_dir())
    f = d / f"{valid_name(role)}.mode"
    if if_unset and f.exists():
        return
    tmp = d / f"{role}.mode.tmp"
    tmp.write_text(f"{value} {int(time.time())}\n")
    paths.replace(tmp, f)


# ── session name ───────────────────────────────────────────────────────────────────────────────────────────────────────
def session_name(session_id: str = "") -> Optional[str]:
    """The role name: ``AIMOST_ROLE`` if set at launch (Codex has no /rename), else the last custom title of the
    Claude Code session's transcript (read by ``claude_store``, incrementally), else — in the shell of an ``mcode``
    session — the role of the directory (``adapters.mcode.role_by_cwd``)."""
    if os.environ.get("AIMOST_ROLE"):
        return os.environ["AIMOST_ROLE"]
    sid = session_id or os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    title = claude_store.title(sid)
    if title or sid:
        return title
    from .adapters import mcode
    return mcode.role_by_cwd()


def _default_listeners() -> None:
    from . import activity  # a person's message read from the chat starts a chat turn ("typing…", progress, status)
    ACK_LISTENERS.append(activity.on_ack)
    from . import receipts  # 👀 on the posts the session has read
    ACK_LISTENERS.append(receipts.on_ack)


_default_listeners()
