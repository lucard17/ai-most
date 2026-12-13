"""Bot posts that do not pile up in the chat (admin spec: "Bot posts expire").

A post of a bot owned by a person gets a term from one of two sources, the stronger first:

- **its own expiry** — ``<prefix>_expires_at`` (ms) in its props (``aimost post --expire 1d``);
- **a rule of its channel** for its kind — ``<prefix>_post_kind`` in its props (``aimost post --kind mr``; none is
  ``discussion``), set by ``/post expire rule <kind> <duration|off>`` and kept by the edge in ``post-rules.json`` with
  the time it was set; ``EDGE_POST_RULES_DEFAULT`` (``status=1d,mr=3d``; empty by default) applies where a channel has no
  rule of that kind, from the time the edge first saw it (``post-defaults.json``). A rule never reaches back: its term
  counts from the later of the post's creation and the rule's time.

No term — the post stays. A post with a term carries the edge's countdown: ⏳ and a keycap digit of the whole days left
(``one`` … ``nine``; in the last day ``zero``; ten days or more — ⏳ alone), renewed on every pass. A term deletes a post
only when the post already carries the edge's ⏳ 0️⃣ from an earlier pass, so where the edge account is not a member of the
channel nothing goes. A person who may (the bot's owner, the edge owner, a user id in ``EDGE_POST_TRASHERS``) puts ♾️
(``infinity``): the post leaves the term for good and the edge takes its countdown off; ♾️ wins over 🗑️. The same
people mark a post with 🗑️ (``wastebasket``): it goes once the reaction has stood ``EDGE_POST_TRASH_GRACE_MIN`` minutes
(720), term or not.

Never: a person's post, the edge account's own post, a pinned post, the admin log channel, a direct or group message, a
root whose thread has a reply by anyone but its own bot and the edge account (the server deletes a root with its
replies). Each post is read again with its reactions and thread right before its delete; a post that changed is skipped.

The whole mechanism is off until ``EDGE_POST_EXPIRE=on``; a channel is switched off by ``/post expire channel off``. The
pass runs from the sweep once every ``EDGE_POST_EXPIRE_EVERY_H`` hours (24; 0 — only on demand) and on
``/post expire --now``; one pass at a time. It reads the bots' channels back ``EDGE_POST_SCAN_DAYS`` days (30), at most
``EDGE_POST_SCAN_PAGES`` pages of 200 posts a channel (50). The first pass with the switch off after a pass with it on
takes the edge's countdowns off and nothing else. Every deletion is a journal line with the post's text and the texts of
the thread replies the server takes with it; each pass one journal and one log line.
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
from typing import Dict, List, Optional, Tuple

from aimost.names import P

TRASH = "wastebasket"                   # 🗑️ — delete
KEEP = "infinity"                       # ♾️ — keep for good (not 📌: the chat's own "pin" is another thing)
COUNT = "hourglass_flowing_sand"        # ⏳ — the edge's countdown
DIGITS = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine")
EDGE_MARKS = (COUNT,) + DIGITS
EXPIRES = P("expires_at")
KIND = P("post_kind")
KINDS = ("status", "mr", "report", "discussion")
DEFAULT_KIND = "discussion"
EVERY_H = 24                            # EDGE_POST_EXPIRE_EVERY_H: the sweep's pass this often; 0 — on demand only
GRACE_MIN = 720                         # EDGE_POST_TRASH_GRACE_MIN: a 🗑️ must stand this long before the pass
SCAN_DAYS = 30                          # EDGE_POST_SCAN_DAYS: how far back the pass reads the bots' channels
SCAN_PAGES = 50                         # EDGE_POST_SCAN_PAGES: pages of 200 posts the pass reads in one channel at most
_PASS_LOCK = threading.Lock()           # one pass at a time: `/post expire --now` and the sweep's pass never overlap


def spawn(job) -> None:
    """``/post expire --now | --dry-run`` runs off the request thread (tests run it inline)."""
    threading.Thread(target=job, name="aimost-post-expire", daemon=True).start()
DAY_MS = 86_400_000
ACTION = "post-expire"
DURATION = re.compile(r"(\d+(?:\.\d+)?)([mhd])")
MESSAGE_MAX = 15000                     # the chat server takes 16383 characters in a post: a report stops before
_ID = re.compile(r"[a-z0-9]{26}")


def duration_ms(text: str) -> Optional[int]:
    """``3d`` / ``12h`` / ``30m`` → ms; None — not a duration above zero."""
    m = DURATION.fullmatch((text or "").strip().lower())
    if not m or not float(m.group(1)) > 0:
        return None
    return int(float(m.group(1)) * {"m": 60_000, "h": 3_600_000, "d": DAY_MS}[m.group(2)])


def human(ms: int) -> str:
    """A span: ``2 d``, ``5 h``, ``3 min``."""
    s = max(0, ms // 1000)
    return f"{max(1, s // 60)} min" if s < 3600 else f"{s // 3600} h" if s < 86400 else f"{s // 86400} d"


def _ms(a) -> int:
    return int(a.clock() * 1000)


def enabled(a) -> bool:
    """``EDGE_POST_EXPIRE``: ``on`` switches the pass on; blank and ``off`` keep it off; anything else is off with a
    line in the edge log naming the setting."""
    raw = str(a.env.get("EDGE_POST_EXPIRE", "") or "").strip().lower()
    if raw in ("", "off"):
        return False
    if raw == "on":
        return True
    a.edge.log(f"admin: EDGE_POST_EXPIRE={raw[:20]!r} is neither on nor off — off is used")
    return False


# ── rules of a channel ─────────────────────────────────────────────────────────────────────────────────────────────
def _rules_file(a) -> str:
    return os.path.join(a.state, "post-rules.json")


def _read_json(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_json(a, path: str, d: dict) -> None:
    os.makedirs(a.state, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def _rules_all(a) -> Dict[str, dict]:
    return _read_json(_rules_file(a))


def _channel_rec(a, cid: str) -> dict:
    rec = _rules_all(a).get(cid)
    return rec if isinstance(rec, dict) else {}


def defaults(a) -> Dict[str, str]:
    """``EDGE_POST_RULES_DEFAULT``: ``kind=duration`` pairs; a pair that is not one is skipped with a log line."""
    out = {}
    for part in str(a.env.get("EDGE_POST_RULES_DEFAULT", "") or "").split(","):
        if not part.strip():
            continue
        k, _, v = part.strip().partition("=")
        if k.strip() in KINDS and duration_ms(v) is not None:
            out[k.strip()] = v.strip().lower()
        else:
            a.edge.log(f"admin: EDGE_POST_RULES_DEFAULT: {part.strip()[:40]!r} is not <kind>=<duration> — skipped")
    return out


def _defaults_file(a) -> str:
    return os.path.join(a.state, "post-defaults.json")


def _defaults_seen(a, record: bool) -> Dict[str, int]:
    """``kind=duration`` → when the edge first saw that default (ms): a default does not reach back either. ``record``
    — write the ones seen now for the first time (a pass does; the dry run and ``rules`` only read)."""
    seen = _read_json(_defaults_file(a))
    now, new = _ms(a), False
    out = {}
    for k, v in defaults(a).items():
        key = f"{k}={v}"
        if type(seen.get(key)) is not int:
            seen[key], new = now, True
        out[key] = seen[key]
    if new and record:
        try:
            _write_json(a, _defaults_file(a), seen)
        except OSError:
            pass
    return out


def rules_for(a, cid: str, record: bool = False) -> Dict[str, Tuple[str, str, int]]:
    """kind → (duration or ``off``, ``channel`` | ``default``, since when it holds in ms)."""
    seen = _defaults_seen(a, record)
    out = {k: (v, "default", seen.get(f"{k}={v}", _ms(a))) for k, v in defaults(a).items()}
    for k, r in (_channel_rec(a, cid).get("rules") or {}).items():
        if k in KINDS and isinstance(r, dict) and isinstance(r.get("d"), str):
            out[k] = (r["d"], "channel", int(r.get("at") or 0))
    return out


def channel_off(a, cid: str) -> bool:
    return bool(_channel_rec(a, cid).get("off"))


def set_rule(a, cid: str, kind: str, text: str) -> None:
    """A rule holds from now: it never reaches back to the posts already there."""
    d = _rules_all(a)
    ch = d.setdefault(cid, {})
    rules = ch.setdefault("rules", {})
    if text == "off" and kind not in defaults(a):
        rules.pop(kind, None)                    # no default to override: no rule at all
    else:
        rules[kind] = {"d": text, "at": _ms(a)}
    if not rules:
        ch.pop("rules", None)
    if not ch:
        d.pop(cid, None)
    _write_json(a, _rules_file(a), d)


def set_channel(a, cid: str, on: bool) -> None:
    d = _rules_all(a)
    ch = d.setdefault(cid, {})
    if on:
        ch.pop("off", None)
    else:
        ch["off"] = True
    if not ch:
        d.pop(cid, None)
    _write_json(a, _rules_file(a), d)


# ── reading the chat ───────────────────────────────────────────────────────────────────────────────────────────────
def bots(a) -> Dict[str, dict]:
    """The bots whose posts may go: owned by a person (a user id), not by a plugin; never the edge account."""
    me = a.edge.me()
    return {b["user_id"]: b for b in a._live_bots()
            if _ID.fullmatch(str(b.get("owner_id") or "")) and b.get("user_id") != me}


def _channels(a, by: Dict[str, dict]) -> Dict[str, dict]:
    """The public and private channels the bots are in — never a direct or group message, never the admin log."""
    log = str(a.env.get("EDGE_ADMIN_LOG_CHANNEL", "") or "").strip()
    out = {}
    for bid in by:
        try:
            for c in a.api("GET", f"/users/{bid}/channels") or []:
                if c.get("id") != log and not c.get("delete_at") and c.get("type") in ("O", "P"):
                    out[c["id"]] = c
        except urllib.error.HTTPError as e:
            a._log(f"admin: post-expire: channels of @{by[bid].get('username')}: {a.api_error(e)}")
        except ValueError:
            pass        # a bot in no channel: the server answers 200 with a body that is not JSON (probed on 12.1)
    return out


def posts(a, cid: str, since: int) -> Tuple[List[dict], bool]:
    """The posts of a channel created at ``since`` or later, newest first, each once → (posts, the page limit stopped
    the reading: ``EDGE_POST_SCAN_PAGES``)."""
    out: Dict[str, dict] = {}
    limit = int(a.setting("EDGE_POST_SCAN_PAGES", SCAN_PAGES, 1))
    for page in range(limit):
        got = a.api("GET", f"/channels/{cid}/posts?page={page}&per_page=200") or {}
        got_posts = [got["posts"][i] for i in got.get("order") or [] if i in (got.get("posts") or {})]
        for p in got_posts:
            if p.get("create_at", 0) >= since and p.get("id"):
                out.setdefault(p["id"], p)
        if len(got_posts) < 200 or (got_posts and got_posts[-1].get("create_at", 0) < since):
            return list(out.values()), False
    return list(out.values()), True


def reactions(a, p: dict) -> List[dict]:
    r = (p.get("metadata") or {}).get("reactions")
    if r is None and p.get("has_reactions"):
        r = a.api("GET", f"/posts/{p['id']}/reactions") or []
    return list(r or [])


def thread_replies(a, pid: str) -> List[dict]:
    """The live replies in a root's thread (the listing's reply count can be stale: the thread is read)."""
    th = (a.api("GET", f"/posts/{pid}/thread") or {}).get("posts") or {}
    return sorted((r for r in th.values() if r.get("id") != pid and not r.get("delete_at")),
                  key=lambda r: r.get("create_at", 0))


def thread_authors(a, p: dict) -> List[str]:
    return [r.get("user_id") for r in thread_replies(a, p["id"])]


def trashers(a) -> List[str]:
    """``EDGE_POST_TRASHERS``: user ids, comma-separated, as ``EDGE_ADMIN_CONFIRMERS``."""
    return [x.strip() for x in str(a.env.get("EDGE_POST_TRASHERS", "") or "").split(",") if x.strip()]


def _member(a, cid: str, uid: str) -> bool:
    try:
        a.api("GET", f"/channels/{cid}/members/{uid}")
        return True
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return False
        raise


def first_line(p: dict, n: int = 80) -> str:
    line = next((x for x in (p.get("message") or "").splitlines() if x.strip()), "")
    line = " ".join(line.split())
    return line if len(line) <= n else line[:n - 1] + "…"


def replies_record(replies: List[dict]) -> List[dict]:
    """What the journal keeps of the replies the server deletes with their root."""
    return [{"post": r.get("id"), "user_id": r.get("user_id"), "message": r.get("message") or ""} for r in replies]


class Names:
    """user id → login, read once per pass."""

    def __init__(self, a):
        self.a, self.seen = a, {}

    def __call__(self, uid: str) -> str:
        if uid not in self.seen:
            try:
                self.seen[uid] = (self.a.api("GET", f"/users/{uid}") or {}).get("username") or uid
            except Exception:
                self.seen[uid] = uid
        return self.seen[uid]


def scan(a, unmark_only: bool = False, record: bool = False) -> Dict[str, list]:
    """What the pass would do now → {go, wait, kept, ignored, never, off, marks, unmarked, errors, truncated}. Reads
    only. An item: {post, bot, channel, why, source, text, uid, owner, root}; ``marks`` — {post, want: the edge's
    reactions, have: the set it has}. ``unmark_only`` — the switch went off: only the edge's countdowns are taken off."""
    a.action = ACTION
    try:
        return _scan(a, unmark_only, record)
    finally:
        a.action = None


def _may(owner: str, edge_owner: Optional[str], allowed: List[str]):
    return lambda uid: bool(uid) and (uid in (owner, edge_owner) or uid in allowed)


def _scan(a, unmark_only: bool, record: bool) -> Dict[str, list]:
    now = _ms(a)
    grace = int(a.setting("EDGE_POST_TRASH_GRACE_MIN", GRACE_MIN) * 60_000)
    since = now - int(a.setting("EDGE_POST_SCAN_DAYS", SCAN_DAYS) * DAY_MS)
    me = a.edge.me()
    by = bots(a)
    edge_owner = a.edge.edge_owner_id()
    login = Names(a)
    allowed = trashers(a)
    out: Dict[str, list] = {k: [] for k in ("go", "wait", "kept", "ignored", "never", "off", "marks", "unmarked",
                                            "errors", "truncated")}
    for cid, ch in _channels(a, by).items():
        cname = ch.get("display_name") or ch.get("name") or cid
        try:
            _scan_channel(a, cid, cname, out, now, grace, since, me, by, edge_owner, login, allowed, unmark_only,
                          record)
        except urllib.error.HTTPError as e:          # one channel's error is a line, and the pass goes on
            out["errors"].append({"channel": cname, "why": a.api_error(e)})
        except Exception as e:
            out["errors"].append({"channel": cname, "why": type(e).__name__})
    return out


def _scan_channel(a, cid, cname, out, now, grace, since, me, by, edge_owner, login, allowed, unmark_only, record):
    off = unmark_only or channel_off(a, cid)
    if off and not unmark_only:
        out["off"].append({"channel": cname})
    if not _member(a, cid, me):
        if not off:
            out["unmarked"].append({"channel": cname})
        return                       # no countdown there, so nothing goes there by its term or by a 🗑️
    rules = rules_for(a, cid, record)
    got, truncated = posts(a, cid, since)
    if truncated:
        out["truncated"].append({"channel": cname})
    for p in got:
        if p.get("delete_at"):
            continue
        uid = p.get("user_id")
        props = p.get("props") or {}
        reacts = reactions(a, p)
        have = {r.get("emoji_name") for r in reacts if r.get("user_id") == me and r.get("emoji_name") in EDGE_MARKS}

        def mark(want: set) -> None:
            if want != have:
                out["marks"].append({"post": p["id"], "want": want, "have": have})

        if off:
            mark(set())
            continue
        kind = props.get(KIND) if props.get(KIND) in KINDS else DEFAULT_KIND
        exp = props.get(EXPIRES) if type(props.get(EXPIRES)) is int else None
        rule = rules.get(kind) if uid in by else None
        due, source = None, ""
        if exp is not None:
            due, source = exp, "--expire"
        elif rule and rule[0] != "off" and duration_ms(rule[0]):
            due = max(int(p.get("create_at") or now), rule[2]) + duration_ms(rule[0])   # a rule never reaches back
            source = f"rule {kind} {rule[0]}" + (" (edge default)" if rule[1] == "default" else "")
        trash = [r for r in reacts if r.get("emoji_name") == TRASH]
        keep = [r for r in reacts if r.get("emoji_name") == KEEP and r.get("user_id") != me]
        if due is None and not trash and not keep and not have:
            continue
        item = {"post": p["id"], "channel": cname, "bot": (by.get(uid) or {}).get("username") or login(uid),
                "text": first_line(p, 60), "source": source or "—", "uid": uid,
                "owner": (by.get(uid) or {}).get("owner_id"), "root": not p.get("root_id")}
        if uid == me:
            out["never"].append(dict(item, why="the edge's own post — its own hygiene keeps those"))
            continue
        if uid not in by:
            if due is not None or trash or keep:
                out["never"].append(dict(item, why=f"not a post of a bot owned by a person (@{login(uid)})"))
            mark(set())
            continue
        if p.get("is_pinned"):
            out["never"].append(dict(item, why="pinned — unpin it first"))
            mark(set())
            continue
        if item["root"]:
            others = sorted({login(x) for x in thread_authors(a, p) if x not in (uid, me)})
            if others:
                out["never"].append(dict(item, why="its thread has replies by others (" +
                                         ", ".join("@" + x for x in others) + ") — the server would take them too"))
                mark(set())
                continue
        may = _may(item["owner"], edge_owner, allowed)
        for r in trash + keep:
            if not may(r.get("user_id")):
                out["ignored"].append(dict(item, why=f"{'🗑️' if r in trash else '♾️'} by @{login(r.get('user_id', ''))}"
                                                     " — not the bot's owner, the edge owner or EDGE_POST_TRASHERS"))
        ok_trash = [r for r in trash if may(r.get("user_id"))]
        ok_keep = [r for r in keep if may(r.get("user_id"))]
        if ok_keep:                                 # ♾️ wins over 🗑️: keeping is the safer of the two
            out["kept"].append(dict(item, why=f"♾️ by @{login(ok_keep[0]['user_id'])} — kept for good"))
            mark(set())
            continue
        if ok_trash:
            r = min(ok_trash, key=lambda x: x.get("create_at", 0))
            age = now - int(r.get("create_at") or now)
            why = f"🗑️ by @{login(r['user_id'])} {human(age)} ago"
            if age >= grace:
                out["go"].append(dict(item, why=why, source="🗑️"))
                continue
            out["wait"].append(dict(item, why=why + f" — goes after {human(grace)}; remove the 🗑️ to keep it",
                                    source="🗑️"))
        if due is None:
            mark(set())
            continue
        left = max(0, due - now)
        days = left // DAY_MS
        want = {COUNT} | ({DIGITS[days]} if days < 10 else set())
        if now >= due and COUNT in have and DIGITS[0] in have:      # it stood one pass with ⏳ 0️⃣
            out["go"].append(dict(item, why=f"term ended {human(now - due)} ago"))
            continue
        if not ok_trash:
            why = (f"term ended — marked now, goes at the next pass" if now >= due else
                   f"{days} d left" + (f" (goes in {human(left)})" if days < 1 else ""))
            out["wait"].append(dict(item, why=why))
        mark(want)


def _link(a, pid: str) -> str:
    from aimost.edgecmds import site_url
    base = getattr(a, "_site", None)
    if base is None:
        base = a._site = site_url(a.edge)
    return f"[{pid[:6]}]({base}/_redirect/pl/{pid})" if base else f"`{pid}`"


def report(a, plan: Dict[str, list], done: Optional[Dict[str, int]] = None) -> str:
    """The text of a dry run (``done`` None) or of a pass."""
    days = a.setting("EDGE_POST_SCAN_DAYS", SCAN_DAYS)
    head = (f"**Post expiry — {'pass' if done is not None else 'dry run'}**: "
            + (f"deleted {done['deleted']}, failed {done['failed']}, skipped {done['skipped']}, countdowns changed "
               f"{done['marked']}" if done is not None else f"{len(plan['go'])} would go now, nothing deleted or marked"))
    since = _ms(a) - int(days * DAY_MS)
    gone = sum(1 for r in a._journal_records()
               if r.get("action") == ACTION and r.get("result") == "deleted" and int(r.get("at") or 0) >= since)
    lines = [head + f" · deleted in the last {days:g} days: {gone}"]
    if not enabled(a):
        lines.append("_post expiry is off on this edge (`EDGE_POST_EXPIRE`): the sweep runs no pass_")
    for x in plan["off"]:
        lines.append(f"- {x['channel']}: switched off (`/post expire channel on` there)")
    for key, title in (("go", "Deleted" if done is not None else "Would go now"), ("skipped", "Skipped: changed"),
                       ("wait", "Not yet"), ("kept", "Kept ♾️"), ("ignored", "Ignored reactions"), ("never", "Never")):
        if plan.get(key):
            lines.append(f"\n**{title}** ({len(plan[key])})")
            lines += [f"- {_link(a, x['post'])} @{x['bot']} in {x['channel']} · {x['source']} · {x['why']} — “{x['text']}”"
                      for x in plan[key]]
    for ch in sorted({x["channel"] for x in plan["unmarked"]}):
        lines.append(f"\n⚠️ the edge is not a member of {ch} — no ⏳ countdown and nothing deleted there; add the edge "
                     "account to the channel")
    for ch in sorted({x["channel"] for x in plan["truncated"]}):
        lines.append(f"\n⚠️ {ch}: only the newest `EDGE_POST_SCAN_PAGES` pages were read — older posts were not seen")
    for x in plan["errors"]:
        lines.append(f"\n⚠️ {x['channel']}: not read ({x['why']}) — the next pass tries again")
    text = "\n".join(lines)
    if len(text) > MESSAGE_MAX:
        cut = text[:MESSAGE_MAX].rsplit("\n", 1)[0]
        text = cut + f"\n… and {text.count(chr(10)) - cut.count(chr(10))} more lines — the journal has every deletion"
    return text


def _apply_marks(a, plan) -> int:
    me, n = a.edge.me(), 0
    for m in plan["marks"]:
        a.action = ACTION
        try:
            for e in sorted(m["have"] - m["want"]):
                a.api("DELETE", f"/users/{me}/posts/{m['post']}/reactions/{e}")
            for e in sorted(m["want"] - m["have"], key=lambda x: x != COUNT):
                a.api("POST", "/reactions", {"user_id": me, "post_id": m["post"], "emoji_name": e})
            n += 1
        except Exception as e:
            a._log(f"admin: post-expire: countdown on {m['post']}: "
                   f"{a.api_error(e) if isinstance(e, urllib.error.HTTPError) else type(e).__name__}")
        finally:
            a.action = None
    return n


def _changed(a, x: dict, me: str, edge_owner: Optional[str], allowed: List[str], grace: int, now: int):
    """The post read again right before its delete → (why it may no longer go, or None; its thread replies; the post)."""
    try:
        p = a.api("GET", f"/posts/{x['post']}") or {}
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return "gone already", [], {}
        raise
    if p.get("delete_at"):
        return "gone already", [], p
    if p.get("is_pinned"):
        return "pinned since the scan", [], p
    may = _may(x["owner"], edge_owner, allowed)
    reacts = a.api("GET", f"/posts/{x['post']}/reactions") or []
    if any(r.get("emoji_name") == KEEP and may(r.get("user_id")) for r in reacts):
        return "♾️ since the scan", [], p
    if x["source"] == "🗑️" and not any(r.get("emoji_name") == TRASH and may(r.get("user_id"))
                                       and now - int(r.get("create_at") or now) >= grace for r in reacts):
        return "the 🗑️ was taken off", [], p
    replies = thread_replies(a, x["post"]) if x["root"] else []
    if any(r.get("user_id") not in (x["uid"], me) for r in replies):
        return "a reply by someone else since the scan", [], p
    return None, replies, p


def run(a, by: str, dry: bool) -> str:
    """One pass (or its dry run) → its report text; a pass already running → a line saying so."""
    if not _PASS_LOCK.acquire(blocking=False):
        return "A post expiry pass is running already — try again when it ends."
    try:
        return _run(a, by, dry)[0]
    finally:
        _PASS_LOCK.release()


def _run(a, by: str, dry: bool, unmark_only: bool = False):
    """Scan, read each post again and delete what still goes, renew the countdowns — each deletion a journal line,
    the pass one journal and one log line."""
    done = {"deleted": 0, "failed": 0, "skipped": 0, "marked": 0}
    try:
        plan = scan(a, unmark_only, record=not dry)
        me, edge_owner, allowed = a.edge.me(), a.edge.edge_owner_id(), trashers(a)
    except Exception as e:                      # the bots or the edge owner not read: nothing read, nothing done
        why = a.api_error(e) if isinstance(e, urllib.error.HTTPError) else type(e).__name__
        text = f"**Post expiry — {'dry run' if dry else 'pass'}**: ⚠️ could not start ({why}) — the next pass tries again"
        if not dry:
            a.journal(action=ACTION + "-pass", by=by, result="failed", why=why, **done)
            a._log(f"admin: post-expire pass by {by}: could not start: {why}")
            _save_last(a, on=not unmark_only, failed=[f"(start: {why})"])
        return text, done
    plan["skipped"] = []
    if dry:
        return report(a, plan), done
    grace = int(a.setting("EDGE_POST_TRASH_GRACE_MIN", GRACE_MIN) * 60_000)
    for x in plan["go"]:
        a.action = ACTION
        try:
            why, replies, post = _changed(a, x, me, edge_owner, allowed, grace, _ms(a))
            if why:
                done["skipped"] += 1
                plan["skipped"].append(dict(x, why=f"skipped: changed — {why}"))
                plan["marks"] = [m for m in plan["marks"] if m["post"] != x["post"]]
                continue
            a.api("DELETE", f"/posts/{x['post']}")
            done["deleted"] += 1
            a.journal(action=ACTION, by=by, post=x["post"], bot=x["bot"], channel=post.get("channel_id"),
                      source=x["source"], why=x["why"], message=post.get("message") or "",
                      replies=replies_record(replies), result="deleted")
        except Exception as e:
            done["failed"] += 1
            a.journal(action=ACTION, by=by, post=x["post"], bot=x["bot"], source=x["source"], why=x["why"],
                      result=f"failed: {a.api_error(e) if isinstance(e, urllib.error.HTTPError) else type(e).__name__}")
        finally:
            a.action = None
    plan["go"] = [x for x in plan["go"] if x["post"] not in {y["post"] for y in plan["skipped"]}]
    done["marked"] = _apply_marks(a, plan)
    failed_channels = [x["channel"] for x in plan["errors"]]
    a.journal(action=ACTION + "-pass", by=by, result="pass", **done, waiting=len(plan["wait"]),
              kept=len(plan["kept"]), ignored=len(plan["ignored"]), never=len(plan["never"]),
              **({"failed_channels": failed_channels} if failed_channels else {}),
              **({"unmark_only": True} if unmark_only else {}))
    a._log(f"admin: post-expire pass by {by}: deleted {done['deleted']}, failed {done['failed']}, skipped "
           f"{done['skipped']}, countdowns {done['marked']}, waiting {len(plan['wait'])}, kept {len(plan['kept'])}, "
           f"ignored {len(plan['ignored'])}" + (f", channels not read {len(failed_channels)}" if failed_channels else "")
           + (" (the switch is off: countdowns taken off only)" if unmark_only else ""))
    _save_last(a, on=not unmark_only, failed=failed_channels)
    return report(a, plan, done), done


def _last_file(a) -> str:
    return os.path.join(a.state, "post-expire.json")


def _last(a) -> dict:
    return _read_json(_last_file(a))


def _save_last(a, on: bool, failed: Optional[List[str]] = None) -> None:
    """Written after every pass, a partial one included, so the sweep waits a full period before the next."""
    try:
        _write_json(a, _last_file(a), {"at": a.clock(), "on": on, **({"failed_channels": failed} if failed else {})})
    except OSError:
        pass


def due(a) -> int:
    """The sweep's pass: once every ``EDGE_POST_EXPIRE_EVERY_H`` hours, counted from the last pass on disk (a restart
    of the edge does not run it again). With the switch off — nothing, except one pass that takes the edge's countdowns
    off after a pass made while it was on. A pass already running (``--now``) — none. → the number deleted, -1 — no
    pass."""
    if not _PASS_LOCK.acquire(blocking=False):
        return -1
    try:
        return _due(a)
    finally:
        _PASS_LOCK.release()


def _due(a) -> int:
    last = _last(a)
    if not enabled(a):
        if last.get("on"):
            _run(a, "sweep", dry=False, unmark_only=True)
            return 0
        return -1
    every = a.setting("EDGE_POST_EXPIRE_EVERY_H", EVERY_H)
    if every <= 0:
        return -1
    try:
        at = float(last.get("at") or 0)
    except (TypeError, ValueError):
        at = 0.0
    if not at or last.get("on") is False:       # the first start, or the switch just went on: a period from now
        _save_last(a, on=True)
        return -1
    if a.clock() - at < every * 3600:
        return -1
    return _run(a, "sweep", dry=False)[1]["deleted"]
