"""Roles served by a background service instead of a Claude Code session (status spec: a role served by a service).

``<config>/services`` — one line per role: ``<role> systemd <unit>`` or ``<role> launchd <label>``; ``#`` comments. Such a
role reads its own inbox (the service calls ``aimost inbox unread <role> --ack``), so the dispatcher never wakes it, and its
bot shows the service's state: active — idle (no status), not active — "not running".
"""

from __future__ import annotations

import os
import subprocess
from pathlib import Path
from typing import Dict, Tuple

from . import paths

MANAGERS = ("systemd", "launchd")


def path() -> Path:
    return Path(os.environ.get("AIMOST_SERVICES") or paths.config_dir() / "services")


def served() -> Dict[str, Tuple[str, str]]:
    """role → (manager, unit); a malformed line is skipped."""
    out: Dict[str, Tuple[str, str]] = {}
    try:
        lines = path().read_text(encoding="utf-8").splitlines()
    except OSError:
        return out
    for line in lines:
        f = line.split("#", 1)[0].split()
        if len(f) == 3 and f[1] in MANAGERS:
            out[f[0]] = (f[1], f[2])
    return out


def active(manager: str, unit: str) -> bool:
    if manager == "systemd":
        from . import install
        cmd = [install.systemctl(), "--user", "is-active", "-q", unit]
    else:
        cmd = [os.environ.get("AIMOST_LAUNCHCTL", "launchctl"), "list", unit]
    try:
        return subprocess.run(cmd, capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def states() -> Dict[str, str]:
    """role → idle | off, for the roles served by a service."""
    return {role: ("idle" if active(m, u) else "off") for role, (m, u) in served().items()}
