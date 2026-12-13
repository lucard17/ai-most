"""Classifiers: Jev (TypeSafe AI, ``POST /v1/systemone``) over urllib, and a local stub with the same answer shape.

Jev gets one event at a time as ``state`` (the role, the event's kind, channel, sender and sender role, its text cut to
the setting ``max_chars``, the session's open questions) and only the typed questions the decision needs; it returns
numbers, never text. The wording of each question is a setting (``questions_file``, JSON in the shape of ``QUESTIONS``;
``{role}`` is replaced by the role's name, a ``criteria`` of ``"{roles}"`` by the list of roles).

The key — env TYPESAFE_API_KEY or ``<config>/typesafe-key`` (owner-only, 0600; a looser file is refused). Any failure —
no key, timeout, HTTP error, an answer without the fields — raises ``Unavailable``; the caller falls back to waking.
"""

from __future__ import annotations

import json
import os
import re
import stat
import urllib.error
import urllib.request
from typing import Dict, List, Optional, Sequence

URL = os.environ.get("AIMOST_TRIAGE_URL", "https://api.typesafe.ai/v1/systemone")

QUESTIONS: Dict[str, Dict] = {
    "urgent": {"type": "noul",
               "instructions": "The event needs the attention of the agent session '{role}' within minutes: an outage, "
                               "a broken production, a blocked person waiting, a deadline now"},
    "wake": {"type": "choice", "instructions": "When should the agent session '{role}' be woken for this event",
             "criteria": {"now": "It needs an answer or an action soon: a direct request, a failure, a decision "
                                 "someone waits for",
                          "batch": "Worth reading, but it can wait and be read together with other events: status "
                                   "updates, approvals, routine notes",
                          "none": "Nothing to do: chit-chat, thanks, an echo of something already known"}},
    "owner": {"type": "noul", "instructions": "Acting on the event needs the human owner's decision or permission "
                                              "(merge, deploy, spending, access), not only the agent's"},
    "for_role": {"type": "choice", "instructions": "Which agent session the event is really for", "criteria": "{roles}"},
    "answers_open": {"type": "noul", "instructions": "The event answers or closes one of the session's open questions "
                                                     "listed in the state"},
}


class Unavailable(Exception):
    pass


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


def wording(questions_file: str = "") -> Dict[str, Dict]:
    q = json.loads(json.dumps(QUESTIONS))
    if questions_file:
        try:
            from pathlib import Path
            q.update(json.loads(Path(os.path.expanduser(questions_file)).read_text(encoding="utf-8")))
        except (OSError, ValueError) as x:
            raise Unavailable(f"questions file: {type(x).__name__}") from None
    return q


def build(names: Sequence[str], role: str, roles: List[str], words: Dict[str, Dict]) -> Dict:
    out = {}
    for n in names:
        q = json.loads(json.dumps(words[n]))
        q["instructions"] = q["instructions"].replace("{role}", role)
        if q.get("criteria") == "{roles}":
            q["criteria"] = {**{r: f"the session '{r}'" for r in roles}, "unclear": "cannot tell"}
        out[n] = q
    return out


def state(role: str, e: Dict, open_questions: List[str], max_chars: int) -> Dict:
    return {"session": role, "event": {"kind": e.get("kind") or "message", "channel": e.get("channel") or "",
                                       "from": e.get("from") or "", "sender_role": e.get("role") or "",
                                       "text": str(e.get("text") or "")[:max_chars]},
            "open_questions": open_questions[:20]}


def _answer(name: str, a: Dict) -> Dict:
    if a.get("type") == "noul" or "noul" in a:
        return {name: float(a["noul"])}
    return {name: a["choice"], f"{name}_conf": float(a.get("confidence", 0))}


def jev(role: str, e: Dict, roles: List[str], open_questions: List[str], names: Sequence[str], st: Dict) -> Dict:
    k = key()
    if not k:
        raise Unavailable("no key")
    body = json.dumps({"model": st["model"], "state": state(role, e, open_questions, int(st["max_chars"])),
                       "questions": build(names, role, roles, wording(str(st["questions_file"])))}).encode()
    req = urllib.request.Request(URL, data=body, method="POST", headers={
        "Authorization": f"Bearer {k}", "Content-Type": "application/json", "User-Agent": "aimost-triage"})
    try:
        with urllib.request.urlopen(req, timeout=float(st["timeout_s"])) as r:
            out = json.loads(r.read().decode())
    except urllib.error.HTTPError as x:
        raise Unavailable(f"HTTP {x.code}") from None
    except (urllib.error.URLError, OSError, ValueError) as x:
        raise Unavailable(type(x).__name__) from None
    a = out.get("answers") or {}
    res: Dict = {}
    try:
        for n in names:
            res.update(_answer(n, a[n]))
    except (KeyError, TypeError, ValueError):
        raise Unavailable("answer without the fields") from None
    res["usage"] = out.get("usage") or {}
    return res


# ── the stub: keywords, the same shape — for the demo and tests, never a real decision ─────────────────────────────
_URGENT = re.compile(r"\b(down|outage|500|broken|blocked|asap|(?<!not )urgent)\b", re.I)
_OWNER = re.compile(r"\b(merge|deploy|release|approve|budget|access)\b", re.I)
_NOISE = re.compile(r"^\W*(thanks|thank you|ok|👍|lol|good morning|nice)\W*$", re.I)


def stub(role: str, e: Dict, roles: List[str], open_questions: List[str], names: Sequence[str], st: Dict) -> Dict:
    t = str(e.get("text") or "")
    named = next((r for r in roles if r != role and re.search(rf"\b{re.escape(r)}\b", t)), None)
    urgent = 0.95 if _URGENT.search(t) else 0.02 if _NOISE.match(t) else 0.2
    full = {"urgent": urgent,
            "wake": "now" if urgent > 0.5 or ("?" in t and not named) else "none" if _NOISE.match(t) else "batch",
            "wake_conf": 0.9, "owner": 0.8 if _OWNER.search(t) else 0.1,
            "for_role": named or (role if role in t or "?" in t else "unclear"), "for_role_conf": 0.8,
            "answers_open": 0.9 if any(w in t.lower() for q in open_questions for w in q.lower().split() if len(w) > 5)
            else 0.1}
    res = {k: v for k, v in full.items() if k.split("_conf")[0] in names}
    res["usage"] = {}
    return res
