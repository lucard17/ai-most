"""Reminders kept by the bridge (reminders spec): a time, a text and a role; when due, the dispatcher puts one ``reminder``
event into the role's inbox and wakes it as for a local session's message.

Storage, under ``<state>/reminders`` (mode 0700): ``<role>.json`` — ``{"items": [...], "fired": [...]}`` — written only
under ``<role>.lock`` (flock) by ``aimost remind`` and the chat commands; the dispatcher moves it on.

    an item   id, when (as given), cron (a five-field line) or none, next (epoch), text, setter, set_at, weight
              (``own`` | ``session`` | ``peer`` | ``owner``), peers (the colleague's names of a ``peer`` one), via, thread
    a firing  id, key, at (written), due, line, text — kept until the event is read or reported unread

The forms of the time, in the machine's local time: ``HH:MM`` (the next such time), ``YYYY-MM-DD HH:MM``, ``+<N>m`` /
``+<N>h``, or a five-field cron line (minute hour day-of-month month day-of-week; lists, ranges, steps; day of week 0-7,
0 and 7 are Sunday; when both day fields are restricted either may match).

Settings:
    AIMOST_REMIND_MAX      (50)  reminders per role
    AIMOST_REMIND_MIN_S    (300) a repeating reminder no more often than this
    AIMOST_REMIND_ALERT_S  (600) an event unread this long after it was written is reported to the owner, once per firing
    AIMOST_REMIND_RETRY_S  (60)  an unread report that did not go out is tried again after this
    AIMOST_REMIND_REPORTS_PER_PASS (5)  unread reports sent in one dispatcher pass; the rest wait for the next ones
    AIMOST_REMIND_HORIZON_S (10 years)  a moment further ahead is refused — a typo, not a plan
"""

from __future__ import annotations

from . import oslock
import json
import os
import re
import secrets
import time
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Iterator, List, Optional, Set, Tuple

from . import inbox, paths, trace

YEAR_S = 366 * 86400
FORMS = "HH:MM, YYYY-MM-DD HH:MM, +<N>m, +<N>h or a five-field cron line such as \"*/30 10-19 * * 1-5\""
WEIGHTS = ("own", "session", "peer", "owner")
_RANGES = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 7))


class RemindError(Exception):
    pass


def _env_i(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


def max_per_role() -> int:
    return _env_i("AIMOST_REMIND_MAX", 50)


def min_step_s() -> int:
    return _env_i("AIMOST_REMIND_MIN_S", 300)


def alert_s() -> int:
    return _env_i("AIMOST_REMIND_ALERT_S", 600)


def horizon_s() -> int:
    return _env_i("AIMOST_REMIND_HORIZON_S", 10 * YEAR_S)


def reports_per_pass() -> int:
    return _env_i("AIMOST_REMIND_REPORTS_PER_PASS", 5)


def retry_s() -> int:
    return _env_i("AIMOST_REMIND_RETRY_S", 60)


# ── the time ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _field(text: str, lo: int, hi: int) -> Tuple[Set[int], bool]:
    """(the values, whether the field is ``*``)."""
    out: Set[int] = set()
    for part in text.split(","):
        m = re.fullmatch(r"(\*|\d+(?:-\d+)?)(?:/(\d+))?", part)
        if not m:
            raise ValueError(part)
        rng, step = m.group(1), int(m.group(2) or 1)
        if rng == "*":
            a, b = lo, hi
        elif "-" in rng:
            a, b = (int(x) for x in rng.split("-"))
        else:
            a = int(rng)
            b = hi if m.group(2) else a
        if not (lo <= a <= b <= hi) or step < 1:
            raise ValueError(part)
        out.update(range(a, b + 1, step))
    return out, text == "*"


def cron(spec: str):
    """The five fields as sets (day of week 7 → 0) and whether each day field is ``*``; ValueError when unreadable."""
    words = spec.split()
    if len(words) != 5:
        raise ValueError(spec)
    (mi, _), (hr, _), (dom, dom_any), (mon, _), (dow, dow_any) = (_field(w, *r) for w, r in zip(words, _RANGES))
    return mi, hr, dom, mon, {d % 7 for d in dow}, dom_any, dow_any


def _day_ok(c, d: datetime) -> bool:
    _, _, dom, mon, dow, dom_any, dow_any = c
    if d.month not in mon:
        return False
    a, b = d.day in dom, (d.weekday() + 1) % 7 in dow
    return (a or b) if not (dom_any or dow_any) else (a and b)


def next_cron(spec: str, after: float) -> Optional[float]:
    """The first time of ``spec`` strictly after ``after`` (local time), None — none within eight years."""
    c = cron(spec)
    mi, hr = sorted(c[0]), sorted(c[1])
    d = datetime.fromtimestamp(after).replace(second=0, microsecond=0) + timedelta(minutes=1)
    for _ in range(366 * 8):
        if _day_ok(c, d):
            for h in hr:
                if h < d.hour:
                    continue
                for m in mi:
                    if h == d.hour and m < d.minute:
                        continue
                    t = d.replace(hour=h, minute=m).timestamp()
                    if t > after:          # the repeated hour of a clock set back: its first times are behind
                        return t
        d = (d + timedelta(days=1)).replace(hour=0, minute=0)
    return None


def _min_step(spec: str) -> int:
    """The shortest gap in seconds between two times of ``spec`` (within a day, and over midnight)."""
    c = cron(spec)
    day = sorted(h * 60 + m for h in c[1] for m in c[0])
    gaps = [b - a for a, b in zip(day, day[1:])] + [day[0] + 1440 - day[-1]]
    return min(gaps) * 60


def parse(when: str, now: Optional[float] = None) -> Tuple[float, Optional[str]]:
    """(the next time, the cron line or None) of ``when``; RemindError with the reason otherwise."""
    now = time.time() if now is None else now
    w = " ".join((when or "").split())
    m = re.fullmatch(r"\+(\d+)([mh])", w)
    if m and int(m.group(1)) > 0:
        return _near(now + int(m.group(1)) * (60 if m.group(2) == "m" else 3600), now), None
    m = re.fullmatch(r"(\d{1,2}):(\d\d)", w)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        d = datetime.fromtimestamp(now).replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
        t = d.timestamp()
        return (t if t > now else (d + timedelta(days=1)).timestamp()), None
    if re.fullmatch(r"\d{4}-\d\d-\d\d \d{1,2}:\d\d", w):
        try:
            d = datetime.strptime(w, "%Y-%m-%d %H:%M")
        except ValueError:
            raise RemindError(f"cannot read the time {when!r}: use {FORMS}")
        try:
            t = d.timestamp()
        except (OSError, OverflowError):   # Windows converts a local time only between 1970 and 3000
            t = float("inf") if d > datetime.fromtimestamp(now) else 0.0
        if t <= now:
            raise RemindError(f"{w} is in the past")
        return _near(t, now), None
    try:
        nxt = next_cron(w, now)
        step = _min_step(w)
    except ValueError:
        raise RemindError(f"cannot read the time {when!r}: use {FORMS}")
    if step < min_step_s():
        raise RemindError(f"{w!r} repeats every {step // 60 or 1} min: more often than every {min_step_s()} s "
                          "(AIMOST_REMIND_MIN_S)")
    if nxt is None:
        raise RemindError(f"{w!r} never comes")
    return nxt, w


def _near(t: float, now: float) -> float:
    h = horizon_s()
    if t - now > h:
        far = f"{h // YEAR_S} years" if h >= YEAR_S else f"{h} s"
        raise RemindError(f"more than {far} ahead (AIMOST_REMIND_HORIZON_S)")
    return t


def split_when(words: List[str]) -> Tuple[str, str]:
    """(when, text) of ``<when> <text…>``: a date and a time given as two words are one time."""
    if len(words) > 2 and re.fullmatch(r"\d{4}-\d\d-\d\d", words[0]) and re.fullmatch(r"\d{1,2}:\d\d", words[1]):
        return f"{words[0]} {words[1]}", " ".join(words[2:])
    return (words[0] if words else ""), " ".join(words[1:])


def fmt(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M %a")


# ── the store ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def store_dir() -> Path:
    return paths.private_dir(paths.state_dir() / "reminders")


@contextmanager
def _locked(role: str) -> Iterator[dict]:
    """The role's store under its lock; saved (atomically) when the block ends without an error."""
    d = store_dir()
    with open(d / f"{role}.lock", "a") as lk:
        oslock.flock(lk, oslock.LOCK_EX)
        try:
            st = _read(d / f"{role}.json")
            yield st
            tmp = d / f"{role}.json.tmp"
            tmp.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")
            os.chmod(tmp, 0o600)
            paths.replace(tmp, d / f"{role}.json")
        finally:
            oslock.flock(lk, oslock.LOCK_UN)


def _read(f: Path) -> dict:
    """A store; a missing one is empty. One that cannot be read is an error, never overwritten with an empty one."""
    try:
        st = json.loads(f.read_text(encoding="utf-8"))
        if not isinstance(st, dict) or not isinstance(st.setdefault("items", []), list) \
                or not isinstance(st.setdefault("fired", []), list):
            raise ValueError("not a store")
        return st
    except FileNotFoundError:
        return {"items": [], "fired": []}
    except (OSError, ValueError) as e:
        raise RemindError(f"{f} cannot be read ({e}) — fix or remove it")


def roles() -> List[str]:
    """The roles with a store; reads only (no directory is made)."""
    return sorted(p.stem for p in (paths.state_dir() / "reminders").glob("*.json"))


def items(role: str) -> List[dict]:
    st = _read(paths.state_dir() / "reminders" / f"{inbox.valid_name(role)}.json")
    return sorted(st["items"], key=lambda r: float(r.get("next") or 0) if isinstance(r, dict) else 0)


def weight_of(role: str, setter: str) -> Tuple[str, str]:
    """(weight, the colleague's names) of a reminder a session sets now: the setter's peer mark makes it a colleague's
    word; the role's own note otherwise, or another session's message."""
    try:
        peers = (paths.marks_dir() / f"{inbox.valid_name(setter)}.peer").read_text()[:200].strip()
    except (OSError, inbox.InboxError):
        peers = None
    if peers is not None:
        return "peer", peers or "a peer"
    return ("own" if setter == role else "session"), ""


def add(role: str, when: str, text: str, setter: str, *, weight: Optional[str] = None, via: str = "",
        thread: str = "", now: Optional[float] = None) -> dict:
    """Keep a reminder; the weight is the setter's (``weight_of``) unless given (the chat: ``owner``)."""
    inbox.valid_name(role)
    text = (text or "").strip()
    if not text:
        raise RemindError("the text is empty")
    if bool(via) != bool(thread) and weight != "owner":
        raise RemindError("--via and --thread go together")
    if via:
        inbox.valid_name(via)
    if thread and not inbox.THREAD_RE.match(thread):
        raise RemindError(f"bad thread id {thread!r}")
    nxt, spec = parse(when, now)
    peers = ""
    if weight is None:
        weight, peers = weight_of(role, setter)
    rec = {"id": "", "when": " ".join(when.split()), "cron": spec, "next": nxt, "text": text, "setter": setter or "cli",
           "set_at": int(time.time() if now is None else now), "weight": weight}
    for k, v in (("peers", peers), ("via", via), ("thread", thread)):
        if v:
            rec[k] = v
    with _locked(role) as st:
        if len(st["items"]) >= max_per_role():
            raise RemindError(f"{role} has {len(st['items'])} reminders already (AIMOST_REMIND_MAX={max_per_role()})")
        ids = {r.get("id") for r in st["items"]}
        rec["id"] = next(i for i in iter(lambda: secrets.token_hex(3), None) if i not in ids)
        st["items"].append(rec)
    return rec


def remove(role: str, rid: str) -> bool:
    with _locked(inbox.valid_name(role)) as st:
        n = len(st["items"])
        st["items"] = [r for r in st["items"] if r.get("id") != rid]
        return len(st["items"]) < n


def line_of(r: dict) -> str:
    form = f"cron {r['cron']}" if r.get("cron") else r.get("when")
    by = r.get("setter") or "?"
    if r.get("weight") == "peer":
        by += f" in a turn of {r.get('peers')}"
    elif r.get("weight") == "owner":
        by += " from the chat"
    where = f" via={r['via']}" + (f" thread={r['thread']}" if r.get("thread") else "") if r.get("via") else ""
    return f"{r.get('id')}  {fmt(float(r.get('next') or 0))}  ({form})  set by {by}{where}: {r.get('text')}"


# ── firing (the dispatcher) ───────────────────────────────────────────────────────────────────────────────────────────
def event_text(r: dict, late_s: float) -> str:
    by = r.get("setter") or "?"
    if r.get("weight") == "peer":
        by += f", asked in a turn of {r.get('peers')}"
    elif r.get("weight") == "owner":
        by += " from the chat"
    late = f"; {int(late_s // 60)} min late" if late_s >= 60 else ""
    return f"⏰ {r.get('text')}\n(reminder {r.get('id')}, set by {by}{late})"


def _put(role: str, r: dict, key: str, late_s: float) -> Optional[int]:
    box = inbox.Inbox(role)
    extra = {"reminder": r["id"], "fire": key}
    if r.get("weight") == "peer":
        extra["peers"] = r.get("peers") or ""
    box.put(event_text(r, late_s), sender=str(r.get("setter") or ""), kind="reminder", via=str(r.get("via") or ""),
            thread=str(r.get("thread") or ""), role={"peer": "peer", "owner": "owner"}.get(str(r.get("weight")), ""),
            extra=extra)
    lines = box._lines()
    return next((i for i in range(len(lines), 0, -1) if f'"fire":"{key}"' in lines[i - 1]), None)


def fire_due(now: Optional[float] = None, log: Callable[[str], None] = lambda m: None) -> List[dict]:
    """Put an event for every due reminder; a one-time one is removed, a repeating one moved past now. The event is
    written before the store moves on: a crash between them repeats a reminder, never loses it. Missed slots give one
    event that says how late it is. A record that cannot be read is set aside (``broken``) and logged once; one whose
    event could not be written waits for the next pass — the others are not held back by either."""
    now = time.time() if now is None else now
    out = []
    for role in roles():
        try:
            inbox.valid_name(role)
            with _locked(role) as st:
                keep = []
                for r in st["items"]:
                    try:
                        due, rid = float(r["next"]), str(r["id"])
                    except (KeyError, TypeError, ValueError):
                        st.setdefault("broken", []).append(r)
                        log(f"reminder {role}: a record that cannot be read is set aside — {str(r)[:120]}")
                        continue
                    if due > now:
                        keep.append(r)
                        continue
                    key = f"{rid}@{int(due)}"
                    try:
                        line = _put(role, r, key, now - due)
                    except Exception as e:
                        keep.append(r)
                        log(f"reminder {role} {rid}: the event was not written — {type(e).__name__}: {e}")
                        continue
                    st["fired"] = (st["fired"] + [{"id": rid, "key": key, "at": now, "due": due, "line": line,
                                                   "text": r.get("text")}])[-200:]
                    trace.record("reminder-fired", src="dispatch", role=role, line=line,
                                 data={"id": rid, "late_min": int((now - due) // 60)})
                    out.append({"role": role, "id": rid, "line": line, "late_s": now - due})
                    nxt = next_cron(r["cron"], now) if r.get("cron") else None
                    if nxt is not None:
                        keep.append(dict(r, next=nxt))
                st["items"] = keep
        except Exception as e:
            log(f"reminders {role}: {type(e).__name__}: {e}")
    return out


def unread_reports(now: Optional[float] = None) -> List[Tuple[str, dict]]:
    """The firings whose event is unread AIMOST_REMIND_ALERT_S after it was written and not tried within
    AIMOST_REMIND_RETRY_S, at most AIMOST_REMIND_REPORTS_PER_PASS; each stays in the store until ``reported`` says it went out. Read firings are dropped."""
    now = time.time() if now is None else now
    out: List[Tuple[str, dict]] = []
    for role in roles():
        try:
            box = inbox.Inbox(role)
            with _locked(role) as st:
                keep = []
                for f in st["fired"]:
                    line = f.get("line")
                    if isinstance(line, int) and line <= box.cursor() and line not in box._held_lines():
                        continue
                    keep.append(f)
                    if len(out) < reports_per_pass() and now - float(f.get("at") or 0) >= alert_s() \
                            and now - float(f.get("tried") or 0) >= retry_s():
                        f["tried"] = now
                        out.append((role, dict(f)))
                st["fired"] = keep
        except Exception:
            continue
    return out


def reported(role: str, key: str) -> None:
    """The unread report of the firing ``key`` went out: it is not told again."""
    with _locked(role) as st:
        st["fired"] = [f for f in st["fired"] if f.get("key") != key]


def unread_text(role: str, f: dict) -> str:
    return (f"⏰ {role} has not read its reminder {f.get('id')} due at "
            f"{datetime.fromtimestamp(float(f.get('due') or 0)).strftime('%Y-%m-%d %H:%M')}: «{f.get('text')}» — "
            "the session has not read it.")
