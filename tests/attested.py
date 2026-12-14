"""A fake chat world for what the server attests: the owner ``ann`` (and the confirmer ``cathy``, and ``eve`` who is
nobody's), the role's bot, another bot that belongs to the same owner (the "rogue" session's), and the edge account
``edge`` — a bot here, as on a live installation. One connection ``t`` whose ``mattermost.api`` is the in-memory chat.

``press_record`` writes what the edge writes on a press (a post of the edge account in the pressed post's thread);
``claim`` writes what a bot may write by itself (the properties of its own post); ``confirmed`` builds a confirmation the
owner pressed: the post, the edge's record and the mark ``confirm.request`` would have saved."""

from __future__ import annotations

import json
import threading
import time
from typing import Optional, Sequence
from unittest import mock

import fakechat
import helpers  # noqa: F401  (sys.path)
import urllib.error
import urllib.parse

from aimost import askstore, attest, confirm, connections, linkctx, paths, waiting
from aimost import edge as edgemod
from aimost import mattermost as mm
from aimost.names import P

URL = "http://srv"
CARD, CARD_REQUEST = P("card"), P("card_request")


_WHO = threading.RLock()


class EdgeHook:
    """A real ``Edge`` standing behind the fake server's ``/commands/execute``, as the chat server calls the edge for
    ``/agent card``. Needs ``self.chat`` (a ``fakechat.Chat``), ``self.edge`` (the edge account's id) and ``self.tmp``."""

    def start_edge(self, **env) -> edgemod.Edge:
        """A real ``Edge`` acting as the edge account; the fake server's ``/commands/execute`` calls its ``/agent card``."""
        base = {"EDGE_BOT_TOKEN": "t", "EDGE_MASTER": "m4ster", "EDGE_PUBLIC": "edge:1",
                "EDGE_KEYS_FILE": str(self.tmp / "edge-data" / "edge-keys.json")}
        base.update(env)
        self.edge_log = []
        self.edge_obj = edgemod.Edge(env=base, call=self.as_edge, log=self.edge_log.append)
        self.commands_seen = []
        self.chat.commands_hook = self._execute
        return self.edge_obj

    def as_edge(self, method, path, body=None):
        with _WHO:                       # the fake server has one "current account": a call sets it and runs under the lock
            self.chat.me = self.edge
            return self.chat(method, path, body)

    def _execute(self, caller, body):
        self.commands_seen.append(dict(body, caller=caller))
        words = body["command"].lstrip("/").split(" ", 1)
        form = {"user_id": caller, "user_name": self.chat.users[caller]["username"], "team_id": body.get("team_id", ""),
                "channel_id": body["channel_id"], "root_id": body.get("root_id", ""), "text": words[1]}
        name = words[0]
        code, r = self.edge_obj.handle(f"/{name}?k={self.edge_obj.slash_key(name)}", urllib.parse.urlencode(form).encode())
        if code != 200:
            raise fakechat.err("/commands/execute", 500)
        return {"response_type": r.get("response_type"), "text": r["text"]}

    def edge_down(self) -> None:
        def down(caller, body):
            raise fakechat.err("/commands/execute", 500)
        self.chat.commands_hook = down

    def cards(self):
        """The posts of the edge account that carry a card."""
        return [p for p in self.chat.posts.values() if p["user_id"] == self.edge and (p["props"] or {}).get(CARD)]

    def requests(self):
        return [p for p in self.chat.posts.values() if (p["props"] or {}).get(CARD_REQUEST)]

    def buttons(self, post) -> dict:
        return {a["name"]: a["integration"]["context"] for att in post["props"].get("attachments") or []
                for a in att.get("actions") or []}

    def press_button(self, post, name: str, uid: Optional[str] = None):
        """What the chat server does on a click: the callback to the edge, with the context it holds for the button."""
        r = self.edge_obj.handle_action({"user_id": uid or self.ann, "post_id": post["id"], "trigger_id": "TRG",
                                         "context": self.buttons(self.chat.posts[post["id"]])[name]})
        return r



class ChatWorld(EdgeHook):
    """Mixin for an ``IsolatedTest``: ``self.chat_world(role)`` builds the world and patches ``mattermost.api``."""

    def chat_world(self, role: str = "deployer", env: str = "EDGE_ACCOUNT=edge\n", remember_edge: bool = True) -> None:
        self.role = role
        self.chat = fakechat.Chat()
        self.team = self.chat.team("t")
        self.ann, self.cathy, self.eve = (self.chat.user(n) for n in ("ann", "cathy", "eve"))
        self.bot = self.chat.user("ann-" + role, bot=True, owner=self.ann)
        self.rogue = self.chat.user("ann-rogue", bot=True, owner=self.ann)
        self.edge = self.chat.edge
        self.dm = self.chat.channel(self.team, "ann__bot", "D", {self.ann, self.bot})
        cfg = paths.config_dir()
        (cfg / "connections").mkdir(parents=True)
        (cfg / "bots" / "t").mkdir(parents=True)
        (cfg / "connections" / "t.env").write_text(
            f"URL={URL}\nTEAM=t\nOWNER=ann\nSESSIONS={role},rogue\nCONFIRMERS=*:cathy\n{env}")
        (cfg / "bots" / "t" / role).write_text("tok-" + role)
        (cfg / "bots" / "t" / "rogue").write_text("tok-rogue")
        self.tok = {"tok-" + role: self.bot, "tok-rogue": self.rogue, "tok-edge": self.edge}
        for p in (mock.patch.object(mm, "api", self._api),):
            p.start()
            self.addCleanup(p.stop)
        linkctx._ctx.clear()
        attest.forget()
        self.addCleanup(linkctx._ctx.clear)
        self.addCleanup(attest.forget)
        self.addCleanup(waiting._ctx.clear)
        if remember_edge:
            attest.remember_edge(self.conn(), self.edge)

    def _api(self, conn, method, path, body=None, token=None, timeout=None):
        with _WHO:                       # a confirmation waits in a thread while the test presses as another account
            if token in self.tok:
                self.chat.me = self.tok[token]
            if self.api_hook:
                self.api_hook(method, path)
            return self.chat(method, path, body)

    api_hook = None

    def conn(self) -> dict:
        return connections.connections()["t"]

    # ── what a bot can write ─────────────────────────────────────────────────────────────────────────────────────────
    def question(self, parts: int = 1, to: Sequence[str] = (), props: Optional[dict] = None, channel: str = "",
                 registry: bool = True, q: str = "ask-1", card: bool = True, ref: str = "") -> str:
        """A question post of the role's bot and — what ``aimost post --ask`` writes next to it — the role's own record of
        it (``registry=False``: a post nobody asked). Drawn by the edge account at the bot's request; ``card=False`` — drawn by the
        role's bot itself, which counts for nothing."""
        spec = {"parts": [{"title": f"p{i}", "text": "", "options": ["yes", "no"]} for i in range(1, parts + 1)]}
        if to:
            spec["to"] = list(to)
        pr = {"agent": self.role, P("question"): q, P("ask"): spec}
        pr.update(props or {})
        if card:
            pr[CARD] = {"kind": "ask", "q": q, "requester": self.bot, "request": "r-" + q, "agent": self.role,
                               "nonce": "n-" + q, "at": 1}
        pid = self.chat.post(channel or self.dm, self.edge if card else self.bot, "deploy?", props=pr)
        sink = (pr.get(P("ask")) or {}).get("sink")
        if registry:
            askstore.ask_record(self.role, {"q": q, "post": pid, "via": "t", "thread": pid, "at": 1, "title": "p1",
                                            "to": list(to) or ["ann"], "blocking": False, "state": "open",
                                            "hash": attest.text_hash("deploy?"),
                                            **({"sink": sink} if sink and not (props or {}).get("_no_sink") else {}),
                                            **({"ref": ref} if ref else {})})
        return pid

    def claim(self, pid: str, key: str, value: dict) -> dict:
        """A bot (or anyone with its token) patches its own post's properties — the server does not say who did."""
        post = self.chat.posts[pid]
        post["props"][key] = value
        post["update_at"] = post["update_at"] + 5
        return json.loads(json.dumps(post))

    # ── what the edge writes ─────────────────────────────────────────────────────────────────────────────────────────
    def press_record(self, pid: str, kind: str = "answer", uid: Optional[str] = None, author: Optional[str] = None,
                     created: Optional[int] = None, **fields) -> str:
        post = self.chat.posts[pid]
        uid = uid or self.ann
        rec = {"post": pid, "kind": kind, "user_id": uid, "by": self.chat.users[uid]["username"],
               "at": int(time.time() * 1000), "hash": attest.text_hash(post["message"]), "author": post["user_id"]}
        card = (post.get("props") or {}).get(CARD)
        if card:
            rec["requester"] = card["requester"]
        rec.update(fields)
        return self.chat.post(post["channel_id"], author or self.edge, "🔒 press recorded", root=post["root_id"] or pid,
                              props={attest.PRESS: rec}, at=created)

    def confirmed(self, cid: str, commands: Sequence[str] = (), merges: Sequence[str] = (), uid: Optional[str] = None,
                  author: Optional[str] = None, at: Optional[int] = None, answer: str = "yes", save: bool = True,
                  mark: Optional[dict] = None, role: Optional[str] = None, card: bool = True,
                  life: Optional[float] = None, **override) -> dict:
        """A confirmation card of the edge account (``card=False``: a post the role's bot drew itself), the edge's record of a
        press on it, and the mark ``request`` saves. The
        record carries what the edge reads from the server: the post's text without its rule line, the author, the block
        and the rule line. ``override`` changes record fields; ``mark`` changes the mark's."""
        spec = {"do": "deploy api", "why": "asked", "steps": ["one"], "keeps": "data", "rollback": "undo",
                "commands": list(commands), "merges": list(merges), "mrs": list(merges)}
        msg, _ = confirm.render_confirm_spec(cid, spec, [], self.role, "http://edge:1/action", {},
                                             life=confirm.TTL_S if life is None else life)
        props = {"agent": self.role, P("confirm_request"): cid}
        if card:                                    # drawn by the edge account at the bot's request
            props[CARD] = {"kind": "confirm", "id": cid, "requester": self.bot, "request": "r-" + cid,
                                  "agent": self.role, "nonce": "n-" + cid, "at": 1}
        pid = self.chat.post(self.dm, self.edge if card else self.bot, msg, props=props)
        body, rule = confirm.split_rule(msg)
        uid = uid or self.ann
        block = confirm.commands_list(body)
        fields = dict(id=cid, answer=answer, block=block, rule=rule, hash=attest.text_hash(body),
                      buttons=[["yes", "✅ Confirm"], ["no", "❌ Cancel"]])
        fields.update(override)
        rid = self.press_record(pid, "confirm", uid=uid, author=author, created=at, **fields)
        self.chat.posts[pid]["message"] = confirm.confirm_done(msg, {"answer": answer, "by": "x"})
        row = {"id": cid, "action": "deploy api", "details": "one", "by": "ann", "at": time.time(), "used": False,
               "mrs": list(merges), "merges": list(merges), "commands": list(commands), "record": rid, "post": pid,
               "via": "t", **({"life": life} if life is not None else {})}
        row.update(mark or {})
        if save:
            confirm.save(role or self.role, row)
        return {"post": pid, "record": rid, "mark": row}

    def merge_command(self, cid: str, ref: str = "web#3", args: Optional[Sequence[str]] = None,
                      caller: Optional[str] = None, author: Optional[str] = None, age_s: float = 0,
                      post_age_s: Optional[float] = None, bot: Optional[str] = None, secret: str = "s3",
                      name: str = "merge", mark: Optional[dict] = None, save: bool = True) -> dict:
        """A ``/merge`` command post the edge account writes (``author``: someone else's), signed with the owner's key
        ``secret`` (the connection's EDGE_SECRET must be it), and the mark the bridge writes for it."""
        from aimost import commands
        caller = caller or self.ann
        at = int((time.time() - age_s) * 1000)
        payload = {"name": name, "sub": "", "args": list(args if args is not None else [ref]),
                   "caller": {"id": caller, "username": self.chat.users[caller]["username"]}, "bot": bot or self.bot,
                   "team_id": self.team, "channel_id": self.dm, "root_id": "", "at": at}
        payload["sig"] = commands.sign(payload, secret)
        created = at if post_age_s is None else int((time.time() - post_age_s) * 1000)
        pid = self.chat.post(self.dm, author or self.edge, f"`/merge {ref}`", props={P("command"): payload}, at=created)
        row = {"id": cid, "kind": confirm.MERGE_KIND, "action": f"merge {ref}", "details": "/merge", "by": "ann",
               "at": time.time(), "used": False, "mrs": [ref], "merges": [ref], "commands": [], "record": pid,
               "post": pid, "via": "t"}
        row.update(mark or {})
        if save:
            confirm.save(self.role, row)
        return {"post": pid, "mark": row, "payload": payload}
