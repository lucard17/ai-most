"""Token usage of ``mcode`` turns, and the remainder of the MiniMax plan (delivery spec: "An ``mcode`` turn records the
token usage of its assistant messages", "``aimost mcode-usage`` reports the spend and reads the plan's remainder").

Facts of ``mcode`` 0.8.8 (read on 19 December 2026): a session's messages are in
``<mcode home>/v2/sessions/<YYYY>/<MM>/<DD>/<HH-MM-SS-mmm>-session_<base64url(session_id)>/messages.jsonl``; every
assistant message line carries ``message.usage`` (``input``, ``output``, ``cacheRead``, ``cacheWrite``) and
``message.model``; the plan's remainder answers ``GET /v1/token_plan/remains`` with ``model_remains`` (percents only).
"""

from __future__ import annotations

import base64
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

from . import mcode_setup, oslock, paths

JOURNAL_NAME = "mcode-usage.jsonl"
OFFSETS_NAME = "mcode-usage-offsets.json"
LOCK_NAME = "mcode-usage.lock"
DEFAULT_KEY_FILE = "~/.config/minimax/key.env"
KEY_NAME = "MINIMAX_SUB_KEY"
DEFAULT_QUOTA_URL = "https://api.minimax.io/v1/token_plan/remains"
TOKEN_KEYS = ("fresh", "cached", "out")


def journal_path() -> Path:
    return paths.state_dir() / JOURNAL_NAME


def offsets_path() -> Path:
    return paths.state_dir() / OFFSETS_NAME


def lock_path() -> Path:
    return paths.state_dir() / LOCK_NAME


def session_messages(session_id: str) -> Optional[Path]:
    """The session's ``messages.jsonl`` under the mcode data directory, found by the base64 of the session id; None where
    the id is empty or no such file exists."""
    if not session_id:
        return None
    try:
        tag = base64.urlsafe_b64encode(session_id.encode("utf-8")).decode("ascii").rstrip("=")
        root = mcode_setup.mcode_home() / "v2" / "sessions"
        hits = list(root.glob(f"*/*/*/*-session_{tag}/messages.jsonl"))
        if not hits:
            return None
        try:
            return max(hits, key=lambda p: p.stat().st_mtime)   # the newest one, should a session id ever repeat
        except OSError:
            return hits[0]
    except (OSError, ValueError):
        return None


def _int(v: object) -> int:
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def _at(msg: dict, now: float) -> int:
    ts = msg.get("timestamp")
    if isinstance(ts, (int, float)) and not isinstance(ts, bool):
        return int(ts / 1000) if ts > 10 ** 11 else int(ts)
    return int(now)


def _row(role: str, session_id: str, line: dict, now: float) -> Optional[dict]:
    """One usage line from a message line, or None for a line that is not an assistant message with usage."""
    msg = line.get("message")
    if not isinstance(msg, dict) or msg.get("role") != "assistant":
        return None
    u = msg.get("usage")
    if not isinstance(u, dict):
        return None
    mid = line.get("message_id")
    if not isinstance(mid, str) or not mid:
        return None
    return {"at": _at(msg, now), "role": role, "model": str(msg.get("model") or ""), "session": session_id,
            "turn": str(line.get("turn_id") or ""), "message": mid, "fresh": _int(u.get("input")),
            "cached": _int(u.get("cacheRead")), "cache_write": _int(u.get("cacheWrite")), "out": _int(u.get("output"))}


def _read_json(path: Path, default):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def _journal_ids(path: Path) -> set:
    ids = set()
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            for raw in f:
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(r, dict) and isinstance(r.get("message"), str):
                    ids.add(r["message"])
    except OSError:
        pass
    return ids


def _write_offsets(path: Path, offsets: Dict[str, dict]) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(offsets, sort_keys=True))
    paths.replace(tmp, path)


def record(role: str, session_id: str, now: Optional[float] = None) -> int:
    """Read what is new in the session's messages file and append one line per new assistant message to the usage file.
    Never raises; returns the number of lines written."""
    try:
        if not role or not session_id:
            return 0
        src = session_messages(session_id)
        if src is None:
            return 0
        state = paths.private_dir(paths.state_dir())
        now = time.time() if now is None else now
        with open(state / LOCK_NAME, "a") as lf:
            oslock.flock(lf, oslock.LOCK_EX)
            try:
                offs = _read_json(offsets_path(), {})
                ent = offs.get(session_id) if isinstance(offs.get(session_id), dict) else {}
                offset = _int(ent.get("offset"))
                try:
                    size = src.stat().st_size
                except OSError:
                    return 0
                if size < offset or (offset and ent.get("path") != str(src)):
                    offset = 0
                with open(src, "rb") as f:
                    f.seek(offset)
                    data = f.read()
                end = data.rfind(b"\n")
                if end < 0:
                    return 0
                chunk, new_offset = data[:end + 1], offset + end + 1
                known = _journal_ids(journal_path()) if offset == 0 else set()   # only a reread can bring old messages
                rows: List[dict] = []
                for raw in chunk.splitlines():
                    try:
                        line = json.loads(raw.decode("utf-8"))
                    except (ValueError, UnicodeDecodeError):
                        continue
                    row = _row(role, session_id, line, now) if isinstance(line, dict) else None
                    if row is None or row["message"] in known:
                        continue
                    known.add(row["message"])
                    rows.append(row)
                if rows:
                    with open(journal_path(), "a", encoding="utf-8", newline="\n") as jf:
                        for r in rows:
                            jf.write(json.dumps(r, ensure_ascii=False) + "\n")
                offs[session_id] = {"path": str(src), "offset": new_offset}
                _write_offsets(offsets_path(), offs)
                return len(rows)
            finally:
                try:
                    oslock.flock(lf, oslock.LOCK_UN)
                except OSError:
                    pass
    except Exception:
        return 0


def rows(role: str = "", days: Optional[int] = None, now: Optional[float] = None) -> List[dict]:
    """The usable lines of the usage file, optionally only one role's and only those no older than ``days`` days.
    A broken line, a line without a role or a non-numeric count is skipped."""
    cutoff = (time.time() if now is None else now) - days * 86400 if days else None
    out: List[dict] = []
    try:
        with open(journal_path(), encoding="utf-8", errors="replace") as f:
            for raw in f:
                try:
                    r = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(r, dict) or not isinstance(r.get("role"), str) or not r["role"]:
                    continue
                if role and r["role"] != role:
                    continue
                if not all(isinstance(r.get(k), int) and not isinstance(r.get(k), bool) for k in TOKEN_KEYS):
                    continue
                if cutoff is not None:
                    at = r.get("at")
                    if not isinstance(at, (int, float)) or isinstance(at, bool) or at < cutoff:
                        continue
                out.append(r)
    except OSError:
        return []
    return out


def summary(lines: List[dict]) -> List[dict]:
    """Totals per role and model: turns (distinct turn ids), fresh, cached and out tokens."""
    agg: Dict[tuple, dict] = {}
    for r in lines:
        key = (r["role"], str(r.get("model") or ""))
        a = agg.setdefault(key, {"role": key[0], "model": key[1], "turns": set(), "fresh": 0, "cached": 0, "out": 0})
        t = r.get("turn")
        a["turns"].add(str(t) if isinstance(t, str) and t else f"message:{r.get('message') or ''}")
        for k in TOKEN_KEYS:
            a[k] += r[k]
    return [{**agg[k], "turns": len(agg[k]["turns"])} for k in sorted(agg)]


def report_lines(lines: List[dict]) -> List[str]:
    out = ["%-18s %-30s %5s %9s %9s %7s" % ("role", "model", "turns", "fresh", "cached", "out")]
    for a in summary(lines):
        out.append("%-18s %-30s %5d %9d %9d %7d" % (a["role"], a["model"], a["turns"], a["fresh"], a["cached"], a["out"]))
    return out


class QuotaError(Exception):
    """The plan's remainder was not read; the message is one line for stderr."""


def key_file() -> Path:
    return Path(os.path.expanduser(os.environ.get("AIMOST_MINIMAX_KEY_FILE") or DEFAULT_KEY_FILE))


def quota_url() -> str:
    return (os.environ.get("AIMOST_MINIMAX_QUOTA_URL") or DEFAULT_QUOTA_URL).strip()


def read_key() -> str:
    p = key_file()
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        raise QuotaError(f"no key file {p} — set {KEY_NAME} in it, or name another file by AIMOST_MINIMAX_KEY_FILE")
    for line in text.splitlines():
        if line.startswith(KEY_NAME + "="):
            v = line.split("=", 1)[1].strip().strip('"').strip("'")
            if v:
                return v
    raise QuotaError(f"no {KEY_NAME} in {p}")


def _fetch(url: str, key: str, timeout: float = 20) -> dict:
    req = urllib.request.Request(url, headers={"Authorization": "Bearer " + key, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8") or "{}")


def fetch_quota(timeout: float = 20) -> List[dict]:
    """The ``model_remains`` array of the provider's answer. Raises QuotaError; the key never appears in the message."""
    key = read_key()
    try:
        data = _fetch(quota_url(), key, timeout)
    except Exception as e:   # HTTP, URL, socket, JSON: one line, without the key
        why = " ".join(f"{type(e).__name__}: {e}".split())
        for secret in {key, urllib.parse.quote(key, safe=""), urllib.parse.quote_plus(key)}:
            why = why.replace(secret, "***")
        raise QuotaError("the quota request failed: " + why[:200])
    models = data.get("model_remains") if isinstance(data, dict) else None
    if not isinstance(models, list) or not models:
        raise QuotaError("the quota answer holds no model_remains")
    return models


def _num(v: object, default: float = 0.0) -> float:
    try:
        x = float(v) if not isinstance(v, bool) else default
    except (TypeError, ValueError):
        return default
    return x if math.isfinite(x) else default


def quota_lines(models: List[dict]) -> List[str]:
    out = []
    for m in models:
        if not isinstance(m, dict):
            continue
        name = m.get("model_name") or "?"
        i = m.get("current_interval_remaining_percent")
        w = m.get("current_weekly_remaining_percent")
        rt = int(_num(m.get("remains_time")) // 60000)
        wt = _num(m.get("weekly_remains_time")) / 86400000
        out.append(f"{name}: 5h left {i}% (resets in {rt} min), week left {w}% (resets in {wt:.1f} d)")
    return out
