"""Triage rules: one JSON file the owner edits through ``aimost inbox triage`` (``<config>/triage.json``, mode 0600).

    {"enabled": false,                       # the global switch
     "roles": {"reviewer": true},            # per role: only a role switched on is triaged
     "channels": {"town-square": "wake", "builds": "batch", "requests": "classify", "*": "off"}}

The key of an event (``key_of``): the chat channel's name; ``dm`` for a direct message; ``kind:<kind>`` for an event a
plugin source wrote without a channel (``kind:gitlab``); ``local`` for a message from a session on this machine. ``*`` is the default for a key without a rule. Actions:

    wake                 wake at once (as without triage)
    batch                wait and wake with the others (the batch window)
    batch-unless-urgent  as batch, but Jev is asked one question — is it urgent — and an urgent one wakes at once
    classify             Jev decides: now / batch / no wake
    skip                 never wake for it (read at the next wake)
    off                  triage does not touch it (normal behaviour)

Fixed, not a rule: the owner's direct message and a reminder (the session set it for this moment) always wake and are
never sent anywhere.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Dict, Optional

ACTIONS = ("wake", "batch", "batch-unless-urgent", "classify", "skip", "off")
SENDS_TEXT = ("batch-unless-urgent", "classify")   # the actions under which the event's text leaves the machine


def path() -> Path:
    from aimost import paths
    return paths.config_dir() / "triage.json"


def load() -> Dict:
    try:
        d = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    d.setdefault("enabled", False)
    d.setdefault("roles", {})
    d.setdefault("channels", {})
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


def action_for(e: Dict, d: Optional[Dict] = None) -> str:
    """The rule for an event; the owner's direct message and a reminder are ``wake`` whatever the rules say."""
    if fixed(e):
        return "wake"
    ch = (d if d is not None else load()).get("channels", {})
    a = ch.get(key_of(e)) or ch.get("*") or "off"
    return a if a in ACTIONS else "off"
