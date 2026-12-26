"""Harness adapters: discovery, the duck-typed interface, the bundled claude and codex adapters, the failure streak
(spec: delivery — "A harness adapter owns the way its sessions launch")."""

from __future__ import annotations

import helpers  # noqa: F401

import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path
from typing import Optional
from unittest import mock

import test_dispatch as td
from fakes import SessionTest

from aimost import adapters, claude_store, dispatch, hooks, inbox, paths
from aimost.adapters import claude as claude_adapter
from aimost.adapters import codex as codex_adapter
from aimost.adapters import mcode as mcode_adapter

SEP = "\x1f"   # the streak key: role, separator, kind

FIXTURE = '''
NAME = "fixture"
MODEL_FLAG = "--mdl"
context_budget = 12345          # a capability the dispatcher has never heard of

def wake(name, *, model, args, flags, unread):
    return (["fixture-launch", name, str(unread), str(model)] + list(args) + list(flags["args"]), "/tmp")

def hint(name):
    return "start " + name + " by hand"
'''


class AdapterTest(SessionTest):
    def setUp(self) -> None:
        super().setUp()
        self.dir = self.tmp / "adapters"
        self.dir.mkdir()
        os.environ["AIMOST_ADAPTERS_DIR"] = str(self.dir)
        os.environ["AIMOST_WAKE_NO_SCOPE"] = "1"
        codex_adapter._dropped_logged = False

    def adapter(self, name: str, text: str) -> None:
        (self.dir / f"{name}.py").write_text(text)

    def box(self, name: str) -> inbox.Inbox:
        paths.private_dir(paths.inbox_dir())
        return inbox.Inbox(name)

    def streaks(self) -> dict:
        try:
            return json.loads((paths.inbox_dir() / "wake-failures.json").read_text())
        except OSError:
            return {}

    def dlog(self) -> str:
        try:
            return (paths.inbox_dir() / "dispatch.log").read_text()
        except OSError:
            return ""

    def plan(self, role: str, **entry) -> adapters.Plan:
        return adapters.attempt(self.box(role), entry, 3, adapters.owner_flags())


class Bounded(AdapterTest):
    def test_an_import_that_hangs_is_bounded(self):
        os.environ["AIMOST_WAKE_TIMEOUT_S"] = "0.2"
        self.adapter("slowimp", "import time\ntime.sleep(5)\n")
        t = time.time()
        with self.assertRaises(adapters.AdapterError):
            adapters.load("slowimp")
        self.assertLess(time.time() - t, 2)

    def test_a_hint_that_hangs_falls_back_to_the_default(self):
        os.environ["AIMOST_WAKE_TIMEOUT_S"] = "0.2"
        self.adapter("slowhint", "import time\ndef hint(name):\n    time.sleep(5)\n    return 'x'\n")
        mod = adapters.load("slowhint")
        t = time.time()
        self.assertIn("aimost wake add", adapters.hint_of(mod, "r"))
        self.assertLess(time.time() - t, 2)


class FixtureAdapter(AdapterTest):
    def test_a_fixture_from_the_adapters_dir_wakes_without_core_changes(self):
        self.adapter("fixture", FIXTURE)
        os.environ["AIMOST_WAKE_ARGS"] = "--x 1"
        p = self.plan("w", adapter="fixture", model="m1", args=["-a"])
        self.assertEqual((p.kind, p.cwd, p.live), ("launch", "/tmp", False))
        self.assertEqual(p.argv, ["fixture-launch", "w", "3", "m1", "-a", "--x", "1"])
        self.assertEqual(adapters.hint_of(p.module, "w"), "start w by hand")

    def test_unknown_capabilities_and_a_minimal_module_are_fine(self):
        self.adapter("bare", "def wake(name, *, model, args, flags, unread):\n    return ['x'], '/'\n")
        p = self.plan("w", adapter="bare")
        self.assertEqual(p.kind, "launch")
        self.assertIn("aimost wake add w", adapters.hint_of(p.module, "w"))

    def test_discovery_order_env_dir_then_user_dir_then_bundled(self):
        self.assertEqual(adapters.load("claude").NAME, "claude")
        user = Path(os.environ["HOME"]) / ".config" / "aimost" / "adapters"
        user.mkdir(parents=True)
        (user / "claude.py").write_text("NAME = 'user-claude'\n")
        (user / "only-user.py").write_text("NAME = 'only-user'\n")
        self.assertEqual(adapters.load("claude").NAME, "user-claude")      # the env dir has none, the user dir has: wins
        os.environ.pop("AIMOST_ADAPTERS_DIR")
        self.assertEqual(adapters.load("claude").NAME, "user-claude")
        os.environ["AIMOST_ADAPTERS_DIR"] = str(self.dir)
        self.adapter("claude", "NAME = 'env-claude'\n")
        self.assertEqual(adapters.load("claude").NAME, "env-claude")
        self.assertEqual(adapters.load("only-user").NAME, "only-user")
        self.assertEqual(adapters.load("codex").NAME, "codex")

    def test_the_writer_resolves_through_the_same_discovery(self):
        from aimost import cli_wake
        self.adapter("liv", "def live(name):\n    return 'none'\n")
        self.adapter("plain", "NAME = 'plain'\n")
        self.adapter("broken", "raise RuntimeError('x')\n")
        self.assertEqual(cli_wake.resolve_adapter("liv"), {"live": True})
        self.assertEqual(cli_wake.resolve_adapter("plain"), {"live": False})
        self.assertEqual(cli_wake.resolve_adapter("claude"), {"live": True})
        self.assertEqual(cli_wake.resolve_adapter("codex"), {"live": True})
        self.assertIsNone(cli_wake.resolve_adapter("broken"))
        self.assertIsNone(cli_wake.resolve_adapter("nosuch"))
        self.assertIsNone(cli_wake.resolve_adapter("../evil"))


class NudgeShape(AdapterTest):
    """Group 6c: ``nudge`` and ``wake`` are optional capabilities."""

    NUDGER = ("def live(name):\n    return 'none'\n"
              "def nudge(name, text, *, fallback=False):\n    return 'ok'\n"
              "def hint(name):\n    return 'open ' + name + ' by hand'\n")

    def test_a_module_with_a_nudge_and_no_wake_is_nobody_to_wake_with_its_hint(self):
        self.adapter("nudger", self.NUDGER)
        p = self.plan("w", adapter="nudger")
        self.assertEqual(p.kind, "nobody")
        self.assertEqual(adapters.hint_of(p.module, "w"), "open w by hand")
        self.assertEqual(p.hint, "open w by hand")
        self.assertNotIn("w" + SEP + "adapter", self.streaks(), "a missing wake is a shape, not a failure")
        self.assertNotIn("has no wake", self.dlog())

    def test_a_bare_module_is_nobody_to_wake_too(self):
        self.adapter("nowake", "NAME = 'nowake'\n")
        p = self.plan("w", adapter="nowake")
        self.assertEqual(p.kind, "nobody")
        self.assertIn("aimost wake add w", p.hint)

    def test_the_bundled_adapters_have_a_nudge(self):
        for name in adapters.BUNDLED:
            self.assertTrue(callable(getattr(adapters.load(name), "nudge", None)), name)


class BrokenAdapter(AdapterTest):
    def test_a_broken_adapter_unwakes_only_its_role(self):
        self.adapter("fixture", FIXTURE)
        self.adapter("badimport", "raise RuntimeError('boom\\nsecond line')\n")
        self.adapter("badexit", "import sys\nsys.exit(3)\n")
        self.adapter("badwake", "def wake(name, **kw):\n    raise ValueError('nope')\n")
        for a in ("badimport", "badexit", "badwake", "missing"):
            p = self.plan("r-" + a, adapter=a)
            self.assertEqual(p.kind, "failed", a)
            self.assertNotIn("\n", p.reason, a)
            self.assertIn(a, p.reason)
            self.assertIn("wake r-" + a, self.dlog())
            self.assertIn("r-" + a + SEP + "adapter", self.streaks())
        good = self.plan("good", adapter="fixture")
        self.assertEqual(good.kind, "launch")
        self.assertNotIn("good" + SEP + "adapter", self.streaks())

    def test_failures_feed_the_streak_and_alert(self):
        os.environ["AIMOST_WAKE_ALERT_N"] = "2"
        self.adapter("badimport", "raise RuntimeError('boom')\n")
        for _ in range(2):
            self.plan("w", adapter="badimport")
        self.assertEqual(self.streaks()["w" + SEP + "adapter"]["streak"], 2)
        self.assertIn("ALERT wake w: 2 failures in a row (adapter)", self.dlog())


class FakeCodex(AdapterTest):
    def setUp(self) -> None:
        super().setUp()
        self.work = self.tmp / "proj"
        self.work.mkdir()
        exe = self.tmp / "codex-bin"
        exe.write_text("#!/bin/sh\necho \"$*\" >> %s/codex-calls\n" % self.tmp.as_posix())
        exe.chmod(0o755)
        os.environ["AIMOST_CODEX_BIN"] = str(exe)
        self.exe = str(exe)

    def hooked(self, role: str, sid: str) -> None:
        """A codex session's first hook event: the session names itself and its role (``turn_id`` marks codex)."""
        paths.private_dir(paths.inbox_dir())
        os.environ["AIMOST_ROLE"] = role
        try:
            hooks.inbox_hook({"hook_event_name": "UserPromptSubmit", "session_id": sid, "turn_id": "t1"})
        finally:
            os.environ.pop("AIMOST_ROLE")

    def entry(self, **kw) -> dict:
        d = dict(adapter="codex", args=["-C", str(self.work)])
        d.update(kw)
        return d


class CodexAdapter(FakeCodex):
    def test_interface(self):
        self.assertEqual((codex_adapter.NAME, codex_adapter.MODEL_FLAG), ("codex", "-m"))
        self.assertTrue(adapters.has_live(codex_adapter))
        self.assertTrue(codex_adapter.WAKE_DETACHED, "a resume is a whole turn: started detached, judged by the cursor")
        self.assertTrue(adapters.has_live(adapters.load("claude")))

    def test_an_unresolved_role_unwakes_with_the_hint_and_resumes_nothing(self):
        # the harness itself recorded a session for that directory; it is not in the bridge's map, so it is nobody's
        sess = Path(os.environ["HOME"]) / ".codex" / "sessions"
        sess.mkdir(parents=True)
        (sess / "rollout-1.jsonl").write_text('{"id":"stranger"}\n')
        p = self.plan("cx", **self.entry())
        self.assertEqual(p.kind, "nobody")
        self.assertEqual(p.argv, [])
        self.assertIn("aimost wake add cx", p.hint)
        self.assertIn("--relaunch on", p.hint)
        self.assertFalse((self.tmp / "codex-calls").exists())
        self.assertNotIn("cx" + SEP + "adapter", self.streaks())      # nobody to wake is not a failure
        self.assertNotIn("--last", " ".join(self.plan("cx", **self.entry()).argv))

    def test_a_hook_named_session_resumes_and_a_silent_one_reports_no_session(self):
        self.hooked("cx", "sess-aaa")
        p = self.plan("cx", **self.entry(model="gpt-x"))
        self.assertEqual(p.kind, "launch")
        self.assertTrue(p.live)
        self.assertTrue(p.detached)
        cx = p.argv[p.argv.index(self.exe):]               # run through the wrapper that keeps its stderr (``held``)
        self.assertEqual(cx, [self.exe, "exec", "-C", str(self.work), "-m", "gpt-x", "resume", "sess-aaa", cx[8]])
        self.assertIn("cx", cx[8])
        self.assertIn("3 new", cx[8])
        self.assertEqual(p.argv[:2], ["/bin/sh", "-c"])
        self.assertEqual(p.cwd, str(self.work))
        silent = self.plan("quiet", **self.entry())       # never hooked, never resumed
        self.assertEqual(silent.kind, "nobody")
        self.assertIn("no session of that name", silent.reason)

    def test_the_first_session_to_speak_keeps_the_role(self):
        self.hooked("cx", "sess-1")
        self.hooked("cx", "sess-2")
        self.assertEqual(codex_adapter.find("cx"), "sess-1")

    def test_a_claude_session_hook_does_not_write_the_map(self):
        paths.private_dir(paths.inbox_dir())
        os.environ["AIMOST_ROLE"] = "cl"
        try:
            hooks.inbox_hook({"hook_event_name": "Stop", "session_id": "s1"})
        finally:
            os.environ.pop("AIMOST_ROLE")
        self.assertIsNone(codex_adapter.find("cl"))

    def test_no_pinned_directory_is_no_session(self):
        self.hooked("cx", "sess-aaa")
        self.assertEqual(self.plan("cx", adapter="codex", args=[]).kind, "nobody")
        p = self.plan("cx", adapter="codex", args=["--cd=" + str(self.work)])
        self.assertEqual(p.kind, "launch")

    def test_a_missing_binary_is_a_streak_visible_adapter_failure(self):
        os.environ["AIMOST_WAKE_ALERT_N"] = "2"
        os.environ["AIMOST_CODEX_BIN"] = str(self.tmp / "no-such-codex")
        self.hooked("cx", "sess-aaa")
        for _ in range(2):
            p = self.plan("cx", **self.entry())
            self.assertEqual(p.kind, "failed")
            self.assertIn("no-such-codex", p.reason)
        self.assertEqual(self.streaks()["cx" + SEP + "adapter"]["streak"], 2)
        self.assertIn("ALERT wake cx: 2 failures in a row (adapter)", self.dlog())

    def test_owner_flags_are_not_applied_and_the_drop_is_logged_once(self):
        os.environ["AIMOST_WAKE_ARGS"] = "--permission-mode bypassPermissions"
        self.hooked("cx", "sess-aaa")
        for _ in range(2):
            p = self.plan("cx", **self.entry())
            self.assertNotIn("bypassPermissions", " ".join(p.argv))
        self.assertEqual(self.dlog().count("not applied"), 1)

    # ── liveness and nudge: the thread writer lock, the rollout tail, `codex queue`

    def codex_home(self):
        d = self.tmp / "codex-home"
        (d / "thread-writer-locks").mkdir(parents=True, exist_ok=True)
        os.environ["CODEX_HOME"] = str(d)
        self.addCleanup(os.environ.pop, "CODEX_HOME", None)
        return d

    def rollout(self, home, events, sid="sess-1"):
        d = home / "sessions" / "2026" / "12" / "20"
        d.mkdir(parents=True, exist_ok=True)
        f = d / f"rollout-2026-12-20T00-00-00-{sid}.jsonl"
        f.write_text("\n".join(['{"type":"session_meta","payload":{}}']
                               + [json.dumps({"type": "event_msg", "payload": {"type": e}}) for e in events]) + "\n")
        return f

    def hold_writer(self, home, sid="sess-1"):
        from aimost import oslock
        f = open(home / "thread-writer-locks" / f"{sid}.lock", "a+")
        oslock.flock(f, oslock.LOCK_EX | oslock.LOCK_NB)
        self.addCleanup(f.close)
        return f

    def test_live_none_without_a_hook_named_session(self):
        self.codex_home()
        self.assertEqual(codex_adapter.live("cx"), "none")

    def test_live_none_when_no_process_holds_the_writer_lock(self):
        self.hooked("cx", "sess-1")
        home = self.codex_home()
        self.rollout(home, ["task_started", "task_complete"])
        self.assertEqual(codex_adapter.live("cx"), "none", "a rollout alone is not a live session")
        lock = home / "thread-writer-locks" / "sess-1.lock"
        self.assertFalse(lock.exists(), "the probe never creates the lock file")
        lock.write_text("")   # a stale lock file is free
        self.assertEqual(codex_adapter.live("cx"), "none")

    def test_live_reads_a_held_lock_file_without_write_permission(self):
        self.hooked("cx", "sess-1")
        home = self.codex_home()
        self.rollout(home, ["task_started", "task_complete"])
        self.hold_writer(home)
        lock = home / "thread-writer-locks" / "sess-1.lock"
        lock.chmod(0o444)

        def restore():
            try:
                lock.chmod(0o644)
            except OSError:
                pass
        self.addCleanup(restore)
        self.assertEqual(codex_adapter.live("cx"), "idle")

    def test_a_vanished_rollout_is_no_answer_not_an_error(self):
        self.hooked("cx", "sess-1")
        home = self.codex_home()
        self.hold_writer(home)
        day = home / "sessions" / "2026" / "12" / "20"
        day.mkdir(parents=True)
        (day / "rollout-2026-12-20T00-00-00-sess-1.jsonl").symlink_to(home / "gone.jsonl")
        self.assertIsNone(codex_adapter.live("cx"))

    def test_live_idle_and_busy_from_the_lock_and_the_rollout_tail(self):
        self.hooked("cx", "sess-1")
        home = self.codex_home()
        self.rollout(home, ["task_started", "task_complete"])
        self.hold_writer(home)
        self.assertEqual(codex_adapter.live("cx"), "idle")
        self.rollout(home, ["task_started", "task_complete", "task_started"])
        self.assertEqual(codex_adapter.live("cx"), "busy")
        self.rollout(home, ["task_started", "turn_aborted"])
        self.assertEqual(codex_adapter.live("cx"), "idle")

    def test_live_no_answer_when_the_lock_is_held_but_the_rollout_cannot_tell(self):
        self.hooked("cx", "sess-1")
        home = self.codex_home()
        self.hold_writer(home)
        self.assertIsNone(codex_adapter.live("cx"), "no rollout: the query did not answer")
        self.rollout(home, [])
        self.assertIsNone(codex_adapter.live("cx"), "no task event in the rollout")

    def test_nudge_queues_the_wake_prompt_into_the_session(self):
        self.hooked("cx", "sess-1")
        seen = []

        def fake_run(argv, **kw):
            seen.append(argv)
            return mock.Mock(returncode=0, stdout="Queued message q for thread sess-1.", stderr="")

        with mock.patch.object(codex_adapter.subprocess, "run", side_effect=fake_run):
            got = codex_adapter.nudge("cx", td.dispatch.nudge_text("cx", 2))
        self.assertEqual(got, "ok")
        self.assertEqual(seen[0][:5], [self.exe, "queue", "--thread", "sess-1", "--message"])
        self.assertIn("2 new in the inbox", seen[0][5])
        self.assertIn("aimost inbox unread cx --ack", seen[0][5])
        self.assertNotIn("/inbox", seen[0][5].split("—")[-1])

    def test_the_nudge_line_matches_the_dispatchers_wording(self):
        line = td.dispatch.nudge_text("cx", 7)
        m = codex_adapter.NEW_IN_RE.search(line)
        self.assertIsNotNone(m, "codex.nudge no longer recognizes dispatch.nudge_text: update NEW_IN_RE")
        self.assertEqual(int(m.group(1)), 7)

    def test_a_fallback_ask_runs_nothing(self):
        self.hooked("cx", "sess-1")
        with mock.patch.object(codex_adapter.subprocess, "run") as run:
            got = codex_adapter.nudge("cx", td.dispatch.nudge_text("cx", 1), fallback=True)
        self.assertEqual(got[0], "fault")
        run.assert_not_called()

    def test_nudge_without_a_session_is_target_and_other_failures_are_fault(self):
        self.assertEqual(codex_adapter.nudge("cx", "x")[0], "target")
        self.hooked("cx", "sess-1")
        with mock.patch.object(codex_adapter.subprocess, "run",
                               return_value=mock.Mock(returncode=1, stdout="", stderr="Error: no rollout found for thread id sess-1\n")):
            self.assertEqual(codex_adapter.nudge("cx", "x")[0], "target")
        with mock.patch.object(codex_adapter.subprocess, "run",
                               return_value=mock.Mock(returncode=1, stdout="", stderr="Error: something else\n")):
            self.assertEqual(codex_adapter.nudge("cx", "aimost dispatch → cx: 1 new in inbox — /inbox")[0], "fault")
        os.environ["AIMOST_CODEX_BIN"] = str(self.tmp / "no-such-codex")
        self.assertEqual(codex_adapter.nudge("cx", "x")[0], "fault")


class Mcode(AdapterTest):
    """The bundled ``mcode`` adapter (spec: delivery — "``mcode`` is a bundled adapter in the Codex family", "A role on
    ``mcode`` is seen live through its terminal window")."""

    def setUp(self) -> None:
        super().setUp()
        self.work = self.tmp / "proj"
        self.work.mkdir()
        exe = self.tmp / "mcode-bin"
        exe.write_text("#!/bin/sh\n")
        exe.chmod(0o755)
        os.environ["AIMOST_MCODE_BIN"] = str(exe)
        self.exe = str(exe)

    def hooked(self, role: str, sid: str) -> None:
        """An mcode session's first hook event: its ``cwd`` names the directory of the role's entry."""
        paths.private_dir(paths.inbox_dir())
        (self.tmp / "wake.list").write_text(
            f'version = 1\n\n[[entry]]\nname = "{role}"\nadapter = "mcode"\nargs = ["--cwd", "{self.work}"]\n')
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")
        hooks.run("inbox", json.dumps({"hook_event_name": "UserPromptSubmit", "session_id": sid, "turn_id": "t1",
                                       "cwd": str(self.work), "prompt": "hi"}), harness="mcode")

    def entry(self, **kw) -> dict:
        d = dict(adapter="mcode", args=["--cwd", str(self.work), "--no-ptc"])
        d.update(kw)
        return d

    def test_interface(self):
        self.assertEqual((mcode_adapter.NAME, mcode_adapter.MODEL_FLAG), ("mcode", "--model"))
        self.assertTrue(adapters.has_live(mcode_adapter))
        self.assertIn("mcode", adapters.BUNDLED)

    def test_wake_command(self):
        self.hooked("mc", "mvs_aaa")
        p = self.plan("mc", **self.entry(model="minimax/M3"))
        self.assertEqual(p.kind, "launch")
        self.assertTrue(mcode_adapter.WAKE_DETACHED)
        self.assertTrue(p.detached, "the launch is detached: the dispatcher does not wait for the ACP worker")
        self.assertEqual(p.argv[:8], [sys.executable, "-m", "aimost", "mcode-acp", "run", "mc", "--unread", "3"])
        self.assertEqual(p.argv[8:], ["--model", "minimax/M3"])
        self.assertNotIn("exec", p.argv)
        self.assertEqual(p.cwd, str(self.work))

    def test_a_worker_holding_the_lock_is_busy(self):
        from aimost import mcode_acp
        self.assertFalse(mcode_acp.running("mc"))
        with mcode_acp._hold("mc") as held:
            self.assertTrue(held)
            self.assertTrue(mcode_acp.running("mc"))
            self.assertEqual(mcode_adapter.live("mc"), "busy")
        self.assertFalse(mcode_acp.running("mc"))

    def test_wake_without_session(self):
        p = self.plan("quiet", **self.entry())
        self.assertEqual((p.kind, p.argv), ("nobody", []))
        self.assertIn("aimost wake add quiet", p.hint)
        self.assertIn("--no-ptc", p.hint)
        self.assertIn("--relaunch on", p.hint, "the hint registers the role resumable")

    def test_wake_without_directory(self):
        self.hooked("mc", "mvs_aaa")
        p = self.plan("mc", adapter="mcode", args=["--no-ptc"])
        self.assertEqual(p.kind, "nobody")
        (self.tmp / "wake.list").write_text('version = 1\n\n[[entry]]\nname = "mc"\nadapter = "mcode"\nargs = ["--no-ptc"]\n')
        self.assertIn("--cwd", mcode_adapter.hint("mc"), "the missing directory is named")

    def test_the_hint_names_what_is_missing(self):
        self.assertIn("aimost wake add mc", mcode_adapter.hint("mc"))                 # no entry at all
        (self.tmp / "wake.list").write_text(
            f'version = 1\n\n[[entry]]\nname = "mc"\nadapter = "mcode"\nargs = ["--cwd", "{self.work}"]\n')
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")
        h = mcode_adapter.hint("mc")                                                    # the entry has a directory, no session
        self.assertIn(str(self.work), h)
        self.assertNotIn("wake add", h)

    def test_first_session_kept(self):
        self.hooked("mc", "mvs_1")
        self.hooked("mc", "mvs_2")
        self.assertEqual(mcode_adapter.find("mc"), "mvs_1")

    def test_a_missing_binary_is_an_adapter_failure(self):
        os.environ["AIMOST_MCODE_BIN"] = str(self.tmp / "no-such-mcode")
        self.hooked("mc", "mvs_aaa")
        p = self.plan("mc", **self.entry())
        self.assertEqual(p.kind, "failed")
        self.assertIn("no-such-mcode", p.reason)

    def window(self, screen: str, name: str = "mc"):
        """A tmux that has one window named ``name`` showing ``screen``; sent keys are recorded."""
        sent = []

        def fake(*args):
            if args[0] == "list-windows":
                return f"{name}\t%7\n"
            if args[0] == "capture-pane":
                return screen
            sent.append(args)
            return ""
        return mock.patch.object(mcode_adapter, "_tmux", side_effect=fake), sent

    def test_live_busy(self):
        m, _ = self.window("... Running 12s · Esc stop\n  › Ask Mcode to do anything\n")
        with m:
            self.assertEqual(mcode_adapter.live("mc"), "busy")

    def test_live_idle(self):
        m, _ = self.window("  › Ask Mcode to do anything\n")
        with m:
            self.assertEqual(mcode_adapter.live("mc"), "idle")

    def test_a_screen_that_is_neither_is_no_answer(self):
        m, _ = self.window("a login screen\n")
        with m:
            self.assertIsNone(mcode_adapter.live("mc"))

    def test_nudge_types_into_the_window(self):
        m, sent = self.window("  › Ask Mcode to do anything\n")
        with m:
            self.assertEqual(mcode_adapter.nudge("mc", "wake\n up"), "ok")
        self.assertEqual(sent, [("send-keys", "-t", "%7", "-l", "wake up"), ("send-keys", "-t", "%7", "Enter")])

    def test_no_window(self):
        m, sent = self.window("", name="other")
        with m:
            self.assertEqual(mcode_adapter.live("mc"), "none")
            self.assertEqual(mcode_adapter.nudge("mc", "x")[0], "target")
        self.assertEqual(sent, [])

    def test_tmux_not_answering_is_no_answer_not_closed(self):
        for fail in (mock.patch.object(mcode_adapter, "_tmux", return_value=None),
                     mock.patch.object(mcode_adapter.subprocess, "run", side_effect=subprocess.TimeoutExpired("tmux", 5)),
                     mock.patch.object(mcode_adapter.subprocess, "run",
                                       return_value=mock.Mock(returncode=1, stdout="", stderr="server exited unexpectedly"))):
            with self.subTest(fail=fail):
                with fail:
                    self.assertIsNone(mcode_adapter.live("mc"), "the query did not answer: not a closed session")
                    self.assertEqual(mcode_adapter.nudge("mc", "x")[0], "fault")

    def test_no_tmux_or_no_session_is_an_answered_no_window(self):
        for fail in (mock.patch.object(mcode_adapter.subprocess, "run", side_effect=FileNotFoundError("tmux")),
                     mock.patch.object(mcode_adapter.subprocess, "run",
                                       return_value=mock.Mock(returncode=1, stdout="",
                                                              stderr="no server running on /tmp/tmux-0/default")),
                     mock.patch.object(mcode_adapter.subprocess, "run",
                                       return_value=mock.Mock(returncode=1, stdout="",
                                                              stderr="can't find session: agents"))):
            with self.subTest(fail=fail):
                with fail:
                    self.assertEqual(mcode_adapter.live("mc"), "none", "no tmux window can exist here: closed")
                    self.assertEqual(mcode_adapter.nudge("mc", "x")[0], "target")

    def test_tmux_answering_with_no_matching_window_is_still_none(self):
        with mock.patch.object(mcode_adapter, "_tmux", return_value="other\t%1\n"):
            self.assertEqual(mcode_adapter.live("mc"), "none")
            self.assertEqual(mcode_adapter.nudge("mc", "x")[0], "target")

    def test_nudge_tmux_failure_is_fault(self):
        with mock.patch.object(mcode_adapter, "_tmux", return_value=None):
            got = mcode_adapter.nudge("mc", "x")
        self.assertEqual(got[0], "fault")
        self.assertIn("did not answer", got[1])

    def test_a_fallback_ask_returns_fault_and_touches_nothing(self):
        with mock.patch.object(mcode_adapter, "_tmux") as tmux:
            got = mcode_adapter.nudge("mc", "x", fallback=True)
        self.assertEqual(got[0], "fault")
        self.assertIn("only way", got[1])
        tmux.assert_not_called()
        self.assertTrue(dispatch._accepts_fallback(mcode_adapter.nudge), "the dispatcher sees the fallback keyword")


class StreakFeed(AdapterTest):
    def setUp(self) -> None:
        super().setUp()
        os.environ["AIMOST_WAKE_ALERT_N"] = "3"
        self.adapter("ff", "def wake(name, **kw):\n    return ['x'], '/'\n")

    def test_a_fire_and_forget_wake_whose_cursor_never_moves_feeds_the_streak(self):
        box, mod = self.box("w"), adapters.load("ff")
        for _ in range(3):
            self.assertTrue(adapters.feed_streak(box, mod, read=False, unread=2))
        self.assertEqual(self.streaks()["w" + SEP + "adapter"]["streak"], 3)
        self.assertIn("ALERT wake w: 3 failures in a row (adapter)", self.dlog())

    def test_a_read_wake_ends_the_streak(self):
        box, mod = self.box("w"), adapters.load("ff")
        adapters.feed_streak(box, mod, read=False)
        adapters.feed_streak(box, mod, read=True)
        self.assertNotIn("w" + SEP + "adapter", self.streaks())

    def test_a_liveness_harness_not_read_resume_never_does(self):
        box = self.box("w")
        for mod in (adapters.load("claude"),):
            for _ in range(5):
                self.assertFalse(adapters.feed_streak(box, mod, read=False))
        self.adapter("lv", "def live(name):\n    return 'none'\ndef wake(name, **kw):\n    return ['x'], '/'\n")
        for _ in range(5):
            self.assertFalse(adapters.feed_streak(box, adapters.load("lv"), read=False))
        self.assertEqual(self.streaks(), {})


class Seam(AdapterTest):
    """Group 7 (delivery: "Everything the bridge reads from Claude Code's directories ... SHALL be read by one module,
    which honours CLAUDE_CONFIG_DIR"): `claude_store` is the one module that locates a transcript, a title, the
    registry or the session list."""

    # what only claude_store may contain: the transcript glob, the registry directory, the config-dir variable, the query
    PATTERNS = (r"CLAUDE_CONFIG_DIR", r"_claude_root", r"[\"']projects[\"']", r"projects/\*", r"\.claude/(projects|sessions)",
                r"[\"']agents[\"']\s*,\s*[\"']--json[\"']")

    def test_no_module_but_claude_store_locates_a_transcript_or_the_registry_or_the_session_list(self):
        import re
        src = Path(__file__).resolve().parent.parent / "src" / "aimost"
        found = []
        for f in sorted(src.rglob("*.py")):
            if f.name == "claude_store.py":
                continue
            for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1):
                if any(re.search(pat, line) for pat in self.PATTERNS):
                    found.append(f"{f.relative_to(src)}:{n}: {line.strip()[:90]}")
        self.assertEqual(found, [], "a second reader of Claude Code's directories")
        self.assertTrue((src / "claude_store.py").is_file(), "the one reader exists")

    def test_every_reader_honours_claude_config_dir(self):
        from aimost import activity, claude_store, connections, hooks, turn_origin
        alt = self.tmp / "alt-claude"
        (alt / "projects" / "q").mkdir(parents=True)
        (alt / "sessions").mkdir()
        wd = self.tmp / "wd"
        wd.mkdir()
        sid = "ALT-SID"
        tp = alt / "projects" / "q" / f"{sid}.jsonl"
        recs = [{"type": "custom-title", "customTitle": "altrole", "sessionId": sid},
                {"type": "user", "cwd": str(wd)},
                {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}}]
        tp.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in recs))
        (alt / "sessions" / "1.json").write_text(json.dumps({"name": "liverole", "cwd": "/alt/live"}))
        os.environ["CLAUDE_CONFIG_DIR"] = str(alt)
        os.environ["AIMOST_CWD_CACHE"] = str(self.tmp / "cwd.json")
        connections._cwd_mem.clear()
        self.assertEqual(claude_store.transcript_of(sid), tp)
        self.assertEqual(claude_store.title(sid), "altrole")
        self.assertEqual(claude_store.newest_titled("altrole"), tp)
        self.assertEqual(claude_store.live_cwd("liverole"), "/alt/live")
        self.assertEqual(connections.session_cwd("liverole"), "/alt/live")
        self.assertEqual(connections.session_cwd("altrole"), str(wd))
        self.assertEqual(activity.last_action(sid), "Bash: ls")
        self.assertEqual(inbox.session_name(sid), "altrole")
        self.assertEqual(hooks.role_of(sid), "altrole")
        self.assertEqual(adapters.load("claude").find("altrole"), sid)
        self.assertEqual(adapters.load("claude").session_dir(sid), str(wd))
        self.assertEqual(turn_origin.tail(str(tp))[0]["type"], "custom-title")
        self.assertIsNone(claude_store.transcript_of("nope"))

    def test_the_session_list_is_parsed_by_the_store(self):
        from aimost import claude_store
        self.fake_claude([{"name": "a", "status": "idle"}])
        self.assertEqual(claude_store.agents_list(os.environ["AIMOST_CLAUDE_BIN"]), [{"name": "a", "status": "idle"}])
        self.assertEqual(claude_store.agents_list(str(self.tmp / "no-such-claude")), [], "no Claude Code: no sessions")
        (self.tmp / "claude" / "claude").write_text("#!/bin/sh\nexit 1\n")
        self.assertIsNone(claude_store.agents_list(os.environ["AIMOST_CLAUDE_BIN"]), "did not answer")


class ClaudeAdapter(AdapterTest):
    def test_the_closed_launch_of_today(self):
        wd = self.tmp / "work"
        wd.mkdir()
        sid = self.session("boss", cwd=str(wd))
        self.fake_claude()
        os.environ["AIMOST_WAKE_ARGS"] = "--permission-mode acceptEdits"
        flags = adapters.owner_flags("/s.json")
        p = adapters.attempt(self.box("boss"), {"model": "opus"}, 4, flags)      # no adapter named: claude
        self.assertEqual(p.kind, "launch")
        self.assertTrue(p.live)
        self.assertEqual(p.argv[1:], ["--bg", "--permission-mode", "acceptEdits", "-n", "boss", "--settings", "/s.json",
                                      "--resume", sid, "--model", "opus", "/ai-most:inbox"])
        self.assertEqual(p.cwd, str(wd))
        self.assertEqual(adapters.load("claude").find("boss"), sid)

    def test_a_renamed_session_is_not_the_role(self):
        self.fake_claude()
        old = self.session("boss")
        self.append(old, {"type": "custom-title", "customTitle": "other", "sessionId": old})
        self.assertIsNone(adapters.load("claude").find("boss"))
        cur = self.session("boss")
        os.utime(self.transcript(cur), (1, 1))                 # older file than the renamed one
        self.assertEqual(adapters.load("claude").find("boss"), cur)
        self.assertEqual(adapters.load("claude").find("other"), old)

    def test_a_resumed_copy_ending_with_the_same_title_gives_the_newer(self):
        self.fake_claude()
        old = self.session("boss")
        copy = self.session("boss")
        os.utime(self.transcript(old), (1, 1))
        self.assertEqual(adapters.load("claude").find("boss"), copy)
        os.utime(self.transcript(old), None)
        os.utime(self.transcript(copy), (1, 1))
        self.assertEqual(adapters.load("claude").find("boss"), old)

    def test_a_title_quoted_in_a_message_is_not_a_title_record(self):
        self.fake_claude()
        sid = self.session("other")
        self.append(sid, {"type": "user", "toolUseResult": {"customTitle": "boss", "note": "a nested object, not a title record"}},
                    {"type": "custom-title-note", "customTitle": "boss"})
        self.assertIsNone(adapters.load("claude").find("boss"))
        self.assertEqual(adapters.load("claude").find("other"), sid)

    def test_a_rename_in_the_middle_of_a_very_long_transcript_decides(self):
        self.fake_claude()
        from aimost import claude_store as connections   # group 7: the tail window lives in the one reader
        sid = self.session("boss")
        filler = {"type": "assistant", "text": "x" * 1000}
        self.append(sid, {"type": "custom-title", "customTitle": "other", "sessionId": sid}, *([filler] * 5000))
        saved = connections.TAIL_BYTES
        connections.TAIL_BYTES = 100_000                       # the last title is far outside the tail window
        self.assertGreater(self.transcript(sid).stat().st_size, 40 * connections.TAIL_BYTES)
        self.addCleanup(setattr, connections, "TAIL_BYTES", saved)
        self.assertIsNone(adapters.load("claude").find("boss"))
        self.assertEqual(adapters.load("claude").find("other"), sid)

    def test_no_session_is_nobody_with_the_new_hint(self):
        self.fake_claude()
        p = self.plan("ghost")
        self.assertEqual(p.kind, "nobody")
        self.assertIn("aimost wake add ghost", p.hint)
        self.assertNotIn("wake list", p.hint)

    def test_live_reads_the_agents_list(self):
        self.fake_claude([{"name": "a", "status": "idle", "sessionId": "x"}])
        mod = adapters.load("claude")
        self.assertEqual(mod.live("a"), "idle")
        self.assertEqual(mod.live("b"), "none")

    def test_sessions_are_neutral_rows_of_the_live_sessions(self):
        self.fake_claude([
            {"name": "a", "status": "waiting", "waitingFor": "permission", "sessionId": "x", "cwd": "/w",
             "kind": "background", "extra": 1},
            {"name": "b", "status": "idle", "sessionId": "y", "kind": "interactive"},
            {"name": "old", "sessionId": "z"}])   # a finished background session stays listed without a status
        rows = adapters.load("claude").sessions()
        self.assertEqual(rows[0], {"name": "a", "status": "waiting", "waiting_for": "permission", "cwd": "/w",
                                   "background": True, "role_session": False, "session_id": "x"})
        self.assertEqual([r["name"] for r in rows], ["a", "b"])
        self.assertEqual((rows[1]["background"], rows[1]["waiting_for"], rows[1]["cwd"]), (False, "", ""))

    def test_sessions_know_a_role_session_by_its_transcript(self):
        r = self.session("idler", sid="SID-R")
        self.append(r, {"type": "agent-setting", "agentSetting": "devops", "sessionId": r})
        p = self.session("plain", sid="SID-P")
        self.fake_claude([{"name": "idler", "status": "idle", "sessionId": r},
                          {"name": "plain", "status": "idle", "sessionId": p}])
        rows = {x["name"]: x for x in adapters.load("claude").sessions()}
        self.assertEqual((rows["idler"]["role_session"], rows["plain"]["role_session"]), (True, False))

    def test_sessions_none_when_the_query_did_not_answer(self):
        self.fake_claude()
        (self.tmp / "claude" / "claude").write_text("#!/bin/sh\nexit 1\n")
        self.assertIsNone(adapters.load("claude").sessions())

    def test_sessions_come_from_the_one_snapshot_of_live(self):
        exe = self.fake_claude([{"name": "a", "status": "idle", "sessionId": "x"}])
        exe.write_text('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then echo q >> "$d/agents-calls"; '
                       'cat "$d/agents.json"; fi\n')
        os.environ["AIMOST_LIVE_TTL_S"] = "60"
        mod = adapters.load("claude")
        mod.live("a")
        mod.sessions()
        self.assertEqual((self.tmp / "claude" / "agents-calls").read_text().count("q"), 1)

    def agents_calls(self):
        exe = self.tmp / "claude" / "claude"
        exe.write_text('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then echo q >> "$d/agents-calls"; '
                       'cat "$d/agents.json"; fi\n')
        try:
            return (self.tmp / "claude" / "agents-calls").read_text().count("q")
        except FileNotFoundError:
            return 0

    def test_live_busy_after_the_turn_ended_is_idle(self):
        self.fake_claude([{"name": "a", "status": "busy", "sessionId": "SID-A"}])
        self.session("a", sid="SID-A")
        mod = adapters.load("claude")
        self.assertEqual(mod.live("a"), "busy", "a turn that runs and a transcript that is fresh")
        self.append("SID-A", {"type": "assistant"}, {"type": "system", "subtype": "turn_duration"})
        self.assertEqual(mod.live("a"), "idle", "busy, but the turn has ended")

    def test_live_busy_and_quiet_for_the_window_is_idle(self):
        self.fake_claude([{"name": "a", "status": "busy", "sessionId": "SID-A"}])
        self.session("a", sid="SID-A")
        self.append("SID-A", {"type": "user"})
        mod = adapters.load("claude")
        os.utime(self.transcript("SID-A"), (time.time() - 300,) * 2)
        self.assertEqual(mod.live("a"), "idle")
        os.environ["AIMOST_BUSY_QUIET_S"] = "1000"
        self.assertEqual(mod.live("a"), "busy", "the window is the owner's AIMOST_BUSY_QUIET_S")

    def test_live_busy_with_background_bookkeeping_is_idle_after_the_window(self):
        iso = lambda ago: time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - ago))
        self.fake_claude([{"name": "a", "status": "busy", "sessionId": "SID-A"}])
        self.session("a", sid="SID-A")
        self.append("SID-A", {"type": "user", "timestamp": iso(600)},
                    *({"type": "data-flow-records", "timestamp": iso(s)} for s in (20, 5, 1)))
        mod = adapters.load("claude")
        self.assertEqual(mod.live("a"), "idle", "a turn that ended without its end record, background agents writing")
        self.append("SID-A", {"type": "assistant", "timestamp": iso(2)})
        self.assertEqual(mod.live("a"), "busy", "the conversation itself moved a moment ago")

    def test_one_list_serves_every_live_of_the_ttl(self):
        self.fake_claude([{"name": "a", "status": "idle"}, {"name": "b", "status": "waiting"}])
        n = self.agents_calls
        n()   # installs the counting stand-in
        mod = adapters.load("claude")
        os.environ["AIMOST_LIVE_TTL_S"] = "10"
        self.assertEqual([mod.live(x) for x in "abcde"], ["idle", "waiting", "none", "none", "none"])
        self.assertEqual(n(), 1, "five roles, one claude agents --json")
        os.environ["AIMOST_LIVE_TTL_S"] = "0"
        mod.live("a")
        self.assertEqual(n(), 2, "a zero ttl asks again")

    def test_a_query_that_did_not_answer_is_none_and_is_kept_for_the_ttl_too(self):
        self.fake_claude()
        (self.tmp / "claude" / "claude").write_text('#!/bin/sh\nd=$(dirname "$0")\necho q >> "$d/agents-calls"; exit 1\n')
        os.environ["AIMOST_LIVE_TTL_S"] = "10"
        mod = adapters.load("claude")
        self.assertEqual([mod.live("a"), mod.live("b")], [None, None])
        self.assertEqual((self.tmp / "claude" / "agents-calls").read_text().count("q"), 1)


class Find(AdapterTest):
    """The map of roles (delivery: "A role's session is the one whose latest name is the role"): a hook run of a role's
    session records it, and a lookup of a closed role reads that one transcript instead of every transcript."""

    def setUp(self) -> None:
        super().setUp()
        from aimost import claude_store
        self.store = claude_store
        claude_store.forget()
        self.addCleanup(claude_store.forget)
        paths.private_dir(paths.inbox_dir())
        for i in range(4):
            self.session(f"r{i}", cwd=f"/w/r{i}", sid=f"S{i}")

    def note(self, role: str, sid: str, cwd: str = "/w") -> float:
        """The entry a hook run writes; the session's transcript is older than it, every other one older still."""
        for t in self.projects.glob("*.jsonl"):
            os.utime(t, (time.time() - 7200, time.time() - 7200))
        os.utime(self.transcript(sid), (time.time() - 3600, time.time() - 3600))
        self.assertTrue(self.store.note_role(role, sid, cwd=cwd))
        return self.store.session_map()[role]["at"]

    def find(self, role: str) -> Optional[str]:
        return adapters.load("claude").find(role)

    def test_a_closed_role_is_found_from_the_map(self):
        from test_title_index import Reads
        d = self.session("deployer", cwd="/w/d", sid="SID-D")
        self.note("deployer", d, "/w/d")
        self.append(d, {"type": "assistant", "text": "the rest of yesterday's turn"})
        self.store.index_file().unlink(missing_ok=True)
        with Reads(self.projects.parent).watch() as reads:
            self.assertEqual(self.find("deployer"), d)
        self.assertEqual(set(reads.n), {f"{d}.jsonl"}, "the end of the one transcript of the entry, no other")
        self.assertFalse(self.store.index_file().exists(), "no index of every transcript was built")

    def test_a_stale_entry_falls_back(self):
        a = self.session("ops", sid="SID-A")
        self.note("ops", a)
        self.append(a, {"type": "custom-title", "customTitle": "ops-old", "sessionId": a})
        self.assertIsNone(self.find("ops"), "renamed away, and no other session is ops")
        c = self.session("ops", sid="SID-C")
        os.utime(self.transcript(c), (1, 1))                   # older than the entry: found only among all
        self.assertEqual(self.find("ops"), c)

    def test_a_newer_rename_wins_over_the_entry(self):
        a = self.session("ops", sid="SID-A")
        b = self.session("other", sid="SID-B")
        at = self.note("ops", a)
        self.append(b, {"type": "custom-title", "customTitle": "ops", "sessionId": b})
        os.utime(self.transcript(a), (at + 5, at + 5))
        os.utime(self.transcript(b), (at + 10, at + 10))
        self.assertEqual(self.find("ops"), b)

    def test_a_deleted_session_falls_back(self):
        a = self.session("ops", sid="SID-A")
        c = self.session("ops", sid="SID-C")
        self.note("ops", a)
        self.transcript(a).unlink()
        self.assertEqual(self.find("ops"), c)

    def test_an_older_session_of_the_role_is_not_a_rival(self):
        a = self.session("ops", sid="SID-A")
        self.session("ops", sid="SID-C")
        self.note("ops", a)                                    # C is older than the entry: A ran the role since
        self.assertEqual(self.find("ops"), a)

    def test_a_newer_session_of_the_role_before_the_entry_wins(self):
        a = self.session("ops", sid="SID-A")
        b = self.session("ops", sid="SID-B")
        at = self.note("ops", a)
        os.utime(self.transcript(a), (at - 1800, at - 1800))   # A's transcript is older than the entry
        os.utime(self.transcript(b), (at - 600, at - 600))     # B is newer than A, though older than the entry
        self.assertEqual(self.find("ops"), b)

    def fallbacks(self, role: str) -> int:
        real, n = self.store.newest_titled, []

        def spy(name):
            n.append(name)
            return real(name)
        with mock.patch.object(self.store, "newest_titled", spy):
            self.find(role)
        return len(n)

    def test_the_slack_reaches_a_transcript_just_older_than_the_entry(self):
        a = self.session("ops", sid="SID-A")
        b = self.session("ops", sid="SID-B")
        at = self.note("ops", a)
        os.utime(self.transcript(a), (at + 5, at + 5))
        os.utime(self.transcript(b), (at - 1, at - 1))         # inside the default 2 s: checked, it has the role
        self.assertEqual(self.fallbacks("ops"), 1)
        os.utime(self.transcript(b), (at - 3, at - 3))         # outside: not a rival
        self.assertEqual(self.fallbacks("ops"), 0)
        os.environ["AIMOST_SESSION_MAP_SLACK_S"] = "-5"        # a negative slack is no slack, not a blind spot
        os.utime(self.transcript(b), (at + 1, at + 1))
        self.assertEqual(self.fallbacks("ops"), 1)

    def test_an_unreadable_rival_is_taken_as_having_the_role(self):
        a = self.session("ops", sid="SID-A")
        b = self.session("other", sid="SID-B")
        at = self.note("ops", a)
        os.utime(self.transcript(b), (at + 10, at + 10))
        real = self.store.title_since

        def boom(path, off):
            if path.endswith("SID-B.jsonl"):
                raise OSError("unreadable")
            return real(path, off)
        with mock.patch.object(self.store, "title_since", boom):
            self.assertEqual(self.fallbacks("ops"), 1)

    def test_a_stale_title_cache_does_not_vouch_for_the_entry(self):
        a = self.session("ops", sid="SID-A")
        self.note("ops", a)
        cache = paths.inbox_dir() / ".names" / a
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"name": "ops", "path": str(self.tmp / "gone" / f"{a}.jsonl"), "off": 10}))
        self.append(a, {"type": "custom-title", "customTitle": "ops-old", "sessionId": a})
        self.assertIsNone(self.find("ops"), "the transcript the map found decides, not a cache of another path")

    def test_a_corrupt_map_is_read_as_empty_and_rewritten(self):
        self.store.session_map_file().parent.mkdir(parents=True, exist_ok=True)
        self.store.session_map_file().write_text("{not json")
        self.assertEqual(self.store.session_map(), {})
        self.assertEqual(self.find("r1"), "S1", "the lookup among all transcripts answers")
        self.assertTrue(self.store.note_role("r1", "S1", cwd="/w/r1"))
        self.assertEqual(self.store.session_map()["r1"]["sid"], "S1")


class ContinuedIn(AdapterTest):
    """A live Claude Code session whose conversation was continued in another live one is marked ``superseded_in`` and
    is not current; ``find`` follows the chain to the latest session for a resume (delivery: "A session continued in
    another live one is superseded while the new one is live")."""

    OLD, NEW = "SID-OLD", "SID-NEW"

    def setUp(self) -> None:
        super().setUp()
        self.mod = adapters.load("claude")
        self.session("worker", sid=self.OLD)
        self.session("worker", sid=self.NEW)

    def continued(self, old: str, new: str) -> None:
        self.append(old, {"type": "continued-in", "sessionId": old, "continuedInSessionId": new})

    def found_first(self, sid: str) -> None:
        """Make ``sid`` the newest transcript titled ``worker``, so a lookup starts at it."""
        newer, older = time.time() + 100, 1
        for p in self.projects.glob("*.jsonl"):
            t = newer if p.name == f"{sid}.jsonl" else older
            os.utime(p, (t, t))

    def test_a_live_row_continued_in_a_live_one_is_marked_and_not_current(self):
        self.continued(self.OLD, self.NEW)
        self.fake_claude([{"name": "worker", "status": "idle", "sessionId": self.OLD},
                          {"name": "worker", "status": "busy", "sessionId": self.NEW}])
        rows = {r["session_id"]: r for r in self.mod.sessions()}
        self.assertEqual(rows[self.OLD].get("superseded_in"), self.NEW)
        self.assertNotIn("superseded_in", rows[self.NEW])
        self.assertEqual([str(r["sessionId"]) for r in dispatch.live(self.mod.agents(), "worker")], [self.NEW])
        self.assertEqual(self.mod.live("worker"), "busy", "the current session, not the superseded idle one")

    def test_a_target_that_is_not_live_leaves_the_old_row_alone(self):
        self.continued(self.OLD, self.NEW)
        self.fake_claude([{"name": "worker", "status": "idle", "sessionId": self.OLD}])
        rows = self.mod.sessions()
        self.assertEqual([r["session_id"] for r in rows], [self.OLD])
        self.assertNotIn("superseded_in", rows[0])
        self.assertEqual([str(r["sessionId"]) for r in dispatch.live(self.mod.agents(), "worker")], [self.OLD])
        self.assertEqual(self.mod.live("worker"), "idle")

    def test_find_follows_the_chain_to_the_latest_session_when_both_are_closed(self):
        self.fake_claude([])
        self.continued(self.OLD, self.NEW)
        self.found_first(self.OLD)
        self.assertEqual(self.mod.find("worker"), self.NEW)

    def test_find_follows_a_longer_chain(self):
        self.fake_claude([])
        third = self.session("worker", sid="SID-3")
        self.continued(self.OLD, self.NEW)
        self.continued(self.NEW, third)
        self.found_first(self.OLD)
        self.assertEqual(self.mod.find("worker"), third)

    def test_find_keeps_the_found_session_when_the_chain_is_broken(self):
        self.fake_claude([])
        self.continued(self.OLD, "SID-MISSING")
        self.found_first(self.OLD)
        self.assertEqual(self.mod.find("worker"), self.OLD)

    def test_find_keeps_the_found_session_on_a_cycle(self):
        self.fake_claude([])
        self.continued(self.OLD, self.NEW)
        self.continued(self.NEW, self.OLD)
        self.found_first(self.OLD)
        self.assertEqual(self.mod.find("worker"), self.OLD)

    def test_only_the_last_record_in_the_tail_decides(self):
        self.fake_claude([])
        self.continued(self.OLD, "SID-GHOST")
        self.continued(self.OLD, self.NEW)
        self.found_first(self.OLD)
        self.assertEqual(self.mod.find("worker"), self.NEW)

    def test_a_record_outside_the_tail_is_not_read(self):
        self.fake_claude([])
        self.continued(self.OLD, self.NEW)
        self.append(self.OLD, {"type": "user", "message": {"role": "user", "content": "x" * (100 * 1024)}})
        self.found_first(self.OLD)
        self.assertEqual(self.mod.find("worker"), self.OLD, "only the tail of the transcript is read")

    def registry_socket(self, sid: str, socket: str, name: str = "worker", pid: Optional[int] = None) -> None:
        d = self.tmp / "home" / ".claude" / "sessions"
        d.mkdir(parents=True, exist_ok=True)
        pid = pid if pid is not None else os.getpid()
        (d / f"{pid}.json").write_text(json.dumps(
            {"pid": pid, "sessionId": sid, "name": name, "messagingSocketPath": socket}))

    def dead_pid(self) -> int:
        import subprocess as sp
        import sys as _sys
        p = sp.Popen([_sys.executable, "-c", "pass"])
        p.wait()
        return p.pid

    def test_a_dead_registry_record_does_not_supply_the_socket(self):
        dead = self.dead_pid()
        self.registry_socket(self.NEW, "/run/user/1000/cc-socks/dead.sock", pid=dead)
        self.assertIsNone(claude_store.messaging_socket(self.NEW))
        self.registry_socket(self.NEW, "/run/user/1000/cc-socks/live.sock")
        self.assertEqual(claude_store.messaging_socket(self.NEW), "/run/user/1000/cc-socks/live.sock")

    def test_the_newest_live_record_wins_and_a_reused_pid_is_skipped(self):
        if not os.path.isdir("/proc") or os.name == "nt":
            self.skipTest("procStart is compared on Linux only")
        d = self.tmp / "home" / ".claude" / "sessions"
        d.mkdir(parents=True, exist_ok=True)
        pid = os.getpid()
        with open(f"/proc/{pid}/stat", encoding="utf-8") as f:
            start = f.read().rsplit(")", 1)[1].split()[19]
        (d / f"{pid}.json").write_text(json.dumps(
            {"pid": pid, "procStart": "1", "sessionId": self.NEW, "updatedAt": 20,
             "messagingSocketPath": "/run/user/1000/cc-socks/reused.sock"}))
        (d / f"{pid}-a.json").write_text(json.dumps(
            {"pid": pid, "procStart": start, "sessionId": self.NEW, "updatedAt": 10,
             "messagingSocketPath": "/run/user/1000/cc-socks/older.sock"}))
        (d / f"{pid}-b.json").write_text(json.dumps(
            {"pid": pid, "procStart": start, "sessionId": self.NEW, "updatedAt": 30,
             "messagingSocketPath": "/run/user/1000/cc-socks/newer.sock"}))
        self.assertEqual(claude_store.messaging_socket(self.NEW), "/run/user/1000/cc-socks/newer.sock")

    def test_the_nudge_targets_the_current_sessions_socket(self):
        paths.private_dir(paths.inbox_dir())
        self.fake_claude([{"name": "worker", "status": "idle", "sessionId": self.OLD},
                          {"name": "worker", "status": "idle", "sessionId": self.NEW}])
        self.continued(self.OLD, self.NEW)
        sock = "/run/user/1000/cc-socks/4242.sock"
        self.registry_socket(self.NEW, sock)
        os.environ["AIMOST_WAKE_COURIER"] = "model"
        self.addCleanup(os.environ.pop, "AIMOST_WAKE_COURIER", None)
        self.assertEqual(self.mod.nudge("worker", "aimost dispatch → worker: 1 new in inbox — /inbox"), "ok")
        self.assertIn(f"at address 'uds:{sock}'", self.calls())
        self.assertNotIn("named 'worker'", self.calls(), "a same-named stale session is not the address")

    def test_the_courier_addresses_the_current_sessions_socket(self):
        from aimost import wakecourier
        self.fake_claude([{"name": "worker", "status": "idle", "sessionId": self.OLD},
                          {"name": "worker", "status": "idle", "sessionId": self.NEW}])
        self.continued(self.OLD, self.NEW)
        sock = "/run/user/1000/cc-socks/4243.sock"
        self.registry_socket(self.NEW, sock)
        os.environ.pop("AIMOST_WAKE_COURIER", None)
        got = []
        with mock.patch.object(wakecourier, "start"), mock.patch.object(wakecourier, "take", lambda wid: None), \
                mock.patch.object(dispatch, "wake_run", lambda name, argv, **kw: got.append(argv) or 0):
            self.mod.nudge("worker", "aimost dispatch → worker: 1 new in inbox — /inbox")
        line = next(a for a in got[0] if a.startswith(wakecourier.LINE_TAG))
        self.assertEqual(json.loads(line[len(wakecourier.LINE_TAG):])["to"], f"uds:{sock}")
        self.assertIsNone(wakecourier._valid({"to": f"uds:{sock}", "text": line[len(wakecourier.LINE_TAG):] and
                                              json.loads(line[len(wakecourier.LINE_TAG):])["text"]}))

    def test_without_a_registry_socket_the_role_name_is_the_target(self):
        paths.private_dir(paths.inbox_dir())
        self.fake_claude([{"name": "worker", "status": "idle", "sessionId": self.OLD}])
        os.environ["AIMOST_WAKE_COURIER"] = "model"
        self.addCleanup(os.environ.pop, "AIMOST_WAKE_COURIER", None)
        self.assertEqual(self.mod.nudge("worker", "aimost dispatch → worker: 1 new in inbox — /inbox"), "ok")
        self.assertIn("named 'worker'", self.calls())

    def test_a_target_of_another_name_is_not_marked(self):
        other = self.session("other", sid="SID-OTHER")
        self.continued(self.OLD, other)
        self.fake_claude([{"name": "worker", "status": "idle", "sessionId": self.OLD},
                          {"name": "other", "status": "idle", "sessionId": other}])
        rows = {r["session_id"]: r for r in self.mod.sessions()}
        self.assertNotIn("superseded_in", rows[self.OLD])
        self.assertEqual(self.mod.live("worker"), "idle")

    def test_a_cycle_marks_nothing(self):
        self.continued(self.OLD, self.NEW)
        self.continued(self.NEW, self.OLD)
        self.fake_claude([{"name": "worker", "status": "idle", "sessionId": self.OLD},
                          {"name": "worker", "status": "idle", "sessionId": self.NEW}])
        rows = {r["session_id"]: r for r in self.mod.sessions()}
        self.assertNotIn("superseded_in", rows[self.OLD])
        self.assertNotIn("superseded_in", rows[self.NEW])

    def test_find_stops_at_a_session_of_another_name(self):
        self.fake_claude([])
        other = self.session("other", sid="SID-OTHER")
        self.continued(self.OLD, other)
        self.found_first(self.OLD)
        self.assertEqual(self.mod.find("worker"), self.OLD)

    def test_find_stops_when_a_later_link_has_another_name(self):
        self.fake_claude([])
        third = self.session("other", sid="SID-3")
        self.continued(self.OLD, self.NEW)
        self.continued(self.NEW, third)
        self.found_first(self.OLD)
        self.assertEqual(self.mod.find("worker"), self.NEW)

    def test_the_tail_survives_forget_and_an_append(self):
        self.addCleanup(claude_store.forget)
        self.fake_claude([{"name": "worker", "status": "idle", "sessionId": self.OLD},
                          {"name": "worker", "status": "idle", "sessionId": self.NEW}])
        self.continued(self.OLD, self.NEW)
        self.assertIsNotNone(claude_store.newest_titled("worker"))   # the index is built and saved
        claude_store.forget()
        self.append(self.OLD, {"type": "user", "message": {"role": "user", "content": "later"}})
        self.assertIsNotNone(claude_store.newest_titled("worker"))   # reads only the appended line
        self.assertEqual(claude_store.continued_in(self.transcript(self.OLD)), self.NEW)
        rows = {r["session_id"]: r for r in self.mod.sessions()}
        self.assertEqual(rows[self.OLD].get("superseded_in"), self.NEW)

    def test_a_continued_in_record_that_mentions_a_custom_title_is_still_read(self):
        self.fake_claude([])
        self.append(self.OLD, {"type": "continued-in", "sessionId": self.OLD,
                               "continuedInSessionId": self.NEW, "custom-title": "note"})
        self.found_first(self.OLD)
        self.assertEqual(self.mod.find("worker"), self.NEW)

    def test_the_tail_is_read_again_after_the_transcript_grows(self):
        self.fake_claude([{"name": "worker", "status": "idle", "sessionId": self.OLD},
                          {"name": "worker", "status": "idle", "sessionId": self.NEW}])
        rows = {r["session_id"]: r for r in self.mod.sessions()}
        self.assertNotIn("superseded_in", rows[self.OLD])
        self.continued(self.OLD, self.NEW)
        rows = {r["session_id"]: r for r in self.mod.sessions()}
        self.assertEqual(rows[self.OLD].get("superseded_in"), self.NEW)


class Shadow(td.DispatchTest):
    """A ``claude.py`` in the adapters directory is the owner's replacement of the whole Claude Code support, liveness
    included (delivery: "an adapter file shadows the bundled claude adapter", "an unlisted role")."""

    def shadow(self, body):
        d = self.tmp / "shadow"
        d.mkdir(exist_ok=True)
        (d / "claude.py").write_text(
            "def wake(name, **kw):\n    open(%r, 'a').write(name + '\\n'); return ['true'], '/'\n" % str(self.tmp / "sh-wakes")
            + body)
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)

    def woken(self):
        try:
            return (self.tmp / "sh-wakes").read_text().split()
        except FileNotFoundError:
            return []

    def test_a_shadowing_live_that_answers_busy_is_heard(self):
        self.shadow("def live(name):\n    return 'busy'\n")
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual((self.calls(), self.woken()), ("", []), "busy by the adapter, idle by claude agents: left alone")

    def test_a_shadowing_live_that_answers_none_is_resumed_not_nudged(self):
        self.wake_list()
        paths.wake_list().write_text('version = 1\n\n[[entry]]\nname = "steward"\nrelaunch = "on"\n')
        self.shadow("def live(name):\n    return 'none'\n")
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual((self.n("-p --model"), self.woken()), (0, ["steward"]))

    def test_a_shadowing_claude_without_live_is_closed_and_fire_and_forget(self):
        self.shadow("")
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual((self.n("-p --model"), self.woken()), (0, ["steward"]))

    def test_an_unlisted_role_of_a_shadowing_claude_without_live_is_not_nudged(self):
        self.wake_list()
        inbox.set_mode("steward", "chat")
        self.shadow("")
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual(self.n("-p --model"), 0, "no liveness: not a live session to nudge")

    def test_an_unlisted_role_is_asked_of_the_discovered_claude_adapter(self):
        self.wake_list()
        inbox.set_mode("steward", "chat")
        self.shadow("def live(name):\n    return 'busy'\n")
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual((self.calls(), self.posted()), ("", ""), "its liveness is the shadow's, so busy")

    # ── the installation's default adapter (AIMOST_DEFAULT_ADAPTER)
    def harness(self, name, hint):
        """An adapter ``name`` in the adapters directory: ``live`` records the roles it is asked of and answers none."""
        d = self.tmp / "shadow"
        d.mkdir(exist_ok=True)
        (d / f"{name}.py").write_text(
            "def live(name):\n    open(%r, 'a').write(%r + ':' + name + '\\n'); return 'none'\n"
            "def hint(name):\n    return %r + ' ' + name\n" % (str(self.tmp / "asked"), name, hint))
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)

    def asked(self):
        try:
            return sorted((self.tmp / "asked").read_text().split())
        except FileNotFoundError:
            return []

    def default_adapter_roles(self):
        paths.wake_list().write_text('version = 1\n\n[[entry]]\nname = "bar"\n\n[[entry]]\nname = "steward"\nadapter = "claude"\n')
        inbox.Inbox("bar").put("x", sender="owner1", via="chan9")
        inbox.Inbox("foo").put("x", sender="owner1", via="chan9")
        inbox.set_mode("foo", "chat")

    def test_the_default_adapter_is_asked_of_an_unlisted_role_and_an_entry_naming_none(self):
        self.harness("codex", "start-codex")
        self.shadow_claude("def live(name):\n    open(%r, 'a').write('claude:' + name + '\\n'); return 'none'\n" % str(self.tmp / "asked"))
        self.default_adapter_roles()
        self.once(AIMOST_DEFAULT_ADAPTER="codex")
        self.assertEqual(self.asked(), ["claude:steward", "codex:bar", "codex:foo"])
        self.assertIn("start-codex foo", self.notice("nobody:foo"))
        self.assertNotIn("claude -n foo", self.notice("nobody:foo"))

    def test_without_the_default_both_are_asked_of_claude(self):
        self.harness("codex", "start-codex")
        self.shadow_claude("def live(name):\n    open(%r, 'a').write('claude:' + name + '\\n'); return 'none'\n" % str(self.tmp / "asked"))
        self.default_adapter_roles()
        self.once()
        self.assertEqual(self.asked(), ["claude:bar", "claude:foo", "claude:steward"])

    def test_a_default_adapter_that_does_not_load_is_logged_once_and_claude_is_used(self):
        self.shadow_claude("def live(name):\n    open(%r, 'a').write('claude:' + name + '\\n'); return 'none'\n" % str(self.tmp / "asked"))
        self.default_adapter_roles()
        self.once(AIMOST_DEFAULT_ADAPTER="nosuch")
        self.once(AIMOST_DEFAULT_ADAPTER="nosuch")
        self.assertIn("claude:foo", self.asked())
        self.assertEqual(self.dlog().count("AIMOST_DEFAULT_ADAPTER"), 1)
        self.assertIn("nosuch", self.dlog())

    def test_the_bot_status_rows_come_from_the_default_adapter(self):
        self.harness("codex", "start-codex")
        with open(self.tmp / "shadow" / "codex.py", "a") as f:
            f.write("def sessions():\n    return [{'name': 'cx', 'status': 'idle'}]\n")
        from unittest import mock
        from aimost import activity
        with mock.patch.object(activity, "status_sync") as ss:
            self.once(AIMOST_DEFAULT_ADAPTER="codex")
        ss.assert_called_once_with([{"name": "cx", "status": "idle"}])

    def test_the_dispatcher_does_not_read_the_transcript_of_a_shadowed_busy_role(self):
        self.shadow("def live(name):\n    return 'busy'\n")
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "busy"}])
        self.append("SID-1", {"type": "assistant"}, {"type": "system", "subtype": "turn_duration"})
        self.once()
        self.assertEqual(self.calls(), "", "the turn ended in the transcript, but the adapter says busy")


class CodexFacts(SessionTest):
    """The codex adapter's facts: the turn source read from the bridge's own label, the paths of an ``apply_patch``
    (authority: "A Codex turn carries its source…", "A Codex file edit is read through the adapter's facts")."""

    # the patch the stand recorded (08.12, codex 0.174.0, gpt-6.2-sol): ``apply_patch`` with the text in ``command``
    RECORDED = {"command": "*** Begin Patch\n*** Add File: note.txt\n+hello\n*** End Patch"}

    def setUp(self):
        super().setUp()
        os.environ["AIMOST_ROLE"] = "cx"
        from aimost import paths
        self.marks = paths.private_dir(paths.marks_dir())

    def label(self, turn_id, source):
        (self.marks / "cx.turn").write_text(json.dumps({"turn_id": turn_id, "source": source}))

    def origin(self, turn_id="t1"):
        return codex_adapter.turn_origin({"session_id": "s", "turn_id": turn_id}, 0)

    def test_turn_origin_answers_from_the_label(self):
        for source, answer in (("owner", "owner"), ("chat", "owner_chat"), ("peer", "peer"), ("wake", "unknown")):
            self.label("t1", source)
            self.assertEqual(self.origin(), answer, source)

    def test_a_label_of_another_turn_is_unknown(self):
        self.label("t0", "owner")
        self.assertEqual(self.origin("t1"), "unknown")
        self.assertEqual(self.origin(""), "unknown")
        self.assertEqual(codex_adapter.turn_origin({"session_id": "s"}, 0), "unknown", "no turn id in the input")

    def test_no_label_or_an_unreadable_one_is_unknown(self):
        self.assertEqual(self.origin(), "unknown")
        (self.marks / "cx.turn").write_text("{not json")
        self.assertEqual(self.origin(), "unknown")
        (self.marks / "cx.turn").write_text(json.dumps(["t1", "owner"]))
        self.assertEqual(self.origin(), "unknown")
        self.label("t1", "something-else")
        self.assertEqual(self.origin(), "unknown")
        (self.marks / "cx.turn").unlink()
        (self.marks / "cx.turn").mkdir()
        self.assertEqual(self.origin(), "unknown")
        os.environ.pop("AIMOST_ROLE")
        self.assertEqual(self.origin(), "unknown", "no role")

    def test_the_patch_reader_on_the_recorded_sample(self):
        read = codex_adapter.WRITE_TOOLS["apply_patch"]
        self.assertEqual(read(self.RECORDED, "/w"), [os.path.join("/w", "note.txt")])

    def test_the_patch_reader_names_every_path(self):
        read = codex_adapter.WRITE_TOOLS["apply_patch"]
        text = ("*** Begin Patch\n*** Update File: src/a.py\n*** Move to: src/b.py\n@@\n-x\n+y\n"
                "*** Delete File: /abs/c.py\n*** Add File: d/e.md\n+z\n*** End Patch")
        self.assertEqual(read({"command": text}, "/w"), [os.path.join("/w", "src/a.py"), os.path.join("/w", "src/b.py"),
                                                          "/abs/c.py", os.path.join("/w", "d/e.md")])
        self.assertEqual(read({"command": text}, None), ["src/a.py", "src/b.py", "/abs/c.py", "d/e.md"],
                         "no cwd: the relative paths stay relative (the guard refuses them)")

    def test_the_patch_reader_answers_none_when_it_cannot_read(self):
        read = codex_adapter.WRITE_TOOLS["apply_patch"]
        for ti in ({}, {"command": 5}, {"command": "change it"}, {"command": "*** Begin Patch\n*** End Patch"},
                   {"command": "*** Begin Patch\n*** Update File: \n*** End Patch"}, "not a dict"):
            self.assertIsNone(read(ti, "/w"), ti)


class McodeFacts(SessionTest):
    """The ``mcode`` adapter's guard facts: its lower-case tools, its role from the session's directory and the turn
    label the bridge writes (authority: "A Codex turn carries its source…", "A Codex file edit is read through the
    adapter's facts")."""

    def setUp(self):
        super().setUp()
        from aimost import paths
        self.marks = paths.private_dir(paths.marks_dir())
        self.dir = self.tmp / "proj"
        self.dir.mkdir()
        cfg = paths.config_dir()
        paths.private_dir(cfg)
        (cfg / "mcode-roles.json").write_text(json.dumps({str(self.dir): "mc"}))

    def label(self, turn_id, source):
        (self.marks / "mc.turn").write_text(json.dumps({"turn_id": turn_id, "source": source}))

    def origin(self, turn_id="t1", cwd=None):
        return mcode_adapter.turn_origin({"session_id": "s", "turn_id": turn_id, "cwd": str(cwd or self.dir)}, 0)

    def test_the_bundled_mcode_names_its_facts(self):
        import importlib
        m = importlib.import_module("aimost.adapters.mcode")
        self.assertEqual(m, mcode_adapter)
        self.assertIn("mcode", adapters.BUNDLED)
        self.assertEqual(set(m.WRITE_TOOLS), {"bash", "write", "edit", "run_code"})
        self.assertEqual(m.WRITE_TOOLS["bash"], "shell")
        self.assertEqual(m.WRITE_TOOLS["write"]({"path": "a/b.txt"}, "/w"), ["/w/a/b.txt"])
        self.assertEqual(m.WRITE_TOOLS["write"]({"path": "/abs/x"}, "/w"), ["/abs/x"])
        self.assertIsNone(m.WRITE_TOOLS["write"]({}, "/w"))
        self.assertEqual(m.WRITE_TOOLS["edit"]({"file_path": "a/b.py"}, "/w"), ["/w/a/b.py"])
        self.assertIsNone(m.WRITE_TOOLS["edit"]({"file_path": ""}, "/w"))
        self.assertIsNone(m.WRITE_TOOLS["edit"]("not a dict", "/w"))
        self.assertIsNone(m.WRITE_TOOLS["run_code"]({"code": "anything"}, "/w"))
        self.assertEqual(tuple(m.READ_TOOLS), ("read", "glob", "grep"))
        self.assertFalse(set(m.WRITE_TOOLS) & set(m.READ_TOOLS))
        for fn in ("role_of", "turn_origin", "refuse"):
            self.assertTrue(callable(getattr(m, fn)), fn)

    def test_mcode_refuses_with_stderr_and_exit_2(self):
        out, err, code = mcode_adapter.refuse("why")
        self.assertEqual((out, err, code), ("", "why\n", 2))

    def test_mcode_role_of_reads_the_env_then_the_directory(self):
        m = mcode_adapter
        self.assertEqual(m.role_of({"cwd": str(self.dir)}), "mc")
        self.assertEqual(m.role_of({"cwd": str(self.dir / "sub")}), "mc")
        self.assertIsNone(m.role_of({"cwd": str(self.tmp / "elsewhere")}))
        self.assertIsNone(m.role_of({}))
        os.environ["AIMOST_ROLE"] = "ops"
        self.assertEqual(m.role_of({"cwd": str(self.dir)}), "ops", "AIMOST_ROLE wins where the variable reaches the hook")

    def test_mcode_turn_origin_answers_from_the_label(self):
        for source, answer in (("owner", "owner"), ("chat", "owner_chat"), ("peer", "peer"), ("wake", "unknown")):
            self.label("t1", source)
            self.assertEqual(self.origin(), answer, source)

    def test_mcode_turn_origin_is_unknown_without_a_matching_label_or_role(self):
        self.label("t0", "owner")
        self.assertEqual(self.origin("t1"), "unknown")
        self.assertEqual(self.origin(""), "unknown")
        self.assertEqual(mcode_adapter.turn_origin({"session_id": "s"}, 0), "unknown")
        self.assertEqual(mcode_adapter.turn_origin({"turn_id": "t1"}, 0), "unknown", "no role and no directory")
        self.assertEqual(mcode_adapter.turn_origin({"session_id": "s", "turn_id": "t1", "cwd": 5}, 0), "unknown")
        (self.marks / "mc.turn").write_text("{not json")
        self.assertEqual(self.origin(), "unknown")
        (self.marks / "mc.turn").write_text(json.dumps(["t1", "owner"]))
        self.assertEqual(self.origin(), "unknown")
        self.label("t1", "something-else")
        self.assertEqual(self.origin(), "unknown")
        (self.marks / "mc.turn").unlink()
        (self.marks / "mc.turn").mkdir()
        self.assertEqual(self.origin(), "unknown")
        self.assertEqual(self.origin(cwd=self.tmp / "elsewhere"), "unknown", "no role for the directory")


class BundledDocs(unittest.TestCase):
    """The table of methods by harness in docs/adapters.md keeps step with the bundled modules
    (spec: delivery — "The bundled adapters are peers, shown in one table of methods by harness")."""

    METHODS = ("wake", "live", "find", "hint", "sessions", "nudge", "held")
    DOC = Path(__file__).resolve().parent.parent / "docs" / "adapters.md"
    SECTION = "The bundled adapters, exactly"

    @classmethod
    def section(cls) -> str:
        text = cls.DOC.read_text()
        out, inside = [], False
        for line in text.splitlines():
            if line.startswith("## "):
                inside = line[3:].strip() == cls.SECTION
            elif inside:
                out.append(line)
        return "\n".join(out)

    @staticmethod
    def cells(line: str) -> list:
        return [c.strip() for c in line.strip().strip("|").split("|")]

    @classmethod
    def tables(cls, text: str) -> list:
        """Every markdown table of the text as a list of rows (lists of cells), the separator row dropped."""
        found, cur = [], []
        for line in text.splitlines() + [""]:
            if line.lstrip().startswith("|"):
                cur.append(cls.cells(line))
            elif cur:
                found.append([r for r in cur if not all(set(c) <= set("-: ") for c in r)])
                cur = []
        return found

    @classmethod
    def methods_table(cls, text: str) -> list:
        """The table whose header row has a column for a bundled adapter, whatever its heading is called."""
        for t in cls.tables(text):
            if t and any(f"`{n}`" in c for n in adapters.BUNDLED for c in t[0][1:]):
                return t
        raise AssertionError(f"no table of methods by harness in the section {cls.SECTION!r}")

    @classmethod
    def column(cls, table: list, name: str) -> int:
        cols = [i for i, c in enumerate(table[0]) if i and c.startswith(f"`{name}`")]
        if len(cols) != 1:
            raise AssertionError(f"the table has {len(cols)} columns headed by {name!r}, one is wanted")
        return cols[0]

    @classmethod
    def documented(cls, text: str, name: str) -> set:
        """The methods whose cell in the adapter's column does not begin with "Absent"."""
        table = cls.methods_table(text)
        col, named = cls.column(table, name), set()
        for row in table[1:]:
            m = next((x for x in cls.METHODS if row[0].startswith(f"`{x}(") or row[0] == f"`{x}`"), None)
            if m and not row[col].startswith("Absent"):
                named.add(m)
        return named

    @classmethod
    def defined(cls, module) -> set:
        return {m for m in cls.METHODS if callable(getattr(module, m, None))}

    def test_every_bundled_adapter_has_a_column(self):
        table = self.methods_table(self.section())
        for name in adapters.BUNDLED:
            self.column(table, name)
        self.assertEqual(sum(1 for c in table[0][1:] if c.startswith("`")), len(adapters.BUNDLED))

    def test_the_documented_methods_equal_the_code(self):
        text = self.section()
        for name in adapters.BUNDLED:
            with self.subTest(adapter=name):
                self.assertEqual(self.documented(text, name), self.defined(adapters.load(name)))

    def test_the_constants_outside_the_interface_are_named_in_the_section(self):
        text = self.section()
        for name in adapters.BUNDLED:
            module = adapters.load(name)
            for const in ("LIFECYCLE", "UNREAD_HINT", "WRITE_TOOLS", "READ_TOOLS"):
                if hasattr(module, const):
                    self.assertTrue(f"`{const}`" in text, f"{name} defines {const}, the section does not name it")

    def test_the_comparison_is_not_vacuous(self):
        import types
        text = self.section()
        claude = adapters.load("claude")
        extra = types.ModuleType("codex_plus")
        for m in self.defined(adapters.load("codex")) | {"sessions"}:
            setattr(extra, m, lambda *a, **k: None)
        self.assertNotEqual(self.documented(text, "codex"), self.defined(extra))
        lacking = types.ModuleType("claude_minus")
        for m in self.defined(claude) - {"nudge"}:
            setattr(lacking, m, lambda *a, **k: None)
        self.assertNotEqual(self.documented(text, "claude"), self.defined(lacking))
        self.assertEqual(self.documented(text.replace("| Absent: no list of live sessions, so a Codex session",
                                                       "| Present: no list of live sessions, so a Codex session"), "codex")
                         - self.documented(text, "codex"), {"sessions"})
        with self.assertRaises(AssertionError):
            self.column(self.methods_table(text), "gemini")


class GuardFacts(SessionTest):
    """The facts the authority guards read from a bundled adapter (delivery: "An adapter names the harness facts the
    guards rest on")."""

    CLAUDE_WRITERS = {"Bash", "Edit", "Write", "NotebookEdit"}

    def facts(self, name):
        import importlib
        return importlib.import_module(f"aimost.adapters.{name}")

    def test_the_bundled_claude_names_its_facts(self):
        m = self.facts("claude")
        self.assertEqual(set(m.WRITE_TOOLS), self.CLAUDE_WRITERS)
        self.assertEqual(m.WRITE_TOOLS["Bash"], "shell")
        self.assertEqual(m.WRITE_TOOLS["Edit"]({"file_path": "a/b.py"}, "/w"), ["a/b.py"])
        self.assertEqual(m.WRITE_TOOLS["Write"]({"file_path": "a/b.py"}, "/w"), ["a/b.py"])
        self.assertEqual(m.WRITE_TOOLS["NotebookEdit"]({"notebook_path": "n.ipynb"}, "/w"), ["n.ipynb"])
        self.assertIsNone(m.WRITE_TOOLS["Edit"]({}, "/w"))
        self.assertEqual(set(m.READ_TOOLS), {
            "Read", "Grep", "Glob", "LS", "NotebookRead", "WebSearch", "WebFetch", "TodoWrite", "BashOutput",
            "ExitPlanMode", "AskUserQuestion", "ToolSearch", "ListAgents"})
        for tool in ("Task", "Agent", "Skill", "SlashCommand", "KillShell", "SendMessage", "Monitor", "CronCreate",
                     "CronDelete", "CronList", "ScheduleWakeup", "TaskStop", "Workflow", "EnterWorktree",
                     "ExitWorktree", "EnterPlanMode"):
            self.assertNotIn(tool, m.READ_TOOLS, tool)
        self.assertFalse([t for t in m.READ_TOOLS if t.startswith("mcp__")])
        for fn in ("role_of", "turn_origin", "refuse"):
            self.assertTrue(callable(getattr(m, fn)), fn)

    def test_claude_refuses_with_the_deny_json(self):
        out, err, code = self.facts("claude").refuse("why")
        self.assertEqual((err, code), ("", 0))
        d = json.loads(out)["hookSpecificOutput"]
        self.assertEqual((d["hookEventName"], d["permissionDecision"], d["permissionDecisionReason"]),
                         ("PreToolUse", "deny", "why"))

    def test_claude_finds_the_role_from_the_env_or_the_title(self):
        m = self.facts("claude")
        sid = self.session("dev")
        self.assertEqual(m.role_of({"session_id": sid}), "dev")
        os.environ["AIMOST_ROLE"] = "ops"
        self.assertEqual(m.role_of({"session_id": sid}), "ops")

    def test_no_tool_is_both_read_and_write(self):
        for name in adapters.BUNDLED:
            m = self.facts(name)
            both = set(getattr(m, "WRITE_TOOLS", {})) & set(getattr(m, "READ_TOOLS", ()))
            self.assertFalse(both, f"{name}: {sorted(both)}")

    def test_claude_never_answers_owner_chat(self):
        m = self.facts("claude")
        sid = self.session("flags")
        self.append(sid, self.user("human", "from chat, handed over by /inbox"), self.queued("human", 5))
        tp = str(self.transcript(sid))
        for since in (0, time.time() - 600, time.time() + 600):
            self.assertIn(m.turn_origin({"transcript_path": tp}, since), ("owner", "peer", "unknown"))
        self.assertEqual(m.turn_origin({"transcript_path": ""}, 0), "unknown")
        self.assertEqual(m.turn_origin({}, 5), "unknown")

    def test_claude_answers_scheduled_for_a_scheduled_turn(self):
        """(authority, "Dangerous actions in a chat-started turn need a button") a turn a scheduled prompt started is
        ``scheduled``, not the turn of the owner who typed before it; the owner typing into it after ``since`` makes it
        ``owner``; ``since`` 0 reads nothing."""
        m = self.facts("claude")
        sid = self.session("flags")
        tp = str(self.transcript(sid))
        self.append(sid, self.user("human", "set up a loop", offset_s=-600), self.scheduled(offset_s=-5))
        self.assertEqual(m.turn_origin({"transcript_path": tp}, time.time()), "scheduled")
        self.assertEqual(m.turn_origin({"transcript_path": tp}, 0), "unknown")
        self.append(sid, self.queued("human", 1))
        self.assertEqual(m.turn_origin({"transcript_path": tp}, time.time() - 60), "owner")
        self.append(sid, self.harness_prompt("system", "[Cross-session delivery notice] held", offset_s=2))
        self.assertEqual(m.turn_origin({"transcript_path": tp}, time.time() + 5), "system")

    def test_claude_answers_owner_for_the_owner_typing_after_the_mark(self):
        m = self.facts("claude")
        sid = self.session("flags")
        tp = str(self.transcript(sid))
        since = time.time() - 60
        self.append(sid, self.user("human", "an earlier turn", offset_s=-3600), self.user("peer", "from a session"))
        self.assertEqual(m.turn_origin({"transcript_path": tp}, since), "unknown")
        self.append(sid, self.queued("human", 1))
        self.assertEqual(m.turn_origin({"transcript_path": tp}, since), "owner")
        sid2 = self.session("other")
        self.append(sid2, self.user("human", "a new question"))
        self.assertEqual(m.turn_origin({"transcript_path": str(self.transcript(sid2))}, since), "owner")

    def test_claude_origin_never_raises(self):
        m = self.facts("claude")
        self.assertEqual(m.turn_origin({"transcript_path": 5}, "x"), "unknown")
        self.assertEqual(m.turn_origin({"transcript_path": "/no/such/file"}, 1), "unknown")

    def test_the_bundled_codex_names_its_facts(self):
        m = self.facts("codex")
        self.assertEqual(set(m.WRITE_TOOLS), {"Bash", "apply_patch"})
        self.assertEqual(m.WRITE_TOOLS["Bash"], "shell")
        self.assertTrue(callable(m.WRITE_TOOLS["apply_patch"]))
        self.assertEqual(tuple(m.READ_TOOLS), ())
        out, err, code = m.refuse("why")
        self.assertEqual((out, err, code), ("", "why\n", 2))
        self.assertEqual(m.role_of({"session_id": "x"}), None)
        os.environ["AIMOST_ROLE"] = "cx"
        self.assertEqual(m.role_of({"session_id": "x"}), "cx")
        self.assertEqual(m.turn_origin({"turn_id": "t", "transcript_path": "/x"}, 5), "unknown")

    def test_a_bundled_import_stays_under_the_ceiling(self):
        import subprocess
        import sys
        code = ("import sys, time, importlib; sys.path.insert(0, sys.argv[1]); import aimost.adapters; "
                "t = time.perf_counter(); importlib.import_module('aimost.adapters.' + sys.argv[2]); "
                "print((time.perf_counter() - t) * 1000)")
        src = str(Path(__file__).resolve().parent.parent / "src")
        for name in adapters.BUNDLED:
            best = min(float(subprocess.run([sys.executable, "-I", "-c", code, src, name], capture_output=True,
                                            text=True, check=True).stdout) for _ in range(3))
            self.assertLessEqual(best, 50, f"{name}: {best:.1f} ms")


    GUARD_FACTS = ("WRITE_TOOLS", "READ_TOOLS", "role_of", "turn_origin", "refuse")

    def test_the_interface_table_lists_the_guard_facts(self):
        text = BundledDocs.DOC.read_text()
        head = text[text.index("## The interface"):text.index("\n## ", text.index("## The interface") + 5)]
        table = BundledDocs.tables(head)[0]
        names = [row[0] for row in table[1:]]
        for fact in self.GUARD_FACTS:
            rows = [row for row in table[1:] if row[0].startswith(f"`{fact}")]
            self.assertEqual(len(rows), 1, f"{fact}: {names}")
            self.assertEqual(rows[0][1], "no", fact)
            self.assertIn("bundled", rows[0][2], f"{fact}: read from the bundled module, never a discovered one")

    def test_the_bundled_facts_are_named_in_the_section(self):
        section = BundledDocs.section()
        for name in adapters.BUNDLED:
            m = self.facts(name)
            for fact in self.GUARD_FACTS:
                if hasattr(m, fact):
                    self.assertRegex(section, rf"`{fact}[`(]", f"{name} defines {fact}, the section does not name it")
        table = BundledDocs.methods_table(section)
        for fact in self.GUARD_FACTS:
            self.assertTrue([r for r in table[1:] if r[0].startswith(f"`{fact}")], f"no row for {fact}")

    def test_the_authority_doc_says_unlisted_tools_are_refused(self):
        from pathlib import Path
        text = (Path(__file__).resolve().parent.parent / "docs" / "authority.md").read_text()
        self.assertNotIn("passes without a look", text, "the known limit about tools passing unseen is gone")
        self.assertNotIn("checks four tools", text)
        self.assertIn("peer-tools", text)
        self.assertIn("a tool nobody listed is refused", text)


class ProviderDirs(SessionTest):
    """Provider folders give a Claude Code account its own configuration directory (CLAUDE_CONFIG_DIR): the bridge
    reads every config dir in use — the main ~/.claude and each <config>/providers/<provider>/claude — so a session
    alive in a provider's dir is found, listed and resumed where it lives."""

    def setUp(self) -> None:
        super().setUp()
        self.main = self.tmp / "home" / ".claude"
        self.main.mkdir(parents=True, exist_ok=True)
        self.goa = self.tmp / "home" / ".config" / "providers" / "go-a" / "claude"
        (self.goa / "projects" / "q").mkdir(parents=True)
        (self.goa / "sessions").mkdir()

    def provider_session(self, name: str, sid: str, cwd: str = "") -> Path:
        recs = [{"type": "custom-title", "customTitle": name, "sessionId": sid}]
        if cwd:
            recs.append({"type": "user", "cwd": cwd})
        tp = self.goa / "projects" / "q" / f"{sid}.jsonl"
        tp.write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in recs))
        return tp

    def fake_claude_dirs(self, rows_by_dir: dict) -> Path:
        """A claude that answers ``agents --json`` from the agents.json of the config dir in its environment."""
        d = self.tmp / "claude"
        d.mkdir(exist_ok=True)
        exe = d / "claude"
        exe.write_text('#!/bin/sh\nif [ "$1" = agents ]; then\n  d="$CLAUDE_CONFIG_DIR"\n'
                       '  [ -n "$d" ] || d="$HOME/.claude"\n  cat "$d/agents.json" 2>/dev/null || echo "[]"\n'
                       'else\n  echo "$* @$PWD" >> "$(dirname "$0")/calls"\nfi\n')
        exe.chmod(0o755)
        for path, rows in rows_by_dir.items():
            (path / "agents.json").write_text(json.dumps(rows))
        os.environ["AIMOST_CLAUDE_BIN"] = str(exe)
        os.environ["AIMOST_LIVE_TTL_S"] = "0"
        return exe

    def test_a_session_in_a_provider_dir_is_found_without_claude_config_dir(self):
        wd = self.tmp / "wd"
        wd.mkdir()
        tp = self.provider_session("sl-clients", "PROV-1", str(wd))
        (self.goa / "sessions" / "1.json").write_text(json.dumps({"name": "sl-clients", "cwd": "/prov/live"}))
        self.assertNotIn("CLAUDE_CONFIG_DIR", os.environ)
        self.assertEqual(claude_store.transcript_of("PROV-1"), tp)
        self.assertEqual(claude_store.title("PROV-1"), "sl-clients")
        self.assertEqual(claude_store.newest_titled("sl-clients"), tp)
        self.assertEqual(claude_store.live_cwd("sl-clients"), "/prov/live")
        self.assertEqual(claude_store.session_config_dir("sl-clients"), str(self.goa))
        self.assertEqual(claude_store.session_env("sl-clients"), {"CLAUDE_CONFIG_DIR": str(self.goa)})
        self.assertEqual(adapters.load("claude").find("sl-clients"), "PROV-1")

    def test_a_session_in_the_main_dir_needs_no_config_dir(self):
        self.session("boss", cwd=str(self.tmp))
        self.assertNotIn("CLAUDE_CONFIG_DIR", os.environ)
        self.assertEqual(claude_store.session_config_dir("boss"), str(self.main))
        self.assertEqual(claude_store.session_env("boss"), {})

    def test_the_agents_list_is_asked_of_every_config_dir_and_merged(self):
        self.fake_claude_dirs({
            self.main: [{"name": "ai-playbooks", "status": "busy"}],
            self.goa: [{"name": "sl-clients", "status": "idle"}],
        })
        got = claude_store.agents_list(os.environ["AIMOST_CLAUDE_BIN"])
        self.assertEqual(got, [{"name": "ai-playbooks", "status": "busy"},
                               {"name": "sl-clients", "status": "idle"}])
        self.assertEqual(adapters.load("claude").live("sl-clients"), "idle")
        self.assertEqual(adapters.load("claude").live("nobody"), "none")

    def test_a_live_sessions_registry_entry_picks_its_config_dir(self):
        wd = self.tmp / "wd"
        wd.mkdir()
        self.provider_session("deployer", "LIVE-1", str(wd))
        self.session("deployer", cwd=str(wd))     # a leftover copy in the main dir, newer than the live one
        (self.goa / "sessions" / "42.json").write_text(json.dumps({"name": "deployer", "cwd": str(wd)}))
        self.assertNotIn("CLAUDE_CONFIG_DIR", os.environ)
        self.assertEqual(claude_store.session_config_dir("deployer"), str(self.goa))
        self.assertEqual(claude_store.session_env("deployer"), {"CLAUDE_CONFIG_DIR": str(self.goa)})

    def test_the_dir_list_variable_replaces_the_provider_folders(self):
        other = self.tmp / "alt-claude"
        (other / "projects" / "q").mkdir(parents=True)
        tp = other / "projects" / "q" / "ALT-1.jsonl"
        tp.write_text(json.dumps({"type": "custom-title", "customTitle": "alt-role", "sessionId": "ALT-1"}) + "\n")
        os.environ["AIMOST_CLAUDE_CONFIG_DIRS"] = str(other)
        self.addCleanup(os.environ.pop, "AIMOST_CLAUDE_CONFIG_DIRS", None)
        self.assertEqual(claude_store.roots(), [self.main, other])
        self.assertEqual(claude_store.newest_titled("alt-role"), tp)

    def test_a_duplicate_session_id_resolves_to_its_newest_copy_and_the_title_follows(self):
        sid = "DUP-1"
        main_tp = self.main / "projects" / "p" / f"{sid}.jsonl"
        main_tp.parent.mkdir(parents=True, exist_ok=True)
        main_tp.write_text(json.dumps({"type": "custom-title", "customTitle": "alpha", "sessionId": sid}) + "\n")
        prov_tp = self.goa / "projects" / "q" / f"{sid}.jsonl"
        prov_tp.write_text(json.dumps({"type": "custom-title", "customTitle": "beta", "sessionId": sid}) + "\n")
        base = 1700000000
        os.utime(prov_tp, (base, base))
        os.utime(main_tp, (base + 50, base + 50))
        self.assertEqual(claude_store.transcript_of(sid), main_tp)
        self.assertEqual(claude_store.title(sid), "alpha")
        with open(prov_tp, "a") as f:
            f.write(json.dumps({"type": "custom-title", "customTitle": "gamma", "sessionId": sid}) + "\n")
        os.utime(prov_tp, (base + 100, base + 100))
        self.assertEqual(claude_store.transcript_of(sid), prov_tp)
        self.assertEqual(claude_store.title(sid), "gamma", "the title cache follows the newest copy")

    def test_a_role_map_entry_written_in_a_provider_root_is_read_from_the_main_one(self):
        sid = "MAP-1"
        tp = self.provider_session("worker", sid, str(self.tmp))
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.goa)
        self.addCleanup(os.environ.pop, "CLAUDE_CONFIG_DIR", None)
        self.assertTrue(claude_store.note_role("worker", sid))
        self.assertTrue(claude_store.session_map_file().exists(), "written into the provider root's own map file")
        os.environ.pop("CLAUDE_CONFIG_DIR", None)
        got = claude_store.session_of("worker")
        self.assertEqual(got[0], tp)
        self.assertIn("worker", claude_store.session_map())

    def test_a_listed_launch_environment_keeps_the_dispatchers_own_config_dir(self):
        self.provider_session("worker", "L-1", str(self.tmp))
        (self.goa / "sessions" / "7.json").write_text(json.dumps({"name": "worker", "cwd": str(self.tmp)}))
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.goa)
        os.environ["AIMOST_LAUNCH_ENV"] = "listed"
        self.addCleanup(os.environ.pop, "CLAUDE_CONFIG_DIR", None)
        self.addCleanup(os.environ.pop, "AIMOST_LAUNCH_ENV", None)
        self.assertEqual(dispatch.launch_env("worker").get("CLAUDE_CONFIG_DIR"), str(self.goa))

    def test_a_shadow_claude_adapter_gets_no_config_dir(self):
        self.provider_session("sl-clients", "SH-1", str(self.tmp))
        (self.goa / "sessions" / "8.json").write_text(json.dumps({"name": "sl-clients", "cwd": str(self.tmp)}))
        d = self.tmp / "adapters"
        d.mkdir()
        (d / "claude.py").write_text('NAME = "claude"\ndef wake(name, **kw):\n    return (["x"], "/")\n')
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)
        self.assertNotIn("CLAUDE_CONFIG_DIR", dispatch.launch_env("sl-clients"))

    def test_the_courier_and_model_messenger_get_the_sessions_config_dir(self):
        self.provider_session("sl-clients", "N-1", str(self.tmp))
        (self.goa / "sessions" / "9.json").write_text(json.dumps({"name": "sl-clients", "cwd": str(self.tmp)}))
        from unittest import mock
        from aimost import wakecourier
        seen = []

        def fake_run(name, argv, cwd, timeout=None, env=None, capped=True):
            seen.append((name, env or {}))
            return 0
        with mock.patch.object(wakecourier, "start", lambda: None), \
                mock.patch.object(wakecourier, "launch_argv", lambda *a, **k: ["claude"]), \
                mock.patch.object(wakecourier, "take", lambda wid: ("ok", None)), \
                mock.patch.object(dispatch, "wake_run", fake_run):
            self.assertEqual(claude_adapter._courier_nudge("sl-clients", "hello"), "ok")
        self.assertEqual(seen[-1][1].get("CLAUDE_CONFIG_DIR"), str(self.goa))
        with mock.patch.object(dispatch, "wake_run", fake_run):
            self.assertEqual(claude_adapter._model_nudge("sl-clients", "hello"), "ok")
        self.assertEqual(seen[-1][1].get("CLAUDE_CONFIG_DIR"), str(self.goa))

    def test_a_config_dir_that_does_not_answer_gives_no_list(self):
        d = self.tmp / "claude"
        d.mkdir()
        exe = d / "claude"
        exe.write_text('#!/bin/sh\ncase "$CLAUDE_CONFIG_DIR" in *go-a*) exit 1;; esac\nfor p in "$@"; do '
                       '[ "$p" = agents ] && { echo "[]"; exit 0; }; done\nexit 0\n')
        exe.chmod(0o755)
        self.assertIsNone(claude_store.agents_list(str(exe)))

    def test_a_closed_role_in_a_provider_dir_is_resumed_in_its_dir(self):
        wd = self.tmp / "work"
        wd.mkdir()
        self.provider_session("sl-clients", "PROV-2", str(wd))
        self.fake_claude([])
        argv, cwd = claude_adapter.wake("sl-clients", model=None, args=[], flags=adapters.owner_flags(), unread=2)
        self.assertEqual(cwd, str(wd))
        self.assertIn("PROV-2", argv)
        self.assertEqual(dispatch.launch_env("sl-clients").get("CLAUDE_CONFIG_DIR"), str(self.goa))
        self.assertEqual(claude_adapter._session_env("sl-clients"), {"CLAUDE_CONFIG_DIR": str(self.goa)})
        self.session("boss", cwd=str(wd))
        self.assertNotIn("CLAUDE_CONFIG_DIR", dispatch.launch_env("boss"))


class OpenCodeApi:
    """A loopback stand-in for the OpenCode V2 shared service: records every call, answers from ``answers``."""

    def __init__(self):
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        self.requests = []
        self.answers = {}
        outer = self

        class H(BaseHTTPRequestHandler):
            def any(self):
                n = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(n) if n else b""
                outer.requests.append({"method": self.command, "path": self.path,
                                       "auth": self.headers.get("Authorization"), "body": raw})
                status, body = outer.answers.get(self.path, (404, {"_tag": "NotFoundError", "message": "not found"}))
                data = json.dumps(body).encode("utf-8") if body is not None else b""
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except OSError:
                    pass

            do_GET = do_POST = do_PATCH = do_DELETE = any

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        self.port = self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class OpenCode(AdapterTest):
    """The bundled opencode adapter: the shared service over loopback HTTP and ``opencode run --session``."""

    PASSWORD = "probe-password-not-a-secret"

    def setUp(self) -> None:
        super().setUp()
        from aimost.adapters import opencode as oc
        self.oc = oc
        oc._dropped_logged = False
        self.work = self.tmp / "proj"
        self.work.mkdir()
        self.state = self.tmp / "ocstate"
        self.state.mkdir()
        os.environ["AIMOST_OPENCODE_STATE_DIR"] = str(self.state)
        self.addCleanup(os.environ.pop, "AIMOST_OPENCODE_STATE_DIR", None)
        exe = self.tmp / "opencode-bin"
        exe.write_text("#!/bin/sh\nprintf '%s\\n' \"$@\" > " + self.tmp.as_posix() + "/oc-args\n"
                       "printf '%s' \"$PWD\" > " + self.tmp.as_posix() + "/oc-cwd\n")
        exe.chmod(0o755)
        os.environ["AIMOST_OPENCODE_BIN"] = str(exe)
        self.addCleanup(os.environ.pop, "AIMOST_OPENCODE_BIN", None)
        self.exe = str(exe)

    def service(self, answers=None, password=None):
        """Write the service discovery file and start the fake API; returns the fake."""
        api = OpenCodeApi()
        self.addCleanup(api.close)
        api.answers.update(answers or {})
        (self.state / "service.json").write_text(json.dumps(
            {"id": "x", "version": "2.6.6", "url": api.url, "pid": 1, "password": password or self.PASSWORD}))
        return api

    def entry(self, **kw) -> dict:
        d = dict(adapter="opencode", args=["--cwd", str(self.work)])
        d.update(kw)
        return d

    def wake_argv(self, p):
        sh = p.argv
        self.assertEqual(sh[0], self.exe)
        return sh

    # ── interface and facts

    def test_interface(self):
        self.assertEqual((self.oc.NAME, self.oc.MODEL_FLAG), ("opencode", "-m"))
        self.assertEqual(self.oc.PROVIDER_ENV, ("OPENCODE_",))
        self.assertIn("opencode", adapters.BUNDLED)
        self.assertTrue(adapters.has_live(self.oc))
        self.assertTrue(self.oc.WAKE_DETACHED)
        self.assertTrue(callable(self.oc.nudge))

    def test_the_map_is_the_first_session_and_role_of_reads_it_back(self):
        self.oc.note_session("cx", "ses-aaa")
        self.oc.note_session("cx", "ses-bbb")
        self.assertEqual(self.oc.find("cx"), "ses-aaa")
        self.assertEqual(self.oc.find("other"), None)
        os.environ["AIMOST_ROLE"] = "envy"
        try:
            self.assertEqual(self.oc.role_of({"session_id": "whatever"}), "envy")
        finally:
            os.environ.pop("AIMOST_ROLE")
        # the shared service runs the session without the role's environment: the map names the role
        self.assertEqual(self.oc.role_of({"session_id": "ses-aaa"}), "cx")
        self.assertEqual(self.oc.role_of({"sessionID": "ses-aaa"}), "cx")
        self.assertEqual(self.oc.role_of({"sessionId": "ses-aaa"}), "cx")

    def test_turn_label_and_refusal(self):
        self.oc.note_session("cx", "ses-aaa")
        labels = paths.marks_dir()
        labels.mkdir(parents=True, exist_ok=True)
        (labels / "cx.turn").write_text(json.dumps({"turn_id": "t-1", "source": "peer"}))
        self.assertEqual(self.oc.turn_origin({"session_id": "ses-aaa", "turn_id": "t-1"}, 0), "peer")
        self.assertEqual(self.oc.turn_origin({"session_id": "ses-aaa", "turn_id": "t-2"}, 0), "unknown")
        self.assertEqual(self.oc.turn_origin({"turn_id": "t-1"}, 0), "unknown")
        self.assertEqual(self.oc.refuse("why"), ("", "why\n", 2))
        self.assertEqual(set(self.oc.WRITE_TOOLS), {"shell", "write", "edit"})
        self.assertEqual(self.oc.WRITE_TOOLS["write"]({"path": "/w/a.py", "content": "x"}, "/w"), ["/w/a.py"])
        self.assertIsNone(self.oc.WRITE_TOOLS["edit"]({}, "/w"))
        self.assertEqual(set(self.oc.READ_TOOLS), {"read", "glob", "grep", "webfetch", "websearch", "question"})
        self.assertNotIn("skill", self.oc.READ_TOOLS, "a skill may run scripts: as on Claude, refused in a peer turn")

    # ── wake

    def test_wake_resumes_the_mapped_session_from_the_pinned_directory(self):
        self.oc.note_session("cx", "ses-aaa")
        p = self.plan("cx", **self.entry(args=["--cwd", str(self.work), "--agent", "role-agent", "--auto"],
                                         model="opencode/big-pickle"))
        self.assertEqual(p.kind, "launch")
        self.assertTrue(p.detached)
        self.assertEqual(p.cwd, str(self.work))
        sh = self.wake_argv(p)
        self.assertEqual(sh[:4], [self.exe, "run", "--session", "ses-aaa"])
        self.assertEqual(sh[4:-1], ["--agent", "role-agent", "--auto", "-m", "opencode/big-pickle"])
        from aimost import dispatch as _d
        self.assertEqual(sh[-1], _d.wake_prompt("cx", 3))
        self.assertIn("aimost inbox unread cx --ack", sh[-1])
        self.assertNotIn("--cwd", " ".join(sh))

    def test_wake_keeps_a_model_already_in_the_entry_args_and_accepts_cwd_equals(self):
        self.oc.note_session("cx", "ses-aaa")
        p = self.plan("cx", adapter="opencode", args=["--cwd=" + str(self.work), "-m", "opencode/m"],
                      model="other")
        self.assertEqual(p.kind, "launch")
        sh = self.wake_argv(p)
        self.assertEqual(sh.count("-m"), 1)
        self.assertEqual(sh[sh.index("-m") + 1], "opencode/m")
        p2 = self.plan("cx", adapter="opencode", args=["--cwd=" + str(self.work), "--model", "opencode/m"], model="other")
        sh2 = self.wake_argv(p2)
        self.assertEqual(sh2.count("--model"), 1)
        self.assertEqual(sh2[sh2.index("--model") + 1], "opencode/m")

    def test_no_session_or_no_pinned_directory_is_nobody(self):
        p = self.plan("cx", **self.entry())
        self.assertEqual(p.kind, "nobody")
        self.assertIn("aimost wake add cx", p.hint)
        self.oc.note_session("cx", "ses-aaa")
        self.assertNotIn("cx" + SEP + "adapter", self.streaks())
        self.assertEqual(self.plan("cx", adapter="opencode", args=[]).kind, "nobody")

    def test_a_missing_binary_is_a_streak_visible_adapter_failure(self):
        os.environ["AIMOST_WAKE_ALERT_N"] = "2"
        os.environ["AIMOST_OPENCODE_BIN"] = str(self.tmp / "no-such-opencode")
        self.oc.note_session("cx", "ses-aaa")
        for _ in range(2):
            p = self.plan("cx", **self.entry())
            self.assertEqual(p.kind, "failed")
            self.assertIn("no-such-opencode", p.reason)
        self.assertEqual(self.streaks()["cx" + SEP + "adapter"]["streak"], 2)

    def test_owner_flags_are_not_applied_and_the_drop_is_logged_once(self):
        os.environ["AIMOST_WAKE_ARGS"] = "--permission-mode bypassPermissions"
        self.addCleanup(os.environ.pop, "AIMOST_WAKE_ARGS", None)
        self.oc.note_session("cx", "ses-aaa")
        for _ in range(2):
            p = self.plan("cx", **self.entry())
            self.assertNotIn("bypassPermissions", " ".join(p.argv))
        self.assertEqual(self.dlog().count("not applied"), 1)

    # ── live and nudge over the service

    def test_live_none_without_a_session_or_a_service(self):
        self.assertEqual(self.oc.live("cx"), "none")
        self.oc.note_session("cx", "ses-aaa")
        self.assertIsNone(self.oc.live("cx"), "no discovery file: the query did not answer")

    def test_live_reads_the_service(self):
        import base64
        api = self.service({
            "/api/session/ses-aaa": (200, {"data": {"id": "ses-aaa", "title": "cx"}}),
            "/api/session/ses-aaa/permission": (200, {"data": []}),
            "/api/session/ses-aaa/form": (200, {"data": []}),
            "/api/session/active": (200, {"data": {}}),
        })
        self.oc.note_session("cx", "ses-aaa")
        self.assertEqual(self.oc.live("cx"), "idle")
        auth = api.requests[0]["auth"]
        self.assertEqual(auth, "Basic " + base64.b64encode(f"opencode:{self.PASSWORD}".encode()).decode())
        api.answers["/api/session/active"] = (200, {"data": {"ses-aaa": {"type": "running"}}})
        self.assertEqual(self.oc.live("cx"), "busy")
        api.answers["/api/session/ses-aaa/permission"] = (200, {"data": [{"id": "per-1", "action": "read",
                                                                         "resources": ["other.env"]}]})
        self.assertEqual(self.oc.live("cx"), "waiting")
        api.answers["/api/session/ses-aaa/permission"] = (200, {"data": []})
        api.answers["/api/session/ses-aaa/form"] = (200, {"data": [{"id": "form-1", "title": "question"}]})
        self.assertEqual(self.oc.live("cx"), "waiting")
        api.answers["/api/session/ses-aaa"] = (404, {"_tag": "NotFoundError", "message": "no session"})
        self.assertEqual(self.oc.live("cx"), "none")

    def test_live_no_answer_when_the_service_fails(self):
        api = self.service({"/api/session/ses-aaa": (500, {"_tag": "InternalError"})})
        self.oc.note_session("cx", "ses-aaa")
        self.assertIsNone(self.oc.live("cx"))
        api.answers["/api/session/ses-aaa"] = (200, {"data": {"id": "ses-aaa"}})
        api.answers["/api/session/ses-aaa/permission"] = (200, {"data": []})
        api.answers["/api/session/ses-aaa/form"] = (200, {"data": []})
        self.assertIsNone(self.oc.live("cx"), "no active list: did not answer")

    def test_a_service_file_outside_loopback_is_never_used(self):
        (self.state / "service.json").write_text(json.dumps({"url": "http://10.0.0.5:49374", "password": "x"}))
        self.oc.note_session("cx", "ses-aaa")
        self.assertIsNone(self.oc.live("cx"))

    def test_nudge_posts_the_wake_prompt_into_the_session(self):
        api = self.service({"/api/session/ses-aaa/prompt": (200, {"data": {"id": "msg-1", "type": "user"}})})
        self.oc.note_session("cx", "ses-aaa")
        self.assertEqual(self.oc.nudge("cx", "aimost dispatch → cx: 3 new in inbox — /inbox"), "ok")
        req = api.requests[-1]
        self.assertEqual((req["method"], req["path"]), ("POST", "/api/session/ses-aaa/prompt"))
        body = json.loads(req["body"].decode("utf-8"))
        self.assertEqual(body["delivery"], "queue")
        self.assertEqual(body["metadata"], {"role": "cx"}, "the role reaches the bridge's plugin inside the service")
        from aimost import dispatch as _d
        self.assertEqual(body["text"], _d.wake_prompt("cx", 3))
        self.assertIn("aimost inbox unread cx --ack", body["text"])
        self.assertNotIn("/inbox", body["text"])
        self.assertNotIn(self.PASSWORD, req["body"].decode("utf-8") + req["auth"])

    def test_nudge_verdicts(self):
        self.assertEqual(self.oc.nudge("nobody", "x"), ("target", "no session in the adapter map for this role"))
        api = self.service({"/api/session/ses-aaa/prompt": (404, {"_tag": "NotFoundError", "message": "no such session"})})
        self.oc.note_session("cx", "ses-aaa")
        verdict = self.oc.nudge("cx", "hello")
        self.assertEqual(verdict, ("target", "no such session"))
        api.answers["/api/session/ses-aaa/prompt"] = (500, {"message": "boom"})
        self.assertEqual(self.oc.nudge("cx", "hello"), ("fault", "boom"))
        self.assertEqual(self.oc.nudge("cx", "hello", fallback=True), ("fault", "the OpenCode prompt API is the only way"))

    def test_nudge_fault_without_a_service(self):
        self.oc.note_session("cx", "ses-aaa")
        self.assertEqual(self.oc.nudge("cx", "hello"), ("fault", "the OpenCode service did not answer"))

    def test_a_broken_discovery_file_is_no_answer_not_an_exception(self):
        api = self.service()
        self.oc.note_session("cx", "ses-aaa")
        cases = ["{not json", json.dumps({"url": "http://[::1", "password": "x"}),
                 json.dumps({"url": api.url}), json.dumps({"url": api.url, "password": ""}),
                 json.dumps({"url": api.url, "password": 5}), json.dumps(["not", "an", "object"])]
        for text in cases:
            with self.subTest(discovery=text[:40]):
                (self.state / "service.json").write_text(text)
                self.assertIsNone(self.oc.live("cx"))
                self.assertEqual(self.oc.nudge("cx", "hello"), ("fault", "the OpenCode service did not answer"))

    def test_live_form_failure_and_unexpected_json_are_no_answer(self):
        api = self.service({
            "/api/session/ses-aaa": (200, {"data": {"id": "ses-aaa"}}),
            "/api/session/ses-aaa/permission": (200, {"data": []}),
            "/api/session/ses-aaa/form": (200, {"data": []}),
            "/api/session/active": (200, {"data": {}}),
        })
        self.oc.note_session("cx", "ses-aaa")
        self.assertEqual(self.oc.live("cx"), "idle")
        api.answers["/api/session/ses-aaa/form"] = (500, {"message": "boom"})
        self.assertIsNone(self.oc.live("cx"), "a failed form query is did-not-answer, not idle")
        api.answers["/api/session/ses-aaa/form"] = (200, {"data": []})
        api.answers["/api/session/ses-aaa/permission"] = (200, {"data": "x"})
        self.assertIsNone(self.oc.live("cx"))
        api.answers["/api/session/ses-aaa/permission"] = (200, {"data": []})
        api.answers["/api/session/active"] = (200, {"data": []})
        self.assertIsNone(self.oc.live("cx"))
        api.answers["/api/session/active"] = (200, {"data": {}})
        api.answers["/api/session/ses-aaa"] = (200, {"data": None})
        self.assertIsNone(self.oc.live("cx"))
        api.answers["/api/session/ses-aaa"] = (200, {"data": {"id": "ses-aaa"}})
        api.answers["/api/session/ses-aaa/permission"] = (401, {"_tag": "UnauthorizedError"})
        self.assertIsNone(self.oc.live("cx"))

    def test_the_api_calls_loopback_directly_even_with_proxies_in_the_environment(self):
        api = self.service({
            "/api/session/ses-aaa": (200, {"data": {"id": "ses-aaa"}}),
            "/api/session/ses-aaa/permission": (200, {"data": []}),
            "/api/session/ses-aaa/form": (200, {"data": []}),
            "/api/session/active": (200, {"data": {}}),
        })
        self.oc.note_session("cx", "ses-aaa")
        proxy = {"HTTP_PROXY": "http://127.0.0.1:1", "HTTPS_PROXY": "http://127.0.0.1:1",
                 "ALL_PROXY": "socks5://127.0.0.1:1", "http_proxy": "http://127.0.0.1:1",
                 "https_proxy": "http://127.0.0.1:1", "NO_PROXY": "", "no_proxy": ""}
        with mock.patch.dict(os.environ, proxy, clear=False):
            self.assertEqual(self.oc.live("cx"), "idle", "the loopback service is never reached through a proxy")
        self.assertTrue(api.requests, "the request reached the service itself")

    def test_a_broken_map_is_empty_and_empty_notes_are_ignored(self):
        self.oc.map_file().parent.mkdir(parents=True, exist_ok=True)
        self.oc.map_file().write_text("{broken")
        self.assertIsNone(self.oc.find("cx"))
        self.oc.note_session("", "ses-x")
        self.oc.note_session("cx", "")
        self.assertIsNone(self.oc.find("cx"))


if __name__ == "__main__":
    unittest.main()
