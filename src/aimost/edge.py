"""The edge — the HTTP endpoint Mattermost calls: button presses, the "own answer" dialog, slash commands (edge and
commands specs).

Why it exists. Buttons, dialogs and slash commands call a URL the chat server can reach, and the owners' machines are not
reachable from it. So this small server runs next to Mattermost (a container in its compose) and only records the choice
in the props of the post itself (``aimost_answers``: {part: {option | text, by, user_id, at}}); the owner's bridge sees the
change over its outbound connection and decides what counts.

Environment:

    EDGE_MM_URL          Mattermost as the edge sees it (default ``http://app:8065``)
    EDGE_BOT_TOKEN       token of the edge's bot (system admin: it patches posts of other bots, opens dialogs)
    EDGE_LISTEN          listen address (default ``0.0.0.0:8767``)
    EDGE_PUBLIC          the edge as Mattermost sees it, host:port or URL (default ``aimost-edge:8767``, as on the bridge
                         side) — goes into button, dialog and slash URLs
    EDGE_MASTER          master key: owner keys are derived, key(kid) = HMAC(EDGE_MASTER, "kid|gen"); none are stored
    EDGE_KEYS_FILE       kid → {owner_id, owner, gen, created, revoked}, no secrets (default ``/edge-data/edge-keys.json``)
    EDGE_SECRET          shared button key (single-owner setups); a button without ``kid`` is checked against it
    EDGE_CARD_SECRET     key of the buttons of the edge's own cards (``edgecards``); where the edge runs without a master key
                         it is needed — with ``EDGE_MASTER`` the key is derived from it. Never ``EDGE_SECRET``: a session
                         can read that one
    EDGE_DATA_DIR        where the edge keeps the cards' state — the requests it served and the last edit it made to each
                         card (default: the directory of ``EDGE_KEYS_FILE``)
    EDGE_OWNER           login whose bots alone may carry buttons signed with EDGE_SECRET
    EDGE_SLASH_SECRET    key of slash command URLs (falls back to EDGE_SECRET)
    EDGE_OWNER_TTL_S     cache of a bot's owner (300)
    EDGE_PRESS_POSTS     ``off`` — the record of a press on a card goes into the card's own ``aimost_presses`` instead of a
                         post in its thread (``on`` by default); a press on a bot's post (the pin) is always a post
    EDGE_RELOAD_S        how often the edge checks its own code and re-executes on change (1; 0 — never)
    EDGE_UNFOLLOW_EVERY_S  period of the /unfollow sweep (900; 0 — no sweep thread)
    EDGE_LOOP            ``off`` — no loop arbiter; EDGE_LOOP_EVERY_S (20), EDGE_LOOP_LIMIT (20), EDGE_LOOP_RENEW_S (6 h),
                         EDGE_LOOP_FREE_CHANNELS, EDGE_CHANNEL_OWNERS (``<channel>:<bot login>``) — see ``looparb``
    EDGE_OFFLINE_EVERY_S  period of the offline watcher (60; 0 — off; see ``offline``)
    The admin plugin's sweep (``aimost_admin.executor``) also reads: EDGE_STATUS_TTL_H (24) — hours after its outcome the
                         status line of a relayed request is deleted, 0 keeps it; EDGE_CARD_KEEP_MIN (15, never less) —
                         minutes a finished card stays refused to ``/post delete``; EDGE_AGENTS_CHANNEL (empty — none) —
                         the channel id where the edge keeps the agent directory; EDGE_AGENTS_EVERY_H (6; 0 — only after
                         bot actions); EDGE_AGENTS_SHARED, EDGE_AGENTS_SERVICE — logins read as shared, service bots
                         The bot-post pass (``aimost_admin.postexpire``): EDGE_POST_EXPIRE (``off``; ``on`` runs it),
                         EDGE_POST_EXPIRE_EVERY_H (24; 0 — only ``/post expire --now``), EDGE_POST_TRASH_GRACE_MIN
                         (720), EDGE_POST_TRASHERS (user ids), EDGE_POST_SCAN_DAYS (30, also ``/post purge``),
                         EDGE_POST_SCAN_PAGES (50), EDGE_POST_RULES_DEFAULT (empty), EDGE_POST_PURGE_MAX (100)
    AIMOST_PROPS_PREFIX  prefix of the names in post props (``aimost``) — the same as the bridges of this server use
                         (``names``); ``GET /version`` reports it
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import __version__, attest, commands, confirm, edgecards, mattermost, questions
from . import names, paths
from .names import P

Reply = Tuple[int, dict]
# plugin startup checks (``plugins.Registrar.startup``): fn(edge) -> an error line that stops the edge
STARTUP_CHECKS: List[Callable] = []

# path → handler(edge, body) -> Reply: plugin endpoints with their own keys (``plugins.Registrar.edge_route``), e.g. a
# button; the request's headers are in ``edge.headers`` (lower-case names)
POST_ROUTES: Dict[str, Callable[["Edge", dict], Reply]] = {}
WORKERS: List[Callable[["Edge"], None]] = []

RETRY = "Could not read the question from the chat server — press again in a few seconds."
NOT_RECORDED = "Could not record the press on the chat server — press again in a few seconds."
# Mobile Mattermost submits a dialog with the channel open in the app, not the post's channel: from a thread opened via a
# notification the server refuses it and the app shows "submission failed". The edge cannot pick the channel for the
# client — it suggests the way around: an answer in words in the question's thread reaches the session as the owner's.
MOBILE_HINT = "📱 From a phone the dialog may fail to submit — then answer in words in the question's thread."
# a button of the "Waiting for you" pin or the loop guard: a post of a role's bot, signed with the owner's key; every other
# button is a card's, handled by ``edgecards`` (confirmations and questions are the edge's own posts)
BOT_POST_KINDS = ("waiting-drop", "waiting-snooze", "loop-continue")


def gone_text(c: dict) -> str:
    return f"⏹ Question withdrawn: {c.get('why') or 'no longer relevant'} — the answer is not taken. If it still matters, " \
           "write in the thread."


def answered_text(a: dict) -> str:
    """The answer to a press on a question card answered outside chat (terminal or panel): the press is not taken."""
    place = "panel" if a.get("where") == "panel" else "terminal"
    return f"⏹ This question is closed: answered in the {place}: {a.get('answer') or ''} — the press is not taken"


def _now_ms() -> int:
    return int(time.time() * 1000)


class Edge:
    """Configuration, Mattermost access and the request handlers; the HTTP layer is ``make_server``."""

    def __init__(self, env: Optional[Dict[str, str]] = None,
                 call: Optional[Callable[[str, str, object], object]] = None,
                 log: Optional[Callable[[str], None]] = None):
        e = dict(os.environ if env is None else env)
        self.env = e
        self.mm_url = e.get("EDGE_MM_URL", "http://app:8065")
        self.token = e.get("EDGE_BOT_TOKEN", "")
        self.listen = e.get("EDGE_LISTEN", "0.0.0.0:8767")
        self.public = e.get("EDGE_PUBLIC") or "aimost-edge:8767"
        # the same URL the bridge side puts into buttons (questions.action_url); the dialog lives next to it
        self.action_url = questions.action_url({"EDGE_PUBLIC": self.public})
        self.dialog_url = self.action_url[:-len("/action")] + "/dialog"
        self.master = e.get("EDGE_MASTER", "")
        self.secret = e.get("EDGE_SECRET", "")
        self.slash_secret = e.get("EDGE_SLASH_SECRET") or self.secret
        self.owner_login = e.get("EDGE_OWNER", "").strip()
        self.keys_file = Path(e.get("EDGE_KEYS_FILE", "/edge-data/edge-keys.json"))
        self.card_secret = e.get("EDGE_CARD_SECRET", "")
        self.data_dir = Path(e.get("EDGE_DATA_DIR") or self.keys_file.parent)
        self.owner_ttl = float(e.get("EDGE_OWNER_TTL_S", "300"))
        self.press_posts = (e.get("EDGE_PRESS_POSTS") or "on").strip().lower() != "off"
        self._conn = {"URL": self.mm_url, "BOT_TOKEN": self.token}
        self._call = call
        self._log = log
        self._keys: dict = {"stamp": None, "data": {}}
        self._owners: Dict[str, Tuple[Optional[str], float]] = {}
        self._edge_owner: Dict[str, str] = {}
        self._me: Optional[str] = None
        # work a handler leaves for after its reply is sent (a slash command's delayed answer must not overtake the
        # immediate one); the HTTP layer runs it, one request at a time
        self.after: List[Callable[[], None]] = []
        # the request's headers in lower-case names; a plugin route checks its own key there (``reg.edge_route``)
        self.headers: Dict[str, str] = {}

    def serve_post(self, path: str, raw: bytes, send: Callable[[int, dict], None],
                   headers: Optional[Dict[str, str]] = None) -> None:
        """One POST: the answer, then the work its handler left for after it (``after``)."""
        self.after = []
        try:
            code, obj = self.handle(path, raw, headers)
        except Exception as x:
            self.log(f"{urllib.parse.urlsplit(path).path}: {type(x).__name__}")
            code, obj = 500, {}
            self.after = []
        try:
            send(code, obj)
        except OSError:
            self.after = []                      # the caller never got the immediate answer: no delayed one either
            raise
        self.run_after()

    def run_after(self) -> None:
        todo, self.after = self.after, []
        for f in todo:
            try:
                f()
            except Exception as x:
                self.log(f"after reply: {type(x).__name__}")

    # ── plumbing
    def log(self, m: str) -> None:
        if self._log:
            self._log(m)
        else:
            sys.stderr.write("aimost edge: " + m + "\n")
            sys.stderr.flush()

    def api(self, method: str, path: str, body: object = None) -> object:
        if self._call:
            return self._call(method, path, body)
        return mattermost.api(self._conn, method, path, body)

    def me(self) -> str:
        if not self._me:
            self._me = self.api("GET", "/users/me")["id"]
        return self._me

    def check(self) -> Optional[str]:
        """Configuration error that must stop the edge before it listens, or None."""
        if not self.token:
            return "no EDGE_BOT_TOKEN"
        if not self.secret and not self.master:
            return "neither EDGE_SECRET nor EDGE_MASTER"
        if not edgecards.card_key(self):
            return ("neither EDGE_MASTER nor EDGE_CARD_SECRET — the edge would refuse every confirmation and question card; "
                    "set one of them (EDGE_CARD_SECRET: random 40+ chars, other than EDGE_SECRET)")
        if not self.slash_secret:
            return "without EDGE_SECRET, EDGE_SLASH_SECRET is needed"
        if self.owner_login:
            # a typo here would refuse every button without kid — fail at start with a clear message
            try:
                self.edge_owner_id()
            except Exception as x:
                return f"EDGE_OWNER={self.owner_login} not found in Mattermost ({type(x).__name__}) — check the login"
        for fn in STARTUP_CHECKS:
            try:
                why = fn(self)
            except Exception as x:
                return f"a plugin's startup check raised {type(x).__name__} — the edge does not start"
            if why:
                return why
        return None

    # ── owner keys (edge spec: buttons are signed with the bot owner's key)
    def key_for(self, kid: str, gen: int) -> str:
        return hmac.new(self.master.encode(), f"{kid}|{gen}".encode(), hashlib.sha256).hexdigest()

    def keys(self) -> Optional[dict]:
        """kid → record; None — the file exists but cannot be read (every button with a kid is refused). No file — {}."""
        try:
            st = os.stat(self.keys_file)
            stamp: object = (st.st_mtime_ns, st.st_size, st.st_ino)
        except FileNotFoundError:
            stamp = "missing"
        except OSError:
            stamp = "unreadable"
        if stamp == self._keys["stamp"]:
            return self._keys["data"]
        self._keys["stamp"] = stamp
        self._owners.clear()                 # a bot may have been reassigned
        if stamp == "missing":
            self._keys["data"] = {}
            return {}
        try:
            d = json.loads(self.keys_file.read_text(encoding="utf-8"))
            if not isinstance(d, dict):
                raise ValueError("not an object")
            self._keys["data"] = d
        except (OSError, ValueError) as x:
            # never fall back to the previous version: a revocation in a broken file would not hold
            self.log(f"keys: keys file not read ({type(x).__name__}) — buttons with kid are refused")
            self._keys["data"] = None
        return self._keys["data"]

    def keys_save(self, d: dict) -> None:
        """Temporary file and rename: a reader never sees a half-written file."""
        self.keys_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = Path(f"{self.keys_file}.{os.getpid()}.tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        paths.replace(tmp, self.keys_file)

    @staticmethod
    def my_kid(d: dict, uid: str) -> Optional[str]:
        return next((k for k, e in d.items() if isinstance(e, dict) and e.get("owner_id") == uid and not e.get("revoked")),
                    None)

    def owner_key(self, owner_id: str) -> Optional[Dict[str, str]]:
        """The signature an owner's bots carry: their live key, else the shared key if that owner may use it."""
        d = self.keys() if self.master else None
        kid = self.my_kid(d, owner_id) if d else None
        if kid:
            return {"secret": self.key_for(kid, d[kid].get("gen", 1)), "kid": kid}
        if self.secret:
            try:
                eo = self.edge_owner_id()
            except Exception:
                return None
            if not eo or eo == owner_id:
                return {"secret": self.secret}
        return None

    def bot_owner(self, uid: str) -> Optional[str]:
        """Owner id of a bot, None — not a bot; cached for EDGE_OWNER_TTL_S."""
        hit = self._owners.get(uid)
        if hit and time.time() - hit[1] < self.owner_ttl:
            return hit[0]
        try:
            owner = (self.api("GET", f"/bots/{uid}") or {}).get("owner_id")
        except urllib.error.HTTPError as x:
            if x.code != 404:
                raise
            owner = None
        self._owners[uid] = (owner, time.time())
        return owner

    def post_owner(self, post_id: Optional[str]) -> Optional[str]:
        """Owner of the bot that wrote the post; None — a person's post or not readable."""
        if not post_id:
            return None
        try:
            uid = (self.api("GET", f"/posts/{post_id}") or {}).get("user_id")
        except Exception as x:
            self.log(f"post {post_id}: not read ({type(x).__name__})")
            return None
        return self.bot_owner(uid) if uid else None

    def edge_owner_id(self) -> Optional[str]:
        """Id of EDGE_OWNER; a read failure raises — the caller refuses rather than lets through."""
        if not self.owner_login:
            return None
        if self.owner_login not in self._edge_owner:
            self._edge_owner[self.owner_login] = self.api(
                "GET", f"/users/username/{urllib.parse.quote(self.owner_login)}")["id"]
        return self._edge_owner[self.owner_login]

    def button_auth(self, ctx: dict, post_id: Optional[str], trusted: bool = False) -> Optional[Dict[str, str]]:
        """Check a button → the signature to redraw the post with, or None (refused). ``trusted`` — the key was already
        checked (dialog state signed by the edge): only revocation and the post's owner are checked."""
        kid = ctx.get("kid")
        if kid:
            d = self.keys()
            if d is None or not self.master:
                return None
            e = d.get(str(kid))
            if not isinstance(e, dict) or e.get("revoked"):
                self.log(f"keys: kid {kid} unknown or revoked")
                return None
            # a record without an owner (hand-edited file) is refused: otherwise "post owner None == key owner None"
            # would pass a button on a person's post or on an unreadable post
            if not e.get("owner_id"):
                self.log(f"keys: kid {kid} — record has no owner")
                return None
            key = self.key_for(kid, e.get("gen", 1))
            if not trusted and not hmac.compare_digest(str(ctx.get("secret") or "").encode(), key.encode()):
                self.log(f"keys: kid {kid} — key does not match")
                return None
            if self.post_owner(post_id) != e.get("owner_id"):
                self.log(f"keys: kid {kid} — post {post_id} is not by the key owner's bot")
                return None
            return {"secret": key, "kid": kid}
        if not self.secret or not (trusted or hmac.compare_digest(str(ctx.get("secret") or "").encode(),
                                                                  self.secret.encode())):
            return None
        try:
            eo = self.edge_owner_id()
        except Exception as x:
            self.log(f"keys: EDGE_OWNER not read ({type(x).__name__}) — button without kid refused")
            return None
        if eo and self.post_owner(post_id) != eo:
            self.log(f"keys: button without kid on post {post_id} not by a bot of EDGE_OWNER")
            return None
        return {"secret": self.secret}

    def state_sig(self, st: dict) -> str:
        """Signature of the dialog state: Mattermost gives the state to the presser's client and returns it on submit, so it
        carries no key; the signature stops swapping the post, part or question. Signed with the card key: a session can read
        ``EDGE_SECRET``."""
        body = json.dumps({k: v for k, v in st.items() if k != "sig"}, sort_keys=True, ensure_ascii=False)
        key = hmac.new(edgecards.card_key(self).encode(), b"dialog", hashlib.sha256).hexdigest()   # never EDGE_SECRET
        return hmac.new(key.encode(), ("dialog|" + body).encode(), hashlib.sha256).hexdigest()

    def username(self, uid: str) -> str:
        return self.api("GET", f"/users/{uid}")["username"]

    def handle_dialog(self, body: dict) -> Reply:
        try:
            st = json.loads(body.get("state") or "{}")
        except ValueError:
            st = {}
        if not isinstance(st, dict) or not hmac.compare_digest(str(st.get("sig") or "").encode(),
                                                               self.state_sig(st).encode()):
            return 403, {}
        return edgecards.dialog(self, st, body)

    def record_press(self, post_id: str, uid: str, user: str, kind: str, props: Optional[dict] = None,
                     **fields) -> Optional[dict]:
        """Post the record of a press as the edge account, in the thread of the pressed post (spec: edge, "The edge records
        presses next to the server"; ``attest``): the post's id, the pressing user's id from the server's callback, the hash
        of the post's text, the id of its author and — on a card — the bot that asked for it (``requester``), all read from
        the server now, never from the button's context; for a confirmation the command block and the rule line the presser
        saw. A confirmation, an answer, a question about a card or a discussion counts only on a card of the edge account
        itself; the pin's presses — only on a bot's post. None — not recorded: the press is refused ("press again"), nothing
        else is written. With ``EDGE_PRESS_POSTS=off`` and ``props`` (the card's props the caller writes next), a press on
        a card is recorded in their ``aimost_presses`` instead of a post: the caller's write of the choice carries it."""
        try:
            post = self.api("GET", f"/posts/{post_id}") or {}
            card = attest.card_of(post, self.me())
            if kind in ("waiting-drop", "waiting-snooze"):
                if self.bot_owner(post.get("user_id") or "") is None:
                    self.log(f"press on {post_id}: its author is not a bot — not recorded")
                    return None          # a pin press counts only on a bot's post; which bot's is for the bridge to check
            elif not card:
                self.log(f"press on {post_id}: not a card of the edge — not recorded")
                return None
            message = post.get("message") or ""
            if kind == "confirm":
                body, rule = confirm.split_rule(message)
                buttons = [[a.get("id"), a.get("name")] for att in (post.get("props") or {}).get("attachments") or []
                           for a in att.get("actions") or [] if a.get("id") in ("yes", "no")]   # not the "❓": the server hides the rest
                fields = dict(fields, block=confirm.commands_list(body), rule=rule, buttons=buttons)
                digest = attest.text_hash(body)
            else:
                digest = attest.text_hash(message)
            rec = dict({"post": post["id"], "kind": kind, "user_id": uid, "by": user, "at": _now_ms(), "hash": digest,
                        "author": post.get("user_id") or ""}, **({"requester": card["requester"]} if card else {}), **fields)
            if card and props is not None and not self.press_posts:
                props[attest.PRESSES] = list(props.get(attest.PRESSES) or []) + [rec]
                return rec
            out = {"channel_id": post["channel_id"], "root_id": post.get("root_id") or post["id"],
                   "message": f"🔒 press recorded: @{user} · {kind}", "props": {attest.PRESS: rec}}
            self.api("POST", "/posts", out)
            return rec
        except Exception as x:
            self.log(f"press on {post_id}: not recorded ({type(x).__name__})")
            return None

    def _patch_marks(self, post_id: str, key: str, name: str, mark: dict) -> None:
        # fresh props from the server: the button context may be stale, and a patch replaces props whole
        post = self.api("GET", f"/posts/{post_id}") or {}
        props = dict(post.get("props") or {})
        marks = dict(props.get(key) or {})
        marks[name] = mark
        props[key] = marks
        self.api("PUT", f"/posts/{post['id']}/patch", {"props": props})

    def handle_action(self, body: dict) -> Reply:
        ctx = body.get("context") or {}
        kind = ctx.get("kind")
        if kind not in BOT_POST_KINDS:
            return edgecards.press(self, body)       # a card's button: the edge's own post, the edge's own key
        post_id = body.get("post_id")
        auth = self.button_auth(ctx, post_id)
        if not auth:
            return 403, {"ephemeral_text": "aimost edge: foreign request"}
        uid = body["user_id"]
        user = self.username(uid)
        to = ctx.get("to")
        if to and user not in to:
            return 200, {"ephemeral_text": f"This is for {', '.join('@' + x for x in to)}: buttons are taken only from "
                                           "them. Write your opinion in the thread."}
        if kind == "loop-continue":
            # "continue" on a "loop in a thread" line of the pin: who may — by the mark on the root, not by the context
            from . import looparb
            why = looparb.arbiter(self).cont(str(ctx.get("root") or ""), uid, ctx.get("kid"))
            if why:
                self.log(f"loop: continue refused ({user}): {why}")
                return 200, {"ephemeral_text": f"Not lifted: {why}."}
            return 200, {"ephemeral_text": "Going on: the pause is lifted, the next posts of the thread reach the roles."}
        if kind == "waiting-drop":
            # "no longer relevant" in the "Waiting for you" pin: a mark in the pin's props; the owner's bridge drops it
            rec = self.record_press(post_id, uid, user, "waiting-drop", q=ctx["q"], asker=ctx.get("asker"))
            if not rec:
                return 200, {"ephemeral_text": NOT_RECORDED}
            self._patch_marks(post_id, P("waiting_drop"), ctx["q"],
                              {"asker": ctx.get("asker"), "user_id": uid, "at": rec["at"]})
            return 200, {"ephemeral_text": f"Dropping {ctx['q']} — the pin updates in a few seconds."}
        v = str(ctx.get("selected_option") or "")
        if not v:
            return 200, {"ephemeral_text": "No period chosen."}
        key = ctx.get("key") or v
        rec = self.record_press(post_id, uid, user, "waiting-snooze", key=key, value=v, asker=ctx.get("asker"))
        if not rec:
            return 200, {"ephemeral_text": NOT_RECORDED}
        self._patch_marks(post_id, P("waiting_snooze"), key,
                          {"value": v, "asker": ctx.get("asker"), "user_id": uid, "at": rec["at"]})
        return 200, {"ephemeral_text": ("Bringing back" if v.startswith("back:") else "Snoozing")
                     + " — the pin updates in a few seconds."}

    # ── slash commands (commands spec)
    def slash_key(self, name: str) -> str:
        return commands.slash_key(self.slash_secret, name)

    def handle_slash(self, name: str, query: str, form: Dict[str, str]) -> Reply:
        if not commands.subcommands(name):
            return 404, {}
        k = (urllib.parse.parse_qs(query).get("k") or [""])[0]
        if not hmac.compare_digest(k.encode(), self.slash_key(name).encode()):
            return 403, {}
        try:
            text = commands.run(self, name, form)
        except Exception as x:
            self.log(f"{name}: command failed: {type(x).__name__}")
            text = commands.FAILED
        return 200, {"response_type": "ephemeral", "text": text}

    def handle(self, path: str, raw: bytes, headers: Optional[Dict[str, str]] = None) -> Reply:
        self.headers = {str(k).lower(): str(v) for k, v in (headers or {}).items()}
        p = urllib.parse.urlsplit(path)
        name = p.path.lstrip("/")
        if commands.subcommands(name):
            form = {k: v[0] for k, v in urllib.parse.parse_qs(raw.decode(), keep_blank_values=True).items()}
            return self.handle_slash(name, p.query, form)
        try:
            body = json.loads(raw or b"{}")
        except ValueError:
            return 400, {}
        if not isinstance(body, dict):
            return 400, {}
        if p.path in POST_ROUTES:          # a plugin's own buttons (``reg.edge_route``): their own keys and checks
            return POST_ROUTES[p.path](self, body)
        if p.path == "/dialog":
            return self.handle_dialog(body)
        if p.path == "/action":
            return self.handle_action(body)
        return 404, {}


# ── HTTP layer, with re-exec on a code change: an edge container mounting the package would otherwise keep serving the code
# it started with (presses ending in "integration error" after an upgrade). A file that does not compile is not run.
# Watched: this package and the built-in plugin packages next to it (``aimost_*``).
def _code_files() -> List[Path]:
    pkg = Path(__file__).resolve().parent
    return sorted(pkg.glob("*.py")) + sorted(pkg.parent.glob("aimost_*/*.py"))


def _code_stamp() -> Tuple:
    out = []
    for f in _code_files():
        try:
            st = f.stat()
            out.append((str(f), st.st_mtime_ns, st.st_size))
        except OSError:
            pass
    return tuple(out)


def _compiles() -> Optional[str]:
    for f in _code_files():
        try:
            compile(f.read_text(encoding="utf-8"), str(f), "exec")
        except (SyntaxError, ValueError, OSError) as x:
            return f"{f.name}: {type(x).__name__}"
    return None


def make_server(edge: Edge, reload_s: Optional[float] = None, argv: Optional[List[str]] = None) -> HTTPServer:
    host, port = edge.listen.rsplit(":", 1)
    reload_s = float(edge.env.get("EDGE_RELOAD_S", "1")) if reload_s is None else reload_s
    argv = list(sys.argv[1:] if argv is None else argv)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/version":
                return self.reply(200, {"version": __version__, "props_prefix": names.PREFIX})
            self.reply(404, {})

        def do_POST(self):
            edge.serve_post(self.path, self.rfile.read(int(self.headers.get("Content-Length", 0) or 0)), self.reply,
                            dict(self.headers.items()))

        def reply(self, code: int, obj: dict) -> None:
            b = json.dumps(obj).encode()
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def log_message(self, fmt, *a):
            edge.log(re.sub(r"\?k=[0-9a-f]+", "?k=…", fmt % a))   # the slash URL key never goes into the log

    class Server(HTTPServer):
        started = _code_stamp()
        checked = 0.0
        bad: Optional[Tuple] = None
        bad_err: Optional[str] = None

        def service_actions(self):
            if reload_s <= 0:
                return
            now = time.time()
            if now - self.checked < reload_s:
                return
            self.checked = now
            cur = _code_stamp()
            if cur == self.started or cur == self.bad:
                return
            err = _compiles()
            if err:
                self.bad = cur
                if err == self.bad_err:          # the same breakage, written in several steps — said once
                    return
                self.bad_err = err
                edge.log(f"code changed but does not compile ({err}) — serving the previous code")
                return
            edge.log("code changed — re-executing")
            self.server_close()                  # free the port before execv: the new process listens on it
            try:
                os.execv(sys.executable, [sys.executable, "-u", "-m", "aimost"] + argv)
            except OSError as x:
                edge.log(f"execv failed ({x}) — exiting, the container restarts")
                sys.exit(1)

    return Server((host, int(port)), Handler)


def serve(edge: Edge) -> None:
    from . import edgecmds
    from . import looparb
    from . import offline
    every = float(edge.env.get("EDGE_UNFOLLOW_EVERY_S", "900"))
    if every > 0:
        threading.Thread(target=edgecmds.unfollow_loop, args=(edge, every), daemon=True).start()
    off = float(edge.env.get("EDGE_OFFLINE_EVERY_S", "60"))
    if off > 0 and edge.token:
        offline.start(edge, off)     # reading every heartbeat and writing statuses needs the admin token
    looparb.start(edge)
    for worker in WORKERS:
        threading.Thread(target=worker, args=(edge,), daemon=True).start()
    edge.log(f"listening on {edge.listen}, Mattermost {edge.mm_url}, buttons call {edge.public}, version {__version__}")
    make_server(edge).serve_forever()
