"""Where ai-most keeps config and state. Every location can be overridden by an environment variable (tests rely on it)."""

from __future__ import annotations

import os
import time
from pathlib import Path


def _xdg(var: str, default: str) -> Path:
    return Path(os.environ.get(var) or os.path.join(os.path.expanduser("~"), default))


def config_dir() -> Path:
    return Path(os.environ.get("AIMOST_CONFIG_DIR") or _xdg("XDG_CONFIG_HOME", ".config") / "aimost")


def state_dir() -> Path:
    return Path(os.environ.get("AIMOST_STATE_DIR") or _xdg("XDG_STATE_HOME", ".local/state") / "aimost")


def inbox_dir() -> Path:
    return Path(os.environ.get("AIMOST_INBOX_DIR") or state_dir() / "inbox")


def trace_dir() -> Path:
    """The decision log (``decisions.jsonl`` and its rotated files); created by its writer, mode 0700."""
    return Path(os.environ.get("AIMOST_TRACE_DIR") or state_dir() / "trace")


def marks_dir() -> Path:
    """Turn marks read by the guard hooks: <role>.chat, <role>.peer, <role>.owner-words."""
    return Path(os.environ.get("AIMOST_MARKS_DIR") or state_dir() / "marks")


def link_state_dir() -> Path:
    return Path(os.environ.get("AIMOST_LINK_STATE_DIR") or state_dir() / "link")


def wake_list() -> Path:
    return Path(os.environ.get("AIMOST_WAKE_LIST") or config_dir() / "wake.list")


def replace(src, dst) -> None:
    """``os.replace``; on Windows retried for up to a second while a reader holds ``dst`` open (POSIX renames over an
    open file; Windows refuses with access denied until the reader closes it)."""
    if os.name != "nt":
        os.replace(src, dst)
        return
    end, nap = time.monotonic() + 1.0, 0.001
    while True:
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if time.monotonic() >= end:
                raise
            time.sleep(nap)
            nap = min(nap * 2, 0.05)


def private_dir(p: Path) -> Path:
    """Create a directory readable only by this user (the trust boundary of inboxes and marks)."""
    for i in range(50):
        try:
            p.mkdir(parents=True, exist_ok=True)
            break
        except FileExistsError:
            # Windows: a directory another process is creating this very moment cannot be looked at yet, so
            # ``exist_ok`` does not see it; it can a moment later
            if os.name != "nt" or i == 49:
                raise
            time.sleep(0.01)
    os.chmod(p, 0o700)
    return p
