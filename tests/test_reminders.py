"""Reminders kept by the bridge (reminders spec): the store and the time forms, firing in the dispatcher's pass, the
weight a reminder carries into the turn it starts, and the decision log."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
import unittest
from datetime import datetime
from unittest import mock

from attested import ChatWorld
from fakes import SessionTest
from helpers import SRC, IsolatedTest
from test_hooks import HookTest

from aimost import hooks, inbox, paths, reminders, trace


def at(*a) -> float:
    return datetime(*a).timestamp()


class Store(IsolatedTest):
    NOW = at(2026, 12, 10, 21, 0)          # a Thursday

    def test_a_moment_is_due_next(self):
        r = reminders.add("deployer", "08:40", "morning window: the list and the card", "deployer", now=self.NOW)
        self.assertEqual(r["next"], at(2026, 12, 11, 8, 40), "past today: tomorrow")
        self.assertEqual(reminders.parse("22:15", self.NOW)[0], at(2026, 12, 10, 22, 15), "still today")
        self.assertEqual(reminders.parse("21:00", self.NOW)[0], at(2026, 12, 11, 21, 0), "now is not next")
        self.assertEqual(reminders.parse("+30m", self.NOW), (self.NOW + 1800, None))
        self.assertEqual(reminders.parse("+2h", self.NOW)[0], self.NOW + 7200)
        self.assertEqual(reminders.parse("2026-12-11 08:40", self.NOW), (at(2026, 12, 11, 8, 40), None))
        self.assertEqual([x["id"] for x in reminders.items("deployer")], [r["id"]])
        out = self.aimost("remind", "add", "08:40", "the window", env={"AIMOST_ROLE": "deployer"})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertRegex(out.stdout, r"^[0-9a-f]{6} next \d{4}-\d\d-\d\d 08:40 ")

    def test_the_next_time_of_a_cron_line(self):
        nxt = lambda spec, *now: datetime.fromtimestamp(reminders.next_cron(spec, at(*now)))
        # a working-hours line on a Friday evening goes to Monday morning
        self.assertEqual(nxt("*/30 10-19 * * 1-5", 2026, 12, 11, 19, 45), datetime(2026, 12, 14, 10, 0))
        self.assertEqual(nxt("*/30 10-19 * * 1-5", 2026, 12, 14, 10, 0), datetime(2026, 12, 14, 10, 30))
        # the first of the next month, across the year
        self.assertEqual(nxt("0 9 1 * *", 2026, 12, 15, 0, 0), datetime(2027, 1, 1, 9, 0))
        # day of week 0 and 7 are both Sunday; every weekday is reached, none skipped
        self.assertEqual(nxt("0 9 * * 7", 2026, 12, 10, 12, 0), datetime(2026, 12, 13, 9, 0))
        self.assertEqual(nxt("0 9 * * 0", 2026, 12, 10, 12, 0), datetime(2026, 12, 13, 9, 0))
        for dow in range(7):
            got = nxt(f"0 9 * * {dow}", 2026, 12, 10, 12, 0)
            self.assertEqual((got.weekday() + 1) % 7, dow)
            self.assertLessEqual((got - datetime(2026, 12, 10, 12, 0)).days, 6, f"day {dow} is not skipped")
        self.assertEqual(nxt("0 9,17 * * *", 2026, 12, 10, 12, 0), datetime(2026, 12, 10, 17, 0))
        self.assertEqual(nxt("0 8-18/5 * * *", 2026, 12, 10, 14, 0), datetime(2026, 12, 10, 18, 0))
        # both day fields restricted: either matches (13th, or a Friday)
        self.assertEqual(nxt("0 9 13 * 5", 2026, 12, 10, 12, 0), datetime(2026, 12, 11, 9, 0))
        self.assertEqual(nxt("0 9 29 2 *", 2026, 12, 10, 12, 0), datetime(2028, 2, 29, 9, 0))

    def test_an_unreadable_time_is_refused(self):
        for when in ("tomorrow morning", "61 * * * *", "* * * *", "25:00", "+0m", "2026-13-01 10:00", "*/0 * * * *"):
            with self.assertRaises(reminders.RemindError, msg=when) as e:
                reminders.add("deployer", when, "x", "deployer", now=self.NOW)
            self.assertIn("HH:MM", str(e.exception), "names the forms it accepts")
        out = self.aimost("remind", "add", "tomorrow morning", "x", env={"AIMOST_ROLE": "deployer"})
        self.assertEqual(out.returncode, 2)
        self.assertIn("HH:MM", out.stderr)
        self.assertEqual(reminders.items("deployer"), [], "nothing is written")

    def test_too_often_is_refused(self):
        for when in ("* * * * *", "*/4 * * * *", "0,1 9 * * *", "0,58 0,23 * * *"):
            with self.assertRaises(reminders.RemindError, msg=when) as e:
                reminders.add("deployer", when, "check", "deployer", now=self.NOW)
            self.assertIn("300 s", str(e.exception))
        reminders.add("deployer", "*/5 * * * *", "check", "deployer", now=self.NOW)
        os.environ["AIMOST_REMIND_MIN_S"] = "60"
        self.addCleanup(os.environ.pop, "AIMOST_REMIND_MIN_S", None)
        reminders.add("deployer", "* * * * *", "check", "deployer", now=self.NOW)
        self.assertEqual(len(reminders.items("deployer")), 2)

    def test_the_past_the_empty_text_and_the_limit_are_refused(self):
        with self.assertRaisesRegex(reminders.RemindError, "in the past"):
            reminders.add("deployer", "2020-01-01 10:00", "x", "deployer", now=self.NOW)
        with self.assertRaisesRegex(reminders.RemindError, "empty"):
            reminders.add("deployer", "+5m", "  ", "deployer", now=self.NOW)
        with self.assertRaisesRegex(reminders.RemindError, "together"):
            reminders.add("deployer", "+5m", "x", "deployer", via="it", now=self.NOW)
        os.environ["AIMOST_REMIND_MAX"] = "2"
        self.addCleanup(os.environ.pop, "AIMOST_REMIND_MAX", None)
        reminders.add("deployer", "+5m", "a", "deployer", now=self.NOW)
        reminders.add("deployer", "+6m", "b", "deployer", now=self.NOW)
        with self.assertRaisesRegex(reminders.RemindError, "AIMOST_REMIND_MAX=2"):
            reminders.add("deployer", "+7m", "c", "deployer", now=self.NOW)
        self.assertEqual([r["text"] for r in reminders.items("deployer")], ["a", "b"])

    def test_two_writers_lose_nothing(self):
        code = ("import sys\nfrom aimost import reminders\nfor i in range(10):\n"
                "    reminders.add('deployer', '+%dm' % (i + 1), sys.argv[1] + str(i), 'deployer')\n")
        procs = [subprocess.Popen([sys.executable, "-c", code, w], env=dict(os.environ, PYTHONPATH=SRC),
                                  stderr=subprocess.PIPE, text=True) for w in "abcd"]
        self.assertEqual([p.communicate()[1] for p in procs], [""] * 4)
        self.assertEqual(len(reminders.items("deployer")), 40)

    def test_the_role_is_the_callers_own(self):
        out = self.aimost("remind", "add", "+5m", "x")
        self.assertEqual(out.returncode, 2)
        self.assertIn("no role", out.stderr)
        out = self.aimost("remind", "add", "+5m", "first", env={"AIMOST_ROLE": "deployer"})
        self.assertEqual(out.returncode, 0, out.stderr)
        rid = out.stdout.split()[0]
        out = self.aimost("remind", "add", "--role", "deployer", "+9m", "second", env={"AIMOST_ROLE": "curator"})
        self.assertEqual(out.returncode, 0, out.stderr)
        listing = self.aimost("remind", "list", "deployer").stdout
        self.assertIn("first", listing)
        self.assertIn("set by curator", listing)
        self.assertEqual(self.aimost("remind", "rm", rid, env={"AIMOST_ROLE": "deployer"}).returncode, 0)
        self.assertEqual(self.aimost("remind", "rm", rid, env={"AIMOST_ROLE": "deployer"}).returncode, 1)
        self.assertEqual([r["text"] for r in reminders.items("deployer")], ["second"])


class Hardening(IsolatedTest):
    """review of #232"""

    def test_an_abbreviated_option_is_not_read(self):
        out = self.aimost("remind", "add", "--ro", "deployer", "+5m", "x", env={"AIMOST_ROLE": "curator"})
        self.assertEqual(out.returncode, 2)
        self.assertEqual((reminders.items("deployer"), reminders.items("curator")), ([], []))

    def test_a_time_beyond_the_horizon_is_refused(self):
        for when in ("+99999999999h", "+9999999m", "9999-01-01 10:00"):
            with self.assertRaisesRegex(reminders.RemindError, "years", msg=when):
                reminders.add("deployer", when, "x", "deployer")
        self.assertEqual(reminders.items("deployer"), [])
        self.assertEqual(self.aimost("remind", "list", "deployer").returncode, 0)
        os.environ["AIMOST_REMIND_HORIZON_S"] = "3600"
        self.addCleanup(os.environ.pop, "AIMOST_REMIND_HORIZON_S", None)
        with self.assertRaisesRegex(reminders.RemindError, "AIMOST_REMIND_HORIZON_S"):
            reminders.add("deployer", "+2h", "x", "deployer")
        reminders.add("deployer", "+30m", "x", "deployer")

    def test_a_corrupt_store_is_not_overwritten(self):
        d = paths.state_dir() / "reminders"
        d.mkdir(parents=True)
        (d / "deployer.json").write_text("{broken")
        with self.assertRaisesRegex(reminders.RemindError, "cannot be read"):
            reminders.add("deployer", "+5m", "x", "deployer")
        self.assertEqual((d / "deployer.json").read_text(), "{broken")
        out = self.aimost("remind", "list", "deployer")
        self.assertEqual(out.returncode, 2)
        self.assertIn("cannot be read", out.stderr)

    def test_a_bad_record_is_set_aside_and_the_others_fire_once(self):
        for t in ("a", "b", "c"):
            reminders.add("deployer", "+5m", t, "deployer", now=time.time() - 600)
        with reminders._locked("deployer") as st:
            st["items"][1]["next"] = "not a time"
        real = reminders._put

        def put(role, r, key, late):
            if r["text"] == "c":
                raise OSError("disk full")
            return real(role, r, key, late)
        with mock.patch.object(reminders, "_put", put):
            fired = reminders.fire_due()
            self.assertEqual(len(fired), 1)
            self.assertEqual(reminders.fire_due(), [], "the fired one does not fire again")
        texts = [e["text"] for _, e in inbox.Inbox("deployer")._events(0, 99)]
        self.assertEqual(len(texts), 1)
        self.assertTrue(texts[0].startswith("⏰ a"))
        self.assertEqual([r["text"] for r in reminders.items("deployer")], ["c"], "the failed one waits; the bad one is set aside")
        self.assertEqual(len(reminders.fire_due()), 1, "and fires once the inbox takes it")


@unittest.skipIf(not hasattr(time, "tzset"), "the zone is switched with time.tzset, which Windows does not have")
class Dst(IsolatedTest):
    def setUp(self):
        super().setUp()
        old = os.environ.get("TZ")
        os.environ["TZ"] = "Europe/Berlin"
        time.tzset()

        def back():
            os.environ.pop("TZ", None) if old is None else os.environ.__setitem__("TZ", old)
            time.tzset()
        self.addCleanup(back)

    def test_the_repeated_hour_does_not_fire_every_pass(self):
        start = datetime(2026, 10, 25, 0, 0).timestamp()      # the clocks go back at 03:00 that night
        for t in range(int(start), int(start) + 26 * 3600, 290):   # any moment, the repeated hour's second time too
            self.assertGreater(reminders.next_cron("*/30 * * * *", t), t)
        # a pass every 5 s for the whole day: the reminder fires once per slot, not on every pass
        os.environ["AIMOST_STATE_DIR"] = str(self.tmp / "dst")
        reminders.add("deployer", "*/30 * * * *", "x", "deployer", now=start)
        n = sum(len(reminders.fire_due(now=t)) for t in range(int(start), int(start) + 26 * 3600, 5))
        self.assertLessEqual(n, 52)


class TitledRole(SessionTest):
    def test_the_role_from_the_session_name(self):
        sid = self.session("reviewer")
        out = self.aimost("remind", "add", "+5m", "x", env={"CLAUDE_CODE_SESSION_ID": sid})
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertEqual(len(reminders.items("reviewer")), 1)


class Fire(SessionTest):
    def due(self, role="deployer", when="+5m", text="the window", setter=None, ago=600, **kw):
        return reminders.add(role, when, text, setter or role, now=time.time() - ago, **kw)

    def events(self, role="deployer"):
        return [e for _, e in inbox.Inbox(role)._events(0, 10 ** 6)]

    def test_a_due_reminder_is_one_event_and_a_one_time_one_is_removed(self):
        r = self.due()
        self.assertEqual(len(reminders.fire_due()), 1)
        self.assertEqual(reminders.fire_due(), [], "once")
        (e,) = self.events()
        self.assertEqual((e["kind"], e["from"], e["reminder"]), ("reminder", "deployer", r["id"]))
        self.assertTrue(e["text"].startswith("⏰ the window"))
        self.assertIn(r["id"], e["text"])
        self.assertEqual(reminders.items("deployer"), [])

    def test_missed_slots_give_one_late_event(self):
        # due at 10:00, 10:30 and 11:00 while the dispatcher was stopped; it starts at 11:10 (a Monday)
        r = reminders.add("deployer", "*/30 10-19 * * 1-5", "check", "deployer", now=at(2026, 12, 14, 9, 50))
        self.assertEqual(r["next"], at(2026, 12, 14, 10, 0))
        reminders.fire_due(now=at(2026, 12, 14, 11, 10))
        (e,) = self.events()
        self.assertIn("70 min late", e["text"])
        (left,) = reminders.items("deployer")
        self.assertEqual(left["next"], at(2026, 12, 14, 11, 30))

    def test_a_crash_between_the_event_and_the_store_repeats_it(self):
        self.due()
        with self.assertRaises(RuntimeError):
            with reminders._locked("deployer") as st:
                reminders._put("deployer", st["items"][0], "k", 0)
                raise RuntimeError("killed before the store moved on")
        reminders.fire_due()
        self.assertEqual(len(self.events()), 2, "repeated, not lost")

    def test_a_busy_session_gets_it_at_the_end_of_its_turn(self):
        sid = self.session("deployer")
        self.due()
        reminders.fire_due()
        inp = {"session_id": sid, "hook_event_name": "PostToolUse", "tool_name": "Bash", "tool_input": {}}
        inbox.set_mode("deployer", "chat")
        self.assertEqual(hooks.run("inbox", json.dumps(inp)).stdout, "", "not urgent: the turn goes on")
        r = hooks.run("inbox", json.dumps(dict(inp, hook_event_name="Stop")))
        self.assertIn("⏰ the window", r.stdout)
        self.assertEqual(inbox.Inbox("deployer").count(), 0)


class Weight(ChatWorld, HookTest):
    ROLE = "deployer"

    def setUp(self):
        super().setUp()
        self.chat_world(self.ROLE)

    def fire_and_read(self):
        reminders.fire_due()
        return self.box.unread(ack=True)

    def bash(self, guard, cmd):
        return self.hook(guard, tool_name="Bash", tool_input={"command": cmd})

    def test_the_own_note_carries_no_mark(self):
        reminders.add(self.ROLE, "+5m", "x", self.ROLE, now=time.time() - 600)
        (_, e), = self.fire_and_read()
        self.assertNotIn("role", e)
        self.assertFalse(self.mark(".peer").exists() or self.mark(".chat").exists())

    def test_the_event_names_its_setter(self):
        reminders.add(self.ROLE, "15:00", "look at the window thread", "release-curator", now=time.time() - 86400)
        (_, e), = self.fire_and_read()
        self.assertEqual(e["from"], "release-curator")
        self.assertIn("set by release-curator", e["text"])
        self.assertNotIn("role", e, "a session's message: no owner authority")
        self.assertFalse(self.mark(".peer").exists() or self.mark(".chat").exists())

    def test_a_reminder_set_in_a_peer_turn_fires_read_only(self):
        self.peer_post(sender="ivanov")
        self.assertEqual(reminders.weight_of(self.ROLE, self.ROLE), ("peer", "ivanov"))
        reminders.add(self.ROLE, "+5m", "merge sl-back!5000", self.ROLE, now=time.time() - 600)
        hooks.clear_turn_marks(self.ROLE)                      # that turn ended
        self.assertFalse(self.denied(self.bash("peer-guard", "gh pr merge 5000")))
        (_, e), = self.fire_and_read()
        self.assertEqual((e["role"], e["peers"]), ("peer", "ivanov"))
        self.assertTrue(inbox.is_peer(e), "without a connection too")
        self.assertIn("ivanov", self.mark(".peer").read_text())
        self.assertTrue(self.denied(self.bash("peer-guard", "gh pr merge 5000")))

    def test_a_reminder_of_the_owner_weighs_as_their_chat_post(self):
        deploy = 'ssh ops-1 "cd /src && ansible-playbook -i inv.ini --limit web-6 deploy-web.yml"'
        reminders.add(self.ROLE, "08:40", "deploy the window", "ann", weight="owner", now=time.time() - 86400)
        self.assertFalse(self.denied(self.bash("confirm-guard", deploy)))
        self.fire_and_read()
        self.assertTrue(self.mark(".chat").exists(), "without a connection too")
        self.assertTrue(self.denied(self.bash("confirm-guard", deploy)))
        hooks.clear_turn_marks(self.ROLE)
        reminders.add(self.ROLE, "08:40", "again", "ann", weight="owner", via="t", thread="a" * 26,
                      now=time.time() - 86400)
        (_, e), = self.fire_and_read()
        self.assertEqual((e["via"], e["thread"]), ("t", "a" * 26), "carried into the event")
        self.assertTrue(self.denied(self.bash("confirm-guard", deploy)))

    def test_a_codex_turn_label_follows_the_weight(self):
        hooks._write_json_mark(self.ROLE, ".turn", {"turn_id": "T1", "source": "wake"})
        reminders.add(self.ROLE, "+5m", "x", "ann", weight="owner", now=time.time() - 600)
        hooks.raise_label(self.ROLE, "T1", self.fire_and_read())
        self.assertEqual(hooks.turn_label(self.ROLE, "T1"), "chat")
        self.peer_post()
        reminders.add(self.ROLE, "+5m", "y", self.ROLE, now=time.time() - 600)
        hooks.raise_label(self.ROLE, "T1", self.fire_and_read())
        self.assertEqual(hooks.turn_label(self.ROLE, "T1"), "peer")
        hooks._write_json_mark(self.ROLE, ".turn", {"turn_id": "T2", "source": "wake"})
        hooks.raise_label(self.ROLE, "T2", [(1, {"role": "peer", "via": "t", "kind": "message", "text": "ping",
                                                  "trusted_bot": True})])
        self.assertEqual(hooks.turn_label(self.ROLE, "T2"), "wake", "a trusted bot's post raises nothing")

    def test_the_event_written_record_has_no_preview(self):
        reminders.add(self.ROLE, "+5m", "secret plan", self.ROLE, now=time.time() - 600)
        reminders.fire_due()
        (r,) = [x for x in trace.read_all() if x["code"] == "event-written"]
        self.assertNotIn("preview", r)


class Trace(SessionTest):
    def test_a_firing_is_recorded_without_its_text(self):
        reminders.add("deployer", "+5m", "secret plan", "deployer", now=time.time() - 600)
        reminders.fire_due()
        recs = trace.read_all()
        self.assertEqual([r["code"] for r in recs], ["event-written", "reminder-fired"])
        fired = recs[1]
        self.assertEqual((fired["role"], fired["line"]), ("deployer", 1))
        self.assertNotIn("secret", json.dumps(recs))
        out = self.aimost("trace", "deployer")
        self.assertIn("reminder-fired", out.stdout)
