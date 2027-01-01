"""The bridge: chat posts → session inboxes (delivery spec), receipts, answers, command posts, heartbeat (status spec).

An agent role is a chat participant through its bot: people mention it, call it into threads, write to it directly; it
works in a session on the owner's machine. The bridge talks to every chat server over outbound connections only: it
reads the channels of each role bot (``posts?since=`` returns new and edited posts), and a websocket per bot only wakes
the pass (``ws.Watcher``); without a live websocket the connection is polled every tick.

**Who gets a post** — the routes of the connection (``<config>/connections/<name>.routes``; without the file — the
default set, ``aimost link routes <name>`` prints the active one). One line, one rule ``<condition> [args] -> <role>``;
matches add up:

    dm -> self                         a direct message to the role's bot
    mention -> self                    the role's bot is mentioned
    mention @owner <channel>|* -> R    the role's people (OWNER, the role's CO_OWNERS) mentioned at the top level
    mention @<login> <channel>|* -> R
    top <channel> -> R                 a person's top-level post in the channel, except people talking to each other; the
                                       channel is one the role's bot is in, in any team it joined (not only ``TEAM``)
    thread -> self                     a thread whose root the role's bot wrote or that reached the role by a rule above

The default set: ``dm``, ``mention``, ``top <channel> -> <role>`` for each ``CHANNEL_OWNERS=<channel>:<role>``, ``thread``.
Someone else's thread reaches the role only by a mention, or in full after ``aimost inbox follow``; ``mute`` silences a
thread except mentions. A post by another bot (a colleague's agent) — only when it mentions the role's bot, as ``peer``;
other bots' posts (buttons, CI, automation) — never. Not delivered: own posts, system posts, webhook posts, progress posts,
and everything after ``AIMOST_LINK_LOOP_LIMIT`` (20) agent posts in a row in a thread without a person — then the owner
gets a card "N more / no limit in this thread / stop" (``loopcard``; not in ``LOOP_FREE_CHANNELS``), in advance one
post before the limit.

**Receipts** — reactions of the addressee's bot: 📬 in the inbox (⌨️ — the role is in CLI mode), 👀 read (inbox ack),
⚠️ an owner's post reached nobody where an agent was expected, or mentions a ``@name`` that does not exist.
**Owner's reactions** on a role's post → ``reaction`` event (👍 yes · ❌ no · 👀 seen).
**Question marks** of the edge on own bots' posts (answers, "Waiting for you" presses, discussions) → ``waiting.on_post``;
deadlines, the pin and reminders — ``waiting.tick`` every pass (in ``TICK_HOOKS``); the registry backfill — once at start. **Command posts** of the edge (``aimost_command``) → verified with the
owner's key, authority checked, then a bridge handler or a ``command`` event (commands spec).
**Relay** (``RELAY``) — reads only its DM with the owner; a reply in the thread of a relay post goes to the session that
started the thread (``props.agent`` of the root), and to nobody else.

Extension points: ``TICK_HOOKS`` (after each pass of a connection), ``POST_HOOKS`` (each own-bot post with trusted props),
``BRIDGE_COMMANDS``; answer sinks — ``plugins.ANSWER_SINKS``.

State — ``<state>/link/``: ``<conn>.<role>.json`` (since, seen, reactions),
``<conn>.delivered.json``, ``<conn>.unrouted.json``, ``<conn>.commands.json``, ``<conn>.handles.json``.
"""

from __future__ import annotations

import fnmatch
import json
import os
import secrets
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
from pathlib import Path
from typing import Callable, Dict, List, Optional, Set, Tuple

from . import (activity, askstore, attest, commands, confirm, connections, heartbeat, hours, inbox, linkctx, mattermost, paths,
               prefixsuggest, trace, waiting, ws, looparb, loopcard)
from .names import P

Connection = connections.Connection

LOOP_LIMIT = int(os.environ.get("AIMOST_LINK_LOOP_LIMIT", "20"))
EVERY_S = float(os.environ.get("AIMOST_LINK_EVERY_S", "3"))
FULL_S = float(os.environ.get("AIMOST_LINK_FULL_S", "60"))
RETRY_S = float(os.environ.get("AIMOST_LINK_RETRY_S", "30"))
HEARTBEAT_S = float(os.environ.get("AIMOST_LINK_HEARTBEAT_S", "60"))
DELIVERED_S = 24 * 3600
SPECIAL = {"all", "here", "channel"}
WAKE_EVENTS = {"hello", "posted", "post_edited", "post_deleted", "reaction_added", "reaction_removed", "channel_viewed"}
# meaning of the owner's reactions on a role's post; others go as they are
MEANING = {"+1": "yes / agreed", "thumbsup": "yes / agreed", "white_check_mark": "yes / agreed",
           "heavy_check_mark": "yes / agreed", "x": "no", "negative_squared_cross_mark": "no", "-1": "no",
           "thumbsdown": "no", "eyes": "seen"}
# button marks in post props: the bridge trusts them only on posts of its own bots (the author writes a post's props,
# and a colleague's bot could put "answered by the owner" there)
MARK_PROPS = waiting.MARK_PROPS + (P("confirm"),)
COMMAND_SINK = "aimost:command"

# ── extension points ───────────────────────────────────────────────────────────────────────────────────────────────────
TICK_HOOKS: List[Callable[["Link"], None]] = [lambda x: waiting.tick(x.c),    # deadlines, the pin, reminders
                                              lambda x: x.expire_confirmations(),  # cards at the end of their life
                                              prefixsuggest.tick]             # the owner's login changed: the card
POST_HOOKS: List[Callable[["Link", dict, str], None]] = []


# (command, sub) → fn(link, role, payload, caller_role) -> reply text in the command post's thread
BRIDGE_COMMANDS: Dict[Tuple[str, str], Callable[["Link", str, dict, str], str]] = {}


def log(m: str) -> None:
    sys.stderr.write("aimost link: " + m + "\n")
    sys.stderr.flush()


def state_dir() -> Path:
    return paths.link_state_dir()


def jload(p: Path, default):
    try:
        return json.loads(p.read_text())
    except (OSError, ValueError):
        return default


def jsave(p: Path, obj) -> None:
    paths.private_dir(p.parent)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False))
    paths.replace(tmp, p)


def mentions(p: dict) -> Set[str]:
    """@names of a post, except @all/@here/@channel."""
    return set(re.findall(r"(?<![\w.])@([a-z0-9][a-z0-9._-]*[a-z0-9])", p.get("message") or "", re.I)) - SPECIAL


# ── routes ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
class RoutesError(Exception):
    pass


def parse_routes(text: str, src: str = "routes") -> List[dict]:
    """Parse rules. An error is RoutesError "<file>:<line>: …": a bridge with half its rules is worse than none."""
    rules = []
    for n, raw in enumerate((text or "").splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue

        def bad(why: str) -> RoutesError:
            return RoutesError(f"{src}:{n}: {why}: {raw.strip()}")
        if "->" not in line:
            raise bad("no “->”")
        left, role = (x.strip() for x in line.rsplit("->", 1))
        parts = left.split()
        if not parts:
            raise bad("no condition")
        if not role or len(role.split()) != 1:
            raise bad("one role after “->”")
        cond, r = parts[0], {"cond": parts[0], "role": role, "n": n, "line": line}
        if cond in ("dm", "thread") or (cond == "mention" and len(parts) == 1):
            if len(parts) != 1:
                raise bad(f"{cond} takes no arguments")
            if role != "self":
                raise bad(f"{cond} is only for the bot's own role: -> self")
        elif cond == "mention":
            if len(parts) != 3 or not parts[1].startswith("@") or len(parts[1]) < 2:
                raise bad("mention @<login>|@owner <channel>|* -> <role>")
            if role == "self":
                raise bad("mention @… takes a role name, not self")
            r.update(person=parts[1][1:], chan=parts[2])
        elif cond == "top":
            if len(parts) != 2:
                raise bad("top <channel> -> <role>")
            if role == "self":
                raise bad("top takes a role name, not self")
            r["chan"] = parts[1]
        else:
            raise bad(f"unknown condition “{cond}” (there are: dm, mention, top, thread)")
        rules.append(r)
    return rules


def default_routes(c: Connection) -> str:
    pairs = [x.split(":", 1) for x in c.get("CHANNEL_OWNERS", "").replace(" ", "").split(",") if ":" in x]
    return "\n".join(["dm -> self", "mention -> self"] + [f"top {ch} -> {r}" for ch, r in pairs]
                     + ["thread -> self"]) + "\n"


def routes_path(c: Connection) -> Path:
    return paths.config_dir() / "connections" / f"{c['NAME']}.routes"


def load_routes(c: Connection) -> Tuple[List[dict], Optional[Path]]:
    p = routes_path(c)
    if p.exists():
        return parse_routes(p.read_text(encoding="utf-8"), str(p)), p
    return parse_routes(default_routes(c), "default set"), None


# ── receipts ─────────────────────────────────────────────────────────────────────────────────────────────────────────────
def receipt(role: str) -> str:
    try:
        from . import dispatch
        mode = inbox.mode_of(role, background=dispatch.is_background(role))[0]
    except Exception:
        mode = "chat"
    return "keyboard" if mode == "cli" else "mailbox_with_mail"


def thread_subs(role: str) -> Dict[str, Set[str]]:
    out = {}
    for k in ("mute", "follow"):
        try:
            out[k] = {x.strip() for x in (paths.inbox_dir() / f"{role}.{k}").read_text().splitlines() if x.strip()}
        except OSError:
            out[k] = set()
    return out


class Link:
    """One connection: its role bots, their pass over channels, and what the pass sees."""

    def __init__(self, c: Connection):
        self.c, self.name = c, c["NAME"]
        self.relay = c.get("RELAY", "").strip()
        try:
            self.ctx = linkctx.context(c)          # bots, ids, handles, owner, co-owners — shared with ``waiting``
        except linkctx.OwnerGone as e:
            if isinstance(e, linkctx.OwnerNotTheirs):
                raise SystemExit(f"aimost link: [{self.name}] {e} — if {e.holder} is the owner, run "
                                 f"`aimost connection set {self.name} OWNER {e.holder}`, else write "
                                 f"the owner's id into `link/{self.name}.owner.json` "
                                 f"in the state directory ({{\"login\": \"{c.get('OWNER')}\", \"id\": \"<owner id>\"}}); "
                                 f"then restart the bridge")
            raise SystemExit(f"aimost link: [{self.name}] {e} — the memory is "
                             f"`link/{self.name}.owner.json` in the state directory: remove it only if the owner is "
                             f"the person OWNER names now, then restart the bridge")
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            raise SystemExit(f"aimost link: [{self.name}] OWNER={c.get('OWNER')} is not on the server — renamed? "
                             f"Run `aimost connection set {self.name} OWNER <login>` and restart the bridge")
        self.bots, self.ids, self.handle = self.ctx.bots, self.ctx.ids, self.ctx.handle
        self.owner, self.users = self.ctx.owner, self.ctx.users
        if not self.ctx.edge_id():
            log(f"[{self.name}] EDGE_ACCOUNT is {'not resolved' if c.get('EDGE_ACCOUNT') else 'not set'} — no button press "
                f"and no command post is accepted: run `aimost connection set {self.name} EDGE_ACCOUNT "
                f"<login of the edge's account>`, then `aimost setup`")
        try:
            jsave(state_dir() / f"{self.name}.handles.json", self.handle)
        except OSError:
            pass
        self.threads: Dict[str, List[dict]] = {}
        self.loop_state_path = state_dir() / f"{self.name}.loop-guard.json"
        self.loop_tail = 0
        self.loop_free = {x.strip() for x in c.get("LOOP_FREE_CHANNELS", "").split(",") if x.strip()}
        self.routes, self.routes_src = load_routes(c)
        self.check_routes()
        sd = state_dir()
        self.unrouted_path = sd / f"{self.name}.unrouted.json"
        self.unrouted = jload(self.unrouted_path, {})
        self.delivered_path = sd / f"{self.name}.delivered.json"
        self.delivered = {k: v for k, v in jload(self.delivered_path, {}).items() if v > time.time() - DELIVERED_S}
        self.commands_path = sd / f"{self.name}.commands.json"
        self.commands = jload(self.commands_path, {"done": [], "asked": {}})
        self.full_end = 0.0
        self.beat_at = 0.0
        self.hours_warned: set = set()        # bad HOURS lines are logged once per run, not every beat
        self.refused: Dict[str, str] = {}     # role → “HTTP 401”: a token-death episode on this connection
        self.alerted_ts = 0.0                 # when the episode was last posted to an admin channel
        self.watchers: List[ws.Watcher] = []

    # ── basics ─────────────────────────────────────────────────────────────────────────────────────────────────────
    def api(self, method: str, path: str, body: object = None, who: Optional[str] = None):
        tok = self.bots[who] if who else next(iter(self.bots.values()))
        return mattermost.api(self.c, method, path, body, token=tok)

    def user(self, uid: str) -> dict:
        if uid not in self.users:
            self.users[uid] = self.api("GET", f"/users/{uid}")
        return self.users[uid]

    def put(self, to: str, text: str, **kw) -> None:
        # outside the hours a post from anyone but the owner (and its co-owners) waits for the opening (bot-hours spec)
        if kw.get("role") != "owner" and self.c.get("HOURS"):
            open_, nxt, _ = hours.is_open(self.c["HOURS"], to, paths.state_dir())
            if not open_:
                kw["held"] = True
                self.trace_held(to, kw, nxt)
        kw["extra"] = dict(kw.get("extra") or {}, src="chat")     # a chat event: the dialog database records it
        try:
            inbox.Inbox(to).put(text, via=self.name, **kw)
        except inbox.InboxError as err:
            if err.code != inbox.FORWARD_FAILED:    # a remote role the far side did not take: in forward.log, the link goes on
                raise
            log(f"{to}: {err}")

    def trace_held(self, to: str, kw: dict, next_open: Optional[int]) -> None:
        try:
            when = f", opens {hours.fmt_when(next_open)}" if next_open else ""
            trace.record("held", src="link", role=to, conn=self.name, post=kw.get("post"), thread=kw.get("thread"),
                         channel=kw.get("channel"), from_=kw.get("sender"), sender=kw.get("role"),
                         why=f"outside the working hours (HOURS {self.c.get('HOURS')}){when}")
        except Exception:
            pass

    def owner_ids(self, who: Optional[str]) -> Set[str]:
        """The owner and the role's co-owners (CO_OWNERS) — chat ids."""
        return self.ctx.owner_ids(who) if who else {self.owner}

    def role(self, uid: str, who: Optional[str] = None) -> str:
        if uid == self.owner or (who and uid in self.owner_ids(who)):
            return "owner"
        if uid in self.ids.values():
            return "peer"
        return "bot" if self.user(uid).get("is_bot") else "person"

    def trusted_bot(self, uid: str) -> bool:
        """A bot whose chat posts are still peers but do not make the turn they start read-only: a bot of this
        connection, or a bot whose login the owner listed in ``<config>/peer-bots`` (authority spec)."""
        u = self.user(uid) or {}
        if not u.get("is_bot"):
            return False
        return uid in self.ids.values() or str(u.get("username") or "").lower() in inbox.trusted_bots()

    def thread(self, root: str, who: str) -> List[dict]:
        if root not in self.threads:
            r = self.api("GET", f"/posts/{root}/thread", who=who)
            self.threads[root] = sorted(r["posts"].values(), key=lambda x: x["create_at"])
        return self.threads[root]

    def react(self, post_id: str, emoji: str, who: str) -> None:
        """A receipt by the role's bot; a failing receipt never breaks delivery."""
        try:
            self.api("POST", "/reactions", {"user_id": self.ids[who], "post_id": post_id, "emoji_name": emoji}, who=who)
        except Exception as e:
            log(f"[{self.name}] reaction {emoji} on {post_id[:6]}: {e}")

    def trace_post(self, code: str, p: dict, who: str, rule: str = "", sender: str = "", ch: Optional[dict] = None,
                   to: str = "", why: str = "") -> None:
        """One record of the decision log about a post (``trace``). Called where a delivery decision is taken; it swallows
        everything, a failure here must not reach the delivery (design D7)."""
        try:
            chn = ("dm" if (ch or {}).get("type") == "D" else (ch or {}).get("name")) or None
            trace.record(code, src="link", role=who, conn=self.name, post=p.get("id"),
                         thread=p.get("root_id") or p.get("id"), channel=chn,
                         from_=(self.users.get(p.get("user_id")) or {}).get("username"), sender=sender or None,
                         why=why, preview=p.get("message"),
                         data={"rule": rule or None, "to": to if to and to != who else None})
        except Exception:
            pass

    def reply(self, p: dict, message: str, who: str, **props) -> None:
        body = {"channel_id": p["channel_id"], "root_id": p.get("root_id") or p["id"], "message": message}
        if props:
            body["props"] = props
        self.api("POST", "/posts", body, who=who)

    # ── routes ─────────────────────────────────────────────────────────────────────────────────────────────────────
    def check_routes(self) -> None:
        """A role not admitted or without a bot, a channel the role's bot is not in — a warning, the rule is off.
        A bot reads the channels it is in across all teams, so its channel names decide, not the connection's TEAM."""
        chans: Dict[Tuple[str, str], bool] = {}
        for r in self.routes:
            role = r.get("role")
            if role and role != "self" and role not in self.bots:
                r["off"] = f"role {role} is not admitted by the connection or has no bot"
            elif r.get("chan") and r["chan"] != "*":
                key = (role or "", r["chan"])
                if key not in chans:
                    try:
                        names = {c.get("name") for c in self.api("GET", f"/users/{self.ids[role]}/channels", who=role)}
                        chans[key] = r["chan"] in names
                    except urllib.error.HTTPError as e:
                        chans[key] = e.code != 404
                    except Exception:
                        chans[key] = True        # a network failure is no reason to switch a rule off
                if not chans[key]:
                    r["off"] = f"channel {r['chan']} is not one the bot of {role} is in"
            if r.get("off"):
                log(f"[{self.name}] rule “{r['line']}” is off: {r['off']}")

    def rules(self) -> List[dict]:
        return [r for r in self.routes if not r.get("off")]

    def humans(self, names: Set[str]) -> Set[str]:
        """Of the logins — living people (not our bots, not other bots). An API failure counts as a person: quieter."""
        cache = self.__dict__.setdefault("is_human", {})
        out = set()
        for n in names:
            if n in self.handle.values():
                continue
            if n not in cache:
                try:
                    cache[n] = not self.api("GET", f"/users/username/{n}").get("is_bot")
                except urllib.error.HTTPError as e:
                    cache[n] = e.code != 404
                except Exception:
                    cache[n] = True
            if cache[n]:
                out.add(n)
        return out

    def person_set(self, r: dict) -> Set[str]:
        return set(self.owner_logins(r["role"])) if r["person"] == "owner" else {r["person"]}

    def owner_now(self) -> str:
        """The owner's login as the server has it now (``OWNER`` until the first refresh)."""
        return getattr(self.ctx, "owner_login", "") or self.c.get("OWNER", "")

    def owner_logins(self, role: str) -> List[str]:
        """``connections.owners`` with the owner's login as the server has it now: a stale ``OWNER`` (the login changed, or
        taken by another person) is not the owner's."""
        now = self.owner_now()
        return [now if x == self.c.get("OWNER") else x for x in connections.owners(self.c, role)]

    def match(self, p: dict, who: str, ch: dict, rules: List[dict], top_only: bool = False) -> Optional[str]:
        """The first rule that matched for role ``who`` (the reason as a word) or None. top_only — no ``thread``."""
        m, chn, root = mentions(p), ch.get("name") or "", p.get("root_id")
        ours = set(self.ids.values())
        for r in rules:
            role, cond = r.get("role"), r["cond"]
            if role != "self" and role != who:
                continue
            if cond == "mention" and "person" not in r and self.handle[who] in m:
                return "mention"
            if cond == "dm" and ch.get("type") == "D":
                return "dm"
            # a representative — a person's top-level post; roles' bots mentioning the owner, and people's threads, do
            # not wake the role
            if cond == "mention" and "person" in r and ch.get("type") != "D" and r["chan"] in ("*", chn) and not root \
                    and p.get("user_id") not in ours:
                hit = self.person_set(r) & m
                if r["chan"] == "*":   # `mention @x <channel>` overrides `mention @x *` in that channel
                    hit -= {x for q in rules if q["cond"] == "mention" and q.get("chan") == chn
                            for x in self.person_set(q)}
                if hit:
                    return "representative"
            if cond == "top" and not root and r["chan"] == chn and ch.get("type") != "D" and p.get("user_id") not in ours:
                others = self.humans(m - set(self.owner_logins(who)))
                if not others or self.handle[who] in m:
                    return "channel"
            if cond == "thread" and root and not top_only:
                top = next((x for x in self.thread(root, who) if x["id"] == root), None)
                if top and (top.get("user_id") == self.ids[who] or self.match(top, who, ch, rules, top_only=True)):
                    return "thread"
        return None

    def relevant(self, p: dict, who: str, ch: dict) -> Optional[str]:
        rules = self.rules()
        if self.handle[who] in mentions(p) and any(r["cond"] == "mention" and "person" not in r for r in rules):
            return "mention"
        root = p.get("root_id")
        subs = thread_subs(who) if root else {"mute": set(), "follow": set()}
        if root and root in subs["mute"]:
            return None
        why = self.match(p, who, ch, rules)
        if why:
            return why
        if root and root in subs["follow"]:
            return "thread (follow)"
        return None

    def foreign_bot(self, p: dict, who: str) -> Optional[str]:
        return "peer" if self.handle[who] in mentions(p) else None

    # ── loop guard ─────────────────────────────────────────────────────────────────────────────────────────────────
    def owner_touched(self, x: dict, thread: Optional[List[dict]] = None) -> bool:
        """A person took part without a post: the owner's button answer or confirmation (the edge's record of the press,
        looked for among the posts of ``thread`` — a property a bot patched resets nothing), or the owner's reaction."""
        if thread is not None and any(r.get("user_id") == self.owner and r.get("kind") in ("answer", "confirm")
                                      for r in attest.records(thread, self.ctx.edge_id(), x["id"])):
            return True
        return any(r.get("user_id") == self.owner for r in (x.get("metadata") or {}).get("reactions") or [])

    # ── the edge's loop arbiter (``looparb``) ───────────────────────────────────────────────────────────────────────
    def root_post(self, root: str, who: str) -> dict:
        roots = self.__dict__.setdefault("roots", {})
        if root not in roots:
            roots[root] = self.api("GET", f"/posts/{root}", who=who) or {}
        return roots[root]

    def edge_paused(self, p: dict, who: str) -> bool:
        """A bot's post in a thread with a valid pause mark of the edge, later than its ``at`` — the role is not woken. A
        person's post in the thread after ``at`` and before this post lifts the pause here at once."""
        root = p.get("root_id")
        if not root or not self.user(p["user_id"]).get("is_bot"):
            return False
        m = looparb.valid_mark(self.c, self.root_post(root, who))
        if not m or p["create_at"] <= m.get("at", 0):
            return False
        edge = self.ctx.edge_id()
        if any(not x.get("type") and not attest.is_edge_post(x, edge) and not self.user(x["user_id"]).get("is_bot")
               and m["at"] < x["create_at"] < p["create_at"] for x in self.thread(root, who)):
            return False
        log(f"[{self.name}] {who}: thread {root[:6]}: paused by the edge, post {p['id'][:6]} not delivered")
        return True

    def loop_note(self, p: dict) -> None:
        """The edge's mark on a root (the edit comes with the pass): the owner among its owners — a "loop in a thread" line
        of "Waiting for you" (``waiting``)."""
        if p.get("root_id"):
            return
        path = self.ctx.state("loops")
        loops = jload(path, {})
        m = looparb.valid_mark(self.c, p)
        mine = bool(m) and self.owner_now() in (m.get("owners") or [])
        if mine and loops.get(p["id"], {}).get("id") != m["id"]:
            loops[p["id"]] = {"id": m["id"], "at": m["at"], "authors": m.get("authors") or [], "channel": p.get("channel_id")}
        elif not mine and p["id"] in loops:
            loops.pop(p["id"])
        else:
            return
        jsave(path, loops)

    def loop_guard(self, p: dict, who: str, ch: Optional[dict] = None) -> bool:
        """True — the post is stopped: more than ``LOOP_LIMIT`` agent posts in a row without a person (``loopcard`` asks
        the owner what next; the card comes in advance one post short of the limit, ``loopcard.ahead``). ``loop_tail``
        keeps the count for the warning on the last post let through."""
        self.loop_tail = 0
        root = p.get("root_id")
        if not root or (ch or {}).get("name") in self.loop_free or loopcard.is_free(self, root):
            return False
        since = loopcard.reset_at(self, root)       # the owner's "N more": a person's word at that moment
        tail = 0
        thread = self.thread(root, who)
        for x in reversed([x for x in thread if x["create_at"] <= p["create_at"] and not x.get("type")
                           and not attest.is_edge_post(x, self.ctx.edge_id())]):
            if x["create_at"] > since and self.role(x["user_id"]) == "peer" and not self.owner_touched(x, thread):
                tail += 1
            else:
                break
        self.loop_tail = tail
        if tail > LOOP_LIMIT:
            loopcard.trip(self, p, who, root)
            return True
        if tail >= LOOP_LIMIT - 1:
            loopcard.ahead(self, p, who, root, tail)    # the card in advance; the post itself goes on
        else:
            loopcard.lift(self, root)        # a chain under the limit: whatever broke it, the pause is over
        return False

    # ── reactions ──────────────────────────────────────────────────────────────────────────────────────────────────
    def reaction_target(self, p: dict, who: str) -> Optional[str]:
        """Whose reaction: the session that wrote the post (``props.agent``, when it posts with this bot), the thread's
        session by THREAD_ROUTE, else the role itself; on the relay — only the session of ``props.agent``."""
        agent = (p.get("props") or {}).get("agent")
        if who == self.relay:
            return agent if agent and connections.admitted(self.c, agent) else None
        if not p.get("root_id"):
            route = connections.thread_route(self.c, who, p["id"])
            if route:
                return route
        if agent and connections.admitted(self.c, agent) and connections.bot(self.c, agent) == self.bots.get(who):
            return agent
        return (connections.thread_route(self.c, who, p["root_id"]) if p.get("root_id") else None) or who

    def on_reactions(self, p: dict, who: str, st: dict, ch: dict, mentioned: bool = False) -> None:
        mine = {r["emoji_name"] for r in (p.get("metadata") or {}).get("reactions") or [] if r.get("user_id") == self.owner}
        seen = set(st.setdefault("rx", {}).get(p["id"], []))
        if not mine - seen:
            return
        if mentioned:
            to = connections.thread_route(self.c, who, p.get("root_id") or p["id"]) or who
        else:
            to = self.reaction_target(p, who)
        if not to:
            return
        text = (p.get("message") or "").split("\n")[0][:120]
        chn = "dm" if ch.get("type") == "D" else ch.get("name", "")
        whose = "a post that mentions you" if mentioned else "your post"
        for e in sorted(mine - seen):
            mean = MEANING.get(e, "")
            self.put(to, f":{e}:{' — ' + mean if mean else ''} on {whose} “{text}”", sender=self.user(self.owner)["username"],
                     kind="reaction", role="owner", channel=chn, thread=p.get("root_id") or p["id"], post=p["id"])
            log(f"[{self.name}] {to} ← owner's :{e}: on {p['id'][:6]}")
        st["rx"][p["id"]] = sorted(mine | seen)
        if len(st["rx"]) > 500:
            st["rx"] = dict(list(st["rx"].items())[-500:])

    # ── command posts (commands spec, the bridge side) ─────────────────────────────────────────────────────────────
    def _commands_save(self) -> None:
        self.commands["done"] = self.commands["done"][-1000:]
        jsave(self.commands_path, self.commands)

    def command_key(self, payload: dict) -> Optional[str]:
        """The owner's key that must have signed the command: EDGE_SECRET (and its id EDGE_KEY_ID when the post has kid)."""
        return commands.owner_secret(self.c, payload)

    def on_command(self, p: dict, who: str) -> None:
        payload = (p.get("props") or {}).get(P("command")) or {}
        if p["id"] in self.commands["done"] or p["id"] in self.commands["asked"].values():
            return
        if payload.get("bot") != self.ids.get(who):
            return                                       # meant for another bot (seen in a shared DM) — not ours
        if not self.ctx.edge_id() or p.get("user_id") != self.ctx.edge:
            # only the edge account writes command posts: a bot's own post with a signature it could read proves nothing;
            # no reply goes into the thread — a steerable session gets no free probe
            self.commands["done"].append(p["id"])
            self._commands_save()
            self.trace_post("not-routed", p, who, "command-not-from-edge", "", {"type": "D"},
                            why="a command post not authored by the edge account (EDGE_ACCOUNT)"
                                if self.ctx.edge else "no EDGE_ACCOUNT resolved for this connection")
            log(f"[{self.name}] {who}: command post {p['id'][:6]} not from the edge account — ignored")
            return
        key = self.command_key(payload)
        if not key or not commands.verify(payload, key):
            self.commands["done"].append(p["id"])
            self._commands_save()
            log(f"[{self.name}] {who}: command post {p['id'][:6]} with a wrong key — ignored")
            return
        age_s = time.time() - (payload.get("at") or 0) / 1000
        cmd = commands.subcommands(str(payload.get("name") or "")).get(str(payload.get("sub") or ""))
        if age_s > commands.COMMAND_TTL_S and not (cmd and cmd.stale == "run"):
            self.ask_stale(p, who, payload, age_s)
            return
        self.run_command(p, who, payload)

    def run_command(self, p: dict, who: str, payload: dict) -> None:
        self.commands["done"].append(p["id"])
        self._commands_save()
        name, sub, args = payload.get("name") or "", payload.get("sub") or "", list(payload.get("args") or [])
        cmd = commands.subcommands(name).get(sub)
        caller = payload.get("caller") or {}
        if not cmd or cmd.kind == "edge":
            self.reply(p, f"`/{name} {sub}` is not a bridge or session command here.", who)
            return
        role = who
        ri = cmd.role_index(args)
        if ri is not None:
            if len(args) <= ri:
                self.reply(p, f"`/{name} {sub}`: which role?", who)
                return
            role = args[ri]
            if role == self.handle.get(who):
                role = who                               # the bot named by its username (a co-owner's way to it)
            if connections.bot_role(self.c, role) != who and role != who:
                self.reply(p, f"@{self.handle[who]} is not the bot of role {role}.", who)
                return
        crole = self.role(caller.get("id") or "", role)
        if crole == "bot":
            crole = "peer"
        if crole not in cmd.who:
            self.reply(p, f"`/{name} {sub}` is not open to you.", who)
            log(f"[{self.name}] /{name} {sub} by @{caller.get('username')} ({crole}) — refused")
            return
        if cmd.kind == "session":
            rest = [a for i, a in enumerate(args) if i != ri]
            text = f"/{name} {sub} " + " ".join(rest)
            self.put(role, text.strip(), sender=caller.get("username") or "", kind="command", role=crole,
                     channel="dm", thread=payload.get("root_id") or p["id"], post=p["id"])
            self.react(p["id"], receipt(role), who)
            log(f"[{self.name}] {role} ← /{name} {sub} from @{caller.get('username')} ({crole})")
            return
        fn = BRIDGE_COMMANDS.get((name, sub))
        try:
            out = fn(self, role, dict(payload, post_id=p["id"], post_at=p.get("create_at")), crole) if fn \
                else f"`/{name} {sub}` is not available on this bridge."
        except Exception as e:
            log(f"[{self.name}] /{name} {sub}: {type(e).__name__}: {e}")
            out = commands.FAILED
        self.reply(p, out, who)

    def ask_stale(self, p: dict, who: str, payload: dict, age_s: float) -> None:
        """A command older than COMMAND_TTL is not run silently: the caller is asked in the post's thread."""
        from . import post as postmod
        caller = (payload.get("caller") or {}).get("username") or ""
        shown = " ".join([f"/{payload.get('name')}", payload.get("sub") or ""] + list(payload.get("args") or []))
        mins = int(age_s // 60)
        spec = {"context": f"`{shown.strip()}` is {mins} min old", "parts": [
            {"title": "still needed?", "text": "", "options": ["yes, run it", "no, drop it"]}]}
        try:
            poster = postmod.Poster(who, via=self.name, warn=lambda m: None)
            poster.ask(spec, to=caller, thread=p["id"], sink=COMMAND_SINK)
            q = askstore.open_asks(who)[-1]["q"]
        except Exception as e:
            log(f"[{self.name}] stale command {p['id'][:6]}: not asked ({e})")
            return
        self.commands["asked"][q] = p["id"]
        self._commands_save()
        log(f"[{self.name}] stale command {p['id'][:6]} ({mins} min) — asked @{caller}")

    def on_command_answer(self, p: dict, who: str) -> None:
        props = p.get("props") or {}
        q = props.get(P("question"))
        cmd_post = self.commands["asked"].get(q)
        if not cmd_post or (askstore.asks(who).get(q) or {}).get("post") != p["id"]:
            return                  # not the post this question was asked in: a bot may put any id into its props
        cp = self.api("GET", f"/posts/{cmd_post}", who=who)
        if not self.ctx.edge_id() or cp.get("user_id") != self.ctx.edge:
            return
        payload = (cp.get("props") or {}).get(P("command")) or {}
        caller = (payload.get("caller") or {}).get("id")
        for a in self.ctx.presses(p["id"], who):
            if a.get("kind") != "answer" or not caller or a.get("user_id") != caller:
                continue                                # only the caller's press, through the edge's record, counts
            del self.commands["asked"][q]
            askstore.ask_record(who, {"q": q, "state": "answered"})
            if a.get("option") == 1:
                self.run_command(cp, who, payload)
            else:
                self.commands["done"].append(cmd_post)
                self._commands_save()
                self.reply(cp, "Dropped.", who)
            return

    # ── "not delivered" ────────────────────────────────────────────────────────────────────────────────────────────
    def exists(self, username: str) -> bool:
        try:
            self.api("GET", f"/users/username/{username}")
            return True
        except urllib.error.HTTPError as e:
            return e.code != 404
        except Exception:
            return True

    def expects_agent(self, p: dict, ch: dict) -> bool:
        if ch.get("type") == "D":
            return True
        return not p.get("root_id") and any(r["cond"] == "top" and r["chan"] == ch.get("name") for r in self.rules())

    def warn_unrouted(self) -> None:
        """An owner's post that reached no inbox — ⚠️ instead of silence; the verdict waits for a full pass of all bots
        that ended after the post was seen."""
        for pid, u in list(self.unrouted.items()):
            if u["hit"] or pid in self.delivered:
                del self.unrouted[pid]
                continue
            if u["passes"] < 1 or u.get("at", 0) > self.full_end:
                u["passes"] += 1
                continue
            p = u["p"]
            del self.unrouted[pid]
            named = mentions(p) - set(self.handle.values()) - {self.c.get("OWNER")}
            stray = sorted(n for n in named if not self.exists(n))
            if not stray and (named or not u.get("expect")):
                continue          # addressed to people or other bots, or a people's channel — not a miss
            who = u["who"]
            self.trace_post("not-routed", p, who, "unknown-addressee" if stray else "no-rule", "owner",
                            why=(f"mentions {', '.join('@' + n for n in stray)}, not in this chat" if stray
                                 else f"no routing rule matched for {who} where an agent was expected"))
            if who not in self.bots:
                continue
            self.react(pid, "warning", who)
            if stray:
                msg = (f"⚠️ not delivered: {', '.join('@' + n for n in stray)} — not in this chat (agents: "
                       f"{', '.join(sorted(self.handle.values()))})")
                try:
                    self.reply(p, msg, who)
                except Exception as e:
                    log(f"[{self.name}] ⚠️ reply on {pid[:6]}: {e}")
            log(f"[{self.name}] post {pid[:6]}: nobody ⚠️ {' '.join(stray)}")
        jsave(self.unrouted_path, self.unrouted)
        cut = time.time() - DELIVERED_S
        self.delivered = {k: v for k, v in self.delivered.items() if v > cut}
        jsave(self.delivered_path, self.delivered)

    # ── relay ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def on_relay(self, p: dict, who: str, role: str, ch: dict) -> None:
        """The relay's channel: only its DM with the owner; a reply in a thread — to the session of the root."""
        if ch.get("type") != "D" or self.owner not in (ch.get("name") or "").split("__") or role != "owner":
            return
        root = p.get("root_id")
        top = next((x for x in self.thread(root, who) if x["id"] == root), None) if root else None
        to = (top.get("props") or {}).get("agent") if top and top["user_id"] == self.ids[who] \
            and (top.get("props") or {}).get("relay") == who else None
        self.delivered[p["id"]] = time.time()
        if not to or not connections.admitted(self.c, to):
            self.reply(p, "↪️ the relay does not know which session this is for: reply in the thread of that session's "
                          "post (“from session <name>”)", who)
            return
        self.put(to, (p.get("message") or "") + mattermost.describe(p, lambda m, q: self.api(m, q, who=who)),
                 sender=self.user(p["user_id"])["username"], kind="message", role=role, channel="dm", thread=root,
                 post=p["id"])
        self.react(p["id"], receipt(to), who)
        self.trace_post("routed", p, who, "relay", role, ch, to=to, why=f"the relay's thread belongs to {to}")
        log(f"[{self.name}] {who} → {to} ← @{self.user(p['user_id'])['username']} (relay, thread {root[:6]})")

    # ── the pass ───────────────────────────────────────────────────────────────────────────────────────────────────
    def once(self, only: Optional[Set[str]] = None) -> None:
        """A pass over the bots' posts (``only`` — just these: a websocket event came for them; None — all)."""
        self.threads, self.roots = {}, {}
        for who in self.bots:
            if only is not None and who not in only:
                continue
            try:
                self.pass_bot(who)
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    self.refused[who] = f"HTTP {e.code}"
                log(f"[{self.name}] {who}: pass failed: {type(e).__name__}: {e} — retrying on the next pass")
            except Exception as e:
                # one bot's failure costs that bot this pass only — the others, the warnings and the heartbeat run
                log(f"[{self.name}] {who}: pass failed: {type(e).__name__}: {e} — retrying on the next pass")
        if only is None:
            self.full_end = time.time()
            self.check_refused()
        self.warn_unrouted()
        for fn in list(TICK_HOOKS):
            try:
                fn(self)
            except Exception as e:
                log(f"[{self.name}] tick hook {getattr(fn, '__name__', fn)}: {e}")
        self.heartbeat()

    def check_refused(self) -> None:
        """Several role tokens refused at once is not several dead bots — it is the server refusing every token
        (an ``EnableUserAccessTokens`` flip on Mattermost 11+ kills them for good). Post once per episode, not
        once per pass; ``AIMOST_401_ALERT_ROLES`` and ``AIMOST_401_ALERT_COOLDOWN_S`` retune it."""
        if len(self.refused) < int(os.environ.get("AIMOST_401_ALERT_ROLES", "3")):
            return
        if time.time() - self.alerted_ts < float(os.environ.get("AIMOST_401_ALERT_COOLDOWN_S", "3600")):
            return
        self.alerted_ts = time.time()
        alert_refused(self.name, self.c.get("URL", ""), self.refused)

    def pass_bot(self, who: str) -> None:
        sp = state_dir() / f"{self.name}.{who}.json"
        st = jload(sp, {"since": int(time.time() * 1000), "seen": []})
        posts, chans = [], {}
        for ch in self.api("GET", f"/users/{self.ids[who]}/channels", who=who):
            chans[ch["id"]] = ch
            r = self.api("GET", f"/channels/{ch['id']}/posts?since={st['since']}", who=who)
            posts += [r["posts"][i] for i in r.get("order", [])]
        base = st["since"]        # the previous pass's boundary: a post created later is new for this bot
        for p in sorted(posts, key=lambda x: x.get("update_at", x["create_at"])):
            ver = f"{p['id']}:{p.get('update_at', p['create_at'])}"
            if ver in st["seen"] or p.get("delete_at"):
                continue
            st["seen"].append(ver)
            st["since"] = max(st["since"], p.get("update_at", p["create_at"]))
            try:
                self.on_post(p, who, st, chans.get(p["channel_id"], {}), base)
            except Exception as e:
                log(f"[{self.name}] {who}: post {p['id'][:6]}: {type(e).__name__}: {e}")
        st["seen"] = st["seen"][-2000:]
        jsave(sp, st)

    def on_confirm_press(self, post_id: str, who: str) -> None:
        """A press on a confirmation card of this bot that ``aimost confirm`` no longer waits for: the event and the mark
        (authority spec). Never raises."""
        if not post_id:
            return
        try:
            for cid in confirm.late_presses(self.c, who, lambda m, path, b=None: self.api(m, path, b, who=who), post_id,
                                            waiting.put_event):
                log(f"[{self.name}] {who}: a press on confirmation {cid} → the inbox")
        except Exception as e:
            log(f"[{self.name}] {who}: a press on confirmation card {post_id[:6]} not read: {e}")

    def expire_confirmations(self) -> None:
        """The confirmation cards of this connection's bots past their life with no outcome: a press read first, else
        the card closed as expired (authority spec). Never raises."""
        for who in list(self.bots):
            try:
                for cid in confirm.expire_pending(self.c, who, lambda m, path, b=None, w=who: self.api(m, path, b, who=w),
                                                  waiting.put_event, log=lambda m, w=who: log(f"[{self.name}] {w}: {m}")):
                    log(f"[{self.name}] {who}: confirmation {cid} settled at the end of its life")
            except Exception as e:
                log(f"[{self.name}] {who}: confirmations at the end of their life not read: {e}")

    def on_post(self, p: dict, who: str, st: dict, ch: dict, base: int) -> None:
        props = p.get("props") or {}
        edge = self.ctx.edge_id()
        if attest.is_press_post(p, edge):
            rec = props[attest.PRESS]
            if rec.get("kind") == "confirm" and rec.get("requester") == self.ids[who]:
                self.on_confirm_press(str(rec.get("post") or ""), who)
            if rec.get("kind") == "question" and rec.get("requester") == self.ids[who]:
                # the "❓" button leaves a record and no change of the card: the card is read for it
                try:
                    waiting.on_post(self.c, self.api("GET", f"/posts/{rec.get('post')}", who=who), who, force=True)
                except Exception as e:
                    log(f"[{self.name}] {who}: a question about card {str(rec.get('post'))[:6]} not read: {e}")
            return                       # the edge's record of a press (read by the readers of presses), not a message
        if attest.is_status_post(p, edge):
            return                       # the edge's status line of an admin request (read by the asking bot), not a message
        card = attest.card_of(p, edge)
        if card:
            # a card the edge drew: its requester's own question or confirmation, never a message to any role; one that
            # names another bot is not ours
            if card["requester"] == self.ids[who] and card.get("kind") in ("ask", "confirm"):
                sink = (props.get(P("ask")) or {}).get("sink") if props.get(P("answers")) else None
                if (props.get(P("ask")) or {}).get("sink") == loopcard.SINK:
                    sink = loopcard.SINK             # its "🚫 Decline" closes the card without an answer
                if sink == COMMAND_SINK:
                    self.on_command_answer(p, who)
                elif sink == prefixsuggest.SINK:
                    prefixsuggest.on_answer(self, p, who)
                elif sink == loopcard.SINK:
                    loopcard.on_answer(self, p, who)
                else:
                    waiting.on_post(self.c, p, who)
                if card.get("kind") == "confirm":
                    self.on_confirm_press(p["id"], who)      # a record kept in the card itself (EDGE_PRESS_POSTS off)
                for fn in list(POST_HOOKS):
                    try:
                        fn(self, p, who)
                    except Exception as e:
                        log(f"[{self.name}] post hook {getattr(fn, '__name__', fn)}: {e}")
                if p.get("update_at", p["create_at"]) != p["create_at"]:
                    self.on_reactions(p, who, st, ch)      # the owner's reaction on the card, as on any post of the bot's
            return
        own_bot = p.get("user_id") in self.ids.values()
        if not own_bot:
            props = {k: v for k, v in props.items() if k not in MARK_PROPS}
        else:
            sink = (props.get(P("ask")) or {}).get("sink") if props.get(P("answers")) else None
            if sink == COMMAND_SINK:
                self.on_command_answer(p, who)       # "the command is old — still needed?"
            elif sink == prefixsuggest.SINK:
                prefixsuggest.on_answer(self, p, who)    # the prefix rename card: the owner's press only
            elif sink == loopcard.SINK:
                loopcard.on_answer(self, p, who)         # the loop guard's card: the owner's press only
            else:
                waiting.on_post(self.c, p, who)      # answers, "not relevant", snoozes, discussions
            for fn in list(POST_HOOKS):
                try:
                    fn(self, p, who)
                except Exception as e:
                    log(f"[{self.name}] post hook {getattr(fn, '__name__', fn)}: {e}")
        if props.get(P("command")) and ch.get("type") == "D":
            self.on_command(p, who)
            return
        if p.get("update_at", p["create_at"]) != p["create_at"]:
            if p["user_id"] == self.ids[who]:
                self.on_reactions(p, who, st, ch)
            elif who != self.relay and self.role(p["user_id"], who) == "peer" and self.handle[who] in mentions(p):
                self.on_reactions(p, who, st, ch, mentioned=True)
        # new or edit: "new" is created after the previous pass — update_at also moves on another bot's reaction.
        # An edit that ADDED a mention of this role is a message, once per post and role.
        self.loop_note(p)
        got = st.setdefault("got", [])
        edit_mention = p["create_at"] <= base and p.get("edit_at") and p["id"] not in got \
            and self.handle[who] in mentions(p)
        if p.get("type") or p["user_id"] == self.ids[who] or props.get("from_webhook") == "true" \
                or props.get(activity.PROGRESS_PROP) or (p["create_at"] <= base and not edit_mention):
            return
        role = self.role(p["user_id"], who)
        if role == "bot":
            role = self.foreign_bot(p, who)
            if not role:
                return
        if who == self.relay:
            self.on_relay(p, who, role, ch)
            return
        why = self.relevant(p, who, ch)
        if why:
            self.delivered[p["id"]] = time.time()
        if role == "owner" and p["id"] not in self.delivered:
            u = self.unrouted.setdefault(p["id"], {"p": p, "hit": False, "passes": 0, "who": who, "expect": False,
                                                   "at": time.time()})
            u["expect"] = u.get("expect") or self.expects_agent(p, ch)
        if not why:
            self.trace_not_routed(p, who, role, ch)
            return
        if self.edge_paused(p, who):
            self.trace_post("not-routed", p, who, "edge-paused", role, ch, why=f"the edge paused the thread for {who}")
            return
        if self.loop_guard(p, who, ch):
            loopcard.hold(self, p["root_id"], p["id"], who, role, "dm" if ch.get("type") == "D" else ch.get("name", ""))
            self.trace_post("not-routed", p, who, "loop-guard", role, ch,
                            why=f"more than {LOOP_LIMIT} agent posts in a row in the thread, no person in between")
            return
        chn = "dm" if ch.get("type") == "D" else ch.get("name", "")
        to = connections.thread_route(self.c, who, p.get("root_id") or "") or who
        warn = loopcard.warning(getattr(self.ctx, "owner_login", "") or self.c.get("OWNER", "")) \
            if role == "peer" and getattr(self, "loop_tail", 0) == LOOP_LIMIT else ""
        self.put(to, (p.get("message") or "") + mattermost.describe(p, lambda m, q: self.api(m, q, who=who)) + warn,
                 sender=self.user(p["user_id"])["username"], kind="message", role=role, channel=chn,
                 thread=p.get("root_id") or p["id"], post=p["id"],
                 extra={"trusted_bot": True} if self.trusted_bot(p["user_id"]) else None)
        self.trace_post("routed", p, who, why, role, ch, to=to, why=f"rule {why} matched for {who}")
        self.react(p["id"], receipt(to), who)
        got.append(p["id"])
        st["got"] = got[-500:]
        log(f"[{self.name}] {to if to == who else who + ' → ' + to} ← @{self.user(p['user_id'])['username']} "
            f"({role}, {why}{', edit' if edit_mention else ''}, {chn})")

    def release_held(self, h: dict) -> None:
        """Hand over a post the loop guard stopped, once the owner let the thread go on (``loopcard``)."""
        who = h["who"]
        p = self.api("GET", f"/posts/{h['post']}", who=who)
        if self.edge_paused(p, who):
            return                           # the edge has paused the thread since: its mark wins
        to = connections.thread_route(self.c, who, p.get("root_id") or "") or who
        self.put(to, (p.get("message") or "") + mattermost.describe(p, lambda m, q: self.api(m, q, who=who)),
                 sender=self.user(p["user_id"])["username"], kind="message", role=h.get("role") or "peer",
                 channel=h.get("channel") or "", thread=p.get("root_id") or p["id"], post=p["id"],
                 extra={"trusted_bot": True} if self.trusted_bot(p["user_id"]) else None)
        self.react(p["id"], receipt(to), who)

    def trace_not_routed(self, p: dict, who: str, role: str, ch: dict) -> None:
        """``relevant`` found no route: record it where the code can tell why cheaply — a muted thread, or a post that names
        this role's bot and still matched no rule. Talk nobody expected an agent to get leaves nothing; an owner's post
        where an agent was expected is judged later, once a full pass has seen it (``warn_unrouted``)."""
        try:
            root = p.get("root_id")
            if root and root in thread_subs(who)["mute"]:
                self.trace_post("not-routed", p, who, "muted", role, ch, why=f"the thread is muted by {who}")
            elif self.handle[who] in mentions(p):
                self.trace_post("not-routed", p, who, "no-rule", role, ch,
                                why=f"the post names @{self.handle[who]} and no routing rule matched")
        except Exception:
            pass

    # ── heartbeat ──────────────────────────────────────────────────────────────────────────────────────────────────
    def heartbeat(self, force: bool = False) -> None:
        """Once a minute per role bot: state, unread count, last chat turn (the edge reads it, status spec)."""
        if not force and time.time() - self.beat_at < HEARTBEAT_S:
            return
        self.beat_at = time.time()
        shown = jload(activity.activity_dir() / "status.json", {})
        spec = self.c.get("HOURS", "")
        tz = hours.tz_minutes()
        for who, tok in self.bots.items():
            if who == self.relay:
                continue
            emoji = (shown.get(f"{self.name}:{who}") or [""])[0]
            state = {"hammer": "running", "raised_hand": "waiting", "black_circle": "not running"}.get(emoji, "idle")
            t = activity.turn(who)
            st = paths.state_dir()
            open_, nxt, errs = hours.is_open(spec, who, st)
            for e in errs:
                if e not in self.hours_warned:
                    self.hours_warned.add(e)
                    log(f"[{self.name}] HOURS: {e} — the line is ignored, the role stays open")
            try:
                heartbeat.write(self.c, tok, who, state, inbox.Inbox(who).count(),
                                int(t["since"] * 1000) if t and t.get("since") else None,
                                hours={"open": open_, "next_open": nxt, "until": hours.exception_until(st, who)}, tz=tz,
                                confirmers=sorted(self.confirm_ids(who)))
            except Exception as e:
                log(f"[{self.name}] {who}: heartbeat: {e}")

    def confirm_ids(self, who: str) -> Set[str]:
        """Chat ids of the owner, the role's co-owners and confirmers (OWNER, CO_OWNERS, CONFIRMERS); a login the server
        does not answer for is left out, and the next beat reads it again."""
        try:
            return set(self.ctx.owner_ids(who)) | set(self.ctx.ids_of(connections.confirmers(self.c, who)))
        except Exception:
            return set()                 # the edge then routes a /merge naming the role only from the bot's owner


# ── built-in bridge commands ───────────────────────────────────────────────────────────────────────────────────────────
def _subscribe(cmd: str):
    def run(link: Link, role: str, payload: dict, caller_role: str) -> str:
        thread = payload.get("root_id") or ""
        if not thread:
            return f"`/agent {cmd}` works inside a thread — call it there."
        inbox.Inbox(role).subscribe(cmd, thread)
        return (f"{role} is muted in that thread (a mention still reaches it)." if cmd == "mute"
                else f"{role} follows that thread again.")
    return run


def _mode(link: "Link", role: str, payload: dict, caller_role: str) -> str:
    """``/agent mode <role> [cli|chat|auto]`` — as ``aimost inbox mode``; a background session is never set to cli."""
    args = [a for a in (payload.get("args") or [])[1:] if a]
    if args:
        value = args[0]
        if value not in ("cli", "chat", "auto"):
            return "mode is cli, chat or auto: `/agent mode <role> cli|chat|auto`."
        if value == "cli":
            from . import dispatch
            reason = dispatch.cli_refusal(role)
            if reason:
                return reason
        inbox.set_mode(role, value)
    from . import dispatch
    return f"{role}: {inbox.mode_line(role, background=dispatch.is_background(role))}"


def _hours(link: "Link", role: str, payload: dict, caller_role: str) -> str:
    """``/agent hours [<role> [on | off [6h|90m|until HH:MM]]]`` — the same as ``aimost hours``; run_command already
    let only the owner through."""
    args = [a for a in (payload.get("args") or []) if a]
    target = role
    if args and args[0] not in ("on", "off"):
        target, args = args[0], args[1:]
    if target != role and not connections.bot_role(link.c, target):
        return f"role `{target}` is not on your bridge."
    st = paths.state_dir()
    if not args:
        return "\n".join(hours.status_line(link.c.get("HOURS", ""), w, st)
                         for w in sorted(set(link.bots) - {link.relay})) or "no role bots on this bridge"
    if args[0] == "off":
        until = hours.parse_term(args[1:])
        if until is None:
            return "a term? `off 6h`, `off 90m`, `off until 09:00` — or plain `off`, until 23:59 today."
        hours.set_exception(st, target, until, "chat")
        # the exception reopens the role right away: held events become visible and the dispatcher wakes the session
        return f"{target}: no schedule until {hours.fmt_when(until)}"
    if args[0] == "on":
        return f"{target}: schedule restored" if hours.clear_exception(st, target) \
            else f"{target}: no exception was in force"
    return "`/agent hours [<role> [on | off [6h|90m|until HH:MM]]]`."


def _remind(link: "Link", role: str, payload: dict, caller_role: str) -> str:
    """``/agent remind <role> <when> <text>`` and ``/agent remind rm <role> <id>`` (reminders spec): the owner and the
    role's co-owners only; the reminder weighs as their chat post and carries the connection and the thread — the
    command post itself when it was typed outside a thread, as for a session command."""
    from . import reminders
    if caller_role != "owner":
        return "`/agent remind` — only the owner and the role's co-owners set reminders."
    args = [a for a in (payload.get("args") or []) if a]
    when, text = reminders.split_when(args[1:])
    caller = payload.get("caller") or {}
    try:
        if args[:1] == ["rm"]:
            rid = args[2] if len(args) > 2 else ""
            return f"{role}: reminder {rid} removed" if rid and reminders.remove(role, rid) \
                else f"{role} has no reminder {rid or '(which id?)'}"
        r = reminders.add(role, when, text, str(caller.get("username") or caller.get("id") or "owner"), weight="owner",
                          via=str(getattr(link, "name", "") or ""),
                          thread=str(payload.get("root_id") or payload.get("post_id") or ""))
    except (reminders.RemindError, inbox.InboxError) as e:
        return f"Not set: {e}."
    return f"{role}: reminder {r['id']}, next {reminders.fmt(r['next'])}"


def _reminders(link: "Link", role: str, payload: dict, caller_role: str) -> str:
    """``/agent reminders [<role>]`` — a role's reminders; without a role, those of every role of the bridge the caller
    owns or co-owns."""
    from . import reminders
    args = [a for a in (payload.get("args") or []) if a]
    uid = str((payload.get("caller") or {}).get("id") or "")
    if args:
        targets = [role] if caller_role == "owner" else []
    else:
        targets = [w for w in sorted(set(link.bots) - {link.relay}) if link.role(uid, w) == "owner"]
    if not targets:
        return "`/agent reminders` — only the owner and the role's co-owners see reminders."
    try:
        out = [f"{w}  {reminders.line_of(r)}" for w in targets for r in reminders.items(w)]
    except reminders.RemindError as e:
        return f"Cannot list: {e}."
    return "\n".join(out) if out else f"no reminders for {', '.join(targets)}"


def _merge(link: "Link", role: str, payload: dict, caller_role: str) -> str:
    """``/merge <ref> [<role>]`` (commands spec): the owner, a co-owner or a confirmer of the role allows that one merge
    request. Refusals — an old command post (never the "still needed?" path), a caller without the right, a merge
    request merged or closed — write nothing; otherwise one confirmation mark whose record is the command post, and one
    ``answer`` event."""
    caller = payload.get("caller") or {}
    login, uid = str(caller.get("username") or caller.get("id") or "?"), str(caller.get("id") or "")
    now_ms = time.time() * 1000
    ttl = confirm.merge_ttl_s()
    at = min(float(payload.get("at") or 0), float(payload.get("post_at") or 0))
    if now_ms - at > ttl * 1000:
        return f"a /merge older than {confirm.ttl_words(ttl)} — type it again; nothing written."
    owners = set(link.ctx.owner_ids(role))
    if uid not in owners | set(link.ctx.ids_of(connections.confirmers(link.c, role))):
        return f"@{login} is not the owner, a co-owner or a confirmer of {role} — nothing written."
    args = [str(a) for a in payload.get("args") or []]
    ref = args[0] if args else ""
    if not confirm.MERGE_REF.fullmatch(ref):
        return f"`{ref}` is not `<repo>!<N>` or `<repo>#<N>` — nothing written."
    state = confirm.merge_state(ref, link.c)
    if state in ("merged", "closed"):
        return f"{ref} is already {state} — nothing to merge; nothing written."
    post_id = str(payload.get("post_id") or "")
    d = paths.marks_dir() / inbox.valid_name(role)
    for f in (sorted(d.glob("*.json")) if d.is_dir() else []):
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("record") == post_id:
                return f"merge {ref} is already allowed by this command."      # one command post — one mark, one event
        except (OSError, ValueError, AttributeError):
            continue
    cid = secrets.token_hex(4)
    confirm.save(role, {"id": cid, "kind": confirm.MERGE_KIND, "action": f"merge {ref}", "details": f"/merge by @{login}",
                        "by": login, "at": at / 1000, "used": False, "mrs": [ref], "merges": [ref], "commands": [],
                        "record": post_id, "post": post_id, "via": link.name, **({"life": ttl} if ttl > 0 else {})})
    draft = " (it is a draft)" if state == "draft" else ""
    waiting.put_event(role, f"merge {ref}{draft} allowed by @{login} with /merge — run it with `AIMOST_CONFIRM={cid}`",
                      sender=login, kind="answer", via=link.name, thread=str(payload.get("root_id") or post_id),
                      post=post_id, role="owner" if uid in owners else "person")
    checked = draft if state else " (its state was not checked: no plugin answers for it)"
    return f"merge {ref} allowed for {role}{checked} — the session merges it once, within {confirm.ttl_words(ttl)}."


BRIDGE_COMMANDS[("merge", "")] = _merge
BRIDGE_COMMANDS[("agent", "remind")] = _remind
BRIDGE_COMMANDS[("agent", "reminders")] = _reminders
BRIDGE_COMMANDS[("agent", "mode")] = _mode
BRIDGE_COMMANDS[("agent", "mute")] = _subscribe("mute")
BRIDGE_COMMANDS[("agent", "follow")] = _subscribe("follow")
BRIDGE_COMMANDS[("agent", "hours")] = _hours


# ── the daemon ─────────────────────────────────────────────────────────────────────────────────────────────────────────
class Wakeups:
    """Who should fetch posts: (connection, bot) from websocket events; one Event wakes the main loop."""

    def __init__(self):
        self.lock, self.ev, self.dirty = threading.Lock(), threading.Event(), {}

    def mark(self, conn: str, who: str) -> None:
        with self.lock:
            self.dirty.setdefault(conn, set()).add(who)
        self.ev.set()

    def take(self) -> Dict[str, Set[str]]:
        with self.lock:
            d, self.dirty = self.dirty, {}
        self.ev.clear()
        return d


_dead_attempts: Dict[str, int] = {}    # connection → consecutive starts where every token was refused


def alert_refused(name: str, url: str, refused: Dict[str, str]) -> None:
    """The tokens of ``name`` are refused — that connection cannot carry its own news: post from the default
    one when it lives, else from any live connection, into its ``ADMIN_CHANNEL``."""
    roles = ", ".join(f"`{r}` ({d})" for r, d in sorted(refused.items()))
    text = (f"🔐 aimost link: connection **{name}** ({url}) — {len(refused)} role tokens refused ({roles}): "
            "the bridge delivers nothing there. If the server flipped `ServiceSettings.EnableUserAccessTokens` "
            "off, its tokens are dead for good on Mattermost 11+: turn the flag back on, reissue each token "
            "(`mmctl token generate <bot> <desc>`), write them into `~/.config/aimost/bots/<connection>/<role>` "
            "(mode 600) and restart aimost-link.")
    default = connections.default_name()
    order = ([default] if default and default != name else []) + [n for n in sorted(connections.connections())
                                                                  if n != name]
    for cn in order:
        try:
            x = linkctx.context(connections.connections()[cn])
            if not x.bots:
                continue
            who = "admin" if "admin" in x.bots else sorted(x.bots)[0]
            team = x.api("GET", f"/teams/name/{urllib.parse.quote(x.c.get('TEAM', ''))}", who=who)["id"]
            chan = x.api("GET", f"/teams/{team}/channels/name/{x.c.get('ADMIN_CHANNEL') or 'admin-log'}",
                         who=who)["id"]
            x.api("POST", "/posts", {"channel_id": chan, "message": text}, who=who)
            log(f"[{name}] refused-tokens alert posted to ~{cn}")
            return
        except Exception as e:
            log(f"[{name}] alert via connection {cn}: {e}")
    log(f"[{name}] {len(refused)} refused tokens ({roles}) — no live connection to alert on")


def trace_excluded(c: Connection) -> None:
    """``excluded-role`` once per bridge start per role that has a token and is named in ``EXCLUDE``: its posts are never
    read by this bridge, which the owner could otherwise only find in the settings."""
    try:
        named = [x.strip() for x in c.get("EXCLUDE", "").split(",") if x.strip()]
        for role in sorted(set(named) & set(connections.bots(c))):
            trace.record("excluded-role", src="link", role=role, conn=c["NAME"],
                         why=f"{role} is named in EXCLUDE of the connection: its posts are not read by this bridge")
    except Exception:
        pass


def connect(pending: Dict[str, Connection]) -> List[Link]:
    """Connections that came up; the rest stay in ``pending`` for a retry — after a reboot the chat server may come up
    after the bridge."""
    out = []
    for name, c in list(pending.items()):
        try:
            x = Link(c)
            if x.bots:
                del pending[name]
                _dead_attempts.pop(name, None)
                out.append(x)
                trace_excluded(c)
                if x.ctx.dead:
                    log(f"[{name}] roles with refused tokens are skipped: "
                        + ", ".join(f"{r} ({d})" for r, d in x.ctx.dead.items()))
                log(f"connection {name} ({c.get('URL')}): {', '.join(x.bots)}")
            elif x.ctx.dead:
                at = _dead_attempts[name] = _dead_attempts.get(name, 0) + 1
                log(f"[{name}] every role token here is refused ("
                    + ", ".join(f"{r}: {d}" for r, d in x.ctx.dead.items())
                    + f") — retry in {RETRY_S:g} s; retired bots' leftovers go with `aimost bot rm <role> --forget`")
                if at == 2:    # one bad start is a bad moment; two in a row is the token-death outage
                    alert_refused(name, c.get("URL", ""), dict(x.ctx.dead))
            else:
                del pending[name]
                log(f"[{name}] no role bots — skipped")
        except SystemExit as e:
            del pending[name]
            log(str(e))
        except Exception as e:
            log(f"[{name}] did not come up: {e} — retry in {RETRY_S:g} s")
    return out


def watch(link: Link, wake: Wakeups) -> None:
    if os.environ.get("AIMOST_LINK_WS", "on") == "off":
        return
    for who, tok in link.bots.items():
        w = ws.Watcher(link.c["URL"], tok, lambda e, who=who: e in WAKE_EVENTS and wake.mark(link.name, who),
                       log=lambda m, who=who: log(f"[{link.name}] {who}: {m}"), name=f"ws-{link.name}-{who}")
        w.start()
        link.watchers.append(w)


def blind(link: Link) -> bool:
    """A bot without a live websocket: its events do not come, the connection is polled every tick."""
    return not all(getattr(w, "connected", False) for w in link.watchers)


def backfill(links: List[Link]) -> None:
    """Questions asked past the registry — once per connection at start, in a thread: on a busy server the walk over
    every bot's channels takes minutes, and the bridge must deliver meanwhile. A failure does not stop the bridge."""
    def run(x: Link) -> None:
        try:
            n = waiting.backfill(x.c)
            if n:
                log(f"[{x.name}] backfill: {n} question(s) into the registry")
        except Exception as e:
            log(f"[{x.name}] backfill failed: {e}")
    for x in links:
        threading.Thread(target=run, args=(x,), name=f"backfill-{x.name}", daemon=True).start()


def serve(once: bool = False, stop: Optional[threading.Event] = None) -> int:
    pending = dict(connections.connections())
    for c in pending.values():
        load_routes(c)                       # a broken routes file stops the bridge before the first pass
    links = connect(pending)
    if not once:
        backfill(links)
    if not links and not pending:
        log(f"no working connection with role bots in {paths.config_dir() / 'connections'}")
        return 1
    wake = Wakeups()
    use_ws = not once and os.environ.get("AIMOST_LINK_WS", "on") != "off"
    if use_ws:
        for x in links:
            watch(x, wake)
    retry_at, full_at = time.time() + RETRY_S, 0.0
    stop = stop or threading.Event()
    # the loop sleeps on the wake event; a stop must not wait out the tick
    threading.Thread(target=lambda: (stop.wait(), wake.ev.set()), name="link-stop", daemon=True).start()
    try:
        while not stop.is_set():
            if pending and time.time() >= retry_at:
                new = connect(pending)
                links += new
                retry_at = time.time() + RETRY_S
                backfill(new)
                if use_ws:
                    for x in new:
                        watch(x, wake)
            full = not use_ws or time.time() >= full_at
            dirty = wake.take()
            for x in links:
                if not full and x.name not in dirty and not blind(x):
                    continue
                try:
                    x.once(None if full or blind(x) else dirty[x.name])
                except Exception as e:
                    log(f"[{x.name}] pass failed: {e} — retry")
            if full:
                full_at = time.time() + FULL_S
            try:
                activity.tick()
            except Exception as e:
                log(f"activity tick: {e}")
            if once:
                break
            wake.ev.wait(EVERY_S)
    finally:
        for x in links:
            for w in x.watchers:
                w.stop()
    return 0
