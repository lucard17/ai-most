"""The admin executor in the edge (admin spec).

A role's own bot asks: it writes a request post (props ``<prefix>_admin`` {action, target, why, place}) into its direct
message with the edge account, with ``place`` = {channel_id, root_id?} naming the role's channel and thread, and calls
``/agent admin <post id>`` there. The edge checks the call as it checks a card request (the caller is a bot and wrote the
post, the post is in the channel of the call — the caller's direct message with the edge account —, at most 60 seconds old
and served once), and that the caller is a member of ``place``. The *origin* — who asks — is the login of the person who
owns the calling bot (its ``owner_id`` on the server); a request's own ``origin`` field is never read. The edge then makes
a dry run with its own rights and posts the request and its request card into the log channel (``EDGE_ADMIN_LOG_CHANNEL``,
private): the plan first, then the fingerprint and who asks; the buttons are signed with ``EDGE_ADMIN_SECRET``, which exists
only in the edge's environment. Into ``place`` it posts one status line (props ``<prefix>_admin_status`` {card, result,
until}) and edits it when the action ends. Execution — only on a press by a user from ``EDGE_ADMIN_CONFIRMERS`` on THAT edge
post (its fingerprint and nonce equal the button's), within 15 minutes, once, with the same fingerprint on a second dry run.
Backups, the journal, rollback data — in ``EDGE_ADMIN_STATE`` (``backup/``, ``undo/``, ``journal.jsonl``, ``used/``,
``held/``, ``status/``). No journal line — no execution. After a confirmed self-create the new bot's token is held once for
the bot that asked (``/agent admin claim <request card id>``, ``EDGE_ADMIN_HOLD_S``). The old slash command ``/admin``
(``AIMOST_ADMIN_COMMAND``) only answers that requests go through ``/agent admin``. Who may ask for what —
``EDGE_ADMIN_ORIGINS`` (``<action>=<origin>|<origin>;…``, ``*`` for every action); by default only the edge owner
(``EDGE_OWNER``). An origin ``*`` — any person; then ``bot-create``, ``bot-enable``, ``bot-delete`` and ``bot-rename`` serve
only the asker's own bot (owner = who asks), and ``bot-prefix-rename`` only the asker's own bots,
unless the asker is also named in the list.

The edge can form a request itself: ``command_request`` takes the caller from a slash command callback (``/bot add``,
origin = the person the server vouched for, never a client-sent field); the confirmation flow is shared, and a
command-formed ``bot-create`` announces itself to the owner by DM instead of the held-token claim.

``user-invite`` makes a person (team member): only from a request the edge formed itself (its own post, the mark of a
command), approved by a confirmer who is not the asker (the edge owner may approve their own). The account is made with a
generated one-time password; the password is never in a post, the journal or the log: it goes to the one who pressed, once,
as the ephemeral text of the press's answer, and is held in ``invite-held/`` for one ``/user invite claim`` (``EDGE_INVITE_HOLD_S``,
900). The account is recorded in ``invited/`` as having a temporary password, and the sweep (``sweep_loop``,
``EDGE_INVITE_SWEEP_S`` 600) watches it: the person's own change — a ``completed`` line for ``/api/v4/users/{id}/password`` in
``GET /users/{id}/audits`` after the account was created — is ``changed``; none within ``EDGE_INVITE_TTL_H`` (24) burns the
password (replaced by one nobody sees; ``burned``). The address is masked outside the card (``mask_address``); at most
``EDGE_INVITE_OPEN_MAX`` (3) open cards per asker, ``EDGE_INVITE_DAILY_MAX`` (10) accounts a day and
``EDGE_INVITE_REFUSED_MAX`` (10) dry-run refusals per asker a day, all from the journal.
No rollback exists.

Posts are deleted permanently: the copy goes into the journal before the first DELETE, attachments' files are not copied
(said in the post), there is no rollback. The audit is the log channel and the journal: ``posts-delete`` never takes a post
of the log channel, takes a post of the edge account elsewhere only when it is a known kind and finished
(``edge_post_kept``, ``EDGE_CARD_KEEP_MIN``), and takes a post of a direct message only when it is a finished request post
a bot left in its direct message with the edge account, asked for by its bot owner or the edge owner. The sweep deletes the
edge's own status lines ``EDGE_STATUS_TTL_H`` after their outcome (``expire_status``) and keeps the agent directory in
``EDGE_AGENTS_CHANNEL`` (``publish_directory``), which a bot action's result publishes again too. It also runs the pass
that deletes bots' posts past their term or marked 🗑️ (``postexpire``, off until ``EDGE_POST_EXPIRE=on``) and deletes
the purge cards nobody pressed (``postpurge``, ``/post purge``). The bot actions ``bot-enable``, ``bot-delete``, ``bot-rename`` and
``bot-prefix-rename`` have no rollback either: each is undone by the reverse action, which its result post names, pressed
by a confirmer like any other. Everything else rolls back for 24 h, once; never into a private channel.

A rename asks for any free name: the dry run refuses only what the server or ownership forbids, and the request card
says in words what the asker wants and what a confirmer should know (a name under another person's login or held
prefix, a bare name, a prefix the asker does not hold) — the confirmer decides. ``/bot rename`` forms the request from
the chat; its result reaches the person in their direct message with the edge account (``announce_rename``).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import string
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
from collections import Counter
from typing import Dict, List, Optional, Tuple

from aimost.names import P, mismatch

TTL_S = 900
ROLLBACK_TTL_S = 24 * 3600
HELD = "held"
DRY_STAGE = "dry-run"               # the mark of a journal line of a refusal made by the dry run (the limit of refusals counts them)
INVITE_HELD = "invite-held"        # the one-time password of a person, for one claim by the one who pressed
MAX_POSTS = 100
MAX_PEOPLE = 500
MAX_WHY = 200
ID = re.compile(r"[a-z0-9]{26}")
NAME = re.compile(r"[a-z0-9][a-z0-9._-]{0,63}")
SYSTEM_TYPES = ("system_join_channel", "system_leave_channel", "system_add_to_channel", "system_remove_from_channel",
                "system_join_team", "system_leave_team", "system_add_to_team", "system_remove_from_team",
                "system_header_change", "system_displayname_change", "system_purpose_change")
ACTIONS = ("posts-delete", "system-messages-delete", "sidebar-category", "channel-member-add", "channel-member-remove",
           "bot-create", "bot-enable", "bot-delete", "bot-rename", "bot-prefix-rename", "bot-prefix-claim", "user-invite")
# a bot prefix is claimed by the same people who may order a bot — the gate of bot-create serves both
CLI_PREFIX = re.compile(r"[a-z0-9][a-z0-9_-]{0,30}")      # what `aimost bot --prefix` takes (botadmin.PREFIX_RE)
BOT_PREFIX = re.compile(r"[a-z0-9][a-z0-9._-]{0,31}")
RESERVED_PREFIXES = ("help", "status")   # words of the command itself, never tokens
IRREVERSIBLE = ("posts-delete", "system-messages-delete")
# the server's own words for a login that no bot may take, and its rule for a dot (the address is built from the login)
RESERVED_LOGINS = ("all", "channel", "matterbot", "system")
# `user-invite`: the account's rules and the words of its refusals (the server's own rules, probed on Mattermost 12.1.0)
MAX_INVITE_CHANNELS = 10
PASSWORD_MAX = 72                       # the server refuses a longer password; ``GET /config`` does not say so
INVITE_ONLY = "a person is invited from `/user invite` in the chat"
GUEST_REFUSED = ("guest accounts need a licensed server edition and are not offered on this server — "
                 "`--role member`")
IN_USE = ("that address or login is already in use — `channel-member-add` adds a person who is already in the chat; "
          "a deactivated person is an operator's")
NOTHING_HELD = "nothing is held for that request"
EMAIL_RX = re.compile(r"[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+")
ANY = "*"  # in EDGE_ADMIN_ORIGINS: any person; a bot is then created, enabled or retired only for the person who asks
CLOSED_HINT = "a private channel: people are added to private channels by their members — ask a member of that channel"
REQ, CONFIRM, RESULT, STATUS = P("admin"), P("admin_confirm"), P("admin_result"), P("admin_status")
REQUEST_MAX_AGE_MS = 60_000             # a request post older than this is not served (as a card request)
CARD_KEEP_MIN = 15                      # EDGE_CARD_KEEP_MIN: a finished card is kept at least the life of a ✅ (confirm.TTL_S)
STATUS_TTL_H = 24                       # EDGE_STATUS_TTL_H: a status line goes this long after its outcome; 0 keeps it
AGENTS_EVERY_H = 6                      # EDGE_AGENTS_EVERY_H: the sweep republishes the directory this often; 0 — only after bot actions
# the bot actions after whose result the edge publishes the agent directory again (the edge keeps it, status spec)
_DIRECTORY_LOCK = threading.Lock()
DIRECTORY_ACTIONS = ("bot-create", "bot-enable", "bot-delete", "bot-rename", "bot-prefix-rename", "rollback:bot-create")
# The answers a requester's CLI tells apart (``request.refusal``): the one success of a request; the refusal of a check
# starts with ``REFUSED_AS``.
DRY_RUN_READY = "admin: dry run ready"
REFUSED_AS = "admin: refused — "
OLD_COMMAND = ("admin requests go through `/agent admin` now: the asking role's own bot sends them — update the bridge "
               "(`aimost`) on the asking machine; nothing was read or done")
# the status line's words for each outcome (``result`` in its props)
STATUS_WORDS = {"declined": "declined", "error": "error", "expired": "expired"}

ACTIONS_HELP = """posts-delete            target {"post_ids": [id…≤100]} — permanent delete; a root takes its thread replies
system-messages-delete  target {"team", "channel", "since": ms, "until": ms, "types": [system_…]?} — permanent delete
sidebar-category        target {"team", "name", "channels": [name…], "users": [login…]?, "members_of": [channel…]?}
channel-member-add      target {"team", "channel", "user"} — public channels only
channel-member-remove   target {"team", "channel", "user"} — any channel except DMs
bot-create              target {"team", "username", "owner", "display_name"?, "description"?, "channels": [public…]?}
bot-prefix-claim        target {"token", "claimant", "claimant_id"} — reserve a short bot-name prefix for the claimant; bound in the journal, it changes no chat object
bot-enable              target {"username"} — enable a disabled bot of the asker (or, for a person named in the list, of the edge owner); live tokens are revoked first; undone by bot-delete
bot-delete              target {"username"} — retire the asker's own bot (or, for a person named in the list, of the edge owner): live tokens are revoked first, then the bot is disabled — the server's delete; undone by bot-enable, without the tokens
bot-rename              target {"username", "new_username"[, "drop_prefix": true]} — rename the asker's own enabled bot in place (or, for a person named in the list, of the edge owner) to any free name, or with drop_prefix removing the owner's prefix and nothing else; id, tokens, posts and channels stay; undone by the reverse rename
bot-prefix-rename       target {"owner", "prefix", "new_prefix"} — move every bot of the owner (the asker, or for a person named in the list the edge owner), enabled or disabled, from `<prefix>-<rest>` to `<new_prefix>-<rest>` at once; the batch is read from the server, a disabled bot stays disabled; undone by the reverse prefix rename
user-invite             target {"team", "login", "email", "role": "member", "channels": [public…≤10]} — create a person with a one-time password, add them to the team and the channels; only from the edge's own `/user invite` request, the asker is named in the list (not `*`) and does not press their own card; no rollback"""


class Refused(Exception):
    """A refusal: nothing is done, only a journal line. ``detail`` — the precise reason for the journal when the text
    for the asker is deliberately less precise (a person who asks must not learn who has an account)."""

    def __init__(self, msg="", detail: Optional[str] = None):
        super().__init__(msg)
        self.detail = detail


# the bot actions: a confirmer presses them like any other, and each is undone by its reverse action, not a rollback
REVERSED = ("bot-enable", "bot-delete", "bot-rename", "bot-prefix-rename")
RENAMES = ("bot-rename", "bot-prefix-rename")      # what `/bot rename` asks for
NO_ROLLBACK = "no rollback: ask for the reverse action"
BOT_SERVICE_STEP = ("where `BOT_SERVICE` names the login (`aimost connection show <connection>`), give the whole list again "
                    "with `aimost connection set <connection> BOT_SERVICE <list>`")
HAND_STEP = ("no CLI form moves it: on the owner's machine rename the role's token file by hand; " + BOT_SERVICE_STEP
             + "; then restart the bridge")


class NotOwner(Refused):
    """A press that does not count and spends nothing: the asker of ``user-invite``, or of a bot action on another
    person's bot, pressing their own card."""


# ── the request form (also used by ``aimost admin request`` on the owner's machine — one source of rules) ──────────────
def code(s, n=MAX_WHY) -> str:
    """The requester's text in a post — one line in `code`: no markup, mentions, links, line breaks, invisible chars."""
    s = "".join(ch for ch in str(s or "") if unicodedata.category(ch) != "Cf")
    s = re.sub(r"[\s\u00a0\u2028\u2029]+", " ", s).strip().replace("`", "'")
    return "`" + (s[:n] + "…" if len(s) > n else s or "—") + "`"


def _names(v, what, rx=NAME, limit=50):
    if not isinstance(v, list) or not v or len(v) > limit or not all(isinstance(x, str) and rx.fullmatch(x) for x in v):
        raise Refused(f"{what}: a list of names (1–{limit})")
    return sorted(set(v))


def _line(v, what, n):
    if (not isinstance(v, str) or not v.strip() or len(v) > n or re.search(r"[\x00-\x1f\x7f\u2028\u2029]", v)
            or any(unicodedata.category(ch) == "Cf" for ch in v)):
        raise Refused(f"{what} — one line up to {n} characters")
    return v.strip()


def _address(v) -> str:
    """One address, lower-cased: one ``@``, no whitespace, control or invisible characters, at most 254 characters."""
    if (not isinstance(v, str) or not 3 <= len(v) <= 254 or v.count("@") != 1
            or re.search(r"[\s\x00-\x1f\x7f<>(),;:\"\[\]\\]", v)
            or any(unicodedata.category(ch) in ("Cf", "Zs", "Zl", "Zp", "Cc") for ch in v)):
        raise Refused("email — one address, like name@example.org")
    local, _, domain = v.partition("@")
    if not local or len(local) > 64 or not domain or domain.startswith(".") or domain.endswith(".") or ".." in domain:
        raise Refused("email — one address, like name@example.org")
    return v.lower()


def mask_address(address) -> str:
    """``b***@example.org``: the first character of the local part and the domain, lower-cased."""
    local, at, domain = str(address or "").strip().lower().partition("@")
    return f"{local[:1]}***@{domain}" if at and local else "***"


def address_digest(address) -> str:
    """The first 12 hex characters of the sha256 of the lower-cased address: it ties lines together, it says nothing."""
    return hashlib.sha256(str(address or "").strip().lower().encode()).hexdigest()[:12]


def make_password(rule: dict) -> str:
    """A one-time password the server's ``PasswordSettings`` accept: 24 characters (up to 72 when the minimum asks for
    more) with a lower-case letter, an upper-case letter, a digit and a symbol in it, so that no case, number or symbol
    rule can refuse it. Url-safe letters and ``-_`` only: it is read out and typed by a person."""
    n = min(max(24, int(rule.get("MinimumLength") or 0)), PASSWORD_MAX)
    classes = (string.ascii_lowercase, string.ascii_uppercase, string.digits, "-_")
    chars = [secrets.choice(c) for c in classes] + [secrets.choice("".join(classes)) for _ in range(n - len(classes))]
    secrets.SystemRandom().shuffle(chars)
    return "".join(chars)


def parse_origins(value: str, owner: str) -> Dict[str, Tuple[str, ...]]:
    """``EDGE_ADMIN_ORIGINS`` → action → allowed origins; unset — the edge owner for every action.
    A prefix claim travels with the bot order: ``bot-create=…`` opens claims to the same people."""
    out = {a: ((owner,) if owner else ()) for a in ACTIONS}
    named = set()
    for part in (value or "").split(";"):
        a, _, who = part.strip().partition("=")
        names = tuple(x.strip() for x in who.split("|") if x.strip())
        if not a or not names:
            continue
        for act in (ACTIONS if a.strip() == "*" else (a.strip(),)):
            if act in out:
                out[act] = names
                named.add(act)
    if "bot-prefix-claim" not in named:
        out["bot-prefix-claim"] = out["bot-create"]
    return out


def validate(req, origins: Optional[Dict[str, Tuple[str, ...]]] = None, need_origin: bool = True):
    """Check and normalize a request {action, target, why, origin} → (action, target); else Refused. ``origins`` None —
    the form only (the requester's side does not know the server's list); ``need_origin`` False — the requester's form,
    which carries no origin (the edge takes it from the server)."""
    if not isinstance(req, dict):
        raise Refused("the request is not an object")
    a = req.get("action")
    if a not in ACTIONS:
        raise Refused(f"action {code(a, 40)} is not in the list")
    if not need_origin:
        req = dict(req, origin=None)
    elif not isinstance(req.get("origin"), str) or not NAME.fullmatch(req["origin"]):
        raise Refused("origin — who asked first, a login")
    if a == "user-invite" and origins is not None and req["origin"] not in origins.get(a, ()) and ANY in origins.get(a, ()):
        raise Refused("user-invite does not accept the origin `*` (any person): name the people who may invite in EDGE_ADMIN_ORIGINS")
    if origins is not None and need_origin and req["origin"] not in origins.get(a, ()) and ANY not in origins.get(a, ()):
        raise Refused(f"{a} is asked only by {', '.join(origins.get(a, ())) or 'nobody'}, not {code(req['origin'], 40)}")
    _line(req.get("why"), "why", MAX_WHY)
    t = req.get("target")
    if not isinstance(t, dict):
        raise Refused("target is not an object")

    def one(k):
        if not isinstance(t.get(k), str) or not NAME.fullmatch(t[k]):
            raise Refused(f"no {k}")
        return t[k]
    if a == "posts-delete":
        ids = t.get("post_ids")
        if not isinstance(ids, list) or not 1 <= len(ids) <= MAX_POSTS or not all(isinstance(x, str) and ID.fullmatch(x) for x in ids):
            raise Refused(f"post_ids: post ids, 1 to {MAX_POSTS}")
        return a, {"post_ids": sorted(set(ids))}
    if a == "system-messages-delete":
        since, until = t.get("since"), t.get("until")
        if type(since) is not int or type(until) is not int or since >= until:
            raise Refused("since < until, ms")
        types = t.get("types") or list(SYSTEM_TYPES)
        if not isinstance(types, list) or any(x not in SYSTEM_TYPES for x in types):
            raise Refused("types — system types only")
        return a, {"team": one("team"), "channel": one("channel"), "since": since, "until": until, "types": sorted(set(types))}
    if a == "sidebar-category":
        name = _line(t.get("name"), "name — the category name,", 22)
        users = _names(t["users"], "users", limit=MAX_PEOPLE) if t.get("users") else []
        mof = _names(t["members_of"], "members_of") if t.get("members_of") else []
        if not users and not mof:
            raise Refused("for whom: users or members_of")
        return a, {"team": one("team"), "name": name, "channels": _names(t.get("channels"), "channels"), "users": users,
                   "members_of": mof}
    if a in ("channel-member-add", "channel-member-remove"):
        return a, {"team": one("team"), "channel": one("channel"), "user": one("user")}
    if a == "user-invite":
        login = one("login")
        if login in RESERVED_LOGINS:
            raise Refused(f"the login {code(login, 64)} is reserved by the server ({', '.join(RESERVED_LOGINS)})")
        role = t.get("role")
        if role == "guest":
            raise Refused(GUEST_REFUSED)
        if role != "member":
            raise Refused("role: `member` is the only role — `--role member`")
        ch = t.get("channels", [])
        if isinstance(ch, list) and all(isinstance(x, str) for x in ch):
            ch = sorted(set(ch))                # the count is of channels, not of words typed
        if not isinstance(ch, list) or len(ch) > MAX_INVITE_CHANNELS:
            raise Refused(f"channels: a list of at most {MAX_INVITE_CHANNELS} public channels")
        ch = _names(ch, "channels", limit=MAX_INVITE_CHANNELS) if ch else []
        return a, {"team": one("team"), "login": login, "email": _address(t.get("email")), "role": "member", "channels": ch}
    if a == "bot-create":
        u = one("username")
        d = t.get("description") or ""
        if not isinstance(d, str) or len(d) > 1024:
            raise Refused("description — a string up to 1024")
        ch = _names(t["channels"], "channels") if t.get("channels") else []
        return a, {"team": one("team"), "username": u, "display_name": _line(t.get("display_name") or u, "display_name", 64),
                   "description": d, "owner": one("owner"), "channels": ch}
    if a == "bot-prefix-claim":
        tok = t.get("token")
        if not isinstance(tok, str) or not BOT_PREFIX.fullmatch(tok) or tok in RESERVED_PREFIXES:
            raise Refused("token — a short name like `ep`, not a word of the command")
        if need_origin and one("claimant") != req["origin"]:
            raise Refused("a claim is bound for the person who asks, not for a neighbor")
        cid = t.get("claimant_id")
        if not isinstance(cid, str) or not ID.fullmatch(cid):
            raise Refused("claimant_id — the user id from the callback")
        return a, {"token": tok, "claimant": req["origin"] if need_origin else one("claimant"), "claimant_id": cid}
    if a == "bot-rename":
        old, new = one("username"), one("new_username")
        if old == new:
            raise Refused("the new name must be different from the old one")
        # the server's rule (probed on Mattermost 12.1): lower case, and a dot never leads, trails or doubles
        if new in RESERVED_LOGINS or new.endswith(".") or ".." in new:
            raise Refused(f"{code(new, 64)} is outside the username rule: 1 to 64 of a-z0-9._-, no dot at an end or doubled, "
                          f"not {', '.join(RESERVED_LOGINS)}")
        drop = t.get("drop_prefix")
        if drop not in (None, True):
            raise Refused("drop_prefix is true or absent")
        return a, {"username": old, "new_username": new, **({"drop_prefix": True} if drop else {})}
    if a == "bot-prefix-rename":
        old, new = one("prefix"), one("new_prefix")
        if old == new:
            raise Refused("the new prefix must be different from the old one")
        return a, {"owner": one("owner"), "prefix": old, "new_prefix": new}
    # bot-enable and bot-delete: the owner is never taken from the request — "own" is checked against the server
    return a, {"username": one("username")}


# ── the executor ─────────────────────────────────────────────────────────────────────────────────────────────────────
_I = r"[a-z0-9]{26}"
_CAT = ("sidebar-category", "rollback:sidebar-category")
_MEM = ("channel-member-add", "channel-member-remove", "bot-create", "rollback:channel-member-add",
        "rollback:channel-member-remove")
_BOT = ("bot-create", "rollback:bot-create")
_REN = ("bot-rename",)
_PRE = ("bot-prefix-rename",)
_ENA = ("bot-enable",)
_INV = ("user-invite",)
# method, path (no query), allowed query keys, which actions (None — any, including the edge's own posts outside an action)
PATHS = [
    ("GET", r"/users/me", (), None), ("GET", rf"/users/{_I}", (), None), ("GET", r"/users/username/[a-z0-9._-]{1,64}", (), None),
    ("GET", r"/teams/name/[a-z0-9-]{1,64}", (), None), ("GET", rf"/teams/{_I}/channels/name/[a-z0-9_-]{{1,64}}", (), None),
    ("GET", rf"/channels/{_I}", (), None), ("GET", rf"/channels/{_I}/posts", ("page", "per_page"), None),
    ("GET", rf"/channels/{_I}/members", ("page", "per_page"), None), ("GET", rf"/channels/{_I}/members/{_I}", (), None),
    ("GET", rf"/posts/{_I}", (), None), ("GET", rf"/posts/{_I}/thread", (), None),
    ("POST", r"/posts", (), (None, "agents-publish")),
    ("POST", rf"/channels/{_I}/members", (), _MEM + _INV), ("DELETE", rf"/channels/{_I}/members/{_I}", (), _MEM),
    ("DELETE", rf"/posts/{_I}", ("permanent",), IRREVERSIBLE),
    ("GET", rf"/users/{_I}/teams/{_I}/channels/categories", (), None),
    ("POST", rf"/users/{_I}/teams/{_I}/channels/categories", (), _CAT),
    ("PUT", rf"/users/{_I}/teams/{_I}/channels/categories/{_I}", (), _CAT),
    ("DELETE", rf"/users/{_I}/teams/{_I}/channels/categories/{_I}", (), _CAT),
    ("POST", r"/users", (), _BOT + _INV), ("POST", rf"/users/{_I}/convert_to_bot", (), _BOT),
    ("GET", r"/users/email/[A-Za-z0-9._%+@-]{3,254}", (), _INV),
    ("PUT", rf"/users/{_I}/password", (), _INV),
    ("GET", rf"/users/{_I}/audits", ("page", "per_page"), _INV),       # only for an account the edge recorded (Admin.api)
    ("DELETE", rf"/users/{_I}", (), _BOT), ("GET", r"/config", (), _BOT + IRREVERSIBLE + _INV),
    ("PUT", rf"/posts/{_I}/patch", (), None),
    ("GET", r"/bots", ("page", "per_page"), None),
    ("GET", r"/bots", ("page", "per_page", "include_deleted"), _PRE),      # the batch: disabled bots too
    ("GET", rf"/bots/{_I}", (), None), ("PUT", rf"/bots/{_I}", (), _BOT + _REN + _PRE), ("POST", rf"/bots/{_I}/assign/{_I}", (), _BOT),
    ("POST", rf"/bots/{_I}/disable", (), _BOT + ("bot-delete",)),
    ("POST", rf"/teams/{_I}/members", (), _BOT + _INV),
    ("GET", rf"/bots/{_I}", ("include_deleted",),
     _ENA + ("bot-delete",) + _REN + _PRE),      # a holder's owner, a bot's state
    ("POST", rf"/bots/{_I}/enable", (), _ENA),
    ("GET", rf"/users/{_I}/tokens", ("page", "per_page"), _ENA + ("bot-delete",)),
    ("POST", r"/users/tokens/revoke", (), _ENA + ("bot-delete", "bot-claim")),
    ("POST", rf"/users/{_I}/tokens", (), ("bot-create",)),
    # the edge's own posts outside an action: an expired status line, the agent directory (never permanent)
    ("DELETE", rf"/posts/{_I}", (), ("status-expire", "agents-publish", "post-expire", "posts-purge")),
    # the bot-post pass and the purge read the bots' channels and a post's reactions; the pass sets its own countdown
    ("GET", rf"/users/{_I}/channels", (), ("post-expire",)),
    ("GET", rf"/posts/{_I}/reactions", (), ("post-expire", "posts-purge")),
    ("POST", r"/reactions", (), ("post-expire",)),
    ("DELETE", rf"/users/{_I}/posts/{_I}/reactions/[a-z0-9_]{{1,40}}", (), ("post-expire",)),
    ("GET", rf"/channels/{_I}/pinned", (), ("agents-publish",)),
    ("POST", rf"/posts/{_I}/(pin|unpin)", (), ("agents-publish",)),
    ("GET", r"/users", ("in_team", "active", "page", "per_page"), ("agents-publish",)),
]


def _csv(v) -> Tuple[str, ...]:
    return tuple(x.strip().lstrip("@") for x in str(v or "").split(",") if x.strip())


def path_ok(method: str, path: str, act: Optional[str]) -> bool:
    """Is the request in the list for the current action? ``permanent=true`` — only for deleting posts."""
    p, _, q = path.partition("?")
    qs = urllib.parse.parse_qs(q, keep_blank_values=True)
    for m, rx, keys, acts in PATHS:
        if m != method or not re.fullmatch(rx, p):
            continue
        if acts is not None and act not in acts:
            continue
        if any(k not in keys for k in qs):
            continue
        if "permanent" in qs and not (qs["permanent"] == ["true"] and act in IRREVERSIBLE):
            continue
        return True
    return False


class Admin:
    def __init__(self, edge):
        self.edge = edge
        e = edge.env
        self.env = e
        self.state = e.get("EDGE_ADMIN_STATE", "/edge-data/admin")
        self.action: Optional[str] = None
        self.first_error: Optional[str] = None      # the first API error of the last execute(): code, id, reason
        self.batch: List[dict] = []                 # a prefix rename's pairs with ``done``, as far as the last execute() got
        self.batch_failed: Optional[dict] = None    # the pair that did not read back
        self.no_hold = False                        # a command-formed self-create: the person holds no bot to claim with
        self.asked: dict = {}                       # what a refused `/agent admin` call's journal line names
        self.last_card: Tuple[str, int] = ("", 0)   # the request card the last dry run posted, and its window's end (ms)
        self.last_plan: Optional[dict] = None       # the dry run of the last command-formed request (its answer reads it)
        self._made: set = set()                     # ids of accounts this edge made (user-invite): its own to set a password for
        self.created: Optional[dict] = None         # the account of the last user-invite execute(): user id, login
        self.fresh_password: Optional[str] = None   # the password of the account the press made: delivered, then dropped
        self.clock = time.time                      # injected by tests: the hold, the term, the limits and the journal read it
        self.addrs: set = set()                     # addresses this operation handles: they are masked in every line it writes
        self.secrets: set = set()                   # passwords this operation holds: they reach no line at all

    # Mattermost through the list
    def api(self, method: str, path: str, body=None):
        if not path_ok(method, path, self.action):
            raise Refused(f"request {method} {path.split('?')[0]} is outside the list" +
                          (" (permanent=true — only for deleting posts)" if "permanent" in path else ""))
        if method == "PUT" and path.endswith("/password") and not self.own_account(path.split("/")[2]):
            raise Refused("a password is set only for an account this edge created as temporary — not sent")
        if method == "GET" and path.split("?")[0].endswith("/audits") and not self.own_account(path.split("/")[2]):
            raise Refused("the audit record is read only for an account this edge created as temporary — not sent")
        return self.edge.api(method, path, body)

    def _record_file(self, uid: str) -> str:
        return os.path.join(self.state, "invited", uid + ".json")

    def _record(self, uid: str) -> Optional[dict]:
        try:
            with open(self._record_file(uid), encoding="utf-8") as f:
                rec = json.load(f)
        except (OSError, ValueError):
            return None
        return rec if isinstance(rec, dict) and rec.get("user_id") == uid else None

    def own_account(self, uid: str) -> bool:
        """An account this edge made through ``user-invite`` and whose password is still temporary: recorded in the
        state without a final status, or made in this run when the record could not be written. A password that was
        changed, replaced or burned is no longer the edge's to set."""
        if os.path.exists(self._record_file(uid)):
            rec = self._record(uid)
            return bool(rec) and not rec.get("status")
        return uid in self._made

    # what an operation on a person must never write: the address in full, a password at all
    def _clean(self, text) -> str:
        s = str(text)
        for pw in self.secrets:
            if pw:
                s = s.replace(pw, "[password]")
        for a in sorted(self.addrs, key=len, reverse=True):
            rep = f"{mask_address(a)} ({address_digest(a)})"
            for v in {a, urllib.parse.quote(a, safe="@"), urllib.parse.quote(a, safe="")}:
                s = re.sub(re.escape(v), lambda _m, rep=rep: rep, s, flags=re.I)
        return EMAIL_RX.sub(lambda m: f"{mask_address(m.group(0))} ({address_digest(m.group(0))})", s)

    def _cl(self, text) -> str:
        """``_clean`` while an operation on a person is under way; every other text is left as it is."""
        return self._clean(text) if (self.addrs or self.secrets) else text

    def _clean_rec(self, v):
        if isinstance(v, str):
            return self._clean(v)
        if isinstance(v, dict):
            return {k: self._clean_rec(x) for k, x in v.items()}
        if isinstance(v, list):
            return [self._clean_rec(x) for x in v]
        return v

    def _log(self, m: str) -> None:
        self.edge.log(self._cl(m))

    def _begin(self) -> None:
        self.addrs, self.secrets = set(), set()

    @staticmethod
    def api_error(e: urllib.error.HTTPError) -> str:
        """``<code> <error id>: <message>`` from a Mattermost error body; just the code when the body is not JSON."""
        try:
            b = json.loads(e.read() or b"null")
        except Exception:
            b = None
        eid = b.get("id") if isinstance(b, dict) else None
        if not isinstance(eid, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", eid):
            return str(e.code)
        msg = " ".join(str(b.get("message") or "").split())[:120]
        return f"{e.code} {eid}" + (f": {msg}" if msg else "")

    def _check_deletion_allowed(self) -> Optional[str]:
        """Refuse a permanent delete the server would answer with 501; a note when the setting could not be read."""
        try:
            ok = ((self.api("GET", "/config") or {}).get("ServiceSettings") or {}).get("EnableAPIPostDeletion")
        except Exception:
            ok = None
        if ok is False:
            raise Refused("the server has ServiceSettings.EnableAPIPostDeletion off — every permanent delete would "
                          "fail (501); turn it on in the server config first")
        return None if ok is True else "could not check ServiceSettings.EnableAPIPostDeletion — the delete may fail (501)"

    def gone(self, method: str, path: str) -> bool:
        try:
            self.api(method, path)
            return False
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return True
            raise

    # settings
    def secret(self) -> str:
        s = self.env.get("EDGE_ADMIN_SECRET", "")
        if not s:
            raise Refused("admin is not set up on the server: no EDGE_ADMIN_SECRET")
        # equal to a key that is also on the owners' machines — any session could sign admin buttons
        if any(s == self.env.get(k) for k in ("EDGE_SECRET", "EDGE_MASTER", "EDGE_SLASH_SECRET")):
            raise Refused("EDGE_ADMIN_SECRET equals another edge key — admin is off")
        return s

    def sig(self, ctx: dict) -> str:
        raw = json.dumps({k: v for k, v in ctx.items() if k != "sig"}, sort_keys=True, ensure_ascii=False)
        return hmac.new(self.secret().encode(), raw.encode(), hashlib.sha256).hexdigest()

    def confirmers(self) -> List[str]:
        return [x.strip() for x in self.env.get("EDGE_ADMIN_CONFIRMERS", "").split(",") if x.strip()]

    def log_channel(self) -> str:
        ch = self.env.get("EDGE_ADMIN_LOG_CHANNEL", "").strip()
        if not ID.fullmatch(ch):
            raise Refused("admin is not set up on the server: no EDGE_ADMIN_LOG_CHANNEL")
        return ch

    def origins(self) -> Dict[str, Tuple[str, ...]]:
        return parse_origins(self.env.get("EDGE_ADMIN_ORIGINS", ""), self.edge.owner_login)

    def journal(self, **rec) -> bool:
        rec = {"at": int(self.clock() * 1000), **rec}
        if self.addrs or self.secrets or rec.get("action") == "user-invite":
            rec = self._clean_rec(rec)
        try:
            os.makedirs(self.state, exist_ok=True)
            with open(os.path.join(self.state, "journal.jsonl"), "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                f.flush()
                os.fsync(f.fileno())
            return True
        except OSError as e:
            self.edge.log(f"admin: journal not written ({type(e).__name__})")
            return False

    def log_post(self, text: str) -> None:
        self.action = None
        try:
            self.api("POST", "/posts", {"channel_id": self.log_channel(), "message": self._cl(text)})
        except Exception as e:
            self.edge.log(f"admin: the log channel post failed ({type(e).__name__})")

    # ── bot prefixes: the reservation is derived from the journal and the bots, not from a lease ─────────────────────
    def _journal_records(self) -> List[dict]:
        out = []
        try:
            with open(os.path.join(self.state, "journal.jsonl"), encoding="utf-8") as f:
                for raw in f:
                    try:
                        rec = json.loads(raw)
                    except ValueError:
                        continue
                    if isinstance(rec, dict):
                        out.append(rec)
        except OSError:
            pass
        return out

    def _live_bots(self) -> List[dict]:
        """Read on the spot, never cached: an edge lives for days, and the set of bots decides who holds a prefix."""
        out, page = [], 0
        while True:
            chunk = self.api("GET", f"/bots?page={page}&per_page=200") or []
            out += [b for b in chunk if isinstance(b, dict) and not b.get("delete_at")]
            if len(chunk) < 200:
                return out
            page += 1

    def claims(self) -> Dict[str, dict]:
        """token → the last executed claim of it ({claimant, at}): one person at a time — a later claim by anyone
        displaces the earlier one, and only executed (done/partial) claims count."""
        latest: Dict[str, dict] = {}
        for rec in self._journal_records():
            if rec.get("action") != "bot-prefix-claim" or rec.get("result") not in ("done", "partial"):
                continue
            tok = rec.get("token")
            if tok and rec.get("at", 0) >= latest.get(tok, {}).get("at", 0):
                latest[tok] = {"claimant": rec.get("origin") or "", "at": rec.get("at", 0)}
        return latest

    def prefix_holder(self, token: str) -> Optional[str]:
        """The login the prefix `token` is held for: its last claimant, while they own a live bot named `token-…`."""
        last = self.claims().get(token)
        if not last or not last["claimant"]:
            return None
        try:
            uid = self._user(last["claimant"])["id"]
        except Refused:
            return None
        if any((b.get("username") or "").startswith(token + "-") for b in self._live_bots()
               if b.get("owner_id") == uid):
            return last["claimant"]
        return None

    def active_prefix(self, login: str) -> Optional[str]:
        """The token that names this person's new bots: their latest executed claim, unless a later claim by another
        person has displaced it (a fresh claim works before any bot carries it — the rebranding rule)."""
        best: Optional[tuple] = None
        for tok, last in self.claims().items():
            if last["claimant"] == login and (best is None or last["at"] > best[1]):
                best = (tok, last["at"])
        return best[0] if best else None

    # reading helpers
    def _team(self, name):
        return self.api("GET", f"/teams/name/{name}")["id"]

    def _channel(self, tid, name):
        try:
            return self.api("GET", f"/teams/{tid}/channels/name/{name}")
        except urllib.error.HTTPError:
            raise Refused(f"no channel ~{name}")

    def _user(self, login):
        try:
            return self.api("GET", f"/users/username/{login}")
        except urllib.error.HTTPError:
            raise Refused(f"no user @{login}")

    def _uname(self, uid, cache):
        if uid not in cache:
            try:
                cache[uid] = self.api("GET", f"/users/{uid}")["username"]
            except Exception:
                cache[uid] = uid
        return cache[uid]

    def _members(self, cid):
        out, page = [], 0
        while page < 50:
            chunk = self.api("GET", f"/channels/{cid}/members?page={page}&per_page=200") or []
            if not chunk:
                break
            out += [m["user_id"] for m in chunk]
            page += 1
        return out

    def _channel_posts(self, cid):
        out, page = [], 0
        while page < 50:
            r = self.api("GET", f"/channels/{cid}/posts?page={page}&per_page=200") or {}
            order = r.get("order") or []
            if not order:
                break
            out += [r["posts"][i] for i in order if i in (r.get("posts") or {})]
            page += 1
        return out

    def _bot_tokens(self, uid):
        """Live tokens of a bot: disabling a bot does not revoke them — after enabling they would work again."""
        out, page = [], 0
        while page < 20:
            chunk = self.api("GET", f"/users/{uid}/tokens?page={page}&per_page=200") or []
            if not chunk:
                break
            out += [t["id"] for t in chunk if t.get("is_active", True)]
            page += 1
        return out

    @staticmethod
    def fp(action, target, resolved) -> str:
        raw = json.dumps({"action": action, "target": target, "resolved": resolved}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(raw.encode()).hexdigest()

    @staticmethod
    def _cat(cats, name=None, cid=None):
        return next((x for x in cats.get("categories") or [] if (cid and x.get("id") == cid) or
                     (name and x.get("type") == "custom" and x.get("display_name") == name)), None)

    # the dry run
    def _named(self, action: str) -> bool:
        """The asker is named in EDGE_ADMIN_ORIGINS for the action (not only through ``*``)."""
        return self.origin in self.origins().get(action, ())

    # ── posts-delete: which posts of the edge outside the log are finished (admin spec) ─────────────────────────────
    def setting(self, name: str, default: float, floor: float = 0.0) -> float:
        """A non-negative number of the edge's environment: blank is the default, and so is anything else (text, a
        negative, ``inf``, ``nan``) with a line in the edge log naming the setting; a value under ``floor`` reads as it."""
        raw = str(self.env.get(name, "") or "").strip()
        if not raw:
            return max(default, floor)
        try:
            v = float(raw)
        except ValueError:
            v = float("nan")
        if not (v == v and 0 <= v < float("inf")):
            self.edge.log(f"admin: {name}={code(raw, 20)} is not a non-negative number — {default:g} is used")
            return max(default, floor)
        return max(v, floor)

    def card_keep_ms(self) -> int:
        """``EDGE_CARD_KEEP_MIN`` in ms: never under the 15 minutes a bridge checks a ✅ against its card."""
        return int(self.setting("EDGE_CARD_KEEP_MIN", CARD_KEEP_MIN, CARD_KEEP_MIN) * 60_000)

    def edge_post_kept(self, p: dict, me: str, now_ms: int, depth: int = 0) -> Optional[str]:
        """Why a post of the edge account outside the log channel is kept — the words after "post <id>" — or None when
        it is one of the known kinds and finished. A kind this release does not know is kept."""
        from aimost import attest, edgecards
        from aimost import confirm as confirm_mod
        props = p.get("props") or {}
        keep = self.card_keep_ms()
        last = int(p.get("edit_at") or p.get("create_at") or 0)
        fresh = now_ms - last < keep
        mins = keep // 60_000
        st = props.get(STATUS)
        if isinstance(st, dict) and not depth:
            until = st.get("until")
            if st.get("result") == "waiting" and (type(until) is not int or now_ms < until):
                return "is a status line a session may still read: its request waits for ✅ within its window"
            return None
        card = attest.card_of(p, me)
        if card and card.get("kind") == "confirm":
            if not (props.get(P("confirm")) or props.get(confirm_mod.CLOSED)):
                return "is a confirmation card that still waits for a press"
            if fresh:
                return (f"is a confirmation card a session may still check: it is kept {mins} min after its last edit "
                        "(EDGE_CARD_KEEP_MIN)")
            return None
        if card and card.get("kind") == "ask":
            parts = (props.get(P("ask")) or {}).get("parts") or []
            given = edgecards._given(props)
            over = props.get(P("cancelled")) or props.get(P("declined")) or (
                parts and all(str(n) in given for n in range(1, len(parts) + 1)))
            if not over:
                return "is a question card that still waits for an answer"
            if fresh:
                return (f"is a question card a session may still read: it is kept {mins} min after its last edit "
                        "(EDGE_CARD_KEEP_MIN)")
            return None
        rec = props.get(attest.PRESS)
        if isinstance(rec, dict) and not depth and not card:
            target = str(rec.get("post") or "")
            if not ID.fullmatch(target):
                return "is a press record that names no post: this release does not know it to be finished"
            try:
                named = self.api("GET", f"/posts/{target}")
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                return None                                   # the card is gone: nothing checks the record any more
            if named.get("delete_at"):
                return None
            if not attest.card_of(named, me):
                return f"is a press record of post {target}, which is not a card of the edge: it is kept"
            why = self.edge_post_kept(named, me, now_ms, depth + 1)
            return f"is a press record of card {target}, kept with it — the card {why}" if why else None
        purge = props.get(P("purge"))
        if isinstance(purge, dict) and not depth and not card:
            if type(purge.get("until")) is not int or now_ms < purge["until"]:
                return "is a purge card that still waits for a press"
            return None
        if props.get(P("agents")) and not depth and not card:
            if p.get("channel_id") == (self.env.get("EDGE_AGENTS_CHANNEL") or "").strip():
                return "is the agent directory the edge keeps in this channel (EDGE_AGENTS_CHANNEL)"
            return None
        return "is a post of the edge this release does not know to be finished"

    def request_residue(self, p: dict, c: Optional[dict] = None) -> Optional[str]:
        """The bot whose request post ``p`` is, when ``p`` lies in that bot's direct message with the edge account, is
        written by that bot and carries a card request or an admin request; else None."""
        from aimost import attest
        props = p.get("props") or {}
        if not (isinstance(props.get(REQ), dict) or isinstance(props.get(attest.CARD_REQUEST), dict)):
            return None
        old, self.action = self.action, None
        try:
            c = c or self.api("GET", f"/channels/{p['channel_id']}")
            me, bot = self.edge.me(), str(p.get("user_id") or "")
            if c.get("type") != "D" or not bot or bot == me:
                return None
            if set(self._members(c["id"])) != {me, bot}:
                return None
            u = self.api("GET", f"/users/{bot}") or {}
            return bot if u.get("is_bot") and not u.get("delete_at") else None
        except urllib.error.HTTPError:
            return None
        finally:
            self.action = old

    def residue_asker(self, bot: str, origin: str) -> bool:
        """Who may ask to delete a bot's request post in its direct message with the edge: its bot owner, or the edge
        owner."""
        if origin and origin == self.edge.owner_login:
            return True
        old, self.action = self.action, None
        try:
            owner = (self.api("GET", f"/bots/{bot}") or {}).get("owner_id") or ""
            who = self.api("GET", f"/users/{owner}") if ID.fullmatch(owner) else {}
        except urllib.error.HTTPError:
            return False
        finally:
            self.action = old
        return bool(origin) and not who.get("is_bot") and who.get("username") == origin

    def _residue_finished(self, p: dict, now_ms: int) -> bool:
        """Served by the edge, or past the minute within which the edge serves a request."""
        from aimost import edgecards
        if now_ms - int(p.get("create_at") or 0) > REQUEST_MAX_AGE_MS:
            return True
        return p.get("id") in edgecards._load(self.edge)["served"]

    def plan(self, action: str, t: dict, origin: str = "") -> dict:
        """Read only → {lines, resolved, data}; Refused when it cannot be done."""
        self.action, self.origin = action, origin
        names: Dict[str, str] = {}
        me, log_ch = self.api("GET", "/users/me")["id"], self.log_channel()
        if action == "posts-delete":
            note = self._check_deletion_allowed()
            posts, chans = {}, {}
            for pid in t["post_ids"]:
                try:
                    p = self.api("GET", f"/posts/{pid}")
                except urllib.error.HTTPError:
                    raise Refused(f"no post {pid}")
                posts[pid] = p
                if not p.get("root_id"):          # a root takes its replies — they go into the copy and the count
                    th = self.api("GET", f"/posts/{pid}/thread") or {}
                    for rid, r in (th.get("posts") or {}).items():
                        posts.setdefault(rid, r)
            now_ms = int(self.clock() * 1000)
            for p in posts.values():
                if p.get("channel_id") == log_ch:
                    raise Refused(f"post {p['id']} is in the admin log: the audit is not deleted")
                c = chans.get(p["channel_id"]) or self.api("GET", f"/channels/{p['channel_id']}")
                chans[c["id"]] = c
                if c.get("type") not in ("O", "P"):
                    bot = self.request_residue(p, c)
                    if not bot:
                        raise Refused(f"post {p['id']} is in a DM or a group message: not allowed")
                    if not self.residue_asker(bot, origin):
                        raise Refused(f"no post {p['id']}")       # the words a post nobody may read gets
                    if not self._residue_finished(p, now_ms):
                        raise Refused(f"post {p['id']} is a request the edge may still serve")
                    continue
                if p.get("user_id") == me:
                    why = self.edge_post_kept(p, me, now_ms)
                    if why:
                        raise Refused(f"post {p['id']} {why}")
            per = Counter(chans[p["channel_id"]]["name"] for p in posts.values())
            authors = Counter(self._uname(p["user_id"], names) for p in posts.values())
            ids = sorted(posts)
            files = sum(len(p.get("file_ids") or []) for p in posts.values())
            lines = [f"Delete permanently {len(ids)} post(s) ({len(t['post_ids'])} in the request, the rest are their "
                     "thread replies):", *[f"- ~{n}: {k}" for n, k in sorted(per.items())],
                     "Authors: " + ", ".join(f"@{a} {k}" for a, k in authors.most_common(10)),
                     "First ids: " + ", ".join(ids[:10])]
            if files:
                lines.append(f"**Attachments: {files} — their files are deleted without a copy** (the copy keeps the "
                             "posts' text and props)")
            if note:
                lines.append(f"⚠️ {note}")
            return {"lines": lines, "resolved": ids, "data": {"posts": [posts[i] for i in ids]}}
        if action == "system-messages-delete":
            note = self._check_deletion_allowed()
            tid = self._team(t["team"])
            c = self._channel(tid, t["channel"])
            if c.get("type") not in ("O", "P"):
                raise Refused("a DM or a group message: not allowed")
            if c["id"] == log_ch:
                raise Refused("the admin log channel — the audit is not deleted")
            sel = [p for p in self._channel_posts(c["id"]) if p.get("type") in t["types"]
                   and t["since"] <= p.get("create_at", 0) < t["until"]]
            by = Counter(p["type"] for p in sel)
            ids = sorted(p["id"] for p in sel)
            if not ids:
                raise Refused("no system messages in the period")
            lines = [f"Delete permanently system messages of ~{c['name']}: {len(ids)}",
                     *[f"- {k}: {n}" for k, n in sorted(by.items())]]
            if note:
                lines.append(f"⚠️ {note}")
            return {"lines": lines, "resolved": ids, "data": {"posts": sorted(sel, key=lambda p: p["id"]), "channel": c["id"]}}
        if action == "sidebar-category":
            tid = self._team(t["team"])
            chans = [self._channel(tid, n) for n in t["channels"]]
            if any(c.get("type") not in ("O", "P") for c in chans):
                raise Refused("a DM or a group message: not allowed")
            people = [self._user(n)["id"] for n in t["users"]]
            for n in t["members_of"]:
                people += self._members(self._channel(tid, n)["id"])
            humans = []
            for uid in sorted(set(people)):
                u = self.api("GET", f"/users/{uid}")
                if not u.get("is_bot") and not u.get("delete_at"):
                    humans.append(u)
                    names[uid] = u["username"]
            if not humans:
                raise Refused("no people — nobody to arrange for")
            if len(humans) > MAX_PEOPLE:
                raise Refused(f"{len(humans)} people — more than {MAX_PEOPLE}")
            cids, per = sorted(c["id"] for c in chans), []
            for u in humans:
                cur = self._cat(self.api("GET", f"/users/{u['id']}/teams/{tid}/channels/categories") or {}, name=t["name"])
                missing = [i for i in cids if not cur or i not in (cur.get("channel_ids") or [])]
                if missing:
                    per.append([u["id"], "extend" if cur else "create", missing])
            if not per:
                raise Refused("everyone has it already — nothing to change")
            lines = [f"Category {code(t['name'], 22)}: channels " + ", ".join("~" + c["name"] for c in chans),
                     f"People: {len(per)} (create {sum(1 for p in per if p[1] == 'create')}, extend "
                     f"{sum(1 for p in per if p[1] == 'extend')}): "
                     + ", ".join("@" + names[p[0]] for p in per[:10]) + (" …" if len(per) > 10 else "")]
            return {"lines": lines, "resolved": per, "data": {"team": tid}}
        if action in ("channel-member-add", "channel-member-remove"):
            tid = self._team(t["team"])
            c = self._channel(tid, t["channel"])
            u = self._user(t["user"])
            if c.get("type") not in ("O", "P"):
                raise Refused("a DM or a group message: not allowed")
            if action == "channel-member-add" and c["type"] != "O":
                raise Refused(CLOSED_HINT)
            member = not self.gone("GET", f"/channels/{c['id']}/members/{u['id']}")
            if member != (action == "channel-member-remove"):
                # the members of a private channel are not told in a refusal (an oracle)
                raise Refused("the channel's members do not fit the action" if c["type"] == "P" else
                              f"@{u['username']} {'already in' if member else 'not in'} ~{c['name']}")
            kind = "public" if c["type"] == "O" else "private"
            line = (f"Add @{u['username']} to ~{c['name']} ({kind})" if action == "channel-member-add"
                    else f"Remove @{u['username']} from ~{c['name']} ({kind})")
            return {"lines": [line], "resolved": [c["id"], u["id"]], "data": {"channel": c["id"], "user": u["id"]}}
        if action == "bot-create":
            tid = self._team(t["team"])
            chans = [self._channel(tid, n) for n in t["channels"]]
            if any(c.get("type") != "O" for c in chans):
                raise Refused(CLOSED_HINT)
            if not self.gone("GET", f"/users/username/{t['username']}"):
                raise Refused(f"the name @{t['username']} is taken")
            o = self._user(t["owner"])
            if o.get("is_bot"):
                raise Refused(f"the owner @{t['owner']} is a bot: a bot's owner is a person")
            if not self._named(action) and t["owner"] != self.origin:
                raise Refused(f"{self.origin} asks for a bot of @{t['owner']}: a bot is created only for the person who asks")
            mail = f"{t['username']}@{self._bot_email_host()}"
            lines = [f"Bot @{t['username']} (name {code(t['display_name'], 64)}), owner @{o['username']}, team {t['team']}",
                     "Channels: " + (", ".join("~" + c["name"] for c in chans) or "—"),
                     f"Mail: {code(mail, 96)} — a placeholder: the login is made as an account and converted to a bot",
                     f"No token is issued: the owner takes it with `/bot-token {t['username']}`."]
            return {"lines": lines, "resolved": [tid, o["id"], sorted(c["id"] for c in chans), mail],
                    "data": {"team": tid, "owner": o["id"], "channels": [c["id"] for c in chans], "email": mail}}
        if action in ("bot-enable", "bot-delete"):
            try:
                edge_own = self.edge.edge_owner_id() if self.edge.owner_login else None
            except Exception:
                edge_own = None
            asker = self._user(self.origin)
            if asker.get("is_bot"):
                raise Refused(f"{self.origin} is a bot: a request comes from a person")
            u = self._user(t["username"])
            if not u.get("is_bot"):
                raise Refused(f"@{t['username']} is not a bot")
            b = self.api("GET", f"/bots/{u['id']}?include_deleted=true") or {}
            # the asker's own bot; a person named in the list may also enable or retire a bot of the edge owner
            if b.get("owner_id") != asker["id"] and not (self._named(action) and edge_own and b.get("owner_id") == edge_own):
                raise Refused(f"the owner of @{t['username']} is not {self.origin}: not "
                              + ("enabling" if action == "bot-enable" else "retiring") + " someone else's bot")
            own = b["owner_id"]
            toks = self._bot_tokens(u["id"])
            if action == "bot-enable":
                if not b.get("delete_at"):
                    raise Refused(f"the bot @{t['username']} is already enabled")
                lines = [f"Enable the bot @{t['username']}, owner @{self._uname(own, names)}",
                         f"**Live tokens: {len(toks)} — revoked before enabling**, otherwise they would come back with the bot"
                         if toks else "No live tokens",
                         f"The owner takes a new token with `/bot-token {t['username']}`."]
            else:
                if b.get("delete_at"):
                    raise Refused(f"the bot @{t['username']} is already retired")
                lines = [f"Retire the bot @{t['username']}, owner @{self._uname(own, names)} — the server deletes bots by "
                         f"disabling them: the account and its posts stay",
                         f"**Live tokens: {len(toks)} — revoked first; `bot-enable` brings the bot back without them**"
                         if toks else "No live tokens",
                         f"After `bot-enable` the owner takes a new token with `/bot-token {t['username']}`."]
            return {"lines": lines, "resolved": [u["id"], own, sorted(toks)], "data": {"bot": u["id"], "owner": own,
                                                                                       "tokens": sorted(toks)}}
        if action == "user-invite":
            return self._plan_invite(t)
        if action == "bot-rename":
            return self._plan_rename(t, names)
        if action == "bot-prefix-rename":
            return self._plan_prefix_rename(t, names)
        if action == "bot-prefix-claim":
            o = self._user(t["claimant"])
            if o.get("is_bot"):
                raise Refused("a bot prefix is claimed by a person, not a bot")
            if o["id"] != t["claimant_id"]:
                raise Refused("the claimant's id does not match the login — call again")
            holder = self.prefix_holder(t["token"])
            if holder and holder != t["claimant"]:
                raise Refused(f"the prefix `{t['token']}` is held by @{holder}: one person at a time")
            lines = [f"Claim the bot prefix `{t['token']}` for @{o['username']}",
                     f"Their `/bot add <role>` will name new bots `@{t['token']}-<role>`; live bots keep their names.",
                     "Nothing at the chat server changes: the claim binds in the journal and is held while they own "
                     f"a bot named `{t['token']}-…`."]
            if holder:
                lines.append("Their own prefix, confirmed once more.")
            return {"lines": lines, "resolved": [o["id"], t["token"]], "data": {"claimant": o["id"], "token": t["token"]}}
        raise Refused(f"action {code(action, 40)} is not in the list")

    def _plan_invite(self, t: dict) -> dict:
        """The dry run of a person: the password rule, the asker, the team, the public channels, and that neither the
        address nor the login belongs to an account (active or deactivated) — all read with the edge's own rights."""
        try:
            rule = (self.api("GET", "/config") or {}).get("PasswordSettings")
        except Exception:
            rule = None
        if not isinstance(rule, dict) or type(rule.get("MinimumLength")) is not int:
            raise Refused("could not read PasswordSettings from the server: the password rule is unknown — nothing is invited")
        if rule["MinimumLength"] > PASSWORD_MAX:
            raise Refused(f"PasswordSettings.MinimumLength is {rule['MinimumLength']}: above the server's own "
                          f"{PASSWORD_MAX}-character limit, no password can be made")
        self.addrs.add(t["email"])
        asker = self._user(self.origin)
        if asker.get("is_bot"):
            raise Refused(f"{self.origin} is a bot: a request comes from a person")
        try:
            tid = self._team(t["team"])
        except urllib.error.HTTPError:
            raise Refused(f"no team {code(t['team'], 64)}")
        chans = [self._channel(tid, n) for n in t["channels"]]
        if any(c.get("type") != "O" for c in chans):
            raise Refused(CLOSED_HINT)
        taken = []
        for what, path in (("address", "/users/email/" + urllib.parse.quote(t["email"], safe="@")),
                           ("login", f"/users/username/{t['login']}")):
            try:
                u = self.api("GET", path)
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    continue
                raise Refused("the chat did not answer whether that address or login is free — try again")
            taken.append(f"{what} in use ({'deactivated' if (u or {}).get('delete_at') else 'active'})")
        if taken:
            raise Refused(IN_USE, detail=" and ".join(taken))
        cids = sorted(c["id"] for c in chans)
        lines = [f"Create the person @{t['login']} ({code(t['email'], 254)}) in team {t['team']}",
                 f"Role: {t['role']}",
                 "Channels: " + (", ".join("~" + c["name"] for c in chans) or "—"),
                 "The account is created at once with a one-time password, handed to the one who presses — shown "
                 "once, to them only; they tell the person outside the chat and ask them to change it at the first "
                 "sign-in (the server cannot force it).",
                 "The asker does not press their own request (the edge owner may)."]
        return {"lines": lines, "resolved": [tid, asker["id"], t["login"], t["email"], t["role"], cids],
                "data": {"team": tid, "channels": cids, "asker": asker["id"], "rule": {
                    k: rule.get(k) for k in ("MinimumLength", "Lowercase", "Uppercase", "Number", "Symbol")}}}

    def _invite(self, plan: dict) -> Tuple[int, int]:
        """Create the account, the team, the channels, read back → (done, total): 1 for the account in its team and 1
        for every channel. A failure before the channels replaces the password at once and names the account."""
        t, d = plan["target"], plan["data"]
        self.created = self.fresh_password = None
        self.addrs.add(t["email"])
        pw = make_password(d["rule"])
        self.secrets.add(pw)
        try:
            u = self.api("POST", "/users", {"username": t["login"], "email": t["email"], "password": pw,
                                            "disable_welcome_email": True})
        except urllib.error.HTTPError as e:
            raise Refused(f"the chat did not create the account ({self.api_error(e)}) — nothing was made")
        uid = u["id"]
        self._made.add(uid)
        self.created = {"user_id": uid, "login": t["login"]}
        try:
            self._record_temporary(uid, t["login"], u.get("create_at"), d["rule"], t["email"])
            self.api("POST", f"/teams/{d['team']}/members", {"team_id": d["team"], "user_id": uid})
        except Exception as e:
            why = self.api_error(e) if isinstance(e, urllib.error.HTTPError) else type(e).__name__
            try:
                new = make_password(d["rule"])
                self.secrets.add(new)
                self.api("PUT", f"/users/{uid}/password", {"new_password": new})
                self._mark(uid, "replaced")
                gone = "its password is replaced and nobody has it"
            except Exception:
                gone = "its password could NOT be replaced — set one at once"
            raise Refused(f"the team step failed ({why}): the account @{t['login']} ({uid}) exists in no team and no "
                          f"channel, {gone}; an operator removes it")
        self.fresh_password = pw
        joined = 0
        for cid in d["channels"]:
            try:
                self.api("POST", f"/channels/{cid}/members", {"user_id": uid})
            except urllib.error.HTTPError as e:
                why = self._cl(self.api_error(e))
                self.first_error = self.first_error or why
                self._log(f"admin: user-invite: channel {cid}: {why}")
            if not self.gone("GET", f"/channels/{cid}/members/{uid}"):
                joined += 1
        made = (self.api("GET", f"/users/{uid}") or {}).get("username") == t["login"]
        return (1 if made else 0) + joined, 1 + len(d["channels"])

    def _record_temporary(self, uid: str, login: str, created_at, rule: dict, address: str) -> None:
        """The account this edge made and whose password is temporary: the login, the id, the times, the masked address
        — never the password. It is what lets the edge watch the account and set a password for it (and for nobody
        else's)."""
        os.makedirs(os.path.join(self.state, "invited"), exist_ok=True)
        fd = os.open(self._record_file(uid), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"user_id": uid, "login": login, "at": self.clock(),
                       "created_at": created_at if type(created_at) is int else int(self.clock() * 1000),
                       "request": getattr(self, "request", None), "address": mask_address(address),
                       "digest": address_digest(address), "rule": rule}, f)

    def _mark(self, uid: str, status: str) -> None:
        """The record's final status (``changed``, ``burned``, ``replaced``, ``gone``): the edge sets no more passwords
        for the account and the sweep skips it. A record that cannot be written is the next sweep's again."""
        self._patch_record(uid, {"status": status, "status_at": self.clock()})

    def _patch_record(self, uid: str, fields: dict) -> None:
        rec = self._record(uid)
        if not rec:
            return
        rec.update(fields)
        tmp = self._record_file(uid) + ".tmp"
        fd = os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(rec, f)
        os.replace(tmp, self._record_file(uid))

    def _owned_prefix(self, owner_login: str, old: str) -> Optional[str]:
        """The prefix ``<p>`` of an old bot name ``<p>-…``: the owner's login or a token the owner holds; the longest."""
        found = [owner_login] if old.startswith(owner_login + "-") else []
        found += [tok for tok in self.claims() if old.startswith(tok + "-") and self.prefix_holder(tok) == owner_login]
        return max(found, key=len) if found else None

    def _plan_rename(self, t: dict, names: Dict[str, str]) -> dict:
        old, new = t["username"], t["new_username"]
        try:
            edge_own = self.edge.edge_owner_id() if self.edge.owner_login else None
        except Exception:
            edge_own = None
        asker = self._user(self.origin)
        if asker.get("is_bot"):
            raise Refused(f"{self.origin} is a bot: a request comes from a person")
        u = self._user(old)
        if not u.get("is_bot"):
            raise Refused(f"@{old} is not a bot")
        b = self.api("GET", f"/bots/{u['id']}?include_deleted=true") or {}
        if b.get("owner_id") != asker["id"] and not (self._named("bot-rename") and edge_own and b.get("owner_id") == edge_own):
            raise Refused(f"the owner of @{old} is not {self.origin}: not renaming someone else's bot")
        own = b["owner_id"]
        if b.get("delete_at"):
            raise Refused(f"the bot @{old} is retired: enable it first")
        owner_login = self._uname(own, names)
        pre = self._owned_prefix(owner_login, old)
        drop = bool(t.get("drop_prefix"))
        if not pre and drop:
            raise Refused(f"@{old} has no prefix to drop: no prefix of its owner @{owner_login} leads its name")
        if drop and new != old[len(pre) + 1:]:
            raise Refused(f"a drop takes the prefix `{pre}-` off and nothing else: the new name is exactly "
                          f"`{old[len(pre) + 1:]}`")
        if not self.gone("GET", f"/users/username/{new}"):
            raise Refused(f"the name @{new} is taken")
        # any free name passes: whether it fits is the confirmer's call, and the card tells them what to know
        notes = self._name_notes(new, owner_login)
        whose = "their" if own == asker["id"] else f"@{owner_login}'s"
        shown = b.get("display_name")
        move_display = shown == old
        disp = (f"Display name: {code(old, 64)} → {code(new, 64)} (it was the old login)" if move_display
                else f"Display name {code(shown, 64)} is kept; the description is not touched")
        if drop:
            local = (f"aimost bot rename {new} --drop-prefix"
                     + (f" --prefix {pre}" if pre != owner_login and CLI_PREFIX.fullmatch(pre) else "") + " --local --apply")
            lines = [f"@{self.origin} drops the prefix of {whose} bot @{old}: it becomes @{new}, owner @{owner_login}", disp,
                     "Stay: id, tokens, posts, threads, channels, owner — the same account under a bare login",
                     f"Old posts keep the text `@{old}`; a mention of `@{old}` reaches nobody afterwards, a `@{new}` mention "
                     "reaches the bot once the owner's bridge has restarted",
                     "The directory shows the bot as \"shared\" until it is built another way; the owner stays the owner",
                     ] + self._drop_claim_lines(pre, owner_login, own, u["id"]) + [
                     f"Not done here: the owner's local state — `{local}` on their machine"
                     + (f" (the CLI's `--prefix` refuses the prefix `{pre}`; the new login is `{new}`: {BOT_SERVICE_STEP}, then "
                        "restart the bridge)" if pre != owner_login and not CLI_PREFIX.fullmatch(pre) else "") + "."]
        else:
            # the CLI's single form takes roles under the owner's prefix (the token file is stored under the role):
            # only a rename that keeps that prefix has a local command; any other name is moved by hand
            if pre and new.startswith(pre + "-") and (pre == owner_login or CLI_PREFIX.fullmatch(pre)):
                local = (f"aimost bot rename {old[len(pre) + 1:]} {new[len(pre) + 1:]}"
                         + (f" --prefix {pre}" if pre != owner_login else "") + " --local --apply")
                step = f"`{local}` on their machine"
            else:
                local = None
                step = HAND_STEP
            lines = [f"@{self.origin} renames {whose} bot @{old} to @{new}, owner @{owner_login}", disp,
                     "Stay: id, tokens, posts, threads, channels, owner — the same account under a new login",
                     f"Old posts keep the text `@{old}`; a new `@{old}` mention reaches nobody, a `@{new}` mention reaches the bot",
                     f"Not done here: the owner's local state — {step}."]
        lines += notes
        owners = [x for x in self.env.get("EDGE_CHANNEL_OWNERS", "").replace(" ", "").split(",") if x.endswith(":" + old)]
        if owners:
            lines.append("Residue for the edge's admin — EDGE_CHANNEL_OWNERS names the old login: " + ", ".join(owners))
        # the notes are in the fingerprint: a card whose notes no longer hold is refused at the press
        return {"lines": lines, "resolved": [u["id"], own, old, new, move_display, notes], "notes": notes,
                "data": {"bot": u["id"], "owner": own, "old": old, "new": new, "display": shown, "move_display": move_display,
                         "local": local, **({"drop": True} if drop else {})}}

    def _own_prefixes(self, login: str) -> List[str]:
        """The prefixes that are the person's own: their login, the prefixes they hold, their latest claim."""
        own = [login] + [tok for tok in self.claims() if self.prefix_holder(tok) == login]
        latest = self.active_prefix(login)
        return own + ([latest] if latest else [])

    def _other_person(self, word: str, login: str) -> List[str]:
        """Notes for a word that is another person's: their login, a bot prefix they hold, or a prefix they claimed
        last (no bot carries it yet, but their next `/bot add` is named by it)."""
        out = []
        try:
            u = self.api("GET", f"/users/username/{word}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            u = None
        if u and not u.get("is_bot") and u.get("username") != login:
            out.append(f"Note: `{word}` is the login of another person, @{u['username']} — the name reads as theirs")
        holder = self.prefix_holder(word)
        if holder and holder != login:
            out.append(f"Note: `{word}` is a bot prefix held by @{holder} — the name reads as theirs")
        claimant = (self.claims().get(word) or {}).get("claimant")
        if claimant and claimant not in (login, holder):
            out.append(f"Note: `{word}` is the latest claim of @{claimant} — the name reads as theirs")
        return out

    def _name_notes(self, new: str, login: str) -> List[str]:
        """What a confirmer should know about a bot's new name: a leading part of it that is another person's login or a
        prefix another person holds, naming that person; else, when no prefix of the owner leads it, a bare name."""
        heads = [new[:i] for i, ch in enumerate(new) if ch == "-" and i > 0]
        notes = [n for h in heads for n in self._other_person(h, login)]
        if not notes and not any(h in self._own_prefixes(login) for h in heads):
            notes.append(f"Note: a bare name — no prefix of @{login} leads it, and others may want it too")
        return notes

    def _drop_claim_lines(self, pre: str, owner_login: str, owner_id: str, bot_id: str) -> List[str]:
        """What a drop does to the prefix: the count of the owner's live bots that keep it and, for a claimed prefix, its
        release when none does (the hold follows the live bots, ``prefix_holder``)."""
        keep = [b for b in self._live_bots() if b.get("owner_id") == owner_id and b.get("user_id") != bot_id
                and (b.get("username") or "").startswith(pre + "-")]
        n = len(keep)
        lines = [f"Live bots of the owner that keep the prefix `{pre}-`: {n}"]
        if pre != owner_login and self.prefix_holder(pre) == owner_login and not n:
            lines.append(f"This is the owner's last live bot under the claimed prefix `{pre}`: the claim is released at once "
                         "and another person's `/bot prefix` of it proceeds")
        return lines

    def _all_bots(self) -> List[dict]:
        """Every bot, enabled or disabled, page by page — the batch of a prefix rename (the one action whose path list
        carries ``include_deleted``); never cached."""
        out, page = [], 0
        while True:
            chunk = self.api("GET", f"/bots?include_deleted=true&page={page}&per_page=200") or []
            out += [b for b in chunk if isinstance(b, dict)]
            if len(chunk) < 200:
                return out
            page += 1

    def _holder_of(self, login: str, names: Dict[str, str]) -> Optional[str]:
        """Who holds the login — "a person" / "a bot of @owner" — None when nobody does (404; a deactivated person and a
        disabled bot hold it too: probed on Mattermost 12.1)."""
        try:
            h = self.api("GET", f"/users/username/{login}")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            return None
        if h.get("is_bot"):
            ob = (self.api("GET", f"/bots/{h['id']}?include_deleted=true") or {}).get("owner_id")
            return "a bot of @" + (self._uname(ob, names) if ob else "?")
        return "a person"

    def _earlier_pairs(self, oid: str, old: str, new: str) -> List[dict]:
        """Pairs an earlier run of this very batch renamed (the journal keeps them with the ids) and whose bot answers
        the new login now with the same id."""
        found: Dict[str, dict] = {}
        for rec in self._journal_records():
            if (rec.get("action") != "bot-prefix-rename" or rec.get("owner") != oid or rec.get("prefix") != old
                    or rec.get("new_prefix") != new or rec.get("result") not in ("done", "partial", "error")):
                continue
            for pr in rec.get("pairs") or []:
                if isinstance(pr, dict) and pr.get("id") and pr.get("new") and pr.get("done"):
                    found[pr["id"]] = pr
        out = []
        for bid, pr in sorted(found.items(), key=lambda kv: kv[1].get("old", "")):
            try:
                if self.api("GET", f"/users/{bid}").get("username") == pr["new"]:
                    out.append(pr)
            except urllib.error.HTTPError:
                pass
        return out

    def _plan_prefix_rename(self, t: dict, names: Dict[str, str]) -> dict:
        old, new = t["prefix"], t["new_prefix"]
        try:
            edge_own = self.edge.edge_owner_id() if self.edge.owner_login else None
        except Exception:
            edge_own = None
        asker = self._user(self.origin)
        if asker.get("is_bot"):
            raise Refused(f"{self.origin} is a bot: a request comes from a person")
        owner = self._user(t["owner"])
        if owner.get("is_bot"):
            raise Refused(f"@{t['owner']} is a bot: the bots of a person move, not a bot's")
        if owner["id"] != asker["id"] and not (self._named("bot-prefix-rename") and edge_own and owner["id"] == edge_own):
            raise Refused(f"@{t['owner']} is not {self.origin}: not moving someone else's bots")
        oid, olog = owner["id"], owner["username"]
        # any other prefix passes: the card says whose it is, and the confirmer decides
        notes = []
        if new not in self._own_prefixes(olog):
            holder, claimant = self.prefix_holder(new), (self.claims().get(new) or {}).get("claimant")
            hint = (f"`/bot prefix {new}` is refused while @{holder} holds it" if holder and holder != olog else
                    f"`/bot prefix {new}` would take it from @{claimant}, whose latest claim it is"
                    if claimant and claimant != olog else f"to make it theirs: `/bot prefix {new}`")
            notes.append(f"Note: `{new}` is not @{olog}'s — not their login, a prefix they hold or their latest claim; "
                         + hint)
        notes += self._other_person(new, olog)
        longer = [x for x in [olog] + [tok for tok in self.claims() if self.prefix_holder(tok) == olog]
                  if x.startswith(old + "-")]
        pairs, stay, bad, taken = [], [], [], []
        for b in sorted(self._all_bots(), key=lambda b: b.get("username") or ""):
            login = b.get("username") or ""
            if not login.startswith(old + "-"):
                continue
            if b.get("owner_id") != oid:
                stay.append(f"@{login} — owned by @{self._uname(b.get('owner_id'), names) if b.get('owner_id') else '?'}, "
                            "not by the owner")
            elif any(login.startswith(x + "-") for x in longer):
                stay.append(f"@{login} — under the longer prefix the owner also holds")
            else:
                target = new + login[len(old):]
                shown = b.get("display_name")
                pairs.append({"id": b["user_id"], "old": login, "new": target, "disabled": bool(b.get("delete_at")),
                              "display": shown, "move_display": shown == login})
                if (not NAME.fullmatch(target) or target in RESERVED_LOGINS or target.endswith(".") or ".." in target):
                    bad.append(target)
        earlier = self._earlier_pairs(oid, old, new)
        # the owner already has bots under the new prefix (other than an earlier run of this batch moved): the reverse
        # `--all` would move them too, so the way back is named pair by pair
        moved = {x["id"] for x in earlier}
        per_pair = any(b.get("owner_id") == oid and (b.get("username") or "").startswith(new + "-")
                       and b.get("user_id") not in moved for b in self._all_bots())
        if not pairs:
            raise Refused(f"@{olog} owns no bot named `{old}-…`" + (" — everything was renamed earlier" if earlier else "")
                          + ": no bot to move")
        if bad:
            raise Refused("outside the username rule (1 to 64 of a-z0-9._-, no dot at an end or doubled): "
                          + ", ".join("@" + x for x in bad))
        for pr in pairs:
            h = self._holder_of(pr["new"], names)
            if h:
                taken.append(f"@{pr['new']} is held by {h}")
        if taken:
            raise Refused("the batch is refused as a whole — " + "; ".join(taken))
        whose = "their" if oid == asker["id"] else f"@{olog}'s"
        lines = [f"@{self.origin} moves {whose} bots from `{old}-` to `{new}-`: {len(pairs)} bot(s), one press",
                 *[f"@{x['old']} → @{x['new']}" + (" (disabled — stays disabled)" if x["disabled"] else "") +
                   ((f" · display name {code(x['old'], 64)} → {code(x['new'], 64)}") if x["move_display"] else "")
                   for x in pairs]]
        if earlier:
            lines.append("Already renamed earlier, same id: " + ", ".join(f"@{x['new']}" for x in earlier))
        if stay:
            lines.append("Stay: " + "; ".join(stay))
        lines += ["Stay: id, tokens, posts, threads, channels, owner — the same accounts under new logins",
                  f"Old posts keep the text `@{old}-…`; a new mention of an old login reaches nobody; the old prefix is "
                  "held by nobody once the last bot has moved",
                  f"Not done here: the owner's local state — `aimost bot rename --all {old} {new} --local --apply` on "
                  "their machine."]
        own = [x for x in self.env.get("EDGE_CHANNEL_OWNERS", "").replace(" ", "").split(",")
               if any(x.endswith(":" + pr["old"]) for pr in pairs)]
        lines += notes
        if own:
            lines.append("Residue for the edge's admin — EDGE_CHANNEL_OWNERS names old logins: " + ", ".join(own))
        return {"lines": lines, "resolved": [oid, old, new, [[x["id"], x["old"], x["new"], x["move_display"], x["disabled"]]
                                                             for x in pairs], notes], "notes": notes,
                "data": {"owner": oid, "prefix": old, "new_prefix": new, "pairs": pairs, "per_pair": per_pair,
                         "local": f"aimost bot rename --all {old} {new} --local --apply"}}

    def rollback_plan(self, result: dict) -> dict:
        """A rollback of a result: only what the edge did (data in the state), 24 h, once. Deleting posts — irreversible."""
        action = result.get("action")
        if action in IRREVERSIBLE:
            raise Refused("irreversible: the copy is in the admin journal")
        if str(action).startswith("rollback:"):
            raise Refused("this is a rollback: there is no rollback of a rollback")
        if action in REVERSED:
            try:
                data = self.backup_read(result.get("backup")).get("data")
            except (OSError, ValueError, Refused):
                data = None
            rev = self.reverse_of(action, (result.get("request") or {}).get("target"), data)
            raise Refused(NO_ROLLBACK + (f" — {rev}" if rev else ""))
        if time.time() * 1000 - float(result.get("at") or 0) > ROLLBACK_TTL_S * 1000:
            raise Refused("a rollback — only within 24 h")
        bk = self.backup_read(result.get("backup"))
        undo = self.undo_read(result.get("backup"))
        if action == "bot-prefix-claim":
            raise Refused("a bot prefix claim has nothing to undo: it made no chat object — the claim binds in the journal")
        if os.path.exists(os.path.join(self.state, "used", "rb-" + result["backup"])):
            raise Refused("already rolled back")
        self.action = "rollback:" + str(action)
        names: Dict[str, str] = {}
        if action == "sidebar-category":
            return {"lines": [f"Roll back the category {code(bk['request']['target']['name'], 22)}: remove the channels the "
                              f"edge added for {len(undo['cats'])} people (their own categories and channels stay): "
                              + ", ".join("@" + self._uname(c["uid"], names) for c in undo["cats"][:10])],
                    "resolved": undo["cats"], "data": {"team": bk["data"]["team"], "cats": undo["cats"]}, "of": action}
        if action in ("channel-member-add", "channel-member-remove"):
            d = bk["data"]
            c = self.api("GET", f"/channels/{d['channel']}")
            if action == "channel-member-remove" and c.get("type") != "O":
                raise Refused(CLOSED_HINT)
            who = self._uname(d["user"], names)
            line = (f"Remove @{who} from ~{c['name']}" if action == "channel-member-add"
                    else f"Put @{who} back into ~{c['name']} (public)")
            return {"lines": [f"Rollback: {line}"], "resolved": [d["channel"], d["user"]], "data": d, "of": action}
        if action == "bot-create" and undo.get("user") and not undo.get("bot"):
            uid = undo["user"]
            if not ID.fullmatch(uid):
                raise Refused("the rollback data has no user id")
            return {"lines": [f"Rollback: remove the half-made account @{self._uname(uid, names)} (never became a bot)"],
                    "resolved": [uid], "data": {"user": uid}, "of": action}
        if action == "bot-create":
            bid = undo.get("bot")
            if not bid or not ID.fullmatch(bid):
                raise Refused("the rollback data has no bot id")
            return {"lines": [f"Rollback: disable the bot @{self._uname(bid, names)}"], "resolved": [bid],
                    "data": {"bot": bid}, "of": action}
        raise Refused(f"no rollback for {action}")

    def _bot_email_host(self) -> str:
        """The host for a bot's placeholder mail: SiteURL as the server itself knows it."""
        try:
            site = ((self.api("GET", "/config") or {}).get("ServiceSettings") or {}).get("SiteURL") or ""
            host = urllib.parse.urlsplit(site if "//" in site else "//" + site).hostname
            if host:
                return "bots." + host.lower()
        except Exception:
            pass
        return "bots.invalid"

    # backups and undo data
    @staticmethod
    def _state_name(name):
        if not isinstance(name, str) or not re.fullmatch(r"[0-9]{8}-[0-9]{6}-[0-9a-f]{6}-[a-z:-]{3,40}\.json", name):
            raise Refused("no copy to roll back from")
        return name

    def backup_write(self, action, req, plan) -> str:
        d = os.path.join(self.state, "backup")
        os.makedirs(d, exist_ok=True)
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-{secrets.token_hex(3)}-{action.replace(':', '-')}.json"
        text = json.dumps({"action": action, "request": req, "resolved": plan["resolved"], "data": plan["data"]},
                          ensure_ascii=False)
        if action == "user-invite":          # nothing is restored from this copy: the address stays out of it
            text = self._clean(text)
        with open(os.path.join(d, name), "x", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        return name

    def backup_read(self, name):
        with open(os.path.join(self.state, "backup", self._state_name(name)), encoding="utf-8") as f:
            return json.load(f)

    def undo_write(self, name, undo):
        d = os.path.join(self.state, "undo")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, name), "w", encoding="utf-8") as f:
            json.dump(undo, f, ensure_ascii=False)

    def undo_read(self, name):
        try:
            with open(os.path.join(self.state, "undo", self._state_name(name)), encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            return {}

    # execution
    def execute(self, action, plan, undo):
        """→ (done, total). ``undo`` fills as it goes: after a failure midway the rollback knows what was done."""
        self.action = action
        self.first_error = None
        self.batch, self.batch_failed = [], None
        d, done = plan["data"], 0
        if action in IRREVERSIBLE:
            for p in d["posts"]:
                try:
                    self.api("DELETE", f"/posts/{p['id']}?permanent=true")
                except urllib.error.HTTPError as e:
                    if e.code != 404:
                        why = self.api_error(e)
                        self.first_error = self.first_error or why
                        self.edge.log(f"admin: DELETE {p['id']}: {why}")
                if self.gone("GET", f"/posts/{p['id']}"):
                    done += 1
            return done, len(d["posts"])
        if action == "sidebar-category":
            tid = d["team"]
            undo.setdefault("cats", [])
            for uid, kind, missing in plan["resolved"]:
                base = f"/users/{uid}/teams/{tid}/channels/categories"
                cur = self._cat(self.api("GET", base) or {}, name=plan["name"])
                if cur:
                    cur = dict(cur)
                    have = list(cur.get("channel_ids") or [])
                    added = [i for i in missing if i not in have]
                    cur["channel_ids"] = have + added
                    self.api("PUT", f"{base}/{cur['id']}", cur)
                    undo["cats"].append({"uid": uid, "cat": cur["id"], "created": False, "added": added})
                else:
                    c = self.api("POST", base, {"user_id": uid, "team_id": tid, "display_name": plan["name"],
                                                "type": "custom", "channel_ids": missing})
                    undo["cats"].append({"uid": uid, "cat": c["id"], "created": True, "added": missing})
                cur = self._cat(self.api("GET", base) or {}, name=plan["name"])
                if cur and all(i in (cur.get("channel_ids") or []) for i in missing):
                    done += 1
            return done, len(plan["resolved"])
        if action == "channel-member-add":
            self.api("POST", f"/channels/{d['channel']}/members", {"user_id": d["user"]})
            return (0 if self.gone("GET", f"/channels/{d['channel']}/members/{d['user']}") else 1), 1
        if action == "channel-member-remove":
            self.api("DELETE", f"/channels/{d['channel']}/members/{d['user']}")
            return (1 if self.gone("GET", f"/channels/{d['channel']}/members/{d['user']}") else 0), 1
        if action == "bot-create":
            # Mattermost 12.1: POST /bots refuses a bot session whatever the roles — the edge is one. Two steps instead:
            # an ordinary account (a throwaway password, no welcome mail), seconds later converted into a bot.
            t = plan["target"]
            u = self.api("POST", "/users", {"username": t["username"], "email": plan["data"]["email"],
                                            "password": secrets.token_urlsafe(24) + "!Aa1",
                                            "disable_welcome_email": True})
            undo["user"] = uid = u["id"]
            b = self.api("POST", f"/users/{uid}/convert_to_bot")
            undo.pop("user")
            undo["bot"] = bid = b["user_id"]
            patch = {"display_name": t["display_name"]}
            if t["description"]:
                patch["description"] = t["description"]
            self.api("PUT", f"/bots/{bid}", patch)
            self.api("POST", f"/bots/{bid}/assign/{d['owner']}")
            self.api("POST", f"/teams/{d['team']}/members", {"team_id": d["team"], "user_id": bid})
            for c in d["channels"]:
                self.api("POST", f"/channels/{c}/members", {"user_id": bid})
            made = (self.api("GET", f"/bots/{bid}") or {}).get("owner_id") == d["owner"]
            # a self-create: the token is held for the requester once (never a post, never the journal's value);
            # a `/bot add` self-create is not held — the person has no bot to claim with, the owner DM says `/bot-token`
            if made and plan["target"].get("owner") == self.origin and not self.no_hold:
                self.hold(bid, plan["target"]["username"])
            return (1 if made else 0), 1
        if action == "user-invite":
            return self._invite(plan)
        if action == "bot-prefix-claim":
            # the claim itself is the journal line this execution writes: nothing is done at the chat server
            holder = self.prefix_holder(d["token"])
            if holder and holder != plan["target"]["claimant"]:
                raise Refused(f"the prefix `{d['token']}` went to @{holder} meanwhile")
            return 1, 1
        if action == "bot-enable":
            for tid in d["tokens"]:       # before enabling: no window where an old token works
                self.api("POST", "/users/tokens/revoke", {"token_id": tid})
            if self._bot_tokens(d["bot"]):
                raise Refused("old tokens were not revoked — the bot is not enabled")
            self.api("POST", f"/bots/{d['bot']}/enable")
            b = self.api("GET", f"/bots/{d['bot']}?include_deleted=true") or {}
            return (1 if not b.get("delete_at") and b.get("owner_id") == d["owner"] else 0), 1
        if action == "bot-rename":
            patch = {"username": d["new"]}
            if d["move_display"]:
                patch["display_name"] = d["new"]
            return self._patch_login(d["bot"], patch, d["old"], d["new"]), 1
        if action == "bot-prefix-rename":
            self.batch = [dict(p, done=False) for p in d["pairs"]]
            for pr, rec in zip(d["pairs"], self.batch):
                patch = {"username": pr["new"]}
                if pr["move_display"]:
                    patch["display_name"] = pr["new"]
                if not self._patch_login(pr["id"], patch, pr["old"], pr["new"]):
                    self.batch_failed = pr
                    break
                rec["done"] = True
                done += 1
            return done, len(d["pairs"])
        if action == "bot-delete":
            for tid in d["tokens"]:       # before disabling: a disabled bot's tokens are not revoked by the server
                self.api("POST", "/users/tokens/revoke", {"token_id": tid})
            if self._bot_tokens(d["bot"]):
                raise Refused("the tokens were not revoked — the bot is not retired")
            self.api("POST", f"/bots/{d['bot']}/disable")
            b = self.api("GET", f"/bots/{d['bot']}?include_deleted=true") or {}
            return (1 if b.get("delete_at") and b.get("owner_id") == d["owner"] else 0), 1
        raise Refused(f"action {action} is not in the list")

    def _patch_login(self, bid: str, patch: dict, was: str, want: str) -> int:
        """``PUT /bots/{id}`` and read again: 1 only when the account answers ``want`` and ``was`` is not found. An
        answer of the patch is no proof either way — the server answers 400 for an upper-case name and still writes."""
        try:
            self.api("PUT", f"/bots/{bid}", patch)
        except urllib.error.HTTPError as e:
            why = self.api_error(e)
            self.first_error = self.first_error or why
            self.edge.log(f"admin: PUT /bots/{bid}: {why}")
        return 1 if self.api("GET", f"/users/{bid}").get("username") == want and self.gone("GET", f"/users/username/{was}") else 0

    # ── the token held for the requester (admin spec: "A confirmed self-create holds its token for the requester once") ──
    def hold(self, bid: str, bot_username: str) -> None:
        """Issue the new bot's token and hold it for one claim by the requester. The value goes nowhere else: no journal
        line, no post. A failure here does not undo the bot — the person's ``/bot-token`` still works."""
        self.held: Optional[dict] = None
        try:
            made = self.api("POST", f"/users/{bid}/tokens", {"description": "aimost new-bot"})
            tok, tid = made.get("token"), made.get("id")
            if not tok or not tid:
                raise ValueError("no token received")
        except Exception as e:
            self.journal(action=self.action, target=getattr(self, "request", None), result="held: error",
                         why=f"{type(e).__name__}")
            self.held_note = "the token could not be held — the owner takes it with `/bot-token`"
            return
        # the id too: a real Mattermost revokes by token_id, not by the value (verified on 12.1)
        self.held = {"bot": bot_username, "bid": bid, "token": tok, "token_id": tid, "at": int(time.time())}
        self.held_note = "token held for the requester, once"

    def claim(self, call, args: List[str]) -> str:
        """``/agent admin claim <request card id>`` — the held token to the bot that asked, once, within the hold time.
        The response reaches only the caller (a command response, never a post); refusals name the request card, never
        a value."""
        uid = call.user_id
        card_id = args[1] if len(args) > 1 else None
        try:
            self.secret()
            if not (call.caller or {}).get("is_bot"):
                raise Refused("a held token is claimed by the bot that asked — a person takes a token with `/bot-token`")
            if not card_id or not ID.fullmatch(card_id):
                raise Refused("the request card id is needed")
            self.action = None
            try:
                card = self.api("GET", f"/posts/{card_id}")
            except urllib.error.HTTPError as e:
                if e.code in (403, 404):
                    raise Refused(NOTHING_HELD)
                raise
            pid = ((card.get("props") or {}).get(CONFIRM) or {}).get("post")
            if card.get("user_id") != self.edge.me() or not isinstance(pid, str) or not ID.fullmatch(pid):
                raise Refused(NOTHING_HELD)
            f = os.path.join(self.state, HELD, pid + ".json")
            if not os.path.exists(f):
                raise Refused(NOTHING_HELD)
            req = (self.api("GET", f"/posts/{pid}").get("props") or {}).get(REQ) or {}
            if req.get("requester") != uid:
                raise Refused("only the bot that asked for this request may claim")
            move = f + ".claimed"
            try:                                    # the move is the single use: a second claim finds no file
                os.replace(f, move)
            except OSError:
                raise Refused(NOTHING_HELD)
            try:
                with open(move, encoding="utf-8") as fh:
                    held = json.load(fh)
            except ValueError:
                os.remove(move)
                raise Refused("the hold was unreadable — `/bot-token` is the way now")
            self.action = "bot-claim"
            if time.time() - float(held.get("at") or 0) > float(self.env.get("EDGE_ADMIN_HOLD_S", TTL_S)):
                try:
                    self.api("POST", "/users/tokens/revoke", {"token_id": held["token_id"]})
                except Exception as e:
                    self.edge.log(f"admin: claim expiry: token not revoked ({type(e).__name__})")
                os.remove(move)
                raise Refused("expired — `/bot-token` is the way now")
            os.remove(move)
            self.journal(action="bot-claim", target=card_id, requester=(call.caller or {}).get("username"),
                         result="claimed", bot=held.get("bot"))
            return (f"held for @{code(held.get('bot'), 64)} — one time. The file goes in 0600, the value stays yours:\n"
                    f"```\n{held['token']}\n```")
        except Refused as e:
            self.journal(action="bot-claim", target=card_id, requester=uid, result="refused", why=str(e))
            return f"{REFUSED_AS}{e}"

    # ── user-invite: the limits, the claim, the status, the watch ─────────────────────────────────────────────────
    def _env_int(self, name: str, default: int) -> int:
        try:
            return int(self.env.get(name, "") or default)
        except ValueError:
            return default

    def _env_float(self, name: str, default: float) -> float:
        try:
            v = float(self.env.get(name, "") or default)
        except ValueError:
            return default
        return v if v == v else default

    def _check_open(self, origin: str) -> None:
        """The asker's cards not yet pressed or expired, from the journal: ``asked`` closed by ``started`` or ``declined``."""
        cap, now = self._env_int("EDGE_INVITE_OPEN_MAX", 3), self.clock()
        asked: Dict[str, float] = {}
        closed = set()
        for r in self._journal_records():
            if r.get("action") == "user-invite" and r.get("result") == "asked" and r.get("origin") == origin:
                asked[r.get("target")] = r.get("at", 0) / 1000
            elif r.get("result") == "started" and r.get("action") == "user-invite":
                closed.add(r.get("target"))
            elif r.get("result") == "declined" and r.get("action") is None:
                closed.add(r.get("target"))
        open_ = sum(1 for pid, at in asked.items() if pid not in closed and now - at < TTL_S)
        if open_ >= cap:
            raise Refused(f"{origin} already has {open_} open invitation cards — the limit is {cap} (EDGE_INVITE_OPEN_MAX): "
                          "a confirmer presses or declines one, or it expires in 15 minutes")

    def _check_refused(self, origin: str) -> None:
        """What the asker learns from refusals: a request the dry run refuses ("already in use") tells a taken address
        from a free one, so each asker has ``EDGE_INVITE_REFUSED_MAX`` of them in 24 hours (the ``refused`` lines of the
        dry run in the journal). Past it the answer says only that the day's requests are used up."""
        cap, since = self._env_int("EDGE_INVITE_REFUSED_MAX", 10), self.clock() * 1000 - 24 * 3600 * 1000
        n = sum(1 for r in self._journal_records()
                if r.get("action") == "user-invite" and r.get("result") == "refused" and r.get("origin") == origin
                and r.get("stage") == DRY_STAGE and r.get("at", 0) >= since)
        if n >= cap:
            raise Refused("too many invitation requests today — try again tomorrow",
                          detail=f"{origin}: {n} requests refused at the dry run in the last 24 hours — the limit is {cap} "
                                 "(EDGE_INVITE_REFUSED_MAX)")

    def _check_daily(self) -> None:
        """Accounts made in the last 24 hours on this server: the ``started`` lines of ``user-invite``."""
        cap, since = self._env_int("EDGE_INVITE_DAILY_MAX", 10), self.clock() * 1000 - 24 * 3600 * 1000
        n = sum(1 for r in self._journal_records()
                if r.get("action") == "user-invite" and r.get("result") == "started" and r.get("at", 0) >= since)
        if n >= cap:
            raise Refused(f"{n} account{'' if n == 1 else 's'} were made in the last 24 hours — the limit is {cap} "
                          "(EDGE_INVITE_DAILY_MAX): try later")

    def _hold_window(self) -> float:
        return self._env_float("EDGE_INVITE_HOLD_S", TTL_S)

    def _hold_write(self, pid: str, user: str, login: str, password: str) -> bool:
        """The password for one claim by the one who pressed: 0600, in the edge's state, never the journal."""
        try:
            d = os.path.join(self.state, INVITE_HELD)
            os.makedirs(d, exist_ok=True)
            fd = os.open(os.path.join(d, pid + ".json"), os.O_CREAT | os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump({"login": login, "by": user, "at": self.clock(), "password": password}, f)
            return True
        except OSError as e:
            self._log(f"admin: user-invite: the password could not be held ({type(e).__name__})")
            return False

    def _hold_peek(self, f: str) -> Optional[dict]:
        try:
            with open(f, encoding="utf-8") as fh:
                held = json.load(fh)
        except (OSError, ValueError):
            return None
        return held if isinstance(held, dict) else None

    def purge_holds(self) -> int:
        """Holds past the window are removed, claimed or not."""
        d, n, now, window = os.path.join(self.state, INVITE_HELD), 0, self.clock(), self._hold_window()
        try:
            names = os.listdir(d)
        except OSError:
            return 0
        for name in names:
            f = os.path.join(d, name)
            held = self._hold_peek(f) if name.endswith(".json") else None
            if held is not None and now - float(held.get("at") or 0) <= window:
                continue
            try:
                os.remove(f)
                n += 1
            except OSError:
                pass
        return n

    def invite_claim(self, uid: str, pid: str) -> str:
        """``/user invite claim <request post id>``: the held one-time password to the confirmer who pressed, once,
        within ``EDGE_INVITE_HOLD_S``. The answer reaches only the caller; refusals name the request, never the value."""
        self._begin()
        self.action = None
        try:
            if not isinstance(pid, str) or not ID.fullmatch(pid):
                raise Refused("the request post id is needed — `/user invite claim <request post id>`")
            f = os.path.join(self.state, INVITE_HELD, pid + ".json")
            held = self._hold_peek(f)
            if held is None:
                raise Refused(NOTHING_HELD)
            if held.get("by") != uid:
                raise Refused(NOTHING_HELD, detail="the caller is not the confirmer who pressed")
            move = f + ".claimed"
            try:                                    # the move is the single use: a second claim finds no file
                os.replace(f, move)
            except OSError:
                raise Refused(NOTHING_HELD)
            try:
                with open(move, encoding="utf-8") as fh:
                    held = json.load(fh)
            except (OSError, ValueError):
                held = None
            try:
                os.remove(move)
            except OSError:
                pass
            if not isinstance(held, dict) or not isinstance(held.get("password"), str):
                raise Refused("the hold was unreadable — an operator gives the person a new start")
            if self.clock() - float(held.get("at") or 0) > self._hold_window():
                raise Refused("expired — the one-time password is gone; an operator gives the person a new start")
            self.journal(action="user-invite", target=pid, step="claim", confirmed_by=uid, result="claimed",
                         login=held.get("login"))
            return self._delivery(held.get("login"), held["password"], pid, claim=True)
        except Refused as e:
            self.journal(action="user-invite", target=pid if isinstance(pid, str) else None, step="claim", requester=uid,
                         result="refused", why=e.detail or str(e))
            return f"admin: refused — {e}"

    def _delivery(self, login, password: str, pid: str, claim: bool = False) -> str:
        mins = max(1, int(self._hold_window() // 60))
        return (f"The one-time password of @{login}, shown once, to you only:\n```\n{password}\n```\n"
                "Tell it to the person outside the chat (in person, by phone) and ask them to change it at the first "
                "sign-in — the server cannot force it; a password nobody changed within "
                f"{self._env_float('EDGE_INVITE_TTL_H', 24):g} h is replaced." +
                ("" if claim else f"\nMissed it? `/user invite claim {pid}` — once, within {mins} min."))

    _STATES = {"ordered": "recorded", "asked": "recorded", "started": "confirmed", "done": "created", "partial": "created",
               "error": "failed", "changed": "password changed", "burned": "password burned"}

    def invite_status(self, login: str) -> str:
        """``/user invite status``: the asker's own requests from the journal, in plain words, the address masked."""
        mine: Dict[str, list] = {}
        rows: List[list] = []                 # [at, state, address, why, target]
        for r in self._journal_records():
            if r.get("action") not in ("user-invite", None) or r.get("step") or r.get("origin") not in (login, None):
                continue
            pid, res = r.get("target"), r.get("result")
            if res == "ordered" and r.get("origin") == login and pid:
                mine[pid] = row = [r.get("at", 0), "recorded", r.get("address") or "", "", pid]
                rows.append(row)
            elif r.get("action") == "user-invite" and not pid and res == "refused" and r.get("origin") == login:
                rows.append([r.get("at", 0), "refused", r.get("address") or "", r.get("shown") or r.get("why") or "", None])
            elif pid in mine:
                row = mine[pid]
                if res == "refused" and r.get("action") == "user-invite":
                    row[1], row[3] = "refused", r.get("shown") or r.get("why") or ""
                elif res == "declined":
                    row[1], row[3] = "refused", f"declined by @{r.get('confirmed_by')}"
                elif res in self._STATES and r.get("action") == "user-invite":
                    row[1] = self._STATES[res]
                else:
                    continue
                row[0] = r.get("at", row[0])
        if not rows:
            return "Nothing recorded for you yet."
        now, out = time.localtime(), []
        for at, state, addr, why, _ in sorted(rows, key=lambda x: -x[0])[:15]:
            t = time.localtime(at / 1000)
            when = time.strftime("%H:%M" if t[:3] == now[:3] else "%Y-%m-%d %H:%M", t)
            out.append(f"- {state}" + (f" — {why[:160]}" if state == "refused" and why else "") +
                       (f" — `{addr}`" if addr else "") + f" · {when}")
        return "Your invitations:\n" + "\n".join(out)

    def _changed(self, uid: str, rec: dict) -> bool:
        """Did the person change the password? The person's own ``/api/v4/users/{id}/password`` (or
        ``/api/v4/users/me/password``) line with ``completed`` after the account was made: the server hides
        ``last_password_update`` from an admin, and the edge's own replacement leaves no line in the person's record
        (probed on Mattermost 12.1.0)."""
        since = rec.get("created_at") if type(rec.get("created_at")) is int else int(float(rec.get("at") or 0) * 1000) - 5000
        # the line holds the path as the client sent it: the id, or ``me`` (probed on Mattermost 12.1.0)
        want = (f"/api/v4/users/{uid}/password", "/api/v4/users/me/password")
        for page in range(20):
            lines = self.api("GET", f"/users/{uid}/audits?page={page}&per_page=200") or []
            if any(isinstance(x, dict) and x.get("action") in want and x.get("extra_info") == "completed"
                   and (x.get("create_at") or 0) > since for x in lines):
                return True
            if len(lines) < 200:
                return False
        return False

    def sweep_once(self) -> Dict[str, int]:
        """One pass over the accounts this edge made: a changed password is recorded, one nobody changed within
        ``EDGE_INVITE_TTL_H`` is replaced by a random one nobody sees. A server error leaves an account for the next
        pass — an account whose state is unknown is never burned; nothing here raises."""
        out = {"changed": 0, "burned": 0, "errors": 0, "held_removed": 0, "renames_expired": 0}
        self._begin()
        try:
            out["held_removed"] = self.purge_holds()
        except Exception as e:
            self._log(f"admin: user-invite sweep: holds: {type(e).__name__}")
        try:
            out["renames_expired"] = self.expire_renames()
        except Exception as e:
            self._log(f"admin: sweep: renames: {type(e).__name__}")
        try:
            out["status_expired"] = self.expire_status()
        except Exception as e:
            self._log(f"admin: sweep: status lines: {type(e).__name__}")
        try:
            from . import postexpire
            out["posts_expired"] = postexpire.due(self)
        except Exception as e:
            self._log(f"admin: sweep: post-expire: {type(e).__name__}")
        try:
            from . import postpurge
            out["purge_cards_expired"] = postpurge.expire_cards(self)
        except Exception as e:
            self._log(f"admin: sweep: purge cards: {type(e).__name__}")
        try:
            out["directory"] = 1 if self.directory_due() else 0
        except Exception as e:
            self._log(f"admin: sweep: agent directory: {type(e).__name__}")
        try:
            names = sorted(os.listdir(os.path.join(self.state, "invited")))
        except OSError:
            return out
        ttl = self._env_float("EDGE_INVITE_TTL_H", 24) * 3600
        for name in names:
            if not re.fullmatch(r"[a-z0-9]{26}\.json", name):
                continue
            uid, rec = name[:-5], None
            try:
                rec = self._record(uid)
                if not rec or rec.get("status"):
                    continue
                self._begin()
                self.action = "user-invite"
                who = {"login": rec.get("login"), "user_id": uid, "address": rec.get("address"), "digest": rec.get("digest")}
                try:
                    changed = self._changed(uid, rec)
                except urllib.error.HTTPError as e:
                    if e.code != 404:
                        raise
                    self._mark(uid, "gone")
                    self._log(f"admin: user-invite sweep: @{rec.get('login')} is gone from the server — no longer watched")
                    continue
                if changed:
                    self._changed_now(uid, rec, who)
                    out["changed"] += 1
                elif self.clock() - float(rec.get("at") or 0) >= ttl:
                    out["burned" if self._burn(uid, rec, who, ttl) else "changed"] += 1
                if rec.get("fails"):
                    self._patch_record(uid, {"fails": 0})
            except Exception as e:
                out["errors"] += 1
                self._log(f"admin: user-invite sweep: {uid}: {type(e).__name__}")
                self._watch_failed(uid, rec, e)
            finally:
                self.action = None
        return out

    # ── the agent directory the edge keeps (status spec) ────────────────────────────────────────────────────────────
    def _directory_file(self) -> str:
        return os.path.join(self.state, "agents.json")

    def directory_due(self) -> bool:
        """The sweep's publication: when ``EDGE_AGENTS_CHANNEL`` is set and the last publication is
        ``EDGE_AGENTS_EVERY_H`` hours old, never made, or failed. → published now."""
        if not (self.env.get("EDGE_AGENTS_CHANNEL") or "").strip():
            return False
        try:
            with open(self._directory_file(), encoding="utf-8") as f:
                last = json.load(f)
        except (OSError, ValueError):
            last = {}
        every = self.setting("EDGE_AGENTS_EVERY_H", AGENTS_EVERY_H)
        at = last.get("at") if isinstance(last, dict) and type(last.get("at")) in (int, float) else None
        if at is not None and not last.get("failed") and (every <= 0 or self.clock() - at < every * 3600):
            return False
        return self.publish_directory()

    def republish(self) -> None:
        """The directory after a bot action, in a thread with an Admin of its own: reading every user and bot of a large
        server must not hold the press past the chat's integration timeout."""
        edge = self.edge
        self.spawn(lambda: Admin(edge).publish_directory())

    @staticmethod
    def spawn(job) -> None:
        threading.Thread(target=job, name="aimost-agents-directory", daemon=True).start()

    def publish_directory(self) -> bool:
        """Publish the agent directory into ``EDGE_AGENTS_CHANNEL`` (nothing when it is empty): one pinned post of the
        edge account, edited in place; a failure is a log line, and the next sweep tries again. → published."""
        from aimost import agents
        cid = (self.env.get("EDGE_AGENTS_CHANNEL") or "").strip()
        if not cid:
            return False
        with _DIRECTORY_LOCK:                     # the sweep and a press never publish at once: no doubled pin
            return self._publish_directory(cid)

    def _publish_directory(self, cid: str) -> bool:
        from aimost import agents
        old, self.action = self.action, "agents-publish"
        ok, rec = False, {"at": self.clock()}
        try:
            me = self.edge.me()
            outcome, pid = agents.edge_publish(
                self.api, me, cid, shared=_csv(self.env.get("EDGE_AGENTS_SHARED")),
                service=_csv(self.env.get("EDGE_AGENTS_SERVICE")),
                journal=lambda **r: self.journal(action="agents-directory", **r))
            rec.update(post=pid, outcome=outcome)
            ok = True
        except Exception as e:
            why = self.api_error(e) if isinstance(e, urllib.error.HTTPError) else type(e).__name__
            self._log(f"admin: agent directory not published ({why}) — the next sweep tries again")
            rec["failed"] = why
        finally:
            self.action = old
        try:
            os.makedirs(self.state, exist_ok=True)
            with open(self._directory_file(), "w", encoding="utf-8") as f:
                json.dump(rec, f)
        except OSError as e:
            self.edge.log(f"admin: agent directory: the state not written ({type(e).__name__})")
        return ok

    def _changed_now(self, uid: str, rec: dict, who: dict) -> None:
        self._mark(uid, "changed")
        self.journal(action="user-invite", target=rec.get("request"), result="changed", **who)

    def _watch_failed(self, uid: str, rec: Optional[dict], e: Exception) -> None:
        """A pass that failed for an account is counted in its record; after ``EDGE_INVITE_WATCH_FAILS`` (6) in a row
        the owner is told once, in the log channel, that the account is not being watched (a 403 or a 500 that does not
        pass looks like nothing else). The account is still not burned: its state is unknown."""
        try:
            if not rec or rec.get("status"):
                return
            code_ = e.code if isinstance(e, urllib.error.HTTPError) else type(e).__name__
            n = int(rec.get("fails") or 0) + 1
            fields = {"fails": n, "fail_code": str(code_)}
            if n >= max(1, self._env_int("EDGE_INVITE_WATCH_FAILS", 6)) and not rec.get("fail_told"):
                fields["fail_told"] = True
                self.log_post(f"admin: user-invite — the watch of @{rec.get('login')} ({rec.get('address') or 'address not kept'}, "
                              f"request `{rec.get('request')}`) failed {n} passes in a row (the last answer: {code_}): "
                              "its one-time password is not being watched or burned until the chat answers — an operator looks")
            self._patch_record(uid, fields)
        except Exception as x:
            self._log(f"admin: user-invite sweep: {uid}: the failure could not be recorded ({type(x).__name__})")

    def _burn(self, uid: str, rec: dict, who: dict, ttl: float) -> bool:
        """Replace the password nobody changed → True; False when the person changed it after all: the audit record is
        read again right before the ``PUT``, so only the one request between that read and the ``PUT`` is left open."""
        try:
            rule = (self.api("GET", "/config") or {}).get("PasswordSettings")
        except Exception:
            rule = None
        if not isinstance(rule, dict) or type(rule.get("MinimumLength")) is not int:
            rule = rec.get("rule") if isinstance(rec.get("rule"), dict) else {"MinimumLength": 64}
        pw = make_password(rule)
        self.secrets.add(pw)
        if self._changed(uid, rec):
            self._changed_now(uid, rec, who)
            return False
        self.api("PUT", f"/users/{uid}/password", {"new_password": pw})
        self._mark(uid, "burned")
        self.journal(action="user-invite", target=rec.get("request"), result="burned", **who)
        if rec.get("request"):
            try:
                os.remove(os.path.join(self.state, INVITE_HELD, f"{rec['request']}.json"))
            except OSError:
                pass
        self.log_post(f"admin: user-invite — the one-time password of @{rec.get('login')} was not changed in "
                      f"{ttl / 3600:g} h and is burned — replaced by one nobody has; the account stays, an operator gives the "
                      f"person a new start (request `{rec.get('request')}`)")
        return True

    def execute_rollback(self, plan):
        of, d = plan["of"], plan["data"]
        self.action = "rollback:" + of
        if of == "sidebar-category":
            tid, done = d["team"], 0
            for c in d["cats"]:
                base = f"/users/{c['uid']}/teams/{tid}/channels/categories"
                cur = self._cat(self.api("GET", base) or {}, cid=c["cat"])
                if cur:
                    rest = [i for i in cur.get("channel_ids") or [] if i not in c["added"]]
                    if c["created"] and not rest:
                        self.api("DELETE", f"{base}/{c['cat']}")
                    else:
                        self.api("PUT", f"{base}/{c['cat']}", dict(cur, channel_ids=rest))
                cur = self._cat(self.api("GET", base) or {}, cid=c["cat"])
                if not cur or not any(i in (cur.get("channel_ids") or []) for i in c["added"]):
                    done += 1
            return done, len(d["cats"])
        if of == "channel-member-add":
            self.api("DELETE", f"/channels/{d['channel']}/members/{d['user']}")
            return (1 if self.gone("GET", f"/channels/{d['channel']}/members/{d['user']}") else 0), 1
        if of == "channel-member-remove":
            self.api("POST", f"/channels/{d['channel']}/members", {"user_id": d["user"]})
            return (0 if self.gone("GET", f"/channels/{d['channel']}/members/{d['user']}") else 1), 1
        if of == "bot-create" and d.get("user"):     # the account was made, the conversion was not
            self.api("DELETE", f"/users/{d['user']}")
            return (1 if self.gone("GET", f"/users/{d['user']}") else 0), 1
        if of == "bot-create":
            self.api("POST", f"/bots/{d['bot']}/disable")
            return 1, 1
        raise Refused(f"no rollback for {of}")

    @staticmethod
    def reverse_of(action, target, data=None) -> str:
        """The request that undoes a bot action (admin spec, "Undo by the reverse action"); "" when unknown. A prefix
        rename into a prefix under which the owner already had bots is undone pair by pair (``data["per_pair"]``):
        the reverse `--all` would move those bots too."""
        t = target if isinstance(target, dict) else {}
        d = data if isinstance(data, dict) else {}
        if action == "bot-rename" and t.get("username") and t.get("new_username"):
            return f"`/bot rename {t['new_username']} {t['username']}`"
        if action == "bot-prefix-rename" and d.get("per_pair") and d.get("pairs"):
            return ", ".join(f"`/bot rename {x['new']} {x['old']}`" for x in d["pairs"])
        if action == "bot-prefix-rename" and t.get("prefix") and t.get("new_prefix"):
            return f"`/bot rename --all {t['new_prefix']} {t['prefix']}`"
        if action in ("bot-delete", "bot-enable") and t.get("username"):
            return f"`{'bot-enable' if action == 'bot-delete' else 'bot-delete'}` of @{t['username']}"
        return ""

    def outcome_notes(self, action, plan, target) -> str:
        """What the result post of a bot action adds: the reverse request, and the owner's own steps after it."""
        d = plan.get("data") or {}
        rev = self.reverse_of(action, target, d)
        if action == "bot-delete":
            return (f" · undo: {rev} — it comes back without its tokens, the owner takes a new one with "
                    f"`/bot-token {target.get('username')}`")
        if action == "bot-enable":
            return f" · the owner takes a new token with `/bot-token {target.get('username')}` · undo: {rev}"
        out = f" · undo: {rev}, pressed by a confirmer like this one"
        if d.get("local"):
            out += f" · the owner's local state: `{d['local']}`"
        elif action == "bot-rename":
            out += f" · the owner's local state: {HAND_STEP}"
        if d.get("drop"):
            out += (" · the bridge must be restarted to learn the new login, and `BOT_SERVICE`, if it names the login, "
                    "is changed by hand")
        return out

    # the post, the command, the press
    def post_text(self, action, plan, fp, req, caller, rollback) -> str:
        first, *rest = plan["lines"]
        if action in IRREVERSIBLE:
            tail = "**irreversible**: what is deleted does not come back; the only trace is the copy in the admin journal"
        elif action == "user-invite":
            tail = "**no rollback exists**: the account stays until an operator removes it"
        elif action in REVERSED:
            rev = self.reverse_of(action, (req or {}).get("target"), plan.get("data"))
            tail = f"no rollback: undone by the reverse request{(' ' + rev) if rev else ''}, pressed by a confirmer like this one"
        elif rollback:
            tail = "this is a rollback: there is no rollback of it"
        else:
            tail = "rollback — `/agent admin rollback <id of this post>` by the asking bot, 24 h"
        who = ", ".join("@" + self._uname(i, {}) for i in self.confirmers()) or "nobody (EDGE_ADMIN_CONFIRMERS is empty)"
        return "\n".join([f"🛠 **admin · {action}:** {first}", *rest, tail, f"Fingerprint: `{fp[:16]}`",
                          f"Asks: {code(req.get('origin'), 40)} · bot @{caller} · why: {code(req.get('why'))}",
                          f"Can press: {who}; 15 minutes."])

    def buttons(self, ctx: dict) -> list:
        url = self.edge.action_url[:-len("/action")] + BUTTON_PATH
        acts = []
        for aid, name, ans in (("adminyes", "✅ do it", "yes"), ("adminno", "❌ no", "no")):
            c = dict(ctx, answer=ans)
            c["sig"] = self.sig(c)
            acts.append({"id": aid, "name": name, "integration": {"url": url, "context": c}})
        return [{"actions": acts}]

    def command(self, form: Dict[str, str], args: List[str]) -> str:
        """The old ``/admin``: it reads nothing and does nothing — it names the new way (admin spec)."""
        return OLD_COMMAND

    # ── `/agent admin`: a role's own bot asks ─────────────────────────────────────────────────────────────────────
    def agent(self, call) -> str:
        """``/agent admin <request post id>`` | ``claim <request card id>`` | ``rollback <result post id>``."""
        self._begin()                           # this Admin is shared: nothing of an earlier operation is carried over
        args = list(call.args or [])
        if not args or args[0] == "help":
            return AGENT_HELP
        if args[0] == "claim":
            return self.claim(call, args)
        self.asked = {}                         # what the refusal's journal line can name: the action, the origin
        try:
            self.secret()
            self.log_channel()
            if args[0] == "rollback":
                return self._agent_rollback(call, args[1] if len(args) > 1 else "")
            return self._agent_request(call, args[0])
        except Refused as e:
            self.journal(**{"action": None, **self.asked}, requester=call.user_id, result="refused",
                         why=e.detail or str(e))
            return f"{REFUSED_AS}{self._cl(str(e))}"

    def _asker(self, call) -> str:
        """The origin of a bot's request: the login of the person who owns the calling bot, read from the server."""
        if not (call.caller or {}).get("is_bot"):
            raise Refused("an admin request is asked by a bot — a person orders a bot in the chat with `/bot add`")
        self.action = None
        try:
            owner = (self.api("GET", f"/bots/{call.user_id}") or {}).get("owner_id") or ""
            person = self.api("GET", f"/users/{owner}") if ID.fullmatch(owner) and owner != call.user_id else {}
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404):
                raise
            person = {}
        if not person.get("id") or person.get("is_bot") or not NAME.fullmatch(str(person.get("username") or "")):
            raise Refused("a request comes from a person's bot — this bot belongs to no person")
        self.asked["origin"] = person["username"]
        return person["username"]

    def _edge_dm(self, channel_id: str, uid: str) -> bool:
        """The channel is the direct message of ``uid`` with the edge account."""
        self.action = None
        try:
            if (self.api("GET", f"/channels/{channel_id}") or {}).get("type") != "D":
                return False
            for who in (uid, self.edge.me()):
                self.api("GET", f"/channels/{channel_id}/members/{who}")
        except urllib.error.HTTPError as e:
            if e.code in (403, 404):
                return False
            raise
        return True

    def _place(self, place, uid: str) -> dict:
        """``place`` of a request: a channel the caller is a member of and, when given, a thread of that channel."""
        cid = place.get("channel_id") if isinstance(place, dict) else None
        if not isinstance(cid, str) or not ID.fullmatch(cid):
            raise Refused("the request names no place — {channel_id, root_id?} of the role's channel and thread")
        self.action = None
        try:
            self.api("GET", f"/channels/{cid}/members/{uid}")
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404):
                raise
            raise Refused("the caller is not a member of the request's place")
        root = place.get("root_id") or ""
        if not root:
            return {"channel_id": cid}
        if not isinstance(root, str) or not ID.fullmatch(root):
            raise Refused("the place's root_id is a post id")
        try:
            rp = self.api("GET", f"/posts/{root}")
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404):
                raise
            raise Refused("the place's thread is not found")
        if rp.get("channel_id") != cid or rp.get("delete_at"):
            raise Refused("the place's thread is not in the place's channel")
        return {"channel_id": cid, "root_id": rp.get("root_id") or rp["id"]}

    def _agent_request(self, call, rid: str) -> str:
        """The checks of a card request, the place, the origin from the server; then the dry run, the request and its
        card in the log channel, and the status line in the place."""
        from aimost import edgecards
        if not ID.fullmatch(rid or ""):
            raise Refused("a request post id is needed")
        if not (call.caller or {}).get("is_bot"):
            raise Refused("an admin request is asked by a bot — a person orders a bot in the chat with `/bot add`")
        self.action = None
        try:
            post = self.api("GET", f"/posts/{rid}")
        except urllib.error.HTTPError as e:
            if e.code not in (403, 404):
                raise
            raise Refused("the request post is not found")
        if post.get("user_id") != call.user_id:
            raise Refused("the request was written by another account than the caller")
        if not call.channel_id or post.get("channel_id") != call.channel_id:
            raise Refused("the request is not in the channel of the call")
        if not self._edge_dm(call.channel_id, call.user_id):
            raise Refused("a request is written into the caller's direct message with the edge account — where people "
                          "read, it would notify them of a post deleted a second later")
        if post.get("delete_at"):
            raise Refused("the request is deleted")
        if int(self.clock() * 1000) - int(post.get("create_at") or 0) > REQUEST_MAX_AGE_MS:
            raise Refused("the request is older than 60 seconds")
        body = (post.get("props") or {}).get(REQ)
        foreign = mismatch(post.get("props"), "admin")    # the key under another prefix only
        if foreign:
            raise Refused(foreign)                # before serve_once: not marked served
        if not isinstance(body, dict):
            raise Refused("the post is not an admin request")
        if isinstance(body.get("action"), str):
            self.asked["action"] = body["action"][:40]
        place = self._place(body.get("place"), call.user_id)
        try:
            edgecards.serve_once(self.edge, rid)
        except edgecards.Refused as e:
            raise Refused(str(e))
        origin = self._asker(call)
        req = {"action": body.get("action"), "target": body.get("target"), "why": body.get("why"), "origin": origin}
        action, target = validate(req, self.origins())
        if action == "user-invite":
            raise Refused(INVITE_ONLY)
        plan = self.plan(action, target, origin)
        name = (call.caller or {}).get("username") or call.user_name or "?"
        req = dict(req, why=str(req["why"]).strip())
        self.action = None
        logged = self.api("POST", "/posts", {
            "channel_id": self.log_channel(), "props": {REQ: dict(req, via="agent", requester=call.user_id, place=place)},
            "message": f"🛠 admin request: **{action}** — {code(req['why'])} (asks {code(origin, 40)}, bot @{name})"})
        self._ask(logged, False, name, plan)
        card, until = self.last_card
        line = self._status_post(logged["id"], action, place, card, until)
        return f"{DRY_RUN_READY}, request card {card} waits for a press; status line {line or 'not posted'}."

    def _agent_rollback(self, call, rid: str) -> str:
        """A rollback of a result, asked by the bot of the person who asked for the action (or of the edge owner)."""
        self.asked["action"] = "rollback"
        origin = self._asker(call)
        if not ID.fullmatch(rid or ""):
            raise Refused("a post id is needed")
        self.action = None
        post = self.api("GET", f"/posts/{rid}")
        res = (post.get("props") or {}).get(RESULT)
        if post.get("user_id") != self.edge.me() or post.get("channel_id") != self.log_channel() \
                or not isinstance(res, dict):
            raise Refused("this is not an admin result post")
        if res.get("result") not in ("done", "partial", "error"):
            raise Refused("nothing to roll back: the action was not executed")
        if origin not in (str((res.get("request") or {}).get("origin") or ""), self.edge.owner_login):
            raise Refused("a rollback is asked by the bot of the person who asked for the action")
        return self._ask(post, True, (call.caller or {}).get("username") or "?")

    def _link(self, card: str) -> str:
        """The request card's link a person opens: ``<SiteURL>/<team>/pl/<id>``; the bare id when they are unknown."""
        try:
            site = (self.edge.api("GET", "/config/client?format=old") or {}).get("SiteURL") or ""
        except Exception:
            site = ""
        if not site:
            try:
                site = ((self.edge.api("GET", "/config") or {}).get("ServiceSettings") or {}).get("SiteURL") or ""
            except Exception:
                site = ""
        try:
            tid = (self.edge.api("GET", f"/channels/{self.log_channel()}") or {}).get("team_id") or ""
            team = (self.edge.api("GET", f"/teams/{tid}") or {}).get("name") or ""
        except Exception:
            team = ""
        return f"{site.rstrip('/')}/{team}/pl/{card}" if site and team else f"request card {card}"

    def _status_file(self, request_id: str) -> str:
        return os.path.join(self.state, "status", request_id + ".json")

    def _status_post(self, request_id: str, action: str, place: dict, card: str, until: int) -> Optional[str]:
        """One line of the edge in the request's place; recorded by the request post id for the edit at the end."""
        link = self._link(card)
        # the edge's clock is often a container's UTC: the reader's own zone is unknown, so the term is said both ways
        mins = max(1, round((until / 1000 - time.time()) / 60))
        hhmm = time.strftime("%H:%M", time.gmtime(until / 1000))
        self.action = None
        try:
            p = self.api("POST", "/posts", {"channel_id": place["channel_id"], "root_id": place.get("root_id") or "",
                                            "message": f"🛠 {action} — waiting for ✅ for {mins} min (until {hhmm} UTC): {link}",
                                            "props": {STATUS: {"card": card, "result": "waiting", "until": until}}})
            os.makedirs(os.path.dirname(self._status_file(request_id)), exist_ok=True)
            with open(self._status_file(request_id), "w", encoding="utf-8") as f:
                json.dump({"post": p["id"], "action": action, "card": card, "link": link, "until": until}, f)
            return p["id"]
        except Exception as e:
            self.edge.log(f"admin: the status line of {request_id} not posted ({type(e).__name__})")
            self.journal(action=action, target=request_id, result="status: error", why=type(e).__name__)
            return None

    def status_end(self, request_id: str, result: str, done: int = 0, total: int = 0) -> None:
        """Edit the status line of a request to its outcome: done, partial N of M, declined, error, expired."""
        try:
            with open(self._status_file(request_id), encoding="utf-8") as f:
                st = json.load(f)
        except (OSError, ValueError):
            return                                  # a request the edge formed itself, or one from before: no line
        words = (f"done {done} of {total}" if result == "done" else f"partial {done} of {total}"
                 if result == "partial" else STATUS_WORDS.get(result, result))
        self.action = None
        try:
            line = self.api("GET", f"/posts/{st['post']}")
            props = dict(line.get("props") or {})
            props[STATUS] = dict(props.get(STATUS) or {}, result=result)
            self.api("PUT", f"/posts/{st['post']}/patch",
                     {"message": f"🛠 {st.get('action')} — {words}: {st.get('link')}", "props": props})
        except Exception as e:
            self.edge.log(f"admin: the status line of {request_id} not edited ({type(e).__name__})")
            return
        # the outcome's time: the sweep deletes the line EDGE_STATUS_TTL_H after it (admin spec)
        until = props[STATUS].get("until")
        self._status_save(request_id, dict(st, ended=int(self.clock() * 1000),
                                           **({"until": until} if type(until) is int else {})))

    def _status_save(self, request_id: str, rec: dict) -> None:
        try:
            tmp = self._status_file(request_id) + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(rec, f)
            os.replace(tmp, self._status_file(request_id))
        except OSError as e:
            self.edge.log(f"admin: the status record of {request_id} not written ({type(e).__name__})")

    def _status_drop(self, request_id: str) -> None:
        try:
            os.remove(self._status_file(request_id))
        except OSError:
            pass

    def expire_status(self) -> int:
        """Delete the edge's own status lines ``EDGE_STATUS_TTL_H`` hours after their outcome (``ended``; for a line
        still waiting, the end of its window). Only the lines recorded in ``status/``, never a channel listed; each post
        is read first and must be the edge's status line of the record's request card. A failed delete keeps the record
        for the next pass; one log line per pass. → the number deleted."""
        ttl_h = self.setting("EDGE_STATUS_TTL_H", STATUS_TTL_H)
        if ttl_h <= 0:
            return 0
        try:
            names = sorted(os.listdir(os.path.join(self.state, "status")))
        except OSError:
            return 0
        now, ttl, me = int(self.clock() * 1000), int(ttl_h * 3_600_000), None
        gone, failed, first = 0, 0, None
        for name in names:
            rid = name[:-5]
            if not name.endswith(".json") or not ID.fullmatch(rid):
                continue
            try:
                with open(self._status_file(rid), encoding="utf-8") as f:
                    rec = json.load(f)
            except (OSError, ValueError):
                continue
            pid = str((rec or {}).get("post") or "") if isinstance(rec, dict) else ""
            if not ID.fullmatch(pid):
                self._status_drop(rid)
                continue
            self.action = None
            try:
                at, post = rec.get("ended") if type(rec.get("ended")) is int else rec.get("until"), None
                if type(at) is not int:                  # a record of an older release: the post says it, once
                    post = self._status_read(pid)
                    if post is None:
                        self._status_drop(rid)
                        continue
                    st = (post.get("props") or {}).get(STATUS) or {}
                    if st.get("result") != "waiting":
                        at = int(post.get("edit_at") or post.get("create_at") or 0)
                        rec = dict(rec, ended=at)
                    else:
                        at = st.get("until") if type(st.get("until")) is int else 0
                        rec = dict(rec, until=at)
                    self._status_save(rid, rec)
                if now < at + ttl:
                    continue
                post = post or self._status_read(pid)
                me = me or self.edge.me()
                st = ((post or {}).get("props") or {}).get(STATUS)
                if (post is None or post.get("delete_at") or post.get("user_id") != me or not isinstance(st, dict)
                        or st.get("card") != rec.get("card")):
                    self._status_drop(rid)               # not the edge's line of this request: never deleted
                    continue
                self.action = "status-expire"
                try:
                    self.api("DELETE", f"/posts/{pid}")
                except urllib.error.HTTPError as e:
                    if e.code != 404:
                        raise
                self._status_drop(rid)
                gone += 1
            except Exception as e:
                failed += 1
                first = first or (self.api_error(e) if isinstance(e, urllib.error.HTTPError) else type(e).__name__)
            finally:
                self.action = None
        if failed:
            self._log(f"admin: sweep: status lines: {failed} not deleted, kept for the next pass — first error: {first}")
        return gone

    def _status_read(self, pid: str) -> Optional[dict]:
        """The status line's post, or None when the server says it is gone."""
        try:
            return self.api("GET", f"/posts/{pid}")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise

    def command_request(self, req: dict, by: str, notify: Optional[str] = None) -> Tuple[str, str]:
        """A request the edge forms itself from a slash command (``/bot add``): the asker is the person the callback
        carried — never a field sent by a client. The card goes into the log channel posted by the edge's own bot,
        and every later check (origins, plan, fingerprint, confirmers, window) is the same as for a relayed request.
        A rename (``/bot rename``) is dry-run before any post, and its result is told to ``notify`` — the caller's user
        id — in their direct message with the edge account (``announce_rename``); ``last_plan`` keeps the dry run for
        the command's answer. → (request post id, the dry run's answer text)."""
        self.secret()
        self._begin()
        self.last_plan = None
        who = {}
        plan = None
        stage = {}
        what = {}
        try:
            action, target = validate(req, self.origins())
            if action in RENAMES:
                what = {"what": self._what(action, target)}
                # the dry run comes before any post: a refused rename leaves only a journal line and the answer
                plan = self.plan(action, target, req["origin"])
            if action == "user-invite":
                self.addrs.add(target["email"])
                who = {"address": mask_address(target["email"]), "digest": address_digest(target["email"])}
                self._check_open(req["origin"])
                self._check_daily()
                self._check_refused(req["origin"])
                # the dry run comes before any post: a request the server's state refuses leaves no post and no full address
                # in the log channel, only a journal line — and that line counts against the asker (``_check_refused``)
                stage = {"stage": DRY_STAGE}
                plan = self.plan(action, target, req["origin"])
                stage = {}
        except Refused as e:
            raw = (req.get("target") or {}).get("email") if isinstance(req.get("target"), dict) else None
            if req.get("action") == "user-invite" and isinstance(raw, str) and "@" in raw and not who:
                who = {"address": mask_address(raw), "digest": address_digest(raw)}
                self.addrs.add(raw)
            if req.get("action") in RENAMES and not what and isinstance(req.get("target"), dict):
                what = {"what": self._what(req["action"], req["target"])}
            self.journal(action=req.get("action"), origin=req.get("origin"), requester=by, result="refused",
                         why=e.detail or str(e), **({"shown": self._cl(str(e))} if stage else {}), **stage, **who, **what)
            if stage:
                raise Refused(self._cl(str(e)), detail=e.detail)
            raise
        self.action = None
        post = self.api("POST", "/posts", {"channel_id": self.log_channel(), "props": {REQ: dict(req, via="command")},
                                           "message": f"🛠 admin request: **{action}** — {code(req.get('why'))} "
                                                      f"(asks {code(req.get('origin'))}, ordered in the chat)"})
        pid = post.get("id") or ""
        self.journal(action=action, target=pid, origin=req.get("origin"), requester=by, result="ordered",
                     bot=target.get("username"), **({"token": target["token"]} if action == "bot-prefix-claim" else {}),
                     **({"login": target["login"], **who} if action == "user-invite" else {}), **what)
        try:
            out = self._ask(post, False, self._uname(self.edge.me(), {}), plan)
            self.last_plan = plan
            if notify and action in RENAMES:
                self._rename_note(pid, notify, action, target, plan)
            return pid, out
        except Refused as e:
            self.journal(action=req.get("action"), target=pid, origin=req.get("origin"), result="refused",
                         why=e.detail or str(e), **({"shown": str(e), **who} if e.detail or who else {}))
            return pid, f"admin: refused — {self._cl(str(e))}"

    @staticmethod
    def _what(action: str, target: dict) -> str:
        """A rename in a few words, for the person's status: ``@old → @new`` or ``ep- → pn-``."""
        if action == "bot-prefix-rename":
            return f"`{target.get('prefix')}-` → `{target.get('new_prefix')}-`"
        return f"@{target.get('username')} → @{target.get('new_username')}"

    def _rename_file(self, request_id: str) -> str:
        return os.path.join(self.state, "renames", request_id + ".json")

    def _rename_note(self, request_id: str, uid: str, action: str, target: dict, plan: dict) -> None:
        """Who learns the result of a rename asked from the chat, and what it was: kept until it is told once."""
        d = plan.get("data") or {}
        pairs = ([[x["old"], x["new"]] for x in d.get("pairs") or []] if action == "bot-prefix-rename"
                 else [[d.get("old"), d.get("new")]])
        try:
            os.makedirs(os.path.dirname(self._rename_file(request_id)), exist_ok=True)
            with open(self._rename_file(request_id), "w", encoding="utf-8") as f:
                json.dump({"user": uid, "action": action, "target": target, "pairs": pairs, "local": d.get("local"),
                           "drop": bool(d.get("drop")), "until": self.last_card[1],
                           "reverse": self.reverse_of(action, target, d)}, f)
        except OSError as e:
            self.edge.log(f"admin: the rename note of {request_id} not written ({type(e).__name__})")

    def announce_rename(self, request_id: str, result: str, done: int = 0, total: int = 0, by: str = "",
                        pairs: Optional[List[dict]] = None) -> None:
        """The result of a rename asked with ``/bot rename`` — done, partial, error, declined or expired — as one post of
        the edge account in its direct message with the person: the pairs, the way back and the local command. The
        note is taken first, so a result is told once; a failed post is a log and journal line."""
        f = self._rename_file(request_id)
        try:
            with open(f, encoding="utf-8") as fh:
                rec = json.load(fh)
            os.unlink(f)
        except (OSError, ValueError):
            return
        if pairs:                                   # a prefix rename tells which pairs moved
            moved = [f"@{p['old']} → @{p['new']}" + ("" if p.get("done") else " (not moved)") for p in pairs]
        else:
            moved = [f"@{a} → @{b}" for a, b in rec.get("pairs") or []]
        what = ", ".join(moved)
        rev = rec.get("reverse") or self.reverse_of(rec.get("action"), rec.get("target"))
        if result == "declined":
            text = f"Your bot rename was declined by @{by}: {what} — nothing changed."
        elif result == "refused":
            text = f"Your bot rename was refused at the press: {by} — {what}, nothing changed. Ask again with `/bot rename`."
        elif result == "expired":
            text = (f"Your bot rename expired — no confirmer pressed within {TTL_S // 60} minutes: {what} — nothing "
                    "changed. Ask again with `/bot rename`.")
        else:
            head = {"done": f"done {done} of {total}", "partial": f"partial — done {done} of {total}"}.get(
                result, "failed midway — see `/bot rename status`; the admins have the details")
            text = f"Your bot rename — {head}: {what}."
            if done or result != "error":
                text += (f"\nIf a machine of yours runs a bridge, move its local state there: `{rec.get('local')}`"
                         if rec.get("local") else f"\nIf a machine of yours runs a bridge: {HAND_STEP}.")
                if rec.get("drop"):
                    text += ("\nThen restart the bridge to learn the new login; `BOT_SERVICE`, if it names the login, is "
                             "changed by hand.")
                text += f"\nThe way back: {rev} — a confirmer presses it like this one." if rev else ""
        try:
            dm = self.edge.api("POST", "/channels/direct", [rec["user"], self.edge.me()])["id"]
            self.edge.api("POST", "/posts", {"channel_id": dm, "message": text})
            self.edge.log(f"admin: rename result DM sent for {request_id} ({result})")
        except Exception as e:
            self.edge.log(f"admin: rename result DM for {request_id}: {type(e).__name__}")
            self.journal(action=rec.get("action"), target=request_id, result="dm: error", why=type(e).__name__)

    def expire_renames(self) -> int:
        """The renames asked from the chat whose card nobody pressed in its window: the person is told once."""
        n = 0
        try:
            names = sorted(os.listdir(os.path.join(self.state, "renames")))
        except OSError:
            return 0
        for name in names:
            if not re.fullmatch(r"[a-z0-9]{26}\.json", name):
                continue
            try:
                with open(os.path.join(self.state, "renames", name), encoding="utf-8") as fh:
                    until = int(json.load(fh).get("until") or 0)
            except (OSError, ValueError, TypeError):
                continue
            # a grace minute: a press at the very end of the window has finished by then
            if until and self.clock() * 1000 > until + 60_000:
                self.status_end(name[:-5], "expired")
                self.announce_rename(name[:-5], "expired")
                n += 1
        return n

    def _ask(self, post: dict, rollback: bool, caller_name: str, plan: Optional[dict] = None) -> str:
        """The dry run and the confirmation post for a request post that already lies in the log channel; ``plan`` is
        a dry run already made for the request (the command made it before posting)."""
        if rollback:
            res = (post.get("props") or {}).get(RESULT) or {}
            plan = self.rollback_plan(res)
            action, req, target = "rollback:" + str(res.get("action")), res.get("request") or {}, {"result_post": post["id"]}
        else:
            req = (post.get("props") or {}).get(REQ)
            action, target = validate(req, self.origins())
            if action == "user-invite":
                self.edge_formed(post)
            plan = plan or self.plan(action, target, req["origin"])
        fp = self.fp(action, target, plan["resolved"])
        ctx = {"kind": "admin", "post": post["id"], "rb": rollback, "fp": fp, "at": int(time.time()),
               "nonce": secrets.token_hex(8)}
        msg = self.post_text(action, plan, fp, req, caller_name, rollback)
        self.action = None
        p = self.api("POST", "/posts", {"channel_id": self.log_channel(), "root_id": post.get("root_id") or post["id"],
                                        "message": msg, "props": {"attachments": self.buttons(ctx),
                                                                  CONFIRM: {"post": post["id"], "action": action,
                                                                            "fp": fp, "nonce": ctx["nonce"]}}})
        self.journal(action=action, target=post["id"], requester=caller_name, origin=req.get("origin"), dry=True,
                     fingerprint=fp, result="asked", confirm_post=p.get("id"),
                     **({"token": target["token"]} if action == "bot-prefix-claim" else {}),
                     **({"what": self._what(action, target)} if action in RENAMES else {}))
        self.last_card = (p.get("id") or "", (ctx["at"] + TTL_S) * 1000)
        return f"{DRY_RUN_READY}, request card {p.get('id')} waits for a press."

    def edge_formed(self, post: dict) -> None:
        """A person is created only from a request the edge itself wrote from a slash command: the post is the edge's
        own, in the log channel, and carries the mark a command sets — a session, a bot or a client cannot be that."""
        self.action = None
        if (post.get("user_id") != self.api("GET", "/users/me")["id"] or post.get("channel_id") != self.log_channel()
                or ((post.get("props") or {}).get(REQ) or {}).get("via") != "command"):
            raise Refused(INVITE_ONLY)

    def announce_owner(self, plan: dict, target: dict) -> None:
        """A bot ordered with `/bot add` is announced to its owner by the edge itself: the person has no session and
        no bot, so no session can relay this. The DM carries no secret — the key is taken with `/bot-token`. A failed
        DM is a log and journal line, it does not undo the creation."""
        name = target.get("username") or "?"
        try:
            dm = self.edge.api("POST", "/channels/direct", [plan["data"]["owner"], self.edge.me()])["id"]
            self.edge.api("POST", "/posts", {"channel_id": dm, "message": (
                f"Bot @{name} is created — you are its owner.\n"
                f"Take its key: `/bot-token {name}` — only you see it, copy it at once.\n"
                f"To use the bot, add it to a channel yourself (channel members, or `/invite @{name}` there): "
                f"the bot joined no channel on its own.")})
            self.edge.log(f"admin: owner DM sent for @{name}")
        except Exception as e:
            self.edge.log(f"admin: owner DM for @{name}: {type(e).__name__}")
            self.journal(action="bot-create", target=getattr(self, "request", None), origin=target.get("owner"),
                         result="dm: error", why=type(e).__name__)

    def announce_claim(self, plan: dict, target: dict) -> None:
        """A confirmed bot prefix claim is told to the claimant by the edge's own code — the person has no session to
        relay it. A failed DM is a log line, it does not undo the claim."""
        tok = target.get("token") or "?"
        try:
            dm = self.edge.api("POST", "/channels/direct", [plan["data"]["claimant"], self.edge.me()])["id"]
            self.edge.api("POST", "/posts", {"channel_id": dm, "message": (
                f"Bot prefix `{tok}` is yours — held while you own a live bot named `@{tok}-…`.\n"
                f"From now on `/bot add <role>` names your new bots `@{tok}-<role>`; "
                f"live bots keep their names (renaming a bot is impossible by design).")})
            self.edge.log(f"admin: claim DM sent for `{tok}`")
        except Exception as e:
            self.edge.log(f"admin: claim DM for `{tok}`: {type(e).__name__}")
            self.journal(action="bot-prefix-claim", target=getattr(self, "request", None), token=tok,
                         origin=target.get("claimant"), result="dm: error", why=type(e).__name__)

    def expire_confirm(self, body) -> None:
        """A press after the window leaves a mark in the thread: the buttons come off, the post says the deadline passed."""
        pid = body.get("post_id") or ""
        if not ID.fullmatch(pid):
            return
        try:
            own = self.api("GET", f"/posts/{pid}")
            if own.get("user_id") == self.api("GET", "/users/me")["id"] and (own.get("props") or {}).get(CONFIRM):
                self.api("PUT", f"/posts/{pid}/patch",
                         {"message": (own.get("message") or "") + "\n\n⌛ the deadline has passed — the buttons are off, "
                                                 "ask again",
                          "props": {k: v for k, v in (own.get("props") or {}).items() if k != "attachments"}})
        except Exception as e:
            self.edge.log(f"admin: expiry mark: {type(e).__name__}")

    def own_confirm(self, body, ctx) -> dict:
        """A press counts only on the edge's confirmation post whose fingerprint and nonce equal the button's."""
        pid = body.get("post_id") or ""
        if not ID.fullmatch(pid):
            raise Refused("the button is not on a confirmation post")
        self.action = None
        own = self.api("GET", f"/posts/{pid}")
        conf = (own.get("props") or {}).get(CONFIRM) or {}
        if (own.get("user_id") != self.api("GET", "/users/me")["id"] or own.get("channel_id") != self.log_channel()
                or conf.get("post") != ctx.get("post") or not hmac.compare_digest(str(conf.get("fp")), str(ctx.get("fp")))
                or not hmac.compare_digest(str(conf.get("nonce")), str(ctx.get("nonce")))):
            raise Refused("the button is not on its own confirmation post")
        return own

    def spend(self, nonce: str) -> None:
        """The button's nonce is used up; a second press of it is refused. Atomic: two presses race on the file."""
        os.makedirs(os.path.join(self.state, "used"), exist_ok=True)
        try:
            os.close(os.open(os.path.join(self.state, "used", nonce), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        except FileExistsError:
            raise Refused("already pressed")

    def card_plan(self, ctx: dict, user: str):
        """The card's request, action and plan, read-only; NotOwner when ``user`` may not press it (the asker of
        ``user-invite``, the asker of a bot action on another person's bot). → (the request post, the request, the
        action, its target, the plan)."""
        post = self.api("GET", f"/posts/{ctx['post']}")
        if ctx.get("rb"):
            res = (post.get("props") or {}).get(RESULT) or {}
            plan = self.rollback_plan(res)
            action, req, target = "rollback:" + str(res.get("action")), res.get("request") or {}, {"result_post": ctx["post"]}
        else:
            req = (post.get("props") or {}).get(REQ)
            action, target = validate(req, self.origins())
            if action == "user-invite":
                self.edge_formed(post)
            plan = self.plan(action, target, req["origin"])
            if action == "user-invite" and plan["data"]["asker"] == user and req["origin"] != self.edge.owner_login:
                raise NotOwner("the asker does not approve their own request — another confirmer presses it "
                               "(only the edge owner may press their own)")
            if action == "user-invite":
                self._check_daily()        # the card stays alive: a refusal before the nonce is spent
            if action in REVERSED and plan["data"]["owner"] != user and self._user(req["origin"])["id"] == user:
                # a person named for a bot action may ask for another person's bot (the edge owner's), never approve it
                raise NotOwner("the asker does not approve a request for another person's bot — another confirmer "
                               "presses it")
        return post, req, action, target, plan

    def press(self, body: dict) -> dict:
        ctx = body.get("context") or {}
        self._begin()
        if ctx.get("kind") == "purge":          # `/post purge`: its own card, pressed by the one who asked
            from . import postpurge
            return postpurge.press(self, body)
        spent = False                       # the card is over: a refusal after this point ends the request
        try:
            if ctx.get("kind") != "admin" or not hmac.compare_digest(str(ctx.get("sig") or "").encode(),
                                                                     self.sig(ctx).encode()):
                raise Refused("the button signature does not match")
            user = body.get("user_id", "")
            if user not in self.confirmers():
                raise Refused("only a confirmer presses this — the press does not count")
            if time.time() - float(ctx.get("at") or 0) > TTL_S:
                self.expire_confirm(body)
                if not ctx.get("rb"):
                    self.status_end(str(ctx.get("post") or ""), "expired")
                    if ID.fullmatch(str(ctx.get("post") or "")):
                        self.announce_rename(ctx["post"], "expired")
                raise Refused("15 minutes passed — ask again")
            if not re.fullmatch(r"[0-9a-f]{16}", str(ctx.get("nonce"))):
                raise Refused("the button signature does not match")
            own = self.own_confirm(body, ctx)
            if os.path.exists(os.path.join(self.state, "used", ctx["nonce"])):
                raise Refused("already pressed")
            if ctx.get("answer") != "yes":
                self.spend(ctx["nonce"])
                by = self._uname(user, {})
                self.journal(action=None, target=ctx.get("post"), confirmed_by=by, fingerprint=ctx.get("fp"),
                             result="declined")
                if not ctx.get("rb"):
                    self.status_end(ctx["post"], "declined")
                    self.announce_rename(ctx["post"], "declined", by=by)
                return {"update": {"message": (own.get("message") or "") + f"\n\n❌ declined by @{by}",
                                   "props": {"attachments": []}}}
            # the checks of who may press come before the nonce is spent: a press that does not count (the asker of an
            # invitation) leaves the card alive for the press that does; a changed fingerprint kills the card, as before
            post, req, action, target, plan = self.card_plan(ctx, user)
            res = (post.get("props") or {}).get(RESULT) or {}
            self.no_hold = (req or {}).get("via") == "command" and not ctx.get("rb")
            self.spend(ctx["nonce"])
            spent = True
            by = self._uname(user, {})
            fp = self.fp(action, target, plan["resolved"])
            if not hmac.compare_digest(fp, str(ctx.get("fp"))):
                raise Refused("the fingerprint does not match — the targets changed, none is touched")
            self.request, self.held, self.held_note = ctx["post"], None, None
            self.created = self.fresh_password = None
            try:
                bk = self.backup_write(action, req, plan)
            except OSError as e:
                raise Refused(f"the copy was not written ({type(e).__name__}) — nothing done")
            if not self.journal(action=action, target=ctx.get("post"), origin=req.get("origin"), fingerprint=fp,
                                confirmed_by=by, backup=bk, result="started",
                                **({"token": target["token"]} if action == "bot-prefix-claim" else {})):
                raise Refused("the journal was not written — nothing done")
            if ctx.get("rb"):             # "rolled back" — after the journal: without the journal it does not burn
                try:
                    os.close(os.open(os.path.join(self.state, "used", "rb-" + res["backup"]),
                                     os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                except FileExistsError:
                    raise Refused("already rolled back")
            undo, done, total, err = {}, 0, 0, None
            try:
                if ctx.get("rb"):
                    done, total = self.execute_rollback(plan)
                else:
                    plan["target"], plan["name"] = target, target.get("name")
                    done, total = self.execute(action, plan, undo)
            except Exception as e:        # a failure midway — the result, the journal and the rollback data still
                err = self._cl(f"{type(e).__name__}: {e}")[:200]
                self._log(f"admin: {action}: failure midway: {err}")
            finally:
                if undo:
                    try:
                        self.undo_write(bk, undo)
                    except OSError as e:
                        self.edge.log(f"admin: rollback data not written ({type(e).__name__})")
            made = self.created if action == "user-invite" else None
            handed, self.fresh_password = self.fresh_password, None      # the one place it goes on from: below
            result = "error" if err else ("done" if done == total else "partial")
            line = (f"❌ failure midway ({err}) — see the copy" if err else
                    f"✅ done {done} of {total}" if result == "done" else
                    f"⚠️ partial {done} of {total}" + (f" — first error: {self.first_error}" if self.first_error else ""))
            batch = {}
            if action == "bot-prefix-rename" and not ctx.get("rb"):
                batch = {"owner": plan["data"]["owner"], "prefix": plan["data"]["prefix"],
                         "new_prefix": plan["data"]["new_prefix"],
                         "pairs": self.batch or [dict(p, done=False) for p in plan["data"]["pairs"]]}
                off = [f"@{p['new']}" for p in batch["pairs"] if p.get("disabled")]
                if off:
                    line += " · disabled, stays disabled: " + ", ".join(off)
                if self.batch_failed:
                    line += f" · failed: @{self.batch_failed['old']} → @{self.batch_failed['new']}"
            if action in REVERSED and (result != "error" or done):
                line += self.outcome_notes(action, plan, target)
            if self.held:
                # the hold is written BEFORE the result is visible: a done request must always be claimable
                try:
                    os.makedirs(os.path.join(self.state, HELD), exist_ok=True)
                    d = os.open(os.path.join(self.state, HELD, ctx["post"] + ".json"),
                                os.O_CREAT | os.O_WRONLY | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0), 0o600)
                    with os.fdopen(d, "w", encoding="utf-8") as fh:
                        json.dump(self.held, fh, ensure_ascii=False)
                    self.journal(action=action, target=ctx["post"], origin=req.get("origin"), result="held",
                                 bot=self.held["bot"])
                    line += f" · {self.held_note}: `/agent admin claim {own['id']}`"
                except OSError as e:
                    try:                    # the bot exists; the orphan token is revoked, the person's way still works
                        old, self.action = self.action, "bot-claim"
                        try:
                            self.api("POST", "/users/tokens/revoke", {"token_id": self.held["token_id"]})
                        finally:
                            self.action = old
                    except Exception:
                        pass
                    self.journal(action=action, target=ctx["post"], result="held: error", why=type(e).__name__)
                    line += " · the token could not be held — the owner takes it with `/bot-token`"
                self.held = None
            elif self.held_note:            # hold() itself failed to issue: the bot stands, the person's way is open
                line += f" · {self.held_note}"
            delivery = None
            if handed and made:
                # held BEFORE the result is visible: a done request must always be claimable; the value is in the hold
                # and in the answer below, nowhere else
                kept = self._hold_write(ctx["post"], user, made["login"], handed)
                if kept:
                    self.journal(action="user-invite", target=ctx["post"], origin=req.get("origin"), result="held",
                                 login=made["login"])
                delivery = self._delivery(made["login"], handed, ctx["post"]) + (
                    "" if kept else "\nThe password could not be held: this is the only copy.")
                line += (f" · the one-time password went to @{by} only"
                         + (f" — missed it: `/user invite claim {ctx['post']}`" if kept else ""))
            line = self._cl(line)
            msg = (own.get("message") or "") + f"\n\n{line} · pressed by @{by} · copy {bk}"
            props = {"attachments": [], CONFIRM: (own.get("props") or {}).get(CONFIRM),
                     RESULT: {"action": action, "request": req, "result": result, "done": done, "total": total,
                              "backup": bk, "fp": fp, "at": int(time.time() * 1000),
                              "rollback_of": ctx["post"] if ctx.get("rb") else None}}
            self.journal(action=action, target=ctx.get("post"), origin=req.get("origin"), dry=False, fingerprint=fp,
                         confirmed_by=by, backup=bk, result=result, done=done, total=total, error=err,
                         rollback_of=ctx["post"] if ctx.get("rb") else None,
                         **({"token": target["token"]} if action == "bot-prefix-claim" else {}), **batch,
                         **({"user_id": made["user_id"], "login": made["login"], "role": target["role"],
                             "channels": target["channels"], "address": mask_address(target["email"]),
                             "digest": address_digest(target["email"])} if made else {}))
            self.log_post(f"admin: {action} — {line}, asked by {code(req.get('origin'), 40)}, pressed by @{by}, "
                          f"fingerprint `{fp[:16]}`")
            if action == "bot-create" and (req or {}).get("via") == "command" and result in ("done", "partial"):
                self.announce_owner(plan, target)
            if action == "bot-prefix-claim" and (req or {}).get("via") == "command" and result == "done":
                self.announce_claim(plan, target)
            if not ctx.get("rb"):
                self.status_end(ctx["post"], result, done, total)
                if action in RENAMES:
                    self.announce_rename(ctx["post"], result, done, total, by=by,
                                         pairs=batch.get("pairs") if action == "bot-prefix-rename" else None)
            if action in DIRECTORY_ACTIONS and result in ("done", "partial"):
                self.republish()                  # off the press: never changes the result, a failure is a log line
            answer = {"update": {"message": msg, "props": props}}
            if delivery:
                answer["ephemeral_text"] = delivery          # the chat shows it to the presser only and stores no post
            self.secrets = set()
            return answer
        except Refused as e:
            self.journal(action=None, target=ctx.get("post"), requester=body.get("user_id"), result="refused",
                         why=e.detail or str(e), **({"spent": True} if spent else {}))
            if spent and not ctx.get("rb") and ID.fullmatch(str(ctx.get("post") or "")):
                self.announce_rename(ctx["post"], "refused", by=self._cl(str(e)))
            return {"ephemeral_text": self._cl(f"admin: refused — {e}")}


# where the confirmation buttons call the edge; a server moving from an earlier version keeps its old path
# (``EDGE_ADMIN_BUTTON_PATH``), so confirmation posts made before the swap still accept presses
BUTTON_PATH = os.environ.get("EDGE_ADMIN_BUTTON_PATH", "").strip() or "/admin-press"
if not re.fullmatch(r"/[a-z][a-z0-9-]{0,31}", BUTTON_PATH):
    raise SystemExit(f"aimost admin: EDGE_ADMIN_BUTTON_PATH={BUTTON_PATH!r} — expected /[a-z][a-z0-9-]{{0,31}}")


def command_name(conn: Optional[dict] = None) -> str:
    """The admin command's name. A connection file wins (a server may call it ``chat-admin``; the requester's
    machine only has the connection), then the process env (the edge's own), then ``admin``."""
    for src in ((conn or {}).get("AIMOST_ADMIN_COMMAND", ""), os.environ.get("AIMOST_ADMIN_COMMAND", "")):
        if src.strip():
            return src.strip()
    return "admin"


AGENT_HELP = ("`/agent admin <request post id>` — a role's bot asks: the request post is its own, in its direct message with "
              "the edge account, at most 60 seconds old; the edge posts the request card into the log channel and a "
              "status line into the request's place · `/agent admin claim <request card id>` — the token of a confirmed "
              "self-create, once, to the bot that asked · `/agent admin rollback <result post id>` — a rollback, asked by "
              "the bot of the person who asked. The request is made by `aimost admin request` or `aimost bot add`; a "
              "person orders a bot with `/bot add`.")


_ADMINS: Dict[int, Admin] = {}


def admin(edge) -> Admin:
    a = _ADMINS.get(id(edge))
    if a is None:
        a = _ADMINS[id(edge)] = Admin(edge)
    return a


def handler(call) -> str:
    """The old slash command ``/admin``: it only names the new way."""
    return OLD_COMMAND


def agent_handler(call) -> str:
    """``/agent admin …`` (an edge command, peers only): the core resolved the caller; the executor checks the rest."""
    return admin(call.edge).agent(call)


def sweep(edge, clock=None) -> Dict[str, int]:
    """One pass of the temporary-password watch with an Admin of its own (the sweep thread shares no per-request state
    with the press); ``clock`` is injected by tests."""
    a = Admin(edge)
    if clock:
        a.clock = clock
    return a.sweep_once()


SWEEP_DEFAULT_S, SWEEP_MIN_S, SWEEP_MAX_S = 600.0, 1.0, 86400.0


def sweep_interval(edge) -> float:
    """``EDGE_INVITE_SWEEP_S``: a finite number of seconds from 1 to 86400; blank is the default, and so is anything
    else (0, a negative, ``inf``, ``nan``, text, over a day) with a line in the edge log — the watch is never off."""
    raw = str(edge.env.get("EDGE_INVITE_SWEEP_S", "") or "").strip()
    if not raw:
        return SWEEP_DEFAULT_S
    try:
        v = float(raw)
    except ValueError:
        v = float("nan")
    if v == v and SWEEP_MIN_S <= v <= SWEEP_MAX_S:
        return v
    edge.log(f"admin: user-invite sweep: EDGE_INVITE_SWEEP_S={code(raw, 20)} is not 1 to 86400 seconds — "
             f"{SWEEP_DEFAULT_S:g} is used")
    return SWEEP_DEFAULT_S


def sweep_loop(edge, sleep=time.sleep, rounds: Optional[int] = None) -> None:
    """The worker of the edge: a pass at the start (it removes holds past their window and burns what is due), then
    one every ``EDGE_INVITE_SWEEP_S`` (600). A pass that fails is a log line; nothing in the loop ends the thread."""
    try:
        every = sweep_interval(edge)
    except Exception:
        every = SWEEP_DEFAULT_S
    n = 0
    while rounds is None or n < rounds:
        n += 1
        try:
            sweep(edge)
        except Exception as e:
            edge.log(f"admin: user-invite sweep: {type(e).__name__}")
        try:
            sleep(every)
        except Exception as e:
            edge.log(f"admin: user-invite sweep: sleep: {type(e).__name__}")
            time.sleep(SWEEP_DEFAULT_S)


def startup_check(edge):
    """The bot token must manage the system: Mattermost refuses POST /bots to a bot session, and every admin action
    needs manage_system anyway. Better to learn it at start than on the first confirmed press (``GET /config``)."""
    try:
        edge.api("GET", "/config")
    except Exception as x:
        why = getattr(x, "code", None) or type(x).__name__
        return (f"EDGE_BOT_TOKEN has no rights to manage the system (Mattermost said {why}) — "
                "admin actions would fail after a confirmation")
    return None


def route(edge, body: dict):
    """The buttons of the confirmation posts (``POST <edge>/admin-press``)."""
    try:
        return 200, admin(edge).press(body)
    except Exception as e:
        edge.log(f"admin: press: {type(e).__name__}")
        return 200, {"ephemeral_text": "admin: did not work — see the edge log; to retry, make a new request."}
