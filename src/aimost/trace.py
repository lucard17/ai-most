"""The decision log (delivery spec): one JSON line per decision the bridge, the inbox, the dispatcher or a hook takes about a
post, with a reason code, so that "why was this not woken / not delivered" is answered by reading one place.

Storage, under ``paths.trace_dir()`` (mode 0700; files 0600): ``decisions.jsonl`` and the rotated ``decisions.jsonl.1`` and
``.2``. Writers are separate processes (the bridge, the dispatcher, each session's hook), so a write is a single
``os.write`` of one line on an ``O_APPEND`` descriptor and takes no lock; only the rotation takes one, without waiting.

**A logging failure never costs a delivery**: ``record`` swallows every exception, does no network call, starts no thread
or process and waits for nothing; the first failure of an hour is named on stderr. ``AIMOST_TRACE=0`` turns it off,
``AIMOST_TRACE_MAX_BYTES`` (2 MiB) bounds the current file, ``AIMOST_TRACE_PREVIEW`` (80) cuts the post's preview, ``0`` for none.

Every string passes ``redact`` before it is written; the reader below is the one place the files are parsed.
"""

from __future__ import annotations

from . import oslock
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Set

from . import paths

VERSION = 1
LINE_MAX = 4000                 # bytes: below PIPE_BUF, so a line is one atomic append
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
DEFAULT_PREVIEW = 80
WHY_MAX = 500
DATA_STR_MAX = 500
HARD_IN = 4000     # characters of a string that are redacted at all; the rest is dropped before any pattern runs
CUT_MARGIN = 1024  # dropped from the end of a redacted string that was cut at HARD_IN: a secret that straddles that cut
#                    is half there, and every pattern's match (URL credentials, e-mail: ~430 at most) is shorter than this
FILES = ("decisions.jsonl.2", "decisions.jsonl.1", "decisions.jsonl")
FAIL_EVERY_S = 3600

_ORDER = ("src", "code", "role", "conn", "post", "thread", "channel", "from", "sender", "line", "lines", "why",
          "preview", "data")
_failed_at = 0.0


def enabled() -> bool:
    return os.environ.get("AIMOST_TRACE") != "0"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, ""))
    except ValueError:
        return default


# ── redaction ──────────────────────────────────────────────────────────────────────────────────────────────────────────
# a BEGIN with no END (a key cut by the post's end or by the input cap) is masked to the end of the text
_PEM = re.compile(r"-----BEGIN [A-Z0-9 ]{1,40}-----(?:.*?-----END [A-Z0-9 ]{1,40}-----|.*)", re.S)
_URL_CRED = re.compile(r"(\b[A-Za-z][A-Za-z0-9+.-]{0,30}://)[^\s/@:]{1,200}(?::[^\s/]{0,200})?@")
_BEARER = re.compile(r"\bBearer\s{1,20}[A-Za-z0-9._~+/=-]+", re.I)
_SHAPES = re.compile(
    r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bglpat-[A-Za-z0-9_-]{10,}|\bxox[a-z]-[A-Za-z0-9-]{8,}|\bsk-[A-Za-z0-9_-]{16,}"
    r"|\bAKIA[0-9A-Z]{16}\b|\beyJ[A-Za-z0-9_-]{1,2000}\.[A-Za-z0-9_-]{1,2000}\.[A-Za-z0-9_-]{1,2000}")
# a value is masked whole, however long (a bound would leave its tail readable); the cost stays linear because a match
# consumes its value and the input is cut at HARD_IN
_KV = re.compile(r"\b([\w.-]{0,40}(?:token|secret|password|passwd|api[_-]?key|apikey|authorization)[\w.-]{0,40})([\"']?\s{0,8}[:=]\s{0,8})"
                 r"((?:(?:Basic|Bearer|Digest|Token|Negotiate|NTLM)\s{1,8})?\"[^\"\n]*\"?|'[^'\n]*'?"
                 r"|(?:(?:Basic|Bearer|Digest|Token|Negotiate|NTLM)\s{1,8})?[^\s,;&\"']+)", re.I)
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,255}\.[A-Za-z]{2,}")
_LONG = re.compile(r"(?<![A-Za-z0-9+/_-])[A-Za-z0-9+/_-]{32,}(?![A-Za-z0-9+/_-])")
_EXT = re.compile(r"\.[A-Za-z][A-Za-z0-9]{0,7}\b")
_SECRET_KEY = re.compile(r"secret|token|passw|key|pass", re.I)
_secrets_for: Optional[str] = None
_secrets: List[str] = []


def reset() -> None:
    """Forget what was loaded and the failure memo (tests; a long-lived process after its config changed)."""
    global _secrets_for, _secrets, _failed_at
    _secrets_for, _secrets, _failed_at = None, [], 0.0


def _load_secrets() -> List[str]:
    """The values this bridge holds as secrets: role tokens, the admin token, a connection's secret-looking settings;
    loaded once per process and config directory, at least 8 characters each, longest first."""
    global _secrets_for, _secrets
    where = str(paths.config_dir())
    if _secrets_for == where:
        return _secrets
    found: Set[str] = set()
    try:
        from . import connections
        for c in connections.connections().values():
            for k, v in c.items():
                if k != "NAME" and _SECRET_KEY.search(k) and not k.endswith("_ID"):
                    found.add(str(v))
            try:
                found.update(connections.bots(c).values())
            except OSError:
                pass
            try:
                found.add((paths.config_dir() / "admin" / c["NAME"]).read_text().strip())
            except OSError:
                pass
    except Exception:
        pass
    if os.environ.get("AIMOST_ADMIN_TOKEN"):
        found.add(os.environ["AIMOST_ADMIN_TOKEN"])
    _secrets = sorted((s for s in found if len(s) >= 8), key=len, reverse=True)
    _secrets_for = where
    return _secrets


_PATH_WORD = re.compile(r"[a-z]{2,20}(?:-[a-z]{2,20})*|v?\d{1,6}|")


def _keyish(s: str) -> bool:
    return bool(re.search(r"\d", s) and re.search(r"[A-Za-z]", s))


def _wordy(g: str) -> bool:
    return all(len(p) <= 16 for p in re.split(r"[-_]", g))


_PATH_PART = re.compile(r"[a-z]{1,20}|[A-Z][a-z]{0,19}|[A-Z]{1,12}|[a-z]{1,12}\d{1,4}[a-z]{0,3}|\d{1,6}|")


def _ordinary_path(s: str) -> bool:
    return len(s) <= 200 and all(_PATH_PART.fullmatch(p) for p in re.split(r"[/_-]", s))


def _long_key(m: "re.Match[str]") -> str:
    s = m.group(0)
    if "/" in s and _EXT.match(m.string, m.end()):
        # a file path (``docs/plans/<name>.md``) stays readable only if every part of it is an ordinary word; when in doubt, mask
        return s if _ordinary_path(s) else "<key>"
    if "/" in s:
        # a link path (``team/pl/<post id>``) is words and at most one id; a base64 key has several odd segments
        segs = s.split("/")
        if sum(1 for g in segs if not _PATH_WORD.fullmatch(g)) <= 1:
            return "/".join("<key>" if len(g) >= 32 and _keyish(g) else g for g in segs)
    return "<key>" if _keyish(s) else s


def redact(text: str) -> str:
    """A net, not a proof (design D8): emails, credentials in URLs, token-shaped words, ``key=value`` secrets, PEM blocks,
    the bridge's own secrets, and long key-like runs."""
    s = str(text)
    for secret in _load_secrets():
        s = s.replace(secret, "<secret>")
    s = _PEM.sub("<pem>", s)
    s = _URL_CRED.sub(r"\1<credentials>@", s)
    s = _BEARER.sub("Bearer <redacted>", s)
    s = _SHAPES.sub("<token>", s)
    s = _KV.sub(r"\1\2<redacted>", s)
    s = _EMAIL.sub("<email>", s)
    return _LONG.sub(_long_key, s)


# ── the record ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _text(v: object) -> str:
    try:
        return str(v)
    except Exception:
        return ""


def _cut(text: str, limit: int, flat: bool = False) -> str:
    """Redact, then cut to ``limit``. At most ``HARD_IN`` characters are redacted; if the string was longer, the end of the
    redacted text — where a secret cut by the cap is half there — is dropped before the cut."""
    over = len(text) > HARD_IN
    s = text[:HARD_IN]
    if flat:
        s = " ".join(s.split())
    out = redact(s)
    if over:
        out = out[:-CUT_MARGIN] if len(out) > CUT_MARGIN else ""
    return out[:limit]


def _clean(v: object, limit: int) -> str:
    return _cut(_text(v), limit)


def _preview(v: object) -> str:
    n = _int_env("AIMOST_TRACE_PREVIEW", DEFAULT_PREVIEW)
    if n <= 0:
        return ""
    return _cut(_text(v), n, flat=True)


def _data(d: object) -> Dict[str, object]:
    out: Dict[str, object] = {}
    if not isinstance(d, dict):
        return out
    for k, v in d.items():
        if v is None or v == "":
            continue
        out[_clean(k, 40)] = v if isinstance(v, (bool, int, float)) else _clean(v, DATA_STR_MAX)
    return out


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def build(code: str, fields: dict) -> Dict[str, object]:
    fields = dict(fields)
    if "from_" in fields:
        fields["from"] = fields.pop("from_")
    rec: Dict[str, object] = {"v": VERSION, "at": _now()}
    values: Dict[str, object] = {"code": _clean(code, 40)}
    for k in _ORDER:
        v = fields.get(k)
        if k == "code" or v is None or v == "" or v == {}:
            continue
        if k == "line":
            values[k] = int(v)  # type: ignore[call-overload]
        elif k == "lines":
            first, last = v  # type: ignore[misc]
            values[k] = [int(first), int(last)]
        elif k == "preview":
            p = _preview(v)
            if p:
                values[k] = p
        elif k == "why":
            values[k] = _clean(v, WHY_MAX)
        elif k == "data":
            d = _data(v)
            if d:
                values[k] = d
        else:
            values[k] = _clean(v, 200)
    for k in _ORDER:
        if k in values:
            rec[k] = values[k]
    return rec


def _dump(rec: dict) -> bytes:
    return (json.dumps(rec, ensure_ascii=False, separators=(",", ":"), default=_text) + "\n").encode("utf-8", "replace")


def fit(rec: Dict[str, object]) -> bytes:
    """The record as one line of at most ``LINE_MAX`` bytes: ``preview`` and ``why`` are cut first, then ``data``."""
    raw = _dump(rec)
    for k in ("preview", "why"):
        if len(raw) <= LINE_MAX:
            return raw
        if k in rec:
            over = len(raw) - LINE_MAX            # every character is at least one byte
            rec[k] = str(rec[k])[:max(0, len(str(rec[k])) - over)]
            if not rec[k]:
                del rec[k]
            raw = _dump(rec)
    data = rec.get("data")
    while len(raw) > LINE_MAX and isinstance(data, dict) and data:
        data.popitem()
        if not data:
            del rec["data"]
        raw = _dump(rec)
    if len(raw) > LINE_MAX:
        raw = _dump({k: rec[k] for k in ("v", "at", "src", "code") if k in rec})
    return raw


# ── writing ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _rotate_held(d: Path, p: Path, cap: int) -> None:
    """The rotation itself; the caller holds the lock."""
    try:
        size = os.stat(p).st_size                  # re-checked under the lock: it may have rotated a moment ago
    except FileNotFoundError:
        return                                     # gone under us: nothing to rotate, the append creates it
    if size >= cap:
        one = d / "decisions.jsonl.1"
        if one.exists():
            paths.replace(one, d / "decisions.jsonl.2")
        paths.replace(p, one)


def _rotate(d: Path, p: Path, cap: int) -> None:
    """``decisions.jsonl`` → ``.1`` → ``.2`` (the old ``.2`` is dropped), under a lock nobody waits for."""
    fd = os.open(str(d / ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        try:
            oslock.flock(fd, oslock.LOCK_EX | oslock.LOCK_NB)
        except OSError:
            return                                 # another process is rotating: append and go on
        try:
            _rotate_held(d, p, cap)
        finally:
            oslock.flock(fd, oslock.LOCK_UN)
    finally:
        os.close(fd)


_WIN_LOCK_S = 0.2


def _append_windows(d: Path, p: Path, cap: int, line: bytes) -> None:
    """Windows has no atomic ``O_APPEND`` (the C runtime seeks to the end, then writes: two writers overwrite each other)
    and cannot rename a file another process holds open. So an append — and a rotation it is due for — takes the lock
    for the length of one write. The lock is waited for at most ``_WIN_LOCK_S``: past that (a holder that hangs) the
    line is appended without it and the rotation left to a later writer; a rotation that an open file blocks, too."""
    if os.path.islink(p):                          # no O_NOFOLLOW on Windows: refuse a link by a look first
        raise OSError(f"{p} is a symbolic link")
    fd = os.open(str(d / ".lock"), os.O_RDWR | os.O_CREAT, 0o600)
    try:
        held, end, nap = False, time.monotonic() + _WIN_LOCK_S, 0.001
        while not held:
            try:
                oslock.flock(fd, oslock.LOCK_EX | oslock.LOCK_NB)
                held = True
            except OSError:
                if time.monotonic() >= end:
                    break
                time.sleep(nap)
                nap = min(nap * 2, 0.02)
        try:
            if held:
                try:
                    _rotate_held(d, p, cap)
                except PermissionError:
                    pass
            w = os.open(str(p), os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_BINARY", 0), 0o600)
            try:
                os.write(w, line)
            finally:
                os.close(w)
        finally:
            if held:
                oslock.flock(fd, oslock.LOCK_UN)
    finally:
        os.close(fd)


def _cap() -> int:
    n = _int_env("AIMOST_TRACE_MAX_BYTES", DEFAULT_MAX_BYTES)
    return n if n > 0 else DEFAULT_MAX_BYTES      # a size of zero or less would switch rotation off: the default holds


def _append(line: bytes) -> None:
    d = paths.trace_dir()
    p = d / "decisions.jsonl"
    cap = _cap()
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    try:
        size = os.stat(p).st_size
    except FileNotFoundError:
        size = 0
        if not d.is_dir():
            paths.private_dir(d)
    if os.name == "nt":
        _append_windows(d, p, cap, line)
        return
    if size >= cap:
        _rotate(d, p, cap)
    fd = os.open(str(p), flags, 0o600)
    try:
        os.write(fd, line)
    finally:
        os.close(fd)


def _fail(e: BaseException) -> None:
    """The first failure of an hour, once, on the process's error stream."""
    global _failed_at
    try:
        now = time.time()
        if _failed_at and now - _failed_at < FAIL_EVERY_S:
            return
        _failed_at = now
        sys.stderr.write(f"aimost trace: decision log not written ({type(e).__name__}: {e}; {paths.trace_dir()})\n")
        sys.stderr.flush()
    except Exception:
        pass


def record(code: str, **fields: object) -> None:
    """Write one record. Never raises, never waits: a delivery must not depend on it (design D7). Fields: ``src``, ``role``,
    ``conn``, ``post``, ``thread``, ``channel``, ``from_``, ``sender``, ``line``, ``lines`` (first, last), ``why``,
    ``preview`` (the post's text; cut and redacted here), ``data`` (a flat dict of small values)."""
    try:
        if not enabled():
            return
        _append(fit(build(code, fields)))
    except Exception as e:
        _fail(e)


# ── reading ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def parse_at(s: object) -> Optional[float]:
    try:
        return datetime.fromisoformat(str(s)).timestamp()
    except ValueError:
        return None


def read_all(directory: Optional[Path] = None) -> List[dict]:
    """Every parseable record, oldest first (the rotated files first). Only reads: a missing directory is no records, a torn
    or foreign line costs that line."""
    d = Path(directory) if directory else paths.trace_dir()
    out: List[dict] = []
    for name in FILES:
        try:
            with open(d / name, "rb") as f:
                raw = f.read()
        except OSError:
            continue
        for chunk in raw.split(b"\n"):
            if not chunk.strip():
                continue
            try:
                r = json.loads(chunk.decode("utf-8", "replace"))
            except ValueError:
                continue
            if isinstance(r, dict) and "v" in r and isinstance(r.get("code"), str):
                out.append(r)
    return out


def select(recs: Iterable[dict], role: Optional[str] = None, post: Optional[str] = None, thread: Optional[str] = None,
           since: Optional[float] = None, conn: Optional[str] = None) -> List[dict]:
    """Filter by role (the record's role, or the role a thread route sent the post to), post id, thread id, connection and
    time (``since`` — epoch seconds)."""
    out = []
    for r in recs:
        d = r.get("data")
        if role and r.get("role") != role and (d.get("to") if isinstance(d, dict) else None) != role:
            continue
        if post and r.get("post") != post:
            continue
        if thread and r.get("thread") != thread:
            continue
        if conn and r.get("conn") != conn:
            continue
        if since is not None:
            t = parse_at(r.get("at"))
            if t is None or t < since:
                continue
        out.append(r)
    return out
