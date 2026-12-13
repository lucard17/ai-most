"""proto/inbox-triage: the dispatcher's wake gate and the triage plugin (rules, decisions, the batch, Jev's client
without the network)."""
import io
import json
import os
import stat
import unittest
from contextlib import redirect_stdout
from unittest import mock

from test_dispatch import DispatchTest

from aimost import dispatch, paths
from aimost_triage import classify, cli, decide, rules, verdict


class Gate(DispatchTest):
    def setUp(self):
        super().setUp()
        self.out = self.tmp / "cmd.out"
        self.wake_list(f"steward cmd echo woke >> {self.out}")
        self.said = []
        self.addCleanup(dispatch.WAKE_GATES.clear)

    def gate(self, word):
        def fn(role, events, now):
            self.said.append((role, [i for i, _ in events]))
            return word
        dispatch.WAKE_GATES[:] = [fn]

    def woke(self):
        return self.out.read_text().count("woke") if self.out.exists() else 0

    def test_hold_leaves_the_events_for_a_later_pass(self):
        self.gate("hold")
        self.once()
        self.once()
        self.assertEqual(self.woke(), 0)
        self.assertEqual(self.said, [("steward", [1]), ("steward", [1])], "asked again each pass with the same events")
        self.gate("now")
        self.box.put("two", sender="owner1")
        self.once()
        self.assertEqual(self.woke(), 1)
        self.assertEqual(self.said[-1], ("steward", [1, 2]), "the batch wakes together")

    def test_drop_spares_the_wake_and_keeps_the_event(self):
        self.gate("drop")
        self.once()
        self.once()
        self.assertEqual(self.woke(), 0)
        self.assertEqual(len(self.said), 1, "a dropped batch is not asked again")
        self.assertEqual(self.box.count(), 1, "the event stays unread")
        self.gate(None)
        self.box.put("two", sender="owner1")
        self.once()
        self.assertEqual(self.woke(), 1)
        self.assertEqual(self.said[-1], ("steward", [2]), "only the events after the dropped ones are asked")

    def test_a_failing_gate_abstains(self):
        def boom(role, events, now):
            raise RuntimeError("x")
        dispatch.WAKE_GATES[:] = [boom]
        self.once()
        self.assertEqual(self.woke(), 1)
        self.assertIn("wake gate", self.dlog())

    def test_now_from_any_gate_wins(self):
        dispatch.WAKE_GATES[:] = [lambda r, e, n: "hold", lambda r, e, n: "now"]
        self.once()
        self.assertEqual(self.woke(), 1)


class Plugin(DispatchTest):
    """The plugin's gate end to end with the stub classifier — nothing leaves the machine."""

    def setUp(self):
        super().setUp()
        self.out = self.tmp / "cmd.out"
        self.wake_list(f"steward cmd echo woke >> {self.out}")
        import aimost_triage
        self.addCleanup(dispatch.WAKE_GATES.clear)
        dispatch.WAKE_GATES[:] = [aimost_triage.gate]
        self.cli("on", "steward")
        self.cli("rule", "*", "classify")
        self.cli("rule", "chit", "skip")
        p = mock.patch.object(classify, "jev", classify.stub)
        p.start()
        self.addCleanup(p.stop)
        self.box._f(".cursor").write_text(str(len(self.box._lines())))   # the setUp's event read

    def cli(self, *argv):
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli.main(list(argv)), 0)
        return out.getvalue()

    def woke(self):
        return self.out.read_text().count("woke") if self.out.exists() else 0

    def test_rules_file_is_owner_only(self):
        self.assertEqual(stat.S_IMODE(os.stat(rules.path()).st_mode), 0o600)

    def test_on_is_one_step_and_says_the_state_in_one_line(self):
        out = self.cli("on", "other")
        self.assertEqual(out.count("\n"), 1)
        self.assertIn("triage other: on — global on", out)

    def test_routine_waits_urgent_wakes(self):
        self.box.put("nightly build passed", via="c", channel="builds", role="peer")
        self.once()
        self.assertEqual(self.woke(), 0, "batched")
        self.box.put("prod is down, 500 everywhere", via="c", channel="builds", role="peer")
        self.once()
        self.assertEqual(self.woke(), 1)
        memo = json.loads((paths.inbox_dir() / "steward.triage.json").read_text())
        self.assertEqual([memo[k]["d"]["wake"] for k in sorted(memo, key=int)], ["batch", "now"])

    def test_off_wakes_the_held_batch_on_the_next_pass(self):
        self.box.put("nightly build passed", via="c", channel="builds", role="peer")
        self.box.put("nightly build passed again", via="c", channel="builds", role="peer")
        self.once()
        self.assertEqual(self.woke(), 0)
        self.cli("off", "steward")
        self.once()
        self.assertEqual(self.woke(), 1, "the held batch wakes at once, nothing lost")

    def test_the_global_switch_off_stops_every_role(self):
        self.cli("off")
        self.box.put("nightly build passed", via="c", channel="builds", role="peer")
        self.once()
        self.assertEqual(self.woke(), 1)

    def test_a_setting_takes_effect_on_the_next_pass(self):
        self.cli("set", "urgent_at", "0.1")
        self.box.put("nightly build passed", via="c", channel="builds", role="peer")   # stub urgency 0.2
        self.once()
        self.assertEqual(self.woke(), 1)


class Decide(unittest.TestCase):
    D = {"enabled": True, "roles": {"r": True}, "channels": {"*": "classify", "b": "batch", "x": "skip"},
         "settings": {}, "role_settings": {}, "channel_settings": {}}

    def d(self, **settings):
        return dict(self.D, settings=settings)

    @staticmethod
    def never(*a):
        raise AssertionError("sent")

    @staticmethod
    def answers(**a):
        def fn(role, e, roles, oq, names, st):
            fn.names = list(names)
            return {k: v for k, v in a.items() if k.split("_conf")[0] in names}
        return fn

    def test_the_owners_dm_and_a_reminder_are_never_sent(self):
        for e in ({"channel": "dm", "role": "owner", "via": "c", "text": "hi"},
                  {"kind": "reminder", "role": "owner", "text": "t"}):
            self.assertEqual(decide("r", e, ["r"], [], self.D, classifier=self.never)["wake"], "now")

    def test_a_persons_dm_and_a_mention_wake_by_default_without_sending(self):
        dm = {"channel": "dm", "role": "person", "via": "c", "text": "hi?"}
        men = {"channel": "c", "role": "person", "via": "c", "text": "look", "routed": "mention"}
        for e in (dm, men):
            self.assertEqual(decide("r", e, ["r"], [], self.D, classifier=self.never)["wake"], "now")
        self.assertEqual(decide("r", dm, ["r"], [], self.d(person_dm="batch"), classifier=self.never)["wake"], "batch")

    def test_talk_batches_a_question_asks_for_whom(self):
        talk = {"channel": "c", "role": "person", "via": "c", "text": "hello all"}
        self.assertEqual(decide("r", talk, ["r"], [], self.D, classifier=self.never)["wake"], "batch")
        fn = self.answers(urgent=0.1, for_role="q", for_role_conf=0.9)
        q = dict(talk, text="who knows the index?")
        x = decide("r", q, ["r", "q"], [], self.D, classifier=fn)
        self.assertEqual((x["wake"], x["forward"], fn.names), ("batch", "q", ["urgent", "for_role"]))
        fn = self.answers(urgent=0.1, for_role="r", for_role_conf=0.9)
        self.assertEqual(decide("r", q, ["r", "q"], [], self.D, classifier=fn)["wake"], "now")

    def test_rule_actions_do_not_ask(self):
        self.assertEqual(decide("r", {"channel": "b", "text": "t"}, ["r"], [], self.D, classifier=self.never)["wake"], "batch")
        self.assertEqual(decide("r", {"channel": "x", "text": "t"}, ["r"], [], self.D, classifier=self.never)["wake"], "none")

    def test_threshold_source(self):
        e = {"channel": "c", "kind": "gitlab", "text": "x"}
        for u, want in ((0.45, "now"), (0.2, "batch"), (0.01, "none")):
            fn = self.answers(urgent=u, wake="now", wake_conf=1.0)
            x = decide("r", e, ["r"], [], self.D, classifier=fn)
            self.assertEqual((x["wake"], fn.names), (want, ["urgent"]))
        fn = self.answers(urgent=0.01)
        self.assertEqual(decide("r", e, ["r"], [], self.d(ignore_below="off"), classifier=fn)["wake"], "batch")

    def test_jev_and_both_sources(self):
        e = {"channel": "c", "kind": "gitlab", "text": "x"}
        fn = self.answers(urgent=0.1, wake="now", wake_conf=0.9)
        self.assertEqual(decide("r", e, ["r"], [], self.d(source="jev"), classifier=fn)["wake"], "now")
        self.assertEqual(fn.names, ["wake"])
        self.assertEqual(decide("r", e, ["r"], [], self.d(source="both"), classifier=fn)["wake"], "now")
        fn = self.answers(urgent=0.1, wake="batch", wake_conf=0.3)
        self.assertEqual(decide("r", e, ["r"], [], self.d(source="jev"), classifier=fn)["wake"], "now", "unsure wakes")
        fn = self.answers(urgent=0.01, wake="none", wake_conf=0.9)
        self.assertEqual(decide("r", e, ["r"], [], self.d(source="both"), classifier=fn)["wake"], "none")

    def test_owner_bump_asks_one_more_question(self):
        e = {"channel": "c", "kind": "gitlab", "text": "x"}
        fn = self.answers(urgent=0.1, owner=0.9)
        x = decide("r", e, ["r"], [], self.d(owner_at=0.8), classifier=fn)
        self.assertEqual((x["wake"], fn.names), ("now", ["urgent", "owner"]))

    def test_channel_over_role_over_global(self):
        d = dict(self.D, settings={"urgent_at": 0.9}, role_settings={"r": {"urgent_at": 0.8}},
                 channel_settings={"c": {"urgent_at": 0.3}})
        self.assertEqual(rules.effective(d, "r", "c")["urgent_at"], 0.3)
        self.assertEqual(rules.effective(d, "r", "z")["urgent_at"], 0.8)
        self.assertEqual(rules.effective(d, "q", "z")["urgent_at"], 0.9)

    def test_an_unavailable_classifier_falls_back_to_waking(self):
        def down(*a):
            raise classify.Unavailable("timeout")
        d = decide("r", {"channel": "c", "kind": "gitlab", "text": "hello"}, ["r"], [], self.D, classifier=down)
        self.assertEqual((d["wake"], d["source"]), ("now", "fallback (timeout)"))

    def test_the_batch_wakes_by_age_size_or_digest(self):
        b = {"wake": "batch"}
        st = rules.effective({"settings": {"batch_window_s": 100, "batch_max": 3}})
        self.assertEqual(verdict([(0, b)], 50, st), "hold")
        self.assertEqual(verdict([(0, b)], 100, st), "now")
        self.assertEqual(verdict([(0, b), (40, b), (45, b)], 50, st), "now")
        self.assertEqual(verdict([(0, {"wake": "none"})], 50, st), "drop")
        from datetime import datetime
        t0 = datetime(2026, 12, 13, 7, 50).timestamp()
        st = rules.effective({"settings": {"batch_window_s": 99999, "digest_at": "08:00,14:00"}})
        self.assertEqual(verdict([(t0, b)], t0 + 300, st), "hold")
        self.assertEqual(verdict([(t0, b)], t0 + 600, st), "now")

    def test_settings_parse(self):
        self.assertEqual(rules.parse("ignore_below", "off"), "off")
        self.assertEqual(rules.parse("digest_at", "08:00, 14:00"), "08:00,14:00")
        for n, v in (("urgent_at", "2"), ("source", "x"), ("digest_at", "8am"), ("nope", "1")):
            with self.assertRaises(ValueError):
                rules.parse(n, v)

    def test_keys(self):
        self.assertEqual(rules.key_of({"channel": "dev"}), "dev")
        self.assertEqual(rules.key_of({"kind": "gitlab"}), "kind:gitlab")
        self.assertEqual(rules.key_of({"kind": "message", "from": "peer"}), "local")


class Jev(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.d = tempfile.mkdtemp()
        self.env = mock.patch.dict(os.environ, {"AIMOST_CONFIG_DIR": self.d}, clear=False)
        self.env.start()
        os.environ.pop("TYPESAFE_API_KEY", None)
        self.addCleanup(self.env.stop)
        self.st = rules.effective({})

    def test_no_key_is_unavailable(self):
        with self.assertRaises(classify.Unavailable):
            classify.jev("r", {"text": "x"}, ["r"], [], ["urgent"], self.st)

    def test_a_loose_key_file_is_refused(self):
        p = os.path.join(self.d, "typesafe-key")
        with open(p, "w") as f:
            f.write("k")
        os.chmod(p, 0o644)
        with self.assertRaises(classify.Unavailable):
            classify.key()

    def test_request_and_answer_shape_and_a_questions_file(self):
        os.environ["TYPESAFE_API_KEY"] = "k"
        qf = os.path.join(self.d, "q.json")
        with open(qf, "w") as f:
            json.dump({"urgent": {"type": "noul", "instructions": "on fire for {role}"}}, f)
        seen = {}

        class R(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        def urlopen(req, timeout):
            seen["auth"] = req.headers["Authorization"]
            seen["body"] = json.loads(req.data)
            return R(json.dumps({"answers": {
                "urgent": {"type": "noul", "noul": 0.9}, "for_role": {"type": "choice", "choice": "q", "confidence": 0.7}},
                "usage": {"input_tokens": 400}}).encode())
        st = dict(self.st, questions_file=qf)
        with mock.patch("urllib.request.urlopen", urlopen):
            r = classify.jev("r", {"text": "prod is down", "channel": "c"}, ["r", "q"], [], ["urgent", "for_role"], st)
        self.assertEqual(seen["auth"], "Bearer k")
        self.assertEqual(seen["body"]["model"], "jev-latest")
        self.assertEqual(set(seen["body"]["questions"]), {"urgent", "for_role"})
        self.assertEqual(seen["body"]["questions"]["urgent"]["instructions"], "on fire for r")
        self.assertEqual(set(seen["body"]["questions"]["for_role"]["criteria"]), {"r", "q", "unclear"})
        self.assertEqual(seen["body"]["state"]["event"]["text"], "prod is down")
        self.assertEqual((r["urgent"], r["for_role"], r["usage"]["input_tokens"]), (0.9, "q", 400))


if __name__ == "__main__":
    unittest.main()
