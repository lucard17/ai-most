"""PROTOTYPE (proto/bot-post-ttl): bot posts that do not pile up in the chat.

One pass of the edge deletes a bot's post when either is true:

- **expired** — the post carries ``<prefix>_expires_at`` (ms) in its props and that moment has passed
  (``aimost post --expire 1d`` writes it);
- **marked** — a person who may (the bot's owner, the edge owner, a login in ``EDGE_POST_TRASHERS``) put 🗑️
  (``wastebasket``) on it, and the reaction is still there and at least ``EDGE_POST_TRASH_GRACE_MIN`` minutes old.

Never: a person's post, the edge account's own post (its own hygiene keeps those), a pinned post, a post of the admin
log channel, a root whose thread has a reply by a person (the server deletes a root with its replies). The pass runs
from the sweep once every ``EDGE_POST_EXPIRE_EVERY_H`` hours (0 — only on demand) and on ``/post expire``; it reads the
bots' channels back ``EDGE_POST_SCAN_D`` days. Every deletion is a journal line; each pass is one edge log line with
the counts, and the journal keeps the pass too.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
from typing import Dict, List, Optional

from aimost.names import P

TRASH = "wastebasket"                   # 🗑️
EXPIRES = P("expires_at")
EVERY_H = 24                            # EDGE_POST_EXPIRE_EVERY_H: the sweep's pass this often; 0 — on demand only
GRACE_MIN = 720                         # EDGE_POST_TRASH_GRACE_MIN: a 🗑️ must stand this long (12 h) before the pass
SCAN_D = 30                             # EDGE_POST_SCAN_D: how far back the pass reads the bots' channels
ACTION = "post-expire"


def _ms(a) -> int:
    return int(a.clock() * 1000)


def _human(ms: int) -> str:
    s = max(0, ms // 1000)
    if s < 3600:
        return f"{max(1, s // 60)} min"
    if s < 86400:
        return f"{s // 3600} h"
    return f"{s // 86400} d"


def _bots(a) -> Dict[str, dict]:
    """The bots whose posts may go: owned by a person (not a plugin, not the server's own ``system-bot``)."""
    out = {}
    for b in a._live_bots():
        if b.get("username") == "system-bot" or "." in str(b.get("owner_id") or ""):
            continue
        out[b["user_id"]] = b
    return out


def _channels(a, bots: Dict[str, dict]) -> Dict[str, dict]:
    log = a.env.get("EDGE_ADMIN_LOG_CHANNEL", "").strip()
    out = {}
    for bid in bots:
        try:
            for c in a.api("GET", f"/users/{bid}/channels") or []:
                if c.get("id") != log and not c.get("delete_at"):
                    out[c["id"]] = c
        except urllib.error.HTTPError as e:
            a._log(f"admin: post-expire: channels of @{bots[bid].get('username')}: {a.api_error(e)}")
    return out


def _posts(a, cid: str, since: int) -> List[dict]:
    out, page = [], 0
    while page < 50:
        got = a.api("GET", f"/channels/{cid}/posts?page={page}&per_page=200") or {}
        posts = [got["posts"][i] for i in got.get("order") or [] if i in (got.get("posts") or {})]
        out += [p for p in posts if p.get("create_at", 0) >= since]
        if len(posts) < 200 or (posts and posts[-1].get("create_at", 0) < since):
            return out
        page += 1
    return out


def _reactions(a, p: dict) -> List[dict]:
    r = (p.get("metadata") or {}).get("reactions")
    if r is None and p.get("has_reactions"):
        r = a.api("GET", f"/posts/{p['id']}/reactions") or []
    return [x for x in (r or []) if x.get("emoji_name") == TRASH]


def trashers(a) -> List[str]:
    return [x.strip().lstrip("@").lower() for x in a.env.get("EDGE_POST_TRASHERS", "").split(",") if x.strip()]


def scan(a) -> Dict[str, list]:
    """What the pass would do now → {go, wait, ignored, never}; each item {post, bot, channel, why}. Reads only."""
    a.action = ACTION
    now = _ms(a)
    grace = int(a.setting("EDGE_POST_TRASH_GRACE_MIN", GRACE_MIN) * 60_000)
    since = now - int(a.setting("EDGE_POST_SCAN_D", SCAN_D) * 86_400_000)
    me = a.edge.me()
    bots = _bots(a)
    edge_owner = a.edge.edge_owner_id()
    names: Dict[str, str] = {}

    def login(uid: str) -> str:
        if uid not in names:
            try:
                names[uid] = (a.api("GET", f"/users/{uid}") or {}).get("username") or uid
            except Exception:
                names[uid] = uid
        return names[uid]

    out: Dict[str, list] = {"go": [], "wait": [], "ignored": [], "never": []}
    for cid, ch in _channels(a, bots).items():
        posts = _posts(a, cid, since)
        for p in posts:
            uid = p.get("user_id")
            props = p.get("props") or {}
            exp = props.get(EXPIRES)
            marks = _reactions(a, p)
            if not (type(exp) is int or marks) or p.get("delete_at"):
                continue
            item = {"post": p["id"], "channel": ch.get("display_name") or ch.get("name") or cid,
                    "bot": (bots.get(uid) or {}).get("username") or login(uid),
                    "text": " ".join((p.get("message") or "").split())[:60]}
            if uid == me:
                out["never"].append(dict(item, why="the edge's own post — its own hygiene keeps those"))
                continue
            if uid not in bots:
                out["never"].append(dict(item, why=f"a person's post (@{login(uid)}) — never deleted"))
                continue
            if p.get("is_pinned"):
                out["never"].append(dict(item, why="pinned — never deleted; unpin it first"))
                continue
            if not p.get("root_id"):           # the listing's reply_count can be stale: the thread is read
                thread = list(((a.api("GET", f"/posts/{p['id']}/thread") or {}).get("posts") or {}).values())
                people = sorted({login(r["user_id"]) for r in thread
                                 if r.get("id") != p["id"] and r.get("user_id") not in bots})
                if people:
                    out["never"].append(dict(item, why="its thread has replies by people (" +
                                             ", ".join("@" + x for x in people) + ") — the server would take them too"))
                    continue
            if type(exp) is int and now >= exp:
                out["go"].append(dict(item, why=f"expired {_human(now - exp)} ago"))
                continue
            owner = bots[uid].get("owner_id")
            ok = [m for m in marks if m.get("user_id") in (owner, edge_owner)
                  or login(m.get("user_id", "")).lower() in trashers(a)]
            for m in marks:
                if m not in ok:
                    out["ignored"].append(dict(item, why=f"🗑️ by @{login(m.get('user_id', ''))} — not the bot's owner, "
                                                         "the edge owner or EDGE_POST_TRASHERS"))
            if ok:
                m = min(ok, key=lambda x: x.get("create_at", 0))
                age = now - int(m.get("create_at") or now)
                who = "@" + login(m["user_id"])
                if age >= grace:
                    out["go"].append(dict(item, why=f"🗑️ by {who} {_human(age)} ago"))
                else:
                    out["wait"].append(dict(item, why=f"🗑️ by {who} {_human(age)} ago — goes after {_human(grace)}, "
                                                      "remove the reaction to keep it"))
            elif type(exp) is int:
                out["wait"].append(dict(item, why=f"expires in {_human(exp - now)}"))
    a.action = None
    return out


def _link(a, pid: str) -> str:
    from aimost.edgecmds import site_url
    base = getattr(a, "_site", None)
    if base is None:
        base = a._site = site_url(a.edge)
    return f"[{pid[:6]}]({base}/_redirect/pl/{pid})" if base else f"`{pid}`"


def report(a, plan: Dict[str, list], done: Optional[Dict[str, int]] = None) -> str:
    """The text of a dry run (``done`` None) or of a pass."""
    head = (f"**Post expiry — {'pass' if done is not None else 'dry run'}**: "
            + (f"deleted {done['deleted']}, failed {done['failed']}" if done is not None
               else f"{len(plan['go'])} would go now, nothing deleted"))
    week = _ms(a) - 7 * 86_400_000
    gone = sum(1 for r in a._journal_records()
               if r.get("action") == ACTION and r.get("result") == "deleted" and int(r.get("at") or 0) >= week)
    lines = [head + f" · deleted in the last 7 days: {gone}"]
    for key, title in (("go", "Deleted" if done is not None else "Would go now"), ("wait", "Not yet"),
                       ("ignored", "Ignored 🗑️"), ("never", "Never")):
        if plan[key]:
            lines.append(f"\n**{title}** ({len(plan[key])})")
            lines += [f"- {_link(a, x['post'])} @{x['bot']} in {x['channel']}: {x['why']} — “{x['text']}”"
                      for x in plan[key][:40]]
    return "\n".join(lines)


def run(a, by: str, dry: bool) -> str:
    """One pass (or its dry run) → its report text."""
    return _run(a, by, dry)[0]


def _run(a, by: str, dry: bool):
    """Scan, then delete what goes — each deletion a journal line, the pass one log line. → (text, counts)."""
    plan = scan(a)
    done = {"deleted": 0, "failed": 0}
    if dry:
        return report(a, plan), done
    for x in plan["go"]:
        a.action = ACTION
        try:
            post = a.api("GET", f"/posts/{x['post']}") or {}
            a.api("DELETE", f"/posts/{x['post']}")
            done["deleted"] += 1
            a.journal(action=ACTION, by=by, post=x["post"], bot=x["bot"], channel=post.get("channel_id"),
                      why=x["why"], message=(post.get("message") or "")[:2000], result="deleted")
        except Exception as e:
            done["failed"] += 1
            a.journal(action=ACTION, by=by, post=x["post"], bot=x["bot"], why=x["why"],
                      result=f"failed: {a.api_error(e) if isinstance(e, urllib.error.HTTPError) else type(e).__name__}")
        finally:
            a.action = None
    a.journal(action=ACTION + "-pass", by=by, result="pass", **done, waiting=len(plan["wait"]), ignored=len(plan["ignored"]),
              never=len(plan["never"]))
    a._log(f"admin: post-expire pass by {by}: deleted {done['deleted']}, failed {done['failed']}, "
           f"waiting {len(plan['wait'])}, ignored 🗑️ {len(plan['ignored'])}")
    _save_last(a)
    return report(a, plan, done), done


def _last_file(a) -> str:
    return os.path.join(a.state, "post-expire.json")


def _save_last(a) -> None:
    try:
        os.makedirs(a.state, exist_ok=True)
        with open(_last_file(a), "w", encoding="utf-8") as f:
            json.dump({"at": a.clock()}, f)
    except OSError:
        pass


def due(a) -> int:
    """The sweep's pass: once every ``EDGE_POST_EXPIRE_EVERY_H`` hours, counted from the last pass on disk (a restart
    of the edge does not run it again). → the number deleted, -1 — not due."""
    every = a.setting("EDGE_POST_EXPIRE_EVERY_H", EVERY_H)
    if every <= 0:
        return -1
    try:
        with open(_last_file(a), encoding="utf-8") as f:
            at = float((json.load(f) or {}).get("at") or 0)
    except (OSError, ValueError, AttributeError):
        at = 0.0
    if at and a.clock() - at < every * 3600:
        return -1
    if not at:                                  # the first start: the clock begins now, the first pass a period later
        _save_last(a)
        return -1
    return _run(a, "sweep", dry=False)[1]["deleted"]
