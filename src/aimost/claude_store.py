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

import contextlib
import hashlib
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
# The index of titles: per transcript ``[size, mtime, offset read, latest title, inode]``. A lookup lists the
# transcripts (a stat each) and reads only the bytes appended since the offset — the tree (gigabytes) is read once, not
# per lookup. It is kept in memory and in a file per Claude Code root next to the bridge's state, so a short-lived
# process starts from it too.
_index: dict = {"root": None, "files": {}, "saved": 0.0}
_index_lock = threading.Lock()
_STALE_TMP_S = 3600   # a temporary index file this old was left by a killed process


def index_file() -> Path:
    """Where the index of the current root is kept: ``title-index-<hash of the root>.json`` in
    ``AIMOST_TITLE_INDEX_DIR``, else in the state directory — each root its own file, so processes of two roots
    (``CLAUDE_CONFIG_DIR``) do not overwrite each other's index."""
    base = str(root() / "projects")
    d = Path(os.environ.get("AIMOST_TITLE_INDEX_DIR") or paths.state_dir())
    return d / f"title-index-{hashlib.sha256(base.encode()).hexdigest()[:12]}.json"


def forget() -> None:
    """Drop the index held in memory (the file stays): the next lookup starts from the file, as a new process does."""
    with _index_lock:
        _index.update(root=None, files={}, saved=0.0)


def _entry_ok(v: object) -> bool:
    def whole(x: object) -> bool:
        return isinstance(x, int) and not isinstance(x, bool) and x >= 0
    return (isinstance(v, list) and len(v) == 5 and whole(v[0]) and whole(v[2]) and whole(v[4])
            and isinstance(v[1], (int, float)) and not isinstance(v[1], bool) and (v[3] is None or isinstance(v[3], str)))


def _load(base: str) -> None:
    files: dict = {}
    saved = 0.0
    try:
        f = index_file()
        d = json.loads(f.read_text())
        if isinstance(d, dict) and d.get("root") == base and isinstance(d.get("files"), dict):
            files = {k: v for k, v in d["files"].items() if _entry_ok(v)}   # a bad entry is read again, not trusted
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
        paths.replace(tmp, f)
        _index["saved"] = time.time()
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        return
    for stale in f.parent.glob(f"{f.name}.*.tmp"):   # a process killed between write and replace left it
        try:
            if time.time() - stale.stat().st_mtime > _STALE_TMP_S:
                stale.unlink()
        except OSError:
            pass


def titles() -> dict:
    """Every transcript's latest custom title: ``{path: [size, mtime, offset read, title or None, inode]}``, brought up
    to date by reading only what was appended to each transcript since the last read; a transcript that got shorter or
    was replaced (another inode) is read again from its start, a removed one leaves, one that cannot be read is skipped
    for this lookup. The file is rewritten when a title or the set of transcripts changed, else at most every
    ``AIMOST_TITLE_INDEX_SAVE_S`` seconds (60)."""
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
            e, c, m = _update(k, st, old.get(k))
            changed, moved = changed or c, moved or m
            if e is not None:
                files[k] = e
        changed = changed or len(files) != len(old) or any(k not in files for k in old)
        _index["files"] = files
        _maybe_save(changed, moved)
        return dict(files)


def _update(k: str, st: os.stat_result, e: Optional[list]) -> Tuple[Optional[list], bool, bool]:
    """One transcript's index entry brought up to date from its stat → (entry, a title or the file changed, the offset
    moved); the entry is the old one (None when there was none) when the appended bytes cannot be read."""
    old, changed = e, False
    if e is None or st.st_size < e[2] or st.st_ino != e[4]:
        e, changed = [0, 0.0, 0, None, st.st_ino], True
    if st.st_size > e[2]:
        try:
            got, off = title_since(k, e[2])
        except Exception:   # one transcript that cannot be read must not fail every lookup of every role
            return old, False, False
        return [st.st_size, st.st_mtime, off, got or e[3], st.st_ino], changed or bool(got and got != e[3]), off != e[2]
    return [st.st_size, st.st_mtime, e[2], e[3], st.st_ino], changed, False


def _maybe_save(changed: bool, moved: bool) -> None:
    try:
        every = float(os.environ.get("AIMOST_TITLE_INDEX_SAVE_S") or 60)
    except ValueError:
        every = 60.0
    if changed or (moved and time.time() - _index["saved"] >= every):
        _save()


def latest_titles(stats: List[Tuple[Path, os.stat_result]]) -> dict:
    """The latest title of just these transcripts, through the index: each is read only for what was appended since the
    index last read it (from its start when the index has not seen it), and the index keeps what was read — the other
    transcripts are neither listed nor read. ``{path: title or None}``; a transcript that cannot be read is left out."""
    base = root() / "projects"
    out: dict = {}
    with _index_lock:
        if _index["root"] != str(base):
            _load(str(base))
        files = _index["files"]
        changed = moved = False
        for p, st in stats:
            k = str(p)
            e, c, m = _update(k, st, files.get(k))
            if e is None or e is files.get(k):
                continue                     # could not be read: no answer for it
            changed, moved = changed or c, moved or m
            files[k] = e
            out[k] = e[3]
        _maybe_save(changed, moved)
    return out


def newest_titled(name: str) -> Optional[Path]:
    """The newest transcript whose LATEST title is ``name``: a session renamed away from it is not the role."""
    best = None
    for k, e in titles().items():
        if e[3] == name and (best is None or e[1] >= best[0]):   # a tie: the later path, as before
            best = (e[1], k)
    return Path(best[1]) if best else None


# ── the map of roles ───────────────────────────────────────────────────────────────────────────────────────────────────
# One entry per role — ``{"sid", "cwd", "at"}``: the session that last ran a hook of the bridge under the role, the
# directory it started in, and when the entry was written. A hook run writes it only when the id or the directory
# changed, so a role's closed session is found by reading one transcript, not the whole tree; the lookup checks the
# entry against the transcripts, so a stale entry costs a fallback, never a wrong session.
_memo: Optional[dict] = None   # role → lookup, inside ``one_pass``


def session_map_file() -> Path:
    """``session-map-<hash of the root>.json`` in ``AIMOST_SESSION_MAP_DIR``, else in the state directory — per Claude
    Code root, like the index of titles: a session id means something only under its own root."""
    base = str(root() / "projects")
    d = Path(os.environ.get("AIMOST_SESSION_MAP_DIR") or paths.state_dir())
    return d / f"session-map-{hashlib.sha256(base.encode()).hexdigest()[:12]}.json"


def _map_entry_ok(v: object) -> bool:
    return (isinstance(v, dict) and isinstance(v.get("sid"), str) and bool(v["sid"])
            and (v.get("cwd") is None or isinstance(v.get("cwd"), str))
            and isinstance(v.get("at"), (int, float)) and not isinstance(v.get("at"), bool))


def session_map() -> dict:
    """The map, role → entry; a missing or corrupt file is an empty map (the next write replaces it), a bad entry is
    dropped."""
    try:
        d = json.loads(session_map_file().read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and _map_entry_ok(v)} if isinstance(d, dict) else {}


def note_role(role: str, sid: str, transcript: Optional[str] = None, cwd: Optional[str] = None) -> bool:
    """Record that session ``sid`` runs under ``role`` → True when the entry was written. Only a session whose latest
    title is the role writes (read incrementally by ``title``, which keeps the title cache current for the lookup): a
    child that inherited ``AIMOST_ROLE`` or a session renamed away never overwrites the role's entry. The directory is
    the one the session started in (the transcript's first ``cwd``, else ``cwd``) — a hook's own directory follows every
    ``cd`` — read only when the id differs from the stored one, so a hook run of the role's own session writes nothing.
    The write is atomic (a temporary file, then a rename). Two sessions writing at once may lose one entry: the map
    then has no entry or an older one, which the lookup's checks reject or the next hook run rewrites — a lost write
    costs a lookup among all transcripts, never a wrong session. Never raises: a hook must not fail over the map."""
    try:
        if not role or not sid or title(sid) != role:   # the cache path the hooks and the lookup share
            return False
        m = session_map()
        e = m.get(role)
        if e is not None and e["sid"] == sid:
            return False
        tp = Path(transcript) if transcript else transcript_of(sid)
        start = (first_cwd(tp) if tp else None) or cwd
        m[role] = {"sid": sid, "cwd": start, "at": time.time()}
        f = session_map_file()
        tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
        try:
            paths.private_dir(f.parent)
            tmp.write_text(json.dumps(m, separators=(",", ":")))
            paths.replace(tmp, f)
        except OSError:
            try:
                tmp.unlink()
            except OSError:
                pass
            return False
        for stale in f.parent.glob(f"{f.name}.*.tmp"):   # a hook killed between write and replace left it
            try:
                if time.time() - stale.stat().st_mtime > _STALE_TMP_S:
                    stale.unlink()
            except OSError:
                pass
        return True
    except Exception:
        return False


def _slack() -> float:
    try:
        return max(0.0, float(os.environ.get("AIMOST_SESSION_MAP_SLACK_S") or 2))
    except ValueError:
        return 2.0


def _from_map(name: str) -> Optional[Tuple[Path, Optional[str]]]:
    """The map's entry for ``name`` as (transcript, directory) when it is still the role's session: its transcript
    exists and its latest title is ``name`` (read through ``title``, which the hooks keep read up to the end), and no
    other transcript changed after the entry or after that transcript, whichever is earlier (less
    ``AIMOST_SESSION_MAP_SLACK_S``, 2 s, for a file clock coarser than the wall clock), has ``name`` as its latest
    title; one of those that cannot be read counts as having it. None — not taken."""
    e = session_map().get(name)
    if e is None:
        return None
    base = root() / "projects"
    own: Optional[Tuple[Path, os.stat_result]] = None
    others: List[Tuple[Path, os.stat_result]] = []
    for p in sorted(base.glob("*/*.jsonl")) if base.is_dir() else []:
        try:
            st = p.stat()
        except OSError:
            continue
        if p.stem == e["sid"] and own is None:
            own = (p, st)
        else:
            others.append((p, st))
    if own is None or title(e["sid"], str(own[0])) != name:
        return None
    since = min(e["at"], own[1].st_mtime) - _slack()
    rivals = [(p, st) for p, st in others if p.stem != e["sid"] and st.st_mtime > since]
    got = latest_titles(rivals)
    if len(got) < len(rivals) or any(t == name for t in got.values()):
        return None
    return own[0], e["cwd"]


@contextlib.contextmanager
def one_pass():
    """Inside it a role is looked up once: a dispatcher pass asks for the same role from admission and from ``find``."""
    global _memo
    outer, _memo = _memo, ({} if _memo is None else _memo)
    try:
        yield
    finally:
        _memo = outer


def session_of(name: str) -> Optional[Tuple[Path, Optional[str]]]:
    """The role's session as (transcript, the directory it started in or None — unknown): the map's entry when it is
    still the role's (``_from_map``), else the newest transcript whose latest title is ``name`` among all."""
    memo = _memo   # this pass's: a lookup still running in an abandoned thread must not fill the next pass's
    if memo is not None and name in memo:
        return memo[name]
    got = _from_map(name)
    if got is None:
        p = newest_titled(name)
        got = (p, None) if p else None
    if memo is not None:
        memo[name] = got
    return got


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
            if isinstance(rec, dict) and rec.get("type") == "custom-title" and isinstance(rec.get("customTitle"), str) \
                    and rec["customTitle"]:
                title = rec["customTitle"]
    return title, off


def title(sid: str, transcript: Optional[str] = None) -> Optional[str]:
    """The last custom title of the session's transcript (``/rename``, ``claude -n``). Reading the whole transcript on
    every tool call is expensive, so the cache next to the inboxes keeps the title with the transcript's path and the
    offset read so far; a call reads only what was appended since. A shorter transcript is read again. The cache keeps
    the raw title: a rename to a free title must not bring back the previous role. With ``transcript`` the title is
    of that file: a cache of another path is dropped, and a file that cannot be read has no title."""
    if not sid or not re.match(r"^[A-Za-z0-9-]{1,80}$", sid):
        return None
    cache = paths.inbox_dir() / ".names" / sid
    try:
        c = json.loads(cache.read_text())
        name, path, off = c["name"], c["path"], int(c["off"])
    except (OSError, ValueError, KeyError, TypeError):
        tp = transcript_of(sid)
        name, path, off = None, str(tp) if tp else None, 0
    if transcript and path != str(transcript):
        name, path, off = None, str(transcript), 0
    if not path:
        return None
    try:
        size = os.path.getsize(path)
    except OSError:
        return None if transcript else name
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
                paths.replace(tmp, cache)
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
