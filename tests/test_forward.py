"""Forwarding to a remote role — spec delivery ("A remote role's events are forwarded"). Test: NEW."""

from __future__ import annotations

import json
import os
import sys
import textwrap
from unittest import mock

from helpers import IsolatedTest, SRC

from aimost import forward, inbox, paths, reminders, waiting

# The "far side": takes the event on stdin and puts it into another inbox directory with the real ``put-json``.
# MODE (a file next to it): ok | fail | hang | store-then-fail (stores, then exits 1 — the reply is lost).
FAKE = textwrap.dedent('''
    import os, subprocess, sys, time
    here = os.path.dirname(os.path.abspath(__file__))
    mode = open(os.path.join(here, "mode")).read().strip()
    data = sys.stdin.buffer.read()
    open(os.path.join(here, "calls"), "a").write("x\\n")
    open(os.path.join(here, "argv"), "w").write(repr(sys.argv[1:]))
    if mode == "hang":
        time.sleep(60)
    if mode == "fail":
        sys.stderr.write("ssh: connect to host-a: Connection refused\\n")
        sys.exit(255)
    env = dict(os.environ, AIMOST_INBOX_DIR=os.path.join(here, "far-inbox"), PYTHONPATH=%r)
    r = subprocess.run([sys.executable, "-m", "aimost", "inbox", "put-json", sys.argv[1]], input=data, env=env)
    sys.exit(1 if mode == "store-then-fail" else r.returncode)
''' % SRC)


class ForwardCase(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.far = self.tmp / "far"
        self.far.mkdir()
        (self.far / "fake.py").write_text(FAKE)
        self.mode("ok")

    def mode(self, m):
        (self.far / "mode").write_text(m)

    def remote(self, role="builder", **extra):
        d = paths.config_dir() / "remote"
        d.mkdir(parents=True, exist_ok=True)
        cfg = {"cmd": [sys.executable, str(self.far / "fake.py"), role]}
        cfg.update(extra)
        (d / f"{role}.json").write_text(json.dumps(cfg))

    def calls(self):
        p = self.far / "calls"
        return len(p.read_text().split()) if p.exists() else 0

    def far_events(self, role="builder"):
        p = self.far / "far-inbox" / f"{role}.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []

    def local_files(self, role="builder"):
        d = paths.inbox_dir()
        return sorted(p.name for p in d.glob(f"{role}.*")) if d.exists() else []

    def journal(self):
        p = paths.state_dir() / "forward.log"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


class Forwarding(ForwardCase):
    def test_put_goes_to_the_far_inbox_and_nothing_stays_here(self):
        self.remote()
        r = self.aimost("inbox", "put", "builder", "hello", "--from", "alice", "--kind", "message", "--role", "peer",
                        "--thread", "t" * 26)
        self.assertEqual(r.returncode, 0, r.stderr)
        ev = self.far_events()
        self.assertEqual(len(ev), 1)
        self.assertEqual({k: ev[0][k] for k in ("from", "kind", "text", "role", "thread")},
                         {"from": "alice", "kind": "message", "text": "hello", "role": "peer", "thread": "t" * 26})
        self.assertRegex(ev[0]["id"], r"^[0-9a-f]{32}$")
        self.assertEqual(self.local_files(), [], "a remote role keeps no local inbox")
        self.assertEqual(inbox.Inbox("builder").count(), 0)

    def test_failure_refuses_with_a_message_and_notes_it_without_the_text(self):
        self.remote(attempts=1)
        self.mode("fail")
        r = self.aimost("inbox", "put", "builder", "secret words", "--from", "alice")
        self.assertEqual(r.returncode, inbox.FORWARD_FAILED)
        self.assertIn("remote role", r.stderr)
        self.assertIn("exit 255", r.stderr)
        self.assertEqual(self.local_files(), [])
        j = self.journal()
        self.assertEqual([(x["ok"], x["role"], x["from"]) for x in j], [(False, "builder", "alice")])
        self.assertNotIn("secret words", (paths.state_dir() / "forward.log").read_text())

    def test_timeout_is_a_refusal_and_does_not_hang(self):
        self.remote(attempts=1, timeout_s=0.5)
        self.mode("hang")
        r = self.aimost("inbox", "put", "builder", "x")
        self.assertEqual(r.returncode, inbox.FORWARD_FAILED)
        self.assertIn("timeout", r.stderr)
        self.assertEqual(self.local_files(), [])

    def test_a_repeated_send_is_stored_once(self):
        self.remote(attempts=2)
        self.mode("store-then-fail")        # the far side took it, the answer was lost: the retry carries the same id
        r = self.aimost("inbox", "put", "builder", "once")
        self.assertEqual(r.returncode, inbox.FORWARD_FAILED)
        self.assertEqual(self.calls(), 2)
        self.assertEqual(len(self.far_events()), 1)
        self.assertEqual([x["attempts"] for x in self.journal()], [2])

    def test_put_json_takes_an_id_once_and_never_forwards_on(self):
        self.remote()           # this machine also lists the role as remote: put-json must still write locally
        e = json.dumps({"text": "hi", "from": "alice", "id": "a" * 16})
        for _ in range(2):
            self.assertEqual(self.aimost("inbox", "put-json", "builder", input=e).returncode, 0)
        lines = (paths.inbox_dir() / "builder.jsonl").read_text().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(self.calls(), 0)

    def test_put_json_keeps_the_trusted_bot_flag(self):
        e = json.dumps({"text": "ping", "from": "playbooks-bot", "role": "peer", "via": "mp", "trusted_bot": True,
                        "id": "d" * 16})
        self.assertEqual(self.aimost("inbox", "put-json", "builder", input=e).returncode, 0)
        line = json.loads((paths.inbox_dir() / "builder.jsonl").read_text().splitlines()[0])
        self.assertIs(line.get("trusted_bot"), True, "a trusted bot's post keeps its flag on the far side")
        e2 = json.dumps({"text": "ping", "trusted_bot": "yes", "id": "e" * 16})
        self.assertEqual(self.aimost("inbox", "put-json", "builder", input=e2).returncode, 0)
        line2 = json.loads((paths.inbox_dir() / "builder.jsonl").read_text().splitlines()[1])
        self.assertNotIn("trusted_bot", line2, "only a true boolean, like held and declined")

    def test_a_failed_write_does_not_leave_the_id_taken(self):
        e = {"text": "hi", "from": "alice", "id": "b" * 16}
        box = inbox.Inbox("builder")
        target = paths.inbox_dir() / "builder.jsonl"
        target.mkdir(parents=True)          # the write fails (a directory is in the way), the id file is writable
        with self.assertRaises(OSError):
            box.append(dict(e))
        target.rmdir()
        self.assertTrue(box.append(dict(e)), "the retry after a failed write must store the event, not call it a duplicate")
        self.assertFalse(box.append(dict(e)))

    def test_put_json_takes_what_the_config_may_let_through(self):
        e = json.dumps({"text": "x" * 300_000, "from": "alice", "id": "c" * 16})
        self.assertEqual(self.aimost("inbox", "put-json", "builder", input=e).returncode, 0)

    def test_put_json_refuses_bad_events(self):
        for bad in ("not json", "[]", json.dumps({"text": ""}), json.dumps({"text": "x", "role": "root"}),
                    json.dumps({"text": "x", "from": 5}), json.dumps({"text": "x", "id": "../x"})):
            r = self.aimost("inbox", "put-json", "builder", input=bad)
            self.assertEqual(r.returncode, 2, bad)
        self.assertEqual(self.local_files(), [])

    def test_too_large_is_refused_before_running_anything(self):
        self.remote(max_bytes=200)
        r = self.aimost("inbox", "put", "builder", "y" * 500)
        self.assertEqual(r.returncode, inbox.FORWARD_FAILED)
        self.assertIn("limit", r.stderr)
        self.assertEqual(self.calls(), 0)

    def test_the_event_never_reaches_the_command_line(self):
        self.remote()
        self.assertEqual(self.aimost("inbox", "put", "builder", "$(touch /tmp/pwned) ; rm -rf x", "--from", "a b").returncode, 0)
        self.assertEqual((self.far / "argv").read_text(), repr(["builder"]))
        self.assertEqual(self.far_events()[0]["text"], "$(touch /tmp/pwned) ; rm -rf x")

    def test_a_broken_config_refuses_instead_of_writing_locally(self):
        d = paths.config_dir() / "remote"
        d.mkdir(parents=True)
        for bad in ("{", json.dumps({"cmd": "ssh host"}), json.dumps({"cmd": []}), json.dumps({"cmd": ["x"], "attempts": 0}),
                    json.dumps({"cmd": ["x", 3]})):
            (d / "builder.json").write_text(bad)
            r = self.aimost("inbox", "put", "builder", "x")
            self.assertEqual(r.returncode, inbox.FORWARD_FAILED, bad)
            self.assertIn("not a valid forward config", r.stderr)
        self.assertEqual(self.local_files(), [])

    def test_a_missing_command_is_a_refusal(self):
        d = paths.config_dir() / "remote"
        d.mkdir(parents=True)
        (d / "builder.json").write_text(json.dumps({"cmd": [str(self.tmp / "no-such-binary")]}))
        r = self.aimost("inbox", "put", "builder", "x")
        self.assertEqual(r.returncode, inbox.FORWARD_FAILED)
        self.assertIn("cannot run", r.stderr)


class OtherRolesAsBefore(ForwardCase):
    def test_a_local_role_is_written_here_with_no_id(self):
        self.remote()           # builder is remote; reviewer is not
        r = self.aimost("inbox", "put", "reviewer", "hi", "--from", "alice")
        self.assertEqual(r.returncode, 0, r.stderr)
        ev = [json.loads(x) for x in (paths.inbox_dir() / "reviewer.jsonl").read_text().splitlines()]
        self.assertEqual([e["text"] for e in ev], ["hi"])
        self.assertNotIn("id", ev[0])
        self.assertEqual(self.calls(), 0)
        self.assertEqual(inbox.Inbox("reviewer").count(), 1)


class EveryWritePoint(ForwardCase):
    """The library paths that put an event into a role's inbox — all go through ``Inbox.put``."""

    def test_the_link_the_plugin_source_and_waiting_forward(self):
        from aimost import plugins
        self.remote()
        inbox.Inbox("builder").put("direct")
        plugins.SourceInbox("gitlab", "builder", None).put("mr update", kind="mr")
        waiting.put_event("builder", "pin", sender="bridge", kind="message")
        self.assertEqual([e["text"] for e in self.far_events()], ["direct", "mr update", "pin"])
        self.assertEqual(self.local_files(), [])

    def test_link_put_notes_a_failure_and_goes_on(self):
        from aimost import link
        self.remote(attempts=1)
        self.mode("fail")
        c = link.Link.__new__(link.Link)
        c.c, c.name = {}, "work"
        with mock.patch.object(link, "log") as lg:
            link.Link.put(c, "builder", "text", sender="alice")
        self.assertIn("remote role", lg.call_args[0][0])
        self.assertEqual(self.local_files(), [])

    def test_a_reminder_for_a_remote_role_goes_there_and_a_failed_one_stays_due(self):
        self.remote(attempts=1)
        self.mode("fail")
        r = {"id": "r1", "text": "check", "setter": "alice", "weight": "owner"}
        with self.assertRaises(inbox.InboxError):
            reminders._put("builder", r, "r1@1", 0.0)
        self.mode("ok")
        self.assertIsNone(reminders._put("builder", r, "r1@1", 0.0), "no local line to point at")
        self.assertEqual(self.far_events()[-1]["kind"], "reminder")
        self.assertEqual(self.local_files(), [])
