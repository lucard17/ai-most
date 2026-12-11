"""The edge against the disposable real Mattermost (edge and commands specs): a person presses a real button, Mattermost
calls the edge, the post's answers change; slash commands registered and executed by Mattermost itself.

Needs ``tests/integration/up.sh`` (which runs ``edge-up.sh``); skipped otherwise.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
import unittest
import urllib.parse
import urllib.request
import uuid
import json

import helpers  # noqa: F401  (sys.path)
from itenv import IT, requires_mattermost

from aimost import cardreq, commands, heartbeat, questions
from aimost import mattermost as mm

requires_edge = unittest.skipUnless(IT.get("AIMOST_IT_EDGE_URL"), "no edge in the test world (tests/integration/edge-up.sh)")


@requires_mattermost
@requires_edge
class RealEdge(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = {"NAME": "it", "URL": IT["AIMOST_IT_URL"]}
        cls.owner = IT["AIMOST_IT_TOKEN_OWNER"]
        cls.colleague = IT["AIMOST_IT_TOKEN_COLLEAGUE"]
        cls.bot = IT["AIMOST_IT_BOT_DEPLOYER"]
        cls.bot_id = IT["AIMOST_IT_BOT_ID_DEPLOYER"]
        cls.public = IT["AIMOST_IT_EDGE_PUBLIC"]
        cls.secret = IT["AIMOST_IT_EDGE_SECRET"]
        cls.slash_secret = IT["AIMOST_IT_EDGE_SLASH_SECRET"]
        ch = mm.api(cls.conn, "POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"], "name": "edge-" + uuid.uuid4().hex[:10],
                                                    "display_name": "edge test", "type": "O"}, token=cls.owner)
        cls.channel = ch["id"]
        for uid in (IT["AIMOST_IT_USER_ID_COLLEAGUE"], cls.bot_id):
            mm.api(cls.conn, "POST", f"/channels/{cls.channel}/members", {"user_id": uid}, token=cls.owner)

    def call(self, method, path, body=None, token=None):
        return mm.api(self.conn, method, path, body, token=token or self.bot)

    def ask(self, spec, auth=None):
        """What ``aimost post --ask`` does: the bot posts a card request and calls ``/agent card`` through Mattermost; the
        card that comes back is the edge account's."""
        payload = {"kind": "ask", "q": "ask-" + uuid.uuid4().hex[:8], "spec": spec, "to": spec.get("to") or ["owner"],
                   "mention": [], "ask_button": False}
        conn = {"NAME": "it", "URL": IT["AIMOST_IT_URL"], "TEAM": IT["AIMOST_IT_TEAM"]}
        card = cardreq.ask(lambda m, p, b=None: self.call(m, p, b), conn, IT["AIMOST_IT_EDGE_BOT_ID"], self.bot_id,
                           self.channel, payload, props={"agent": "deployer"})
        return self.call("GET", f"/posts/{card['id']}")

    def press(self, post, part, option, token):
        aid = f"p{part}o{option}"            # the server keeps action ids and hides the integration from clients
        return self.call("POST", f"/posts/{post['id']}/actions/{aid}", {}, token=token)

    def edge_slash(self, name, user_id, text):
        body = urllib.parse.urlencode({"user_id": user_id, "user_name": "?", "team_id": IT["AIMOST_IT_TEAM_ID"],
                                       "text": text}).encode()
        url = f"{IT['AIMOST_IT_EDGE_URL']}/{name}?k={commands.slash_key(self.slash_secret, name)}"
        with urllib.request.urlopen(urllib.request.Request(url, data=body), timeout=10) as r:
            return json.loads(r.read())["text"]

    def test_a_person_presses_a_button(self):
        spec = {"context": "deploy?", "to": ["owner"],
                "parts": [{"title": "now?", "text": "", "options": ["yes", "no"]},
                          {"title": "notify?", "text": "", "options": ["yes", "no"]}]}
        post = self.ask(spec, {"secret": self.secret})
        self.press(post, 1, 2, self.owner)                   # several questions: a press is a choice until 📨
        self.press(post, 2, 1, self.owner)
        got = self.call("GET", f"/posts/{post['id']}")
        self.assertNotIn("aimost_answers", got["props"])
        self.assertIn("All chosen", got["message"])
        # not the addressee: the edge answers ephemerally, the post does not change
        self.call("POST", f"/posts/{post['id']}/actions/send", {}, token=self.colleague)
        self.assertNotIn("aimost_answers", self.call("GET", f"/posts/{post['id']}")["props"])
        self.call("POST", f"/posts/{post['id']}/actions/send", {}, token=self.owner)
        got = self.call("GET", f"/posts/{post['id']}")
        a = got["props"]["aimost_answers"]["1"]
        self.assertEqual((a["option"], a["by"], a["user_id"]), (2, "owner", IT["AIMOST_IT_USER_ID_OWNER"]))
        self.assertEqual(got["props"]["aimost_ask"]["parts"], spec["parts"], "the spec survives the redraw")
        self.assertEqual(got["props"]["aimost_card"]["requester"], self.bot_id, "and so does who asked")
        # the press is also a post of the edge account in the thread of a channel the edge is not a member of (Q3), with the
        # user id of the server's callback; one record per sent part, under one batch
        th = self.call("GET", f"/posts/{post['id']}/thread")
        recs = sorted((x for x in th["posts"].values() if (x.get("props") or {}).get("aimost_press")),
                      key=lambda x: x["props"]["aimost_press"]["part"])
        self.assertEqual(len(recs), 2)
        rec = recs[0]
        self.assertEqual((rec["user_id"], rec["channel_id"], rec["root_id"]),
                         (IT["AIMOST_IT_EDGE_BOT_ID"], self.channel, post["id"]))
        self.assertEqual({k: rec["props"]["aimost_press"][k] for k in ("kind", "part", "option", "user_id", "author",
                                                                       "requester", "batch_parts")},
                         {"kind": "answer", "part": "1", "option": 2, "user_id": IT["AIMOST_IT_USER_ID_OWNER"],
                          "author": IT["AIMOST_IT_EDGE_BOT_ID"], "requester": self.bot_id, "batch_parts": ["1", "2"]})
        self.assertEqual(rec["props"]["aimost_press"]["batch"], recs[1]["props"]["aimost_press"]["batch"])
        members = [m["user_id"] for m in self.call("GET", f"/channels/{self.channel}/members", token=self.owner)]
        self.assertNotIn(IT["AIMOST_IT_EDGE_BOT_ID"], members, "the edge is not a member of that channel")

    def test_a_press_without_a_record_post(self):
        """EDGE_PRESS_POSTS=off on the real server: the record goes into the card, no post appears in its thread, and the
        edge's own write leaves the card pressable (an edge of this test's own, beside the stand's)."""
        import tempfile
        from aimost import attest, edge as edgemod, edgecards
        with tempfile.TemporaryDirectory() as td:
            e = edgemod.Edge(env={"EDGE_MM_URL": IT["AIMOST_IT_URL"], "EDGE_BOT_TOKEN": IT["AIMOST_IT_EDGE_TOKEN"],
                                  "EDGE_MASTER": IT["AIMOST_IT_EDGE_MASTER"], "EDGE_PUBLIC": self.public,
                                  "EDGE_KEYS_FILE": f"{td}/edge-keys.json", "EDGE_PRESS_POSTS": "off"})
            spec = {"context": "deploy?", "to": ["owner"],
                    "parts": [{"title": "now?", "text": "", "options": ["yes", "no"]},
                              {"title": "notify?", "text": "", "options": ["yes", "no"]}]}
            payload = {"kind": "ask", "q": "ask-" + uuid.uuid4().hex[:8], "spec": spec, "to": ["owner"], "mention": [],
                       "ask_button": False}
            req = self.call("POST", "/posts", {"channel_id": self.channel, "message": "card request",
                                               "props": {"agent": "deployer", attest.CARD_REQUEST: payload}})
            form = {"user_id": self.bot_id, "user_name": "deployer", "team_id": IT["AIMOST_IT_TEAM_ID"],
                    "channel_id": self.channel, "root_id": "", "text": f"card {req['id']}"}
            code, r = e.handle(f"/agent?k={e.slash_key('agent')}", urllib.parse.urlencode(form).encode())
            self.assertEqual(code, 200, r)
            card_id = r["text"].split()[-1]
            card = self.call("GET", f"/posts/{card_id}")
            nonce = card["props"]["aimost_card"]["nonce"]
            for ctx in ({"q": payload["q"], "part": 1, "option": 1}, {"q": payload["q"], "part": 2, "option": 1},
                        {"kind": "send", "q": payload["q"]}):     # two choices, then 📨 — the edge's own writes between
                ctx = dict(ctx, card=nonce)
                ctx["csig"] = edgecards.sign(e, ctx)
                code, r = e.handle_action({"user_id": IT["AIMOST_IT_USER_ID_OWNER"], "post_id": card_id,
                                           "trigger_id": "T", "context": ctx})
                self.assertEqual((code, r), (200, {}), ctx)
            th = self.call("GET", f"/posts/{card_id}/thread")
            self.assertEqual([x for x in th["posts"].values() if (x.get("props") or {}).get("aimost_press")], [],
                             "no record post")
            recs = attest.records(th["posts"].values(), IT["AIMOST_IT_EDGE_BOT_ID"], card_id)
            self.assertEqual([(r["record"], r["part"], r["user_id"]) for r in recs],
                             [(card_id + ":1", "1", IT["AIMOST_IT_USER_ID_OWNER"]),
                              (card_id + ":2", "2", IT["AIMOST_IT_USER_ID_OWNER"])])

    def test_a_card_a_bot_drew_is_not_pressed_on(self):
        from aimost import confirm
        spec = {"do": "restart", "why": "w", "steps": ["s"], "keeps": "k", "rollback": "r", "commands": [], "merges": []}
        cid = uuid.uuid4().hex[:8]
        msg, atts = confirm.render_confirm_spec(cid, spec, [], "deployer", questions.action_url({"EDGE_PUBLIC": self.public}),
                                                {"secret": self.secret})
        props = {"attachments": atts, "agent": "deployer", "aimost_confirm_request": cid}
        p = self.call("POST", "/posts", {"channel_id": self.channel, "message": msg, "props": props})
        self.call("POST", f"/posts/{p['id']}/actions/yes", {}, token=self.owner)      # the buttons are the bot's own
        th = self.call("GET", f"/posts/{p['id']}/thread")
        self.assertEqual([x for x in th["posts"].values() if (x.get("props") or {}).get("aimost_press")], [], "no record")
        self.assertNotIn("aimost_confirm", self.call("GET", f"/posts/{p['id']}")["props"])

    def register(self):
        env = dict(os.environ, PYTHONPATH=helpers.SRC, AIMOST_MM_TOKEN=self.owner, AIMOST_MM_URL=IT["AIMOST_IT_URL"],
                   EDGE_SLASH_SECRET=self.slash_secret, EDGE_PUBLIC=self.public, AIMOST_PLUGINS="health")
        r = subprocess.run([sys.executable, "-m", "aimost", "commands", "register", "--team", IT["AIMOST_IT_TEAM"], "--create"],
                           capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stderr)

    def execute(self, command, token, **extra):
        return self.call("POST", "/commands/execute", {"channel_id": self.channel, "team_id": IT["AIMOST_IT_TEAM_ID"],
                                                       "command": command, **extra}, token=token)

    def test_slash_commands_through_mattermost(self):
        self.register()
        self.register()                                       # idempotent: updates, no duplicates
        cmds = self.call("GET", f"/commands?team_id={IT['AIMOST_IT_TEAM_ID']}&custom_only=true", token=self.owner)
        # /admin and /user are not here: this test registers with AIMOST_PLUGINS=health; the stand's own /admin and /user
        # belong to edge-up.sh
        self.assertEqual(sorted(c["trigger"] for c in cmds if not c.get("delete_at") and c["trigger"] not in ("admin", "user")),
                         ["agent", "bot", "bot-token", "health", "merge", "post", "unfollow"])
        heartbeat.write(self.conn, self.bot, "deployer", "running", unread=3, last_turn=int(time.time() * 1000))
        edge_view = heartbeat.fetch(lambda m, p, b=None: self.call(m, p, b, token=self.owner), self.bot_id)
        self.assertEqual(edge_view["unread"], 3, "a bot writes its own heartbeat, an admin reads it")
        with self.assertRaises(mm.HTTPError):
            self.call("GET", f"/users/{self.bot_id}/preferences/{heartbeat.CATEGORY}", token=self.colleague)
        r = self.execute("/agent status deployer", self.owner)
        self.assertIn("@deployer — running · unread 3", r.get("text", ""), r)
        self.assertIn("s old_", r["text"])
        r = self.execute("/agent who", self.colleague)
        self.assertIn("not open to you", r.get("text", ""), r)

    def test_health_through_mattermost(self):
        """/health end to end: Mattermost calls the edge, the edge probes, the delayed answer comes back through the
        command's response_url as an ephemeral post the caller receives over the websocket."""
        from aimost import ws
        targets = {"stand": {"local": {"edge": {"url": "http://127.0.0.1:8767", "path": "/version", "rule": "http"},
                                       "chat": {"url": "http://app:8065", "path": "/api/v4/system/ping", "rule": "status"},
                                       "cache": None},
                             "far": {"api": {"url": "http://app:9", "path": "/health", "rule": "status"}}}}
        d = os.path.join(os.path.dirname(__file__), "integration", "health")
        os.makedirs(d, exist_ok=True)
        tmp = os.path.join(d, "targets.json.tmp")
        with open(tmp, "w") as f:
            json.dump(targets, f)
        os.replace(tmp, os.path.join(d, "targets.json"))
        self.register()
        sock = ws.WS(IT["AIMOST_IT_URL"], self.colleague, timeout=1)
        try:
            r = self.execute("/health stand", self.colleague)
            self.assertEqual(r.get("text"), "⏳ checking…", r)
            text, deadline = None, time.time() + 10
            while text is None and time.time() < deadline:
                try:
                    m = sock.recv()
                except Exception:
                    continue
                ev = json.loads(m) if m else {}
                if ev.get("event") == "ephemeral_message":
                    post = json.loads(ev["data"]["post"])
                    if post.get("channel_id") == self.channel and "STAND" in post.get("message", ""):
                        text = post["message"]
        finally:
            sock.close()
        self.assertIsNotNone(text, "no delayed answer over the websocket")
        self.assertEqual(text.split("\n")[0], "🔴 STAND: 1/2 ok · 🔴 1 failed · ⚪ 1 no probe · far — no link to contour")
        self.assertIn("| edge | 🟢 | — |", text)
        self.assertIn("| chat | 🔴 | — |", text, "the ping says OK, not ok: the status rule is exact")
        self.assertIn("| api | — | ❔ |", text)
        self.assertNotIn("8065", text)

    def test_session_command_becomes_a_signed_post(self):
        self.register()
        heartbeat.write(self.conn, self.bot, "deployer", "idle")
        root = self.call("POST", "/posts", {"channel_id": self.channel, "message": "thread root"})
        r = self.execute('/agent ask deployer "status of the release?"', self.colleague, root_id=root["id"],
                         parent_id=root["id"])
        self.assertEqual(r.get("text"), "Sent to @deployer.", r)
        dm = self.call("POST", "/channels/direct", [IT["AIMOST_IT_USER_ID_COLLEAGUE"], self.bot_id])
        posts = self.call("GET", f"/channels/{dm['id']}/posts?per_page=5")
        cmd_posts = [posts["posts"][i] for i in posts["order"] if "aimost_command" in posts["posts"][i].get("props", {})]
        self.assertTrue(cmd_posts, "a command post in the colleague's DM with the bot")
        p = cmd_posts[0]
        c = p["props"]["aimost_command"]
        self.assertEqual(p["user_id"], IT["AIMOST_IT_EDGE_BOT_ID"], "written by the edge's bot")
        self.assertEqual((c["sub"], c["args"], c["caller"]["id"]),
                         ("ask", ["deployer", "status of the release?"], IT["AIMOST_IT_USER_ID_COLLEAGUE"]))
        self.assertTrue(commands.verify(c, self.secret), "signed with the owner's (shared) key")
        self.assertEqual(c["root_id"], root["id"], "the thread the command was called in")

    def test_offline_watcher_marks_bot_and_answers(self):
        import tempfile
        from aimost import edge as edgemod, offline
        name = self.call("GET", f"/users/{self.bot_id}", token=self.owner)["username"]
        self.call("DELETE", f"/users/{self.bot_id}/status/custom", token=self.owner)
        stale = heartbeat.value("deployer", "idle", now_ms=int((time.time() - 400) * 1000))
        self.call("PUT", f"/users/{self.bot_id}/preferences",
                  [{"user_id": self.bot_id, "category": heartbeat.CATEGORY, "name": heartbeat.NAME, "value": stale}])
        p = self.call("POST", "/posts", {"channel_id": self.channel, "message": f"@{name} are you there"},
                      token=self.colleague)
        ignored = self.call("POST", "/posts", {"channel_id": self.channel, "message": "unaddressed chat"},
                            token=self.colleague)
        with tempfile.TemporaryDirectory() as td:
            e = edgemod.Edge(env={"EDGE_MM_URL": IT["AIMOST_IT_URL"], "EDGE_BOT_TOKEN": self.owner, "EDGE_DATA": td})
            w = offline.Watcher(e, every_s=9999)
            w.run()
            status = json.loads(self.call("GET", f"/users/{self.bot_id}", token=self.owner)["props"]["customStatus"])
            self.assertEqual(status["emoji"], "black_circle")
            self.assertTrue(status["text"].startswith("bridge offline since "), status["text"])
            answered = w._load(time.time())
            self.assertIn(p["id"], answered, "the person who mentioned the bot was told once")
            self.assertNotIn(ignored["id"], answered, "a post that did not address the bot is not answered")
            w.run()
            self.assertEqual(w._load(time.time()), answered, "the second round answers nobody twice")
            # back: a fresh heartbeat returns the bot to its bridge, and the watcher leaves the status alone
            heartbeat.write(self.conn, self.bot, "deployer", "idle")
            w.run()
            self.call("DELETE", f"/users/{self.bot_id}/status/custom", token=self.owner)


def connection_files(tmp, extra=""):
    """A connection ``it`` with the role ``deployer``'s bot and the edge account, as the bridge reads it."""
    cfg = tmp / "config"
    (cfg / "connections").mkdir(parents=True)
    (cfg / "bots" / "it").mkdir(parents=True)
    (cfg / "connections" / "it.env").write_text(
        f"URL={IT['AIMOST_IT_URL']}\nTEAM={IT['AIMOST_IT_TEAM']}\nOWNER=owner\nSESSIONS=deployer\n"
        f"EDGE_PUBLIC={IT['AIMOST_IT_EDGE_PUBLIC']}\nEDGE_SECRET={IT['AIMOST_IT_EDGE_SECRET']}\n"
        f"EDGE_ACCOUNT={IT['AIMOST_IT_EDGE_LOGIN']}\n" + extra)
    (cfg / "bots" / "it" / "deployer").write_text(IT["AIMOST_IT_BOT_DEPLOYER"])


SPEC = {"do": "restart api", "why": "a test", "steps": ["api restarts"], "keeps": "the data",
        "rollback": "nothing to undo", "mrs": [], "merges": [], "commands": []}


@requires_mattermost
@requires_edge
class EdgeCardsOnTheServer(helpers.IsolatedTest):
    """(edge: "The edge publishes a card on its bot's request", "No role's bot can change a card") the real server calls the
    edge for ``/agent card``, and the server's own permissions keep a bot's hands off the edge's card."""

    def setUp(self):
        super().setUp()
        self.conn = {"NAME": "it", "URL": IT["AIMOST_IT_URL"], "TEAM": IT["AIMOST_IT_TEAM"]}
        self.owner = IT["AIMOST_IT_TOKEN_OWNER"]
        self.bot = IT["AIMOST_IT_BOT_DEPLOYER"]
        self.bot_id = IT["AIMOST_IT_BOT_ID_DEPLOYER"]
        self.edge_id = IT["AIMOST_IT_EDGE_BOT_ID"]
        self.dm = self.call("POST", "/channels/direct", [self.bot_id, IT["AIMOST_IT_USER_ID_OWNER"]], token=self.owner)["id"]
        self.channel = self.call("POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"], "name": "cards-" + uuid.uuid4().hex[:10],
                                                       "display_name": "cards", "type": "O"}, token=self.owner)["id"]
        self.call("POST", f"/channels/{self.channel}/members", {"user_id": self.bot_id}, token=self.owner)

    def call(self, method, path, body=None, token=None):
        return mm.api(self.conn, method, path, body, token=token or self.bot)

    def ask_card(self, channel, spec=None, **payload):
        cid = uuid.uuid4().hex[:8]
        body = dict({"kind": "confirm", "id": cid, "spec": dict(spec or SPEC, do="restart api " + cid), "cards": [],
                     "to": ["owner"], "mention": [], "ask_button": False}, **payload)
        card = cardreq.ask(lambda m, p, b=None: self.call(m, p, b), self.conn, self.edge_id, self.bot_id, channel, body,
                           props={"agent": "deployer"})
        return self.call("GET", f"/posts/{card['id']}")

    def test_a_bot_asks_and_the_edge_publishes(self):
        for where in (self.dm, self.channel):                   # from its direct message with the owner, and from a channel
            card = self.ask_card(where)
            meta = card["props"]["aimost_card"]
            self.assertEqual((card["user_id"], card["channel_id"], meta["requester"], meta["kind"]),
                             (self.edge_id, where, self.bot_id, "confirm"))
            names = [a["name"] for att in card["props"]["attachments"] for a in att.get("actions", [])]
            self.assertEqual(names, ["✅ Confirm", "❌ Cancel"])
            self.assertIn("deployer", card["message"].splitlines()[0], "the first line names the bot that asks")
            self.assertFalse([p for p in self.call("GET", f"/channels/{where}/posts?per_page=10")["posts"].values()
                              if (p.get("props") or {}).get("aimost_card_request")], "the request post is gone")

    def test_the_request_notifies_nobody(self):
        """A question to the owner in their direct message: one mention for the card, none for the deleted request."""
        self.call("POST", "/channels/members/me/view", {"channel_id": self.dm}, token=self.owner)
        before = self.call("GET", f"/channels/{self.dm}/members/me", token=self.owner)["mention_count"]
        card = self.ask_card(self.dm)
        self.assertEqual(card["channel_id"], self.dm)
        after = self.call("GET", f"/channels/{self.dm}/members/me", token=self.owner)["mention_count"]
        self.assertEqual(after - before, 1, "exactly one mention: the card's")

    def test_cancel_is_no(self):
        card = self.ask_card(self.channel, ask_button=False)
        self.call("POST", f"/posts/{card['id']}/actions/no", {}, token=self.owner)
        th = self.call("GET", f"/posts/{card['id']}/thread")
        (rec,) = [x for x in th["posts"].values() if (x.get("props") or {}).get("aimost_press")]
        r = rec["props"]["aimost_press"]
        self.assertEqual((rec["user_id"], r["kind"], r["answer"], r["requester"]),
                         (self.edge_id, "confirm", "no", self.bot_id))
        self.assertIn("❌ declined — @owner", self.call("GET", f"/posts/{card['id']}")["message"])

    def test_a_bot_cannot_change_an_edge_card(self):
        mine = self.call("POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"], "name": "bot-" + uuid.uuid4().hex[:10],
                                               "display_name": "bot's", "type": "O"})          # a channel the bot created
        for where in (self.channel, mine["id"], self.dm):
            card = self.ask_card(where)
            for method, path, body in (("PUT", f"/posts/{card['id']}/patch", {"message": "✅ Confirm = no"}),
                                       ("PUT", f"/posts/{card['id']}", {"id": card["id"], "message": "changed"}),
                                       ("DELETE", f"/posts/{card['id']}", None)):
                with self.assertRaises(mm.HTTPError) as e:
                    self.call(method, path, body)
                self.assertEqual(e.exception.code, 403, f"{method} {path}")
            self.assertEqual(self.call("GET", f"/posts/{card['id']}")["message"], card["message"])
        # and the check says the same of the bot's rights as the server does
        from aimost import cli_setup
        connection_files(self.tmp)
        from aimost import connections
        out = []
        self.assertEqual(cli_setup.check_card_rights("it", connections.connections()["it"], out.append), 0, out)


@requires_mattermost
@requires_edge
class ConfirmThroughEdge(helpers.IsolatedTest):
    """`aimost confirm` asks the edge for the card, the owner presses ✅ on the edge's card in Mattermost, the edge records
    it, the waiting call returns."""

    def test_owner_confirms(self):
        import threading
        from aimost import confirm
        connection_files(self.tmp)
        out = {}

        def run():
            try:
                spec = dict(SPEC, do="restart api " + uuid.uuid4().hex[:6])
                out["id"] = confirm.request("deployer", spec, via="it", timeout=30)
            except confirm.ConfirmError as e:
                out["err"] = (e.code, str(e))
        t = threading.Thread(target=run)
        t.start()
        conn = {"NAME": "it", "URL": IT["AIMOST_IT_URL"]}
        dm = mm.api(conn, "POST", "/channels/direct", [IT["AIMOST_IT_BOT_ID_DEPLOYER"], IT["AIMOST_IT_USER_ID_OWNER"]],
                    token=IT["AIMOST_IT_TOKEN_OWNER"])["id"]
        post = None
        for _ in range(100):
            r = mm.api(conn, "GET", f"/channels/{dm}/posts?per_page=5", token=IT["AIMOST_IT_TOKEN_OWNER"])
            post = next((r["posts"][i] for i in r["order"] if (r["posts"][i].get("props") or {}).get("aimost_card")
                         and r["posts"][i]["user_id"] == IT["AIMOST_IT_EDGE_BOT_ID"]
                         and (r["posts"][i]["props"].get("attachments") or [])), None)    # open: it has its buttons
            if post:
                break
            time.sleep(0.1)
        self.assertIsNotNone(post, "the edge's confirmation card appeared")
        mm.api(conn, "POST", f"/posts/{post['id']}/actions/yes", {}, token=IT["AIMOST_IT_TOKEN_OWNER"])
        t.join(40)
        self.assertEqual(out.get("id"), post["props"]["aimost_confirm_request"], out)
        done = mm.api(conn, "GET", f"/posts/{post['id']}", token=IT["AIMOST_IT_TOKEN_OWNER"])
        self.assertIn("✅ confirmed — @owner", done["message"])
        self.assertIn("**Stays the same:** the data", done["message"], "the edge kept the text the owner saw")
        self.assertNotIn("_One “yes”", done["message"])
        # the press is a record of the edge account in the DM thread — a DM the edge is not a member of (Q3, a direct message)
        mark = confirm.peek("deployer", out["id"])
        rec = mm.api(conn, "GET", f"/posts/{mark['record']}", token=IT["AIMOST_IT_TOKEN_OWNER"])
        self.assertEqual((rec["user_id"], rec["root_id"], rec["channel_id"]), (IT["AIMOST_IT_EDGE_BOT_ID"], post["id"], dm))
        self.assertEqual((rec["props"]["aimost_press"]["user_id"], rec["props"]["aimost_press"]["kind"],
                          rec["props"]["aimost_press"]["requester"]),
                         (IT["AIMOST_IT_USER_ID_OWNER"], "confirm", IT["AIMOST_IT_BOT_ID_DEPLOYER"]))
        self.assertIsNone(confirm.spend("deployer", out["id"]), "and the mark checks against it on the real server")


if __name__ == "__main__":
    unittest.main()
