"""Working hours of a role (bot-hours spec): a schedule in the connection, exceptions on disk, one answer "open now?".

    HOURS=mon-fri 10-19                    the default for every role
    HOURS=mon-fri 10-19;review:*,deployer:sat,sun 11-18   per role; a line without `role:` is the default

A window is `<days> <from>-<to>`: days `mon`…`sun`, a range `mon-fri`, a list `sat+sun`; hours `10` or `10:30`; a window
may cross midnight (`22-02` — open from 22:00 on its day until 02:00 on the next); `*` — always open. Windows are
comma-separated. Local time of this machine. A schedule that cannot be parsed is ignored whole (fail open — a typo must
not silence a role), the reason comes back to the caller for the log.

An exception (`aimost hours <role> off …`, `/agent hours`) is `<state>/hours/<role>.json` = `{"until": <ms>, "by": …}`:
while it is in force the role is open regardless of the schedule.
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import paths

DAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
WEEK = 7 * 86400


def parse_spec(spec: str) -> Tuple[Dict[Optional[str], Optional[List]], List[str]]:
    """`HOURS` value -> ({role: windows or None for always, None for the default}, [errors]). A role key of None is the
    default line. windows: a list of (frozenset_of_day_indexes, from_min, to_min)."""
    out: Dict[Optional[str], Optional[List]] = {}
    errs: List[str] = []
    for part in (spec or "").split(";"):
        part = part.strip()
        if not part:
            continue
        role, _, sched = part.partition(":")
        if not _ or not sched.strip() or role.strip().lower() in ("*", ""):
            role, sched = None, part
        else:
            role = role.strip().lower()
        if role in out:
            errs.append(f"{part[:60]}: repeated")
            continue
        try:
            out[role] = parse_schedule(sched)
        except ValueError as e:
            errs.append(f"{part[:60]}: {e}")
    return out, errs


def parse_schedule(sched: str) -> Optional[List]:
    """One schedule string -> windows, or None for `*` (always open)."""
    sched = (sched or "").strip()
    if sched == "*":
        return None
    if not sched:
        raise ValueError("empty")
    windows = []
    for w in sched.split(","):
        w = w.strip()
        if not w:
            raise ValueError("empty window")
        days_s, _, span = w.partition(" ")
        days = _days(days_s)
        frm, dash, to = span.partition("-")
        if not dash:
            raise ValueError(f"window {w[:40]!r} — expected '<days> <from>-<to>'")
        f, t = _hm(frm), _hm(to)
        if f == t:
            raise ValueError(f"window {w[:40]!r}: from equals to")
        windows.append((days, f, t))
    return windows


def _days(s: str) -> frozenset:
    s = s.strip().lower()
    if not s:
        raise ValueError("window without days")
    if "-" in s:
        a, _, b = s.partition("-")
        ia, ib = DAYS.index(a), DAYS.index(b)
        if ia > ib:
            raise ValueError(f"day range {s!r} crosses the week")
        return frozenset(range(ia, ib + 1))
    out = set()
    for d in s.split("+"):
        if d not in DAYS:
            raise ValueError(f"day {d!r}")
        out.add(DAYS.index(d))
    return frozenset(out)


def _hm(s: str) -> int:
    s = (s or "").strip()
    h, _, m = s.partition(":")
    if not h.isdigit() or (m and not m.isdigit()):
        raise ValueError(f"time {s!r}")
    hh, mm = int(h), int(m or 0)
    if hh > 23 or mm > 59:
        raise ValueError(f"time {s!r}")
    return hh * 60 + mm


def for_role(spec: str, role: str) -> Tuple[Optional[List], List[str]]:
    """The windows for a role (None — always open) and the parse errors of the whole key."""
    parsed, errs = parse_spec(spec)
    if role and role.lower() in parsed:
        return parsed[role.lower()], errs
    # no default line (key absent, or every line failed to parse) -> None: the key is ignored, the role is always open
    return parsed.get(None), errs


def open_at(windows: Optional[List], when: Optional[datetime] = None) -> bool:
    if windows is None:
        return True
    when = when or datetime.now()
    dow, mins = when.weekday(), when.hour * 60 + when.minute
    yest = (dow - 1) % 7
    return any((dow in days and frm <= mins < to) or (to <= frm and ((dow in days and mins >= frm) or
                                                                    (yest in days and mins < to)))
               for days, frm, to in windows)


def next_open(windows: Optional[List], when: Optional[datetime] = None) -> Optional[int]:
    """Epoch ms when the schedule opens next, None if it is open now or always."""
    if windows is None or open_at(windows, when):
        return None
    w = when or datetime.now()
    t = int(w.timestamp()) + 60
    for _ in range(WEEK // 60 + 2):
        if open_at(windows, datetime.fromtimestamp(t)):
            return t * 1000
        t += 60
    return None


def tz_minutes(when: Optional[float] = None) -> int:
    """Owner's UTC offset in minutes (what the edge needs to render `next_open` as a wall-clock time)."""
    ts = time.time() if when is None else when
    return int(datetime.fromtimestamp(ts).astimezone().utcoffset().total_seconds() // 60)


def fmt_when(ms: int, now: Optional[float] = None) -> str:
    """A wall-clock time for statuses and replies: `14:05` for today and tomorrow, `Mon 10:00` later. Both `ms` and
    `now` in the owner's clock — the edge shifts its own time by the heartbeat's `tz` first."""
    d = datetime.fromtimestamp(ms / 1000)
    base = datetime.fromtimestamp(now if now is not None else time.time())
    hhmm = d.strftime("%H:%M")
    return hhmm if (d.date() - base.date()).days <= 1 else DAYS[d.weekday()].capitalize() + " " + hhmm


# ── exceptions ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def parse_term(args: List[str], now: Optional[datetime] = None) -> Optional[int]:
    """`off` / `off 6h` / `off 90m` / `off until 09:00` -> until-ms. None — cannot parse."""
    n = now or datetime.now()
    if not args:
        return int(n.replace(hour=23, minute=59, second=0).timestamp() * 1000)
    if args[0] == "until" and len(args) == 2:
        try:
            hh, _, mm = args[1].partition(":")
            t = _hm(args[1])
        except ValueError:
            return None
        cand = n.replace(hour=t // 60, minute=t % 60, second=0, microsecond=0)
        if cand <= n:
            cand += timedelta(days=1)
        return int(cand.timestamp() * 1000)
    import re
    m = re.fullmatch(r"([0-9]{1,4})(h|m)", args[0])
    if m:
        k = int(m.group(1)) * (3600 if m.group(2) == "h" else 60)
        return int((n + timedelta(seconds=k)).timestamp() * 1000)
    return None


def exception_file(state_dir: Path, role: str) -> Path:
    return state_dir / "hours" / f"{role}.json"


def exception_until(state_dir: Path, role: str, now_ms: Optional[int] = None) -> Optional[int]:
    """Until-ms of a live exception (an expired file is removed), None — none."""
    p = exception_file(state_dir, role)
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        until = int(d["until"])
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if until <= (now_ms if now_ms is not None else int(time.time() * 1000)):
        try:
            p.unlink()
        except OSError:
            pass
        return None
    return until


def set_exception(state_dir: Path, role: str, until_ms: int, by: str) -> None:
    p = exception_file(state_dir, role)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps({"until": int(until_ms), "by": by}))
    paths.replace(tmp, p)
    p.chmod(0o600)


def clear_exception(state_dir: Path, role: str) -> bool:
    try:
        exception_file(state_dir, role).unlink()
        return True
    except OSError:
        return False


def is_open(conn_hours: str, role: str, state_dir: Path, now: Optional[datetime] = None) -> Tuple[bool, Optional[int], List[str]]:
    """(open now, next_open ms or None, schedule errors). An exception opens the role regardless."""
    windows, errs = for_role(conn_hours or "", role)
    until = exception_until(state_dir, role)
    if until is not None:
        return True, None, errs
    return open_at(windows, now), next_open(windows, now), errs


def status_line(conn_hours: str, role: str, state_dir: Path) -> str:
    """One line of `aimost hours` / `/agent hours`: what governs the role right now."""
    until = exception_until(state_dir, role)
    if until is not None:
        return f"{role}: no schedule until {fmt_when(until)}"
    open_, nxt, _errs = is_open(conn_hours or "", role, state_dir)
    if open_:
        return f"{role}: open now"
    return f"{role}: closed until {fmt_when(nxt)}" if nxt else f"{role}: closed"
