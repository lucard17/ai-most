"""``/post purge`` — a system admin or the edge owner deletes the posts of one channel that carry a 🗑️ (admin spec:
"An admin purges the posts marked 🗑️ in a channel").

The command lists them on a card the edge posts where it was typed — author, first line, who put the 🗑️ — people's
posts included and with no grace; the posts that may not go are named apart: a pinned post, a root whose thread has a
reply by a person other than its author, a post of the edge account. ✅ by the one who asked, within the confirmation's
15 minutes (the confirmation window) and once, deletes exactly the posts listed: the press reads the channel again and
refuses when the list's fingerprint (posts, their edits, who marked them, their thread replies) changed, and each post is
read again right before its delete. The texts of the thread replies the server takes with a root go into the journal
too. Every deleted post's text is a journal line; one line goes into the admin log channel. The card is
deleted after the press; an unpressed one by the sweep once its window has passed. Independent of ``EDGE_POST_EXPIRE``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import time
import urllib.error
from typing import Dict, List, Optional, Tuple

from aimost.names import P

from . import postexpire as pe

ACTION = "posts-purge"
PURGE = P("purge")
MAX_LISTED = 100                        # EDGE_POST_PURGE_MAX: posts one card lists at most (as one posts-delete takes)


def max_listed(a) -> int:
    return int(a.setting("EDGE_POST_PURGE_MAX", MAX_LISTED, 1))


def window_min() -> int:
    from .executor import TTL_S
    return TTL_S // 60


def may_purge(a, user: dict) -> bool:
    """A system admin of the server, or the edge owner; never a bot."""
    if not user or user.get("is_bot"):
        return False
    if "system_admin" in str(user.get("roles") or "").split():
        return True
    try:
        return bool(user.get("id")) and user.get("id") == a.edge.edge_owner_id()
    except Exception:
        return False


def _people(a, uids) -> Dict[str, dict]:
    out = {}
    for uid in uids:
        try:
            out[uid] = a.api("GET", f"/users/{uid}") or {}
        except urllib.error.HTTPError:
            out[uid] = {}
    return out


def collect(a, cid: str) -> Tuple[List[dict], List[dict]]:
    """The posts of the channel that carry a 🗑️ → (listed, skipped). An item: {post, author, author_id, text,
    trashers, edit_at, replies: [[id, update_at]…]} and for a skipped one ``why``. Reads only."""
    a.action = ACTION
    try:
        me = a.edge.me()
        since = int(a.clock() * 1000) - int(a.setting("EDGE_POST_SCAN_DAYS", pe.SCAN_DAYS) * pe.DAY_MS)
        login = pe.Names(a)
        listed, skipped = [], []
        got, _ = pe.posts(a, cid, since)
        for p in sorted(got, key=lambda x: -x.get("create_at", 0)):
            if p.get("delete_at"):
                continue
            trash = sorted({r.get("user_id") for r in pe.reactions(a, p) if r.get("emoji_name") == pe.TRASH})
            if not trash:
                continue
            item = {"post": p["id"], "author": login(p.get("user_id", "")), "text": pe.first_line(p),
                    "trashers": [login(u) for u in trash], "edit_at": int(p.get("edit_at") or 0),
                    "author_id": p.get("user_id"), "root": not p.get("root_id"), "replies": []}
            if p.get("user_id") == me:
                skipped.append(dict(item, why="a post of the edge — `/post delete` takes it when it is finished"))
                continue
            if p.get("is_pinned"):
                skipped.append(dict(item, why="pinned — unpin it first"))
                continue
            if not p.get("root_id"):
                replies = pe.thread_replies(a, p["id"])
                item["replies"] = [[r.get("id"), int(r.get("update_at") or 0)] for r in replies]
                others = [u for u in {r.get("user_id") for r in replies} if u not in (p.get("user_id"), me)]
                people = sorted(login(u) for u, x in _people(a, others).items() if not x.get("is_bot"))
                if people:
                    skipped.append(dict(item, why="its thread has replies by " + ", ".join("@" + x for x in people) +
                                        " — the server would delete them too"))
                    continue
            listed.append(item)
        listed.reverse()                            # oldest first, as they read in the channel
        return listed, skipped
    finally:
        a.action = None


def fingerprint(cid: str, listed: List[dict]) -> str:
    raw = json.dumps({"channel": cid, "posts": [[x["post"], x["edit_at"], x["trashers"], x["replies"]] for x in listed]},
                     sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def card_text(cname: str, listed: List[dict], skipped: List[dict], more: int, asker: str) -> str:
    lines = [f"🗑️ **Purge of {cname}** — ✅ deletes exactly these {len(listed)} post(s) carrying a 🗑️, for everyone; "
             "the text of each stays in the edge's journal:"]
    lines += [f"- @{x['author']} — “{x['text']}” · 🗑️ by " + ", ".join("@" + t for t in x["trashers"]) for x in listed]
    if more:
        lines.append(f"…and {more} more — run `/post purge` again after this one")
    if skipped:
        lines.append(f"\nNot taken ({len(skipped)}):")
        lines += [f"- @{x['author']} — “{x['text']}” · {x['why']}" for x in skipped]
    lines.append(f"\nAsked by @{asker}; only @{asker} presses, within {window_min()} minutes.")
    return "\n".join(lines)


def _record_file(a, card: str) -> str:
    return os.path.join(a.state, "purge", card + ".json")


def ask(a, call) -> str:
    """``/post purge`` in a channel → the answer to the caller; the card, when there is something to purge."""
    from .executor import ID, Refused, TTL_S
    try:
        a.secret()
        log = a.log_channel()
    except Refused as e:
        return f"Cannot purge — {e}"
    a.action = None
    try:
        ch = a.api("GET", f"/channels/{call.channel_id}") or {}
    except Exception:
        return "Cannot purge — this channel is not visible to the edge."
    if ch.get("type") not in ("O", "P"):
        return "Cannot purge — a direct or group message is not purged; ask in a channel."
    if ch.get("id") == log or not ID.fullmatch(str(ch.get("id") or "")):
        return "Cannot purge — the admin log channel is the audit: it is not purged."
    listed, skipped = collect(a, ch["id"])
    more = max(0, len(listed) - max_listed(a))
    listed = listed[:max_listed(a)]
    cname = "~" + (ch.get("name") or ch["id"])
    if not listed:
        a.journal(action=ACTION, by=call.user_name, channel=ch["id"], result="nothing", skipped=len(skipped))
        return (f"Nothing to purge in {cname}: no post here carries a 🗑️ that may go." +
                ("\n" + "\n".join(f"- @{x['author']} — “{x['text']}” · {x['why']}" for x in skipped) if skipped else ""))
    fp = fingerprint(ch["id"], listed)
    ctx = {"kind": "purge", "channel": ch["id"], "fp": fp, "by": call.user_id, "at": int(time.time()),
           "nonce": secrets.token_hex(8)}
    buttons = []
    url = a.edge.action_url[:-len("/action")] + _button_path()
    for aid, name, ans in (("purgeyes", "✅ delete them", "yes"), ("purgeno", "❌ no", "no")):
        c = dict(ctx, answer=ans)
        c["sig"] = a.sig(c)
        buttons.append({"id": aid, "name": name, "integration": {"url": url, "context": c}})
    a.action = None
    card = a.api("POST", "/posts", {"channel_id": ch["id"], "root_id": call.root_id or "",
                                    "message": card_text(cname, listed, skipped, more, call.user_name),
                                    "props": {"attachments": [{"actions": buttons}],
                                              PURGE: {"channel": ch["id"], "fp": fp, "nonce": ctx["nonce"],
                                                      "by": call.user_id, "until": (ctx["at"] + TTL_S) * 1000}}})
    try:
        os.makedirs(os.path.join(a.state, "purge"), exist_ok=True)
        with open(_record_file(a, card["id"]), "w", encoding="utf-8") as f:
            json.dump({"card": card["id"], "until": (ctx["at"] + TTL_S) * 1000}, f)
    except OSError as e:
        a._log(f"admin: posts-purge: the card's record was not written ({type(e).__name__})")
    a.journal(action=ACTION, by=call.user_name, channel=ch["id"], card=card.get("id"), fingerprint=fp,
              posts=[x["post"] for x in listed], result="asked")
    return (f"The list of {len(listed)} post(s) is posted here — your ✅ on it within {window_min()} minutes deletes "
            "exactly those; "
            "nothing is deleted until then.")


def _changed(a, x: dict, me: str):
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
        return "pinned since the card", [], p
    if not any(r.get("emoji_name") == pe.TRASH for r in a.api("GET", f"/posts/{x['post']}/reactions") or []):
        return "the 🗑️ was taken off", [], p
    replies = pe.thread_replies(a, x["post"]) if x["root"] else []
    others = [u for u in {r.get("user_id") for r in replies} if u not in (x["author_id"], me)]
    if any(not who.get("is_bot") for who in _people(a, others).values()):
        return "a person replied since the card", [], p
    return None, replies, p


def _button_path() -> str:
    from .executor import BUTTON_PATH
    return BUTTON_PATH


def _drop_card(a, pid: str) -> bool:
    """Delete the card and its record; a failed delete keeps the record for the sweep. → deleted."""
    a.action = ACTION
    try:
        a.api("DELETE", f"/posts/{pid}")
    except urllib.error.HTTPError as e:
        if e.code != 404:
            a._log(f"admin: posts-purge: the card {pid} was not deleted ({a.api_error(e)})")
            return False
    except Exception as e:
        a._log(f"admin: posts-purge: the card {pid} was not deleted ({type(e).__name__})")
        return False
    finally:
        a.action = None
    try:
        os.remove(_record_file(a, pid))
    except OSError:
        pass
    return True


def press(a, body: dict) -> dict:
    """A press on a purge card → the answer to the presser (the card itself is deleted)."""
    from .executor import ID, Refused, TTL_S, code
    ctx = body.get("context") or {}
    user = str(body.get("user_id") or "")
    pid = str(body.get("post_id") or "")
    try:
        if not hmac.compare_digest(str(ctx.get("sig") or "").encode(), a.sig(ctx).encode()):
            raise Refused("the button signature does not match")
        if not ID.fullmatch(pid) or not re.fullmatch(r"[0-9a-f]{16}", str(ctx.get("nonce"))):
            raise Refused("the button is not on a purge card")
        a.action = None
        own = a.api("GET", f"/posts/{pid}") or {}
        rec = (own.get("props") or {}).get(PURGE) or {}
        if (own.get("user_id") != a.edge.me() or own.get("channel_id") != ctx.get("channel")
                or not hmac.compare_digest(str(rec.get("fp")), str(ctx.get("fp")))
                or not hmac.compare_digest(str(rec.get("nonce")), str(ctx.get("nonce")))):
            raise Refused("the button is not on its own purge card")
        if user != ctx.get("by"):
            raise Refused("only the one who asked presses this — run `/post purge` yourself")
        if time.time() - float(ctx.get("at") or 0) > TTL_S:
            _drop_card(a, pid)
            raise Refused(f"{window_min()} minutes passed — run `/post purge` again")
        who = a.api("GET", f"/users/{user}") or {}
        if not may_purge(a, who):
            raise Refused("a purge is pressed by a system admin or the edge owner")
        a.spend(ctx["nonce"])
        by = who.get("username") or user
        if ctx.get("answer") != "yes":
            a.journal(action=ACTION, by=by, channel=ctx.get("channel"), card=pid, result="declined")
            _drop_card(a, pid)
            return {"ephemeral_text": "Purge declined — nothing deleted."}
        cid = ctx["channel"]
        listed, _ = collect(a, cid)
        listed = listed[:max_listed(a)]
        if not hmac.compare_digest(fingerprint(cid, listed), str(ctx.get("fp"))):
            a.journal(action=ACTION, by=by, channel=cid, card=pid, result="refused",
                      why="the list changed after the card")
            _drop_card(a, pid)
            return {"ephemeral_text": "Purge refused — the list changed after the card (a 🗑️, a post or a reply); "
                                      "nothing deleted. Run `/post purge` again."}
        done, failed, skipped = 0, None, 0
        me = a.edge.me()
        for x in listed:
            a.action = ACTION
            try:
                why, replies, post = _changed(a, x, me)
                if why:
                    skipped += 1
                    a.journal(action=ACTION, by=by, channel=cid, card=pid, post=x["post"], author=x["author"],
                              result=f"skipped: changed — {why}")
                    continue
                a.api("DELETE", f"/posts/{x['post']}")
                done += 1
                a.journal(action=ACTION, by=by, channel=cid, card=pid, post=x["post"], author=x["author"],
                          trashers=x["trashers"], message=post.get("message") or "",
                          replies=pe.replies_record(replies), result="deleted")
            except Exception as e:
                failed = failed or (a.api_error(e) if isinstance(e, urllib.error.HTTPError) else type(e).__name__)
                a.journal(action=ACTION, by=by, channel=cid, card=pid, post=x["post"], author=x["author"],
                          result=f"failed: {failed}")
            finally:
                a.action = None
        a.journal(action=ACTION, by=by, channel=cid, card=pid, fingerprint=ctx.get("fp"), result="done",
                  done=done, skipped=skipped, total=len(listed))
        _drop_card(a, pid)
        try:
            cname = "~" + ((a.api("GET", f"/channels/{cid}") or {}).get("name") or cid)
        except Exception:
            cname = cid
        a.log_post(f"🗑️ @{by} purged {done} post(s) in {cname}" + (f" · skipped: changed {skipped}" if skipped else "")
                   + (f" · {len(listed) - done - skipped} failed: {code(failed, 80)}" if failed else ""))
        return {"ephemeral_text": f"Purged {done} of {len(listed)} post(s)" +
                                  (f"; skipped: changed {skipped}" if skipped else "") +
                                  (f"; the rest failed: {failed}" if failed else "") + " — the journal keeps their text."}
    except Refused as e:
        a.journal(action=ACTION, card=pid, requester=user, result="refused", why=str(e))
        return {"ephemeral_text": f"Purge refused — {e}"}


def expire_cards(a) -> int:
    """The sweep: delete the purge cards nobody pressed within their window. → how many."""
    d = os.path.join(a.state, "purge")
    try:
        names = sorted(os.listdir(d))
    except OSError:
        return 0
    now, n = int(a.clock() * 1000), 0
    for name in names:
        if not re.fullmatch(r"[a-z0-9]{26}\.json", name):
            continue
        try:
            with open(os.path.join(d, name), encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            rec = {}
        if now < int(rec.get("until") or 0):
            continue
        pid = name[:-5]
        a.action = None
        try:
            post = a.api("GET", f"/posts/{pid}") or {}
        except urllib.error.HTTPError as e:
            if e.code != 404:
                continue
            post = {}
        if post.get("user_id") == a.edge.me() and (post.get("props") or {}).get(PURGE):
            n += 1 if _drop_card(a, pid) else 0
        else:
            try:
                os.remove(os.path.join(d, name))
            except OSError:
                pass
    return n
