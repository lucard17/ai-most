"""Triage settings: one JSON file the owner edits through ``aimost inbox triage`` (``<config>/triage.json``, 0600). It is
read on every dispatcher pass — a change takes effect on the next pass, no restart.

    {"enabled": true,                                   # the global switch (a kill switch; on unless turned off)
     "roles": {"backend": true},                        # a role is triaged only when switched on
     "channels": {"random": "skip", "*": "classify"},   # a rule per key
     "settings": {"urgent_at": 0.4},                    # global settings over DEFAULTS
     "role_settings": {"backend": {"source": "both"}},  # a role's over the global ones
     "channel_settings": {"builds": {"urgent_at": 0.3}}}   # a channel's over the role's

The key of an event (``key_of``): the chat channel's name; ``dm`` for a direct message; ``kind:<kind>`` for an event a
plugin source wrote without a channel (``kind:gitlab``); ``local`` for a message from a session on this machine; ``*``
— the default for a key without a rule. Rule actions:

    wake      wake at once (as without triage)
    batch     wait and wake with the others (the batch)
    classify  sort by the classifier and the settings: now / batch / no wake
    skip      never wake for it (read at the next wake)
    off       triage does not touch it

Fixed, not a rule: the owner's direct message and a reminder always wake and are never sent anywhere. A person's
direct message, a mention of the role and a person's question in a channel follow the settings ``person_dm``,
``mention``, ``question``; other talk of people in a classified channel — ``talk``.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Dict, Optional, Tuple

ACTIONS = ("wake", "batch", "classify", "skip", "off")
PEOPLE = ("wake", "batch", "classify", "skip")

# name → (default, kind, what it is); kind: choice values "a|b", "float", "float|off", "int", "times", "path", "text"
DEFAULTS: Dict[str, Tuple[object, str, str]] = {
    "source": ("threshold", "threshold|jev|both",
               "who decides a classified event: the urgency threshold, Jev's own wake choice, or now if either says now"),
    "urgent_at": (0.4, "float", "urgency at or above it wakes now"),
    "ignore_below": (0.05, "float|off", "urgency below it is chatter: no wake"),
    "owner_at": ("off", "float|off", "needs-the-owner's-word at or above it wakes now (asks one more question)"),
    "min_conf": (0.5, "float", "source jev: Jev's wake choice less sure than this wakes now"),
    "person_dm": ("wake", "|".join(PEOPLE), "a direct message from a person (not the owner)"),
    "mention": ("wake", "|".join(PEOPLE), "a mention of the role in a channel"),
    "question": ("classify", "|".join(PEOPLE), "a person's question in a channel without a mention"),
    "question_for_me": ("wake", "wake|threshold", "a question Jev says is for this role: wake, or the urgency decides"),
    "talk": ("batch", "|".join(PEOPLE), "other talk of people in a classified channel"),
    "batch_window_s": (3600, "int", "a batch wakes when its oldest event is this old"),
    "batch_max": (15, "int", "a batch wakes when it holds this many events"),
    "digest_at": ("", "times", "a batch also wakes at these times of day, e.g. 08:00,14:00"),
    "questions_file": ("", "path", "the questions sent to Jev (JSON; `aimost inbox triage questions` prints the default)"),
    "max_chars": (2000, "int", "the event's text is cut to this before it is sent"),
    "timeout_s": (8.0, "float", "Jev's answer is waited for this long; then the event wakes"),
    "model": ("jev-latest", "text", "the Jev model route"),
}
SENDS_TEXT = ("classify",)


def path() -> Path:
    from aimost import paths
    return paths.config_dir() / "triage.json"


def load() -> Dict:
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("enabled", True)
    for k in ("roles", "channels", "settings", "role_settings", "channel_settings"):
        d.setdefault(k, {})
    return d


def save(d: Dict) -> None:
    p = path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(d, f, indent=1, sort_keys=True)
        f.write("\n")
    tmp.replace(p)


def parse(name: str, value: str) -> object:
    """A setting's value from the command line; ValueError names what it takes."""
    if name not in DEFAULTS:
        raise ValueError(f"unknown setting {name!r} (there are: {', '.join(DEFAULTS)})")
    _, kind, _ = DEFAULTS[name]
    if kind in ("float", "float|off"):
        if kind == "float|off" and value == "off":
            return "off"
        x = float(value)
        if not 0 <= x <= 1 and name not in ("timeout_s",):
            raise ValueError(f"{name} is a number from 0 to 1" + (" or off" if kind == "float|off" else ""))
        return x
    if kind == "int":
        return int(value)
    if kind == "times":
        if value in ("", "off"):
            return ""
        for t in value.split(","):
            if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t.strip()):
                raise ValueError(f"{name}: times of day HH:MM, comma-separated")
        return ",".join(t.strip() for t in value.split(","))
    if "|" in kind:
        if value not in kind.split("|"):
            raise ValueError(f"{name} is one of {kind}")
        return value
    return value


def effective(d: Dict, role: str = "", key: str = "") -> Dict[str, object]:
    out = {k: v[0] for k, v in DEFAULTS.items()}
    out.update(d.get("settings", {}))
    out.update(d.get("role_settings", {}).get(role, {}) if role else {})
    out.update(d.get("channel_settings", {}).get(key, {}) if key else {})
    return out


def on_for(role: str, d: Optional[Dict] = None) -> bool:
    d = d if d is not None else load()
    return bool(d.get("enabled")) and bool(d.get("roles", {}).get(role))


def key_of(e: Dict) -> str:
    ch = str(e.get("channel") or "")
    if ch:
        return ch
    if not e.get("via") and (e.get("kind") or "message") == "message":
        return "local"
    return f"kind:{e.get('kind') or 'message'}"


def owner_dm(e: Dict) -> bool:
    return e.get("channel") == "dm" and e.get("role") == "owner"


def fixed(e: Dict) -> str:
    """The name of a fixed wake ("dm (owner)", "reminder"), "" — the event follows the rules."""
    return "dm (owner)" if owner_dm(e) else "reminder" if e.get("kind") == "reminder" else ""


def person(e: Dict) -> bool:
    return e.get("role") in ("person", "owner") and bool(e.get("via"))


def mentions(e: Dict, role: str) -> bool:
    """The link says why it routed the post (``routed``); without it, an @-name ending in the role's name."""
    r = str(e.get("routed") or "")
    if r:
        return r.startswith("mention")
    return bool(re.search(rf"@[\w.-]*\b{re.escape(role)}\b", str(e.get("text") or "")))


def question(e: Dict) -> bool:
    return "?" in str(e.get("text") or "")


def kind_of(e: Dict, role: str, d: Dict) -> Tuple[str, str]:
    """(what the event is, the action for it). What: fixed name, ``person-dm``, ``mention``, ``question``, ``talk``,
    ``rule``."""
    f = fixed(e)
    if f:
        return f, "wake"
    key = key_of(e)
    st = effective(d, role, key)
    if person(e) and e.get("channel") == "dm":
        return "person-dm", str(st["person_dm"])
    if person(e) and mentions(e, role):
        return "mention", str(st["mention"])
    ch = d.get("channels", {})
    a = ch.get(key) or ch.get("*") or "off"
    a = a if a in ACTIONS else "off"
    if a != "classify" or not person(e):
        return "rule", a
    if question(e):
        return "question", str(st["question"])
    return "talk", str(st["talk"])
