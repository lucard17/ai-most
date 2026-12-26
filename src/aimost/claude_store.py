"""The one reader of Claude Code's directories (spec: delivery — "Everything the bridge reads from Claude Code's
directories ... SHALL be read by one module").

Here and nowhere else: where a session's transcript lives (under every Claude Code configuration directory the bridge
reads — ``CLAUDE_CONFIG_DIR`` or ``~/.claude``, and each provider folder's own ``<config>/providers/<provider>/claude``),
the title of a session (read once, then incrementally), the newest session of a title (an index of every transcript's
latest title, read the same way), the first working directory a transcript records, the registry of live sessions, the
tail of a transcript, and the ``claude agents --json`` list (asked of every directory, merged). Hooks read through this
module directly — they never ask the discovered adapter, which an owner may replace (design D5, Q1).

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
CONTINUED_TAIL = 64 * 1024   # how much of a transcript's end the ``continued-in`` record is looked for in


def root() -> Path:
    """Claude Code's configuration directory of this process: ``CLAUDE_CONFIG_DIR``, else ``~/.claude``."""
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path(os.path.expanduser("~")) / ".claude")


def main_root() -> Path:
    """The user's main Claude Code configuration directory, ``~/.claude`` (whatever ``CLAUDE_CONFIG_DIR`` says)."""
    return Path(os.path.expanduser("~")) / ".claude"


def providers_root() -> Path:
    """The provider folders' directory: ``$XDG_CONFIG_HOME/providers``, else ``~/.config/providers``."""
    xdg = os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config")
    return Path(xdg) / "providers"


def roots() -> List[Path]:
    """Every Claude Code configuration directory the bridge reads: this process's own (``CLAUDE_CONFIG_DIR`` or
    ``~/.claude``) first, then each provider folder's own (``<providers>/<provider>/claude`` existing directories) and
    the main ``~/.claude``, without duplicates. ``AIMOST_CLAUDE_CONFIG_DIRS`` (``os.pathsep``) replaces the list after
    the first (tests, isolation)."""
    out: List[Path] = [root()]
    env = os.environ.get("AIMOST_CLAUDE_CONFIG_DIRS")
    if env is not None:
        extra = [Path(os.path.expanduser(p)) for p in env.split(os.pathsep) if p]
    else:
        extra = []
        try:
            extra = sorted(p for p in providers_root().glob("*/claude") if p.is_dir())
        except OSError:
            extra = []
        extra.append(main_root())
    for p in extra:
        try:
            if p.is_dir() and all(os.path.realpath(p) != os.path.realpath(q) for q in out):
                out.append(p)
        except OSError:
            continue
    return out


def transcript_of(sid: str) -> Optional[Path]:
    """The path of a session's transcript (``projects/*/<id>.jsonl``) under any configuration directory the bridge
    reads; the most recently written copy when the same session id exists in several, None — not found."""
    if not sid:
        return None
    hits: List[Path] = []
    for r in roots():
        try:
            hits += sorted((r / "projects").glob(f"*/{sid}.jsonl"))
        except OSError:
            continue
    if not hits:
        return None
    if len(hits) == 1:
        return hits[0]

    def mtime(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return -1.0
    return max(hits, key=mtime)


def root_of_transcript(p: Path) -> Optional[str]:
    """The Claude Code configuration directory that holds the transcript ``p`` (``<root>/projects/<project>/<id>.jsonl``)
    among the directories the bridge reads, str; None — none of them."""
    try:
        resolved = Path(p).resolve()
    except OSError:
        return None
    for r in roots():
        try:
            if r.resolve() in resolved.parents:
                return str(r)
        except OSError:
            continue
    return None


def session_config_dir(name: str) -> Optional[str]:
    """The Claude Code configuration directory of the role's session: the directory whose session registry
    (``sessions/*.json``) lists a live session of that name, else the directory that holds the role's session
    transcript; None — no such session among the directories the bridge reads."""
    if not name:
        return None
    for r in roots():
        try:
            files = sorted((r / "sessions").glob("*.json"))
        except OSError:
            continue
        for f in files:
            try:
                s = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if isinstance(s, dict) and s.get("name") == name:
                return str(r)
    got = session_of(name)
    return root_of_transcript(got[0]) if got else None


CONFIG_DIR_VAR = "CLAUDE_CONFIG_DIR"


def session_env(name: str) -> dict:
    """The environment a launch or a message to the role's session needs besides the dispatcher's own: a session that
    lives in a configuration directory other than the main ``~/.claude`` is addressed in that directory
    (``CLAUDE_CONFIG_DIR``) — a launch environment that keeps only listed variables would lose the dispatcher's own
    one. {} — no session, or the main directory, which is the default."""
    try:
        cd = session_config_dir(name)
        if cd and os.path.realpath(cd) != os.path.realpath(str(main_root())):
            return {CONFIG_DIR_VAR: cd}
    except Exception:
        pass
    return {}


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
_indexes: dict = {}    # projects dir → {"files": {path: entry}, "saved": float} — one per Claude Code root
_index_lock = threading.Lock()
_STALE_TMP_S = 3600   # a temporary index file this old was left by a killed process
_continued_cache: dict = {}   # transcript path → ((size, mtime_ns), the continued-in session id or "")
_continued_lock = threading.Lock()


def _project_bases() -> List[str]:
    """``<root>/projects`` of every configuration directory the bridge reads."""
    return [str(r / "projects") for r in roots()]


def index_file(base: Optional[str] = None) -> Path:
    """Where the index of titles of the projects directory ``base`` (default: the root of this process) is kept:
    ``title-index-<hash of base>.json`` in ``AIMOST_TITLE_INDEX_DIR``, else in the state directory — each root its
    own file, so processes of two roots (``CLAUDE_CONFIG_DIR``) do not overwrite each other's index."""
    base = base or str(root() / "projects")
    d = Path(os.environ.get("AIMOST_TITLE_INDEX_DIR") or paths.state_dir())
    return d / f"title-index-{hashlib.sha256(base.encode()).hexdigest()[:12]}.json"


def forget() -> None:
    """Drop the index held in memory (the files stay): the next lookup starts from the files, as a new process does."""
    with _index_lock:
        _indexes.clear()
    with _continued_lock:
        _continued_cache.clear()


def _entry_ok(v: object) -> bool:
    def whole(x: object) -> bool:
        return isinstance(x, int) and not isinstance(x, bool) and x >= 0
    return (isinstance(v, list) and len(v) == 5 and whole(v[0]) and whole(v[2]) and whole(v[4])
            and isinstance(v[1], (int, float)) and not isinstance(v[1], bool) and (v[3] is None or isinstance(v[3], str)))


def _load(base: str, st: dict) -> None:
    files: dict = {}
    saved = 0.0
    try:
        f = index_file(base)
        d = json.loads(f.read_text())
        if isinstance(d, dict) and d.get("root") == base and isinstance(d.get("files"), dict):
            files = {k: v for k, v in d["files"].items() if _entry_ok(v)}   # a bad entry is read again, not trusted
            saved = f.stat().st_mtime
    except (OSError, ValueError, TypeError):
        pass
    st.update(files=files, saved=saved)


def _state(base: str) -> dict:
    """The in-memory index of one projects directory, loaded from its file on first use (callers hold the lock)."""
    st = _indexes.get(base)
    if st is None:
        st = _indexes[base] = {"files": {}, "saved": 0.0}
        _load(base, st)
    return st


def _save(base: str, st: dict) -> None:
    f = index_file(base)
    tmp = f.with_name(f"{f.name}.{os.getpid()}.tmp")
    try:
        paths.private_dir(f.parent)
        tmp.write_text(json.dumps({"root": base, "files": st["files"]}, separators=(",", ":")))
        paths.replace(tmp, f)
        st["saved"] = time.time()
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
    """Every transcript's latest custom title, across every configuration directory the bridge reads:
    ``{path: [size, mtime, offset read, title or None, inode]}``, brought up to date by reading only what was appended
    to each transcript since the last read; a transcript that got shorter or was replaced (another inode) is read
    again from its start, a removed one leaves, one that cannot be read is skipped for this lookup. Each root's file
    is rewritten when a title or the set of transcripts changed, else at most every ``AIMOST_TITLE_INDEX_SAVE_S``
    seconds (60)."""
    out: dict = {}
    with _index_lock:
        for base in _project_bases():
            st = _state(base)
            old = st["files"]
            files: dict = {}
            moved = changed = False
            b = Path(base)
            for p in sorted(b.glob("*/*.jsonl")) if b.is_dir() else []:
                k = str(p)
                try:
                    s = p.stat()
                except OSError:
                    continue
                e, c, m = _update(k, s, old.get(k))
                changed, moved = changed or c, moved or m
                if e is not None:
                    files[k] = e
            changed = changed or len(files) != len(old) or any(k not in files for k in old)
            st["files"] = files
            _maybe_save(base, st, changed, moved)
            out.update(files)
    return out


def _update(k: str, st: os.stat_result, e: Optional[list]) -> Tuple[Optional[list], bool, bool]:
    """One transcript's index entry brought up to date from its stat → (entry, a title or the file changed, the offset
    moved); the entry is the old one (None when there was none) when the appended bytes cannot be read."""
    old, changed = e, False
    reset = e is None or st.st_size < e[2] or st.st_ino != e[4]
    if reset:
        e, changed = [0, 0.0, 0, None, st.st_ino], True
    if st.st_size > e[2]:
        try:
            got, off, cont = title_since(k, e[2])
        except Exception:   # one transcript that cannot be read must not fail every lookup of every role
            return old, False, False
        _note_continued(k, st, cont, reset)
        return [st.st_size, st.st_mtime, off, got or e[3], st.st_ino], changed or bool(got and got != e[3]), off != e[2]
    return [st.st_size, st.st_mtime, e[2], e[3], st.st_ino], changed, False


def _note_continued(path: str, st: os.stat_result, cont: Optional[Tuple[str, int]], reset: bool) -> None:
    """Update the ``continued-in`` cache of a transcript the title index just read up to ``st.st_size``: ``cont`` is
    the last ``(session id, start offset)`` record read from the new bytes (None when there was none), or the cached
    record of this path when the file was not re-read. A record counts only while it starts within the last
    ``CONTINUED_TAIL`` bytes of the transcript."""
    key = (st.st_size, st.st_mtime_ns)
    with _continued_lock:
        old = _continued_cache.get(path)
    if cont is None and not reset and old is None:
        # the index saw only appended bytes after a restart (or forget()): it knows nothing of a record written
        # earlier, so it must not cache "" — continued_in() reads the tail instead
        with _continued_lock:
            _continued_cache.pop(path, None)
        return
    val, start = "", -1
    if cont is not None:
        val, start = cont
    elif old is not None:
        val, start = old[1], old[2]
    if not (start >= 0 and start >= st.st_size - CONTINUED_TAIL):
        val, start = "", -1
    with _continued_lock:
        _continued_cache[path] = (key, val, start)


def _maybe_save(base: str, st: dict, changed: bool, moved: bool) -> None:
    try:
        every = float(os.environ.get("AIMOST_TITLE_INDEX_SAVE_S") or 60)
    except ValueError:
        every = 60.0
    if changed or (moved and time.time() - st["saved"] >= every):
        _save(base, st)


def latest_titles(stats: List[Tuple[Path, os.stat_result]]) -> dict:
    """The latest title of just these transcripts, through the index: each is read only for what was appended since the
    index last read it (from its start when the index has not seen it), and the index keeps what was read — the other
    transcripts are neither listed nor read. ``{path: title or None}``; a transcript that cannot be read is left out."""
    out: dict = {}
    with _index_lock:
        for base in _project_bases():
            b = Path(base)
            mine = [(p, s) for p, s in stats if b in Path(p).parents]
            if not mine:
                continue
            st = _state(base)
            files = st["files"]
            changed = moved = False
            for p, s in mine:
                k = str(p)
                e, c, m = _update(k, s, files.get(k))
                if e is None or e is files.get(k):
                    continue                     # could not be read: no answer for it
                changed, moved = changed or c, moved or m
                files[k] = e
                out[k] = e[3]
            _maybe_save(base, st, changed, moved)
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


def session_map_file(base: Optional[str] = None) -> Path:
    """``session-map-<hash of the root>.json`` in ``AIMOST_SESSION_MAP_DIR``, else in the state directory — per Claude
    Code root, like the index of titles: a session id means something only under its own root. ``base`` is the root's
    projects directory; the root of this process by default."""
    base = base or str(root() / "projects")
    d = Path(os.environ.get("AIMOST_SESSION_MAP_DIR") or paths.state_dir())
    return d / f"session-map-{hashlib.sha256(base.encode()).hexdigest()[:12]}.json"


def _map_entry_ok(v: object) -> bool:
    return (isinstance(v, dict) and isinstance(v.get("sid"), str) and bool(v["sid"])
            and (v.get("cwd") is None or isinstance(v.get("cwd"), str))
            and isinstance(v.get("at"), (int, float)) and not isinstance(v.get("at"), bool))


def _read_map(f: Path) -> dict:
    """One root's map file, role → entry; a missing or corrupt file is an empty map, a bad entry is dropped."""
    try:
        d = json.loads(f.read_text())
    except (OSError, ValueError):
        return {}
    return {k: v for k, v in d.items() if isinstance(k, str) and _map_entry_ok(v)} if isinstance(d, dict) else {}


def session_map() -> dict:
    """The map, role → entry, over every configuration directory the bridge reads (a role found in several: its
    newest entry); a missing or corrupt file is an empty map (the next write replaces it), a bad entry is dropped."""
    out: dict = {}
    for base in _project_bases():
        for k, v in _read_map(session_map_file(base)).items():
            cur = out.get(k)
            if cur is None or v["at"] >= cur["at"]:
                out[k] = v
    return out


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
        f = session_map_file()
        m = _read_map(f)
        e = m.get(role)
        if e is not None and e["sid"] == sid:
            return False
        tp = Path(transcript) if transcript else transcript_of(sid)
        start = (first_cwd(tp) if tp else None) or cwd
        m[role] = {"sid": sid, "cwd": start, "at": time.time()}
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
    own: Optional[Tuple[Path, os.stat_result]] = None
    others: List[Tuple[Path, os.stat_result]] = []
    for base in _project_bases():
        b = Path(base)
        for p in sorted(b.glob("*/*.jsonl")) if b.is_dir() else []:
            try:
                st = p.stat()
            except OSError:
                continue
            if p.stem == e["sid"]:
                if own is None or st.st_mtime > own[1].st_mtime:   # the same id in two roots: the copy still written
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


def title_since(path: str, off: int) -> Tuple[Optional[str], int, Optional[Tuple[str, int]]]:
    """The last custom title in the transcript after byte ``off`` → (title or None, offset after the last whole line,
    the last ``continued-in`` record read as ``(session id, start offset)`` or None)."""
    title = None
    cont: Optional[Tuple[str, int]] = None
    with open(path, "rb") as f:
        f.seek(off)
        for line in f:
            if not line.endswith(b"\n"):
                break  # a line being written: read it next time
            start = off
            off += len(line)
            if b'"custom-title"' in line or b'"continued-in"' in line:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(rec, dict):
                    continue
                if rec.get("type") == "custom-title" and isinstance(rec.get("customTitle"), str) \
                        and rec["customTitle"]:
                    title = rec["customTitle"]
                if rec.get("type") == "continued-in":
                    cont = (str(rec.get("continuedInSessionId") or ""), start)
    return title, off, cont


def title(sid: str, transcript: Optional[str] = None) -> Optional[str]:
    """The last custom title of the session's transcript (``/rename``, ``claude -n``). Reading the whole transcript on
    every tool call is expensive, so the cache next to the inboxes keeps the title with the transcript's path and the
    offset read so far; a call reads only what was appended since. A shorter transcript is read again. The cache keeps
    the raw title: a rename to a free title must not bring back the previous role. With ``transcript`` the title is
    of that file: a cache of another path is dropped, and a file that cannot be read has no title."""
    if not sid or not re.match(r"^[A-Za-z0-9-]{1,80}$", sid):
        return None
    cache = paths.inbox_dir() / ".names" / sid
    tp = transcript_of(sid)   # the newest copy across the configuration directories: a moved one is followed
    want = str(transcript) if transcript else (str(tp) if tp else None)
    try:
        c = json.loads(cache.read_text())
        name, path, off = c["name"], c["path"], int(c["off"])
    except (OSError, ValueError, KeyError, TypeError):
        name, path, off = None, want, 0
    if want is not None and path != want:
        name, path, off = None, want, 0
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
            got, off, _cont = title_since(path, off)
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


def continued_in(path: Path) -> str:
    """The session id the conversation was continued in: the last ``continued-in`` record at the tail of the
    transcript (only the last ``CONTINUED_TAIL`` bytes are read — a transcript can be hundreds of megabytes); "" when
    there is none. The answer is cached per path and read again when the file's size or modification time changes: a
    live session's transcript grows and its record appears later."""
    p = str(path)
    try:
        st = os.stat(p)
    except OSError:
        return ""
    key = (st.st_size, st.st_mtime_ns)
    with _continued_lock:
        c = _continued_cache.get(p)
    if c is not None and c[0] == key:
        return c[1]
    val, at = "", -1
    start = max(0, st.st_size - CONTINUED_TAIL)
    try:
        with open(p, "rb") as f:
            f.seek(start)
            raw = f.read()
    except OSError:
        raw = b""
    off = start
    for chunk in raw.split(b"\n"):
        line_start = off
        off += len(chunk) + 1
        if line_start == start and start > 0:
            continue  # the first line is cut by the window
        if b'"continued-in"' not in chunk:
            continue
        try:
            rec = json.loads(chunk.decode("utf-8", "replace"))
        except ValueError:
            continue
        if isinstance(rec, dict) and rec.get("type") == "continued-in":
            val, at = str(rec.get("continuedInSessionId") or ""), line_start
    with _continued_lock:
        _continued_cache[p] = (key, val, at)
    return val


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
def _pid_alive(pid: object, proc_start: object = None) -> bool:
    """Whether the process ``pid`` runs now; a Linux pid reused by another process (``proc_start`` differs from
    ``/proc/<pid>/stat``) counts as gone."""
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= 0:
        return False
    if os.name == "nt":
        from . import winexec
        return winexec.pid_alive(pid)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass   # exists, not ours
    if proc_start and os.path.isdir("/proc"):
        try:
            with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
                after = f.read().rsplit(")", 1)[1].split()
            if len(after) > 19 and after[19].isdigit() and after[19] != str(proc_start):
                return False
        except (OSError, IndexError):
            pass
    return True


def messaging_socket(sid: str) -> Optional[str]:
    """The peer-messaging socket of the live session ``sid`` from the harness's session registry
    (``<config>/sessions/*.json``): the newest ``updatedAt`` record whose process is alive (a stale record left by a
    killed session is skipped), or None when no live record names that session or it has no socket."""
    if not sid:
        return None
    best = None   # (updatedAt, socket)
    for r in roots():
        try:
            files = sorted((r / "sessions").glob("*.json"))
        except OSError:
            continue
        for f in files:
            try:
                s = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if not isinstance(s, dict) or s.get("sessionId") != sid:
                continue
            sock = s.get("messagingSocketPath")
            if not isinstance(sock, str) or not sock or not _pid_alive(s.get("pid"), s.get("procStart")):
                continue
            at = s.get("updatedAt")
            at = float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) else 0.0
            if best is None or at >= best[0]:
                best = (at, sock)
    return best[1] if best else None


def live_cwd(name: str) -> Optional[str]:
    """The start directory of a live session of that name, from the registries (``sessions/*.json``) of every
    configuration directory the bridge reads."""
    for r in roots():
        try:
            files = sorted((r / "sessions").glob("*.json"))
        except OSError:
            continue
        for f in files:
            try:
                s = json.loads(f.read_text())
            except (OSError, ValueError):
                continue
            if s.get("name") == name and s.get("cwd"):
                return s["cwd"]
    return None


def agents_list(binary: str, timeout: float = 20) -> Optional[list]:
    """``<binary> agents --json`` asked of every configuration directory the bridge reads (each with its own
    ``CLAUDE_CONFIG_DIR``), the rows merged into one list; [] without Claude Code (only command wakes then), None when
    a query did not answer."""
    out: list = []
    deadline = time.monotonic() + timeout   # the timeout bounds the whole list, not each query
    for r in roots():
        left = deadline - time.monotonic()
        if left <= 0:
            return None
        from .adapters.claude import clean_env   # late: the adapter imports this module
        env = dict(clean_env(), CLAUDE_CONFIG_DIR=str(r))
        try:
            res = subprocess.run([binary, "agents", "--json"], capture_output=True, text=True, timeout=left, env=env)
        except FileNotFoundError:
            return []
        except (OSError, subprocess.TimeoutExpired):
            return None
        if res.returncode != 0:
            return None
        try:
            a = json.loads(res.stdout or "[]")
        except ValueError:
            return None
        if not isinstance(a, list):
            return None
        out += a
    return out
