"""The one reader of Claude Code's directories (spec: delivery — "Everything the bridge reads from Claude Code's
directories ... SHALL be read by one module").

Here and nowhere else: where a session's transcript lives (``CLAUDE_CONFIG_DIR`` or ``~/.claude``), the title of a
session (read once, then incrementally), the newest session of a title (an index of every transcript's latest title,
read the same way), the first working directory a transcript records, the registry of live sessions, the tail of a
transcript, and the ``claude agents --json`` list. Hooks read through this module directly —
they never ask the discovered adapter, which an owner may replace (design D5, Q1).

Transcripts grow to hundreds of MB and the services have a memory cap: nothing here loads one whole — a title is
read as a stream (one line in memory), a tail is a seek, a cache keeps the offset read so far.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Callable, List, Optional, Tuple

from . import paths

TAIL_BYTES = 4 << 20   # how much of a transcript's end ``tail_lines`` reads


def root() -> Path:
    """Claude Code's configuration directory: ``CLAUDE_CONFIG_DIR``, else ``~/.claude``."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path(os.path.expanduser("~")) / ".claude")


def transcript_of(sid: str) -> Optional[Path]:
    """The path of a session's transcript (``projects/*/<id>.jsonl``), None — not found."""
    hits = sorted((root() / "projects").glob(f"*/{sid}.jsonl")) if sid else []
    return hits[0] if hits else None


def last_active(sid: str) -> Optional[int]:
    """When the session's transcript was last written (epoch seconds), None without a transcript."""
    tp = transcript_of(sid)
    try:
        return int(tp.stat().st_mtime) if tp else None
    except OSError:
        return None


# ── the titles ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def latest_title(p: Path, tail_bytes: Optional[int] = None) -> Optional[str]:
    """The last custom title recorded in a transcript (a rename appends a new record): the tail first; when the tail
    holds none, a line search for the title records only (``grep``, else a streaming scan) — memory stays at one line."""
    def last(lines) -> Optional[str]:
        title = None
        for line in lines:
            if '"custom-title"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if isinstance(rec, dict) and rec.get("type") == "custom-title" and rec.get("customTitle"):
                title = rec["customTitle"]
        return title
    try:
        t = last(tail_lines(p, tail_bytes))
        if t:
            return t
        try:
            with subprocess.Popen(["grep", "-aF", '"custom-title"', str(p)], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, errors="replace") as g:
                t = last(g.stdout)
            return t
        except FileNotFoundError:
            pass
        with open(p, encoding="utf-8", errors="replace") as f:
            return last(f)
    except OSError:
        return None


# The index of titles: per transcript ``[size, mtime, offset read, latest title]``. A lookup lists the transcripts (a
# stat each) and reads only the bytes appended since the offset — the tree (gigabytes) is read once, not per lookup.
# It is kept in memory and in a file next to the bridge's state, so a short-lived process starts from it too.
_index: dict = {"root": None, "files": {}, "saved": 0.0}
_index_lock = threading.Lock()


def index_file() -> Path:
    """Where the index of titles is kept: ``AIMOST_TITLE_INDEX``, else ``title-index.json`` in the state directory."""
    return Path(os.environ.get("AIMOST_TITLE_INDEX") or paths.state_dir() / "title-index.json")


def forget() -> None:
    """Drop the index held in memory (the file stays): the next lookup starts from the file, as a new process does."""
    with _index_lock:
        _index.update(root=None, files={}, saved=0.0)


def _load(base: str) -> None:
    files: dict = {}
    saved = 0.0
    try:
        f = index_file()
        d = json.loads(f.read_text())
        if isinstance(d, dict) and d.get("root") == base and isinstance(d.get("files"), dict):
            files = {k: v for k, v in d["files"].items() if isinstance(v, list) and len(v) == 4
                     and all(isinstance(x, (int, float)) for x in v[:3]) and (v[3] is None or isinstance(v[3], str))}
            saved = f.stat().st_mtime
    except (OSError, ValueError, TypeError):
        pass
    _index.update(root=base, files=files, saved=saved)


def _save() -> None:
    f = index_file()
    tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
    try:
        paths.private_dir(f.parent)
        tmp.write_text(json.dumps({"root": _index["root"], "files": _index["files"]}, separators=(",", ":")))
        os.replace(tmp, f)
        _index["saved"] = time.time()
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass


def titles() -> dict:
    """Every transcript's latest custom title: ``{path: [size, mtime, offset read, title or None]}``, brought up to date
    by reading only what was appended to each transcript since the last read; a transcript that got shorter is read
    again from its start, a removed one leaves. The file is rewritten when a title or the set of transcripts changed,
    else at most every ``AIMOST_TITLE_INDEX_SAVE_S`` seconds (60)."""
    base = root() / "projects"
    with _index_lock:
        if _index["root"] != str(base):
            _load(str(base))
        old = _index["files"]
        files: dict = {}
        moved = changed = False
        for p in sorted(base.glob("*/*.jsonl")) if base.is_dir() else []:
            k = str(p)
            try:
                st = p.stat()
            except OSError:
                continue
            e = old.get(k)
            if e is None or st.st_size < e[2]:
                e, changed = [0, 0.0, 0, None], True
            if st.st_size > e[2]:
                try:
                    got, off = title_since(k, e[2])
                except OSError:
                    continue
                if got and got != e[3]:
                    changed = True
                moved = moved or off != e[2]
                e = [st.st_size, st.st_mtime, off, got or e[3]]
            else:
                e = [st.st_size, st.st_mtime, e[2], e[3]]
            files[k] = e
        changed = changed or len(files) != len(old) or any(k not in files for k in old)
        _index["files"] = files
        try:
            every = float(os.environ.get("AIMOST_TITLE_INDEX_SAVE_S") or 60)
        except ValueError:
            every = 60.0
        if changed or (moved and time.time() - _index["saved"] >= every):
            _save()
        return dict(files)


def newest_titled(name: str) -> Optional[Path]:
    """The newest transcript whose LATEST title is ``name``: a session renamed away from it is not the role."""
    best = None
    for k, e in titles().items():
        if e[3] == name and (best is None or e[1] >= best[0]):   # a tie: the later path, as before
            best = (e[1], k)
    return Path(best[1]) if best else None


def title_since(path: str, off: int) -> Tuple[Optional[str], int]:
    """The last custom title in the transcript after byte ``off`` → (title or None, offset after the last whole line)."""
    title = None
    with open(path, "rb") as f:
        f.seek(off)
        for line in f:
            if not line.endswith(b"\n"):
                break  # a line being written: read it next time
            off += len(line)
            if b'"custom-title"' not in line:
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("type") == "custom-title" and rec.get("customTitle"):
                title = rec["customTitle"]
    return title, off


def title(sid: str) -> Optional[str]:
    """The last custom title of the session's transcript (``/rename``, ``claude -n``). Reading the whole transcript on
    every tool call is expensive, so the cache next to the inboxes keeps the title with the transcript's path and the
    offset read so far; a call reads only what was appended since. A shorter transcript is read again. The cache keeps
    the raw title: a rename to a free title must not bring back the previous role."""
    if not sid or not re.match(r"^[A-Za-z0-9-]{1,80}$", sid):
        return None
    cache = paths.inbox_dir() / ".names" / sid
    try:
        c = json.loads(cache.read_text())
        name, path, off = c["name"], c["path"], int(c["off"])
    except (OSError, ValueError, KeyError, TypeError):
        tp = transcript_of(sid)
        name, path, off = None, str(tp) if tp else None, 0
    if not path:
        return None
    try:
        size = os.path.getsize(path)
    except OSError:
        return name
    if size < off:
        name, off = None, 0
    if size > off:
        try:
            got, off = title_since(path, off)
        except OSError:
            return name       # the transcript rotated mid-read: the guard decides on the cached name, the call passes
        name = got or name
        if name and paths.inbox_dir().is_dir():
            # The hooks of one tool call run in parallel: each writes its own temporary file, the last rename wins.
            # The cache only saves reading, so a failed write must not fail the guard that asked for the name.
            tmp = cache.with_name(f"{cache.name}.{os.getpid()}.tmp")
            try:
                cache.parent.mkdir(exist_ok=True)
                tmp.write_text(json.dumps({"name": name, "path": path, "off": off}))
                os.replace(tmp, cache)
            except OSError:
                try:
                    tmp.unlink()
                except OSError:
                    pass
            else:
                # a hook killed between write and replace left its tmp forever — nobody else names or sweeps it
                for stale in cache.parent.glob(f"{cache.name}.*.tmp"):
                    try:
                        stale.unlink()
                    except OSError:
                        pass
    return name


# ── what a transcript holds ────────────────────────────────────────────────────────────────────────────────────────────
def file_has(p: Path, needle: str) -> bool:
    """Whether a (possibly huge) file contains the needle — without loading it: ``grep -qF``, else a streaming scan."""
    try:
        return subprocess.run(["grep", "-qF", needle, str(p)], capture_output=True, timeout=60).returncode == 0
    except FileNotFoundError:
        pass
    except subprocess.TimeoutExpired:
        return False
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            return any(needle in line for line in f)
    except OSError:
        return False


def tail_lines(p: Path, max_bytes: Optional[int] = None) -> List[str]:
    """The last lines of a (possibly huge) file, reading at most ``max_bytes`` from its end; the first, cut line is
    dropped when the read did not start at the beginning."""
    max_bytes = max_bytes or TAIL_BYTES
    with open(p, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - max_bytes))
        data = f.read()
    lines = data.decode("utf-8", errors="replace").splitlines()
    return lines[1:] if size > max_bytes and lines else lines


def tail_records(path: str, lines: int) -> List[dict]:
    """The last ``lines`` records of a transcript, parsed; broken lines are skipped; [] when it cannot be read."""
    try:
        raw = tail_lines(Path(path))
    except OSError:
        return []
    out = []
    for line in raw[-lines:]:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if isinstance(r, dict):
            out.append(r)
    return out


def first_cwd(p: Path, scan: int = 200, accept: Optional[Callable[[str], bool]] = None) -> Optional[str]:
    """The first working directory a transcript records (every record carries it), looking at its first ``scan`` lines;
    ``accept`` skips directories that do not qualify."""
    try:
        with open(p, encoding="utf-8", errors="replace") as f:
            for _, line in zip(range(scan), f):
                if '"cwd"' in line:
                    try:
                        cwd = json.loads(line).get("cwd")
                    except ValueError:
                        continue
                    if cwd and (accept is None or accept(cwd)):
                        return cwd
    except OSError:
        pass
    return None


def transcript_cwd(p: Path) -> Optional[str]:
    """The exact cwd recorded in a transcript; fall back to decoding the project directory name, which loses dashes
    (``-home-u-my-proj`` → ``/home/u/my/proj``)."""
    return first_cwd(p) or "/" + p.parent.name.lstrip("-").replace("-", "/")


# ── the registry of live sessions, the session list ────────────────────────────────────────────────────────────────────
def live_cwd(name: str) -> Optional[str]:
    """The start directory of a live session of that name, from the registry (``sessions/*.json``)."""
    for f in (root() / "sessions").glob("*.json"):
        try:
            s = json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if s.get("name") == name and s.get("cwd"):
            return s["cwd"]
    return None


def agents_list(binary: str, timeout: float = 20) -> Optional[list]:
    """``<binary> agents --json``; [] without Claude Code (only command wakes then), None if it did not answer."""
    try:
        r = subprocess.run([binary, "agents", "--json"], capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        return []
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None
    try:
        a = json.loads(r.stdout or "[]")
    except ValueError:
        return None
    return a if isinstance(a, list) else None
