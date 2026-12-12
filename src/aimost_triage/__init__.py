"""Built-in optional plugin ``triage`` (proto/inbox-triage): sort a role's new inbox events before the dispatcher wakes
it — wake now, wake later with others (a batch), or not wake at all. It never grants anything: it only sorts, and an
event it spares is still in the inbox, read at the next wake.

Three switches, all needed: the plugin on the role's connection (``PLUGINS=triage``), the global switch and the role
in ``<config>/triage.json``. Per-channel rules there decide what is asked of whom (``rules``); only the ``classify`` and
``batch-unless-urgent`` rules send the event's text out — to Jev (TypeSafe AI), see ``classify``. The owner's direct
message and a reminder always wake and are never sent. No key, a timeout or any error of Jev — the event wakes as without triage.

The batch wakes once its oldest event is AIMOST_TRIAGE_BATCH_S (3600 s) old or it holds AIMOST_TRIAGE_BATCH_N (15)
events. Decisions are kept per inbox line in ``<inbox>/<role>.triage.json`` (Jev is asked once per event) and written
to the decision log (``triage``: numbers and the rule, never the text).
"""

from __future__ import annotations

import json
import os
import time
from typing import Callable, Dict, List, Optional, Tuple

from . import classify, rules

NAME = "triage"
VERSION = "0.0.1"
KINDS = ("wake_gate",)


def register(reg) -> None:
    reg.wake_gate(gate)


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def decide(role: str, e: Dict, roles: List[str], open_questions: List[str], d: Optional[Dict] = None,
           classifier: Optional[Callable] = None) -> Dict:
    """One event's decision: ``wake`` now | batch | none, with ``rule``, ``source`` and Jev's numbers where asked."""
    a = rules.action_for(e, d)
    out: Dict = {"rule": a, "key": rules.fixed(e) or rules.key_of(e)}
    if a in ("wake", "off"):
        return dict(out, wake="now", source="rule")
    if a == "batch":
        return dict(out, wake="batch", source="rule")
    if a == "skip":
        return dict(out, wake="none", source="rule")
    fn = classifier or classify.jev
    full = a == "classify"
    try:
        r = fn(role, e, roles, open_questions, full)
    except classify.Unavailable as x:
        return dict(out, wake="now", source=f"fallback ({x})")
    out.update(r, source=getattr(fn, "__name__", "?"))
    urgent = r["urgent"] >= _f("AIMOST_TRIAGE_URGENT", 0.7)
    if not full:
        out["wake"] = "now" if urgent else "batch"
    elif urgent or r["urgency"] >= 1.5 or r["answers_open"] >= 0.7 or r["wake_conf"] < _f("AIMOST_TRIAGE_MIN_CONF", 0.5):
        out["wake"] = "now"   # an unsure answer wakes: a needless wake costs less than a missed one
    else:
        out["wake"] = r["wake"]
    if full and r.get("for_role") not in (role, "unclear", None):
        out["forward"] = r["for_role"]   # a suggestion for the session, never a forward
    return out


def verdict(decisions: List[Tuple[float, Dict]], now: float) -> str:
    """The batch's word for the dispatcher: decisions as (time the event was first seen, decision)."""
    if any(x["wake"] == "now" for _, x in decisions):
        return "now"
    batched = [t for t, x in decisions if x["wake"] == "batch"]
    if batched:
        due = now - min(batched) >= _f("AIMOST_TRIAGE_BATCH_S", 3600) or len(batched) >= _f("AIMOST_TRIAGE_BATCH_N", 15)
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
                         data={k2: v for k2, v in x.items() if k2 != "usage" and not isinstance(v, dict)})
        got.append((memo[k]["seen"], memo[k]["d"]))
    keep = sorted(memo, key=int)[-500:]
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({k: memo[k] for k in keep}), encoding="utf-8")
    tmp.replace(f)
    return verdict(got, now)
