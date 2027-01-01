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
import urllib.parse
import uuid
from contextlib import redirect_stderr
from datetime import datetime
from unittest import mock

import fakechat
from attested import ChatWorld, EdgeHook
from helpers import IsolatedTest
from itenv import IT, requires_mattermost

from aimost import (askstore, cli_bot, commands, connections, dispatch, heartbeat, hours, inbox, link, linkctx, paths,
                    prefixsuggest, services, trace)
from aimost import attest, loopcard
from aimost.names import P
from aimost import mattermost as mm
from aimost_admin import request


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


class RouteCheck(ChatWorld, IsolatedTest):
    """A rule's channel is looked for among the channels the role's bot is in, whatever team they belong to: a bot of a
    connection reads every team it joined, so a rule naming a channel of another team stays on."""

    def setUp(self):
        super().setUp()
        self.chat_world()

    def link_with(self, *lines):
        (paths.config_dir() / "connections" / "t.routes").write_text("\n".join(lines) + "\n")
        with redirect_stderr(self.err):
            return link.Link(self.conn())

    def test_a_channel_of_another_team_keeps_the_rule_on(self):
        eng = self.chat.team("english")
        self.chat.channel(eng, "general", "O", {self.ann, self.bot})
        self.err = io.StringIO()
        x = self.link_with("dm -> self", "mention -> self", "top general -> deployer", "thread -> self")
        self.assertEqual([r["line"] for r in x.rules()],
                         ["dm -> self", "mention -> self", "top general -> deployer", "thread -> self"])
        self.assertNotIn("is off", self.err.getvalue())
        self.assertEqual(x.relevant({"id": "P", "message": "hello", "root_id": "", "user_id": self.ann}, "deployer",
                                    {"name": "general", "type": "O"}), "channel")

    def test_a_channel_the_role_bot_is_not_in_is_off(self):
        eng = self.chat.team("english")
        self.chat.channel(eng, "ops", "O", {self.ann, self.rogue})     # another role's bot is there, not this one
        self.err = io.StringIO()
        x = self.link_with("dm -> self", "top ops -> deployer", "thread -> self")
        self.assertEqual([r["line"] for r in x.rules()], ["dm -> self", "thread -> self"])
        self.assertIn("ops", self.err.getvalue())
        self.assertIn("is off", self.err.getvalue())

    def test_a_server_error_keeps_the_rule_on(self):
        eng = self.chat.team("english")
        self.chat.channel(eng, "general", "O", {self.ann, self.bot})
        self.chat.fail_once = [rf"GET /users/{self.bot}/channels"]
        self.err = io.StringIO()
        x = self.link_with("dm -> self", "top general -> deployer", "thread -> self")
        self.assertEqual([r["line"] for r in x.rules()], ["dm -> self", "top general -> deployer", "thread -> self"])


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
    x.pressed = {}                    # post id → the edge's press records on it (what ``ctx.presses`` would read)
    x.ctx = types.SimpleNamespace(owner_ids=lambda role: {"OWN"}, edge="EDGE", edge_id=lambda: "EDGE",
                                  presses=lambda pid, who=None: x.pressed.get(pid, []))
    x.loop_free = set()
    x.loop_state_path, x.loop_tail = link.state_dir() / "t.loop-guard.json", 0
    x.ctx.owner_login = "own"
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
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 22)]
        x = fake_link(threads={"R": posts})
        p = {"id": "p21", "root_id": "R", "create_at": 21, "channel_id": "C"}
        self.assertTrue(x.loop_guard(p, "deployer", self.CH))
        self.assertTrue(x.loop_guard(p, "deployer", self.CH))
        self.assertEqual(len([s for s in x.sent if isinstance(s[2], dict) and "waiting for a person" in s[2].get("message", "")]), 1,
                         "said once per thread")
        self.assertFalse(x.loop_guard(dict(p, id="p20", create_at=20), "deployer", self.CH), "twenty in a row — fine")
        x.loop_free = {"agents"}
        self.assertFalse(x.loop_guard(p, "deployer", {"name": "agents", "type": "O"}))
        posts[3]["props"] = {"aimost_answers": {"1": {"user_id": "OWN"}}}
        x = fake_link(threads={"R": posts})
        self.assertTrue(x.loop_guard(p, "deployer", self.CH), "a property a bot patched is no person taking part")

    def _tripped(self, posts):
        x = fake_link(threads={"R": posts})
        p = {"id": posts[-1]["id"], "root_id": "R", "create_at": posts[-1]["create_at"], "channel_id": "C"}
        with mock.patch.object(loopcard.cardreq, "ask", return_value={"id": "CARD"}) as ask:
            self.assertTrue(x.loop_guard(p, "deployer", self.CH))
            self.assertTrue(x.loop_guard(p, "deployer", self.CH))
        self.assertEqual(ask.call_count, 1, "one card per pause")
        return x, p, ask.call_args

    def _press(self, x, option, uid="OWN", at=21.5, post="CARD"):
        q = loopcard.load(x)["R"]["q"]
        x.pressed[post] = [{"kind": "answer", "user_id": uid, "option": option, "at": at}]
        loopcard.on_answer(x, {"id": post, "channel_id": "C", "props": {P("question"): q}}, "deployer")

    def test_the_default_limit_is_twenty(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("AIMOST_LINK_LOOP_LIMIT", None)
            self.assertEqual(loopcard.limit(), 20)
            self.assertEqual(link.LOOP_LIMIT, 20)
            os.environ["AIMOST_LINK_LOOP_LIMIT"] = "7"
            self.assertEqual(loopcard.limit(), 7, "the variable still overrides the limit")

    def test_the_loop_guard_asks_the_owner_with_three_buttons(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 22)]
        x, p, call = self._tripped(posts)
        payload = call.args[5]
        self.assertEqual(payload["to"], ["own"])
        self.assertEqual(payload["mention"], ["own"])
        self.assertEqual(payload["spec"]["sink"], loopcard.SINK)
        self.assertEqual(payload["spec"]["parts"][0]["options"],
                         ["▶️ 20 more posts", "♾️ no limit in this thread", "⏹ stop the thread"])
        self.assertEqual(call.kwargs["root_id"], "R")
        self.assertFalse([s for s in x.sent if isinstance(s[2], dict) and "waiting for a person" in s[2].get("message", "")],
                         "the card, not the line")

    def test_the_ahead_card_comes_one_post_before_the_limit(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 20)]
        x = fake_link(threads={"R": posts})
        with mock.patch.object(loopcard.cardreq, "ask", return_value={"id": "CARD"}) as ask:
            self.assertFalse(x.loop_guard(dict(posts[18], root_id="R", channel_id="C"), "deployer", self.CH))
            ask.assert_not_called()
            self.assertFalse(x.loop_guard(dict(posts[19], root_id="R", channel_id="C"), "deployer", self.CH),
                             "the post is delivered: the thread has not stopped")
        self.assertEqual(ask.call_count, 1)
        payload = ask.call_args.args[5]
        self.assertEqual((payload["to"], payload["mention"], payload["spec"]["sink"]), (["own"], ["own"], loopcard.SINK))
        self.assertEqual(payload["spec"]["parts"][0]["options"],
                         ["▶️ 20 more posts", "♾️ no limit in this thread", "⏹ stop the thread"])
        self.assertEqual(ask.call_args.kwargs["root_id"], "R")
        t = loopcard.load(x)["R"]
        self.assertTrue(t.get("ahead"))
        self.assertFalse(t.get("paused"))
        self.assertTrue(t.get("q"))
        self.assertEqual(t.get("post"), "CARD")
        self.assertEqual(x.loop_tail, 19)
        self.assertFalse([s for s in x.sent if isinstance(s[2], dict) and "waiting for a person" in s[2].get("message", "")],
                         "no line: the thread goes on and the card is in advance")

    def test_an_ahead_answer_lets_the_thread_go_on_without_a_stop(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 20)]
        x = fake_link(threads={"R": posts})
        with mock.patch.object(loopcard.cardreq, "ask", return_value={"id": "CARD"}) as ask:
            self.assertFalse(x.loop_guard(dict(posts[-1], id="p19", root_id="R", channel_id="C"), "deployer", self.CH))
            self.assertEqual(ask.call_count, 1)
        self._press(x, 1, at=19.5)
        t = loopcard.load(x)["R"]
        self.assertFalse(t.get("paused"))
        self.assertEqual(t.get("reset_at"), 19.5)
        self.assertNotIn("ahead", t)
        self.assertNotIn("q", t)
        with mock.patch.object(loopcard.cardreq, "ask", side_effect=[{"id": "CARD2"}, {"id": "CARD3"}]) as ask:
            for i in range(20, 40):      # 19 more posts: the next ahead card; the 20th after the press: no stop
                posts.append({"id": f"p{i}", "user_id": "BOT", "create_at": i})
                self.assertFalse(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH),
                                 f"post {i} goes on")
            self.assertEqual(ask.call_count, 1, "the ahead card of the new chain, not a stop card")
            self.assertTrue(loopcard.load(x)["R"].get("ahead"))
            posts.append({"id": "p40", "user_id": "BOT", "create_at": 40})
            self.assertTrue(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH),
                            "twenty-one after the press stops, with no second card")
        self.assertEqual(ask.call_count, 1, "the card in advance is the card of this stop")

    def test_without_an_answer_the_stop_comes_once_with_no_second_card(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 20)]
        x = fake_link(threads={"R": posts})
        x.release_held = mock.Mock()
        with mock.patch.object(loopcard.cardreq, "ask", return_value={"id": "CARD"}) as ask:
            self.assertFalse(x.loop_guard(dict(posts[-1], id="p19", root_id="R", channel_id="C"), "deployer", self.CH))
            posts.append({"id": "p20", "user_id": "BOT", "create_at": 20})
            self.assertFalse(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH))
            self.assertEqual(x.loop_tail, 20, "the last post let through carries the warning")
            posts.append({"id": "p21", "user_id": "BOT", "create_at": 21})
            self.assertTrue(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH))
            self.assertTrue(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH))
        self.assertEqual(ask.call_count, 1, "one card for the chain: the ahead one")
        t = loopcard.load(x)["R"]
        self.assertTrue(t.get("paused"))
        self.assertEqual(t.get("post"), "CARD")
        loopcard.hold(x, "R", "p21", "deployer", "peer", "random")
        self._press(x, 1, at=21.5)
        self.assertFalse(loopcard.load(x)["R"].get("paused"))
        x.release_held.assert_called_once_with({"post": "p21", "who": "deployer", "role": "peer", "channel": "random"})

    def test_stop_pressed_in_advance_stops_at_the_limit_without_a_new_card(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 20)]
        x = fake_link(threads={"R": posts})
        with mock.patch.object(loopcard.cardreq, "ask", return_value={"id": "CARD"}) as ask:
            self.assertFalse(x.loop_guard(dict(posts[-1], id="p19", root_id="R", channel_id="C"), "deployer", self.CH))
            self._press(x, 3, at=19.5)
            self.assertFalse(loopcard.load(x)["R"].get("paused"), "said in advance: the thread is not stopped yet")
            posts.append({"id": "p20", "user_id": "BOT", "create_at": 20})
            self.assertFalse(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH),
                             "the twentieth post goes on as any under the limit")
            posts.append({"id": "p21", "user_id": "BOT", "create_at": 21})
            self.assertTrue(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH),
                            "the guard stops the thread at its limit, as it would anyway")
            self.assertTrue(loopcard.load(x)["R"].get("paused"))
        self.assertEqual(ask.call_count, 1, "stopped as the owner said, no new card")
        posts.append({"id": "h", "user_id": "H2", "create_at": 22.5})
        self.assertFalse(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH), "a person's post lifts it")
        self.assertFalse(loopcard.load(x)["R"].get("paused"))

    def test_no_limit_pressed_in_advance_turns_the_guard_off(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 20)]
        x = fake_link(threads={"R": posts})
        with mock.patch.object(loopcard.cardreq, "ask", return_value={"id": "CARD"}) as ask:
            self.assertFalse(x.loop_guard(dict(posts[-1], id="p19", root_id="R", channel_id="C"), "deployer", self.CH))
            self._press(x, 2, at=19.5)
            for i in range(20, 30):
                posts.append({"id": f"p{i}", "user_id": "BOT", "create_at": i})
                self.assertFalse(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH))
        self.assertEqual(ask.call_count, 1)
        self.assertTrue(loopcard.load(x)["R"].get("free"))

    def test_a_person_in_the_thread_ends_the_ahead_card_chain(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 20)]
        x = fake_link(threads={"R": posts})
        with mock.patch.object(loopcard.cardreq, "ask", side_effect=[{"id": "CARD"}, {"id": "CARD2"}]) as ask:
            self.assertFalse(x.loop_guard(dict(posts[-1], id="p19", root_id="R", channel_id="C"), "deployer", self.CH))
            self.assertEqual(ask.call_count, 1)
            posts.append({"id": "h", "user_id": "H2", "create_at": 19.5})
            posts.append({"id": "p20", "user_id": "BOT", "create_at": 20})
            self.assertFalse(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH))
            t = loopcard.load(x)["R"]
            self.assertNotIn("ahead", t)
            self.assertNotIn("q", t)
            for i in range(21, 39):     # 19 posts of the new chain after the person's post
                posts.append({"id": f"p{i}", "user_id": "BOT", "create_at": i})
                self.assertFalse(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH))
            self.assertEqual(ask.call_count, 2, "the new chain gets its own ahead card")
        self.assertTrue(loopcard.load(x)["R"].get("ahead"))

    def test_ahead_card_not_drawn_when_the_edge_is_down_keeps_the_stop_for_later(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 20)]
        x = fake_link(threads={"R": posts})
        self.assertFalse(x.loop_guard(dict(posts[-1], id="p19", root_id="R", channel_id="C"), "deployer", self.CH))
        self.assertNotIn("ahead", loopcard.load(x).get("R", {}))
        self.assertFalse([s for s in x.sent if isinstance(s[2], dict) and "waiting for a person" in s[2].get("message", "")],
                         "no line while the thread still goes on")
        for i in range(20, 22):
            posts.append({"id": f"p{i}", "user_id": "BOT", "create_at": i})
        self.assertTrue(x.loop_guard(dict(posts[-1], root_id="R", channel_id="C"), "deployer", self.CH))
        self.assertEqual(len([s for s in x.sent if isinstance(s[2], dict) and "waiting for a person" in s[2].get("message", "")]),
                         1, "the stop falls back to the line once")

    def test_more_counts_again_from_the_press(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 22)]
        x, p, _ = self._tripped(posts)
        self._press(x, 1, uid="H2", at=21.5)
        self.assertTrue(x.loop_guard(p, "deployer", self.CH), "a press of someone who is not the owner changes nothing")
        loopcard.hold(x, "R", "p21", "deployer", "peer", "random")
        x.release_held = mock.Mock()
        self._press(x, 1, at=21.5)
        self.assertFalse(x.loop_guard(p, "deployer", self.CH), "the press is a person's word")
        x.release_held.assert_called_once_with({"post": "p21", "who": "deployer", "role": "peer", "channel": "random"})
        self.assertNotIn("held", loopcard.load(x)["R"])
        posts += [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(22, 43)]
        with mock.patch.object(loopcard.cardreq, "ask", return_value={"id": "CARD2"}) as ask:
            self.assertFalse(x.loop_guard(dict(p, id="p40", create_at=40), "deployer", self.CH),
                             "nineteen after the press: the card in advance, the thread goes on")
            self.assertEqual(ask.call_count, 1)
            self.assertFalse(x.loop_guard(dict(p, id="p41", create_at=41), "deployer", self.CH), "twenty after the press")
            self.assertTrue(x.loop_guard(dict(p, id="p42", create_at=42), "deployer", self.CH),
                            "twenty-one after the press stops, with the card already out")
        self.assertEqual(ask.call_count, 1, "no second card for the stop")

    def test_no_limit_holds_for_this_thread_across_a_restart(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 30)]
        x, p, _ = self._tripped(posts)
        self._press(x, 2)
        y = fake_link(threads={"R": posts, "S": [dict(r, id="S" if r["id"] == "R" else r["id"]) for r in posts]})
        self.assertFalse(y.loop_guard(dict(p, id="p29", create_at=29), "deployer", self.CH))
        with mock.patch.object(loopcard.cardreq, "ask", return_value={"id": "CARD3"}):
            self.assertTrue(y.loop_guard(dict(p, id="p29", root_id="S", create_at=29), "deployer", self.CH),
                            "another thread keeps the guard")

    def test_stop_keeps_the_thread_paused_without_a_new_card(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 22)]
        x, p, _ = self._tripped(posts)
        loopcard.hold(x, "R", "p21", "deployer", "peer", "random")
        x.release_held = mock.Mock()
        self._press(x, 3)
        x.release_held.assert_not_called()
        with mock.patch.object(loopcard.cardreq, "ask") as ask:
            self.assertTrue(x.loop_guard(dict(p, id="p22", create_at=22), "deployer", self.CH))
        ask.assert_not_called()
        posts.append({"id": "h", "user_id": "H2", "create_at": 22.5})
        self.assertFalse(x.loop_guard(dict(p, id="h", create_at=22.5), "deployer", self.CH), "a person's post lifts it")
        self.assertFalse(loopcard.load(x)["R"]["paused"])

    def test_the_edges_own_buttons_decline_stops_own_answer_goes_on(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 22)]
        x, p, _ = self._tripped(posts)
        q = loopcard.load(x)["R"]["q"]
        x.pressed["CARD"] = [{"kind": "answer", "user_id": "OWN", "declined": True, "at": 21.5}]
        loopcard.on_answer(x, {"id": "CARD", "props": {P("question"): q}}, "deployer")
        self.assertTrue(loopcard.load(x)["R"]["paused"])
        loopcard.save(x, {})
        x, p, _ = self._tripped(posts)
        q = loopcard.load(x)["R"]["q"]
        x.pressed["CARD"] = [{"kind": "answer", "user_id": "OWN", "text": "go on, but sum up", "at": 21.5}]
        loopcard.on_answer(x, {"id": "CARD", "props": {P("question"): q}}, "deployer")
        self.assertFalse(x.loop_guard(p, "deployer", self.CH))

    def test_a_person_post_no_bot_got_still_ends_the_pause(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 22)]
        x, p, _ = self._tripped(posts)
        posts.append({"id": "h", "user_id": "H2", "create_at": 21.2})      # a colleague, no mention: no bot gets it
        posts += [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(22, 43)]
        self.assertFalse(x.loop_guard(dict(p, id="p22", create_at=22), "deployer", self.CH))
        self.assertFalse(loopcard.load(x)["R"]["paused"])
        with mock.patch.object(loopcard.cardreq, "ask", return_value={"id": "CARD2"}) as ask:
            self.assertFalse(x.loop_guard(dict(p, id="p40", create_at=40), "deployer", self.CH),
                             "nineteen after the person: the ahead card")
            self.assertTrue(x.loop_guard(dict(p, id="p42", create_at=42), "deployer", self.CH))
        self.assertEqual(ask.call_count, 1, "the new chain asks in advance, once")

    def test_a_post_stopped_for_two_of_our_bots_is_handed_to_both(self):
        x = fake_link()
        loopcard.hold(x, "R", "p7", "deployer", "peer", "random")
        loopcard.hold(x, "R", "p7", "reviewer", "peer", "random")
        loopcard.hold(x, "R", "p7", "deployer", "peer", "random")
        self.assertEqual([h["who"] for h in loopcard.load(x)["R"]["held"]], ["reviewer", "deployer"])

    def test_the_last_post_let_through_carries_the_warning(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 21)]
        x = fake_link(threads={"R": posts})
        self.assertFalse(x.loop_guard({"id": "p20", "root_id": "R", "create_at": 20, "channel_id": "C"}, "deployer", self.CH))
        self.assertEqual(x.loop_tail, link.LOOP_LIMIT)
        self.assertIn("mention @own", loopcard.warning("own"))

    def test_a_forged_record_post_is_a_post_in_the_loop_guards_count(self):
        base = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
               [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 21)]
        forged = {"id": "f", "user_id": "BOT", "create_at": 21, "props": {"aimost_press": {"post": "p1", "kind": "answer",
                                                                                            "user_id": "H1"}}}
        x = fake_link(threads={"R": base + [forged]})
        p = {"id": "f", "root_id": "R", "create_at": 21, "channel_id": "C"}
        self.assertTrue(x.loop_guard(p, "deployer", self.CH), "twenty-one posts of the bot, one of them dressed as a record")

    def test_the_owners_press_resets_the_loop_guard_only_through_the_edges_record(self):
        def press(author, uid="OWN", post="p3"):
            return {"id": "rec", "user_id": author, "create_at": 3.5,
                    "props": {"aimost_press": {"post": post, "kind": "answer", "user_id": uid}}}
        base = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
               [{"id": f"p{i}", "user_id": "BOT", "create_at": i} for i in range(1, 22)]
        p = {"id": "p21", "root_id": "R", "create_at": 21, "channel_id": "C"}
        for author, uid, why in (("EDGE", "OWN", "the edge's record of the owner's press"),):
            x = fake_link(threads={"R": base + [press(author, uid)]})
            self.assertFalse(x.loop_guard(p, "deployer", self.CH), why)
        for author, uid, why in (("BOT", "OWN", "a record a bot wrote"),
                                 ("EDGE", "H2", "a press by someone who is not the owner")):
            x = fake_link(threads={"R": base + [press(author, uid)]})
            self.assertTrue(x.loop_guard(p, "deployer", self.CH), why)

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
        cp = {"id": "CP", "channel_id": "D", "user_id": "EDGE", "props": {"aimost_command": {"caller": {"id": "H1"}}}}
        ran = []
        x.run_command = lambda p, who, payload: ran.append(p["id"])
        x.api = lambda method, path, body=None, who=None: x.sent.append((method, path, body)) or \
            (cp if path == "/posts/CP" else {})

        def press(uid, option, claim=True):
            x.pressed["Q"] = [{"kind": "answer", "part": "1", "user_id": uid, "option": option}]
            x.on_command_answer({"id": "Q", "props": {"aimost_question": "ask-1", "aimost_answers": {
                "1": {"user_id": uid, "option": option}} if claim else {}}}, "deployer")
        askstore.ask_record("deployer", {"q": "ask-1", "post": "Q", "via": "t", "state": "open"})
        x.commands = {"done": [], "asked": {"ask-1": "CP"}}
        press("OWN", 1)
        self.assertEqual((ran, x.commands["asked"]), ([], {"ask-1": "CP"}), "a non-caller's press does not count")
        x.pressed.clear()
        x.on_command_answer({"id": "Q", "props": {"aimost_question": "ask-1", "aimost_answers": {
            "1": {"user_id": "H1", "option": 1}}}}, "deployer")
        self.assertEqual((ran, x.commands["asked"]), ([], {"ask-1": "CP"}), "the caller's claim in the props, no record")
        press("H1", 1)
        self.assertEqual(ran, ["CP"])
        x.commands = {"done": [], "asked": {"ask-1": "CP"}}
        press("H1", 2)
        self.assertEqual((ran, x.commands["done"]), (["CP"], ["CP"]), "no — dropped, not run")
        self.assertIn("Dropped.", [(b or {}).get("message") for _, _, b in x.sent])
        x.commands = {"done": [], "asked": {"ask-1": "CP"}}
        askstore.ask_record("deployer", {"q": "ask-1", "post": "ELSEWHERE", "via": "t", "state": "open"})
        press("H1", 1)                            # a post the bot made up with the asked id: it is not the question's post
        self.assertEqual(ran, ["CP"])
        askstore.ask_record("deployer", {"q": "ask-1", "post": "Q", "via": "t", "state": "open"})
        x.commands = {"done": [], "asked": {"ask-1": "CP"}}
        cp["user_id"] = "BOT"                     # the command post is not the edge's: not run, whoever pressed
        press("H1", 1)
        self.assertEqual(ran, ["CP"])

    def test_command_key(self):
        x = fake_link({"EDGE_SECRET": "s", "EDGE_KEY_ID": "k1"})
        self.assertEqual(x.command_key({"kid": "k1"}), "s")
        self.assertEqual(x.command_key({}), "s")
        self.assertIsNone(x.command_key({"kid": "k2"}))
        self.assertIsNone(fake_link().command_key({}))


# ── the decision log: what a pass records about each post ──────────────────────────────────────────────────────────────


class EdgeCards(ChatWorld, IsolatedTest):
    """(delivery: "An edge card is read as its requester's own post") a card of the edge account naming one of the bridge's
    bots is that bot's question or confirmation, never a message. (authority: "A confirmation card closes at the end of
    its life") the bridge's pass closes a confirmation past its life."""

    CH = {"type": "D", "name": "a__b"}

    def card(self, requester="BOT", author="EDGE", props=None):
        return {"id": "K1", "user_id": author, "channel_id": "C", "message": "❓ deploy?", "create_at": 10, "update_at": 20,
                "props": dict({"aimost_card": {"kind": "ask", "q": "ask-1", "requester": requester, "request": "R",
                                               "nonce": "n"}, "aimost_answers": {"1": {"option": 1}}}, **(props or {}))}

    def feed(self, post):
        x = fake_link()
        x.put = lambda *a, **k: x.sent.append(("put", a, k))
        x.react = lambda *a, **k: x.sent.append(("react", a))
        x.loop_note = lambda p: None
        x.delivered, x.unrouted = {}, {}
        x.relevant = lambda *a: None                 # no rule routes it: only the card's own path can act on it
        x.trace_not_routed = lambda *a, **k: None
        x.role = lambda uid, who=None: "person"
        seen = []
        with mock.patch.object(link.waiting, "on_post", lambda conn, p, who=None: seen.append((p["id"], who))):
            x.on_post(post, "deployer", {"since": 0, "seen": []}, self.CH, 0)
        return x, seen

    def test_a_press_on_a_confirmation_reaches_the_late_reader(self):
        """(authority, "A press on a confirmation reaches the session") a confirm record of this bot, posted or kept in the
        card, is read by confirm.late_presses for that card; another bot's record is not."""
        got = []
        rec = {"id": "R1", "user_id": "EDGE", "channel_id": "C", "message": "🔒", "create_at": 10, "update_at": 10,
               "props": {"aimost_press": {"post": "K1", "kind": "confirm", "requester": "BOT", "user_id": "U"}}}
        card = self.card(props={"aimost_card": {"kind": "confirm", "id": "c1", "requester": "BOT", "request": "R",
                                                "nonce": "n"}})
        other = dict(rec, props={"aimost_press": dict(rec["props"]["aimost_press"], requester="OTHER")})
        with mock.patch.object(link.confirm, "late_presses",
                               lambda conn, who, call, post_id, put: got.append((who, post_id)) or []):
            for post in (rec, card, other):
                self.feed(post)
        self.assertEqual(got, [("deployer", "K1"), ("deployer", "K1")])

    # ── the end of a confirmation's life ──
    def expired_world(self, age=None, life=None):
        """A confirmation whose short wait ended unpressed, ``age`` seconds after its post (default: past its life), and
        a Link of the connection: (the card, its id, the link, the events it put)."""
        from aimost import confirm
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")
        self.start_edge()
        os.environ["AIMOST_CONFIRM_EVERY_S"] = "0.05"
        self.addCleanup(os.environ.pop, "AIMOST_CONFIRM_EVERY_S", None)
        with self.assertRaises(confirm.ConfirmError):
            confirm.request("deployer", {"do": "deploy", "why": "asked", "steps": ["one"], "keeps": "data",
                                         "rollback": "undo", "commands": ["deploy.sh prod"]}, via="t", timeout=0.1,
                            life=life)
        (card,) = self.cards()
        cid = card["props"]["aimost_card"]["id"]
        self.age(cid, confirm.TTL_S + 60 if age is None else age)
        x = fake_link(c=self.conn())
        x.bots = {"deployer": "tok-deployer"}
        x.api = lambda m, path, b=None, who=None: link.Link.api(x, m, path, b, who)
        events = []
        p = mock.patch.object(link.waiting, "put_event", lambda *a, **k: events.append((a, k)))
        p.start()
        self.addCleanup(p.stop)
        return card, cid, x, events

    def age(self, cid, seconds):
        f = paths.marks_dir() / "deployer" / "pending" / f"{cid}.json"
        rec = json.loads(f.read_text())
        rec["posted"] = time.time() - seconds
        f.write_text(json.dumps(rec))

    def test_the_bridge_closes_an_expired_confirmation(self):
        from aimost import confirm
        card, cid, x, events = self.expired_world()
        for fn in link.TICK_HOOKS[1:2]:
            fn(x)                                  # the bridge's pass
        got = self.chat.posts[card["id"]]
        self.assertTrue(got["message"].endswith("⌛ expired without an answer"), got["message"])
        self.assertEqual(self.buttons(got), {})
        self.assertEqual(confirm.pending_record("deployer", cid)["outcome"]["closed"], "expired")
        self.assertEqual(events, [], "an expiry puts no event")
        n = len(self.commands_seen)
        x.expire_confirmations()
        self.assertEqual(len(self.commands_seen), n, "closed once: the next pass asks the edge nothing")

    def test_a_confirmation_within_its_life_is_left_open(self):
        card, cid, x, events = self.expired_world(age=60)
        x.expire_confirmations()
        self.assertEqual(sorted(self.buttons(self.chat.posts[card["id"]])), ["✅ Confirm", "❌ Cancel"])

    def test_a_card_closes_at_the_end_of_its_own_life(self):
        """(authority, "A confirmation lives its own life") a card asked for an hour is open 20 minutes after its post,
        and a ✅ then writes the mark; the bridge closes it after the hour."""
        from aimost import confirm
        card, cid, x, events = self.expired_world(age=1200, life=3600)
        x.expire_confirmations()
        self.assertEqual(sorted(self.buttons(self.chat.posts[card["id"]])), ["✅ Confirm", "❌ Cancel"])
        self.age(cid, 3600 + 60)
        x.expire_confirmations()
        self.assertTrue(self.chat.posts[card["id"]]["message"].endswith("⌛ expired without an answer"))
        self.assertEqual(confirm.pending_record("deployer", cid)["outcome"]["closed"], "expired")

    def test_a_pressed_confirmation_is_not_expired(self):
        from aimost import confirm
        card, cid, x, events = self.expired_world(age=60)
        self.press_button(card, "✅ Confirm", self.ann)                 # minute 14
        self.age(cid, confirm.TTL_S + 60)                               # the pass at minute 16
        x.expire_confirmations()
        got = self.chat.posts[card["id"]]
        self.assertNotIn("expired", got["message"])
        self.assertIn("✅ confirmed — @ann", got["message"])
        ((args, kw),) = events
        self.assertEqual((args[0], kw["kind"]), ("deployer", "answer"))
        self.assertEqual(confirm.pending_record("deployer", cid)["outcome"]["answer"], "yes")

    def test_the_bridge_tries_again_after_the_edge_did_not_answer(self):
        from aimost import confirm
        card, cid, x, events = self.expired_world()
        self.edge_down()
        x.expire_confirmations()
        self.assertNotIn("outcome", confirm.pending_record("deployer", cid))
        self.assertEqual(sorted(self.buttons(self.chat.posts[card["id"]])), ["✅ Confirm", "❌ Cancel"])
        self.chat.commands_hook = self._execute                          # the edge is back
        x.expire_confirmations()
        self.assertTrue(self.chat.posts[card["id"]]["message"].endswith("⌛ expired without an answer"))
        self.assertEqual(confirm.pending_record("deployer", cid)["outcome"]["closed"], "expired")

    def test_a_refused_close_is_logged(self):
        """An edge refusal of the close (a props prefix mismatch) does not pass by itself: each pass says it."""
        from aimost import confirm
        card, cid, x, events = self.expired_world()
        why = "props prefix mismatch — the request carries x, this edge reads y"
        self.chat.commands_hook = lambda caller, body: {"text": "refused: " + why}
        lines = []
        with mock.patch.object(link, "log", lines.append):
            x.expire_confirmations()
        self.assertNotIn("outcome", confirm.pending_record("deployer", cid))
        self.assertIn(f"[{x.name}] deployer: confirmation {cid}: the card is not closed — the edge refused: {why}", lines)

    def test_a_card_closed_to_the_bot_is_tried_again(self):
        """A 403 on the card is not "gone": the record keeps no outcome, and a later pass closes the card."""
        import fakechat
        from aimost import confirm
        card, cid, x, events = self.expired_world()

        def forbidden(method, path):
            if method == "GET" and path == f"/posts/{card['id']}":
                raise fakechat.err(path, 403)
        self.api_hook = forbidden
        x.expire_confirmations()
        self.assertNotIn("outcome", confirm.pending_record("deployer", cid))
        self.api_hook = None
        x.expire_confirmations()
        self.assertEqual(confirm.pending_record("deployer", cid)["outcome"]["closed"], "expired")

    def test_a_record_older_than_a_week_is_left(self):
        from aimost import confirm
        card, cid, x, events = self.expired_world(age=confirm.PENDING_KEEP_S + 60)
        x.expire_confirmations()
        self.assertEqual(sorted(self.buttons(self.chat.posts[card["id"]])), ["✅ Confirm", "❌ Cancel"])

    def test_an_edge_card_is_not_a_message(self):
        x, seen = self.feed(self.card())
        self.assertEqual(seen, [("K1", "deployer")], "its press reaches the role's question upkeep")
        self.assertEqual([c for c in x.sent if c[0] in ("put", "react")], [], "no inbox gets a message for it")

    def test_an_edge_card_of_another_bot_is_ignored(self):
        x, seen = self.feed(self.card(requester="STRANGER"))
        self.assertEqual(seen, [])
        self.assertEqual([c for c in x.sent if c[0] in ("put", "react")], [])

    def test_the_same_shape_from_another_author_is_an_ordinary_post(self):
        x, seen = self.feed(self.card(author="H1"))
        self.assertEqual(seen, [], "a person's post with the property is not a card")


class EdgeStatusLine(IsolatedTest):
    """(delivery) the edge's status line of an admin request is the edge's service line: no role is woken by it and no
    peer mark is set — the asking bot reads it through the API."""

    CH = {"type": "O", "name": "ops"}

    def line(self, author="EDGE"):
        return {"id": "S1", "user_id": author, "channel_id": "C", "root_id": "R0", "message": "🛠 posts-delete — waiting",
                "create_at": 10, "update_at": 10,
                "props": {"aimost_admin_status": {"card": "K1", "result": "waiting", "until": 99}}}

    def test_the_edges_status_line_is_not_a_message(self):
        x = fake_link()
        x.relevant = mock.Mock(side_effect=AssertionError("a status line must not be routed"))
        x.on_post(self.line(), "deployer", {"since": 0, "seen": []}, self.CH, 0)
        x.relevant.assert_not_called()

    def test_only_the_edges_line_is_a_status_line(self):
        self.assertTrue(attest.is_status_post(self.line(), "EDGE"))
        self.assertTrue(attest.is_edge_post(self.line(), "EDGE"), "not a person taking part in the thread")
        self.assertFalse(attest.is_status_post(self.line(author="H1"), "EDGE"), "a person's post of the same shape")
        self.assertFalse(attest.is_status_post(self.line(), ""))


class Trace(IsolatedTest):
    CH_OPS = {"id": "C", "name": "ops", "type": "O"}
    CH_RND = {"id": "C", "name": "random", "type": "O"}
    DM = {"id": "C", "name": "own__me-deployer", "type": "D"}

    def setUp(self):
        super().setUp()
        (paths.config_dir() / "connections").mkdir(parents=True)
        (paths.config_dir() / "connections" / "t.env").write_text("URL=http://x\nOWNER=own\nSESSIONS=deployer\n")

    def world(self, c=None, threads=None):
        x = fake_link(c, threads)
        x.delivered, x.unrouted, x.full_end = {}, {}, 0.0
        x.ctx = types.SimpleNamespace(owner_ids=lambda role: {"OWN"}, state=lambda s: self.tmp / f"{s}.json",
                                      edge="EDGE", edge_id=lambda: "EDGE", presses=lambda pid, who=None: [])
        x.unrouted_path, x.delivered_path = self.tmp / "u.json", self.tmp / "d.json"
        return x

    def post(self, x, msg, user="H1", root="", ch=None, pid="a" * 26, **kw):
        p = {"id": pid, "message": msg, "root_id": root, "user_id": user, "channel_id": "C", "create_at": 100,
             "update_at": 100, **kw}
        x.on_post(p, "deployer", {"since": 0, "seen": [], "got": []}, ch or self.DM, 50)
        return p

    def recs(self, *codes):
        return [r for r in trace.read_all() if not codes or r["code"] in codes]

    def test_routed_to_a_cli_role(self):
        inbox.set_mode("deployer", "cli")
        x = self.world()
        self.post(x, "@me-deployer can you look at the build, mail me at bob@example.com", ch=self.CH_RND, pid="p" * 26)
        (routed,) = self.recs("routed")
        self.assertEqual((routed["src"], routed["role"], routed["conn"], routed["post"], routed["thread"],
                          routed["channel"], routed["from"], routed["sender"], routed["data"]["rule"]),
                         ("link", "deployer", "t", "p" * 26, "p" * 26, "random", "h1", "person", "mention"))
        self.assertIn("mention", routed["why"])
        self.assertEqual(routed["preview"], "@me-deployer can you look at the build, mail me at <email>")
        (ev,) = self.recs("event-written")
        self.assertEqual((ev["post"], ev["role"], ev["line"]), ("p" * 26, "deployer", 1), "the story joins on the post id")
        self.assertEqual([r["code"] for r in trace.read_all()].count("not-routed"), 0)

    def test_a_dm_and_a_thread_name_their_rule(self):
        x = self.world(threads={"R": [{"id": "R", "user_id": "BOT", "message": "release", "create_at": 1}]})
        self.post(x, "hi", ch=self.DM, pid="d" * 26)
        self.post(x, "and also", user="H2", root="R", ch=self.CH_RND, pid="e" * 26)
        self.assertEqual([(r["post"][0], r["data"]["rule"]) for r in self.recs("routed")], [("d", "dm"), ("e", "thread")])
        self.assertEqual(self.recs("routed")[1]["thread"], "R")

    def test_a_thread_route_names_where_it_went(self):
        x = self.world({"THREAD_ROUTE": "deployer=true"})
        with mock.patch.object(connections, "thread_route", lambda c, who, root: "reviewer"):
            self.post(x, "hi", ch=self.DM, pid="d" * 26)
        (r,) = self.recs("routed")
        self.assertEqual((r["role"], r["data"]["to"]), ("deployer", "reviewer"))
        self.assertEqual(self.recs("event-written")[0]["role"], "reviewer")

    def test_a_bot_of_the_connection_is_marked_trusted(self):
        x = self.world()
        x.ids["alpha"], x.bots["alpha"], x.handle["alpha"] = "PBO", "tok2", "me-alpha"
        x.users["PBO"] = {"is_bot": True, "username": "playbooks-bot"}
        self.post(x, f"@{x.handle['deployer']} step 0820 started", user="PBO", ch=self.CH_RND, pid="b" * 26)
        (_, ev), = inbox.Inbox("deployer").unread()
        self.assertEqual((ev["role"], ev.get("trusted_bot")), ("peer", True))

    def test_a_released_held_post_keeps_the_trusted_flag(self):
        x = self.world()
        x.ids["alpha"], x.bots["alpha"], x.handle["alpha"] = "PBO", "tok2", "me-alpha"
        x.users["PBO"] = {"is_bot": True, "username": "playbooks-bot"}
        post = {"id": "p" * 26, "user_id": "PBO", "message": "@me-deployer ping", "root_id": "", "channel_id": "C"}
        x.api = lambda method, path, body=None, who=None: post if method == "GET" else {}
        x.release_held({"who": "deployer", "post": "p" * 26, "role": "peer", "channel": "random"})
        (_, ev) = inbox.Inbox("deployer").unread()[-1]
        self.assertEqual((ev["role"], ev.get("trusted_bot")), ("peer", True))

    def test_a_foreign_bot_in_peer_bots_is_trusted_and_another_is_not(self):
        cfg = paths.config_dir()
        cfg.mkdir(parents=True, exist_ok=True)
        (cfg / "peer-bots").write_text("@ci-bot\n", encoding="utf-8")
        x = self.world()
        x.users["B9"] = {"is_bot": True, "username": "ci-bot"}
        x.users["B8"] = {"is_bot": True, "username": "stranger-bot"}
        self.post(x, "@me-deployer build is green", user="B9", ch=self.CH_RND, pid="c" * 26)
        (_, ev) = inbox.Inbox("deployer").unread()[-1]
        self.assertEqual((ev["role"], ev.get("trusted_bot")), ("peer", True))
        self.post(x, "@me-deployer build failed", user="B8", ch=self.CH_RND, pid="d" * 26)
        (_, ev) = inbox.Inbox("deployer").unread()[-1]
        self.assertEqual((ev["role"], ev.get("trusted_bot")), ("peer", None))

    def test_people_talk_leaves_nothing(self):
        x = self.world(threads={"a" * 26: [{"id": "a" * 26, "user_id": "H1", "message": "lunch", "create_at": 1}]})
        self.post(x, "lunch anyone?", user="H1", ch=self.CH_RND, pid="a" * 26)                       # top level, no owner
        self.post(x, "sure", user="H2", root="a" * 26, ch=self.CH_RND, pid="b" * 26)                 # people in a thread
        self.post(x, "@h2 look", user="H1", root="a" * 26, ch=self.CH_RND, pid="c" * 26)
        self.post(x, "build is green", user="B9", ch=self.CH_RND, pid="d" * 26)                      # a foreign bot, no mention
        self.assertEqual(self.recs(), [])

    def test_a_bot_that_does_not_name_the_role_leaves_nothing_but_a_mention_does(self):
        x = self.world()
        x.users["B9"] = {"is_bot": True, "username": "ci-bot"}
        self.post(x, "build is green", user="B9", ch=self.CH_RND, pid="d" * 26)
        self.assertEqual(self.recs(), [])

    def test_a_named_role_with_no_rule_is_not_routed(self):
        x = self.world()
        x.routes = link.parse_routes("dm -> self\n")          # no mention rule: the post names the bot and arrives nowhere
        self.post(x, "@me-deployer ping", ch=self.CH_RND, pid="m" * 26)
        (r,) = self.recs("not-routed")
        self.assertEqual((r["data"]["rule"], r["role"], r["post"]), ("no-rule", "deployer", "m" * 26))
        self.assertEqual(self.recs("routed", "event-written"), [])

    def test_a_muted_thread(self):
        inbox.Inbox("deployer").subscribe("mute", "r" * 26)
        x = self.world(threads={"r" * 26: [{"id": "r" * 26, "user_id": "BOT", "message": "release", "create_at": 1}]})
        self.post(x, "and also", user="H2", root="r" * 26, ch=self.CH_RND, pid="m" * 26)
        (r,) = self.recs("not-routed")
        self.assertEqual((r["data"]["rule"], r["thread"], r["post"]), ("muted", "r" * 26, "m" * 26))
        self.assertIn("mute", r["why"])

    def test_unrouted_owner_post_no_rule_and_unknown_addressee(self):
        x = self.world({"CHANNEL_OWNERS": "ops:deployer"})
        x.delivered, x.full_end = {}, 20.0
        x.exists = lambda n: n != "ghost"
        x.unrouted = {"A": {"p": {"id": "A", "message": "anyone? bob@example.com", "channel_id": "C", "root_id": ""},
                            "hit": False, "passes": 1, "who": "deployer", "expect": True, "at": 10.0},
                      "B": {"p": {"id": "B", "message": "@ghost look", "channel_id": "C", "root_id": "RB"},
                            "hit": False, "passes": 1, "who": "deployer", "expect": False, "at": 10.0},
                      "C": {"p": {"id": "C", "message": "@h2 lunch?", "channel_id": "C"},
                            "hit": False, "passes": 1, "who": "deployer", "expect": True, "at": 10.0}}
        x.handle = {"deployer": "me-deployer"}
        x.warn_unrouted()
        a, b = self.recs("not-routed")
        self.assertEqual((a["post"], a["data"]["rule"], a["sender"], a["role"]), ("A", "no-rule", "owner", "deployer"))
        self.assertNotIn("example.com", json.dumps(a))
        self.assertEqual((b["post"], b["data"]["rule"], b["thread"]), ("B", "unknown-addressee", "RB"))
        self.assertIn("ghost", b["why"])
        self.assertEqual(len(self.recs()), 2, "a post addressed to people is not a miss: no record")

    def test_loop_guard_and_edge_pause(self):
        posts = [{"id": "R", "user_id": "H1", "create_at": 0}] + \
                [{"id": f"p{i}", "user_id": "B9", "create_at": i} for i in range(1, 22)]
        x = self.world(threads={"R": posts})
        p = {"id": "p21", "message": "@me-deployer again", "root_id": "R", "user_id": "B9", "create_at": 21, "update_at": 21,
             "channel_id": "C"}
        x.role = lambda uid, who=None: "peer"
        x.on_post(p, "deployer", {"since": 0, "seen": [], "got": []}, self.CH_RND, 0)
        (g,) = self.recs("not-routed")
        self.assertEqual((g["data"]["rule"], g["post"], g["thread"]), ("loop-guard", "p21", "R"))
        x2 = self.world()
        x2.edge_paused = lambda p, who: True
        self.post(x2, "@me-deployer hi", ch=self.CH_RND, pid="q" * 26)
        self.assertEqual([r["data"]["rule"] for r in self.recs("not-routed")], ["loop-guard", "edge-paused"])
        self.assertEqual(self.recs("routed"), [])

    def test_the_owners_typed_answer_and_reaction_count_as_the_owners_word(self):
        x = self.world()
        self.post(x, "yes, go ahead", user="OWN", ch=self.DM, pid="o" * 26)
        (e,) = [e for _, e in inbox.Inbox("deployer").unread(ack=True)]
        self.assertEqual((e["kind"], e["role"], e["text"]), ("message", "owner", "yes, go ahead"))
        mine = {"id": "b" * 26, "user_id": "BOT", "message": "deploy?", "root_id": "", "channel_id": "C", "create_at": 1,
                "update_at": 2, "metadata": {"reactions": [{"user_id": "OWN", "emoji_name": "white_check_mark"}]}}
        x.on_reactions(mine, "deployer", {"rx": {}}, self.DM)
        (e,) = [e for _, e in inbox.Inbox("deployer").unread(ack=True)]
        self.assertEqual((e["kind"], e["role"]), ("reaction", "owner"))
        other = dict(mine, id="c" * 26, metadata={"reactions": [{"user_id": "H1", "emoji_name": "white_check_mark"},
                                                               {"user_id": "B9", "emoji_name": "+1"}]})
        x.on_reactions(other, "deployer", {"rx": {}}, self.DM)
        self.assertEqual(inbox.Inbox("deployer").unread(), [], "a person's or a bot's reaction is not the owner's")

    # ── command posts: only the edge account writes them (commands spec)
    def command_post(self, user, sub="ask", args=("deployer", "status?"), secret="s", root=""):
        payload = {"name": "agent", "sub": sub, "args": list(args), "caller": {"id": "OWN", "username": "own"},
                   "bot": "BOT", "at": int(time.time() * 1000), "root_id": root, "channel_id": "C", "team_id": "T"}
        payload["sig"] = commands.sign(payload, secret)
        return {"id": "CP", "user_id": user, "channel_id": "C", "message": "`/agent`", "create_at": 100, "update_at": 100,
                "props": {"aimost_command": payload}}

    def command_world(self):
        x = self.world({"EDGE_SECRET": "s"})
        x.commands_path = self.tmp / "c.json"
        x.commands = {"done": [], "asked": {}}
        return x

    def test_a_command_post_by_a_bot_is_not_run(self):
        for author in ("BOT", "B9", "OWN"):               # the role's own bot, another bot, even the owner's own account
            with self.subTest(author=author):
                x = self.command_world()
                x.on_post(self.command_post(author), "deployer", {"since": 0, "seen": [], "got": []}, self.DM, 50)
                self.assertEqual(inbox.Inbox("deployer").unread(), [], "a valid signature and the owner as caller change nothing")
                self.assertEqual(x.commands["done"], ["CP"], "marked done")
                self.assertEqual([m for m in x.sent if m[0] == "POST"], [], "no reply — no free probe for a session")
                (r,) = [r for r in self.recs("not-routed") if r["post"] == "CP"][-1:]
                self.assertEqual((r["data"]["rule"], r["role"], r["post"]), ("command-not-from-edge", "deployer", "CP"))

    def test_the_edges_own_command_post_runs(self):
        x = self.command_world()
        x.on_post(self.command_post("EDGE"), "deployer", {"since": 0, "seen": [], "got": []}, self.DM, 50)
        (e,) = [e for _, e in inbox.Inbox("deployer").unread()]
        self.assertEqual((e["kind"], e["role"], e["text"]), ("command", "owner", "/agent ask status?"))
        self.assertEqual([r for r in self.recs("not-routed")], [])

    def test_the_edges_bridge_command_runs_and_replies(self):
        x = self.command_world()
        x.on_post(self.command_post("EDGE", sub="mute", args=("deployer",), root="t" * 26), "deployer",
                  {"since": 0, "seen": [], "got": []}, self.DM, 50)
        self.assertTrue(any("muted" in (b or {}).get("message", "") for m, _, b in x.sent if m == "POST"), x.sent)

    def run_cmd(self, x, sub, args, root=""):
        p = self.command_post("EDGE", sub=sub, args=args, root=root)
        p["id"] = "c" * 26
        x.commands["done"] = []
        x.on_post(p, "deployer", {"since": 0, "seen": [], "got": []}, self.DM, 50)
        return [(b or {}).get("message", "") for m, _, b in x.sent if m == "POST" and "message" in (b or {})][-1]

    def test_remind_through_the_command_post(self):
        """reminders spec, the chat: the bot named by its username is the role; the reminder's thread is the command
        post when it was typed outside a thread; rm takes the role second."""
        from aimost import reminders
        x = self.command_world()
        out = self.run_cmd(x, "remind", ("me-deployer", "08:40", "deploy", "the", "window"))
        self.assertIn("deployer: reminder", out)
        (r,) = reminders.items("deployer")
        self.assertEqual((r["text"], r["setter"], r["weight"], r["via"], r["thread"]),
                         ("deploy the window", "own", "owner", "t", "c" * 26))
        self.assertIn("deploy the window", self.run_cmd(x, "reminders", ("deployer",)))
        self.assertIn("is not the bot of role other", self.run_cmd(x, "remind", ("other", "08:40", "x")))
        self.assertIn("removed", self.run_cmd(x, "remind", ("rm", "deployer", r["id"])))
        self.assertEqual(reminders.items("deployer"), [])
        self.run_cmd(x, "remind", ("deployer", "08:40", "in", "a", "thread"), root="t" * 26)
        self.assertEqual(reminders.items("deployer")[0]["thread"], "t" * 26)

    def test_a_bot_username_names_its_own_role_only(self):
        x = self.command_world()
        x.on_post(self.command_post("EDGE", args=("me-deployer", "status?")), "deployer",
                  {"since": 0, "seen": [], "got": []}, self.DM, 50)
        (e,) = [e for _, e in inbox.Inbox("deployer").unread()]
        self.assertEqual(e["text"], "/agent ask status?")

    def test_two_roles_are_two_records(self):
        x = self.world()
        x.bots["reviewer"], x.ids["reviewer"], x.handle["reviewer"] = "tok2", "BOT2", "me-reviewer"
        p = {"id": "z" * 26, "message": "@me-deployer @me-reviewer both", "root_id": "", "user_id": "H1",
             "channel_id": "C", "create_at": 100, "update_at": 100}
        for who in ("deployer", "reviewer"):
            x.on_post(dict(p), who, {"since": 0, "seen": [], "got": []}, self.CH_RND, 50)
        self.assertEqual(sorted((r["role"], r["post"]) for r in self.recs("routed")),
                         [("deployer", "z" * 26), ("reviewer", "z" * 26)])

    def test_held_is_recorded_with_the_schedule(self):
        tomorrow = hours.DAYS[(datetime.now().weekday() + 1) % 7]
        x = self.world({"HOURS": f"{tomorrow} 00-23"})
        x.put("deployer", "late word", sender="h1", kind="message", role="person", channel="ops", thread="t" * 26,
              post="h" * 26)
        (h,) = self.recs("held")
        self.assertEqual((h["src"], h["role"], h["post"], h["thread"]), ("link", "deployer", "h" * 26, "t" * 26))
        self.assertIn(f"{tomorrow} 00-23", h["why"], "the schedule at the time of the post")
        (ev,) = self.recs("event-written")
        self.assertIs(ev["data"]["held"], True)
        x.put("deployer", "owner word", role="owner", post="o" * 26)
        self.assertEqual(len(self.recs("held")), 1, "an owner's post is never held")

    def test_excluded_role_once_per_start(self):
        cd = paths.config_dir()
        (cd / "bots" / "t").mkdir(parents=True)
        (cd / "bots" / "t" / "noisy").write_text("tok-noisy-0001\n")
        (cd / "bots" / "t" / "quiet").write_text("tok-quiet-0002\n")
        (cd / "connections" / "t.env").write_text("URL=http://x\nOWNER=own\nSESSIONS=*\nEXCLUDE=noisy,ghost\n")
        link.trace_excluded(connections.connections()["t"])
        (r,) = self.recs("excluded-role")
        self.assertEqual((r["src"], r["role"], r["conn"]), ("link", "noisy", "t"), "a role with a token, named in EXCLUDE")
        self.assertNotIn("tok-noisy", json.dumps(r))

    def test_relay_is_routed(self):
        root = {"id": "R" * 26, "user_id": "BOT", "props": {"agent": "alpha", "relay": "deployer"}, "create_at": 1}
        x = self.world({"SESSIONS": "alpha"}, threads={"R" * 26: [root]})
        x.relay = "deployer"
        p = {"id": "y" * 26, "message": "go", "root_id": "R" * 26, "user_id": "OWN", "channel_id": "C", "create_at": 100,
             "update_at": 100}
        x.on_relay(p, "deployer", "owner", {"type": "D", "name": "OWN__BOT"})
        (r,) = self.recs("routed")
        self.assertEqual((r["data"]["rule"], r["post"], r["data"]["to"], r["role"]), ("relay", "y" * 26, "alpha", "deployer"))
        self.assertEqual(self.recs("event-written")[0]["role"], "alpha")

    def test_delivery_survives_a_dead_log(self):
        paths.state_dir().mkdir(parents=True, exist_ok=True)
        (paths.state_dir() / "trace").write_text("a file where the directory should be")
        x = self.world()
        err = io.StringIO()
        with redirect_stderr(err):
            self.post(x, "@me-deployer hi", ch=self.CH_RND, pid="p" * 26)
            self.post(x, "hi again", ch=self.DM, pid="q" * 26)
        box = inbox.Inbox("deployer")
        self.assertEqual([e["post"] for _, e in box.unread()], ["p" * 26, "q" * 26], "both reached the inbox")
        self.assertIn("p" * 26, x.delivered)
        self.assertEqual(err.getvalue().count("aimost trace:"), 1, "named once")

    def test_a_raising_writer_does_not_stop_a_delivery_or_a_refusal(self):
        x = self.world()
        with mock.patch.object(trace, "record", side_effect=RuntimeError("bug")), \
                mock.patch.object(trace, "build", side_effect=RuntimeError("bug")):
            self.post(x, "hi", ch=self.DM, pid="q" * 26)
            x.edge_paused = lambda p, who: True
            self.post(x, "hi", ch=self.DM, pid="r" * 26)
        self.assertEqual([e["post"] for _, e in inbox.Inbox("deployer").unread()], ["q" * 26])

    def test_off_writes_nothing(self):
        os.environ["AIMOST_TRACE"] = "0"
        self.post(self.world(), "hi", ch=self.DM)
        self.assertFalse(paths.trace_dir().exists())


class MergeCommand(IsolatedTest):
    """/merge (commands spec, "/merge allows one merge request to a role"): the bridge side — the right of the caller,
    the state of the merge request, the age of the command post; one mark and one event, or a refusal in the thread."""

    DM = {"id": "C", "name": "own__me-deployer", "type": "D"}

    def setUp(self):
        super().setUp()
        (paths.config_dir() / "connections").mkdir(parents=True)
        (paths.config_dir() / "connections" / "t.env").write_text("URL=http://x\nOWNER=own\nSESSIONS=deployer\n")
        self.states = {"ai-most#230": "open", "ai-most#231": "merged", "ai-most#232": "closed", "ai-most#233": "draft"}
        keys = lambda: {link.confirm.ref_key(k): v for k, v in self.states.items()}
        card = lambda ref, conn: {"ref": ref, "title": "t", "state": keys()[link.confirm.ref_key(ref)]} \
            if link.confirm.ref_key(ref) in keys() else None
        patcher = mock.patch.object(link.confirm, "CARDS", [card])
        patcher.start()
        self.addCleanup(patcher.stop)

    def world(self):
        x = fake_link({"EDGE_SECRET": "s", "CONFIRMERS": "deployer:cathy"})
        x.users.update({"CAT": {"username": "cathy"}})
        x.delivered, x.unrouted, x.full_end = {}, {}, 0.0
        x.ctx = types.SimpleNamespace(owner_ids=lambda role: {"OWN"}, edge="EDGE", edge_id=lambda: "EDGE",
                                      presses=lambda pid, who=None: [], state=lambda s: self.tmp / f"{s}.json",
                                      ids_of=lambda logins: {{"own": "OWN", "cathy": "CAT"}.get(n, "") for n in logins} - {""})
        x.unrouted_path, x.delivered_path = self.tmp / "u.json", self.tmp / "d.json"
        x.commands_path = self.tmp / "c.json"
        x.commands = {"done": [], "asked": {}}
        x.asked = []
        x.ask_stale = lambda p, who, payload, age_s: x.asked.append(p["id"])
        return x

    def merge(self, x, args=("ai-most#230",), caller=("OWN", "own"), age_s=0, post_age_s=None, pid="m" * 26):
        at = int((time.time() - age_s) * 1000)
        payload = {"name": "merge", "sub": "", "args": list(args), "caller": {"id": caller[0], "username": caller[1]},
                   "bot": "BOT", "at": at, "root_id": "R" * 26, "channel_id": "CH", "team_id": "T"}
        payload["sig"] = commands.sign(payload, "s")
        created = at if post_age_s is None else int((time.time() - post_age_s) * 1000)
        p = {"id": pid, "user_id": "EDGE", "channel_id": "C", "message": "`/merge`", "create_at": created,
             "update_at": created, "root_id": "", "props": {"aimost_command": payload}}
        x.on_post(p, "deployer", {"since": 0, "seen": [], "got": []}, self.DM, 50)
        return p

    def replies(self, x):
        return [(b.get("root_id"), b.get("message")) for m, path, b in x.sent if m == "POST" and path == "/posts"]

    def marks(self):
        d = paths.marks_dir() / "deployer"
        return [json.loads(f.read_text()) for f in sorted(d.glob("*.json"))] if d.is_dir() else []

    def events(self):
        return [e for _, e in inbox.Inbox("deployer").unread()]

    def test_the_owner_allows_one_merge(self):
        x = self.world()
        p = self.merge(x)
        (m,) = self.marks()
        self.assertEqual((m["merges"], m["mrs"], m["commands"], m["record"], m["post"], m["via"], m["used"], m["kind"]),
                         (["ai-most#230"], ["ai-most#230"], [], p["id"], p["id"], "t", False, "merge-command"))
        (e,) = self.events()
        self.assertEqual((e["kind"], e["role"], e["from"]), ("answer", "owner", "own"))
        self.assertEqual(e["text"], f"merge ai-most#230 allowed by @own with /merge — run it with "
                                    f"`AIMOST_CONFIRM={m['id']}`")
        self.assertEqual(e["thread"], "R" * 26, "the thread where the command was typed")
        ((root, text),) = self.replies(x)
        self.assertEqual(root, p["id"], "the answer in the command post's thread")
        self.assertIn("ai-most#230", text)
        # the same command post again — after a pass, after the bridge forgot what it did: still one mark, one event
        x.on_post(p, "deployer", {"since": 0, "seen": [], "got": []}, self.DM, 50)
        x.commands = {"done": [], "asked": {}}
        x.on_post(p, "deployer", {"since": 0, "seen": [], "got": []}, self.DM, 50)
        self.assertEqual((len(self.marks()), len(self.events())), (1, 1), "one command post — one mark, one event")

    def typed(self, caller, text, root=""):
        """What the real edge does with a typed ``/merge``: its answer and the command post it wrote (None — none)."""
        from fakemm import FakeMM
        from aimost import edge as edgemod
        mm = FakeMM()
        for uid, name in (("OWN", "own"), ("CAT", "cathy"), ("H1", "h1")):
            mm.user(uid, name)
        mm.user("BOT", "me-deployer", bot=True, owner="OWN")
        mm.user("EDGE", "edge", bot=True)
        mm.me = "EDGE"
        mm.kinds["CH"] = "O"
        mm.prefs[("BOT", heartbeat.CATEGORY)] = {heartbeat.NAME: heartbeat.value("deployer", "idle",
                                                                                 confirmers=["OWN", "CAT"])}
        mm.post("R" * 26, "BOT", message="merge #230?", channel="CH")
        e = edgemod.Edge(env={"EDGE_BOT_TOKEN": "t", "EDGE_SECRET": "s", "EDGE_PUBLIC": "edge:1",
                              "EDGE_KEYS_FILE": str(self.tmp / "keys.json")}, call=mm.call, log=lambda m: None)
        form = {"user_id": caller, "user_name": mm.users[caller]["username"], "team_id": "T", "channel_id": "CH",
                "root_id": root, "text": text}
        code, r = e.handle(f"/merge?k={e.slash_key('merge')}", urllib.parse.urlencode(form).encode())
        self.assertEqual(code, 200)
        posts = [p for p in mm.posts.values() if "aimost_command" in (p.get("props") or {})]
        return r["text"], (dict(posts[0], channel_id="C", root_id="", update_at=posts[0]["create_at"]) if posts else None)

    def test_a_confirmer_and_the_role_named(self):
        x = self.world()
        out, p = self.typed("CAT", "ai-most!230 deployer")
        self.assertEqual(out, "Sent to @me-deployer.", "the edge routes a confirmer naming the role to the role's bot")
        x.on_post(p, "deployer", {"since": 0, "seen": [], "got": []}, self.DM, 50)
        (m,) = self.marks()
        self.assertEqual(m["merges"], ["ai-most!230"])
        (e,) = self.events()
        self.assertEqual((e["role"], e["from"]), ("person", "cathy"))
        self.assertIn("allowed by @cathy with /merge", e["text"])

    def test_a_colleague_is_refused(self):
        out, p = self.typed("H1", "ai-most#230 deployer")
        self.assertIn("may not confirm a merge for role `deployer`", out, "naming the role: refused at the edge")
        self.assertIsNone(p)
        x = self.world()
        out, p = self.typed("H1", "ai-most#230", root="R" * 26)
        self.assertEqual(out, "Sent to @me-deployer.", "in the bot's thread the edge sends it on, the bridge decides")
        x.on_post(p, "deployer", {"since": 0, "seen": [], "got": []}, self.DM, 50)
        self.assertEqual((self.marks(), self.events()), ([], []), "no mark and no event")
        ((root, text),) = self.replies(x)
        self.assertEqual(root, p["id"], "refused in the command post's thread")
        self.assertIn("not the owner", text)

    def test_the_heartbeat_names_who_may_confirm(self):
        x = self.world()
        x.beat_at, x.hours_warned = 0.0, set()
        got = {}
        with mock.patch.object(heartbeat, "write", lambda *a, **kw: got.update(kw)):
            x.heartbeat(force=True)
        self.assertEqual(sorted(got["confirmers"]), ["CAT", "OWN"], "the edge routes a /merge naming the role from it")

    def test_a_merge_request_no_plugin_knows(self):
        x = self.world()
        self.merge(x, args=("web#7",))
        self.assertEqual(len(self.marks()), 1)
        self.assertIn("not checked", self.replies(x)[-1][1], "the answer says the state was not checked")

    def test_a_draft_is_named(self):
        x = self.world()
        self.merge(x, args=("ai-most#233",))
        self.assertEqual(len(self.marks()), 1, "a draft is not refused: the code host refuses its merge itself")
        self.assertIn("it is a draft", self.replies(x)[-1][1])
        self.assertIn("a draft", self.events()[-1]["text"])
        x = self.world()
        self.merge(x, pid="n" * 26)
        self.assertNotIn("draft", self.replies(x)[-1][1])

    def test_a_merged_or_closed_merge_request_is_refused(self):
        for ref, state in (("ai-most#231", "merged"), ("ai-most!232", "closed")):
            with self.subTest(ref=ref):
                x = self.world()
                p = self.merge(x, args=(ref,), pid=ref[-3:] * 8 + "xx")
                self.assertEqual((self.marks(), self.events()), ([], []))
                ((root, text),) = self.replies(x)
                self.assertEqual(root, p["id"])
                self.assertIn(f"already {state}", text)

    def test_an_old_merge_is_refused_without_buttons(self):
        for age, post_age in ((20 * 60, None), (0, 20 * 60), (20 * 60, 0)):
            with self.subTest(age=age, post_age=post_age):
                x = self.world()
                p = self.merge(x, age_s=age, post_age_s=post_age, pid=f"o{age}{post_age}".ljust(26, "o"))
                self.assertEqual(x.asked, [], "no \"still needed?\" buttons: a merge needs a fresh word")
                self.assertEqual((self.marks(), self.events()), ([], []))
                ((root, text),) = self.replies(x)
                self.assertEqual(root, p["id"])
                self.assertIn("a /merge older than 15 minutes — type it again", text)
                self.assertIn(p["id"], x.commands["done"])

    def test_a_merge_between_the_command_life_and_15_minutes_runs(self):
        x = self.world()
        self.merge(x, age_s=commands.COMMAND_TTL_S + 60)
        self.assertEqual(x.asked, [])
        self.assertEqual(len(self.marks()), 1, "older than other commands' life, younger than 15 minutes: allowed")

    def test_a_shorter_life_by_setting(self):
        x = self.world()
        with mock.patch.dict(os.environ, {"AIMOST_MERGE_TTL_S": "120"}):
            self.merge(x, age_s=180)
        self.assertEqual(self.marks(), [])
        self.assertIn("older than 2 minutes", self.replies(x)[-1][1])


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


class PrefixWorld(EdgeHook, IsolatedTest):
    """The world of the prefix-rename suggestion (status spec, "The bridge suggests the prefix rename after the owner's
    login changed"): a fake server where the owner's id answers a new login and a bot's token reads no bot record, like the
    real one (design Q13); the unit that runs the rename is a recorded seam — nothing real starts. ``ADMIN`` — this machine
    holds an admin token (an account that lists bots); else it holds only the bots' tokens and remembers the owner."""

    ADMIN = True

    ENV = ("URL=http://srv\nTEAM=t\nOWNER=ann\nSESSIONS=review,deploy,tool\nBOT_SERVICE=ann-deploy\nCO_OWNERS=*:cathy\n"
           "EDGE_ACCOUNT=edge\n")

    def setUp(self):
        super().setUp()
        linkctx._ctx.clear()
        self.addCleanup(linkctx._ctx.clear)
        os.environ["AIMOST_NO_RESTART"] = "1"
        self.addCleanup(os.environ.pop, "AIMOST_NO_RESTART", None)
        self.chat = fakechat.Chat()
        self.edge = self.chat.edge
        self.start_edge()                                   # the cards are the edge's: the chat server calls it for /agent card
        self.team = self.chat.team("t")
        self.ann = self.chat.user("ann")
        self.cathy = self.chat.user("cathy")
        self.bot = {"review": self.chat.user("ann-review", bot=True, owner=self.ann),
                    "deploy": self.chat.user("ann-deploy", bot=True, owner=self.ann),
                    "tool": self.chat.user("tool", bot=True, owner=self.cathy)}       # shared: no prefix, someone else's
        self.old = self.chat.user("ann-old", bot=True, owner=self.ann, deleted=True)
        self.root = self.chat.user("root")                  # the admin account: a person's token lists bots
        self.tok = {"tok-" + r: i for r, i in self.bot.items()}
        self.tok["tok-root"] = self.root
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True)
        (cfg / "connections" / "t.env").write_text(self.ENV)
        (cfg / "bots" / "t").mkdir(parents=True)
        if self.ADMIN:
            (cfg / "admin").mkdir(parents=True)
            (cfg / "admin" / "t").write_text("tok-root")
        for r in self.bot:
            (cfg / "bots" / "t" / r).write_text("tok-" + r)
        ib = self.tmp / "state" / "inbox"
        ib.mkdir(parents=True)
        (ib / "review.jsonl").write_text('{"n":1}\n')
        if not self.ADMIN:
            linkctx.remember_owner({"NAME": "t", "OWNER": "ann"}, self.ann)   # an earlier start saw `ann` answer as this person
        self.chat.users[self.ann]["username"] = "anna"      # the server renamed the person; the connection still says ann
        self.launched = []
        for p in (mock.patch.object(mm, "api", self._api),
                  mock.patch.object(dispatch, "agents_list", lambda: []),
                  mock.patch.object(services, "served", lambda: {}),
                  mock.patch.object(prefixsuggest, "launch", lambda unit, argv: self.launched.append((unit, argv)))):
            p.start()
            self.addCleanup(p.stop)

    def _api(self, conn, method, path, body=None, token=None):
        if token in self.tok:
            self.chat.me = self.tok[token]
        if path == "/users/me":
            return self.chat.users[self.chat.me]
        return self.chat(method, path, body)

    def conn(self):
        return connections.connections()["t"]

    def link(self):
        return link.Link(self.conn())

    def cards(self):
        return [p for p in self.chat.posts.values() if p["props"].get("aimost_question")]

    def posted(self):
        return [w for w in self.chat.writes if w[0] == "POST" and w[1] == "/posts"]

    def local_tree(self):
        return {p.relative_to(self.tmp).as_posix(): p.read_bytes() for p in sorted(self.tmp.rglob("*"))
                if p.is_file() and "state/link" not in p.as_posix() and "prefix-suggest" not in str(p) and "edge-data" not in str(p)}

    def press(self, x, uid, option, card=None, record=True):
        card = card or self.cards()[-1]
        by = self.chat.users[uid]["username"]
        at = int(time.time() * 1000)
        card["props"]["aimost_answers"] = {"1": {"option": option, "by": by, "user_id": uid, "at": at}}
        card["update_at"] = card["create_at"] + 5
        if record:             # what the edge writes next to the properties: a post of its own in the card's thread
            self.chat.post(card["channel_id"], self.chat.edge, "🔒 press recorded", root=card["id"], props={
                "aimost_press": {"post": card["id"], "kind": "answer", "part": "1", "option": option, "user_id": uid,
                                 "by": by, "at": at, "hash": "", "author": card["user_id"]}})
        x.on_post(json.loads(json.dumps(card)), card["props"]["agent"], {"since": 0, "seen": [], "got": []},
                  {"type": "D"}, 0)

class PrefixSuggest(PrefixWorld):
    def test_login_change_one_card(self):
        before = self.local_tree()
        x = self.link()                       # the old code stops here: OWNER=ann does not answer as the owner
        self.assertEqual(x.owner, self.ann, "the owner is found by the id that owns the bots, shared bots left out")
        prefixsuggest.tick(x)
        (card,) = self.cards()
        self.assertEqual(self.chat.members[card["channel_id"]], {self.ann, self.bot["deploy"]},
                         "the direct messages of the owner and the service bot")
        self.assertEqual((card["user_id"], card["props"]["aimost_card"]["requester"]), (self.edge, self.bot["deploy"]),
                         "the card is the edge's, asked for by the service bot")
        m = card["message"]
        self.assertIn("Your login changed: `ann` → `anna`", m)
        self.assertIn("@ann-review → @anna-review", m)
        self.assertIn("disabled", next(l for l in m.splitlines() if "@ann-old → @anna-old" in l))
        names = [a["name"] for att in card["props"]["attachments"] for a in att.get("actions", [])]
        self.assertEqual(names[:2], ["✅ Rename", "❌ Not now"])
        self.assertEqual([w for w in self.chat.writes if w[0] == "PUT"], [], "no bot patched, no post edited")
        self.assertEqual(len(self.posted()), 2, "the card request and the card; the request is deleted again")
        self.assertEqual([w[1].rsplit("/", 1)[0] for w in self.chat.writes if w[0] == "DELETE"], ["/posts"])
        self.assertEqual(self.local_tree(), before, "no local file moved")
        self.assertEqual(self.launched, [], "nothing runs before the press")
        mark = json.loads((self.tmp / "state" / "prefix-suggest" / "t.json").read_text())
        self.assertEqual((mark["old"], mark["new"], mark["post"], mark["answer"]), ("ann", "anna", card["id"], ""))
        self.assertEqual(sorted(p["old"] for p in mark["pairs"]), ["ann-deploy", "ann-old", "ann-review"])

    def test_card_only_to_the_owner(self):
        x = self.link()
        prefixsuggest.tick(x)
        direct = [w for w in self.chat.writes if w[1] == "/channels/direct" and self.edge not in w[2]]
        self.assertEqual([sorted(w[2]) for w in direct], [sorted([self.bot["deploy"], self.ann])],
                         "no person but the owner; the card request goes to the bot's DM with the edge account")
        self.assertNotIn(self.cathy, self.chat.members[self.cards()[0]["channel_id"]])

    def test_dedup(self):
        for _ in range(3):                                     # restarts
            linkctx._ctx.clear()
            prefixsuggest.tick(self.link())
        x = self.link()
        for t in (1000.0, 1000.0 + prefixsuggest.CHECK_S + 1, 1000.0 + 2 * prefixsuggest.CHECK_S + 2):    # hourly checks
            prefixsuggest.tick(x, now=t)
        self.assertEqual(len(self.cards()), 1)
        self.press(x, self.ann, 2)                             # ❌ Not now
        for t in (9000.0, 9000.0 + prefixsuggest.CHECK_S + 1):
            prefixsuggest.tick(x, now=t)
        linkctx._ctx.clear()
        prefixsuggest.tick(self.link())
        self.assertEqual(len(self.cards()), 1, "none after Not now")
        self.assertEqual(self.launched, [])
        self.chat.users[self.ann]["username"] = "annie"        # a different change: one new card
        prefixsuggest.tick(x, now=99000.0)
        self.assertEqual(len(self.cards()), 2)
        self.assertIn("`ann` → `annie`", self.cards()[-1]["message"])

    def test_press_runs_the_batch(self):
        x = self.link()
        prefixsuggest.tick(x)
        self.press(x, self.cathy, 1)                           # a co-owner's press
        self.assertEqual(self.launched, [], "changes nothing")
        self.press(x, self.ann, 1)
        (unit, argv), = self.launched
        self.assertIn("--", argv)
        self.assertEqual(argv[argv.index("--") + 4:],
                         ["bot", "rename", "--all", "ann", "anna", "--apply", "--via", "t",
                          "--owner-id", self.ann])
        self.assertTrue(unit.startswith("aimost-prefix-rename"))
        self.assertEqual([w for w in self.chat.writes if w[0] == "PUT" and w[1].startswith("/bots/")], [],
                         "the bridge itself renames nothing: the unit does")
        said = [p for p in self.chat.posts.values() if p["root_id"] == self.cards()[0]["id"]
                and "aimost_press" not in p["props"]]
        self.assertEqual(len(said), 1, "the owner is told in the card's thread that it started")
        self.press(x, self.ann, 1)
        self.assertEqual(len(self.launched), 1, "a press is taken once")

    def test_only_the_owners_press_counts(self):
        x = self.link()
        prefixsuggest.tick(x)
        self.press(x, self.bot["tool"], 1)                     # not even a person
        self.press(x, self.chat.user("mallory"), 1)
        self.assertEqual(self.launched, [])

    def test_a_press_claimed_in_the_properties_without_the_edges_record(self):
        x = self.link()
        prefixsuggest.tick(x)
        self.press(x, self.ann, 1, record=False)               # the card's bot patched its own props to name the owner
        self.assertEqual(self.launched, [], "nothing runs on a claim")
        self.press(x, self.ann, 1)
        self.assertEqual(len(self.launched), 1)

    def test_a_press_on_another_post_with_the_cards_question_id_is_not_the_cards(self):
        x = self.link()
        prefixsuggest.tick(x)
        card = self.cards()[0]
        other = self.chat.post(card["channel_id"], self.bot["deploy"], "look", props=dict(card["props"]))
        self.press(x, self.ann, 1, card=self.chat.posts[other])
        self.assertEqual(self.launched, [], "the owner pressed a post the bot made, not the card")

    def test_changed_before_press(self):
        x = self.link()
        prefixsuggest.tick(x)
        first = self.cards()[0]
        self.chat.user("ann-new", bot=True, owner=self.ann)    # between the card and the press
        self.press(x, self.ann, 1)
        self.assertEqual(self.launched, [], "refused: nothing is renamed")
        (fresh,) = self.cards()            # the old one lost its question marks: it can no longer be pressed
        self.assertNotEqual(fresh["id"], first["id"], "replaced by a card with the fresh dry run")
        self.assertIn("@ann-new → @anna-new", fresh["message"])
        self.assertIn("Replaced", first["message"], "the old card says so and carries no buttons")
        self.assertEqual(first["props"]["attachments"], [])
        self.press(x, self.ann, 1, card=fresh)
        self.assertEqual(len(self.launched), 1, "the fresh card runs")

    def test_a_refused_dry_run_has_no_rename_button(self):
        self.chat.user("anna-review")                          # a target a person holds
        x = self.link()
        prefixsuggest.tick(x)
        (post,) = [p for p in self.chat.posts.values() if "Your login changed" in p["message"]]
        self.assertIn("anna-review", post["message"])
        self.assertFalse(post["props"].get("attachments"), "no buttons")

    def test_no_card_while_a_batch_record_exists_and_the_mark_goes_with_the_change(self):
        rec = self.tmp / "state" / "rename" / "prefix-ann.json"
        rec.parent.mkdir(parents=True)
        rec.write_text(json.dumps({"old": "ann", "new": "anna", "pairs": []}))
        x = self.link()
        prefixsuggest.tick(x, now=1000.0)
        self.assertEqual(self.cards(), [])
        rec.unlink()
        prefixsuggest.tick(x, now=5000.0)
        self.assertEqual(len(self.cards()), 1)
        mark = self.tmp / "state" / "prefix-suggest" / "t.json"
        self.assertTrue(mark.is_file())
        (self.tmp / "config" / "connections" / "t.env").write_text(self.ENV.replace("OWNER=ann", "OWNER=anna"))
        linkctx._ctx.clear()
        prefixsuggest.tick(self.link())                         # the batch finished: OWNER follows the login
        self.assertFalse(mark.exists(), "removed when the batch finishes")

    def test_no_common_owner_stops_as_before(self):
        self.chat.bots[self.bot["deploy"]]["owner_id"] = self.cathy        # the bots name two owners
        self.chat.users[self.ann]["username"] = "someone-else"
        c = self.conn()
        with self.assertRaises(SystemExit) as e:
            link.Link(c)
        self.assertIn("OWNER=ann", str(e.exception))

    def test_the_hook_runs_in_the_pass(self):
        x = self.link()
        self.assertIn(prefixsuggest.tick, link.TICK_HOOKS)
        with redirect_stderr(io.StringIO()):
            x.once()                                           # the fake has no channel list: the passes fail, the hook runs
        self.assertEqual(len(self.cards()), 1)

    def test_the_unit_posts_the_result_in_the_cards_thread(self):
        x = self.link()
        prefixsuggest.tick(x)
        self.press(x, self.ann, 1)
        (unit, argv), = self.launched
        done = types.SimpleNamespace(returncode=0, stdout="prefix ann → anna: 3 bot(s)\nresidue:\n", stderr="")
        with mock.patch.object(prefixsuggest.subprocess, "run", return_value=done):
            self.assertEqual(prefixsuggest.main(argv[argv.index("-m") + 2:]), 0)
        last = max(self.chat.posts.values(), key=lambda p: p["create_at"])
        self.assertEqual(last["root_id"], self.cards()[0]["id"])
        self.assertIn("finished", last["message"])
        self.assertIn("3 bot(s)", last["message"])


    def test_a_refusal_card_is_offered_again_once_the_cause_is_gone(self):
        p = self.chat.user("anna-review")                      # a taken target: a card without a button
        x = self.link()
        prefixsuggest.tick(x, now=1000.0)
        (refusal,) = [q for q in self.chat.posts.values() if "Your login changed" in q["message"]]
        prefixsuggest.tick(x, now=1000.0 + prefixsuggest.CHECK_S + 1)
        self.assertEqual(len(self.chat.posts), 1, "still refused for the same cause: no second card")
        self.chat.users[p]["username"] = "zz-moved"            # the owner fixed it
        prefixsuggest.tick(x, now=1000.0 + 2 * prefixsuggest.CHECK_S + 2)
        (card,) = self.cards()
        self.assertIn("Replaced", self.chat.posts[refusal["id"]]["message"], "the refusal card says it is replaced")
        self.assertIn("@ann-review → @anna-review", card["message"], "a card with the button")
        self.press(x, self.ann, 2)                             # Not now: nothing more after it
        prefixsuggest.tick(x, now=1000.0 + 3 * prefixsuggest.CHECK_S + 3)
        self.assertEqual(len(self.cards()), 1)


class PrefixSuggestBotToken(PrefixWorld):
    """A machine with only the bots' tokens — what a bridge has without an admin token: no bot record is readable
    (design Q13), so the owner comes from the memory and the card names this machine's roles."""

    ADMIN = False

    def test_without_a_memory_and_an_admin_token_the_person_owner_answers_as_is_the_owner(self):
        """Design D18: such a bridge cannot tell a stranger who took the stale login from the owner, and takes the person
        OWNER answers as, as before the login-change work."""
        (self.tmp / "state" / "link" / "t.owner.json").unlink()
        stranger = self.chat.user("ann")
        x = self.link()
        self.assertEqual(x.owner, stranger)

    def test_the_cards_bot_alone_gives_the_card_its_button(self):
        """No admin token and no admin bot: the press's command sends its one request as the card's bot (admin spec — a
        role's own bot asks), so the card offers the button."""
        x = self.link()
        prefixsuggest.tick(x)
        (card,) = self.cards()
        self.assertEqual([a["name"] for att in card["props"]["attachments"] for a in att.get("actions", [])][:2],
                         ["✅ Rename", "❌ Not now"])

    def test_the_unit_runs_the_command_as_the_cards_role(self):
        x = self.link()
        prefixsuggest.tick(x)
        self.press(x, self.ann, 1)
        (unit, argv), = self.launched
        done = types.SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.object(prefixsuggest.subprocess, "run", return_value=done) as run:
            prefixsuggest.main(argv[argv.index("-m") + 2:])
        self.assertEqual(run.call_args.kwargs["env"]["AIMOST_ROLE"], argv[argv.index("--role") + 1],
                         "the request goes as the bot that posted the card")

    def test_the_stale_login_is_not_the_owners(self):
        stranger = self.chat.user("ann")                       # another person takes the login the connection still names
        x = self.link()
        self.assertEqual(x.owner, self.ann)
        self.assertEqual(x.role(stranger), "person", "a stale OWNER's words are not the owner's")
        self.assertEqual(x.role(self.ann), "owner")
        self.assertEqual(x.person_set({"person": "owner", "role": "review"}), {"anna", "cathy"})

    def test_a_bot_token_finds_the_owner_by_the_memory_and_the_card_has_a_button(self):
        x = self.link()                                        # GET /bots/{id} is 404 for a bot, GET /bots 403
        self.assertEqual(x.owner, self.ann)
        self.assertEqual(x.ctx.owner_login, "anna")
        prefixsuggest.tick(x)
        (card,) = self.cards()
        names = [a["name"] for att in card["props"]["attachments"] for a in att.get("actions", [])]
        self.assertEqual(names[:2], ["✅ Rename", "❌ Not now"], "the edge path is reachable: a card with the button")
        self.assertIn("@ann-review → @anna-review", card["message"])
        self.assertIn("@ann-deploy → @anna-deploy", card["message"])
        self.assertNotIn("@tool", card["message"], "a shared bot is not in it")
        self.assertIn("listed by the edge", card["message"])
        self.assertIn("a disabled one included", card["message"], "the card names where the edge's batch differs")
        self.assertIn("leaves a bot someone else owns", card["message"])

    def test_the_unit_of_the_button_can_run_with_a_roles_bot_only(self):
        """No admin token: the command the press launches checks `--owner-id` with a role's bot
        (`GET /users/{id}` answers a bot token, design Q13) and sends the one request."""
        x = self.link()
        prefixsuggest.tick(x)
        self.press(x, self.ann, 1)
        (unit, argv), = self.launched
        inner = argv[argv.index("-m", argv.index("--")) + 2:]          # after `python -m aimost`
        sent = []
        err = io.StringIO()
        with mock.patch.object(request, "send", lambda conn, req, **kw: sent.append(req) or "admin: dry run ready, confirmation post x waits for a press."), \
                mock.patch("sys.stdout"), mock.patch("sys.stderr", err):
            rc = cli_bot.main(inner[1:])
        self.assertEqual((rc, err.getvalue()), (0, ""))
        self.assertEqual(len(sent), 1)
        self.assertEqual((sent[0]["action"], sent[0]["target"]),
                         ("bot-prefix-rename", {"owner": "anna", "prefix": "ann", "new_prefix": "anna"}))

    def test_the_card_is_computed_the_way_the_unit_runs(self):
        """The unit keeps no AIMOST_ADMIN_TOKEN (``launch`` drops secrets): a token only in the bridge's environment does
        not make the card read the batch with it — the unit would take the edge path."""
        with mock.patch.dict(os.environ, {"AIMOST_ADMIN_TOKEN": "tok-root"}):
            x = self.link()
            prefixsuggest.tick(x)
        (card,) = self.cards()
        self.assertIn("listed by the edge", card["message"])

    def test_one_unit_per_old_prefix_and_only_unit_safe_characters(self):
        self.assertEqual(prefixsuggest.unit_name("one", "ann"), prefixsuggest.unit_name("two", "ann"))
        self.assertEqual(prefixsuggest.unit_name("a b/c", "x y;z"), "aimost-prefix-rename-x_y_z")

    def test_without_a_memory_and_an_admin_token_the_bridge_stops(self):
        (self.tmp / "state" / "link" / "t.owner.json").unlink()
        with self.assertRaises(SystemExit) as e:
            link.Link(self.conn())
        self.assertIn("OWNER=ann", str(e.exception))

    def test_a_memory_whose_person_is_gone_stops_and_keeps_the_memory(self):
        """The remembered person answers 404: the login, which another person may hold now, does not take its place."""
        self.chat.user("ann")
        del self.chat.users[self.ann]
        before = (self.tmp / "state" / "link" / "t.owner.json").read_text()
        with self.assertRaises(SystemExit) as e:
            link.Link(self.conn())
        self.assertIn("not on the server any more", str(e.exception))
        self.assertEqual((self.tmp / "state" / "link" / "t.owner.json").read_text(), before)

    def test_a_memory_of_another_login_is_none(self):
        linkctx.remember_owner({"NAME": "t", "OWNER": "someone"}, self.cathy)
        with self.assertRaises(SystemExit):
            link.Link(self.conn())

    def test_the_first_start_remembers_the_owner(self):
        (self.tmp / "state" / "link" / "t.owner.json").unlink()
        self.chat.users[self.ann]["username"] = "ann"          # nothing changed yet: OWNER answers
        self.assertEqual(self.link().owner, self.ann)
        self.chat.users[self.ann]["username"] = "anna"         # the login changes afterwards
        linkctx._ctx.clear()
        self.assertEqual(self.link().owner, self.ann, "found by the id remembered, with no admin token")


class PrefixSuggestOwnerOfBots(PrefixWorld):
    """With the admin token the bots' owner is read — but only when ``OWNER`` answers as no person."""

    def test_the_owner_answering_still_wins_over_the_bots_owner(self):
        for b in (self.bot["review"], self.bot["deploy"]):     # bots made with another account's admin token
            self.chat.bots[b]["owner_id"] = self.root
        self.chat.users[self.ann]["username"] = "ann"          # nothing changed: OWNER=ann answers
        x = self.link()
        prefixsuggest.tick(x)
        self.assertEqual(x.owner, self.ann)
        self.assertEqual(self.cards(), [], "no 'ann → root' card")

    def test_the_bots_owner_is_read_with_the_admin_token_when_owner_answers_nobody(self):
        self.assertEqual(self.link().owner, self.ann)          # `ann` is a 404 on the server: the bots name anna's id

    def test_the_admin_tokens_holder_is_no_candidate_for_the_owner(self):
        """Bots made with another account's admin token belong to that account: no memory, the login unanswered —
        the bridge stops naming OWNER instead of making the holder the owner and offering "ann -> root"."""
        for b in (self.bot["review"], self.bot["deploy"]):
            self.chat.bots[b]["owner_id"] = self.root
        with self.assertRaises(SystemExit) as e:
            self.link()
        self.assertIn("OWNER=ann", str(e.exception))
        self.assertEqual(self.cards(), [])
        self.assertFalse((self.tmp / "state" / "link" / "t.owner.json").exists(), "nothing remembered")

    def test_a_stranger_holding_the_stale_login_is_accepted_when_the_holder_did_not_make_the_bots(self):
        """Accepted gap (design D18): no memory, the bots belong to another account than the token holder's, the person
        OWNER answers as is a stranger — only the memory tells them apart, and none exists."""
        stranger = self.chat.user("ann")
        x = self.link()
        self.assertEqual(x.owner, stranger)
        self.assertEqual(json.loads((self.tmp / "state" / "link" / "t.owner.json").read_text())["id"], stranger)

    def test_bots_made_before_the_account_existed_do_not_take_the_owner_who_answers(self):
        """An earlier admin (ops, not the token holder) pre-provisioned the bots before ann's account existed: ann is
        younger than the bots, OWNER=ann answers, no memory — ann is the owner, no card "ann -> ops"."""
        ops = self.chat.user("ops")
        for b in (self.bot["review"], self.bot["deploy"]):
            self.chat.bots[b]["owner_id"] = ops
        self.chat.bots[self.bot["review"]]["create_at"] = 1
        self.chat.users[self.ann]["username"] = "ann"
        x = self.link()
        prefixsuggest.tick(x)
        self.assertEqual(x.owner, self.ann)
        self.assertEqual(self.cards(), [])
        self.assertEqual(json.loads((self.tmp / "state" / "link" / "t.owner.json").read_text())["id"], self.ann)

    def test_the_owner_with_their_own_admin_token_does_not_stop_when_a_bot_is_older_than_the_account(self):
        self.chat.users[self.ann]["username"] = "ann"
        self.tok["tok-root"] = self.ann
        self.chat.bots[self.bot["review"]]["create_at"] = 1
        self.assertEqual(self.link().owner, self.ann)

    def test_the_stop_names_the_one_action_that_helps(self):
        self.tok["tok-root"] = self.ann
        self.chat.user("ann")
        with self.assertRaises(SystemExit) as e:
            self.link()
        self.assertIn("aimost connection set t OWNER anna", str(e.exception))
        self.assertIn("link/t.owner.json", str(e.exception))

    def test_an_earlier_admins_bots_do_not_take_the_owner_who_answers(self):
        """The bots were made long ago with another admin's token (ops); OWNER=ann still answers, older than the bots, and
        nothing changed: no memory, yet ann stays the owner — no card "ann -> ops"."""
        ops = self.chat.user("ops")
        for b in (self.bot["review"], self.bot["deploy"]):
            self.chat.bots[b]["owner_id"] = ops
        self.chat.users[self.ann]["username"] = "ann"
        x = self.link()
        prefixsuggest.tick(x)
        self.assertEqual(x.owner, self.ann)
        self.assertEqual(self.cards(), [])
        self.assertEqual(json.loads((self.tmp / "state" / "link" / "t.owner.json").read_text())["id"], self.ann)

    def test_a_person_made_after_the_bots_cannot_be_their_owner(self):
        """The owner's own admin token made the bots; the login changed ann -> anna and a stranger took `ann` later; no
        memory. The holder is no candidate, the stranger is younger than the bots: the bridge stops naming OWNER and
        remembers nobody."""
        self.tok["tok-root"] = self.ann
        self.chat.user("ann")
        with self.assertRaises(SystemExit) as e:
            self.link()
        self.assertIn("OWNER=ann", str(e.exception))
        self.assertNotIn("memory", str(e.exception))
        self.assertFalse((self.tmp / "state" / "link" / "t.owner.json").exists(), "nothing remembered")

    def test_an_account_without_a_birth_time_keeps_the_old_order(self):
        """A server answer that carries no ``create_at`` leaves the rule out: the person OWNER answers keeps the place."""
        self.chat.users[self.ann]["username"] = "ann"
        for b in (self.bot["review"], self.bot["deploy"]):
            self.chat.bots[b]["owner_id"] = self.chat.user("ops")
        for rec in list(self.chat.users.values()) + list(self.chat.bots.values()):
            rec.pop("create_at", None)
        self.assertEqual(self.link().owner, self.ann)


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
                            f"EDGE_SECRET={IT.get('AIMOST_IT_EDGE_SECRET', '')}\nEDGE_ACCOUNT={IT.get('AIMOST_IT_EDGE_LOGIN', 'edge')}\n"
                            + extra)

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

    def command(self, role, sub, args, at=None, secret=None, root="", caller=None, token=None):
        payload = {"name": "agent", "sub": sub, "args": args,
                   "caller": caller or {"id": IT["AIMOST_IT_USER_ID_OWNER"], "username": "owner"}, "bot": self.uid[role],
                   "team_id": IT["AIMOST_IT_TEAM_ID"], "channel_id": self.ch, "root_id": root,
                   "at": int((at or time.time()) * 1000)}
        payload["sig"] = commands.sign(payload, secret or IT["AIMOST_IT_EDGE_SECRET"])
        return owner_api("POST", "/posts", {"channel_id": self.dm(role), "message": f"`/agent {sub}`",
                                            "props": {"aimost_command": payload}},
                         token=token or IT["AIMOST_IT_EDGE_TOKEN"])      # the edge account writes command posts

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

    def test_a_command_post_of_any_other_account_is_not_run(self):
        self.need_edge()
        x = self.start()
        forged = self.command("alpha", "ask", ["alpha", "forged"], token=IT["AIMOST_IT_TOKEN_OWNER"])   # valid signature
        x.once()
        self.assertEqual(self.events("alpha"), [])
        self.assertEqual(self.reactions(forged["id"], "alpha"), [])
        self.assertEqual(self.replies(forged["id"]), [], "no reply into its thread")
        self.assertIn("command-not-from-edge", [r["data"].get("rule") for r in trace.read_all()
                                                if r["code"] == "not-routed" and r["post"] == forged["id"]])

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
