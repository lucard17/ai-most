"""A role's quiet window while its session compacts itself.

The engine (`aia`, the AI agents engine on the same machine) opens a *quiet window* around a session's
self-compaction or self-clear: while it is being carried out the engine keeps a marker `<aia state>/quiet/<session
id>.json` naming the session's title — the role's name — and when it opened.
A fresh marker of a role means the bridge SHALL leave the role's inbox alone: the inbox hook passes without reading or
acking, the dispatcher does not wake or resume the role.
The engine closes the marker itself; a marker older than the term (`AIMOST_QUIET_TTL_S`, 3600 s) is ignored here as
a safety net in case the engine died between the two.
"""

from __future__ import annotations

import json
import math
import os
import time
from pathlib import Path
from typing import Optional

TTL_DEFAULT = 3600.0


def aia_state_dir() -> Path:
    """Where the engine keeps its runtime state — `aia.state.state_dir` mirrored: `AIA_STATE_DIR`, else
    `$XDG_RUNTIME_DIR/ai-most-agents` while the runtime dir exists, else `$XDG_STATE_HOME/ai-most-agents`."""
    base = os.environ.get("AIA_STATE_DIR")
    if not base:
        rt = os.environ.get("XDG_RUNTIME_DIR")
        base = os.path.join(rt, "ai-most-agents") if rt and os.path.isdir(rt) else os.path.join(
            os.environ.get("XDG_STATE_HOME") or os.path.expanduser("~/.local/state"), "ai-most-agents")
    return Path(base)


def quiet_dir() -> Path:
    return aia_state_dir() / "quiet"


def ttl() -> float:
    try:
        v = float(os.environ.get("AIMOST_QUIET_TTL_S") or TTL_DEFAULT)
    except ValueError:
        return TTL_DEFAULT
    return v if v > 0 else TTL_DEFAULT


def is_quiet(role: str, now: Optional[float] = None) -> bool:
    """True while a fresh quiet marker of the role is in the engine's quiet directory."""
    if not role:
        return False
    try:
        names = os.listdir(quiet_dir())
    except OSError:
        return False
    now = time.time() if now is None else now
    term = ttl()
    for n in names:
        if not n.endswith(".json"):
            continue
        try:
            with open(quiet_dir() / n, encoding="utf-8") as f:
                m = json.load(f)
            if not isinstance(m, dict) or str(m.get("title") or "") != role:
                continue
            at = float(m.get("at"))
        except (OSError, ValueError, TypeError, OverflowError):
            continue
        if not math.isfinite(at) or at > now + 60:
            continue  # a broken marker: the engine writes this same machine's clock
        if now - at < term:
            return True
    return False
