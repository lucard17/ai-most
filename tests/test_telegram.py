"""The built-in notify channel ``telegram`` (extensions spec): waiting rows reach one chat, with the bridge's timing,
silence once answered, retry after a failure — and neither the token nor a question body anywhere outward.

Transport is replaced with a recorder; nothing here touches the network.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error

from helpers import IsolatedTest

from aimost import paths, plugins
import aimost_telegram


class Sent:
    """Stands in for the HTTPS call: records (chat, text), optionally fails the first N attempts."""

    def __init__(self, fail=0):
        self.calls, self.fail = [], fail

    def __call__(self, token, text, chat_id):
        assert "t-SEKRET" not in text and "t-SEKRET" not in token.replace("t-SEKRET", "", 1), "token never in text"
        if len(self.calls) < self.fail:
            self.calls.append(("failed", text))
            raise RuntimeError("telegram send failed (HTTP 429)")
        self.calls.append((chat_id, text))


def row(key="ask-1", blocking=False, at_s=0.0):
    return {"blocking": blocking, "at": at_s * 1000, "who": "role-a", "title": "deploy at night?",
            "link": "https://chat.example/_redirect/pl/p1", "q": key, "key": key}


CONN = {"NAME": "corp", "TELEGRAM_TOKEN": "t-SEKRET", "TELEGRAM_CHAT_ID": "42"}


class Channel(IsolatedTest):
    def setUp(self):
        super().setUp()
        self._notify = dict(plugins.NOTIFY)
        plugins.NOTIFY.clear()
        self.ch = aimost_telegram.Telegram()

    def tearDown(self):
        super().tearDown()
        plugins.NOTIFY.clear()
        plugins.NOTIFY.update(self._notify)

    def run_notify(self, rows, now, sent):
        old = aimost_telegram.send
        aimost_telegram.send = sent
        try:
            self.ch.notify(CONN, rows, now=now)
        finally:
            aimost_telegram.send = old

    def sent_texts(self, s):
        return [t for c, t in s.calls if c != "failed"]

    def test_blocking_sends_at_once_once(self):
        s = Sent()
        t = 100000.0
        self.run_notify([row(blocking=True, at_s=t)], t, s)
        self.assertEqual(len(self.sent_texts(s)), 1)
        chat, text = s.calls[0]
        self.assertEqual(chat, "42")
        self.assertIn("🔴", text)
        self.assertIn("role-a", text)
        self.assertIn("deploy at night?", text)
        self.assertIn("https://chat.example/_redirect/pl/p1", text)
        self.assertNotIn("t-SEKRET", text)
        self.run_notify([row(blocking=True, at_s=t)], t + 60, s)          # same minute: no repeat
        self.assertEqual(len(self.sent_texts(s)), 1)
        self.run_notify([row(blocking=True, at_s=t)], t + 3 * 3600, s)   # past the repeat window
        self.assertEqual(len(self.sent_texts(s)), 2)

    def test_nonblocking_waits_for_the_threshold(self):
        s = Sent()
        t = 100000.0
        self.run_notify([row(at_s=t)], t + 20 * 60, s)                   # TELEGRAM_AFTER_H default 0.5
        self.assertEqual(self.sent_texts(s), [])
        self.run_notify([row(at_s=t)], t + 31 * 60, s)
        self.assertEqual(len(self.sent_texts(s)), 1)
        self.assertNotIn("🔴", self.sent_texts(s)[0])

    def test_answered_row_is_silent_and_forgotten(self):
        s = Sent()
        t = 100000.0
        self.run_notify([row(blocking=True, at_s=t)], t, s)
        self.run_notify([], t + 3 * 3600, s)                             # gone from the waiting list
        self.assertEqual(len(self.sent_texts(s)), 1)
        state = json.loads((paths.link_state_dir() / "corp.telegram.json").read_text())
        self.assertEqual(state, {}, "state of a resolved item does not linger")

    def test_failure_keeps_the_item_for_the_next_pass(self):
        s = Sent(fail=1)
        t = 100000.0
        with self.assertRaises(RuntimeError):
            self.run_notify([row(blocking=True, at_s=t)], t, s)
        self.assertEqual(self.sent_texts(s), [])
        s2 = Sent()
        self.run_notify([row(blocking=True, at_s=t)], t + 60, s2)        # retried on the next pass
        self.assertEqual(len(self.sent_texts(s2)), 1)

    def test_no_token_no_chat_is_silent(self):
        s = Sent()
        old = aimost_telegram.send
        aimost_telegram.send = s
        try:
            self.ch.notify({"NAME": "corp"}, [row(blocking=True)], 100000.0)
            self.ch.notify({"NAME": "corp", "TELEGRAM_TOKEN": "t-SEKRET"}, [row(blocking=True)], 100000.0)
        finally:
            aimost_telegram.send = old
        self.assertEqual(s.calls, [])


class Wiring(IsolatedTest):
    def test_ships_optional_and_enabled_by_listing(self):
        self._notify = dict(plugins.NOTIFY)
        self._plug = dict(plugins._plugins)
        plugins._plugins.clear()
        plugins.NOTIFY.clear()
        plugins._loaded = False
        plugins.load()
        try:
            p = plugins._plugins["telegram"]
            self.assertEqual(p.kinds, ("notify", "command"))
            self.assertFalse(plugins.enabled("telegram", {"NAME": "c"}))
            self.assertTrue(plugins.enabled("telegram", {"NAME": "c", "PLUGINS": "telegram"}))
            self.assertIn("telegram", plugins.notify_channels({"NAME": "c", "PLUGINS": "telegram"}))
            self.assertNotIn("telegram", plugins.notify_channels({"NAME": "c"}))
        finally:
            plugins._plugins.clear()
            plugins._plugins.update(self._plug)
            plugins.NOTIFY.clear()
            plugins.NOTIFY.update(self._notify)
            plugins._loaded = False
