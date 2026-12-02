"""The bridge (delivery, status, commands specs): routing rules offline; the pass against the real disposable server."""

from __future__ import annotations

import io
import json
import os
import types
import threading
import time
import unittest
import urllib.error
import uuid
from contextlib import redirect_stderr
from datetime import datetime
from unittest import mock

from helpers import IsolatedTest
from itenv import IT, requires_mattermost

from aimost import askstore, commands, heartbeat, hours, inbox, link, linkctx, paths
from aimost import mattermost as mm


# ── offline: routes and the rules a pass applies ───────────────────────────────────────────────────────────────────────
class Routes(unittest.TestCase):
    def test_default_set(self):
        rules = link.parse_routes(link.default_routes({"CHANNEL_OWNERS": "ops:deployer, review:reviewer"}))
        self.assertEqual([r["line"] for r in rules],
                         ["dm -> self", "mention -> self", "top ops -> deployer", "top review -> reviewer",
                          "thread -> self"])

    def test_errors_name_file_and_line(self):
        for text, why in (("dm -> deployer", "only for the bot's own role"), ("top ops", "no “->”"),
                          ("mention @x ops -> self", "a role name, not self"), ("listen ops -> a", "unknown condition"),
                          ("mention @x -> a", "mention @<login>"), ("top -> a", "top <channel>")):
            with self.assertRaises(link.RoutesError) as e:
                link.parse_routes("# comment\n\n" + text, "f.routes")
            self.assertIn("f.routes:3:", str(e.exception))
            self.assertIn(why, str(e.exception))

    def test_mentions(self):
        self.assertEqual(link.mentions({"message": "@ann, @bob.x and a@mail.org @here"}), {"ann", "bob.x"})


def fake_link(c=None, threads=None, humans=None):
    """A Link without a server: one role ``deployer`` (bot id BOT), owner OWN."""
    x = link.Link.__new__(link.Link)
    x.c = {"NAME": "t", "OWNER": "own", **(c or {})}
    x.name, x.relay = "t", ""
    x.bots, x.ids, x.handle = {"deployer": "tok"}, {"deployer": "BOT"}, {"deployer": "me-deployer"}
    x.owner = "OWN"
    x.routes = link.parse_routes(link.default_routes(x.c))
    x.threads = dict(threads or {})
    x.users = {"OWN": {"username": "own"}, "H1": {"username": "h1"}, "H2": {"username": "h2"}, "B9": {"is_bot": True}}
    x.is_human = dict(humans or {})
    x.ctx = types.SimpleNamespace(owner_ids=lambda role: {"OWN"})
    x.paused, x.loop_free = set(), set()
    x.refused, x.alerted_ts = {}, 0.0
    x.sent = []
    x.api = lambda method, path, body=None, who=None: x.sent.append((method, path, body)) or {}
    return x


class Rules(IsolatedTest):
    OWN = [{"id": "R", "user_id": "BOT", "message": "release at 15:45", "create_at": 1}]
    FOREIGN = [{"id": "R", "user_id": "H2", "message": "memes", "create_at": 1},
               {"id": "a", "user_id": "H1", "message": "@me-deployer what do you think?", "create_at": 2},
               {"id": "b", "user_id": "BOT", "message": "I think so", "create_at": 3}]
    CH = {"name": "random", "type": "O"}

    def rel(self, msg, posts=None, user="H1", root="R", ch=None, c=None, humans=None):
        x = fake_link(c, {"R": posts or self.OWN}, humans)
        return x.relevant({"id": "P", "message": msg, "root_id": root, "user_id": user, "channel_id": "C"}, "deployer",
                          ch or self.CH)

    def test_own_thread_in_full_foreign_only_by_mention(self):
        self.assertEqual(self.rel("and also", user="H2"), "thread")
        self.assertIsNone(self.rel("ok, got it", self.FOREIGN), "the one who called, without @ — no")
        self.assertIsNone(self.rel("lol", self.FOREIGN, user="H2"))
        self.assertEqual(self.rel("@me-deployer you too", self.FOREIGN, user="H2"), "mention")

    def test_dm_and_mention(self):
        self.assertEqual(self.rel("hi", root="", ch={"name": "a__b", "type": "D"}), "dm")
        self.assertEqual(self.rel("@me-deployer hi", root="", ch=self.CH), "mention")
        self.assertIsNone(self.rel("@me-deployers hi", root="", ch=self.CH), "a similar name is not a mention")

    def test_owned_channel_top_level(self):
        c = {"CHANNEL_OWNERS": "ops:deployer"}
        ops = {"name": "ops", "type": "O"}
        self.assertEqual(self.rel("anyone?", root="", ch=ops, c=c), "channel")
        self.assertEqual(self.rel("@own can you look?", root="", ch=ops, c=c), "channel", "only the owner mentioned")
        self.assertIsNone(self.rel("@h2 lunch?", root="", ch=ops, c=c, humans={"h2": True}),
                          "people talking to each other")
        self.assertEqual(self.rel("@h2 and @me-deployer", root="", ch=ops, c=c, humans={"h2": True}), "mention")
        self.assertIsNone(self.rel("anyone?", root="", ch=self.CH, c=c), "another channel")
        self.assertIsNone(self.rel("status", root="", ch=ops, c=c, user="BOT"), "the role's own bot")

    def test_where_an_agent_is_expected(self):
        x = fake_link({"CHANNEL_OWNERS": "ops:deployer"})
        ops, dm = {"name": "ops", "type": "O"}, {"name": "a__b", "type": "D"}
        self.assertTrue(x.expects_agent({"root_id": ""}, ops), "top level of an owned channel")
        self.assertTrue(x.expects_agent({"root_id": "R"}, dm), "a direct message, even in a thread")
        self.assertFalse(x.expects_agent({"root_id": "R"}, ops), "a thread: people's talk unless someone is mentioned")
        self.assertFalse(x.expects_agent({"root_id": ""}, self.CH), "a channel no role owns")

    def test_representative_rule_from_file(self):
        x = fake_link()
        x.routes = link.parse_routes("mention @owner review -> deployer\nmention @h2 * -> deployer\n")
        top = {"id": "P", "message": "@own please look", "root_id": "", "user_id": "H1"}
        self.assertEqual(x.relevant(top, "deployer", {"name": "review", "type": "O"}), "representative")
        self.assertIsNone(x.relevant(top, "deployer", {"name": "other", "type": "O"}))
        self.assertIsNone(x.relevant(dict(top, root_id="R"), "deployer", {"name": "review", "type": "O"}),
                          "not in threads")

    def test_mute_and_follow(self):
        box = inbox.Inbox("deployer")
        box.subscribe("mute", "r" * 26)
        own = [dict(self.OWN[0], id="r" * 26)]
        x = fake_link(threads={"r" * 26: own})
        p = {"id": "P", "message": "and also", "root_id": "r" * 26, "user_id": "H2"}
        self.assertIsNone(x.relevant(p, "deployer", self.CH))
        self.assertEqual(x.relevant(dict(p, message="@me-deployer ping"), "deployer", self.CH), "mention")
        box.subscribe("follow", "f" * 26)
        foreign = [dict(self.FOREIGN[0], id="f" * 26)]
        x = fake_link(threads={"f" * 26: foreign})
        self.assertEqual(x.relevant(dict(p, root_id="f" * 26), "deployer", self.CH), "thread (follow)")

    def test_loop_guard(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 8)]
        x = fake_link(threads={"R": posts})
        p = {"id": "p7", "root_id": "R", "create_at": 7, "channel_id": "C"}
        self.assertTrue(x.loop_guard(p, "deployer", self.CH))
        self.assertTrue(x.loop_guard(p, "deployer", self.CH))
        self.assertEqual(len([s for s in x.sent if "waiting for a person" in (s[2] or {}).get("message", "")]), 1,
                         "said once per thread")
        self.assertFalse(x.loop_guard(dict(p, id="p6", create_at=6), "deployer", self.CH), "six in a row — fine")
        x.loop_free = {"agents"}
        self.assertFalse(x.loop_guard(p, "deployer", {"name": "agents", "type": "O"}))
        posts[3]["props"] = {"aimost_answers": {"1": {"user_id": "OWN"}}}
        x = fake_link(threads={"R": posts})
        self.assertFalse(x.loop_guard(p, "deployer", self.CH), "the owner's button press is a person taking part")

    def test_unrouted_waits_for_a_full_pass(self):
        x = fake_link()
        x.delivered, x.full_end = {}, 0.0
        x.unrouted_path = self.tmp / "u.json"
        x.delivered_path = self.tmp / "d.json"
        x.unrouted = {"P": {"p": {"id": "P", "message": "anyone?", "channel_id": "C"}, "hit": False, "passes": 0,
                            "who": "deployer", "expect": True, "at": 10.0}}
        x.warn_unrouted()
        self.assertEqual(x.sent, [], "no verdict on the pass that saw it")
        x.warn_unrouted()
        self.assertEqual(x.sent, [], "no verdict before a full pass that ended later")
        x.full_end = 20.0
        x.warn_unrouted()
        self.assertEqual([s[2]["emoji_name"] for s in x.sent], ["warning"])
        x.unrouted = {"Q": dict(x.unrouted.get("Q") or {"p": {"id": "Q", "channel_id": "C"}, "hit": False, "passes": 1,
                                                          "who": "deployer", "expect": True, "at": 10.0})}
        x.delivered = {"Q": time.time()}
        x.warn_unrouted()
        self.assertEqual(len(x.sent), 1, "delivered by another bot — not a miss")

    def test_stale_command_answer(self):
        x = fake_link()
        x.commands_path = self.tmp / "c.json"
        cp = {"id": "CP", "channel_id": "D", "props": {"aimost_command": {"caller": {"id": "H1"}}}}
        ran = []
        x.run_command = lambda p, who, payload: ran.append(p["id"])
        x.api = lambda method, path, body=None, who=None: x.sent.append((method, path, body)) or \
            (cp if path == "/posts/CP" else {})

        def press(uid, option):
            x.on_command_answer({"id": "Q", "props": {"aimost_question": "ask-1", "aimost_answers": {
                "1": {"user_id": uid, "option": option}}}}, "deployer")
        x.commands = {"done": [], "asked": {"ask-1": "CP"}}
        press("OWN", 1)
        self.assertEqual((ran, x.commands["asked"]), ([], {"ask-1": "CP"}), "a non-caller's press does not count")
        press("H1", 1)
        self.assertEqual(ran, ["CP"])
        x.commands = {"done": [], "asked": {"ask-1": "CP"}}
        press("H1", 2)
        self.assertEqual((ran, x.commands["done"]), (["CP"], ["CP"]), "no — dropped, not run")
        self.assertIn("Dropped.", [(b or {}).get("message") for _, _, b in x.sent])

    def test_command_key(self):
        x = fake_link({"EDGE_SECRET": "s", "EDGE_KEY_ID": "k1"})
        self.assertEqual(x.command_key({"kid": "k1"}), "s")
        self.assertEqual(x.command_key({}), "s")
        self.assertIsNone(x.command_key({"kid": "k2"}))
        self.assertIsNone(fake_link().command_key({}))


class Restart(IsolatedTest):
    def test_unreachable_server_stays_pending(self):
        (self.tmp / "config" / "connections").mkdir(parents=True)
        (self.tmp / "config" / "bots" / "down").mkdir(parents=True)
        (self.tmp / "config" / "connections" / "down.env").write_text("URL=http://127.0.0.1:9\nOWNER=x\nSESSIONS=r1\n")
        (self.tmp / "config" / "bots" / "down" / "r1").write_text("tok")
        os.environ["AIMOST_API_TIMEOUT"] = "2"
        self.addCleanup(os.environ.pop, "AIMOST_API_TIMEOUT", None)
        pending = {"down": {"NAME": "down", "URL": "http://127.0.0.1:9", "OWNER": "x", "SESSIONS": "r1"}}
        self.assertEqual(link.connect(pending), [])
        self.assertIn("down", pending, "kept for a retry, not dropped")

    def test_broken_routes_stop_the_bridge(self):
        (self.tmp / "config" / "connections").mkdir(parents=True)
        (self.tmp / "config" / "connections" / "a.env").write_text("URL=http://127.0.0.1:9\nOWNER=x\n")
        (self.tmp / "config" / "connections" / "a.routes").write_text("dm -> self\nbogus\n")
        r = self.aimost("link", "once")
        self.assertEqual(r.returncode, 2)
        self.assertIn("a.routes:2:", r.stderr)


class DeadToken(IsolatedTest):
    """A revoked token file of one role must cost that role only (delivery spec:
    "A dead role token skips the role, not the connection")."""

    def setUp(self):
        super().setUp()
        linkctx._ctx.clear()
        self.addCleanup(linkctx._ctx.clear)

    def conn(self):
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True, exist_ok=True)
        (cfg / "connections" / "t.env").write_text("URL=http://srv\nOWNER=own\nSESSIONS=alpha,beta\n")
        d = cfg / "bots" / "t"
        d.mkdir(parents=True, exist_ok=True)
        (d / "alpha").write_text("live")
        (d / "beta").write_text("revoked")
        return {"NAME": "t", "URL": "http://srv", "OWNER": "own", "SESSIONS": "alpha,beta"}

    def patch_server(self, refuse=None, fail=None):
        """refuse: token → 401/403; fail: token → URLError. Returns the call log."""
        calls = []

        def api(c, method, path, body=None, token=None):
            calls.append((path, token))
            if path == "/users/me" and token in (refuse or {}):
                raise mm.HTTPError(path, refuse[token], "gone", {}, io.BytesIO(b"{}"))
            if token in (fail or {}):
                raise urllib.error.URLError("server down")
            if path == "/users/username/own":
                return {"id": "OWN"}
            return {"id": "ID-" + (token or "?"), "username": "bot-" + (token or "?")}

        p = mock.patch.object(mm, "api", api)
        p.start()
        self.addCleanup(p.stop)
        return calls

    def test_dead_token_skips_the_role_only(self):
        self.patch_server(refuse={"revoked": 401})
        err = io.StringIO()
        with redirect_stderr(err):
            c = linkctx.Ctx(self.conn())
        self.assertEqual(sorted(c.bots), ["alpha"], "the live role is up")
        self.assertEqual(list(c.dead), ["beta"])
        self.assertEqual(c.ids["alpha"], "ID-live")
        self.assertEqual(c.owner, "OWN")
        self.assertIn("beta", err.getvalue())
        self.assertIn("401", err.getvalue(), "the warning names the role and the reason")

    def test_context_not_rebuilt_because_of_the_skipped_role(self):
        calls = self.patch_server(refuse={"revoked": 401})
        c = self.conn()
        with redirect_stderr(io.StringIO()):
            x1, x2 = linkctx.context(c), linkctx.context(c)
        self.assertIs(x1, x2)
        self.assertEqual(calls.count(("/users/me", "revoked")), 1, "the dead role is not re-probed every call")

    def test_transient_failure_is_not_dead(self):
        self.patch_server(fail={"revoked": True})
        with self.assertRaises(urllib.error.URLError), redirect_stderr(io.StringIO()):
            linkctx.Ctx(self.conn())

    def test_all_dead_tokens_stay_in_the_retry_queue(self):
        self.patch_server(refuse={"live": 401, "revoked": 403})
        pending = {"t": self.conn()}
        err = io.StringIO()
        with redirect_stderr(err):
            out = link.connect(pending)
        self.assertEqual(out, [])
        self.assertIn("t", pending, "kept for a retry: fixing the file recovers the bridge without a service restart")
        self.assertIn("beta", err.getvalue(), "the retry reason names the refused roles")

    def test_one_failing_bot_does_not_cost_the_others_the_pass(self):
        x = fake_link()
        x.bots, x.ids, x.handle = {"alpha": "live", "beta": "dead"}, {"alpha": "A", "beta": "B"}, \
            {"alpha": "h-a", "beta": "h-b"}
        x.unrouted, x.unrouted_path, x.delivered, x.delivered_path = {}, self.tmp / "u.json", {}, self.tmp / "d.json"
        x.full_end, x.beat_at = 0.0, 0.0

        def api(method, path, body=None, who=None):
            if who == "beta":
                raise mm.HTTPError(path, 401, "dead", {}, io.BytesIO(b"{}"))
            return []

        x.api = api
        err = io.StringIO()
        with redirect_stderr(err):
            x.once()        # the old code raises here: the whole pass, and the retry loop, die on the first bad bot
        self.assertGreater(x.full_end, 0.0, "the pass completed despite the failed bot")
        self.assertTrue((link.state_dir() / "t.alpha.json").is_file(), "the live bot was passed")
        self.assertIn("beta", err.getvalue())


class RefusedAlert(IsolatedTest):
    """A whole connection's tokens turning into 401/403 is an outage, not a detail (mp incident 02.12: silent
    for 8 hours — on 12.x flipping EnableUserAccessTokens off kills the tokens for good). The bridge names the
    episode in its log AND posts once to an admin channel of a connection that is still alive."""

    def setUp(self):
        super().setUp()
        linkctx._ctx.clear()
        self.addCleanup(linkctx._ctx.clear)
        link._dead_attempts.clear()
        self.addCleanup(link._dead_attempts.clear)
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True, exist_ok=True)
        (cfg / "default").write_text("alive")
        (cfg / "connections" / "alive.env").write_text(
            "URL=http://alive\nTEAM=at\nOWNER=own\nSESSIONS=admin\nADMIN_CHANNEL=log\n")
        d = cfg / "bots" / "alive"
        d.mkdir(parents=True, exist_ok=True)
        (d / "admin").write_text("alive-tok")

    def srv(self, die):
        """The server side: every call of a connection in ``die`` is refused with 401. Returns posted messages."""
        posts = []

        def api(c, method, path, body=None, token=None):
            if c.get("NAME") in die:
                raise mm.HTTPError(path, 401, "expired", {}, io.BytesIO(b"{}"))
            if path == "/users/me":
                return {"id": "AID", "username": "l17-admin"}
            if path.startswith("/users/username/"):
                return {"id": "OWN"}
            if path.startswith("/teams/name/"):
                return {"id": "TID"}
            if "/channels/name/" in path:
                return {"id": "CHID"}
            if method == "POST" and path == "/posts":
                posts.append((c["NAME"], body["channel_id"], body["message"]))
                return {"id": "P"}
            return {}

        p = mock.patch.object(mm, "api", api)
        p.start()
        self.addCleanup(p.stop)
        return posts

    def dying_link(self, n):
        x = fake_link(c={"NAME": "dying", "TEAM": "dt"})
        x.name, x.c["URL"] = "dying", "http://dying"
        x.bots = {f"r{i}": f"tok{i}" for i in range(n)}
        x.ids = {r: f"I-{r}" for r in x.bots}
        x.handle = {r: f"h-{r}" for r in x.bots}
        x.unrouted, x.unrouted_path, x.delivered, x.delivered_path = {}, self.tmp / "u.json", {}, self.tmp / "d.json"
        x.full_end, x.beat_at = 0.0, 0.0

        def api(method, path, body=None, who=None):
            raise mm.HTTPError(path, 401, "expired", {}, io.BytesIO(b"{}"))

        x.api = api
        return x

    def test_three_refused_bots_alert_a_live_connection_once(self):
        posts = self.srv(die={"dying"})
        x = self.dying_link(3)
        with redirect_stderr(io.StringIO()):
            x.once()
            x.once()        # the episode goes on — one alert, not one per pass
        self.assertEqual(len(posts), 1, "one alert per episode")
        conn, ch, msg = posts[0]
        self.assertEqual((conn, ch), ("alive", "CHID"), "posted where a human will see it")
        self.assertIn("**dying**", msg)
        self.assertIn("EnableUserAccessTokens", msg, "the post says how to revive — on 12.x reissue is a must")

    def test_below_the_threshold_no_alert(self):
        posts = self.srv(die={"dying"})
        x = self.dying_link(2)
        with redirect_stderr(io.StringIO()):
            x.once()
        self.assertEqual(posts, [], "one or two dead tokens are per-role warnings (the dead-role spec), not an outage")
        self.assertEqual(len(x.refused), 2, "the episode is tracked before the alert")

    def test_all_dead_at_connect_alerts_on_the_second_attempt(self):
        posts = self.srv(die={"dying"})
        (self.tmp / "config" / "connections" / "dying.env").write_text(
            "URL=http://dying\nTEAM=dt\nOWNER=own\nSESSIONS=r1,r2,r3\n")
        d = self.tmp / "config" / "bots" / "dying"
        d.mkdir(parents=True, exist_ok=True)
        for i in range(3):
            (d / f"r{i}").write_text(f"tok{i}")
        c = {"NAME": "dying", "URL": "http://dying", "TEAM": "dt", "OWNER": "own", "SESSIONS": "r1,r2,r3"}
        with redirect_stderr(io.StringIO()):
            link.connect({"dying": dict(c)})          # first refusal: the retry line only
            self.assertEqual(posts, [], "one failed start is a bad moment, an outage needs a second look")
            link.connect({"dying": dict(c)})          # second: the tokens are not coming back by themselves
        self.assertEqual(len(posts), 1)
        self.assertIn("**dying**", posts[0][2])

    def test_the_dying_default_connection_is_skipped_for_alerting(self):
        (self.tmp / "config" / "default").write_text("dying")
        posts = self.srv(die={"dying"})
        x = self.dying_link(3)
        with redirect_stderr(io.StringIO()):
            x.once()
        self.assertEqual([p[0] for p in posts], ["alive"], "a dead connection cannot carry its own alert")


# ── against the real server ────────────────────────────────────────────────────────────────────────────────────────────
def owner_api(method, path, body=None, token=None):
    return mm.api({"NAME": "it", "URL": IT["AIMOST_IT_URL"]}, method, path, body,
                  token=token or IT["AIMOST_IT_TOKEN_OWNER"])


@requires_mattermost
class Real(IsolatedTest):
    """Fresh bots and a channel per class; a fresh config and state per test."""

    @classmethod
    def setUpClass(cls):
        tag = uuid.uuid4().hex[:6]
        cls.made, cls.tok, cls.uid = [], {}, {}
        team = IT["AIMOST_IT_TEAM_ID"]
        for role in ("alpha", "beta", "rly"):
            name = f"l{tag}-{role}"
            b = owner_api("POST", "/bots", {"username": name, "display_name": name})
            cls.made.append(b["user_id"])
            cls.uid[role] = b["user_id"]
            cls.tok[role] = owner_api("POST", f"/users/{b['user_id']}/tokens", {"description": "it"})["token"]
            owner_api("POST", f"/teams/{team}/members", {"team_id": team, "user_id": b["user_id"]})
        cls.handle = {r: f"l{tag}-{r}" for r in cls.tok}
        cls.chname = "link-" + tag
        cls.ch = owner_api("POST", "/channels", {"team_id": team, "name": cls.chname, "display_name": cls.chname,
                                                 "type": "O"})["id"]
        for uid in (IT["AIMOST_IT_USER_ID_COLLEAGUE"], cls.uid["alpha"], cls.uid["beta"]):
            owner_api("POST", f"/channels/{cls.ch}/members", {"user_id": uid})

    @classmethod
    def tearDownClass(cls):
        for uid in cls.made:
            owner_api("POST", f"/bots/{uid}/disable")

    def setUp(self):
        super().setUp()
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True)
        (cfg / "bots" / "it").mkdir(parents=True)
        for r, t in self.tok.items():
            (cfg / "bots" / "it" / r).write_text(t)
        self.env = cfg / "connections" / "it.env"
        self.write_env()
        os.environ["AIMOST_ACTIVITY_SYNC"] = "1"
        self.addCleanup(os.environ.pop, "AIMOST_ACTIVITY_SYNC", None)

    def write_env(self, extra=""):
        self.env.write_text(f"URL={IT['AIMOST_IT_URL']}\nTEAM={IT['AIMOST_IT_TEAM']}\nOWNER=owner\n"
                            f"SESSIONS=alpha,beta,probe\nRELAY=rly\nEDGE_PUBLIC={IT.get('AIMOST_IT_EDGE_PUBLIC', '')}\n"
                            f"EDGE_SECRET={IT.get('AIMOST_IT_EDGE_SECRET', '')}\n" + extra)

    def start(self):
        """A Link with its first pass done: the boundary is now, later posts are new."""
        x = link.Link({**__import__("aimost.connections", fromlist=["x"]).connections()["it"]})
        x.once()
        time.sleep(0.05)
        return x

    def dm(self, role, token=None):
        return owner_api("POST", "/channels/direct", [self.uid[role], IT["AIMOST_IT_USER_ID_OWNER"]])["id"]

    def post(self, channel, message, token=None, root="", props=None):
        body = {"channel_id": channel, "message": message}
        if root:
            body["root_id"] = root
        if props:
            body["props"] = props
        return owner_api("POST", "/posts", body, token=token)

    def events(self, role):
        return [e for _, e in inbox.Inbox(role).unread()]

    def reactions(self, pid, role):
        return sorted(r["emoji_name"] for r in owner_api("GET", f"/posts/{pid}/reactions") or []
                      if r["user_id"] == self.uid[role])

    def test_dm_mention_thread_and_receipt(self):
        x = self.start()
        p = self.post(self.dm("alpha"), "deploy please")
        m = self.post(self.ch, f"@{self.handle['beta']} look", token=IT["AIMOST_IT_TOKEN_COLLEAGUE"])
        root = owner_api("POST", "/posts", {"channel_id": self.ch, "message": "release notes"}, token=self.tok["alpha"])
        r = self.post(self.ch, "a question", token=IT["AIMOST_IT_TOKEN_COLLEAGUE"], root=root["id"])
        x.once()
        a = self.events("alpha")
        self.assertEqual([(e["kind"], e["role"], e["from"], e["channel"], e["post"]) for e in a],
                         [("message", "owner", "owner", "dm", p["id"]), ("message", "person", "colleague", self.chname,
                                                                          r["id"])])
        self.assertEqual(a[0]["via"], "it")
        self.assertEqual(a[1]["thread"], root["id"])
        b = self.events("beta")
        self.assertEqual([(e["role"], e["post"]) for e in b], [("person", m["id"])])
        self.assertEqual(self.reactions(p["id"], "alpha"), ["mailbox_with_mail"])
        self.assertEqual(self.reactions(m["id"], "beta"), ["mailbox_with_mail"])
        x.once()
        self.assertEqual(len(self.events("alpha")), 2, "nothing twice")

    def test_serve_over_the_websocket(self):
        """``aimost link serve`` as it runs: websockets of every bot up, a post arrives because its event woke the pass —
        the periodic full pass and the tick are pushed far out, so polling cannot be what delivered it."""
        stop = threading.Event()
        saved = (link.EVERY_S, link.FULL_S)
        link.EVERY_S, link.FULL_S = 60.0, 600.0
        self.addCleanup(lambda: setattr(link, "EVERY_S", saved[0]) or setattr(link, "FULL_S", saved[1]))
        out = {}
        t = threading.Thread(target=lambda: out.setdefault("rc", link.serve(stop=stop)), daemon=True)
        t.start()
        self.addCleanup(lambda: (stop.set(), t.join(10)))
        deadline = time.time() + 15
        while time.time() < deadline and len([w for w in threading.enumerate() if w.name.startswith("ws-it-")]) < 3:
            time.sleep(0.1)
        time.sleep(1.5)                       # "hello" of each bot runs one pass; let it finish before the post
        p = self.post(self.dm("alpha"), "over the websocket")
        while time.time() < deadline and not any(e.get("post") == p["id"] for e in self.events("alpha")):
            time.sleep(0.1)
        self.assertIn(p["id"], [e.get("post") for e in self.events("alpha")], "not delivered within 15 s")
        stop.set()
        t.join(3)
        self.assertFalse(t.is_alive(), "stop ends the loop without waiting out the tick")
        self.assertEqual(out.get("rc"), 0)

    def test_cli_mode_receipt_and_read_receipt(self):
        x = self.start()
        inbox.set_mode("alpha", "cli")
        p = self.post(self.dm("alpha"), "when you are back")
        x.once()
        self.assertEqual(self.reactions(p["id"], "alpha"), ["keyboard"])
        inbox.Inbox("alpha").unread(ack=True)
        self.assertIn("eyes", self.reactions(p["id"], "alpha"), "👀 once read")

    def test_two_bots_one_post(self):
        """The first bot's 📬 moves update_at; the second bot still gets the post as new."""
        x = self.start()
        p = self.post(self.ch, f"@{self.handle['alpha']} @{self.handle['beta']} both of you",
                      token=IT["AIMOST_IT_TOKEN_COLLEAGUE"])
        x.once({"alpha"})
        x.once({"beta"})
        self.assertEqual([e["post"] for e in self.events("alpha")], [p["id"]])
        self.assertEqual([e["post"] for e in self.events("beta")], [p["id"]])

    def test_owner_reaction_is_an_event(self):
        x = self.start()
        mine = owner_api("POST", "/posts", {"channel_id": self.dm("alpha"), "message": "merge it?"},
                         token=self.tok["alpha"])
        x.once()
        owner_api("POST", "/reactions", {"user_id": IT["AIMOST_IT_USER_ID_OWNER"], "post_id": mine["id"],
                                         "emoji_name": "+1"})
        x.once()
        x.once()
        ev = self.events("alpha")
        self.assertEqual([(e["kind"], e["role"]) for e in ev], [("reaction", "owner")])
        self.assertIn(":+1: — yes / agreed", ev[0]["text"])

    def test_typo_gets_a_warning(self):
        x = self.start()
        p = self.post(self.dm("alpha"), "@nobody-" + uuid.uuid4().hex[:5] + " hi")
        x.once()     # delivered to alpha (a DM) — no warning
        q = self.post(self.ch, "@nobody-" + uuid.uuid4().hex[:5] + " are you there?")
        for _ in range(3):
            x.once()
        self.assertEqual(self.reactions(q["id"], "alpha") + self.reactions(q["id"], "beta"), ["warning"])
        th = owner_api("GET", f"/posts/{q['id']}/thread")
        self.assertTrue(any("not delivered" in th["posts"][i]["message"] for i in th["order"]))
        self.assertNotIn("warning", self.reactions(p["id"], "alpha"))
        r = self.post(self.ch, "people talking")
        for _ in range(3):
            x.once()
        self.assertEqual(self.reactions(r["id"], "alpha") + self.reactions(r["id"], "beta"), [],
                         "a channel without an owner role — people's talk, no warning")

    def test_foreign_bot_only_by_mention_as_peer(self):
        x = self.start()
        dep = IT["AIMOST_IT_BOT_DEPLOYER"]   # a bot of the test world that is not a role here
        owner_api("POST", f"/channels/{self.ch}/members", {"user_id": IT["AIMOST_IT_BOT_ID_DEPLOYER"]})
        self.post(self.ch, "build failed", token=dep)
        m = self.post(self.ch, f"@{self.handle['alpha']} checked", token=dep)
        x.once()
        self.assertEqual([(e["role"], e["post"]) for e in self.events("alpha")], [("peer", m["id"])])

    def test_relay(self):
        x = self.start()
        dm = owner_api("POST", "/channels/direct", [self.uid["rly"], IT["AIMOST_IT_USER_ID_OWNER"]])["id"]
        root = owner_api("POST", "/posts", {"channel_id": dm, "message": "from session probe · via relay\nhi",
                                            "props": {"agent": "probe", "relay": "rly"}}, token=self.tok["rly"])
        x.once()
        r = self.post(dm, "answer to probe", root=root["id"])
        out = self.post(dm, "to whom?")
        x.once()
        self.assertEqual([(e["role"], e["post"], e["thread"]) for e in self.events("probe")],
                         [("owner", r["id"], root["id"])])
        th = owner_api("GET", f"/posts/{out['id']}/thread")
        self.assertTrue(any("does not know which session" in th["posts"][i]["message"] for i in th["order"]))
        plain = owner_api("POST", "/posts", {"channel_id": dm, "message": "no relay mark", "props": {"agent": "probe"}},
                          token=self.tok["rly"])
        self.post(dm, "reply", root=plain["id"])
        x.once()
        self.assertEqual(len(self.events("probe")), 1, "a root without the relay mark is not a session's thread")

    def test_dead_token_file_skips_the_role_not_the_bridge(self):
        """A retired bot's token file left behind (the 01.12 outage): the bridge must still come up and deliver."""
        (self.tmp / "config" / "bots" / "it" / "beta").write_text("revoked-" + uuid.uuid4().hex)
        err = io.StringIO()
        with redirect_stderr(err):
            x = self.start()        # old code: Link() raises here, the whole connection never comes up
        self.assertNotIn("beta", x.bots)
        self.assertIn("beta", err.getvalue(), "the bridge said which role it skipped")
        p = self.post(self.dm("alpha"), "deploy please")
        m = self.post(self.ch, f"@{self.handle['alpha']} still working?", token=IT["AIMOST_IT_TOKEN_COLLEAGUE"])
        x.once()
        self.assertEqual(sorted(e["post"] for e in self.events("alpha")), sorted([p["id"], m["id"]]))

    def test_heartbeat(self):
        x = self.start()
        inbox.Inbox("alpha").put("x", sender="s")
        x.heartbeat(force=True)
        hb = heartbeat.fetch(lambda m, p: owner_api(m, p), self.uid["alpha"])
        self.assertEqual((hb["role"], hb["state"], hb["unread"]), ("alpha", "idle", 1))
        self.assertEqual(hb["hours"], {"open": True, "next_open": None, "until": None}, "no HOURS — always open")
        self.assertIsInstance(hb["tz"], int, "the owner's UTC offset travels with the beat")
        self.assertLess(heartbeat.age_s(hb), 30)
        self.assertIsNone(heartbeat.fetch(lambda m, p: owner_api(m, p), self.uid["rly"]), "the relay is not a role")

    def test_heartbeat_hours(self):
        x = self.start()
        x.c["HOURS"] = hours.DAYS[(datetime.now().weekday() + 1) % 7] + " 00-23"   # opens only tomorrow
        x.heartbeat(force=True)
        hb = heartbeat.fetch(lambda m, p: owner_api(m, p), self.uid["alpha"])
        self.assertFalse(hb["hours"]["open"])
        self.assertGreater(hb["hours"]["next_open"], int(time.time() * 1000), "the edge says until when")
        self.assertIsNone(hb["hours"]["until"])
        hours.set_exception(paths.state_dir(), "alpha", int(time.time() * 1000) + 3600_000, "cli")
        x.heartbeat(force=True)
        hb = heartbeat.fetch(lambda m, p: owner_api(m, p), self.uid["alpha"])
        self.assertTrue(hb["hours"]["open"], "an exception opens the role")
        self.assertIsNotNone(hb["hours"]["until"], "and says until when")
        x.c["HOURS"] = "nonsense 8"        # a key that cannot be parsed fails open, the exception still counts
        x.heartbeat(force=True)
        self.assertTrue(heartbeat.fetch(lambda m, p: owner_api(m, p), self.uid["alpha"])["hours"]["open"])
        hours.clear_exception(paths.state_dir(), "alpha")

    def test_held_events_wait_for_the_hours(self):
        self.write_env(f"HOURS={hours.DAYS[(datetime.now().weekday() + 1) % 7]} 00-23\n")   # opens tomorrow
        x = self.start()
        p = self.post(self.dm("alpha"), "the owner reaches at once")
        m = self.post(self.ch, f"@{self.handle['alpha']} outside hours", token=IT["AIMOST_IT_TOKEN_COLLEAGUE"])
        x.once()
        self.assertEqual([e["role"] for e in self.events("alpha")], ["owner"],
                         "outside the hours a colleague's post waits, the owner's goes")
        queued = [json.loads(l) for l in inbox.Inbox("alpha")._lines()]
        self.assertTrue(any(e.get("held") for e in queued), "the colleague's event is held, not dropped")
        self.write_env("HOURS=*\n")                                                        # the hours open
        self.assertEqual([(e["role"], e["post"]) for _, e in inbox.Inbox("alpha").unread(ack=True)],
                         [("owner", p["id"]), ("person", m["id"])], "in order, nothing lost")

    # ── answers and command posts need the edge of the test world ──────────────────────────────────────────────────
    def need_edge(self):
        if not IT.get("AIMOST_IT_EDGE_URL"):
            self.skipTest("no edge in the test world")

    def press(self, pid, action, token=None):
        owner_api("POST", f"/posts/{pid}/actions/{action}", {}, token=token)

    def test_button_answer_reaches_the_asker(self):
        self.need_edge()
        from aimost import post as postmod
        x = self.start()
        postmod.Poster("alpha", via="it", warn=lambda m: None).ask(
            {"parts": [{"title": "deploy now?", "text": "", "options": ["yes", "no"]}]})
        q = askstore.open_asks("alpha")[-1]
        try:
            self.press(q["post"], "p1o2", token=IT["AIMOST_IT_TOKEN_COLLEAGUE"])   # not an addressee: the edge refuses
        except mm.HTTPError:
            pass
        self.press(q["post"], "p1o1")
        x.once()
        x.once()
        ev = [e for e in self.events("alpha") if e["kind"] == "answer"]
        self.assertEqual(len(ev), 1, ev)
        self.assertEqual((ev[0]["role"], ev[0]["from"]), ("owner", "owner"))
        self.assertIn(f"answer to {q['q']} item 1 «deploy now?»: yes", ev[0]["text"])
        self.assertEqual(askstore.asks("alpha")[q["q"]]["state"], "answered")

    def command(self, role, sub, args, at=None, secret=None, root="", caller=None):
        payload = {"name": "agent", "sub": sub, "args": args,
                   "caller": caller or {"id": IT["AIMOST_IT_USER_ID_OWNER"], "username": "owner"}, "bot": self.uid[role],
                   "team_id": IT["AIMOST_IT_TEAM_ID"], "channel_id": self.ch, "root_id": root,
                   "at": int((at or time.time()) * 1000)}
        payload["sig"] = commands.sign(payload, secret or IT["AIMOST_IT_EDGE_SECRET"])
        return owner_api("POST", "/posts", {"channel_id": self.dm(role), "message": f"`/agent {sub}`",
                                            "props": {"aimost_command": payload}})

    def replies(self, pid):
        th = owner_api("GET", f"/posts/{pid}/thread")
        return [th["posts"][i]["message"] for i in th["order"] if i != pid]

    def test_session_command_becomes_an_event(self):
        self.need_edge()
        x = self.start()
        good = self.command("alpha", "ask", ["alpha", "status of the release?"])
        bad = self.command("alpha", "ask", ["alpha", "forged"], secret="wrong")
        x.once()
        ev = self.events("alpha")
        self.assertEqual([(e["kind"], e["role"], e["text"], e["post"]) for e in ev],
                         [("command", "owner", "/agent ask status of the release?", good["id"])])
        self.assertEqual(self.reactions(good["id"], "alpha"), ["mailbox_with_mail"])
        self.assertEqual(self.reactions(bad["id"], "alpha"), [])
        x.once()
        self.assertEqual(len(self.events("alpha")), 1, "once")

    def test_command_closed_to_the_caller(self):
        self.need_edge()
        x = self.start()
        cp = self.command("alpha", "mute", ["alpha"], root="t" * 26,
                          caller={"id": IT["AIMOST_IT_USER_ID_COLLEAGUE"], "username": "colleague"})
        x.once()
        self.assertTrue(any("is not open to you" in m for m in self.replies(cp["id"])))
        self.assertFalse((paths.inbox_dir() / "alpha.mute").exists())

    def test_tick_hooks_keep_the_pin(self):
        self.write_env("WAITING_POST=alpha\n")
        x = self.start()
        pins = owner_api("GET", f"/channels/{self.dm('alpha')}/pinned")
        self.assertTrue(any((pins["posts"][i].get("props") or {}).get("aimost_waiting") for i in pins["order"]),
                        "waiting.tick runs after a pass")

    def test_mute_command_in_a_thread(self):
        self.need_edge()
        x = self.start()
        root = "t" * 26
        cp = self.command("alpha", "mute", ["alpha"], root=root)
        x.once()
        self.assertIn(root, (paths.inbox_dir() / "alpha.mute").read_text())
        self.assertTrue(any("muted" in m for m in self.replies(cp["id"])))
        other = self.command("alpha", "mute", ["beta"], root=root)
        x.once()
        self.assertTrue(any("is not the bot of role beta" in m for m in self.replies(other["id"])))

    def test_stale_command_asks_the_caller(self):
        self.need_edge()
        x = self.start()
        cp = self.command("alpha", "ask", ["alpha", "old news"], at=time.time() - 3600)
        x.once()
        self.assertEqual(self.events("alpha"), [], "not run silently")
        th = owner_api("GET", f"/posts/{cp['id']}/thread")
        q = next(th["posts"][i] for i in th["order"] if (th["posts"][i].get("props") or {}).get("aimost_question"))
        self.assertIn("min old", q["message"])
        self.press(q["id"], "p1o1")
        x.once()
        x.once()
        ev = self.events("alpha")
        self.assertEqual([(e["kind"], e["text"]) for e in ev], [("command", "/agent ask old news")])


if __name__ == "__main__":
    unittest.main()
