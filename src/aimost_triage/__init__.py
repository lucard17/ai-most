"""Built-in plugin ``triage`` (proto/inbox-triage): sort a role's new inbox events before the dispatcher wakes it —
wake now, wake later with others (a batch), or not at all. It never grants anything: it only sorts, and an event it
spares is still in the inbox, read at the next wake.

On and off in one step: ``aimost inbox triage on|off <role>`` (``on|off`` alone — the global switch, on unless turned
off). Nothing is triaged until a role is switched on. The settings file is read on every pass: a change takes effect
on the next pass, no restart. Off gives back the old behaviour at once: a held batch is not a record anywhere but in
the dispatcher's "since the last wake", so the next pass without the gate wakes for it.

Rules and settings — ``rules``. Only the ``classify`` rule sends an event's text out — to Jev (TypeSafe AI), see
``classify``; the owner's direct message and a reminder always wake and are never sent; a person's direct message and
a mention of the role wake by default without being sent. No key, a timeout or any error of Jev — the event wakes.

Decisions are kept per inbox line in ``<inbox>/<role>.triage.json`` (Jev is asked once per event) and written to the
decision log (``triage``: numbers and the rule, never the text).
"""

from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from typing import Callable, Dict, List, Optional, Tuple

from . import classify, rules

NAME = "triage"
VERSION = "0.0.2"
KINDS = ("wake_gate",)


def register(reg) -> None:
    reg.wake_gate(gate)


def questions_for(what: str, st: Dict, open_questions: List[str]) -> List[str]:
    """Only what the decision needs: fewer questions, fewer tokens."""
    src = st["source"]
    names = (["urgent"] if src in ("threshold", "both") else []) + (["wake"] if src in ("jev", "both") else [])
    if st["owner_at"] != "off":
        names.append("owner")
    if what == "question":
        names.append("for_role")
    if open_questions:
        names.append("answers_open")
    return names


def _by_threshold(r: Dict, st: Dict) -> str:
    u = r["urgent"]
    if u >= float(st["urgent_at"]):
        return "now"
    if st["ignore_below"] != "off" and u < float(st["ignore_below"]):
        return "none"
    return "batch"


def _by_jev(r: Dict, st: Dict) -> str:
    return "now" if r.get("wake_conf", 1) < float(st["min_conf"]) else str(r["wake"])


def decide(role: str, e: Dict, roles: List[str], open_questions: List[str], d: Optional[Dict] = None,
           classifier: Optional[Callable] = None) -> Dict:
    """One event's decision: ``wake`` now | batch | none, with what the event is, its rule, the source and the numbers."""
    d = d if d is not None else rules.load()
    what, a = rules.kind_of(e, role, d)
    key = rules.fixed(e) or rules.key_of(e)
    out: Dict = {"what": what, "rule": a, "key": key}
    if a in ("wake", "off"):
        return dict(out, wake="now", source="rule")
    if a == "batch":
        return dict(out, wake="batch", source="rule")
    if a == "skip":
        return dict(out, wake="none", source="rule")
    st = rules.effective(d, role, rules.key_of(e))
    names = questions_for(what, st, open_questions)
    fn = classifier or classify.jev
    try:
        r = fn(role, e, roles, open_questions, names, st)
    except classify.Unavailable as x:
        return dict(out, wake="now", source=f"fallback ({x})")
    out.update(r, source=f"{getattr(fn, '__name__', '?')}/{st['source']}", asked=names)
    if "wake" in r:
        out["jev"] = r["wake"]   # Jev's own choice, kept apart from the decision
    fr = r.get("for_role")
    if fr not in (None, role, "unclear"):
        out["forward"] = fr   # a suggestion for the session, never a forward
    if r.get("answers_open", 0) >= 0.7:
        out["wake"] = "now"
    elif st["owner_at"] != "off" and r.get("owner", 0) >= float(st["owner_at"]):
        out["wake"] = "now"
    elif what == "question" and fr == role and st["question_for_me"] == "wake":
        out["wake"] = "now"
    elif what == "question" and "forward" in out and r.get("urgent", 0) < float(st["urgent_at"]):
        out["wake"] = "batch"
    else:
        ways = []
        if "urgent" in r:
            ways.append(_by_threshold(r, st))
        if "wake" in r:
            ways.append(_by_jev(r, st))
        out["wake"] = "now" if "now" in ways else "none" if ways and all(w == "none" for w in ways) else "batch"
    return out


def _digest_passed(times: str, since: float, now: float) -> bool:
    if not times:
        return False
    day = datetime.fromtimestamp(since).date()
    while day <= datetime.fromtimestamp(now).date():
        for t in times.split(","):
            hh, mm = map(int, t.split(":"))
            at = datetime(day.year, day.month, day.day, hh, mm).timestamp()
            if since < at <= now:
                return True
        day += timedelta(days=1)
    return False


def verdict(decisions: List[Tuple[float, Dict]], now: float, st: Optional[Dict] = None) -> str:
    """The batch's word for the dispatcher: decisions as (time the event was first seen, decision)."""
    st = st or rules.effective({})
    if any(x["wake"] == "now" for _, x in decisions):
        return "now"
    batched = [t for t, x in decisions if x["wake"] == "batch"]
    if batched:
        first = min(batched)
        due = (now - first >= float(st["batch_window_s"]) or len(batched) >= int(st["batch_max"])
               or _digest_passed(str(st["digest_at"]), first, now))
        return "now" if due else "hold"
    return "drop"


def _roles() -> List[str]:
    from aimost import paths
    return sorted(p.stem for p in paths.inbox_dir().glob("*.jsonl"))


def gate(role: str, events: List[Tuple[int, Dict]], now: float) -> Optional[str]:
    d = rules.load()
    if not rules.on_for(role, d):
        return None
    from aimost import paths, trace
    f = paths.inbox_dir() / f"{role}.triage.json"
    try:
        memo = json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        memo = {}
    roles = _roles()
    got: List[Tuple[float, Dict]] = []
    for line, e in events:
        k = str(line)
        if k not in memo:
            x = decide(role, e, roles, [], d)
            memo[k] = {"seen": now, "d": x}
            trace.record("triage", src="triage", role=role, line=line, channel=e.get("channel") or None,
                         data={k2: v for k2, v in x.items() if isinstance(v, (str, int, float))})
        got.append((memo[k]["seen"], memo[k]["d"]))
    keep = sorted(memo, key=int)[-500:]
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: memo[k] for k in keep}), encoding="utf-8")
    tmp.replace(f)
    return verdict(got, now, rules.effective(d, role))


def state_line(role: str = "", d: Optional[Dict] = None) -> str:
    """One line: the switches as the next pass will see them."""
    d = d if d is not None else rules.load()
    g = "on" if d["enabled"] else "off (nothing is triaged)"
    on = sorted(r for r, v in d["roles"].items() if v)
    st = rules.effective(d, role)
    head = f"triage {role}: {'on' if rules.on_for(role, d) else 'off'} — " if role else "triage: "
    return (f"{head}global {g}; roles on: {', '.join(on) or 'none'}; source {st['source']}, urgent_at "
            f"{st['urgent_at']}, batch {st['batch_window_s']} s/{st['batch_max']}"
            + (f"/{st['digest_at']}" if st["digest_at"] else "") + "; from the next pass")
