import hashlib
import hmac
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import helpers  # noqa: F401  (sys.path)

from aimost import commands, edge
from aimost_telegram import mentions
from aimost_telegram.transport import TelegramError

USER, OTHER, CHANNEL, POST = (c * 26 for c in "abcd")
SECRET = "test-key-not-for-production-1234567"


class TelegramMentions(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = {
            "EDGE_KEYS_FILE": str(Path(self.temp.name) / "keys.json"),
            "EDGE_TELEGRAM_MENTIONS_TOKEN": "123:fake",
            "EDGE_TELEGRAM_MENTIONS_BOT": "mentions_bot",
            "EDGE_TELEGRAM_MENTIONS_SECRET": SECRET,
            "EDGE_TELEGRAM_MENTIONS_SITE": "https://mattermost.example",
        }
        self.edge = edge.Edge(env=self.config, call=self.api)
        self.edge._telegram_mentions_ready = True
        self.is_member = True

    def api(self, method, path, body):
        self.assertEqual(method, "GET")
        if path.startswith("/users/"):
            return {"id": path.rsplit("/", 1)[1]}
        if path == f"/channels/{CHANNEL}/members/{USER}":
            return {"user_id": USER} if self.is_member else {}
        if path == f"/posts/{POST}":
            return {"channel_id": CHANNEL}
        self.fail(f"unexpected Mattermost path {path}")

    def code(self, user):
        call = commands.Call(self.edge, "telegram", "connect", [], user, "employee")
        link = mentions.connect(call).split("](", 1)[1].split(")", 1)[0]
        return parse_qs(urlsplit(link).query)["start"][0]

    def event(self, user=USER):
        ts = int(time.time())
        source = "\n".join((user, CHANNEL, POST, str(ts)))
        return {"user": user, "channel": CHANNEL, "post": POST, "ts": ts,
                "signature": hmac.new(SECRET.encode(), source.encode(), hashlib.sha256).hexdigest()}

    def test_slash_connect_is_available_without_agent_role(self):
        from aimost.plugins import Registrar, Plugin
        reg = Registrar(Plugin("telegram", "test", builtin=True, optional=True))
        mentions.register(reg)
        with patch.dict(commands._REG, clear=False), patch.dict(edge.POST_ROUTES, clear=False), \
             patch.object(edge, "WORKERS", []), patch.object(edge, "STARTUP_CHECKS", []), \
             patch("aimost.plugins.enabled_anywhere", return_value=True):
            reg.apply()
            path = "/telegram?k=" + self.edge.slash_key("telegram")
            code, reply = self.edge.handle(path, urlencode({"user_id": USER, "text": "connect"}).encode())
            self.assertEqual(code, 200)
            self.assertEqual(reply["response_type"], "ephemeral")
            self.assertIn("https://t.me/mentions_bot?start=", reply["text"])

    def test_startup_refuses_half_configured_mentions(self):
        def mk(**over):
            env = {k: v for k, v in self.config.items() if k != "EDGE_KEYS_FILE"}
            env.update(over)
            return edge.Edge(env=env, call=self.api)
        self.assertIsNone(mentions.check(self.edge))
        off = dict(EDGE_TELEGRAM_MENTIONS_TOKEN="", EDGE_TELEGRAM_MENTIONS_BOT="", EDGE_TELEGRAM_MENTIONS_SITE="",
                   EDGE_TELEGRAM_MENTIONS_SECRET="")
        self.assertIsNone(mentions.check(mk(**off)))
        # an observer's shared secret alone is not an attempt to enable mentions (staged rollout stays possible)
        self.assertIsNone(mentions.check(mk(**{**off, "EDGE_TELEGRAM_MENTIONS_SECRET": SECRET})))
        for broken in ({}, {"EDGE_TELEGRAM_MENTIONS_SECRET": "short"}, {"EDGE_TELEGRAM_MENTIONS_BOT": ""}):
            why = mentions.check(mk(**{**off, "EDGE_TELEGRAM_MENTIONS_TOKEN": "123:fake", **broken}))
            self.assertIsNotNone(why)
            self.assertIn("telegram mentions", why)

    def test_one_time_expired_and_disconnected_links(self):
        first = self.code(USER)
        second = self.code(USER)
        now = int(time.time())
        self.assertFalse(mentions.pair(self.edge, first, 101, now))
        self.assertFalse(mentions.pair(self.edge, second, 101, now + 301))
        self.assertTrue(mentions.pair(self.edge, second, 101, now))
        self.assertFalse(mentions.pair(self.edge, second, 102, now))
        pending = self.code(USER)
        mentions.disconnect(commands.Call(self.edge, "telegram", "disconnect", [], USER, "employee"))
        self.assertFalse(mentions.pair(self.edge, pending, 101, now))

    def test_connect_requires_working_poll_and_recovers(self):
        class StopWorker(Exception):
            pass

        self.edge._telegram_mentions_ready = False
        call = commands.Call(self.edge, "telegram", "connect", [], USER, "employee")
        replies = []

        def observe(_delay):
            replies.append(mentions.connect(call))
            if len(replies) == 3:
                raise StopWorker

        with patch.object(mentions, "request", side_effect=[
            {"username": "mentions_bot"}, TelegramError(409), [], TelegramError(409)
        ]), patch.object(mentions.time, "sleep", side_effect=observe):
            with self.assertRaises(StopWorker):
                mentions.work(self.edge)

        self.assertIn("Telegram is not ready", replies[0])
        self.assertIn("https://t.me/mentions_bot?start=", replies[1])
        self.assertIn("Telegram is not ready", replies[2])

    def test_poll_accepts_lower_update_id_after_inactivity(self):
        now = int(time.time())
        pending = self.code(USER)
        with mentions.database(self.edge) as db:
            db.execute("INSERT INTO telegram_poll_cursor VALUES (1, ?, ?)", (900001, now - 7 * 86400))
        update = {"update_id": 41, "message": {"text": "/start " + pending,
                                              "chat": {"type": "private", "id": 101}}}
        with patch.object(mentions, "request", side_effect=[[update], None, []]) as telegram, \
             patch.object(mentions.time, "time", return_value=now):
            mentions.poll(self.edge, "123:fake")
            mentions.poll(self.edge, "123:fake")
        self.assertEqual(telegram.call_args_list[0].args[2]["offset"], 0)
        self.assertEqual(telegram.call_args_list[1].args[2]["chat_id"], 101)
        self.assertEqual(telegram.call_args_list[2].args[2]["offset"], 42)
        call = commands.Call(self.edge, "telegram", "status", [], USER, "employee")
        self.assertEqual(mentions.status(call), "Telegram is connected.")

    def test_signed_handoff_retry_dedup_and_private_link(self):
        now = int(time.time())
        self.assertTrue(mentions.pair(self.edge, self.code(USER), 101, now))
        self.assertTrue(mentions.pair(self.edge, self.code(OTHER), 202, now))
        item = self.event()
        self.assertEqual(mentions.incoming(self.edge, dict(item, user=OTHER))[0], 403)
        self.assertEqual(mentions.incoming(self.edge, item)[0], 202)
        self.assertEqual(mentions.incoming(self.edge, item)[0], 202)
        with patch.object(mentions, "request", side_effect=[TelegramError(429, 60), None]) as send, \
             patch.object(mentions.time, "time", return_value=now):
            mentions.drain(self.edge, "123:fake", self.config["EDGE_TELEGRAM_MENTIONS_SITE"], now)
            restarted = edge.Edge(env=self.config, call=self.api)
            mentions.drain(restarted, "123:fake", self.config["EDGE_TELEGRAM_MENTIONS_SITE"], now + 59)
            self.assertEqual(send.call_count, 1)
            mentions.drain(restarted, "123:fake", self.config["EDGE_TELEGRAM_MENTIONS_SITE"], now + 60)
            self.assertEqual(send.call_count, 2)
            payload = send.call_args.args[2]
            self.assertEqual(payload["chat_id"], 101)
            self.assertEqual(payload["reply_markup"]["inline_keyboard"][0][0]["url"],
                             "https://mattermost.example/_redirect/pl/" + POST)
            mentions.incoming(restarted, item)
            mentions.drain(restarted, "123:fake", self.config["EDGE_TELEGRAM_MENTIONS_SITE"], now + 61)
            self.assertEqual(send.call_count, 2)

    def test_observer_wire_signature(self):
        import json
        event = {"user": USER, "channel": CHANNEL, "post": POST, "ts": 1700000000,
                 "signature": "d7b106457858485eddd41adc55455503098603e633c8300f3327a9ee6c652571"}
        with patch.dict(edge.POST_ROUTES, {mentions.ROUTE: mentions.incoming}), \
             patch.object(mentions.time, "time", return_value=1700000000):
            self.assertEqual(self.edge.handle(mentions.ROUTE, json.dumps(event).encode())[0], 202)
            event["channel"] = OTHER
            self.assertEqual(self.edge.handle(mentions.ROUTE, json.dumps(event).encode())[0], 403)

    def test_revoked_membership_at_delivery(self):
        now = int(time.time())
        self.assertTrue(mentions.pair(self.edge, self.code(USER), 101, now))
        self.assertEqual(mentions.incoming(self.edge, self.event())[0], 202)
        self.is_member = False
        with patch.object(mentions, "request") as send:
            mentions.drain(self.edge, "123:fake", self.config["EDGE_TELEGRAM_MENTIONS_SITE"], now)
            send.assert_not_called()
