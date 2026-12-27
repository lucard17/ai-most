"""Built-in slash commands of v1 (commands spec): edge handlers and the declarations of bridge / session commands.

- ``/unfollow`` — a person unfollows quiet threads of chosen bots automatically. Settings are the person's own preferences
  (``aimost_unfollow/<bot id>`` = {hours}), history — ``aimost_unfollow_log/<thread>`` = {bot, at}; who enabled it — the edge
  bot's own list (``aimost_unfollow_users/<user id>`` = {team}), otherwise there is nobody to sweep. The sweep unfollows a
  thread whose root the chosen bot wrote, last reply older than the period, no unread mentions. A new mention follows again.
- ``/bot-token`` — the owner of a bot issues its token (ephemeral answer only the caller sees; the value goes into no log or
  file) or revokes all of them; ``/bot-token key`` — the owner's button key (edge spec).
- ``/agent status [role]``, ``/agent who`` — answered from the bots' heartbeat (status spec), without the owner's machine.
- ``/agent waiting``, ``/agent mute|follow <role>`` (bridge), ``/agent ask <role> "<text>"`` (session) — command posts.
- ``/bot add <role> "<purpose>"``, ``/bot add status`` — a person orders their first bot from the chat (commands spec):
  the name and the owner come from the callback, the admin plugin's executor runs the confirmation, and every answer
  here is posted by the edge's code. The order needs the ``admin`` plugin set up on the server; without it the command
  says so ephemerally and nothing is created.
- ``/bot rename --all <old prefix> <new prefix>``, ``/bot rename <old login> <new login>``, ``/bot rename <login>
  --drop-prefix``, ``/bot rename status`` — a person renames their own bots from the chat (commands spec): the edge forms
  a ``bot-prefix-rename`` or ``bot-rename`` request with the caller as the origin and the bot owner, a confirmer presses,
  and the result comes to the person's direct message with the edge account.
- ``/user invite <login> --email <address> --role member --channel <channel> [--channel …]``, ``/user invite status``,
  ``/user invite claim <request post id>`` — a colleague asks for a person, a confirmer approves, the edge creates the
  account (admin spec, ``user-invite``). The asker and the team come from the callback; the one-time password is only ever
  the ephemeral answer of the claim (and of the press).
- ``/post expire …`` — a channel's rules by post kind and its switch, the bot-post pass on demand and its dry run;
  ``/post purge`` — a system admin or the edge owner deletes a channel's posts marked 🗑️ behind their own ✅ (admin spec,
  ``aimost_admin.postexpire`` and ``postpurge``).
- ``/merge <repo>!<N>|<repo>#<N> [<role>]`` (bridge) — the owner, a co-owner or a confirmer allows one merge to a role;
  with the role, a bot of it the caller may confirm for; without, the bot that asked where it is typed (``thread_bot``).
"""

from __future__ import annotations

import json
import os
import re
import secrets
import time
import urllib.error
import urllib.parse
from typing import TYPE_CHECKING, List, Optional

from . import attest, edgecards, heartbeat
from .commands import Call, Command, owned_bots, register
from .names import P

if TYPE_CHECKING:  # pragma: no cover
    from .edge import Edge

# ── /agent edge — what a bridge reads to compare its props prefix with the edge's (commands spec)
def edge_info() -> str:
    """``edge <version> prefix <props prefix>`` — the values ``GET /version`` reports, from the running process."""
    from . import __version__, names
    return f"edge {__version__} prefix {names.PREFIX}"


# ── /unfollow
UNF_CAT, UNF_LOG, UNF_USERS = P("unfollow"), P("unfollow_log"), P("unfollow_users")
UNF_DEFAULT_H, UNF_MIN_H, UNF_MAX_H, UNF_KEEP_S = 2.0, 0.5, 24.0 * 7, 14 * 86400
UNF_HELP = ("`/unfollow @<bot> [period]` — unfollow that bot's threads after a quiet period (`30m`, `2h`, `1d`; default 2h, "
            "from 30 minutes to 7 days) · `/unfollow @<bot> off` — turn off · `/unfollow` — my settings · "
            "`/unfollow list` — threads you were unfollowed from in 14 days")


def parse_hours(t: str) -> Optional[float]:
    m = re.fullmatch(r"(\d+(?:[.,]\d+)?)\s*(m|min|h|d)?", t.strip().lower())
    if not m:
        return None
    v = float(m.group(1).replace(",", "."))
    u = m.group(2) or "h"
    return v / 60 if u in ("m", "min") else v * 24 if u == "d" else v


def human_h(h: float) -> str:
    return f"{int(h * 60)} min" if h < 1 else f"{h:g} h" if h < 48 else f"{h / 24:g} d"


def prefs_get(edge: "Edge", uid: str, cat: str) -> dict:
    if not uid:
        return {}
    try:
        rows = edge.api("GET", f"/users/{uid}/preferences/{cat}") or []
    except urllib.error.HTTPError as x:
        if x.code == 404:
            return {}
        raise
    return {p["name"]: json.loads(p.get("value") or "{}") for p in rows}


def pref_put(edge: "Edge", uid: str, cat: str, name: str, value: dict) -> None:
    edge.api("PUT", f"/users/{uid}/preferences", [{"user_id": uid, "category": cat, "name": name, "value": json.dumps(value)}])


def pref_del(edge: "Edge", uid: str, cat: str, names: List[str]) -> None:
    if names:
        edge.api("POST", f"/users/{uid}/preferences/delete", [{"user_id": uid, "category": cat, "name": n} for n in names])


def site_url(edge: "Edge") -> str:
    try:
        return (edge.api("GET", "/config/client?format=old") or {}).get("SiteURL", "").rstrip("/")
    except Exception:
        return ""


def _uname(edge: "Edge", uid: str) -> str:
    try:
        return edge.api("GET", f"/users/{uid}")["username"]
    except Exception:
        return uid


def unfollow(call: Call) -> str:
    edge, uid, team, args = call.edge, call.user_id, call.team_id, call.args
    me = edge.me()
    if not args:
        mine = prefs_get(edge, uid, UNF_CAT)
        if not mine:
            return "No auto-unfollow.\n" + UNF_HELP
        rows = [f"- @{_uname(edge, bid)} — after {human_h(float(v.get('hours', UNF_DEFAULT_H)))} of quiet"
                for bid, v in mine.items()]
        return "Auto-unfollow from threads:\n" + "\n".join(rows) + "\n\n" + UNF_HELP
    if args[0] == "help":
        return UNF_HELP
    if args[0] == "list":
        now = time.time()
        hist = [(t, v) for t, v in sorted(prefs_get(edge, uid, UNF_LOG).items(), key=lambda kv: -kv[1].get("at", 0))
                if now - v.get("at", 0) < UNF_KEEP_S]
        if not hist:
            return "No unfollows in 14 days."
        site = site_url(edge)
        tn = edge.api("GET", f"/teams/{team}")["name"] if team else ""
        return "Unfollowed in 14 days:\n" + "\n".join(
            f"- {time.strftime('%Y-%m-%d %H:%M', time.localtime(v['at']))} · @{v.get('bot', '?')} · {site}/{tn}/pl/{t}"
            for t, v in hist)
    name = args[0].lstrip("@").lower()
    try:
        bot = edge.api("GET", f"/users/username/{urllib.parse.quote(name)}")
    except urllib.error.HTTPError:
        return f"No user @{name}.\n" + UNF_HELP
    if not bot.get("is_bot"):
        return f"@{name} is not a bot: unfollow works for bot threads only.\n" + UNF_HELP
    if len(args) > 1 and args[1].lower() in ("off", "no"):
        pref_del(edge, uid, UNF_CAT, [bot["id"]])
        if not prefs_get(edge, uid, UNF_CAT):
            pref_del(edge, me, UNF_USERS, [uid])
        edge.log(f"unfollow: {uid} — off for @{name}")
        return f"Auto-unfollow from @{name} threads is off."
    h = UNF_DEFAULT_H if len(args) < 2 else parse_hours(args[1])
    if h is None or not UNF_MIN_H <= h <= UNF_MAX_H:
        return f"Period “{args[1] if len(args) > 1 else ''}” not understood or out of bounds (30 minutes to 7 days).\n" \
               + UNF_HELP
    pref_put(edge, uid, UNF_CAT, bot["id"], {"hours": h})
    pref_put(edge, me, UNF_USERS, uid, {"team": team})
    edge.log(f"unfollow: {uid} — on for @{name}, {h:g} h")
    return f"On: unfollowing you from @{name} threads with no messages for {human_h(h)}. Settings — `/unfollow`, " \
           "history — `/unfollow list`."


def unfollow_user(edge: "Edge", uid: str, team: str, now: Optional[float] = None) -> int:
    """One person: unfollow quiet threads of the chosen bots, trim the history. → number of unfollows."""
    now = now or time.time()
    mine = prefs_get(edge, uid, UNF_CAT)
    if not mine:
        return 0
    page, done = 0, []
    while True:
        r = edge.api("GET", f"/users/{uid}/teams/{team}/threads?per_page=100&page={page}&extended=false") or {}
        th = r.get("threads") or []
        for t in th:
            post = t.get("post") or {}
            bot = post.get("user_id")
            if bot not in mine or t.get("unread_mentions"):
                continue
            last = (t.get("last_reply_at") or post.get("create_at") or 0) / 1000
            if now - last < float(mine[bot].get("hours", UNF_DEFAULT_H)) * 3600:
                continue
            try:
                edge.api("DELETE", f"/users/{uid}/teams/{team}/threads/{t['id']}/following")
                done.append((t["id"], bot))
                edge.log(f"unfollow: {uid} — unfollowed {t['id']} (bot {bot}, quiet {(now - last) / 3600:.1f} h)")
            except Exception as x:
                edge.log(f"unfollow: {uid} thread {t.get('id')}: {type(x).__name__}")
        if len(th) < 100:
            break
        page += 1
    names = {}
    for tid, bot in done:
        if bot not in names:
            names[bot] = _uname(edge, bot)
        pref_put(edge, uid, UNF_LOG, tid, {"bot": names[bot], "at": int(now)})
    pref_del(edge, uid, UNF_LOG, [k for k, v in prefs_get(edge, uid, UNF_LOG).items() if now - v.get("at", 0) >= UNF_KEEP_S])
    return len(done)


def unfollow_sweep(edge: "Edge") -> None:
    for uid, v in prefs_get(edge, edge.me(), UNF_USERS).items():
        try:
            unfollow_user(edge, uid, v.get("team", ""))
        except Exception as x:
            edge.log(f"unfollow: sweep {uid}: {type(x).__name__}")


def unfollow_loop(edge: "Edge", every_s: float) -> None:
    while True:
        time.sleep(every_s)
        try:
            unfollow_sweep(edge)
        except Exception as x:
            edge.log(f"unfollow: sweep: {type(x).__name__}")


# ── /bot-token
BT_HELP = ("`/bot-token <bot>` — issue a new token of your bot (only you see it, copy it at once) · "
           "`/bot-token <bot> revoke` — revoke all tokens of the bot · "
           "`/bot-token key` — a new personal button key (the previous one stops working) · "
           "`/bot-token key revoke` — revoke the key")


def owns_bots(edge: "Edge", uid: str) -> bool:
    page = 0
    while True:
        chunk = edge.api("GET", f"/bots?page={page}&per_page=200") or []
        if any(b.get("owner_id") == uid for b in chunk):
            return True
        if len(chunk) < 200:
            return False
        page += 1


def key_text(edge: "Edge", kid: str, gen: int, fresh: bool) -> str:
    return (("Personal button key — " if fresh else "New personal button key (the previous one no longer works) — ")
            + "put it into your bridge connection in your own terminal, not through a session (its transcript would keep "
            "the key):\n"
            f"```\nEDGE_KEY_ID={kid}\nEDGE_SECRET={edge.key_for(kid, gen)}\n```\n"
            f"`aimost connection set <connection> EDGE_KEY_ID {kid}`, then "
            "`aimost connection set <connection> EDGE_SECRET --from -`: paste the value after `EDGE_SECRET=`, Enter, Ctrl-D.\n"
            "A bridge that does not know `aimost connection` yet: put both lines into "
            "`~/.config/aimost/connections/<connection>.env` (mode 600).\n"
            "It signs buttons on posts of your bots only. Lost or leaked — `/bot-token key`.")


def key_command(edge: "Edge", uid: str, who: str, args: List[str]) -> str:
    """``/bot-token key [revoke]`` — a new generation of the owner's key, or its revocation."""
    if not edge.master:
        return "Personal button keys are not enabled on this server (no EDGE_MASTER)."
    cur = edge.keys()
    if cur is None:
        return "The keys file cannot be read — ask the edge admin to check it. No key issued."
    # edit a copy: the cache changes only after a successful write, otherwise a revocation would live in memory only
    d = json.loads(json.dumps(cur))
    kid = edge.my_kid(d, uid)

    def save(what: str) -> bool:
        try:
            edge.keys_save(d)
            edge.keys()
            return True
        except OSError as x:
            edge.log(f"keys: {what} not written ({type(x).__name__}), kid {kid}")
            return False

    if len(args) > 1 and args[1] == "revoke":
        # revocation works without bots too: they may have been taken away, the key must still go
        if not kid:
            return "No live key."
        d[kid]["revoked"] = int(time.time())
        if not save("revocation"):
            return "⚠️ Revocation NOT taken: the keys file was not written. The key still works — tell the edge admin."
        edge.log(f"keys: key revoked, kid {kid}, owner {who}")
        return "Key revoked: buttons with it are no longer accepted. A new one — `/bot-token key`."
    if not owns_bots(edge, uid):
        return "You have no bots of your own — no button key needed."
    fresh = not kid
    if fresh:
        kid = "k" + secrets.token_hex(4)
        d[kid] = {"owner_id": uid, "owner": who, "gen": 1, "created": int(time.time())}
    else:
        d[kid]["gen"] = int(d[kid].get("gen", 1)) + 1
        d[kid]["created"] = int(time.time())
    if not save("issue"):
        return "⚠️ No key issued: the keys file was not written. The previous key still works — tell the edge admin."
    edge.log(f"keys: key issued, kid {kid}, generation {d[kid]['gen']}, owner {who}")
    return key_text(edge, kid, d[kid]["gen"], fresh)


def bot_token(call: Call) -> str:
    edge, uid, who, args = call.edge, call.user_id, call.user_name or "?", call.args
    if not args or args[0] == "help":
        return BT_HELP
    # the caller and the owner are people: a bot owning a bot would hand the token to an agent
    if call.caller.get("is_bot"):
        return "A bot token is issued only by its human owner — a call from a bot is refused."
    if args[0] == "key":
        return key_command(edge, uid, who, args)   # a bot named "key" — `/bot-token @key`
    name = args[0].lstrip("@").lower()
    try:
        bot = edge.api("GET", f"/users/username/{urllib.parse.quote(name)}")
    except urllib.error.HTTPError:
        return f"No user @{name}.\n" + BT_HELP
    if not bot.get("is_bot"):
        return f"@{name} is not a bot: people's tokens are not issued this way."
    owner = (edge.api("GET", f"/bots/{bot['id']}") or {}).get("owner_id")
    try:
        owner_user = edge.api("GET", f"/users/{owner}") if owner and owner != bot["id"] else {}
    except Exception:
        owner_user = {}
    if not owner_user.get("id") or owner_user.get("is_bot"):
        return f"@{name} has no human owner — ask a chat admin to assign you (`mmctl bot assign`)."
    if owner != uid:
        return f"The owner of @{name} is @{owner_user.get('username', owner)}: only they issue its token."
    if len(args) > 1 and args[1] == "revoke":
        # all pages first, then revoke: revoking mid-walk would shift the pages. The log gets numbers only
        ids, page = [], 0
        while True:
            chunk = edge.api("GET", f"/users/{bot['id']}/tokens?page={page}&per_page=200") or []
            if not chunk:
                break
            ids += [t["id"] for t in chunk]
            page += 1
        edge.log(f"bot-token: revoking {len(ids)} token(s) of @{name} by {who}")
        done = 0
        try:
            for i in ids:
                edge.api("POST", "/users/tokens/revoke", {"token_id": i})
                done += 1
        finally:
            edge.log(f"bot-token: revoked {done} of {len(ids)} of @{name}")
        return f"Tokens of @{name} revoked: {done}. A new one — `/bot-token {name}`."
    t = edge.api("POST", f"/users/{bot['id']}/tokens", {"description": f"/bot-token {who} {time.strftime('%Y-%m-%d %H:%M')}"})
    edge.log(f"bot-token: issued for @{name} by {who}, id {t.get('id')}")
    text = (f"Token of @{name} — copy it now: only you see this message, and it is gone after a reload.\n"
            f"```\n{t['token']}\n```\nWhere: `~/.config/aimost/bots/<connection>/<role>`, mode 600. "
            f"Old tokens keep working until revoked: `/bot-token {name} revoke`, then issue a new one.")
    # the first button key comes in the same answer; an existing one is not shown again — only by `/bot-token key`
    d = edge.keys() if edge.master else None
    if d is not None and not edge.my_kid(d, uid):
        text += "\n\n" + key_command(edge, uid, who, ["key"])
    return text


# ── /agent status | who — from the heartbeat
def _age(s: float) -> str:
    return f"{int(s)} s" if s < 90 else f"{int(s // 60)} min" if s < 5400 else f"{s / 3600:.1f} h"


def _when(ms: Optional[int], now: float) -> str:
    if not ms:
        return "—"
    t = time.localtime(ms / 1000)
    return time.strftime("%H:%M" if t[:3] == time.localtime(now)[:3] else "%Y-%m-%d %H:%M", t)


def _row(u: dict, hb: Optional[dict], now: float) -> str:
    if not hb:
        return f"- @{u['username']} — no heartbeat yet"
    return (f"- @{u['username']}" + (f" ({hb['role']})" if hb.get("role") and hb["role"] != u["username"] else "")
            + f" — {hb['state']} · unread {hb['unread']} · last turn {_when(hb.get('last_turn'), now)}")


def status_text(edge: "Edge", bots: List[dict], now: Optional[float] = None) -> str:
    now = time.time() if now is None else now
    if not bots:
        return "You have no bots."
    beats = [(u, heartbeat.fetch(edge.api, u["id"])) for u in bots]
    newest = max((hb["seen"] for _, hb in beats if hb), default=None)
    rows = [_row(u, hb, now) for u, hb in beats]
    if newest is None:
        return "Bridge never seen: no heartbeat from your bots.\n" + "\n".join(rows)
    age = now - newest / 1000
    if age > heartbeat.STALE_S:
        return f"Bridge offline since {_when(newest, now)} — last known state:\n" + "\n".join(rows)
    return "\n".join(rows) + f"\n_data {_age(max(0.0, age))} old_"


def agent_who(call: Call) -> str:
    return status_text(call.edge, owned_bots(call.edge, call.user_id))


def _status(call: Call) -> str:
    if call.args:                   # `/agent status <role>` — resolved here, the role arg is optional
        from .commands import find_bot
        bot = find_bot(call.edge, call.args[0], call.user_id)
        if bot is None:
            return f"No bot for role `{call.args[0]}`."
        if call.edge.bot_owner(bot["id"]) != call.user_id:
            return f"@{bot['username']} is not your bot."
        return status_text(call.edge, [bot])
    return status_text(call.edge, owned_bots(call.edge, call.user_id))


# ── /bot add — a person orders their first bot from the chat (the admin plugin executes the confirmed order)
BOT_ADD_HELP = ('`/bot add <role> "<what it is for>"` — order a bot named `@<your login>-<role>` (or '
                '`@<your claimed prefix>-<role>` — `/bot prefix`): this command carries your name, the server vouches '
                'for it, a confirmer approves — then the bot is yours · `/bot add status` — your requests and their '
                'state')
BOT_ROLE = re.compile(r"[a-z0-9][a-z0-9._-]{0,31}")
BOT_PURPOSE_MAX = 160
_ADD_STATES = {"ordered": "recorded", "asked": "recorded", "started": "confirmed", "held": "confirmed",
               "done": "created", "partial": "created", "declined": "refused", "refused": "refused",
               "error": "failed"}
_PREFIX_STATES = {"ordered": "recorded", "asked": "recorded", "started": "confirmed",
                  "done": "claimed", "partial": "claimed", "declined": "refused", "refused": "refused",
                  "error": "failed"}


def bot_add(call: Call) -> str:
    edge, args = call.edge, call.args
    if not args or args[0] == "help":
        return BOT_ADD_HELP
    if args[0] == "status":
        return bot_add_status(call)
    # the process that runs edge commands is the edge: it enables plugins by name in AIMOST_PLUGINS (extensions spec)
    from .connections import _split
    if "admin" not in _split(os.environ.get("AIMOST_PLUGINS", "")):
        return "Ordering bots is not set up on this server — ask the chat admin to enable the admin plugin."
    from aimost_admin import executor
    role = args[0].lstrip("@").lower()
    purpose = " ".join(args[1:]).strip()
    login = (call.user_name or "").strip().lower()
    if not login:
        return "The command did not carry your login — run it once more from your account."
    if not BOT_ROLE.fullmatch(role):
        return ("A role is letters, digits, `.`, `_`, `-` — nothing to name `" + role + "`.\n" + BOT_ADD_HELP)
    admin = executor.admin(edge)
    # a claimed prefix replaces the login in future names: the caller's latest executed claim, if not displaced
    claimed = admin.active_prefix(login)
    name = f"{claimed}-{role}" if claimed else f"{login}-{role}"
    if not executor.NAME.fullmatch(name):
        return f"`@{name}` does not fit the name rule (64 characters together) — try a shorter role."
    if not purpose:
        return 'Say what the bot is for: `/bot add ' + role + ' "<purpose>"`'
    if len(purpose) > BOT_PURPOSE_MAX:
        return f"Say it shorter than {BOT_PURPOSE_MAX} characters — one line is enough."
    if not call.team_id:
        return "Order your bot in a channel of a team — the bot is created in that team."
    try:
        team = edge.api("GET", f"/teams/{call.team_id}")["name"]
    except Exception:
        return "The team of this channel is not visible — run the command once more."
    req = {"action": "bot-create", "origin": login, "why": f"/bot add: {purpose}",
           "target": {"team": team, "username": name, "display_name": name, "description": purpose,
                      "owner": login, "channels": []}}
    try:
        executor.validate(req, admin.origins())
    except executor.Refused as e:
        return f"Cannot order: {e}"
    try:
        edge.api("GET", f"/users/username/{name}")
        return f"Name `@{name}` is taken already — order a different role."
    except urllib.error.HTTPError as x:
        if x.code != 404:
            return "The chat did not answer — nothing was ordered, try again."
    except Exception:
        return "The chat did not answer — nothing was ordered, try again."
    try:
        pid, out = admin.command_request(req, login)
    except executor.Refused as e:
        return f"Cannot order: {e}"
    if out.startswith("admin: refused — "):
        return f"Cannot order — {out[len('admin: refused — '):]}"
    return (f"Ordered `@{name}` — request `{pid}` recorded. A confirmer has 15 minutes to press; "
            f"until then nothing exists. Your requests — `/bot add status`.")


def bot_add_status(call: Call) -> str:
    from aimost_admin import executor
    login = (call.user_name or "").strip().lower()
    path = os.path.join(executor.admin(call.edge).state, "journal.jsonl")
    recs = []
    try:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                try:
                    recs.append(json.loads(raw))
                except ValueError:
                    pass
    except OSError:
        recs = []
    mine: dict = {}
    for j in recs:
        pid, st = j.get("target"), _ADD_STATES.get(j.get("result"))
        if not pid or not st or j.get("action") not in (None, "bot-create"):
            continue
        cur = mine.get(pid)
        if cur is None and j.get("origin") != login:
            continue                       # a press refusal is read only for a request already anchored here
        why = j.get("why") or (f"declined by @{j['confirmed_by']}" if j.get("confirmed_by") else "")
        at = j.get("at", 0)
        if cur is None:
            mine[pid] = [at, st, why, j.get("bot") or ""]
        elif at >= cur[0]:
            cur[0], cur[1] = at, st
            if why:
                cur[2] = why
            cur[3] = j.get("bot") or cur[3]
    if not mine:
        return "Nothing recorded for you yet.\n" + BOT_ADD_HELP
    now = time.localtime()
    rows = []
    for pid, (at, st, why, bot) in sorted(mine.items(), key=lambda kv: -kv[1][0])[:15]:
        t = time.localtime(at / 1000)
        when = time.strftime("%H:%M" if t[:3] == now[:3] else "%Y-%m-%d %H:%M", t)
        rows.append(f"- @{bot or '?'} — {st} · {when}" + (f" · {why[:80]}" if why and st == "refused" else ""))
    return "Your bot requests:\n" + "\n".join(rows) + "\n\n" + BOT_ADD_HELP


# ── /bot prefix — a person claims a short bot-name prefix (held while a carrying bot lives; names only future bots)
BOT_PREFIX_HELP = ('`/bot prefix <short>` — claim a short prefix once: the bots you order from then on are named '
                   '`@<short>-<role>` instead of `@<your login>-<role>` · held while you own such a bot, and it '
                   'never renames a live one · `/bot prefix status` — your claims and their state')


def bot_prefix(call: Call) -> str:
    edge, args = call.edge, call.args
    if not args or args[0] == "help":
        return BOT_PREFIX_HELP
    if args[0] == "status":
        return bot_prefix_status(call)
    from .connections import _split
    if "admin" not in _split(os.environ.get("AIMOST_PLUGINS", "")):
        return "Claiming bot prefixes is not set up on this server — ask the chat admin to enable the admin plugin."
    from aimost_admin import executor
    tok = args[0].lstrip("@").lower()
    login = (call.user_name or "").strip().lower()
    if not login:
        return "The command did not carry your login — run it once more from your account."
    if len(args) > 1:
        return "A prefix is one short word: `/bot prefix " + tok + "`"
    if not BOT_ROLE.fullmatch(tok):
        return ("A prefix is letters, digits, `.`, `_`, `-` — nothing to name `" + tok + "`.\n" + BOT_PREFIX_HELP)
    if tok in executor.RESERVED_PREFIXES:
        return f"`{tok}` is a word of this command — your bots would be unorderable."
    req = {"action": "bot-prefix-claim", "origin": login, "why": f"/bot prefix: {tok}",
           "target": {"token": tok, "claimant": login, "claimant_id": call.user_id}}
    admin = executor.admin(edge)
    try:
        executor.validate(req, admin.origins())
    except executor.Refused as e:
        return f"Cannot claim: {e}"
    holder = admin.prefix_holder(tok)
    if holder and holder != login:
        return (f"`{tok}` is held by @{holder} while their `@{tok}-…` bot lives — one person at a time. "
                "When those bots are retired the prefix is free again — for anybody.")
    try:
        pid, out = admin.command_request(req, login)
    except executor.Refused as e:
        return f"Cannot claim: {e}"
    if out.startswith("admin: refused — "):
        return f"Cannot claim — {out[len('admin: refused — '):]}"
    return (f"Claim of `{tok}` recorded — request `{pid}`. From now `@{tok}-<role>` names your new bots; a confirmer "
            f"has 15 minutes to press, until then nothing exists. Your claims — `/bot prefix status`.")


def bot_prefix_status(call: Call) -> str:
    from aimost_admin import executor
    login = (call.user_name or "").strip().lower()
    path = os.path.join(executor.admin(call.edge).state, "journal.jsonl")
    recs = []
    try:
        with open(path, encoding="utf-8") as f:
            for raw in f:
                try:
                    recs.append(json.loads(raw))
                except ValueError:
                    pass
    except OSError:
        recs = []
    mine: dict = {}
    for j in recs:
        pid, st = j.get("target"), _PREFIX_STATES.get(j.get("result"))
        if not pid or not st or j.get("action") not in (None, "bot-prefix-claim"):
            continue
        cur = mine.get(pid)
        if cur is None and j.get("origin") != login:
            continue                       # a press refusal is read only for a request already anchored here
        why = j.get("why") or (f"declined by @{j['confirmed_by']}" if j.get("confirmed_by") else "")
        at = j.get("at", 0)
        if cur is None:
            mine[pid] = [at, st, why, j.get("token") or ""]
        elif at >= cur[0]:
            cur[0], cur[1] = at, st
            if why:
                cur[2] = why
            cur[3] = j.get("token") or cur[3]
    if not mine:
        return "Nothing recorded for you yet.\n" + BOT_PREFIX_HELP
    now = time.localtime()
    rows = []
    for pid, (at, st, why, tok) in sorted(mine.items(), key=lambda kv: -kv[1][0])[:15]:
        t = time.localtime(at / 1000)
        when = time.strftime("%H:%M" if t[:3] == now[:3] else "%Y-%m-%d %H:%M", t)
        rows.append(f"- `{tok or '?'}` — {st} · {when}" + (f" · {why[:80]}" if why and st == "refused" else ""))
    return "Your prefix claims:\n" + "\n".join(rows) + "\n\n" + BOT_PREFIX_HELP


# ── /bot rename — a person renames their own bots; the admin plugin's executor renames them behind a card
BOT_RENAME_HELP = ("`/bot rename --all <old prefix> <new prefix>` — move all your bots from `@<old prefix>-…` to "
                   "`@<new prefix>-…` · `/bot rename <old login> <new login>` — rename one of your bots to any free name · "
                   "`/bot rename <login> --drop-prefix` — take your prefix off one bot's name · a confirmer approves each "
                   "request, and the bots keep their ids, tokens and posts; the result comes to your direct message with "
                   "the edge account · `/bot rename status` — your rename requests and their state")
BOT_RENAME_USAGE = ("Usage: `/bot rename --all <old prefix> <new prefix>` · `/bot rename <old login> <new login>` · "
                    "`/bot rename <login> --drop-prefix` · `/bot rename status`")
_RENAME_STATES = {"ordered": "recorded", "asked": "recorded", "started": "confirmed", "done": "done",
                  "partial": "partial", "declined": "declined", "refused": "refused", "error": "failed"}


def _rename_parse(args: List[str]):
    """→ ("all", old prefix, new prefix) | ("one", old login, new login) | ("drop", login, None), or None — the usage
    line. Only the three forms: no other flag, no extra word."""
    from aimost_admin import executor
    words = [a.lstrip("@").lower() for a in args]
    if len(args) == 3 and args[0] == "--all":
        old, new = words[1:]
        if all(executor.NAME.fullmatch(x) for x in (old, new)):
            return "all", old, new
        return None
    if len(args) == 2 and args[1] == "--drop-prefix" and executor.NAME.fullmatch(words[0]):
        return "drop", words[0], None
    if len(args) == 2 and all(executor.NAME.fullmatch(x) for x in words):
        return "one", words[0], words[1]
    return None


def bot_rename(call: Call) -> str:
    edge, args = call.edge, call.args
    if not args or args == ["help"]:
        return BOT_RENAME_HELP
    from .connections import _split
    if "admin" not in _split(os.environ.get("AIMOST_PLUGINS", "")):
        return "Renaming bots is not set up on this server — ask the chat admin to enable the admin plugin."
    if call.caller.get("is_bot"):
        return "A request comes from a person — a bot cannot rename bots."
    from aimost_admin import executor
    login = (call.user_name or "").strip().lower()
    if not login:
        return "The command did not carry your login — run it once more from your account."
    admin = executor.admin(edge)
    if args == ["status"]:
        return bot_rename_status(call)
    form = _rename_parse(args)
    if form is None:
        return BOT_RENAME_USAGE
    kind, old, new = form

    def refuse(action: str, why: str, what: str) -> str:
        admin.journal(action=action, origin=login, requester=login, result="refused", why=why, what=what)
        return f"Cannot rename — {why}"

    if kind == "all":
        # the bot owner of the batch is the caller: no word of the command names another person
        req = {"action": "bot-prefix-rename", "origin": login, "why": f"/bot rename --all {old} {new}",
               "target": {"owner": login, "prefix": old, "new_prefix": new}}
    else:
        # only the caller's own bot, whatever EDGE_ADMIN_ORIGINS names: the chat form never reaches another's bot
        try:
            bot = edge.api("GET", f"/users/username/{old}")
        except urllib.error.HTTPError as x:
            if x.code != 404:
                return "The chat did not answer — nothing was asked, try again."
            bot = None
        except Exception:
            return "The chat did not answer — nothing was asked, try again."
        if not bot or not bot.get("is_bot") or edge.bot_owner(bot["id"]) != call.user_id:
            return refuse("bot-rename", f"@{old} is not your bot: you rename only the bots you own.",
                          f"@{old} → @{new or '…'}")
        target = {"username": old, "new_username": new}
        if kind == "drop":
            pre = admin._owned_prefix(login, old)
            if not pre:
                return refuse("bot-rename", f"@{old} has no prefix to drop: no prefix of yours leads its name.",
                              f"@{old} → (no prefix)")
            target = {"username": old, "new_username": old[len(pre) + 1:], "drop_prefix": True}
        req = {"action": "bot-rename", "origin": login, "why": "/bot rename " + " ".join(args)[:150],
               "target": target}
    try:
        pid, out = admin.command_request(req, login, notify=call.user_id)
    except executor.Refused as e:
        why = str(e)
        if "is asked only by" in why:
            why += (" — renaming bots from the chat is opened by the chat admin in the edge's `EDGE_ADMIN_ORIGINS` "
                    f"(`{req['action']}`)")
        return f"Cannot rename: {why}"
    if out.startswith(executor.REFUSED_AS):
        return f"Cannot rename — {out[len(executor.REFUSED_AS):]}"
    plan = admin.last_plan or {}
    d = plan.get("data") or {}
    pairs = ([f"@{x['old']} → @{x['new']}" + (" (disabled)" if x.get("disabled") else "") for x in d.get("pairs") or []]
             if req["action"] == "bot-prefix-rename" else [f"@{d.get('old')} → @{d.get('new')}"])
    notes = [n[len("Note: "):] if n.startswith("Note: ") else n for n in plan.get("notes") or []]
    return (f"Recorded — request `{pid}`: " + ", ".join(pairs) + "."
            + "".join(f"\nA confirmer will read: {n}." for n in notes)
            + f"\nA confirmer has {executor.TTL_S // 60} minutes to press; until then nothing changes. The result comes to "
              "your direct message with the edge account. Your renames — `/bot rename status`.")


def bot_rename_status(call: Call) -> str:
    """The caller's rename requests from the edge's journal: recorded, confirmed, done, partial, declined, expired,
    refused, failed — the newest 15."""
    from aimost_admin import executor
    login = (call.user_name or "").strip().lower()
    adm = executor.admin(call.edge)
    now_ms = int(adm.clock() * 1000)
    mine: dict = {}
    for j in adm._journal_records():
        act, pid, res = j.get("action"), j.get("target"), j.get("result")
        st = _RENAME_STATES.get(res)
        if not st or act not in (None,) + executor.RENAMES:
            continue
        why = j.get("why") or (f"declined by @{j['confirmed_by']}" if j.get("confirmed_by") else "")
        if res == "refused" and act is None:
            if str(why).startswith("15 minutes passed"):
                st = "expired"
            elif not j.get("spent"):
                continue                    # a press that did not count (not a confirmer, the asker's own): the card lives
        at = j.get("at", 0)
        if not pid:                         # refused before any request post: a row of its own
            if act and j.get("origin") == login:
                mine[f"refused-{at}-{len(mine)}"] = [at, st, why, j.get("what") or "?"]
            continue
        cur = mine.get(pid)
        if cur is None:
            if act is None or j.get("origin") != login:
                continue                    # a press refusal is read only for a request already anchored here
            mine[pid] = [at, st, why, j.get("what") or "?"]
        elif at >= cur[0]:
            cur[0], cur[1] = at, st
            if why:
                cur[2] = why
            cur[3] = j.get("what") or cur[3]
    if not mine:
        return "Nothing recorded for you yet.\n" + BOT_RENAME_HELP
    now = time.localtime()
    rows = []
    for at, st, why, what in sorted(mine.values(), key=lambda v: -v[0])[:15]:
        if st == "recorded" and now_ms - at > executor.TTL_S * 1000:
            st = "expired"                  # nobody pressed within the window
        t = time.localtime(at / 1000)
        when = time.strftime("%H:%M" if t[:3] == now[:3] else "%Y-%m-%d %H:%M", t)
        rows.append(f"- {what} — {st} · {when}" + (f" · {str(why)[:80]}" if why and st in ("refused", "failed") else ""))
    return "Your bot renames:\n" + "\n".join(rows) + "\n\n" + BOT_RENAME_HELP


# ── /user invite — a colleague asks for a person; the admin plugin's executor creates the account behind a card
USER_INVITE_HELP = ("`/user invite <login> --email <address> --role member --channel <channel> [--channel …]` — ask for a "
                    "person: a confirmer approves, then the account is made with a one-time password only the confirmer "
                    "sees; every flag but `--channel` is needed, `--channel` is a public channel (at most 10) · "
                    "`/user invite status` — your requests and their state · "
                    "`/user invite claim <request post id>` — the confirmer who pressed takes the one-time password "
                    "again, once · `status`, `claim` and `help` are words of the command, not a login")
USER_INVITE_USAGE = ("Usage: `/user invite <login> --email <address> --role member --channel <channel> [--channel …]` "
                     "· `/user invite status` · `/user invite claim <request post id>`")
_INVITE_FLAGS = ("--email", "--role", "--channel")


def _invite_parse(args: List[str]):
    """→ (login, {"email", "role", "channels"}) or None (the usage line). Flags are taken only from the words of the
    command: a flag twice (but ``--channel``), an unknown one, a missing value and a stray word are all usage."""
    from aimost_admin import executor
    if not args or args[0].startswith("--") or not executor.NAME.fullmatch(args[0].lstrip("@").lower()):
        return None
    got: dict = {}
    channels: List[str] = []
    rest = args[1:]
    while rest:
        flag = rest.pop(0)
        if flag not in _INVITE_FLAGS or not rest or rest[0].startswith("--"):
            return None
        val = rest.pop(0)
        if flag == "--channel":
            channels.append(val.lstrip("~").lower())
        elif flag in got:
            return None
        else:
            got[flag] = val
    if "--email" not in got or got.get("--role") not in ("member", "guest"):
        return None
    return args[0].lstrip("@").lower(), {"email": got["--email"], "role": got["--role"], "channels": channels}


INVITE_WORDS = ("status", "claim", "help")


def user_invite(call: Call) -> str:
    edge, args = call.edge, call.args
    if args and args[0] in INVITE_WORDS and any(a.startswith("--") for a in args[1:]):
        return ("`status`, `claim` or `help` are words of this command, not a login to invite — the first word after "
                "`/user invite` is the login only when it is none of them; an operator makes such an account by hand.")
    if not args or args[0] == "help":
        return USER_INVITE_HELP
    from .connections import _split
    if "admin" not in _split(os.environ.get("AIMOST_PLUGINS", "")):
        return "Inviting is not set up on this server — ask the chat admin to enable the admin plugin."
    if call.caller.get("is_bot"):
        return "A request comes from a person — a bot cannot invite."
    from aimost_admin import executor
    login = (call.user_name or "").strip().lower()
    if not login:
        return "The command did not carry your login — run it once more from your account."
    admin = executor.admin(edge)
    if args[0] == "status":
        return admin.invite_status(login)
    if args[0] == "claim":          # the confirmer who pressed claims: no origin is needed, the executor checks who pressed
        out = admin.invite_claim(call.user_id, args[1] if len(args) == 2 else "")
        return ("Cannot claim — " + out[len("admin: refused — "):]) if out.startswith("admin: refused — ") else out
    if login not in admin.origins().get("user-invite", ()):
        return "Inviting is not open to you — ask the chat admin to name you for it."
    parsed = _invite_parse(args)
    if parsed is None:
        return USER_INVITE_USAGE
    who, flags = parsed
    if not call.team_id:
        return "Ask in a channel of a team — the person joins that team."
    try:
        team = edge.api("GET", f"/teams/{call.team_id}")["name"]
    except Exception:
        return "The team of this channel is not visible — run the command once more."
    req = {"action": "user-invite", "origin": login, "why": f"/user invite: @{who}",
           "target": {"team": team, "login": who, "email": flags["email"], "role": flags["role"],
                      "channels": flags["channels"]}}
    try:                                    # the form is checked inside: every refusal is a journal line
        pid, out = admin.command_request(req, login)
    except executor.Refused as e:
        return f"Cannot invite: {e}"
    if out.startswith("admin: refused — "):
        return f"Cannot invite — {out[len('admin: refused — '):]}"
    return (f"Recorded — request `{pid}` for @{who}. A confirmer has 15 minutes to press; until then nothing exists. "
            "Your requests — `/user invite status`.")


# ── /post delete — a person asks the edge to delete posts; the admin plugin's executor deletes them behind a card
POST_DELETE_USAGE = ('Usage: `/post delete <link or post id> [<link or post id>…] "<why>"` — at most 100 posts of this '
                     "server, the reason last and in quotes")
POST_DELETE_MAX = 100
_POST_ID = re.compile(r"[a-z0-9]{26}")


def _post_delete_help(edge: "Edge") -> str:
    return (POST_DELETE_USAGE + " · a confirmer approves, then the posts are deleted for good, a copy kept by the edge · "
            "you must be a member of the channel of every post (a request post a bot left in its direct message with the "
            "edge: its bot owner) · who may ask: the people named for `posts-delete` "
            "in the edge's `EDGE_ADMIN_ORIGINS`, by default the edge owner")


def _post_ids(edge: "Edge", words: List[str]) -> Optional[List[str]]:
    """Links of this server's posts or bare ids → ids in order, each once; None — the usage line."""
    site = None
    out: List[str] = []
    for w in words:
        pid = w.strip().lower()
        if "/" in pid:
            if site is None:
                site = site_url(edge).lower()
            m = re.fullmatch(r"(https?://[^/]+(?:/[^/]+)*?)/[^/]+/pl/([a-z0-9]{26})/?", pid)
            if not site or not m or m.group(1) != site:
                return None
            pid = m.group(2)
        if not _POST_ID.fullmatch(pid):
            return None
        if pid not in out:
            out.append(pid)
    return out if 0 < len(out) <= POST_DELETE_MAX else None


def post_delete(call: Call) -> str:
    edge, args = call.edge, call.args
    if not args or args[0] == "help":
        return _post_delete_help(edge)
    from .connections import _split
    if "admin" not in _split(os.environ.get("AIMOST_PLUGINS", "")):
        return "Deleting posts is not set up on this server — ask the chat admin to enable the admin plugin."
    if call.caller.get("is_bot"):
        return "A request comes from a person — a bot cannot ask to delete posts."
    from aimost_admin import executor
    login = (call.user_name or "").strip().lower()
    if not login:
        return "The command did not carry your login — run it once more from your account."
    admin = executor.admin(edge)
    if login not in admin.origins().get("posts-delete", ()) and "*" not in admin.origins().get("posts-delete", ()):
        return "Deleting posts is not open to you — ask the chat admin to name you for `posts-delete`."
    if len(args) < 2 or not args[-1].strip():
        return POST_DELETE_USAGE
    ids = _post_ids(edge, args[:-1])
    if ids is None:
        return POST_DELETE_USAGE
    for n, pid in enumerate(ids, 1):                       # what the asker cannot read is not described, nor told apart
        try:
            post = edge.api("GET", f"/posts/{pid}") or {}
            try:
                edge.api("GET", f"/channels/{post['channel_id']}/members/{call.user_id}")
            except Exception:
                # a request post a bot's bridge left in its direct message with the edge: its bot owner or the edge
                # owner asks for it in place of a member (admin spec)
                bot = admin.request_residue(post)
                if not bot or not admin.residue_asker(bot, login):
                    raise
        except Exception:
            return f"Cannot delete — post {n} is not found or not visible to you."
    why = args[-1].strip()
    req = {"action": "posts-delete", "origin": login, "why": f"/post delete: {why}"[:300], "target": {"post_ids": ids}}
    try:                                    # the form is checked inside: every refusal is a journal line
        pid, out = admin.command_request(req, login)
    except executor.Refused as e:
        return f"Cannot delete: {e}"
    if out.startswith("admin: refused — "):
        return f"Cannot delete — {out[len('admin: refused — '):]}"
    return (f"Recorded — request `{pid}` to delete {len(ids)} post{'s' if len(ids) > 1 else ''}. A confirmer has 15 "
            "minutes to press; until then nothing is deleted.")


# ── /post expire — bot posts that go by themselves: a channel's rules, the pass on demand, its dry run (admin spec)
POST_EXPIRE_USAGE = ("Usage: `/post expire rule <kind> <3d|12h|30m|off>` — in this channel a bot post of that kind goes "
                     "after that long (kinds: status, mr, report, discussion) · `/post expire channel off|on` — no bot "
                     "post of this channel goes by itself, or again · `/post expire rules` — the rules of this channel "
                     "(rules and the switch: the channel admins and the edge owner) · `/post expire --dry-run` — what "
                     "the pass would delete and why the rest stay; nothing is deleted · `/post expire --now` — run the "
                     "pass (the edge owner and the admin confirmers)")


def _rules_text(a, cid: str) -> str:
    from aimost_admin import postexpire as pe
    r = pe.rules_for(a, cid)
    lines = ["**Post expiry rules of this channel**"]
    if not pe.enabled(a):
        lines.append("_Post expiry is off on this edge (`EDGE_POST_EXPIRE`): the rules are kept but nothing goes and "
                     "no ⏳ is put until the edge's admin switches it on._")
    if pe.channel_off(a, cid):
        lines.append("_This channel is switched off: no bot post here goes by itself (`/post expire channel on`)._")
    for k in pe.KINDS:
        v, src = r.get(k, ("", "", 0))[:2]
        lines.append(f"- `{k}` — " + (("stays" if v == "off" else f"goes after {v}") +
                                       (" · edge default" if src == "default" else "") if v else "stays (no rule)"))
    lines.append("A rule counts from when it was set, never back; a post's own `--expire` is stronger than a rule; ♾️ by "
                 "its bot's owner keeps it for good.")
    return "\n".join(lines)


def _channel_admin(call: Call, is_owner: bool) -> bool:
    if is_owner:
        return True
    try:
        m = call.edge.api("GET", f"/channels/{call.channel_id}/members/{call.user_id}") or {}
    except Exception:
        return False
    return bool(m.get("scheme_admin"))


def post_expire(call: Call) -> str:
    edge, args = call.edge, [a.lower() for a in call.args]
    if not args or args[0] == "help":
        return POST_EXPIRE_USAGE
    from .connections import _split
    if "admin" not in _split(os.environ.get("AIMOST_PLUGINS", "")):
        return "Post expiry is not set up on this server — ask the chat admin to enable the admin plugin."
    if call.caller.get("is_bot"):
        return "Post expiry is set by people, not by bots."
    from aimost_admin import executor, postexpire as pe
    a = executor.Admin(edge)
    try:
        is_owner = call.user_id == edge.edge_owner_id()
    except Exception:
        is_owner = False
    if args == ["rules"]:
        return _rules_text(a, call.channel_id)
    if args[0] in ("rule", "channel"):
        if args[0] == "rule" and (len(args) != 3 or args[1] not in pe.KINDS
                                  or (args[2] != "off" and pe.duration_ms(args[2]) is None)):
            return POST_EXPIRE_USAGE
        if args[0] == "channel" and (len(args) != 2 or args[1] not in ("on", "off")):
            return POST_EXPIRE_USAGE
        if not _channel_admin(call, is_owner):
            return "Rules of a channel are set by its channel admins and the edge owner — ask one of them."
        if args[0] == "rule":
            pe.set_rule(a, call.channel_id, args[1], args[2])
            a.journal(action="post-expire-rule", by=call.user_name, channel=call.channel_id, kind=args[1], rule=args[2],
                      result="set")
            said = (f"Rule set: `{args[1]}` posts of bots here " +
                    ("stay." if args[2] == "off" else f"go after {args[2]}; the edge puts ⏳ and the days left on "
                     "them at its next pass."))
        else:
            pe.set_channel(a, call.channel_id, args[1] == "on")
            a.journal(action="post-expire-channel", by=call.user_name, channel=call.channel_id, switch=args[1],
                      result="set")
            said = ("This channel is switched on again: its rules apply at the next pass." if args[1] == "on" else
                    "This channel is switched off: no bot post here goes by itself, and the next pass takes the "
                    "edge's ⏳ off. The rules are kept.")
        return said + "\n\n" + _rules_text(a, call.channel_id)
    if args not in (["--dry-run"], ["--now"]):
        return POST_EXPIRE_USAGE
    if not (is_owner or call.user_id in a.confirmers()):
        return "The post pass is run by the edge owner and the admin confirmers."
    if args == ["--now"] and not pe.enabled(a):
        return ("Post expiry is off on this edge (`EDGE_POST_EXPIRE`) — no pass runs; `/post expire --dry-run` shows "
                "what it would do.")
    dry = args == ["--dry-run"]
    pe.spawn(lambda: _post_expire_job(edge, call.user_id, call.user_name or call.user_id, dry))
    return ("Started — the " + ("dry run" if dry else "pass") + " reads every bot channel; its report comes to your "
            "direct message with the edge account.")


def _post_expire_job(edge: "Edge", uid: str, by: str, dry: bool) -> None:
    """A pass or dry run off the slash command's request (the edge serves one request at a time): its report goes to
    the caller's direct message with the edge account; a failure is a log line and a short note there."""
    from aimost_admin import executor, postexpire as pe
    try:
        text = pe.run(executor.Admin(edge), by, dry=dry)
    except Exception as e:
        edge.log(f"admin: post-expire by {by}: {type(e).__name__}: {e}")
        text = f"The post expiry {'dry run' if dry else 'pass'} did not finish ({type(e).__name__}) — see the edge log."
    try:
        dm = edge.api("POST", "/channels/direct", [uid, edge.me()])["id"]
        edge.api("POST", "/posts", {"channel_id": dm, "message": text})
    except Exception as e:
        edge.log(f"admin: post-expire report to {by}: {type(e).__name__}")


# ── /post purge — a system admin or the edge owner deletes the posts of a channel marked 🗑️, behind their own ✅
def _post_purge_help() -> str:
    from aimost_admin import postpurge
    return (f"`/post purge` — in a channel: the edge lists the posts here that carry a 🗑️ (anyone's) on a card; your ✅ "
            f"within {postpurge.window_min()} minutes deletes exactly those, their text kept in the edge's journal. A "
            "system admin or the edge owner. Never: a pinned post, a root whose thread has another person's reply, the "
            "admin log channel.")


def post_purge(call: Call) -> str:
    edge, args = call.edge, call.args
    if args and args[0].lower() == "help":
        return _post_purge_help()
    if args:
        return "Usage: `/post purge` — no arguments; type it in the channel to purge."
    from .connections import _split
    if "admin" not in _split(os.environ.get("AIMOST_PLUGINS", "")):
        return "Purging is not set up on this server — ask the chat admin to enable the admin plugin."
    from aimost_admin import executor, postpurge
    a = executor.Admin(edge)
    if not postpurge.may_purge(a, call.caller):
        return "A purge is for a system admin and the edge owner."
    try:
        return postpurge.ask(a, call)
    except Exception as e:
        edge.log(f"admin: posts-purge by {call.user_name}: {type(e).__name__}: {e}")
        return f"The purge did not start ({type(e).__name__}) — see the edge log."


# ── /merge
MERGE_ARGS = "<repo>!<N>|<repo>#<N> [<role>]"
MERGE_USAGE = f"Usage: `/merge {MERGE_ARGS}`"
MERGE_NO_ROLE = " — outside a thread where a role's bot asked, name the role: `<role>`."


def _role_bot(edge: "Edge", uid: str) -> Optional[dict]:
    """The user ``uid`` when it is a live bot other than the edge account, else None."""
    if not uid or uid == edge.me():
        return None
    u = edge.api("GET", f"/users/{uid}") or {}
    return u if u.get("is_bot") and not u.get("delete_at") else None


def thread_bot(edge: "Edge", root_id: str, channel_id: str, caller_id: str) -> Optional[dict]:
    """The bot that asked where a ``/merge`` without a role is typed: the thread root's bot (its post, or a card of the
    edge account it requested); else the one role bot that posted in the thread (a card's requester counts); else, in a
    direct message between the caller and a bot, that bot. None — none, or several in the thread. A failed read raises."""
    if root_id:
        posts = sorted(((edge.api("GET", f"/posts/{root_id}/thread") or {}).get("posts") or {}).values(),
                       key=lambda x: (x.get("id") != root_id, x.get("create_at", 0)))
        root = posts[0] if posts and posts[0].get("id") == root_id else edge.api("GET", f"/posts/{root_id}") or {}

        def asker(post: dict) -> str:
            card = attest.card_of(post, edge.me())
            return card["requester"] if card else str(post.get("user_id") or "")
        bot = _role_bot(edge, asker(root))
        if bot:
            return bot
        found: dict = {}
        for post in posts:
            uid = asker(post)
            if uid and uid not in found:
                found[uid] = _role_bot(edge, uid)
        bots = [b for b in found.values() if b]
        if len(bots) > 1:
            return None
        if bots:
            return bots[0]
    if channel_id:
        ch = edge.api("GET", f"/channels/{channel_id}") or {}
        ids = str(ch.get("name") or "").split("__")
        if ch.get("type") == "D" and len(ids) == 2 and caller_id in ids:
            return _role_bot(edge, ids[1] if ids[0] == caller_id else ids[0])
    return None


def merge_role_bot(edge: "Edge", name: str, caller_id: str, in_thread: Optional[dict]):
    """The bot of role ``name`` the caller may confirm a merge for. The caller's own bots of the role come first (the one
    of the thread, when it is one of them); only without any, a bot whose bridge names the caller among the role's
    confirmers in its heartbeat. In a thread where another's bot of that role asked, a caller it does not list is
    refused. A string — the answer."""
    from .commands import _bots
    name = name.lstrip("@").lower()
    ids = [b["user_id"] for b in _bots(edge) if not b.get("delete_at") and b.get("user_id") != edge.me()]
    users = (edge.api("POST", "/users/ids", ids) or []) if ids else []
    exact = [u for u in users if u.get("username", "").lower() == name]
    cands = exact or [u for u in users if u.get("username", "").lower().endswith("-" + name)]
    owned = [u for u in cands if edge.bot_owner(u["id"]) == caller_id]
    refused = f"You may not confirm a merge for role `{name}` — nothing sent."

    def pick(pool: List[dict]):
        if in_thread and any(u["id"] == in_thread["id"] for u in pool):
            return in_thread
        if len(pool) > 1:
            return f"Several bots of role `{name}` — name one by its login: " + ", ".join(
                "`" + u["username"] + "`" for u in pool)
        return pool[0] if pool else refused
    if in_thread and any(u["id"] == in_thread["id"] for u in cands) \
            and all(u["id"] != in_thread["id"] for u in owned):
        # another's bot of the role asked here: a caller it does not list is not sent on to a bridge of their own; one it
        # lists (a heartbeat any bot writes for itself) still goes to their own bot of the role first
        if caller_id not in ((heartbeat.fetch(edge.api, in_thread["id"]) or {}).get("confirmers") or []):
            return refused
        return pick(owned) if owned else in_thread
    if owned:
        return pick(owned)                  # the caller's own bot of the role first: no heartbeat can outrank it
    return pick([u for u in cands if caller_id in ((heartbeat.fetch(edge.api, u["id"]) or {}).get("confirmers") or [])])


def merge_target(edge: "Edge", args: List[str], form: dict, caller: dict):
    """The bot a ``/merge`` command post goes to — never the caller's freshest bot. A string — the answer."""
    from .confirm import MERGE_REF
    if len(args) not in (1, 2) or not MERGE_REF.fullmatch(args[0]):
        return MERGE_USAGE
    try:
        here = thread_bot(edge, form.get("root_id", ""), form.get("channel_id", ""), caller.get("id", ""))
        if len(args) == 2:
            return merge_role_bot(edge, args[1], caller.get("id", ""), here)
    except Exception:
        return MERGE_USAGE + MERGE_NO_ROLE if len(args) == 1 else "Could not read the chat server — nothing sent."
    return here if here else MERGE_USAGE + MERGE_NO_ROLE


register(Command("unfollow", "", "edge", "unfollow quiet bot threads", "[@<bot> [period|off] | list]",
                 who=("owner", "person"), handler=unfollow))
register(Command("bot-token", "", "edge", "issue or revoke your bot's token or button key", "<bot> [revoke] | key [revoke]",
                 who=("owner", "person"), handler=bot_token))
register(Command("agent", "status", "edge", "state of your roles (or one), from the bridge heartbeat", "[role]",
                 handler=_status))
register(Command("agent", "who", "edge", "your roles with state and unread count", handler=agent_who))
register(Command("agent", "card", "edge", "a bot's request for the edge's own confirmation or question card",
                 "<request post id>", who=("peer",), handler=lambda call: edgecards.serve(call), min_args=1))
register(Command("agent", "edge", "edge", "the edge's version and props prefix, for a bot's setup check", who=("peer",),
                 handler=lambda call: edge_info()))
register(Command("agent", "waiting", "bridge", "the “Waiting for you” list"))
register(Command("agent", "mute", "bridge", "mute the role in this thread", "<role>", role_arg=0))
register(Command("agent", "follow", "bridge", "the role follows this thread again", "<role>", role_arg=0))
register(Command("agent", "hours", "bridge", "the role's working hours; off lifts the schedule, on restores it",
                 "[<role> [on | off [6h|90m|until HH:MM]]]"))
register(Command("agent", "mode", "bridge", "the role's inbox mode: where it is woken and asks you", "<role> [cli|chat|auto]",
                 role_arg=0))
register(Command("agent", "remind", "bridge", "set a reminder for a role (owner and co-owners), or remove one",
                 "<role> <when> <text> | rm <role> <id>", who=("owner", "person"),
                 role_arg=lambda a: 1 if a[:1] == ["rm"] else 0, min_args=3))
register(Command("agent", "reminders", "bridge", "a role's reminders (owner and co-owners)", "[<role>]",
                 who=("owner", "person"), role_arg=lambda a: 0 if a else None))
register(Command("agent", "ask", "session", "ask a role; arrives in its inbox", "<role> \"<text>\"",
                 who=("owner", "person"), role_arg=0, min_args=2))
register(Command("bot", "add", "edge", "order your own bot; an admin confirms, then it is yours",
                 '<role> "<purpose>" | status', who=("owner", "person"), handler=bot_add))
register(Command("bot", "prefix", "edge", "claim a short prefix that names your future bots; an admin confirms",
                 "<short> | status", who=("owner", "person"), handler=bot_prefix))
register(Command("bot", "rename", "edge", "rename your own bots — all under a prefix, or one; an admin confirms",
                 "--all <old prefix> <new prefix> | <old login> <new login> | <login> --drop-prefix | status",
                 who=("owner", "person"), handler=bot_rename))
register(Command("user", "invite", "edge", "ask for a person; an admin confirms, then the account is made",
                 "<login> --email <address> --role member --channel <channel> | status | claim <request post id>",
                 who=("owner", "person"), handler=user_invite))
register(Command("post", "delete", "edge", "ask to delete posts (people named for `posts-delete`); an admin confirms, then they are deleted for good",
                 '<link or post id>… "<why>"', who=("owner", "person"), handler=post_delete))
register(Command("post", "expire", "edge", "bot posts that go by themselves: a channel's rules and switch, the pass",
                 "rule <kind> <duration|off> | channel off|on | rules | --dry-run | --now", who=("owner", "person"),
                 handler=post_expire))
register(Command("post", "purge", "edge", "delete the posts of this channel marked 🗑️ (system admins, the edge owner)",
                 who=("owner", "person"), handler=post_purge))
register(Command("merge", "", "bridge", "allow one merge request to be merged by a role's session (owner, co-owners, "
                 "confirmers)", MERGE_ARGS, who=("owner", "person"), role_arg=lambda a: 1 if len(a) > 1 else None,
                 min_args=1, target=merge_target, stale="run"))
