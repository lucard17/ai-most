"""Classifiers: Jev (TypeSafe AI, ``POST /v1/systemone``) over urllib, and a local stub with the same answer shape.

Jev gets one event at a time as ``state`` (the role, the event's kind, channel, sender and sender role, its text cut to
AIMOST_TRIAGE_MAX_CHARS, the session's open questions) and typed questions; it returns numbers, never text. The key —
env TYPESAFE_API_KEY or ``<config>/typesafe-key`` (owner-only, 0600; a looser file is refused). Any failure — no key,
timeout, HTTP error, an answer without the fields — raises ``Unavailable``; the caller falls back to waking.
"""

from __future__ import annotations

import json
import os
import re
import stat
import urllib.error
import urllib.request
from typing import Dict, List, Optional

URL = os.environ.get("AIMOST_TRIAGE_URL", "https://api.typesafe.ai/v1/systemone")
MODEL = os.environ.get("AIMOST_TRIAGE_MODEL", "jev-latest")


class Unavailable(Exception):
    pass


def _f(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def key() -> Optional[str]:
    k = os.environ.get("TYPESAFE_API_KEY", "").strip()
    if k:
        return k
    from aimost import paths
    p = paths.config_dir() / "typesafe-key"
    try:
        st = p.stat()
    except OSError:
        return None
    if st.st_mode & (stat.S_IRWXG | stat.S_IRWXO):
        raise Unavailable(f"{p} is readable by others — chmod 600")
    return p.read_text(encoding="utf-8").strip() or None


def questions(role: str, roles: List[str], full: bool = True) -> Dict:
    q = {"urgent": {"type": "noul",
                    "instructions": f"The event needs the attention of the agent session '{role}' within minutes: "
                                    "an outage, a broken production, a blocked person waiting, a deadline now"}}
    if not full:
        return q
    q.update({
        "wake": {"type": "choice", "instructions": f"When should the agent session '{role}' be woken for this event",
                 "criteria": {"now": "It needs an answer or an action soon: a direct request, a failure, a decision "
                                     "someone waits for",
                              "batch": "Worth reading, but it can wait and be read together with other events: "
                                       "status updates, approvals, routine notes",
                              "none": "Nothing to do: chit-chat, thanks, an echo of something already known"}},
        "urgency": {"type": "score", "instructions": "How urgent the event is",
                    "criteria": ["routine, can wait hours", "should be seen within the hour",
                                 "urgent: something is broken or someone is blocked now"]},
        "needs_owner": {"type": "noul", "instructions": "Acting on the event needs the human owner's decision or "
                                                        "permission (merge, deploy, spending, access), not only the agent's"},
        "for_role": {"type": "choice", "instructions": "Which agent session the event is really for",
                     "criteria": {**{r: f"the session '{r}'" for r in roles}, "unclear": "cannot tell"}},
        "answers_open": {"type": "noul", "instructions": "The event answers or closes one of the session's open "
                                                          "questions listed in the state"},
    })
    return q


def state(role: str, e: Dict, open_questions: List[str]) -> Dict:
    cut = int(_f("AIMOST_TRIAGE_MAX_CHARS", 2000))
    return {"session": role, "event": {"kind": e.get("kind") or "message", "channel": e.get("channel") or "",
                                       "from": e.get("from") or "", "sender_role": e.get("role") or "",
                                       "text": str(e.get("text") or "")[:cut]},
            "open_questions": open_questions[:20]}


def jev(role: str, e: Dict, roles: List[str], open_questions: List[str], full: bool = True) -> Dict:
    k = key()
    if not k:
        raise Unavailable("no key")
    body = json.dumps({"model": MODEL, "state": state(role, e, open_questions),
                       "questions": questions(role, roles, full)}).encode()
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "Authorization": f"Bearer {k}", "Content-Type": "application/json", "User-Agent": "aimost-triage"})
    try:
        with urllib.request.urlopen(req, timeout=_f("AIMOST_TRIAGE_TIMEOUT_S", 8)) as r:
            out = json.loads(r.read().decode())
    except urllib.error.HTTPError as x:
        raise Unavailable(f"HTTP {x.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as x:
        raise Unavailable(type(x).__name__) from None
    a = out.get("answers") or {}
    try:
        res = {"urgent": float(a["urgent"]["noul"])}
        if full:
            res.update({"wake": a["wake"]["choice"], "wake_conf": float(a["wake"].get("confidence", 0)),
                        "urgency": float(a["urgency"]["score"]), "needs_owner": float(a["needs_owner"]["noul"]),
                        "for_role": a["for_role"]["choice"], "answers_open": float(a["answers_open"]["noul"])})
    except (KeyError, TypeError, ValueError):
        raise Unavailable("answer without the fields") from None
    res["usage"] = out.get("usage") or {}
    return res


# ── the stub: keywords, the same shape — for the demo and tests, never a real decision ─────────────────────────────
_URGENT = re.compile(r"\b(down|outage|500|broken|blocked|asap|(?<!not )urgent)\b", re.I)
_OWNER = re.compile(r"\b(merge|deploy|release|approve|budget|access)\b", re.I)
_NOISE = re.compile(r"^\W*(thanks|thank you|ok|👍|lol|good morning|nice)\W*$", re.I)


def stub(role: str, e: Dict, roles: List[str], open_questions: List[str], full: bool = True) -> Dict:
    t = str(e.get("text") or "")
    urgent = 0.95 if _URGENT.search(t) else 0.05
    res = {"urgent": urgent}
    if not full:
        return res
    named = next((r for r in roles if r != role and re.search(rf"@?{re.escape(r)}\b", t)), None)
    answers = 0.9 if any(w in t.lower() for q in open_questions for w in q.lower().split() if len(w) > 5) else 0.1
    asked = "?" in t and not named   # a question to another session is a forward, not a wake
    wake = "now" if urgent > 0.5 or answers > 0.5 or asked else "none" if _NOISE.match(t) else "batch"
    return {"urgent": urgent, "wake": wake, "wake_conf": 0.9, "urgency": 2.0 if urgent > 0.5 else 0.3,
            "needs_owner": 0.8 if _OWNER.search(t) else 0.1, "for_role": named or role,
            "answers_open": answers, "usage": {}}
