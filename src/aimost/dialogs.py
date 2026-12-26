"""The dialog database (spec: dialogs): who a role talks with in which chat thread, why, and what was said.

One SQLite file per state directory, ``<state>/dialogs.sqlite`` (mode 0600, WAL), shared by the roles of that directory.
Writers are the inbox (a chat event, after it was appended) and ``aimost post`` (after a post went out); readers are
``aimost dialog`` and the reason rule of ``aimost post``.

A write never raises into its caller and waits for the database at most ``BUSY_MS``: a failure is swallowed and named on
standard error at most once an hour, like the decision log's. ``AIMOST_DIALOGS=0`` turns the database off.

Tables (design D2): ``dialogs`` — one per connection and thread; ``role_dialogs`` — a role's part in it (reason, state,
how it began); ``members`` — who was seen there; ``messages`` — in and out, keyed per role and direction, with full-text
search (``messages_fts``) where the local SQLite has FTS5, else ``LIKE``.
"""

from __future__ import annotations

import hashlib
import os
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Iterable, List, Optional, Tuple

from . import paths, trace

SCHEMA = 1
BUSY_MS = 200
TEXT_MAX = 4000
TITLE_MAX = 200
WHY_MAX = 300
FAIL_EVERY_S = 3600
KINDS = ("message", "question", "answer", "reaction", "command")
OPENED_BY = ("post", "reply", "event", "backfill")

_failed_at = 0.0
failures = 0                                # writes that failed in this process (``backfill`` reports them)

_TABLES = """
CREATE TABLE IF NOT EXISTS dialogs(id INTEGER PRIMARY KEY AUTOINCREMENT, conn TEXT NOT NULL, thread TEXT NOT NULL,
    channel TEXT, channel_type TEXT, channel_name TEXT, title TEXT, created_at TEXT NOT NULL, last_at TEXT NOT NULL,
    UNIQUE(conn, thread));
CREATE TABLE IF NOT EXISTS role_dialogs(dialog_id INTEGER NOT NULL, role TEXT NOT NULL, why TEXT, opened_by TEXT NOT NULL,
    state TEXT NOT NULL, closed_at TEXT, close_note TEXT, last_in_at TEXT, last_out_at TEXT,
    PRIMARY KEY(dialog_id, role));
CREATE TABLE IF NOT EXISTS members(dialog_id INTEGER NOT NULL, who TEXT NOT NULL, kind TEXT NOT NULL, role TEXT,
    first_at TEXT, last_at TEXT, PRIMARY KEY(dialog_id, who));
CREATE TABLE IF NOT EXISTS messages(id INTEGER PRIMARY KEY AUTOINCREMENT, dialog_id INTEGER NOT NULL, role TEXT NOT NULL,
    dir TEXT NOT NULL, key TEXT NOT NULL, post TEXT, who TEXT, kind TEXT, at TEXT NOT NULL, text TEXT,
    UNIQUE(role, dir, key));
CREATE INDEX IF NOT EXISTS messages_post ON messages(post);
"""

_FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS messages_fts USING fts5(text, content='messages', content_rowid='id');
CREATE TRIGGER IF NOT EXISTS messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO messages_fts(rowid, text) VALUES (new.id, new.text); END;
CREATE TRIGGER IF NOT EXISTS messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, text) VALUES ('delete', old.id, old.text); END;
CREATE TRIGGER IF NOT EXISTS messages_au AFTER UPDATE OF text ON messages BEGIN
    INSERT INTO messages_fts(messages_fts, rowid, text) VALUES ('delete', old.id, old.text);
    INSERT INTO messages_fts(rowid, text) VALUES (new.id, new.text); END;
"""


class Unavailable(Exception):
    """The database is off, newer than this code, or cannot be opened."""


def enabled() -> bool:
    return os.environ.get("AIMOST_DIALOGS") != "0"


def path() -> Path:
    return paths.state_dir() / "dialogs.sqlite"


def reset() -> None:
    """Forget the failure memo (tests)."""
    global _failed_at, failures
    _failed_at, failures = 0.0, 0


def now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _fail(e: BaseException) -> None:
    """The first failure of an hour, once, on the process's error stream."""
    global _failed_at, failures
    failures += 1
    try:
        now = time.time()
        if _failed_at and now - _failed_at < FAIL_EVERY_S:
            return
        _failed_at = now
        sys.stderr.write(f"aimost dialogs: dialog database not written ({type(e).__name__}: {e}; {path()})\n")
        sys.stderr.flush()
    except Exception:
        pass


def clean(text: object, limit: int = TEXT_MAX) -> str:
    """Redacted like the decision log, cut to ``limit`` characters."""
    return trace.redact("" if text is None else str(text))[:limit]


def title_of(text: object) -> str:
    return clean(str(text or "").strip().split("\n", 1)[0], TITLE_MAX)


def in_key(e: dict) -> str:
    """An incoming message's key: its kind, post id, sender and text — and its time only when it has no post id."""
    parts = [str(e.get("kind") or ""), str(e.get("post") or ""), str(e.get("from") or ""), str(e.get("text") or "")]
    if not e.get("post"):
        parts.append(str(e.get("at") or ""))
    return hashlib.sha256("\x1f".join(parts).encode("utf-8", "replace")).hexdigest()[:32]


# ── the connection ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _open(write: bool) -> sqlite3.Connection:
    """A connection; for a write the file and its schema are created. Raises ``Unavailable`` when off or newer."""
    if not enabled():
        raise Unavailable("off (AIMOST_DIALOGS=0)")
    p = path()
    if write and not p.exists():
        paths.private_dir(p.parent)
        os.close(os.open(str(p), os.O_CREAT | os.O_RDWR, 0o600))
    if not write and not p.exists():
        raise FileNotFoundError(str(p))
    db = sqlite3.connect(str(p), timeout=BUSY_MS / 1000.0, isolation_level=None)
    try:
        db.row_factory = sqlite3.Row
        db.execute(f"PRAGMA busy_timeout={BUSY_MS}")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA:
            if write:
                raise Unavailable(f"schema {version} is newer than this code knows ({SCHEMA}) — read only")
            return db
        if write and version < SCHEMA:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(_TABLES)
            try:
                db.executescript(_FTS)
            except sqlite3.OperationalError:
                pass                        # no FTS5 in this SQLite: search falls back to LIKE
            db.execute(f"PRAGMA user_version={SCHEMA}")
        if write and os.name != "nt":
            for f in (p, Path(str(p) + "-wal"), Path(str(p) + "-shm")):
                try:
                    if f.exists() and f.stat().st_mode & 0o077:
                        os.chmod(f, 0o600)
                except OSError:
                    pass
        return db
    except BaseException:
        db.close()
        raise


def _has_fts(db: sqlite3.Connection) -> bool:
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='messages_fts'").fetchone())


# ── writing ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _dialog(db: sqlite3.Connection, conn: str, thread: str, at: str) -> int:
    db.execute("INSERT OR IGNORE INTO dialogs(conn, thread, created_at, last_at) VALUES (?,?,?,?)",
               (conn, thread, at, at))
    return db.execute("SELECT id FROM dialogs WHERE conn=? AND thread=?", (conn, thread)).fetchone()["id"]


def _touch(db: sqlite3.Connection, did: int, at: str, channel: str = "", channel_type: str = "", channel_name: str = "",
           title: str = "", server: bool = False) -> None:
    """After a message was added: the last activity never goes back; the channel the chat server named (``server``)
    replaces what an incoming event guessed, an incoming event only fills what is empty."""
    keep = "COALESCE(?, {0})" if server else "COALESCE({0}, ?)"
    db.execute("UPDATE dialogs SET last_at=MAX(last_at, ?), title=COALESCE(title, ?), "
               f"channel={keep.format('channel')}, channel_type={keep.format('channel_type')}, "
               f"channel_name={keep.format('channel_name')} WHERE id=?",
               (at, title or None, channel or None, channel_type or None, channel_name or None, did))


def _member(db: sqlite3.Connection, did: int, who: str, kind: str, role: str, at: str) -> None:
    if not who:
        return
    db.execute("INSERT OR IGNORE INTO members(dialog_id, who, kind, role, first_at, last_at) VALUES (?,?,?,?,?,?)",
               (did, who, kind, role or None, at, at))
    db.execute("UPDATE members SET last_at=? WHERE dialog_id=? AND who=?", (at, did, who))


def _message(db: sqlite3.Connection, did: int, role: str, dir_: str, key: str, post: str, who: str, kind: str, at: str,
             text: str) -> bool:
    cur = db.execute("INSERT OR IGNORE INTO messages(dialog_id, role, dir, key, post, who, kind, at, text) "
                     "VALUES (?,?,?,?,?,?,?,?,?)", (did, role, dir_, key, post or None, who or None, kind or None, at,
                                                    text))
    return cur.rowcount > 0


def record_in(role: str, e: dict, opened_by: str = "event") -> bool:
    """Write an incoming chat event (live: marked ``src: chat``; backfill: ``opened_by="backfill"`` takes unmarked ones
    too). → whether a message was added. Never raises."""
    try:
        if not enabled() or not isinstance(e, dict) or e.get("kind") not in KINDS:
            return False
        if not e.get("thread") or not e.get("via"):
            return False
        if opened_by != "backfill" and e.get("src") != "chat":
            return False
        if opened_by == "backfill" and (e.get("src") not in (None, "chat") or (not e.get("src") and e.get("role") == "peer")):
            return False                    # a peer's `aimost inbox put` (marked, or from before the mark) is not chat
        at = str(e.get("at") or now_iso())
        conn, thread, post = str(e["via"]), str(e["thread"]), str(e.get("post") or "")
        chan = str(e.get("channel") or "")
        text = clean(e.get("text"))
        db = _open(True)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                did = _dialog(db, conn, thread, at)
                added = _message(db, did, role, "in", in_key(e), post, str(e.get("from") or ""), str(e["kind"]), at,
                                 text)
                if not added:
                    return False
                # an event names a channel, not its type ("dm" for a command even in a channel): the type comes only
                # from the chat server, with an outgoing post
                _touch(db, did, at, channel_name=chan if chan != "dm" else "",
                       title=title_of(e.get("text")) if post and post == thread else "")
                _member(db, did, str(e.get("from") or ""), str(e.get("role") or "person"), "", at)
                rd = db.execute("SELECT state FROM role_dialogs WHERE dialog_id=? AND role=?", (did, role)).fetchone()
                if rd is None:
                    db.execute("INSERT INTO role_dialogs(dialog_id, role, opened_by, state, last_in_at) "
                               "VALUES (?,?,?,?,?)", (did, role, opened_by, "open", at))
                elif opened_by == "backfill":
                    db.execute("UPDATE role_dialogs SET last_in_at=MAX(COALESCE(last_in_at, ''), ?) "
                               "WHERE dialog_id=? AND role=?", (at, did, role))
                else:                       # a new message opens a closed dialog again; its note stays
                    db.execute("UPDATE role_dialogs SET state='open', last_in_at=MAX(COALESCE(last_in_at, ''), ?) "
                               "WHERE dialog_id=? AND role=?",
                               (at, did, role))
                return True
        finally:
            db.close()
    except Exception as x:
        _fail(x)
        return False


def record_out(role: str, conn: str, thread: str, post: str, text: str, *, why: str = "", channel: str = "",
               channel_type: str = "", channel_name: str = "", who: str = "", kind: str = "post") -> bool:
    """Write an outgoing post of ``aimost post`` (its first post id, its full text). Keeps a closed dialog closed; a
    reason is stored only when the role's part has none yet. Never raises."""
    try:
        if not enabled() or not (conn and thread and post):
            return False
        at = now_iso()
        db = _open(True)
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                did = _dialog(db, conn, thread, at)
                if not _message(db, did, role, "out", post, post, who or role, kind, at, clean(text)):
                    return False
                _touch(db, did, at, channel, channel_type, channel_name, title_of(text) if post == thread else "",
                       server=True)
                _member(db, did, who or role, "role", role, at)
                rd = db.execute("SELECT why FROM role_dialogs WHERE dialog_id=? AND role=?", (did, role)).fetchone()
                why = clean(why, WHY_MAX) if why else ""
                if rd is None:
                    db.execute("INSERT INTO role_dialogs(dialog_id, role, why, opened_by, state, last_out_at) "
                               "VALUES (?,?,?,?,?,?)", (did, role, why or None, "post" if why else "reply", "open", at))
                else:
                    db.execute("UPDATE role_dialogs SET last_out_at=?, why=COALESCE(why, ?) WHERE dialog_id=? AND role=?",
                               (at, why or None, did, role))
                return True
        finally:
            db.close()
    except Exception as x:
        _fail(x)
        return False


def update_text(role: str, conn: str, post: str, text: str) -> bool:
    """An edited post: the stored text of the role's outgoing message with that post id, when the database has it."""
    try:
        if not enabled() or not path().exists():
            return False
        db = _open(True)
        try:
            with db:
                cur = db.execute("UPDATE messages SET text=? WHERE role=? AND dir='out' AND post=? AND dialog_id IN "
                                 "(SELECT id FROM dialogs WHERE conn=?)", (clean(text), role, post, conn))
                return cur.rowcount > 0
        finally:
            db.close()
    except Exception as x:
        _fail(x)
        return False


# ── reading ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _find(db: sqlite3.Connection, ident: str, conn: str = "") -> List[sqlite3.Row]:
    """Dialogs a thread id names: the root's id, or any recorded message's post id."""
    q = ("SELECT DISTINCT d.* FROM dialogs d LEFT JOIN messages m ON m.dialog_id = d.id "
         "WHERE (d.thread = ? OR m.post = ?)" + (" AND d.conn = ?" if conn else ""))
    return db.execute(q, (ident, ident) + ((conn,) if conn else ())).fetchall()


def has_dialog(role: str, conn: str, ident: str) -> Optional[bool]:
    """Whether the role has a dialog with the thread ``ident`` (its root or any recorded post id) on ``conn``; None —
    the database is off or cannot be read (the reason rule then keeps only its structural part)."""
    if not enabled():
        return None
    try:
        db = _open(not path().exists())     # a missing file is made now: if it cannot be, the database is unreadable
        try:
            for d in _find(db, ident, conn):
                if db.execute("SELECT 1 FROM role_dialogs WHERE dialog_id=? AND role=?", (d["id"], role)).fetchone():
                    return True
            return False
        finally:
            db.close()
    except Exception:
        return None


class Ambiguous(Exception):
    pass


def reader() -> Optional[sqlite3.Connection]:
    """A connection to read, or None when there is no database yet. Raises ``Unavailable`` when off."""
    if not enabled():
        raise Unavailable("off (AIMOST_DIALOGS=0)")
    if not path().exists():
        return None
    return _open(False)


def _roles_clause(roles: Optional[Iterable[str]], col: str = "rd.role") -> Tuple[str, tuple]:
    if roles is None:
        return "", ()
    roles = list(roles)
    return f" AND {col} IN ({','.join('?' * len(roles))})", tuple(roles)


def _ts(s: object) -> float:
    try:
        return datetime.fromisoformat(str(s)).timestamp()
    except (TypeError, ValueError):
        return 0.0


def since_ts(when: str) -> Optional[float]:
    """``30m``, ``36h``, ``7d`` back from now, or an ISO date or time; None — not understood."""
    w = (when or "").strip()
    if w[:-1].isdigit() and w[-1:] in ("m", "h", "d"):
        return time.time() - int(w[:-1]) * {"m": 60, "h": 3600, "d": 86400}[w[-1]]
    try:
        d = datetime.fromisoformat(w)
    except ValueError:
        return None
    return d.timestamp()


def _members(db: sqlite3.Connection, did: int) -> List[str]:
    return [r["who"] for r in db.execute("SELECT who FROM members WHERE dialog_id=? ORDER BY first_at, who", (did,))]


def _dialog_obj(db: sqlite3.Connection, r: sqlite3.Row) -> dict:
    n = db.execute("SELECT COUNT(*) FROM messages WHERE dialog_id=? AND role=?", (r["dialog_id"], r["role"])).fetchone()[0]
    last = max((x for x in (r["last_in_at"], r["last_out_at"]) if x), key=_ts, default=r["last_at"])
    return {"type": "dialog", "role": r["role"], "conn": r["conn"], "thread": r["thread"], "channel": r["channel"],
            "channel_type": r["channel_type"], "channel_name": r["channel_name"], "title": r["title"], "why": r["why"],
            "opened_by": r["opened_by"], "state": r["state"], "closed_at": r["closed_at"], "note": r["close_note"],
            "members": _members(db, r["dialog_id"]), "messages": n, "created_at": r["created_at"], "last_at": last}


_DIALOG_SELECT = ("SELECT d.*, rd.dialog_id, rd.role, rd.why, rd.opened_by, rd.state, rd.closed_at, rd.close_note, "
                  "rd.last_in_at, rd.last_out_at FROM role_dialogs rd JOIN dialogs d ON d.id = rd.dialog_id WHERE 1=1")


def list_dialogs(db: sqlite3.Connection, roles: Optional[Iterable[str]], state: str = "open", since: Optional[float] = None,
                 conn: str = "") -> List[dict]:
    """The roles' dialogs (``roles`` None — every role), the latest activity first."""
    w, args = _roles_clause(roles)
    q = _DIALOG_SELECT + w
    if state in ("open", "closed"):
        q += " AND rd.state = ?"
        args += (state,)
    if conn:
        q += " AND d.conn = ?"
        args += (conn,)
    out = [_dialog_obj(db, r) for r in db.execute(q, args)]
    if since is not None:
        out = [d for d in out if _ts(d["last_at"]) >= since]
    return sorted(out, key=lambda d: _ts(d["last_at"]), reverse=True)


def find_dialog(db: sqlite3.Connection, roles: Optional[Iterable[str]], ident: str, conn: str = "") -> List[dict]:
    """The roles' parts in the dialog a thread id names. Raises ``Ambiguous`` when two connections share the id."""
    found = _find(db, ident, conn)
    if len({d["conn"] for d in found}) > 1:
        raise Ambiguous(f"thread {ident} is known on connections {', '.join(sorted({d['conn'] for d in found}))} — "
                        "say which with --conn")
    out = []
    for d in found:
        w, args = _roles_clause(roles)
        for r in db.execute(_DIALOG_SELECT + " AND d.id = ?" + w, (d["id"],) + args):
            out.append(_dialog_obj(db, r))
    return out


def _msg_obj(r: sqlite3.Row) -> dict:
    return {"type": "message", "id": r["id"], "role": r["role"], "conn": r["conn"], "thread": r["thread"],
            "dir": r["dir"], "post": r["post"], "who": r["who"], "kind": r["kind"], "at": r["at"], "text": r["text"]}


_MSG_SELECT = "SELECT m.*, d.conn, d.thread FROM messages m JOIN dialogs d ON d.id = m.dialog_id WHERE 1=1"


def messages(db: sqlite3.Connection, role: str, conn: str, thread: str, last: int = 0) -> List[dict]:
    rows = db.execute(_MSG_SELECT + " AND m.role = ? AND d.conn = ? AND d.thread = ? ORDER BY m.id", (role, conn, thread))
    out = [_msg_obj(r) for r in rows]
    return out[-last:] if last > 0 else out


def search(db: sqlite3.Connection, roles: Optional[Iterable[str]], words: str, limit: int = 20) -> List[dict]:
    """Messages of the roles' dialogs that hold every word, newest first: FTS5 where it is, else ``LIKE``."""
    terms = [t for t in words.split() if t]
    if not terms:
        return []
    w, args = _roles_clause(roles, "m.role")
    if _has_fts(db):
        match = " ".join('"' + t.replace('"', '""') + '"' for t in terms)
        q = _MSG_SELECT + " AND m.id IN (SELECT rowid FROM messages_fts WHERE messages_fts MATCH ?)" + w
        params = (match,) + args
    else:
        q = _MSG_SELECT + "".join(" AND m.text LIKE ? ESCAPE '\\'" for _ in terms) + w
        params = tuple("%" + t.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%" for t in terms) + args
    q += " ORDER BY m.id DESC LIMIT ?"
    return [_msg_obj(r) for r in db.execute(q, params + (limit,))]


def log(db: sqlite3.Connection, roles: Optional[Iterable[str]], since_id: int, limit: int = 0) -> List[dict]:
    """Messages with an id above ``since_id``, in id order (ids are never reused: a reader keeps its cursor)."""
    w, args = _roles_clause(roles, "m.role")
    q = _MSG_SELECT + " AND m.id > ?" + w + " ORDER BY m.id"
    params: tuple = (since_id,) + args
    if limit > 0:
        q += " LIMIT ?"
        params += (limit,)
    return [_msg_obj(r) for r in db.execute(q, params)]


def close(role: str, conn: str, thread: str, note: str = "") -> bool:
    """Close the role's part in a dialog, with a note; raises on failure (a command, not a delivery)."""
    db = _open(True)
    try:
        with db:
            cur = db.execute("UPDATE role_dialogs SET state='closed', closed_at=?, close_note=? WHERE role=? AND "
                             "dialog_id=(SELECT id FROM dialogs WHERE conn=? AND thread=?)",
                             (now_iso(), clean(note, WHY_MAX) if note else None, role, conn, thread))
            return cur.rowcount > 0
    finally:
        db.close()


def roles_known(db: sqlite3.Connection) -> List[str]:
    return [r[0] for r in db.execute("SELECT DISTINCT role FROM role_dialogs ORDER BY role")]
