"""The story of a message and the view of a role, from the decision log and the inbox files — read only (status spec).

Shared by ``aimost trace`` and the viewer, so that the two never disagree. Nothing here writes, and nothing constructs
``inbox.Inbox`` (its constructor creates the directory): the present state of a role is read from its files. No message
body is shown — only the recorded preview, redacted again at display time.
"""

from __future__ import annotations

import glob
import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import inbox, paths, trace

ID_RE = re.compile(r"^[a-z0-9]{20,32}$")
FRESH_S = 10                      # an event younger than this has not met a dispatcher pass yet
RANK = {"routed": 0, "not-routed": 0, "excluded-role": 0, "held": 1, "event-written": 2, "reminder-fired": 2, "released": 3, "peer-deferred": 4,
        "wake-skipped": 5, "wake-sent": 5, "wake-verdict": 6, "reminder-unread": 6, "read": 7}

SKIP_WORDS = {
    "busy": "the session is busy in a turn, the dispatcher waits for it",
    "waiting": "the session waits at a permission prompt",
    "served": "a service reads this inbox, no wake is needed",
    "relaunch-off": "the session is gone and relaunching is off",
    "relaunch-warn": "the session is gone, a relaunch is held back and the owner was told",
    "cli-no-live": "the session is in cli mode and closed; a peer's message, an answer or words beside an open question wait for /inbox, nothing is launched",
    "nobody": "no session is behind the name, the owner was told",
    "adapter-error": "the adapter for this session failed",
    "silent": "the liveness query did not answer",
    "ambiguous": "two live sessions carry the name, none is woken and the owner was told which is which",
    "unknown-fields": "the wake registry has an entry with fields this bridge cannot read",
    "terminal-question": "the session sits in an open terminal question dialog; nothing is typed into it",
}


class Ambiguous(Exception):
    pass


# ── time ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def parse_since(text: str, now: Optional[float] = None) -> float:
    """``<N>m`` ``<N>h`` ``<N>d`` (back from now), ``HH:MM`` (today), ``YYYY-MM-DD`` — epoch seconds. ValueError otherwise."""
    now = time.time() if now is None else now
    m = re.fullmatch(r"(\d+)([mhd])", text or "")
    if m:
        return now - int(m.group(1)) * {"m": 60, "h": 3600, "d": 86400}[m.group(2)]
    if re.fullmatch(r"\d\d:\d\d", text or ""):
        d = datetime.fromtimestamp(now)
        return d.replace(hour=int(text[:2]), minute=int(text[3:]), second=0, microsecond=0).timestamp()
    if re.fullmatch(r"\d{4}-\d\d-\d\d", text or ""):
        return datetime.strptime(text, "%Y-%m-%d").timestamp()
    raise ValueError(f"bad --since {text!r}: use 90m, 6h, 2d, HH:MM or YYYY-MM-DD")


def _ts(r: dict) -> float:
    return trace.parse_at(r.get("at")) or 0.0


def _clock(t: Optional[float], now: Optional[float] = None, seconds: bool = False) -> str:
    if not t:
        return "?"
    d, today = datetime.fromtimestamp(t), datetime.fromtimestamp(now if now is not None else time.time())
    fmt = ("%H:%M:%S" if seconds else "%H:%M") if d.date() == today.date() else ("%d.%m %H:%M:%S" if seconds else "%d.%m %H:%M")
    return d.strftime(fmt)


# ── display: every value is redacted again ─────────────────────────────────────────────────────────────────────────────
def clean(v):
    if isinstance(v, str):
        return trace.redact(v)
    if isinstance(v, dict):
        return {k: clean(x) for k, x in v.items()}
    if isinstance(v, list):
        return [clean(x) for x in v]
    return v


def _t(v: object) -> str:
    return trace.redact(str(v))


# ── the inbox files, read directly ─────────────────────────────────────────────────────────────────────────────────────
def _inbox_file(role: str, suffix: str) -> Path:
    return paths.inbox_dir() / f"{role}{suffix}"


def inbox_roles() -> List[str]:
    return sorted(Path(p).name[:-6] for p in glob.glob(str(paths.inbox_dir() / "*.jsonl")))


def has_inbox(role: str) -> bool:
    return inbox.NAME_RE.match(role or "") is not None and _inbox_file(role, ".jsonl").is_file()


def _lines(role: str) -> List[str]:
    try:
        with open(_inbox_file(role, ".jsonl"), encoding="utf-8", errors="replace") as f:
            return f.read().splitlines()
    except OSError:
        return []


def _cursor(role: str) -> int:
    try:
        return int(_inbox_file(role, ".cursor").read_text().strip() or 0)
    except (OSError, ValueError):
        return 0


def _event(line: str) -> dict:
    try:
        e = json.loads(line)
        return e if isinstance(e, dict) else {}
    except ValueError:
        return {}


def events_of(ident: str) -> List[Tuple[str, int, dict]]:
    """(role, line, event) of every inbox event whose post or thread is ``ident``. Only metadata is used by the caller."""
    out = []
    for role in inbox_roles():
        for n, line in enumerate(_lines(role), 1):
            if ident in line:
                e = _event(line)
                if e.get("post") == ident or e.get("thread") == ident:
                    out.append((role, n, e))
    return out


def present(role: str, recs: List[dict]) -> Dict[str, object]:
    """The role's state now: from its files, and the newest ``wake-sent`` of the log (else the dispatcher's ``.woke``)."""
    lines, cur = _lines(role), _cursor(role)
    last_at = _ts(_event(lines[-1])) if lines else 0.0
    last_at = last_at or None  # type: ignore[assignment]
    try:
        mode, source = inbox.mode_of(role, directory=paths.inbox_dir(), read_only=True)
    except Exception:
        mode, source = "?", "unknown"
    wake = max((_ts(r) for r in recs if r.get("code") == "wake-sent" and r.get("role") == role), default=0.0)
    if not wake:
        try:
            parts = _inbox_file(role, ".woke").read_text().split()
            wake = float(parts[1]) if len(parts) > 1 else 0.0
        except (OSError, ValueError):
            wake = 0.0
    return {"role": role, "total": len(lines), "cursor": cur, "unread": max(0, len(lines) - cur), "last_event": last_at,
            "mode": mode, "source": source, "last_wake": wake or None}


def state_line(s: dict, now: float) -> str:
    return (f"{s['role']}  mode {s['mode']} ({s['source']})  unread {s['unread']}  last event "
            f"{_clock(s['last_event'], now) if s['last_event'] else 'none'}  last wake "
            f"{_clock(s['last_wake'], now) if s['last_wake'] else 'none'}")


# ── rows ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _short(pid: object) -> str:
    return str(pid)[:6] + "…"


def _range(r: dict) -> str:
    ls = r.get("lines")
    if isinstance(ls, list) and len(ls) == 2:
        return f"{ls[0]}" if ls[0] == ls[1] else f"{ls[0]}-{ls[1]}"
    return ""


def detail(r: dict) -> str:
    code, d = r.get("code"), (r.get("data") if isinstance(r.get("data"), dict) else {})
    if code == "routed":
        return str(d.get("rule") or "") + (f" -> {d['to']}" if d.get("to") else "")
    if code == "not-routed":
        return f"{d.get('rule') or ''}" + (f": {r['why']}" if r.get("why") else "")
    if code == "event-written":
        return f"line {r.get('line')}" + (" (held)" if d.get("held") else "")
    if code == "released":
        return f"lines {_range(r)}"
    if code == "read":
        return f"lines {_range(r)}, by {d.get('reader') or '?'}"
    if code == "wake-sent":
        return f"{d.get('kind') or ''} {d.get('adapter') or ''} {d.get('result') or ''}, lines {_range(r)}".replace("  ", " ")
    if code == "wake-skipped":
        extra = f": {d['source']}" if d.get("source") else ""
        return f"{d.get('reason') or ''}{extra}, lines {_range(r)}"
    if code == "wake-verdict":
        return f"{d.get('result') or ''} after {d.get('seconds')} s" if d.get("seconds") is not None else str(d.get("result") or "")
    if code == "peer-deferred":
        return f"lines {_range(r)}: {r.get('why') or ''}"
    if code == "reminder-fired":
        late = d.get("late_min") or 0
        return f"reminder {d.get('id') or '?'}, line {r.get('line')}" + (f", {late} min late" if late else "")
    if code == "reminder-unread":
        return f"reminder {d.get('id') or '?'}, line {r.get('line')}: unread, the owner was told"
    return str(r.get("why") or "")


def row(r: dict, now: float, with_role: bool, with_post: bool) -> str:
    bits = [_clock(_ts(r), now, seconds=True), str(r.get("src") or "").ljust(8), str(r.get("code") or "").ljust(13)]
    if with_role:
        bits.append(str(r.get("role") or "").ljust(8))
    if with_post and r.get("post"):
        bits.append(f"post {_short(r['post'])}")
        if r.get("from"):
            bits.append(f"from {r['from']}")
    bits.append(detail(r))
    return _t("  ".join(b for b in bits if b is not None).rstrip())


# ── the closing sentence ───────────────────────────────────────────────────────────────────────────────────────────────
def _source_words(source: str) -> str:
    if source.startswith("default"):
        rest = source[len("default"):].lstrip("; ")
        return "default: no wake-list line, no own bot" + (f"; {rest}" if rest else "")
    return source


def _covers(r: dict, line: int) -> bool:
    ls = r.get("lines")
    return isinstance(ls, list) and len(ls) == 2 and ls[0] <= line <= ls[1]


def closing(role: str, line: Optional[int], at: float, recs: List[dict], cursor: int, now: float,
            mode_now: Tuple[str, str], not_routed: Optional[dict] = None, held: bool = False) -> str:
    """One sentence for one role and one inbox event, from the newest fact (design D9). ``recs`` — the role's records."""
    if line is None:
        nr = not_routed
        if nr:
            d = nr.get("data") if isinstance(nr.get("data"), dict) else {}
            return f"not delivered: {d.get('rule') or 'no reason recorded'}" + (f" - {nr['why']}" if nr.get("why") else "")
        return "no decision recorded for this role"
    reads = [r for r in recs if r.get("code") == "read" and r.get("role") == role and _covers(r, line) and _ts(r) >= at - 1]
    if reads:
        r = reads[-1]
        by = (r.get("data") or {}).get("reader") if isinstance(r.get("data"), dict) else None
        return f"delivered and read at {_clock(_ts(r), now)}" + (f" by {by}" if by else "")
    if cursor >= line:
        return "read (from the cursor)" if any(r.get("code") == "event-written" for r in recs) \
            else "read (the cursor is past it, no record)"
    released = any(r.get("code") == "released" and r.get("role") == role and _covers(r, line) for r in recs)
    if held and not released:
        return "held until the hours open"
    marks = [r for r in recs if r.get("code") in ("wake-skipped", "wake-sent") and r.get("role") == role
             and _ts(r) >= at - 1 and (r.get("lines") is None or _covers(r, line))]
    if marks:
        m = max(marks, key=lambda r: (_ts(r), RANK[r["code"]]))
        d = m.get("data") if isinstance(m.get("data"), dict) else {}
        if m["code"] == "wake-skipped":
            reason = str(d.get("reason") or "")
            if reason == "mode-cli":
                src = _source_words(str(d.get("source") or mode_now[1]))
                return (f"not woken: {role}'s mode is cli ({src}) - the inbox does not wake it, events wait for /inbox. "
                        f"Change it: aimost inbox mode {role} chat")
            return f"not woken: {SKIP_WORDS.get(reason, reason or 'no reason recorded')}"
        verdicts = [v for v in recs if v.get("code") == "wake-verdict" and v.get("role") == role and _ts(v) >= _ts(m)]
        nxt = [x for x in recs if x.get("code") == "wake-sent" and x.get("role") == role and _ts(x) > _ts(m)]
        if nxt:
            verdicts = [v for v in verdicts if _ts(v) < _ts(nxt[0])]
        if verdicts and (verdicts[0].get("data") or {}).get("result") == "not-read":
            return f"woken at {_clock(_ts(m), now)}, not read"
        if verdicts and (verdicts[0].get("data") or {}).get("result") == "gone":
            return f"woken at {_clock(_ts(m), now)}, the session did not start, the owner was told"
        return f"woken at {_clock(_ts(m), now)}, waiting for the check"
    if now - at < FRESH_S:
        return "waiting for the next dispatcher pass"
    return "unread; the log has no wake or skip record for it (it may predate the log)"


# ── the story of an id ─────────────────────────────────────────────────────────────────────────────────────────────────
class Result:
    def __init__(self) -> None:
        self.lines: List[str] = []
        self.records: List[dict] = []
        self.found = False


def story(ident: str, recs: List[dict], now: Optional[float] = None, since: Optional[float] = None,
          limit: int = 200, conn: Optional[str] = None) -> Result:
    """The story of a post or thread id across every role it reached: header, one row per decision, the present state of
    each role, and one closing line per role."""
    now = time.time() if now is None else now
    out = Result()
    allrecs = [r for r in recs if conn is None or r.get("conn") in (None, conn)]
    mine = [r for r in allrecs if r.get("post") == ident or r.get("thread") == ident]
    if since is not None:
        mine = [r for r in mine if _ts(r) >= since]
    scanned = events_of(ident)
    if not mine and not scanned:
        return out
    out.found = True

    def key(r: dict) -> str:
        d = r.get("data") if isinstance(r.get("data"), dict) else {}
        return str(d.get("to") or r.get("role") or "")
    roles = sorted({key(r) for r in mine if r.get("code") != "not-routed" and key(r)}
                   | {r for r, _, _ in scanned} | {str(r.get("role")) for r in mine if r.get("code") == "not-routed"})
    related = list(mine)
    for role in roles:
        lines_of = {r.get("line") for r in mine if r.get("code") == "event-written" and r.get("role") == role}
        lines_of |= {n for rl, n, _ in scanned if rl == role}
        lines_of.discard(None)
        for r in allrecs:
            if r in mine or r.get("role") != role or r.get("code") not in (
                    "wake-sent", "wake-skipped", "wake-verdict", "read", "released", "peer-deferred"):
                continue
            if r["code"] == "wake-verdict" or r.get("lines") is None or any(_covers(r, n) for n in lines_of):
                related.append(r)
    # a verdict belongs to the wake before it: keep only those that follow a story wake of the same role
    kept = []
    for r in related:
        if r.get("code") == "wake-verdict":
            sent = [x for x in related if x.get("code") == "wake-sent" and x.get("role") == r.get("role")
                    and _ts(x) <= _ts(r)]
            if not sent:
                continue
            later = [x for x in allrecs if x.get("code") == "wake-sent" and x.get("role") == r.get("role")
                     and _ts(max(sent, key=_ts)) < _ts(x) <= _ts(r)]
            if later:
                continue
        kept.append(r)
    related = sorted(kept, key=lambda r: (_ts(r), RANK.get(str(r.get("code")), 9)))
    out.records = related
    # header
    first = next((r for r in related if r.get("post") and (r.get("channel") or r.get("from"))), None) or (mine[0] if mine else {})
    ev = scanned[0][2] if scanned else {}
    posts = {r.get("post") for r in mine if r.get("post")} | {e.get("post") for _, _, e in scanned if e.get("post")}
    kind = "thread" if len(posts) > 1 or (ident not in posts and posts) else "post"
    chan = first.get("channel") or ev.get("channel")
    who = first.get("from") or ev.get("from")
    sender = first.get("sender") or ev.get("role")
    head = f"{kind} {ident}"
    if kind == "post":
        head += f"  thread {first.get('thread') or ev.get('thread') or ident}"
    if chan:
        head += f"  in {'#' + str(chan) if chan != 'dm' else 'a direct message'}"
    if who:
        head += f"  from {who}" + (f" ({sender})" if sender else "")
    out.lines.append(_t(head))
    if kind == "post" and first.get("preview"):
        out.lines.append(_t(f'  "{first["preview"]}"'))
    rows = [row(r, now, with_role=True, with_post=(kind == "thread")) for r in related]
    if len(rows) > limit:
        rows = rows[-limit:]
    out.lines += rows
    # the present state and the closing line of each role
    nows, same, closings = [], [], []
    for role in roles:
        st = present(role, allrecs)
        mine_r = [r for r in related if key(r) == role or r.get("role") == role]
        evs = [r for r in mine if r.get("code") == "event-written" and r.get("role") == role]
        line = max((r["line"] for r in evs if isinstance(r.get("line"), int)), default=None)
        at = max((_ts(r) for r in evs), default=0.0)
        held = any(isinstance(r.get("data"), dict) and r["data"].get("held") for r in evs)
        for rl, n, e in scanned:
            if rl == role and (line is None or n > line):
                line, at = n, _ts(e)
                held = bool(e.get("held"))
        nr = next((r for r in reversed(related) if r.get("code") == "not-routed" and r.get("role") == role), None)
        routed = any(r.get("code") == "routed" and key(r) == role for r in related)
        n = st["unread"]
        if line is not None or routed:
            unread_line = f" (line {line})" if line is not None and st["cursor"] < line else ""
            nows.append(f"now: {role} has {n} unread event{'s' if n != 1 else ''}{unread_line}, mode {st['mode']} "
                        f"({_t(st['source'])}), last wake {_clock(st['last_wake'], now) if st['last_wake'] else 'none'}")
        sentence = closing(role, None if (nr and line is None) else line, at, mine_r, st["cursor"], now,
                           (st["mode"], st["source"]), not_routed=nr, held=held)
        if n and line is not None and st["cursor"] < line and (sentence.startswith("not woken") or sentence.startswith("woken at")):
            # not a record: the same decision still holds, and this is what the inbox says now
            same.append(_t(f"{_clock(now, now, seconds=True)}  {'dispatch'.ljust(8)}  {'(no change)'.ljust(13)}  "
                           f"{role.ljust(8)}  still unread: {n} event{'s' if n != 1 else ''}"))
        closings.append((role, sentence))
    out.lines += same + nows
    for role, sentence in closings:
        out.lines.append(_t(f"=> {role + ': ' if len(closings) > 1 else ''}{sentence}"))
    return out


# ── the view of a role ─────────────────────────────────────────────────────────────────────────────────────────────────
def role_view(role: str, recs: List[dict], since: float, now: Optional[float] = None, limit: int = 200,
              conn: Optional[str] = None) -> Result:
    now = time.time() if now is None else now
    out = Result()
    allrecs = [r for r in recs if conn is None or r.get("conn") in (None, conn)]
    mine = sorted(trace.select(allrecs, role=role, since=since), key=lambda r: (_ts(r), RANK.get(str(r.get("code")), 9)))
    exists = has_inbox(role)
    if not mine and not exists:
        return out
    out.found = True
    out.records = mine
    st = present(role, allrecs)
    out.lines.append(_t(state_line(st, now)))
    rows = [row(r, now, with_role=False, with_post=True) for r in mine]
    out.lines += rows[-limit:]
    evs = [r for r in mine if r.get("code") == "event-written" and r.get("role") == role and isinstance(r.get("line"), int)]
    if evs:
        newest = max(evs, key=lambda r: (r["line"], _ts(r)))
        held = bool(isinstance(newest.get("data"), dict) and newest["data"].get("held"))
        sentence = closing(role, newest["line"], _ts(newest), allrecs, st["cursor"], now, (st["mode"], st["source"]), held=held)
        if sentence.startswith("not woken"):
            sentence = sentence.replace("not woken:", f"not woken since {_clock(_ts(newest), now)}:", 1)
        out.lines.append(_t("=> " + sentence))
    return out


# ── which kind of argument ─────────────────────────────────────────────────────────────────────────────────────────────
def resolve(arg: str, recs: List[dict], forced: Optional[str] = None) -> str:
    """``role`` or ``id`` (design D9). Raises ``Ambiguous`` when the argument is both and nothing forces the choice, and
    ValueError when it is neither a role name nor an id."""
    if forced in ("role", "id"):
        return forced
    is_role = has_inbox(arg)
    is_id = any(r.get("post") == arg or r.get("thread") == arg for r in recs)
    if is_role and is_id:
        raise Ambiguous(f"{arg!r} is a role with an inbox and also an id in the log: say which with --as role|id")
    if is_id:
        return "id"
    if is_role:
        return "role"
    if ID_RE.match(arg or ""):
        return "id"
    if inbox.NAME_RE.match(arg or ""):
        return "role"
    raise ValueError(f"{arg!r} is neither a role name nor a post or thread id")
