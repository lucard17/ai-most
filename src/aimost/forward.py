"""Forwarding of inbox events to a role that lives on another machine (spec: delivery, "A remote role's events are forwarded").

A role is *remote* when ``<config>/remote/<role>.json`` exists:

    {"cmd": ["ssh", "host-a", "docker", "exec", "-i", "box", "aimost", "inbox", "put-json", "builder"],
     "timeout_s": 20, "max_bytes": 65536, "attempts": 2}

Only ``cmd`` is required: a list of arguments, run without a shell, never built from an event. The event goes to its
standard input as one JSON object; the far side's ``aimost inbox put-json <role>`` writes it into the real inbox (the
dispatcher there wakes the session). Nothing is written locally and nothing is queued: a failed forward is refused to
the sender and noted, without the text, in ``<state>/forward.log``. Every forwarded event carries an ``id``; the far
side keeps the ids it took, so a repeated send (a retry after a timeout) is not stored twice.
"""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Dict, Optional

from . import paths

DEFAULT_TIMEOUT_S = 20.0
DEFAULT_MAX_BYTES = 65536
MAX_BYTES_CAP = 4_000_000          # most a config may allow; the far side reads up to this
DEFAULT_ATTEMPTS = 2
LOG_MAX_BYTES = 1_000_000


class ForwardError(Exception):
    pass


def config_path(role: str) -> Path:
    return paths.config_dir() / "remote" / f"{role}.json"


def config(role: str) -> Optional[dict]:
    """The forward settings of a remote role, None for a local one. A file that cannot be used is an error, never "local":
    a role marked remote must not quietly get a local inbox."""
    p = config_path(role)
    try:
        raw = p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except OSError as e:
        raise ForwardError(f"{role} is remote but its config cannot be read ({type(e).__name__})")
    try:
        c = json.loads(raw)
        cmd = c["cmd"]
        if not (isinstance(cmd, list) and cmd and all(isinstance(a, str) and a for a in cmd)):
            raise ValueError("cmd")
        out = {"cmd": cmd,
               "timeout_s": float(c.get("timeout_s", DEFAULT_TIMEOUT_S)),
               "max_bytes": int(c.get("max_bytes", DEFAULT_MAX_BYTES)),
               "attempts": int(c.get("attempts", DEFAULT_ATTEMPTS))}
        if not (0 < out["timeout_s"] <= 300 and 0 < out["max_bytes"] <= MAX_BYTES_CAP and 1 <= out["attempts"] <= 5):
            raise ValueError("limits")
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ForwardError(f"{role} is remote but {p} is not a valid forward config "
                           f"(needs \"cmd\": a non-empty list of strings; timeout_s 0-300, max_bytes, attempts 1-5)")
    return out


def _note(role: str, e: dict, ok: bool, attempts: int, why: str, size: int) -> None:
    """One line per send in ``forward.log`` — ids, names and sizes; never the text. Must not fail a send."""
    try:
        d = paths.private_dir(paths.state_dir())
        p = d / "forward.log"
        if p.exists() and p.stat().st_size > LOG_MAX_BYTES:
            paths.replace(p, d / "forward.log.1")
        rec = {"at": e.get("at"), "id": e.get("id"), "role": role, "from": e.get("from"), "kind": e.get("kind"),
               "ok": ok, "attempts": attempts, "bytes": size, "why": why}
        with open(p, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False, separators=(",", ":")) + "\n")
        os.chmod(p, 0o600)
    except Exception:
        pass


def send(role: str, event: Dict[str, object], cfg: dict) -> None:
    """Run the configured command with the event on its stdin; raise ForwardError (and note "not delivered") if the far
    side did not take it. The same ``id`` goes with every attempt."""
    data = json.dumps(event, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > cfg["max_bytes"]:
        _note(role, event, False, 0, "too-large", len(data))
        raise ForwardError(f"the event is {len(data)} bytes, over the {cfg['max_bytes']}-byte limit of the forward to {role}")
    why, n = "", 0
    for n in range(1, cfg["attempts"] + 1):
        try:
            r = subprocess.run(cfg["cmd"], input=data, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                               timeout=cfg["timeout_s"], shell=False)
            if r.returncode == 0:
                _note(role, event, True, n, "ok", len(data))
                return
            tail = r.stderr.decode("utf-8", "replace").strip().splitlines()[-1:] or [""]
            why = f"exit {r.returncode}" + (f": {tail[0][:200]}" if tail[0] else "")
        except subprocess.TimeoutExpired:
            why = f"timeout after {cfg['timeout_s']:g} s"
        except OSError as e:
            why = f"cannot run the command ({type(e).__name__})"
            break
    _note(role, event, False, n, why, len(data))
    raise ForwardError(f"{role} is a remote role and the forward failed ({why}); nothing was delivered or kept here — "
                       f"send it again when the far side is reachable (see forward.log)")
