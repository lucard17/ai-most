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
        with redirect_stdout(io.StringIO()):
            for argv in (["on"], ["on", "steward"], ["rule", "*", "classify"], ["rule", "chit", "skip"]):
                cli.main(argv)
        p = mock.patch.object(classify, "jev", classify.stub)
        p.start()
        self.addCleanup(p.stop)

    def test_rules_file_is_owner_only(self):
        self.assertEqual(stat.S_IMODE(os.stat(rules.path()).st_mode), 0o600)

    def test_routine_waits_urgent_wakes_chitchat_spared(self):
        self.box._f(".cursor").write_text(str(len(self.box._lines())))   # the setUp's event read
        self.box.put("nightly build passed", via="c", channel="builds")
        self.once()
        self.assertFalse(self.out.exists(), "batched")
        self.box.put("prod is down, 500 everywhere", via="c", channel="builds")
        self.once()
        self.assertEqual(self.out.read_text().count("woke"), 1)
        memo = json.loads((paths.inbox_dir() / "steward.triage.json").read_text())
        self.assertEqual([memo[k]["d"]["wake"] for k in sorted(memo, key=int)], ["batch", "now"])

    def test_off_role_is_not_touched(self):
        with redirect_stdout(io.StringIO()):
            cli.main(["off", "steward"])
        self.box.put("nightly build passed", via="c", channel="builds")
        self.once()
        self.assertEqual(self.out.read_text().count("woke"), 1)


class Decide(unittest.TestCase):
    D = {"enabled": True, "roles": {"r": True}, "channels": {"*": "classify", "b": "batch", "x": "skip"}}

    def test_the_owners_dm_and_a_reminder_are_never_sent(self):
        def never(*a):
            raise AssertionError("sent")
        for e in ({"channel": "dm", "role": "owner", "text": "hi"}, {"kind": "reminder", "role": "owner", "text": "t"}):
            self.assertEqual(decide("r", e, ["r"], [], self.D, classifier=never)["wake"], "now")

    def test_rule_actions_do_not_ask(self):
        def never(*a):
            raise AssertionError("sent")
        self.assertEqual(decide("r", {"channel": "b", "text": "t"}, ["r"], [], self.D, classifier=never)["wake"], "batch")
        self.assertEqual(decide("r", {"channel": "x", "text": "t"}, ["r"], [], self.D, classifier=never)["wake"], "none")

    def test_an_unavailable_classifier_falls_back_to_waking(self):
        def down(*a):
            raise classify.Unavailable("timeout")
        d = decide("r", {"channel": "c", "text": "hello"}, ["r"], [], self.D, classifier=down)
        self.assertEqual((d["wake"], d["source"]), ("now", "fallback (timeout)"))

    def test_an_unsure_answer_wakes(self):
        def unsure(*a):
            return {"urgent": 0.1, "wake": "none", "wake_conf": 0.3, "urgency": 0.2, "needs_owner": 0.1,
                    "for_role": "r", "answers_open": 0.1}
        self.assertEqual(decide("r", {"channel": "c", "text": "x"}, ["r"], [], self.D, classifier=unsure)["wake"], "now")

    def test_another_roles_event_is_a_suggestion(self):
        def other(*a):
            return {"urgent": 0.1, "wake": "batch", "wake_conf": 0.9, "urgency": 0.2, "needs_owner": 0.1,
                    "for_role": "q", "answers_open": 0.1}
        d = decide("r", {"channel": "c", "text": "x"}, ["r", "q"], [], self.D, classifier=other)
        self.assertEqual((d["wake"], d["forward"]), ("batch", "q"))

    def test_the_batch_wakes_by_age_or_size(self):
        b = {"wake": "batch"}
        with mock.patch.dict(os.environ, {"AIMOST_TRIAGE_BATCH_S": "100", "AIMOST_TRIAGE_BATCH_N": "3"}):
            self.assertEqual(verdict([(0, b)], 50), "hold")
            self.assertEqual(verdict([(0, b)], 100), "now")
            self.assertEqual(verdict([(0, b), (40, b), (45, b)], 50), "now")
            self.assertEqual(verdict([(0, {"wake": "none"})], 50), "drop")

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

    def test_no_key_is_unavailable(self):
        with self.assertRaises(classify.Unavailable):
            classify.jev("r", {"text": "x"}, ["r"], [])

    def test_a_loose_key_file_is_refused(self):
        p = os.path.join(self.d, "typesafe-key")
        with open(p, "w") as f:
            f.write("k")
        os.chmod(p, 0o644)
        with self.assertRaises(classify.Unavailable):
            classify.key()

    def test_request_and_answer_shape(self):
        os.environ["TYPESAFE_API_KEY"] = "k"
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
                "urgent": {"type": "noul", "noul": 0.9}, "wake": {"type": "choice", "choice": "now", "confidence": 0.8},
                "urgency": {"type": "score", "score": 1.7}, "needs_owner": {"type": "noul", "noul": 0.2},
                "for_role": {"type": "choice", "choice": "r"}, "answers_open": {"type": "noul", "noul": 0.0}},
                "usage": {"input_tokens": 400}}).encode())
        with mock.patch("urllib.request.urlopen", urlopen):
            r = classify.jev("r", {"text": "prod is down", "channel": "c"}, ["r", "q"], ["Q?"])
        self.assertEqual(seen["auth"], "Bearer k")
        self.assertEqual(seen["body"]["model"], "jev-latest")
        self.assertEqual(set(seen["body"]["questions"]), {"urgent", "wake", "urgency", "needs_owner", "for_role", "answers_open"})
        self.assertEqual(seen["body"]["state"]["event"]["text"], "prod is down")
        self.assertEqual((r["wake"], r["urgent"], r["for_role"]), ("now", 0.9, "r"))


if __name__ == "__main__":
    unittest.main()
