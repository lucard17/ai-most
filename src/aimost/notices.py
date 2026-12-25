"""Owner notices — the service direct messages the bridge sends the owner on its own account: a session waiting for a
person, a wake registry that does not load or carries unknown fields, nobody to wake a role, wake-failure alerts,
ambiguous sessions, a role that could not start, an unread reminder (status spec, delivery spec).

One notice is one post in the owner's direct message, keyed by its cause: repeating the same cause edits that post
(``PUT /posts/{id}/patch``), it does not send a new DM every time the dispatcher tells it again. When the cause passes the
caller closes the notice and the post is deleted; a notice whose cause still stands (or whose close failed) is deleted by
its term, ``AIMOST_NOTICE_TTL_H`` hours (24 by default; a value that is not a positive number reads as 24).
A notice is posted by the role's own bot when it has one, else by the connection's relay bot with the relay's first
line ``from session <role> · via relay <bot>``; the state remembers the posting bot's user id, so a renamed bot still
deletes its post.

State — ``<state>/notices.json`` (0600, under a file lock), key → `{post, channel, via, role, uid, sig, at, updated,
sha, closing, tried}`. ``tell`` creates or edits a notice; ``close`` and ``close_prefix`` delete posts when the cause
passes; ``sweep`` deletes expired notices (and retries a failed delete after ``RETRY_S``). API failures are logged and
never break the caller's pass; the notice stays for the next try.

Not touched here: direct messages of people, discussions of questions, confirmations and questions cards, and posts of
people — those are content, not notices. The edge's post-expiry pass reads channels only and is not used for these DMs.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
import time
import urllib.error
from pathlib import Path
from typing import Dict, Iterator, List, Optional

from . import connections, mattermost, oslock, paths

STATE = "notices.json"
RETRY_S = 600.0        # a failed close waits this long before the sweep (or another close) tries again
DEFAULT_TTL_H = 24.0


class NoticeError(Exception):
    """A notice could not be posted or deleted: no bot can speak, or no token can reach its own post."""


def log(msg: str) -> None:
    sys.stderr.write("aimost notices: " + msg + "\n")


def state_file() -> Path:
    return paths.state_dir() / STATE


def ttl_s() -> float:
    """``AIMOST_NOTICE_TTL_H`` in seconds; positive hours, 24 by default."""
    raw = os.environ.get("AIMOST_NOTICE_TTL_H", "")
    try:
        hours = float(raw) if raw != "" else DEFAULT_TTL_H
    except ValueError:
        hours = 0.0
    if hours <= 0:
        hours = DEFAULT_TTL_H
    return hours * 3600.0


def _read(p: Path) -> dict:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(p: Path, st: dict) -> None:
    paths.private_dir(paths.state_dir())
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    os.chmod(tmp, 0o600)
    paths.replace(tmp, p)


@contextlib.contextmanager
def _locked() -> Iterator[dict]:
    paths.private_dir(paths.state_dir())
    p = state_file()
    with open(str(p) + ".lock", "w") as fd:
        oslock.flock(fd, oslock.LOCK_EX)
        st = _read(p)
        before = json.dumps(st, ensure_ascii=False, sort_keys=True)
        try:
            yield st
        finally:
            after = json.dumps(st, ensure_ascii=False, sort_keys=True)
            if after != before:
                _save(p, st)


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:24]


def _signed(sig: str, text: str) -> str:
    return sig + "\n" + text if sig else text


def _identity(via: str, role: str, conns: Optional[Dict[str, dict]] = None):
    """(connection, token, bot user id, signature line) of a role's own bot, else its connection's relay bot."""
    conns = connections.connections() if conns is None else conns
    c = conns.get(via)
    if not c:
        raise NoticeError(f"no connection {via!r}")
    own = connections.bot(c, role) if role else None
    sig, relay = "", ""
    tok = own
    if not tok:
        tok = connections.relay(c, role) if role else None
        if not tok:
            raise NoticeError(f"{role!r} has no bot in connection {c['NAME']} and no relay can post for it")
        relay = (c.get("RELAY") or "").strip()
    me = mattermost.api(c, "GET", "/users/me", token=tok)
    if relay:
        sig = f"from session {role} · via relay {me.get('username') or relay}"
    return c, tok, str(me["id"]), sig


def _record_token(rec: dict):
    """(connection, token) of the bot that posted the notice; follows a renamed bot by its user id."""
    conns = connections.connections()
    c = conns.get(rec.get("via") or "")
    if not c:
        return None, None
    role = rec.get("role") or ""
    tried = [t for t in (connections.bot(c, role), connections.relay(c, role)) if t]
    uid = str(rec.get("uid") or "")
    for t in tried:
        try:
            if not uid or str(mattermost.api(c, "GET", "/users/me", token=t).get("id")) == uid:
                return c, t
        except Exception:
            continue
    if uid:
        for t in connections.bots(c).values():
            try:
                if str(mattermost.api(c, "GET", "/users/me", token=t).get("id")) == uid:
                    return c, t
            except Exception:
                continue
    return None, None


def _delete_post(rec: dict) -> None:
    c, tok = _record_token(rec)
    if not c or not tok:
        raise NoticeError(f"no bot token to delete notice {rec.get('post')!r}")
    try:
        mattermost.api(c, "DELETE", f"/posts/{rec['post']}", token=tok)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise


def _try_close(st: dict, key: str, now: float, respect_pause: bool = True) -> bool:
    rec = st[key]
    if respect_pause and rec.get("closing") and now - float(rec.get("tried") or 0.0) < RETRY_S:
        return False
    try:
        _delete_post(rec)
        st.pop(key, None)
        return True
    except NoticeError as e:
        log(f"{key}: {e} — forgotten")
        st.pop(key, None)
        return False
    except Exception as e:
        rec["closing"] = True
        rec["tried"] = now
        log(f"{key}: delete failed: {type(e).__name__}: {e}")
        return False


def _create(st: dict, key: str, text: str, via: str, role: str, now: float, conns: Dict[str, dict]) -> dict:
    c, tok, uid, sig = _identity(via, role, conns)
    owner = (c.get("OWNER") or "").strip()
    if not owner:
        raise NoticeError(f"connection {c['NAME']} has no OWNER")
    owner_id = mattermost.api(c, "GET", f"/users/username/{owner}", token=tok)["id"]
    channel = mattermost.api(c, "POST", "/channels/direct", [uid, owner_id], token=tok)["id"]
    props = {"agent": role}
    if sig:
        props["relay"] = (c.get("RELAY") or "").strip()
    post = mattermost.api(c, "POST", "/posts", {"channel_id": channel, "message": _signed(sig, text), "props": props},
                          token=tok)
    rec = {"post": post["id"], "channel": post.get("channel_id") or channel, "via": c["NAME"], "role": role,
           "uid": uid, "sig": sig, "at": now, "updated": now, "sha": _sha(text)}
    st[key] = rec
    return rec


def tell(key: str, text: str, *, via: str, role: str, now: Optional[float] = None) -> dict:
    """Create or edit the owner notice ``key``. The same text is a no-op; a changed text edits the same post; a notice
    past its term is deleted and its post recreated. Raises ``NoticeError`` (or the chat's HTTP error) on failure."""
    now = time.time() if now is None else now
    conns = connections.connections()
    with _locked() as st:
        rec = st.get(key)
        if rec:
            expired = now - float(rec.get("at") or now) >= ttl_s()
            if expired:
                if not _try_close(st, key, now):
                    if key in st:
                        raise NoticeError(f"could not replace expired notice {key!r}: its post is still there")
                rec = None
            elif rec.get("sha") == _sha(text) and not rec.get("closing"):
                return dict(rec)
            elif rec.get("sha") == _sha(text) and rec.get("closing"):
                rec["closing"] = False
                rec.pop("tried", None)
                return dict(rec)
            else:
                c, tok = _record_token(rec)
                if not c or not tok:
                    raise NoticeError(f"no bot token to edit notice {key!r}")
                try:
                    mattermost.api(c, "PUT", f"/posts/{rec['post']}/patch", {"message": _signed(rec.get("sig") or "", text)},
                                   token=tok)
                except urllib.error.HTTPError as e:
                    if e.code != 404:
                        raise
                    st.pop(key, None)
                else:
                    rec["sha"], rec["updated"], rec["closing"] = _sha(text), now, False
                    rec.pop("tried", None)
                    return dict(rec)
        return dict(_create(st, key, text, via, role, now, conns))


def close(key: str, *, now: Optional[float] = None) -> bool:
    """Delete the notice ``key`` and forget it. True when it is gone (or was absent); False when it has to be retried."""
    now = time.time() if now is None else now
    if key not in _read(state_file()):
        return True
    with _locked() as st:
        if key not in st:
            return True
        return _try_close(st, key, now)


def close_prefix(prefix: str, *, now: Optional[float] = None) -> int:
    """Close every notice whose key starts with ``prefix``; returns how many posts went."""
    now = time.time() if now is None else now
    if not any(k.startswith(prefix) for k in _read(state_file())):
        return 0
    done = 0
    with _locked() as st:
        for key in sorted(k for k in st if k.startswith(prefix)):
            if _try_close(st, key, now):
                done += 1
    return done


def keys(prefix: str = "") -> List[str]:
    """The keys of the notices kept now (including one whose delete is waiting for a retry)."""
    return sorted(k for k in _read(state_file()) if k.startswith(prefix))


def sweep(now: Optional[float] = None) -> int:
    """Delete expired notices and retry failed deletes; returns how many posts went."""
    now = time.time() if now is None else now
    if not _read(state_file()):
        return 0
    done = 0
    with _locked() as st:
        for key in sorted(st):
            rec = st[key]
            expired = now - float(rec.get("at") or now) >= ttl_s()
            if not (rec.get("closing") or expired):
                continue
            if _try_close(st, key, now):
                done += 1
    return done
