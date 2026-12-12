"""PROTOTYPE (proto/bot-post-ttl): bot posts that do not pile up in the chat.

A bot post gets a term from one of two sources, the stronger first:

- **its own expiry** — ``<prefix>_expires_at`` (ms) in its props (``aimost post --expire 1d``);
- **a rule of its channel** for its kind — ``<prefix>_post_kind`` in its props (``aimost post --kind mr``; none is
  ``discussion``), set by ``/post expire rule <kind> <duration|off>`` and kept by the edge in ``post-rules.json``;
  ``EDGE_POST_RULES_DEFAULT`` (``status=1d,mr=3d``) applies where a channel has no rule of that kind.

No term — the post stays. A post with a term carries the edge's countdown: ⏳ and a keycap digit of the whole days left
(``one`` … ``nine``; under one day ``zero``; ten days or more — ⏳ alone), renewed on every pass. A person who may
(the bot's owner, the edge owner, a login in ``EDGE_POST_TRASHERS``) puts ♾️ (``infinity``) — the post leaves the term
for good and the edge takes its countdown off. The same people mark a post with 🗑️ (``wastebasket``): it goes once the
reaction has stood ``EDGE_POST_TRASH_GRACE_MIN`` minutes, term or not.

Never: a person's post, the edge account's own post, a pinned post, a post of the admin log channel, a root whose
thread has a reply by a person (the server deletes a root with its replies). The pass runs from the sweep once every
``EDGE_POST_EXPIRE_EVERY_H`` hours (0 — only on demand) and on ``/post expire --now``; it reads the bots' channels back
``EDGE_POST_SCAN_D`` days. ``EDGE_POST_DAY_S`` (86400) is the length of a day for rules and the countdown — a stand
shortens it to show a countdown in minutes. Every deletion is a journal line; each pass one journal and one log line.
"""

from __future__ import annotations

import json
import os
import re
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
GRACE_MIN = 720                         # EDGE_POST_TRASH_GRACE_MIN: a 🗑️ must stand this long (12 h) before the pass
SCAN_D = 30                             # EDGE_POST_SCAN_D: how far back the pass reads the bots' channels
DAY_S = 86400                           # EDGE_POST_DAY_S: a day of rules and countdown (a stand shortens it)
ACTION = "post-expire"
DURATION = re.compile(r"(\d+(?:\.\d+)?)([mhd])")


def _ms(a) -> int:
    return int(a.clock() * 1000)


def day_ms(a) -> int:
    return int(a.setting("EDGE_POST_DAY_S", DAY_S, 1) * 1000)


def rule_ms(a, text: str) -> Optional[int]:
    """``3d`` / ``12h`` / ``30m`` in the edge's days (``EDGE_POST_DAY_S``) → ms; None — not a duration."""
    m = DURATION.fullmatch((text or "").strip().lower())
    if not m or not float(m.group(1)) > 0:
        return None
    return int(float(m.group(1)) * {"d": 1, "h": 1 / 24, "m": 1 / 1440}[m.group(2)] * day_ms(a))


def _real(ms: int) -> str:
    """A span of real time (the 🗑️ grace is in real minutes, whatever a day is)."""
    s = max(0, ms // 1000)
    return f"{max(1, s // 60)} min" if s < 3600 else f"{s // 3600} h" if s < 86400 else f"{s // 86400} d"


def _human(a, ms: int) -> str:
    """A span in the edge's days: ``2 d``, ``5 h``, ``3 min`` (of a shortened day on a stand)."""
    d = day_ms(a)
    if ms >= d:
        return f"{ms // d} d"
    if ms >= d // 24:
        return f"{ms // (d // 24)} h"
    return f"{max(1, ms // max(1, d // 1440))} min"


# ── rules of a channel ─────────────────────────────────────────────────────────────────────────────────────────────
def _rules_file(a) -> str:
    return os.path.join(a.state, "post-rules.json")


def _rules_all(a) -> Dict[str, Dict[str, str]]:
    try:
        with open(_rules_file(a), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def defaults(a) -> Dict[str, str]:
    out = {}
    for part in a.env.get("EDGE_POST_RULES_DEFAULT", "").split(","):
        k, _, v = part.strip().partition("=")
        if k.strip() in KINDS and rule_ms(a, v) is not None:
            out[k.strip()] = v.strip().lower()
    return out


def rules_for(a, cid: str) -> Dict[str, Tuple[str, str]]:
    """kind → (duration or ``off``, ``channel`` | ``default``)."""
    out = {k: (v, "default") for k, v in defaults(a).items()}
    out.update({k: (v, "channel") for k, v in (_rules_all(a).get(cid) or {}).items()})
    return out


def set_rule(a, cid: str, kind: str, text: str) -> None:
    d = _rules_all(a)
    ch = d.setdefault(cid, {})
    if text == "off" and kind not in defaults(a):
        ch.pop(kind, None)                       # no default to override: no rule at all
    else:
        ch[kind] = text
    if not ch:
        d.pop(cid, None)
    os.makedirs(a.state, exist_ok=True)
    tmp = _rules_file(a) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    os.replace(tmp, _rules_file(a))


# ── reading the chat ───────────────────────────────────────────────────────────────────────────────────────────────
def _bots(a) -> Dict[str, dict]:
    """The bots whose posts may go: owned by a person (not a plugin, not the server's own ``system-bot``)."""
    return {b["user_id"]: b for b in a._live_bots()
            if b.get("username") != "system-bot" and "." not in str(b.get("owner_id") or "")}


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
    return list(r or [])


def trashers(a) -> List[str]:
    return [x.strip().lstrip("@").lower() for x in a.env.get("EDGE_POST_TRASHERS", "").split(",") if x.strip()]


def _member(a, cid: str, uid: str) -> bool:
    try:
        a.api("GET", f"/channels/{cid}/members/{uid}")
        return True
    except urllib.error.HTTPError as e:
        if e.code in (403, 404):
            return False
        raise


def scan(a) -> Dict[str, list]:
    """What the pass would do now → {go, wait, kept, ignored, never, marks, unmarked}. Reads only.
    An item: {post, bot, channel, why, source}; ``marks`` — {post, want: set of the edge's reactions, have: set}."""
    a.action = ACTION
    now = _ms(a)
    day = day_ms(a)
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

    out: Dict[str, list] = {"go": [], "wait": [], "kept": [], "ignored": [], "never": [], "marks": [], "unmarked": []}
    for cid, ch in _channels(a, bots).items():
        cname = ch.get("display_name") or ch.get("name") or cid
        rules = rules_for(a, cid)
        in_channel = None
        for p in _posts(a, cid, since):
            if p.get("delete_at"):
                continue
            uid = p.get("user_id")
            props = p.get("props") or {}
            reacts = _reactions(a, p)
            have = {r.get("emoji_name") for r in reacts if r.get("user_id") == me and r.get("emoji_name") in EDGE_MARKS}
            kind = props.get(KIND) if props.get(KIND) in KINDS else DEFAULT_KIND
            exp = props.get(EXPIRES) if type(props.get(EXPIRES)) is int else None
            rule = rules.get(kind) if uid in bots else None
            due, source = None, ""
            if exp is not None:
                due, source = exp, "--expire"
            elif rule and rule[0] != "off" and rule_ms(a, rule[0]):
                due = int(p.get("create_at") or now) + rule_ms(a, rule[0])
                source = f"rule {kind} {rule[0]}" + (" (edge default)" if rule[1] == "default" else "")
            trash = [r for r in reacts if r.get("emoji_name") == TRASH]
            keep = [r for r in reacts if r.get("emoji_name") == KEEP and r.get("user_id") != me]
            if due is None and not trash and not keep and not have:
                continue
            item = {"post": p["id"], "channel": cname, "bot": (bots.get(uid) or {}).get("username") or login(uid),
                    "text": " ".join((p.get("message") or "").split())[:60], "source": source or "—"}

            def mark(want: set) -> None:
                nonlocal in_channel
                if want == have:
                    return
                if in_channel is None:
                    in_channel = _member(a, cid, me)
                    if not in_channel:
                        out["unmarked"].append({"channel": cname})
                if in_channel:
                    out["marks"].append({"post": p["id"], "want": want, "have": have})

            if uid == me:
                out["never"].append(dict(item, why="the edge's own post — its own hygiene keeps those"))
                continue
            if uid not in bots:
                if due is not None or trash or keep:
                    out["never"].append(dict(item, why=f"a person's post (@{login(uid)})"))
                mark(set())
                continue
            if p.get("is_pinned"):
                out["never"].append(dict(item, why="pinned — unpin it first"))
                mark(set())
                continue
            if not p.get("root_id"):           # the listing's reply_count can be stale: the thread is read
                thread = list(((a.api("GET", f"/posts/{p['id']}/thread") or {}).get("posts") or {}).values())
                people = sorted({login(r["user_id"]) for r in thread
                                 if r.get("id") != p["id"] and r.get("user_id") not in bots})
                if people:
                    out["never"].append(dict(item, why="its thread has replies by people (" +
                                             ", ".join("@" + x for x in people) + ") — the server would take them too"))
                    mark(set())
                    continue
            owner = bots[uid].get("owner_id")

            def may(r: dict) -> bool:
                return r.get("user_id") in (owner, edge_owner) or login(r.get("user_id", "")).lower() in trashers(a)

            for r in trash + keep:
                if not may(r):
                    out["ignored"].append(dict(item, why=f"{'🗑️' if r in trash else '♾️'} by @{login(r.get('user_id', ''))}"
                                                         " — not the bot's owner, the edge owner or EDGE_POST_TRASHERS"))
            ok_trash = [r for r in trash if may(r)]
            ok_keep = [r for r in keep if may(r)]
            if ok_trash:
                r = min(ok_trash, key=lambda x: x.get("create_at", 0))
                age = now - int(r.get("create_at") or now)
                why = f"🗑️ by @{login(r['user_id'])} {_real(age)} ago"
                if age >= grace:
                    out["go"].append(dict(item, why=why, source="🗑️"))
                    continue
                out["wait"].append(dict(item, why=why + f" — goes after {_real(grace)}; remove the 🗑️ to keep it",
                                        source="🗑️"))
            if ok_keep:
                out["kept"].append(dict(item, why=f"♾️ by @{login(ok_keep[0]['user_id'])} — kept for good"))
                mark(set())
                continue
            if due is None:
                mark(set())
                continue
            if now >= due:
                out["go"].append(dict(item, why=f"term ended {_human(a, now - due)} ago"))
                continue
            left = due - now
            days = left // day
            if not ok_trash:
                out["wait"].append(dict(item, why=f"{days} d left" + (f" (goes in {_human(a, left)})" if days < 1 else "")))
            mark({COUNT} | ({DIGITS[days]} if days < 10 else set()))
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
            + (f"deleted {done['deleted']}, failed {done['failed']}, countdowns changed {done['marked']}"
               if done is not None else f"{len(plan['go'])} would go now, nothing deleted or marked"))
    week = _ms(a) - 7 * 86_400_000
    gone = sum(1 for r in a._journal_records()
               if r.get("action") == ACTION and r.get("result") == "deleted" and int(r.get("at") or 0) >= week)
    lines = [head + f" · deleted in the last 7 days: {gone}"]
    if day_ms(a) != 86_400_000:
        lines.append(f"_a day on this edge is {day_ms(a) // 1000} s (EDGE_POST_DAY_S)_")
    for key, title in (("go", "Deleted" if done is not None else "Would go now"), ("wait", "Not yet"),
                       ("kept", "Kept ♾️"), ("ignored", "Ignored reactions"), ("never", "Never")):
        if plan[key]:
            lines.append(f"\n**{title}** ({len(plan[key])})")
            lines += [f"- {_link(a, x['post'])} @{x['bot']} in {x['channel']} · {x['source']} · {x['why']} — “{x['text']}”"
                      for x in plan[key][:40]]
    for ch in {x["channel"] for x in plan["unmarked"]}:
        lines.append(f"\n⚠️ the edge is not a member of {ch} — no ⏳ countdown there; add the edge account to the channel")
    return "\n".join(lines)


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


def run(a, by: str, dry: bool) -> str:
    """One pass (or its dry run) → its report text."""
    return _run(a, by, dry)[0]


def _run(a, by: str, dry: bool):
    """Scan, delete what goes, renew the countdowns — each deletion a journal line, the pass one log line."""
    plan = scan(a)
    done = {"deleted": 0, "failed": 0, "marked": 0}
    if dry:
        return report(a, plan), done
    for x in plan["go"]:
        a.action = ACTION
        try:
            post = a.api("GET", f"/posts/{x['post']}") or {}
            a.api("DELETE", f"/posts/{x['post']}")
            done["deleted"] += 1
            a.journal(action=ACTION, by=by, post=x["post"], bot=x["bot"], channel=post.get("channel_id"),
                      source=x["source"], why=x["why"], message=(post.get("message") or "")[:2000], result="deleted")
        except Exception as e:
            done["failed"] += 1
            a.journal(action=ACTION, by=by, post=x["post"], bot=x["bot"], source=x["source"], why=x["why"],
                      result=f"failed: {a.api_error(e) if isinstance(e, urllib.error.HTTPError) else type(e).__name__}")
        finally:
            a.action = None
    done["marked"] = _apply_marks(a, plan)
    a.journal(action=ACTION + "-pass", by=by, result="pass", **done, waiting=len(plan["wait"]),
              kept=len(plan["kept"]), ignored=len(plan["ignored"]), never=len(plan["never"]))
    a._log(f"admin: post-expire pass by {by}: deleted {done['deleted']}, failed {done['failed']}, countdowns "
           f"{done['marked']}, waiting {len(plan['wait'])}, kept {len(plan['kept'])}, ignored {len(plan['ignored'])}")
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
