"""Working hours (bot-hours spec): the schedule grammar, midnight windows, the next opening, exceptions, fail-open."""

from __future__ import annotations

import json
import time
import unittest
from datetime import datetime, timedelta

import helpers
from helpers import IsolatedTest

from aimost import hours

MON_9 = datetime(2026, 11, 30, 9, 30)     # a Monday
MON_10 = datetime(2026, 11, 30, 10, 0)
MON_19 = datetime(2026, 11, 30, 19, 0)
SAT_23 = datetime(2026, 12, 5, 23, 30)
SUN_1 = datetime(2026, 12, 6, 1, 0)


class Schedule(unittest.TestCase):
    def test_default_and_role_lines(self):
        w, errs = hours.for_role("mon-fri 10-19;review:*;deployer:sat+sun 11-18", "review")
        self.assertIsNone(w, "review is always open")
        self.assertEqual(errs, [])
        w, _ = hours.for_role("mon-fri 10-19;review:*", "other")
        self.assertEqual([(sorted(d), f, t) for d, f, t in w], [([0, 1, 2, 3, 4], 600, 1140)])
        w, _ = hours.for_role("mon-fri 10-19;deployer:sat+sun 11-18", "deployer")
        self.assertEqual([(sorted(d), f, t) for d, f, t in w], [([5, 6], 660, 1080)])

    def test_bad_value_fails_open(self):
        w, errs = hours.for_role("mon-fri 10-19;tue- 8", "x")
        self.assertEqual(len(errs), 1, "the bad window is reported")
        # a whole-key failure (every window bad) still opens: no windows line survives -> default None
        w, errs = hours.for_role("nonsense", "x")
        self.assertTrue(len(errs) >= 1)
        w2, _ = hours.for_role("mon-fri 25-26", "x")   # time out of range, whole key has one bad window only
        self.assertIsNone(w2)                          # no surviving default: the key is ignored, the role stays open
        self.assertTrue(hours.open_at(None), "None windows mean always open")
        w3, errs3 = hours.for_role("", "x")            # the key absent at all — the same: always open, no errors
        self.assertIsNone(w3)
        self.assertEqual(errs3, [])

    def test_boundaries(self):
        w, _ = hours.for_role("mon-fri 10-19", "x")
        self.assertFalse(hours.open_at(w, MON_9))
        self.assertTrue(hours.open_at(w, MON_10), "from belongs to the window")
        self.assertFalse(hours.open_at(w, MON_19), "to does not")

    def test_midnight_crossing(self):
        w, _ = hours.for_role("sat 22-02", "x")
        self.assertTrue(hours.open_at(w, SAT_23))
        self.assertTrue(hours.open_at(w, SUN_1), "the tail belongs to Saturday's window")

    def test_next_open(self):
        w, _ = hours.for_role("mon-fri 10-19", "x")
        nxt = hours.next_open(w, MON_19)
        self.assertEqual(datetime.fromtimestamp(nxt / 1000).strftime("%a %H:%M"), "Tue 10:00")
        self.assertIsNone(hours.next_open(w, MON_10))
        self.assertIsNone(hours.next_open(None, MON_19))


    def test_fmt_when(self):
        def ms(dt):
            return int(dt.timestamp() * 1000)
        now = MON_9.timestamp()
        self.assertEqual(hours.fmt_when(ms(MON_10), now=now), "10:00", "today")
        self.assertEqual(hours.fmt_when(ms(MON_10 + timedelta(days=1)), now=now), "10:00", "tomorrow needs no day word")
        self.assertEqual(hours.fmt_when(ms(MON_10 + timedelta(days=3)), now=now), "Thu 10:00", "a named day when later")


class Exceptions(IsolatedTest):
    def test_term_forms(self):
        self.assertEqual(hours.parse_term(["6h"], MON_10), int((MON_10.timestamp() + 21600) * 1000))
        self.assertEqual(hours.parse_term(["90m"], MON_10), int((MON_10.timestamp() + 5400) * 1000))
        self.assertEqual(hours.parse_term(["until", "09:00"], MON_10),
                         int(datetime(2026, 12, 1, 9, 0).timestamp() * 1000), "next such time")
        self.assertEqual(hours.parse_term([], MON_10), int(MON_10.replace(hour=23, minute=59).timestamp() * 1000))
        self.assertIsNone(hours.parse_term(["tomorrow"]))

    def test_exception_opens_and_expires(self):
        st = self.tmp / "state"
        hours.set_exception(st, "deployer", int((time.time() + 3600) * 1000), "chat")
        self.assertEqual(json.loads(hours.exception_file(st, "deployer").read_text())["by"], "chat")
        open_, nxt, errs = hours.is_open("mon-fri 10-19", "deployer", st, MON_9)
        self.assertTrue(open_, "the exception opens the role outside the hours")
        self.assertIsNone(nxt)
        self.assertTrue(hours.clear_exception(st, "deployer"))
        open_, nxt, _ = hours.is_open("mon-fri 10-19", "deployer", st, MON_9)
        self.assertFalse(open_)
        hours.set_exception(st, "deployer", int((time.time() - 5) * 1000), "cli")
        self.assertIsNone(hours.exception_until(st, "deployer"))
        self.assertFalse(hours.exception_file(st, "deployer").exists(), "an expired file is gone")

    def test_tz(self):
        self.assertIsInstance(hours.tz_minutes(), int)
        self.assertTrue(-12 * 60 <= hours.tz_minutes() <= 14 * 60)


if __name__ == "__main__":
    unittest.main()
