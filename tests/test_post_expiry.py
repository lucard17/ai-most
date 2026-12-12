"""Bot posts that do not pile up (admin spec: "Bot posts expire", "An admin purges the posts marked 🗑️ in a channel";
commands spec: `/post expire`, `/post purge`; text spec: `aimost post --kind`, `--expire`): the pass with its rules,
countdown, ♾️ and 🗑️, what it never takes, its switches and schedule; the purge card and its press."""

from __future__ import annotations

import json
import os
import time
import unittest
from unittest import mock
from unittest.mock import patch

from test_admin import World

from aimost import commands
from aimost.names import P
from aimost_admin import executor, postexpire as pe, postpurge

DAY = 86400


class Expiry(World):
    def setUp(self):
        super().setUp()
        c = self.c
        self.env.update(EDGE_POST_EXPIRE="on")
        self.make_edge()
        self.carol = c.user("carol")
        self.bot = c.user("ann-news", bot=True, owner=self.ann)          # a person's bot: its posts may go
        self.bobs = c.user("bob-ci", bot=True, owner=self.bob)
        self.plugin = c.user("calls", bot=True, owner="com.example.calls")  # a plugin's bot: never
        self.news = c.channel(self.team, "news", "O", {self.ann, self.bob, self.carol, self.bot, self.bobs, self.plugin,
                                                       c.me})
        c.members[self.log] |= {self.bot}
        self.now = time.time()

    def admin(self, after_s=0.0):
        a = executor.Admin(self.e)
        a.clock = lambda: self.now + after_s
        return a

    def put(self, user=None, text="build is green", kind=None, expire_s=None, channel=None, root="", at=None):
        props = {}
        if kind:
            props[P("post_kind")] = kind
        if expire_s is not None:
            props[P("expires_at")] = int((self.now + expire_s) * 1000)
        at = int(self.now * 1000) if at is None else at       # created at the test's "now": whole days read exactly
        return self.c.post(channel or self.news, user or self.bot, text, root=root, props=props, at=at)

    def run_pass(self, after_s=0.0, dry=False):
        return pe.run(self.admin(after_s), "test", dry=dry)

    def marks(self, pid):
        return {r["emoji_name"] for r in self.c.reactions if r["post_id"] == pid and r["user_id"] == self.c.me}

    def deleted(self):
        return [j for j in self.journal() if j.get("action") == "post-expire" and j.get("result") == "deleted"]


class Rules(Expiry):
    def test_a_rule_counts_down_and_deletes_at_its_term(self):
        pe.set_rule(self.admin(), self.news, "mr", "5d")
        pid = self.put(kind="mr", text="MR is ready for review\nmore")
        self.run_pass(after_s=60)
        self.assertEqual(self.marks(pid), {pe.COUNT, "four"}, "⏳ and the whole days left")
        self.run_pass(after_s=2 * DAY + 60)
        self.assertEqual(self.marks(pid), {pe.COUNT, "two"}, "the old digit is taken off, the new one put")
        self.run_pass(after_s=4 * DAY + 60)
        self.assertEqual(self.marks(pid), {pe.COUNT, "zero"}, "the last day: 0️⃣")
        self.assertIn(pid, self.c.posts)
        out = self.run_pass(after_s=5 * DAY + 60)
        self.assertNotIn(pid, self.c.posts)
        self.assertIn("deleted 1", out)
        line = self.deleted()[0]
        self.assertEqual((line["post"], line["message"], line["source"]), (pid, "MR is ready for review\nmore", "rule mr 5d"))
        self.assertIn(("DELETE", f"/posts/{pid}"), self.c.calls, "an ordinary delete, not permanent")
        passes = [j for j in self.journal() if j.get("action") == "post-expire-pass"]
        self.assertEqual(passes[-1]["deleted"], 1)

    def test_ten_days_or_more_is_the_hourglass_alone(self):
        pe.set_rule(self.admin(), self.news, "report", "12d")
        pid = self.put(kind="report")
        self.run_pass()
        self.assertEqual(self.marks(pid), {pe.COUNT})

    def test_own_expiry_is_stronger_than_a_rule(self):
        pe.set_rule(self.admin(), self.news, "status", "10d")
        pid = self.put(kind="status", expire_s=3600)
        self.run_pass(after_s=60)
        self.run_pass(after_s=3700)
        self.assertNotIn(pid, self.c.posts)
        self.assertEqual(self.deleted()[0]["source"], "--expire")

    def test_a_term_deletes_only_after_a_pass_with_the_hourglass(self):
        pid = self.put(expire_s=-DAY)                           # past its term before the edge ever saw it
        out = self.run_pass()
        self.assertIn(pid, self.c.posts, "the first pass only marks it")
        self.assertEqual(self.marks(pid), {pe.COUNT, "zero"})
        self.assertIn("marked now, goes at the next pass", out)
        self.run_pass(after_s=60)
        self.assertNotIn(pid, self.c.posts)

    def test_a_shortened_rule_shows_zero_for_one_pass_first(self):
        for before in (set(), {"seven"}):
            pe.set_rule(self.admin(), self.news, "mr", "10d")
            pid = self.put(kind="mr")
            self.c.react(pid, self.c.me, pe.COUNT)              # ⏳ alone (10 days and more), or ⏳ 7️⃣
            for d in before:
                self.c.react(pid, self.c.me, d)
            pe.set_rule(self.admin(), self.news, "mr", "1h")
            self.run_pass(after_s=2 * 3600)
            self.assertIn(pid, self.c.posts, f"{before}: not deleted without a pass with 0️⃣")
            self.assertEqual(self.marks(pid), {pe.COUNT, "zero"})
            self.run_pass(after_s=2 * 3600 + 60)
            self.assertNotIn(pid, self.c.posts)

    def test_a_pass_that_cannot_start_is_recorded(self):
        self.c.fail_always = [(r"GET /bots", 500)]
        out = self.run_pass()
        self.assertIn("⚠️ could not start (500)", out)
        last = json.loads((self.tmp / "state" / "post-expire.json").read_text())
        self.assertEqual(last["failed_channels"], ["(start: 500)"], "the sweep waits a full period, as after a pass")

    def test_a_rule_never_reaches_back(self):
        old = self.put(kind="mr", at=int((self.now - 10 * DAY) * 1000))
        pe.set_rule(self.admin(), self.news, "mr", "3d")
        self.run_pass(after_s=60)
        self.assertIn(old, self.c.posts)
        self.assertEqual(self.marks(old), {pe.COUNT, "two"}, "counted from the rule, not from the post")
        self.run_pass(after_s=2 * DAY)
        self.assertIn(old, self.c.posts)
        self.run_pass(after_s=3 * DAY + 60)
        self.assertEqual(self.marks(old), {pe.COUNT, "zero"}, "past its term: 0️⃣ for one pass first")
        self.run_pass(after_s=3 * DAY + 120)
        self.assertNotIn(old, self.c.posts)
        rules = json.loads((self.tmp / "state" / "post-rules.json").read_text())
        self.assertEqual(rules[self.news]["rules"]["mr"], {"d": "3d", "at": int(self.now * 1000)})

    def test_no_term_stays_untouched(self):
        pe.set_rule(self.admin(), self.news, "mr", "1d")
        pid = self.put(text="let us discuss")                    # no kind: discussion, no rule for it
        self.run_pass(after_s=40 * DAY)
        self.assertIn(pid, self.c.posts)
        self.assertEqual(self.marks(pid), set())

    def test_a_rule_off_overrides_the_edge_default(self):
        self.make_edge(EDGE_POST_EXPIRE="on", EDGE_POST_RULES_DEFAULT="status=1d,bogus=2d")
        a = self.admin()
        self.assertEqual({k: v[:2] for k, v in pe.rules_for(a, self.news).items()}, {"status": ("1d", "default")})
        self.assertTrue(any("bogus" in x for x in self.lines), "a pair that is not one is named in the log")
        pid = self.put(kind="status", at=int((self.now - 5 * DAY) * 1000))
        quiet = self.c.channel(self.team, "quiet", "O", {self.bot, self.c.me})
        kept = self.put(kind="status", channel=quiet)
        pe.set_rule(a, quiet, "status", "off")
        self.run_pass(after_s=60)
        self.assertIn(pid, self.c.posts, "a default does not reach back either: it counts from when the edge saw it")
        self.run_pass(after_s=DAY + 120)
        self.run_pass(after_s=DAY + 180)
        self.assertNotIn(pid, self.c.posts, "the default applies where the channel has no rule")
        self.assertIn(kept, self.c.posts, "off in the channel overrides the default")

    def test_the_dry_run_deletes_and_marks_nothing(self):
        pe.set_rule(self.admin(), self.news, "mr", "5d")
        due = self.put(kind="mr", text="old announcement", expire_s=-60)
        self.c.react(due, self.c.me, pe.COUNT)                   # marked ⏳ 0️⃣ by an earlier pass
        self.c.react(due, self.c.me, "zero")
        later = self.put(kind="mr", text="fresh announcement")
        writes = len(self.c.writes)
        out = self.run_pass(after_s=60, dry=True)
        self.assertEqual(len(self.c.writes), writes, "nothing written")
        self.assertFalse((self.tmp / "state" / "post-defaults.json").exists())
        self.assertIn(due, self.c.posts)
        self.assertIn("rule mr 5d", out)
        self.assertIn("4 d left", out)
        self.assertIn("Would go now** (1)", out)
        self.assertIn("old announcement", out)
        self.assertIn(later[:6], out)


class Reactions(Expiry):
    def test_infinity_keeps_the_post_and_takes_the_countdown_off(self):
        pe.set_rule(self.admin(), self.news, "mr", "2d")
        pid = self.put(kind="mr")
        self.run_pass(after_s=60)
        self.assertEqual(self.marks(pid), {pe.COUNT, "one"})
        self.c.react(pid, self.ann, pe.KEEP)                     # the bot's owner
        self.run_pass(after_s=3 * DAY)
        self.assertIn(pid, self.c.posts)
        self.assertEqual(self.marks(pid), set())

    def test_infinity_wins_over_the_wastebasket(self):
        pid = self.put()
        self.c.react(pid, self.ann, pe.TRASH, at=int(self.now * 1000))
        self.c.react(pid, self.ann, pe.KEEP)
        out = self.run_pass(after_s=DAY)
        self.assertIn(pid, self.c.posts)
        self.assertIn("Kept ♾️", out)

    def test_trash_goes_after_its_grace(self):
        pid = self.put(text="one-off report")
        self.c.react(pid, self.ann, pe.TRASH, at=int(self.now * 1000))
        self.run_pass(after_s=11 * 3600)
        self.assertIn(pid, self.c.posts, "720 minutes have not passed")
        self.run_pass(after_s=12 * 3600 + 60)
        self.assertNotIn(pid, self.c.posts)
        self.assertEqual(self.deleted()[0]["source"], "🗑️")

    def test_the_grace_is_a_setting(self):
        self.make_edge(EDGE_POST_EXPIRE="on", EDGE_POST_TRASH_GRACE_MIN="10")
        pid = self.put()
        self.c.react(pid, self.ann, pe.TRASH, at=int(self.now * 1000))
        self.run_pass(after_s=11 * 60)
        self.assertNotIn(pid, self.c.posts)

    def test_who_may_mark(self):
        mine = self.put(user=self.bobs, text="bob's bot")
        stranger = self.put(user=self.bobs, text="carol marks it")
        listed = self.put(user=self.bobs, text="dave is listed")
        dave = self.c.user("dave")
        t = int(self.now * 1000)
        self.c.react(mine, self.ann, pe.TRASH, at=t)            # the edge owner
        self.c.react(stranger, self.carol, pe.TRASH, at=t)      # neither owner nor listed
        self.c.react(listed, dave, pe.TRASH, at=t)
        self.make_edge(EDGE_POST_EXPIRE="on", EDGE_POST_TRASHERS=dave)     # user ids, as EDGE_ADMIN_CONFIRMERS
        out = pe.run(self.admin(13 * 3600), "test", dry=False)
        self.assertNotIn(mine, self.c.posts)
        self.assertNotIn(listed, self.c.posts)
        self.assertIn(stranger, self.c.posts)
        self.assertIn("by @carol — not the bot's owner", out)


class Never(Expiry):
    def trash(self, pid):
        self.c.react(pid, self.ann, pe.TRASH, at=int(self.now * 1000))

    def test_what_the_pass_never_takes(self):
        pe.set_rule(self.admin(), self.news, "discussion", "1d")
        person = self.put(user=self.bob, text="a person's words")
        edge_own = self.put(user=self.c.me, text="the edge's own")
        plugin = self.put(user=self.plugin, text="a plugin's post")
        pinned = self.put(text="pinned")
        self.c.posts[pinned]["is_pinned"] = True
        answered = self.put(text="answered by a person")
        self.c.post(self.news, self.carol, "a reply", root=answered)
        other_bot = self.put(text="answered by another bot")
        reply = self.c.post(self.news, self.bobs, "a bot's reply", root=other_bot, at=int(self.now * 1000))
        logged = self.put(channel=self.log, text="in the log")
        group = self.c.channel(self.team, "g", "G", {self.bot, self.ann, self.c.me})
        grouped = self.put(channel=group, text="in a group message", expire_s=-DAY)
        for pid in (person, edge_own, plugin, pinned, answered, other_bot, logged, grouped):
            self.trash(pid)
        self.run_pass(after_s=60)
        out = self.run_pass(after_s=2 * DAY)
        for pid in (person, edge_own, plugin, pinned, answered, other_bot, logged, grouped):
            self.assertIn(pid, self.c.posts, self.c.posts.get(pid, {}).get("message"))
        self.assertIn("pinned — unpin it first", out)
        self.assertIn("replies by others (@carol)", out)
        self.assertIn("replies by others (@bob-ci)", out)
        self.assertNotIn("in the log", out, "the log channel is not read at all")
        self.assertNotIn("group message", out, "a direct or group message is not read at all")
        self.assertEqual(self.marks(grouped), set())
        self.assertEqual([j["post"] for j in self.deleted()], [reply], "a reply is a post of its own bot")

    def test_a_root_with_replies_of_its_own_bot_and_the_edge_goes(self):
        root = self.put(text="a long report", expire_s=60)
        part = self.c.post(self.news, self.bot, "part 2", root=root)
        self.c.post(self.news, self.c.me, "an edge note", root=root)
        self.run_pass(after_s=30)
        self.run_pass(after_s=120)
        self.assertNotIn(root, self.c.posts)
        self.assertNotIn(part, self.c.posts, "the server takes the replies with the root")
        line = self.deleted()[0]
        self.assertEqual([r["message"] for r in line["replies"]], ["part 2", "an edge note"],
                         "the replies' texts are in the journal too")

    def test_not_a_member_nothing_goes(self):
        aside = self.c.channel(self.team, "aside", "O", {self.bot, self.ann})
        pid = self.put(channel=aside, expire_s=-DAY)
        self.c.react(pid, self.ann, pe.TRASH, at=int((self.now - DAY) * 1000))
        self.run_pass()
        out = self.run_pass(after_s=60)
        self.assertIn(pid, self.c.posts)
        self.assertIn("not a member of aside — no ⏳ countdown and nothing deleted there", out)

    def test_a_bot_in_no_channel_does_not_stop_the_pass(self):
        self.c.user("lonely-bot", bot=True, owner=self.bob)       # the server answers its channels with a broken body
        pid = self.put(expire_s=-60)
        self.run_pass()
        self.assertIn("deleted 1", self.run_pass(after_s=60))
        self.assertNotIn(pid, self.c.posts)

    def test_a_channel_that_fails_is_a_line_and_the_pass_goes_on(self):
        broken = self.c.channel(self.team, "broken", "O", {self.bot, self.c.me})
        self.put(channel=broken, expire_s=-60)
        pid = self.put(expire_s=-60)
        self.c.fail_always = [(rf"GET /channels/{broken}/posts", 500)]
        self.run_pass()
        out = self.run_pass(after_s=60)
        self.assertNotIn(pid, self.c.posts)
        self.assertIn("⚠️ broken: not read (500)", out)
        last = json.loads((self.tmp / "state" / "post-expire.json").read_text())
        self.assertEqual(last["failed_channels"], ["broken"], "the pass is recorded, so the sweep waits a period")

    def test_the_page_limit_is_a_setting_and_said(self):
        self.make_edge(EDGE_POST_EXPIRE="on", EDGE_POST_SCAN_PAGES="1")
        for n in range(201):
            self.put(text=f"n{n}")
        out = self.run_pass(dry=True)
        self.assertIn("only the newest `EDGE_POST_SCAN_PAGES` pages were read", out)

    def test_posts_older_than_the_scan_are_not_read(self):
        self.make_edge(EDGE_POST_EXPIRE="on", EDGE_POST_SCAN_DAYS="3")
        old = self.put(expire_s=-DAY, at=int((self.now - 4 * DAY) * 1000))
        self.run_pass()
        self.run_pass(after_s=60)
        self.assertIn(old, self.c.posts)


class Recheck(Expiry):
    """Each post is read again right before its delete: what changed since the scan is skipped."""

    def stale(self, change):
        pid = self.put(expire_s=-60)
        self.c.react(pid, self.c.me, pe.COUNT)
        self.c.react(pid, self.c.me, "zero")
        a = self.admin(60)
        plan = pe.scan(a)
        change(pid)
        with mock.patch.object(pe, "scan", return_value=plan):
            out = pe.run(a, "test", dry=False)
        self.assertIn(pid, self.c.posts)
        self.assertIn("skipped: changed", out)
        return out

    def test_infinity_after_the_scan(self):
        self.assertIn("♾️ since the scan", self.stale(lambda pid: self.c.react(pid, self.ann, pe.KEEP)))

    def test_pinned_after_the_scan(self):
        self.assertIn("pinned since the scan", self.stale(lambda pid: self.c.posts[pid].update(is_pinned=True)))

    def test_a_reply_after_the_scan(self):
        out = self.stale(lambda pid: self.c.post(self.news, self.carol, "wait", root=pid))
        self.assertIn("a reply by someone else since the scan", out)

    def test_the_wastebasket_taken_off(self):
        pid = self.put()
        self.c.react(pid, self.ann, pe.TRASH, at=int(self.now * 1000))
        a = self.admin(DAY)
        plan = pe.scan(a)
        self.c.reactions = [r for r in self.c.reactions if r["post_id"] != pid]
        with mock.patch.object(pe, "scan", return_value=plan):
            out = pe.run(a, "test", dry=False)
        self.assertIn(pid, self.c.posts)
        self.assertIn("the 🗑️ was taken off", out)

    def test_one_pass_at_a_time(self):
        self.assertTrue(pe._PASS_LOCK.acquire(blocking=False))
        try:
            self.assertIn("running already", pe.run(self.admin(), "test", dry=False))
            self.assertEqual(pe.due(self.admin()), -1)
        finally:
            pe._PASS_LOCK.release()


class Switches(Expiry):
    def test_off_by_default_no_pass_no_reactions(self):
        self.make_edge(EDGE_POST_EXPIRE="")
        pid = self.put(expire_s=3600)
        for k in range(3):
            out = executor.sweep(self.e, clock=lambda k=k: self.now + k * 2 * DAY)
            self.assertEqual(out["posts_expired"], -1)
        self.assertIn(pid, self.c.posts)
        self.assertEqual(self.marks(pid), set())
        self.assertFalse(any(w[1] == "/reactions" for w in self.c.writes))

    def test_a_value_that_is_neither_is_off_with_a_line(self):
        self.make_edge(EDGE_POST_EXPIRE="yes")
        self.assertFalse(pe.enabled(self.admin()))
        self.assertTrue(any("EDGE_POST_EXPIRE" in x for x in self.lines))

    def test_switching_off_takes_the_countdowns_off_once(self):
        pid = self.put(expire_s=3 * DAY)
        executor.sweep(self.e, clock=lambda: self.now)                  # the first start: the clock begins
        executor.sweep(self.e, clock=lambda: self.now + DAY + 60)
        self.assertEqual(self.marks(pid), {pe.COUNT, "one"})
        self.make_edge(EDGE_POST_EXPIRE="off")
        executor.sweep(self.e, clock=lambda: self.now + DAY + 120)
        self.assertEqual(self.marks(pid), set())
        self.assertIn(pid, self.c.posts, "nothing deleted when off")
        reads = len(self.c.calls)
        executor.sweep(self.e, clock=lambda: self.now + 9 * DAY)
        self.assertFalse([c for c in self.c.calls[reads:] if "/users/" in c[1] and c[1].endswith("/channels")],
                         "no more reading once the countdowns are off")
        self.assertIn(pid, self.c.posts)

    def test_a_channel_switched_off(self):
        pid = self.put(expire_s=3 * DAY)
        self.run_pass()
        self.assertTrue(self.marks(pid))
        pe.set_channel(self.admin(), self.news, False)
        self.c.react(pid, self.ann, pe.TRASH, at=int(self.now * 1000))
        out = self.run_pass(after_s=4 * DAY)
        self.assertIn(pid, self.c.posts)
        self.assertEqual(self.marks(pid), set(), "its countdown is taken off")
        self.assertIn("switched off", out)
        pe.set_channel(self.admin(), self.news, True)
        self.run_pass(after_s=4 * DAY)
        self.assertNotIn(pid, self.c.posts, "a 🗑️ that stood its grace needs no countdown")


class Schedule(Expiry):
    def sweep(self, after_s):
        return executor.sweep(self.e, clock=lambda: self.now + after_s)["posts_expired"]

    def test_once_every_period_counted_on_disk(self):
        pid = self.put(expire_s=60)
        self.assertEqual(self.sweep(0), -1, "the first start runs no pass")
        self.assertEqual(self.sweep(23 * 3600), -1)
        self.assertEqual(self.marks(pid), set())
        self.make_edge(EDGE_POST_EXPIRE="on")                    # a restart: the last pass is read from disk
        self.assertEqual(self.sweep(24 * 3600 + 1), 0, "the first pass marks")
        self.assertEqual(self.marks(pid), {pe.COUNT, "zero"})
        self.assertEqual(self.sweep(25 * 3600), -1)
        self.assertEqual(self.sweep(48 * 3600 + 2), 1)
        self.assertNotIn(pid, self.c.posts)

    def test_zero_runs_only_on_demand(self):
        self.make_edge(EDGE_POST_EXPIRE="on", EDGE_POST_EXPIRE_EVERY_H="0")
        pid = self.put(expire_s=60)
        self.assertEqual(self.sweep(0), -1)
        self.assertEqual(self.sweep(9 * DAY), -1)
        self.assertIn(pid, self.c.posts)


class ExpireCommand(Expiry):
    def say(self, user, text, channel=None):
        form = {"user_id": user, "user_name": self.c.users[user]["username"], "team_id": self.team,
                "channel_id": channel or self.news, "text": text}
        with patch.dict(os.environ, {"AIMOST_PLUGINS": "admin"}), patch.object(pe, "spawn", lambda job: job()):
            return commands.run(self.e, "post", form)

    def dm_reports(self, user):
        dm = next(cid for cid, ch in self.c.channels.items() if ch["type"] == "D" and self.c.members[cid] == {user, self.c.me})
        return [p["message"] for p in sorted(self.c.posts.values(), key=lambda p: p["create_at"]) if p["channel_id"] == dm]

    def test_rules_are_set_by_channel_admins_and_the_edge_owner(self):
        self.assertIn("channel admins and the edge owner", self.say(self.bob, "expire rule mr 3d"))
        self.assertEqual(pe.rules_for(self.admin(), self.news), {})
        self.c.channel_roles[(self.bob, self.news)] = "channel_user channel_admin"
        out = self.say(self.bob, "expire rule mr 3d")
        self.assertIn("Rule set", out)
        self.assertIn("`mr` — goes after 3d", out)
        out = self.say(self.ann, "expire rule status 12h")                 # the edge owner, not a channel admin
        self.assertIn("`status` — goes after 12h", out)
        self.assertIn("`mr` — goes after 3d", self.say(self.carol, "expire rules"), "anyone reads the rules")
        rule = [j for j in self.journal() if j.get("action") == "post-expire-rule"]
        self.assertEqual([(j["by"], j["kind"], j["rule"]) for j in rule], [("bob", "mr", "3d"), ("ann", "status", "12h")])

    def test_the_channel_switch(self):
        self.assertIn("channel admins", self.say(self.bob, "expire channel off"))
        out = self.say(self.ann, "expire channel off")
        self.assertIn("switched off", out)
        self.assertTrue(pe.channel_off(self.admin(), self.news))
        self.say(self.ann, "expire channel on")
        self.assertFalse(pe.channel_off(self.admin(), self.news))

    def test_usage(self):
        for text in ("expire rule mr", "expire rule chat 3d", "expire rule mr soon", "expire channel maybe", "expire x"):
            self.assertIn("Usage", self.say(self.ann, text), text)

    def test_the_pass_runs_off_the_request_and_reports_by_dm(self):
        pid = self.put(expire_s=-60)
        self.assertIn("edge owner and the admin confirmers", self.say(self.bob, "expire --now"))
        self.assertIn(pid, self.c.posts)
        self.assertIn("Started", self.say(self.ann, "expire --dry-run"))
        self.assertIn("dry run", self.dm_reports(self.ann)[-1])
        self.assertIn(pid, self.c.posts)
        self.assertIn("Started", self.say(self.ann, "expire --now"))
        self.say(self.ann, "expire --now")
        self.assertIn("deleted 1", self.dm_reports(self.ann)[-1])
        self.assertNotIn(pid, self.c.posts)

    def test_the_command_does_not_wait_for_the_pass(self):
        jobs = []
        form = {"user_id": self.ann, "user_name": "ann", "team_id": self.team, "channel_id": self.news,
                "text": "expire --now"}
        with patch.dict(os.environ, {"AIMOST_PLUGINS": "admin"}), patch.object(pe, "spawn", jobs.append), \
                patch.object(pe, "run", side_effect=AssertionError("run on the request")):
            self.assertIn("Started", commands.run(self.e, "post", form))
        self.assertEqual(len(jobs), 1)

    def test_off_on_the_edge(self):
        self.make_edge(EDGE_POST_EXPIRE="off")
        pid = self.put(expire_s=-60)
        self.assertIn("off on this edge", self.say(self.ann, "expire --now"))
        self.assertIn(pid, self.c.posts)
        self.assertIn("off on this edge", self.say(self.ann, "expire rules"))
        self.say(self.ann, "expire --dry-run")
        self.assertIn("off on this edge", self.dm_reports(self.ann)[-1])
        self.say(self.ann, "expire rule mr 3d")
        self.assertEqual({k: v[:2] for k, v in pe.rules_for(self.admin(), self.news).items()}, {"mr": ("3d", "channel")},
                         "a rule is kept while off")

    def test_a_bot_is_refused(self):
        self.assertIn("not open to you", self.say(self.bot, "expire rules"))


class PurgeWorld(Expiry):
    def setUp(self):
        super().setUp()
        self.make_edge(EDGE_POST_EXPIRE="off")                  # independent of the pass
        self.root = self.c.user("root")
        self.c.users[self.root]["roles"] = "system_user system_admin"
        self.c.members[self.news].add(self.root)

    def purge(self, user, channel=None, text="purge"):
        form = {"user_id": user, "user_name": self.c.users[user]["username"], "team_id": self.team,
                "channel_id": channel or self.news, "text": text}
        with patch.dict(os.environ, {"AIMOST_PLUGINS": "admin"}):
            return commands.run(self.e, "post", form)

    def card(self):
        cards = [p for p in self.c.posts.values() if (p["props"] or {}).get(P("purge"))]
        return cards[-1] if cards else None

    def press(self, user=None, answer="yes", card=None):
        card = card or self.card()
        ctx = next(a["integration"]["context"] for a in card["props"]["attachments"][0]["actions"]
                   if a["integration"]["context"]["answer"] == answer)
        return executor.Admin(self.e).press({"user_id": user or self.root, "post_id": card["id"], "context": ctx})


class Purge(PurgeWorld):
    def test_the_card_lists_and_the_press_deletes_exactly_those(self):
        person = self.put(user=self.bob, text="a person's line\nsecond")
        bots = self.put(text="a bot's line")
        clean = self.put(text="no mark")
        for pid, who in ((person, self.carol), (bots, self.bob)):
            self.c.react(pid, who, pe.TRASH)
        out = self.purge(self.root)
        self.assertIn("2 post(s)", out)
        card = self.card()
        self.assertEqual(card["channel_id"], self.news)
        self.assertIn("@bob — “a person's line” · 🗑️ by @carol", card["message"])
        self.assertIn("@ann-news — “a bot's line” · 🗑️ by @bob", card["message"])
        self.assertIn(person, self.c.posts, "nothing deleted before the press")
        r = self.press()
        self.assertIn("Purged 2 of 2", r["ephemeral_text"])
        self.assertNotIn(person, self.c.posts)
        self.assertNotIn(bots, self.c.posts)
        self.assertIn(clean, self.c.posts)
        self.assertIsNone(self.card(), "the card is deleted after the press")
        lines = [j for j in self.journal() if j.get("action") == "posts-purge" and j.get("result") == "deleted"]
        self.assertEqual({j["message"] for j in lines}, {"a person's line\nsecond", "a bot's line"})
        logged = [p for p in self.c.posts.values() if p["channel_id"] == self.log]
        self.assertTrue(any("@root purged 2 post(s) in ~news" in p["message"] for p in logged))

    def test_what_is_never_taken(self):
        pinned = self.put(text="pinned")
        self.c.posts[pinned]["is_pinned"] = True
        answered = self.put(user=self.bob, text="answered")
        self.c.post(self.news, self.carol, "carol's reply", root=answered)
        own_reply = self.put(user=self.bob, text="bob answers himself")
        self.c.post(self.news, self.bob, "bob again", root=own_reply)
        bot_reply = self.put(user=self.bob, text="a bot replied")
        self.c.post(self.news, self.bot, "the bot's reply", root=bot_reply)
        edge_own = self.put(user=self.c.me, text="the edge's own")
        for pid in (pinned, answered, own_reply, bot_reply, edge_own):
            self.c.react(pid, self.ann, pe.TRASH)
        self.purge(self.root)
        msg = self.card()["message"]
        self.assertIn("pinned — unpin it first", msg)
        self.assertIn("replies by @carol", msg)
        self.assertIn("a post of the edge", msg)
        self.press()
        for pid in (pinned, answered, edge_own):
            self.assertIn(pid, self.c.posts)
        self.assertNotIn(own_reply, self.c.posts, "its author's own replies go with it")
        self.assertNotIn(bot_reply, self.c.posts, "a bot's reply is not a person's")

    def test_who_may_purge(self):
        pid = self.put()
        self.c.react(pid, self.ann, pe.TRASH)
        self.assertIn("system admin and the edge owner", self.purge(self.bob))
        self.assertIn("not open to you", self.purge(self.bot))
        self.assertIsNone(self.card())
        self.assertIn("1 post(s)", self.purge(self.ann), "the edge owner")

    def test_only_the_asker_presses_once_within_the_window(self):
        pid = self.put()
        self.c.react(pid, self.ann, pe.TRASH)
        self.purge(self.root)
        card = self.card()
        self.assertIn("only the one who asked", self.press(user=self.ann)["ephemeral_text"])
        self.assertIn(pid, self.c.posts)
        with mock.patch.object(postpurge.time, "time", return_value=time.time() + 16 * 60):
            self.assertIn("15 minutes passed", self.press(card=card)["ephemeral_text"])
        self.assertIn(pid, self.c.posts)
        self.assertNotIn(card["id"], self.c.posts, "an expired card is deleted")

    def test_a_second_press_is_refused(self):
        self.c.react(self.put(), self.ann, pe.TRASH)
        self.purge(self.root)
        card = dict(self.card())
        self.c.posts[card["id"]] = card
        self.press(answer="no", card=card)
        self.c.posts[card["id"]] = card                          # as if the delete of the card had failed
        self.assertIn("already pressed", self.press(card=card)["ephemeral_text"])

    def test_the_list_changed_after_the_card(self):
        a = self.put(text="first")
        self.c.react(a, self.ann, pe.TRASH)
        self.purge(self.root)
        b = self.put(text="second")
        self.c.react(b, self.ann, pe.TRASH)
        r = self.press()
        self.assertIn("list changed", r["ephemeral_text"])
        self.assertIn(a, self.c.posts)
        self.assertIn(b, self.c.posts)

    def test_declined(self):
        a = self.put()
        self.c.react(a, self.ann, pe.TRASH)
        self.purge(self.root)
        self.assertIn("declined", self.press(answer="no")["ephemeral_text"])
        self.assertIn(a, self.c.posts)
        self.assertIsNone(self.card())

    def test_where_it_is_refused_and_nothing_to_do(self):
        self.assertIn("audit", self.purge(self.root, channel=self.log))
        self.assertIn("direct or group", self.purge(self.root, channel=self.dm))
        self.assertIn("Nothing to purge", self.purge(self.root))
        self.assertIsNone(self.card())

    def test_an_unpressed_card_goes_with_the_sweep(self):
        self.c.react(self.put(), self.ann, pe.TRASH)
        self.purge(self.root)
        card = self.card()["id"]
        executor.sweep(self.e, clock=lambda: time.time() + 60)
        self.assertIn(card, self.c.posts)
        out = executor.sweep(self.e, clock=lambda: time.time() + 16 * 60)
        self.assertEqual(out["purge_cards_expired"], 1)
        self.assertNotIn(card, self.c.posts)

    def test_post_delete_takes_a_finished_card_only(self):
        self.c.react(self.put(), self.ann, pe.TRASH)
        self.purge(self.root)
        card = self.card()
        a = self.admin()
        now = int(time.time() * 1000)
        self.assertIn("purge card", a.edge_post_kept(card, self.c.me, now))
        self.assertIsNone(a.edge_post_kept(card, self.c.me, now + 16 * 60_000))


class PurgeChecks(PurgeWorld):
    def test_a_reply_after_the_card_changes_the_list(self):
        root = self.put(user=self.bob, text="root")
        self.c.react(root, self.ann, pe.TRASH)
        self.purge(self.root)
        self.c.post(self.news, self.bot, "a bot's late reply", root=root)
        self.assertIn("list changed", self.press()["ephemeral_text"])
        self.assertIn(root, self.c.posts)

    def test_each_post_is_read_again_before_its_delete(self):
        a = self.put(text="first")
        b = self.put(text="second")
        for pid in (a, b):
            self.c.react(pid, self.ann, pe.TRASH)
        self.purge(self.root)
        listed, skipped = postpurge.collect(executor.Admin(self.e), self.news)
        self.c.reactions = [r for r in self.c.reactions if r["post_id"] != a]      # the 🗑️ taken off since the card
        with mock.patch.object(postpurge, "collect", return_value=(listed, skipped)):
            r = self.press()
        self.assertIn("Purged 1 of 2", r["ephemeral_text"])
        self.assertIn("skipped: changed 1", r["ephemeral_text"])
        self.assertIn(a, self.c.posts)
        self.assertNotIn(b, self.c.posts)
        skipped_lines = [j for j in self.journal() if str(j.get("result", "")).startswith("skipped: changed")]
        self.assertEqual([j["post"] for j in skipped_lines], [a])

    def test_the_replies_taken_with_a_root_are_in_the_journal(self):
        root = self.put(user=self.bob, text="bob's question")
        self.c.post(self.news, self.bob, "bob adds", root=root)
        self.c.post(self.news, self.bot, "the bot answers", root=root)
        self.c.react(root, self.ann, pe.TRASH)
        self.purge(self.root)
        self.press()
        line = next(j for j in self.journal() if j.get("result") == "deleted" and j.get("post") == root)
        self.assertEqual([r["message"] for r in line["replies"]], ["bob adds", "the bot answers"])

    def test_the_limit_and_the_window_come_from_settings(self):
        self.make_edge(EDGE_POST_EXPIRE="off", EDGE_POST_PURGE_MAX="1")
        for n in range(3):
            self.c.react(self.put(text=f"p{n}"), self.ann, pe.TRASH)
        self.assertIn("1 post(s)", self.purge(self.root))
        msg = self.card()["message"]
        self.assertIn("…and 2 more", msg)
        self.assertIn(f"within {executor.TTL_S // 60} minutes", msg)


class PostFlags(unittest.TestCase):
    def test_kind_and_expire_write_props(self):
        from aimost import cli_post
        with patch.object(cli_post.post, "Poster") as P_, patch("sys.stdout"), \
                patch.object(cli_post.post, "role_name", return_value="news"):
            P_.return_value.send.return_value = ["posted"]
            self.assertEqual(cli_post.main(["--kind", "mr", "--expire", "36h", "MR is ready"]), 0)
            kw = P_.return_value.send.call_args.kwargs
            self.assertEqual((kw["kind"], kw["expire_ms"]), ("mr", 36 * 3600_000))

    def test_refusals(self):
        from aimost import cli_post
        with patch.object(cli_post.post, "Poster"), patch("sys.stderr"), \
                patch.object(cli_post.post, "role_name", return_value="news"):
            for argv in (["--kind", "chat", "x"], ["--expire", "soon", "x"], ["--expire", "0d", "x"],
                         ["--expire", "1d", "--ask", "q", "a", "b"], ["--kind", "mr", "--pin", "p" * 26, "x"]):
                self.assertNotEqual(cli_post.main(argv), 0, argv)


if __name__ == "__main__":
    unittest.main()
