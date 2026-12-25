"""Owner notices: service DMs the bridge sends the owner — one post per key, edited while its cause stands, deleted when
the cause passes or its term ends (status spec; delivery spec)."""

from __future__ import annotations

import json
import os
import time

from helpers import IsolatedTest
from noticeworld import notice_world

from aimost import notices


class First(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.w = notice_world(self)

    def dm(self):
        return self.w.owner_posts(author=self.w.bot_id)

    def test_one_post_per_key_edited_on_change_and_deleted_when_closed(self):
        notices.tell("waiting:s1", "✋ first", via="t", role="s", now=1000.0)
        first = self.dm()
        self.assertEqual(len(first), 1)
        pid = first[0]["id"]
        self.assertEqual(first[0]["message"], "✋ first")
        state = json.loads(notices.state_file().read_text())
        self.assertEqual((state["waiting:s1"]["post"], state["waiting:s1"]["at"]), (pid, 1000.0))
        self.assertTrue(state["waiting:s1"]["channel"])
        writes = len(self.w.chat.writes)
        notices.tell("waiting:s1", "✋ first", via="t", role="s", now=1010.0)
        self.assertEqual(len(self.w.chat.writes), writes, "the same text is not patched again")
        notices.tell("waiting:s1", "✋ second", via="t", role="s", now=1020.0)
        self.assertEqual([p["id"] for p in self.dm()], [pid], "the repeat edits the same post")
        self.assertEqual(self.dm()[0]["message"], "✋ second")
        notices.tell("other", "🔁 other", via="t", role="s", now=1025.0)
        self.assertEqual(len(self.dm()), 2)
        self.assertTrue(notices.close("waiting:s1", now=1030.0))
        self.assertEqual([p["message"] for p in self.dm()], ["🔁 other"])
        self.assertNotIn("waiting:s1", json.loads(notices.state_file().read_text()))

    def test_relay_signs_the_notice_for_a_role_without_a_bot(self):
        w = notice_world(self, role="plain", role_bot=False)
        notices.tell("waiting:p1", "✋ plain waits", via="t", role="plain", now=10.0)
        (post,) = w.owner_posts()
        self.assertEqual(post["user_id"], w.relay_id)
        self.assertEqual(post["message"], f"from session plain · via relay {w.relay_bot_name}\n✋ plain waits")

    def test_no_bot_raises_and_writes_nothing(self):
        w = notice_world(self, role="plain", role_bot=False)
        (self.tmp / "config" / "bots" / "t" / "relay").unlink()
        with self.assertRaises(notices.NoticeError):
            notices.tell("k", "text", via="t", role="plain", now=1.0)
        self.assertEqual(w.owner_posts(), [])
        self.assertEqual(notices.keys(), [])

    def test_keys_and_close_prefix(self):
        for k in ("registry-unknown:a", "registry-unknown:b", "waiting:s"):
            notices.tell(k, "x " + k, via="t", role="s", now=5.0)
        self.assertEqual(sorted(notices.keys("registry-unknown:")), ["registry-unknown:a", "registry-unknown:b"])
        notices.close_prefix("registry-unknown:", now=6.0)
        self.assertEqual(notices.keys(), ["waiting:s"])
        self.assertEqual(len(self.dm()), 1)

    def test_state_file_is_private(self):
        notices.tell("k", "x", via="t", role="s", now=1.0)
        self.assertMode(os.stat(notices.state_file()), 0o600)


class Ttl(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.w = notice_world(self)
        self._env = os.environ.get("AIMOST_NOTICE_TTL_H")
        self.addCleanup(self._restore)
        os.environ["AIMOST_NOTICE_TTL_H"] = "1"

    def _restore(self):
        if self._env is None:
            os.environ.pop("AIMOST_NOTICE_TTL_H", None)
        else:
            os.environ["AIMOST_NOTICE_TTL_H"] = self._env

    def test_the_term_setting_wants_positive_hours_and_defaults_to_a_day(self):
        self.assertEqual(notices.ttl_s(), 3600.0)
        os.environ["AIMOST_NOTICE_TTL_H"] = "2"
        self.assertEqual(notices.ttl_s(), 7200.0)
        for bad in ("", "0", "-3", "soon"):
            os.environ["AIMOST_NOTICE_TTL_H"] = bad
            self.assertEqual(notices.ttl_s(), 24 * 3600.0, bad)

    def test_expired_notice_is_deleted_and_the_next_tell_creates_a_fresh_post(self):
        notices.tell("registry-unreadable", "🔁 broken", via="t", role="relay", now=100_000.0)
        (old,) = self.w.owner_posts()
        self.assertEqual(notices.sweep(now=103_500.0), 0)
        self.assertEqual(len(self.w.owner_posts()), 1)
        self.assertEqual(notices.sweep(now=103_600.0), 1)
        self.assertEqual(self.w.owner_posts(), [])
        self.assertEqual(notices.keys(), [])
        notices.tell("registry-unreadable", "🔁 broken again", via="t", role="relay", now=103_700.0)
        (new,) = self.w.owner_posts()
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(new["message"], "🔁 broken again")

    def test_a_tell_past_the_term_replaces_the_post(self):
        notices.tell("waiting:s", "✋ waiting", via="t", role="s", now=100_000.0)
        (old,) = self.w.owner_posts()
        notices.tell("waiting:s", "✋ waiting longer", via="t", role="s", now=103_601.0)
        (new,) = self.w.owner_posts()
        self.assertNotEqual(new["id"], old["id"])
        self.assertEqual(new["message"], "✋ waiting longer")
        self.assertNotIn(old["id"], self.w.chat.posts)

    def test_time_is_the_clock_not_a_setting(self):
        notices.tell("k", "x", via="t", role="s", now=time.time() - 3 * 3600)
        self.assertEqual(notices.sweep(), 1)


class Closing(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.w = notice_world(self)

    def test_a_failed_delete_is_retried_no_sooner_than_the_pause(self):
        notices.tell("k", "x", via="t", role="s", now=1000.0)
        pid = self.w.owner_posts()[0]["id"]
        self.w.chat.fail_once = [rf"DELETE /posts/{pid}"]
        self.assertFalse(notices.close("k", now=1060.0))
        self.assertIn("k", notices.keys())
        self.assertEqual(len(self.w.owner_posts()), 1)
        before = len(self.w.chat.calls)
        self.assertFalse(notices.sweep(now=1100.0))
        self.assertEqual(len(self.w.chat.calls), before, "a failed delete waits for the pause")
        self.assertEqual(notices.sweep(now=1060.0 + 600.0), 1)
        self.assertEqual(self.w.owner_posts(), [])
        self.assertEqual(notices.keys(), [])

    def test_a_post_gone_already_is_forgotten(self):
        notices.tell("k", "x", via="t", role="s", now=1000.0)
        pid = self.w.owner_posts()[0]["id"]
        self.w.chat.posts.pop(pid)
        self.assertTrue(notices.close("k", now=1001.0))
        self.assertEqual(notices.keys(), [])

    def test_a_renamed_bot_still_deletes_its_post_by_user_id(self):
        notices.tell("k", "x", via="t", role="s", now=1000.0)
        bots = self.tmp / "config" / "bots" / "t"
        (bots / "s").rename(bots / "renamed")
        self.assertTrue(notices.close("k", now=1001.0))
        self.assertEqual(self.w.owner_posts(), [])

    def test_a_failing_close_does_not_raise_and_leaves_the_state_for_a_retry(self):
        notices.tell("k", "x", via="t", role="s", now=1000.0)
        self.w.chat.fail_always = [(r"DELETE /posts/\w+", 502)]
        self.assertFalse(notices.close("k", now=1001.0))
        self.assertEqual(notices.keys(), ["k"])
        self.assertEqual(len(self.w.owner_posts()), 1)
