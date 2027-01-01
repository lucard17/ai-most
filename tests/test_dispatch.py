"""Wake dispatcher — whom to wake and how (delivery: "Waking an idle or closed session", "A resumed session is the same
session", "The wake log records reading, not launching", "Session mode", "Codex uses the same inboxes" — cmd lines).
Oracle: upstream chat-dispatch-wake, chat-dispatch-scope, chat-cli-mode (dispatcher part). A fake ``claude`` logs calls."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from fakes import SessionTest
from helpers import IsolatedTest
from noticeworld import notice_world

from aimost import adapters, dispatch, hours, inbox, notices, paths, trace, turn_origin, wakecourier
from aimost.adapters import claude as claude_adapter
from aimost.adapters import codex as codex_adapter


class FakeNotices:
    """An in-memory owner-notice store: one record per key, the last text wins (an edit), close drops it."""

    def __init__(self):
        self.recs = {}
        self.calls = []

    def tell(self, key, text, *, via, role, now=None):
        rec = {"key": key, "text": text, "via": via, "role": role, "at": time.time() if now is None else now}
        self.recs[key] = rec
        self.calls.append(("tell", key, text))
        return dict(rec)

    def close(self, key, *, now=None):
        self.calls.append(("close", key))
        self.recs.pop(key, None)
        return True

    def close_prefix(self, prefix, *, now=None):
        keys = [k for k in self.recs if k.startswith(prefix)]
        for k in keys:
            self.calls.append(("close", k))
            self.recs.pop(k, None)
        return len(keys)

    def keys(self, prefix=""):
        return sorted(k for k in self.recs if k.startswith(prefix))

    def sweep(self, now=None):
        return 0


class DispatchTest(SessionTest):
    def setUp(self):
        super().setUp()
        self.fake_claude()
        os.environ["AIMOST_WAKE_MIN_S"] = "0"
        os.environ["AIMOST_WAKE_NO_SCOPE"] = "1"
        os.environ["AIMOST_WAKE_COURIER"] = "model"   # the idle tests of the model messenger; ``Courier`` unsets it
        self.addCleanup(wakecourier.stop)
        claude_adapter._forget_version()
        dispatch._wake_memo.clear()
        dispatch._told.clear()
        paths.config_dir().mkdir(parents=True)
        self.nrecs = FakeNotices()
        for fn in ("tell", "close", "close_prefix", "keys", "sweep"):
            p = mock.patch.object(notices, fn, getattr(self.nrecs, fn))
            p.start()
            self.addCleanup(p.stop)
        self.wake_list("steward")
        self.sid = self.session("steward", sid="SID-1")
        self.box = inbox.Inbox("steward")
        self.box.put("one", sender="owner1")
        post = self.tmp / "post"
        post.write_text(f'#!/bin/sh\necho "$AIMOST_ROLE $*" >> {self.tmp.as_posix()}/posted\n')
        post.chmod(0o755)
        os.environ["AIMOST_POST_BIN"] = str(post)

    def tearDown(self):
        # a detached launch still running holds dispatch.log open, and Windows cannot remove an open file
        for c in list(dispatch._children):
            try:
                c.wait(timeout=10)
            except subprocess.TimeoutExpired:
                c.kill()
                c.wait()
        super().tearDown()

    def wake_list(self, *lines):
        paths.wake_list().write_text("".join(x + "\n" for x in lines))

    def once(self, **env):
        old = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            dispatch.pass_once()
        finally:
            for k, v in old.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)

    def n(self, needle):
        return self.calls().count(needle)

    def dlog(self):
        return (paths.inbox_dir() / "dispatch.log").read_text()

    def posted(self):
        try:
            return (self.tmp / "posted").read_text()
        except FileNotFoundError:
            return ""

    def notice(self, key):
        return (self.nrecs.recs.get(key) or {}).get("text", "")

    def notices_text(self):
        return "\n".join(r["text"] for r in self.nrecs.recs.values())


SEP = "\x1f"
# an own command that creates the file it is given, on every OS
TOUCH = [sys.executable, "-c", "import sys; open(sys.argv[1], 'a').close()"]

HARNESS = r"""#!%(py)s
# a fake ``claude``: ``agents --json`` and ``--version`` from files; a ``-p`` launch at the courier's settings plays the
# harness (a streaming conversation with the base URL in the settings, the mode in ./mode); any other ``-p`` is a model
# messenger (exit code from ./model_rc). Every launch is logged to ./calls, its credential-bearing environment to ./env.
import http.client, json, os, sys, time
d = os.path.dirname(os.path.abspath(__file__))
a = sys.argv[1:]
def f(n, default=""):
    try:
        return open(d + "/" + n).read().strip()
    except OSError:
        return default
if a[:1] == ["agents"]:
    sys.stdout.write(f("agents.json", "[]")); sys.exit(0)
if a[:1] == ["--version"]:
    open(d + "/vcalls", "a").write("v\n")
    if f("version") == "fail":
        sys.exit(1)
    print(f("version", "2.1.329 (Claude Code)")); sys.exit(0)
open(d + "/calls", "a").write(" ".join(a) + " @" + os.getcwd() + "\n")
if "-p" not in a:
    sys.exit(0)
seen = {k: v for k, v in os.environ.items() if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_OAUTH", "AIMOST_ROLE"))}
open(d + "/env", "a").write(json.dumps(seen) + "\n")
proxies = {k: v for k, v in os.environ.items() if k.upper() in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")}
open(d + "/penv", "a").write(json.dumps(proxies) + "\n")
st = a[a.index("--settings") + 1] if "--settings" in a else ""
if not os.path.basename(st).startswith("courier-settings"):
    sys.exit(int(f("model_rc", "0")))
mode = f("mode", "ok")
if mode == "down":
    sys.exit(1)
if mode == "hang":
    time.sleep(30)
env = json.load(open(st))["env"]
host, port = env["ANTHROPIC_BASE_URL"][len("http://"):].split(":")
tools = [{"name": "Bash"}] + ([] if mode == "noloader" else [{"name": "ToolSearch"}])
msgs = [{"role": "user", "content": [{"type": "text", "text": a[-1]}]}]
for _ in range(6):
    c = http.client.HTTPConnection(host, int(port), timeout=20)
    c.request("POST", "/v1/messages?beta=true", json.dumps({"model": a[a.index("--model") + 1], "stream": True,
              "messages": msgs, "tools": tools}), {"x-api-key": env["ANTHROPIC_API_KEY"], "content-type": "application/json"})
    r = c.getresponse()
    raw = r.read().decode()
    if r.status != 200:
        print("HTTP", r.status); sys.exit(0)
    block, text, frag = None, "", ""
    for chunk in raw.strip().split("\n\n"):
        data = json.loads(chunk.split("\n")[1][6:])
        if data["type"] == "content_block_start":
            block = data["content_block"]
        elif data["type"] == "content_block_delta":
            text += data["delta"].get("text", "")
            frag += data["delta"].get("partial_json", "")
    if block["type"] == "text":
        print(text, flush=True)
        if f("slow"):   # the process lingers after its last turn, as a harness that is slow to exit
            time.sleep(30)
        sys.exit(0)
    inp = json.loads(frag)
    msgs.append({"role": "assistant", "content": [{"type": "tool_use", "id": block["id"], "name": block["name"], "input": inp}]})
    if block["name"] == "ToolSearch":
        tools.append({"name": "SendMessage"})
        res = [{"type": "tool_reference", "tool_name": "SendMessage"}]
    else:
        open(d + "/delivered", "a").write(json.dumps(inp, ensure_ascii=False) + "\n")
        body = {"ok": {"success": True, "message": "sent " + "x" * 2000},
                "target": {"success": False, "message": "No agent named '%%s' is reachable." %% inp["to"]}}.get(mode)
        res = [{"type": "text", "text": json.dumps(body) if body else "permission denied"}]
    msgs.append({"role": "user", "content": [{"type": "tool_result", "tool_use_id": block["id"], "content": res}]})
"""


class WakeAlert(DispatchTest):
    """A repeating identical wake failure is a defect — the owner learns about it once, not after 500 log lines."""

    def claude_fails(self, failing=True):
        exe = self.tmp / "claude" / "claude"
        body = ('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then cat "$d/agents.json"; else '
                'echo "$* @$PWD" >> "$d/calls"; ')
        exe.write_text(body + ('exit 1; fi\n' if failing else 'fi\n'))

    def test_streak_alerts_the_owner_once(self):
        self.claude_fails()
        self.box.put("two", via="chan9")
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        env = dict(AIMOST_WAKE_MIN_S="0")
        for _ in range(4):
            self.once(**env)
        self.assertIn("claude nudge failed (claude -p exit 1)", self.dlog())
        self.assertEqual(self.notices_text(), "", "below the threshold: log only")
        self.once(**env)
        self.assertIn("ALERT wake steward", self.dlog())
        p = self.notice("alert:steward:-p")
        self.assertIn("steward", p)
        self.assertEqual(p.count("in a row"), 1)
        told = lambda: len([c for c in self.nrecs.calls if c[:2] == ("tell", "alert:steward:-p")])
        self.assertEqual(told(), 1)
        self.once(**env)  # the sixth failure — cooldown, no second DM
        self.assertEqual(told(), 1)
        self.assertEqual(self.notice("alert:steward:-p").count("in a row"), 1)
        self.claude_fails(failing=False)  # the wake succeeds — the streak resets and the notice goes
        self.once(**env)
        self.assertNotIn("alert:steward:-p", self.nrecs.recs)
        self.claude_fails()
        self.box.put("three", via="chan9")
        for _ in range(4):
            self.once(**env)
        self.assertEqual(told(), 1, "a fresh streak below the threshold after a reset")
        self.once(**env)
        self.assertEqual(told(), 2, "a new full streak alerts again as a new notice")
        self.assertEqual(self.notice("alert:steward:-p").count("in a row"), 1)

    def streak_to_the_threshold(self, via="chan9"):
        self.claude_fails()
        self.box.put("two", via=via) if via else None
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        for _ in range(5):
            self.once()

    def test_the_relay_carries_an_alert_the_roles_bot_cannot(self):
        """The role's last event names no connection: the alert used to stay only in dispatch.log."""
        with mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.streak_to_the_threshold(via=None)
            self.assertEqual(dm.call_count, 1)
            self.assertIn("in a row", dm.call_args[0][0])
            self.assertIn("steward", dm.call_args[0][0])
            self.assertIn("ALERT wake steward", self.dlog())
            self.assertEqual(self.posted(), "", "the role's bot had nobody to post to")
            self.once()
            self.assertEqual(dm.call_count, 1, "the next failure inside the cooldown adds none")

    def test_the_relay_carries_the_alert_when_the_roles_post_failed(self):
        with mock.patch.object(dispatch.notices, "tell", side_effect=RuntimeError("post failed")), \
                mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.streak_to_the_threshold()
            self.assertEqual(dm.call_count, 1)

    def test_the_roles_bot_alone_when_it_can_speak(self):
        with mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.streak_to_the_threshold()
            self.assertEqual(self.notice("alert:steward:-p").count("in a row"), 1)
            self.assertEqual(dm.call_count, 0, "one message, not two")

    def test_an_alert_that_goes_out_nowhere_is_logged_once_and_never_raises(self):
        with mock.patch.object(dispatch.notices, "tell", side_effect=RuntimeError("no connection")), \
                mock.patch.object(dispatch, "_dm_owner", return_value=False) as dm:
            self.streak_to_the_threshold()
            self.once()
            self.assertEqual(dm.call_count, 1)
            self.assertEqual(self.dlog().count("the alert did not go out"), 1)
            self.assertIn("ALERT wake steward", self.dlog())


class Courier(DispatchTest):
    """The idle wake goes through the courier, not a model (delivery: "The idle wake is sent through a local courier")."""

    def setUp(self):
        super().setUp()
        os.environ.pop("AIMOST_WAKE_COURIER")
        exe = self.tmp / "claude" / "claude"
        exe.write_text(HARNESS % {"py": sys.executable})
        exe.chmod(0o755)
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])

    def mode(self, m):
        (self.tmp / "claude" / "mode").write_text(m)

    def file(self, n):
        try:
            return (self.tmp / "claude" / n).read_text()
        except FileNotFoundError:
            return ""

    def streaks(self):
        try:
            return json.loads((paths.inbox_dir() / "wake-failures.json").read_text())
        except OSError:
            return {}

    def streak(self, kind):
        return (self.streaks().get("steward" + SEP + kind) or {}).get("streak", 0)

    def p_calls(self):
        """How many ``claude -p`` launches were made (``-p`` alone: ``--permission-mode`` contains it)."""
        return sum(1 for x in self.calls().splitlines() if x.startswith("-p "))

    def wake_n(self, times=1, **env):
        """``times`` passes, each with a new inbox line (a launched wake is not repeated without one)."""
        for _ in range(times):
            self.box.put("more", via="chan9")
            self.once(**env)

    def test_an_idle_wake_goes_through_the_courier(self):
        self.once()
        delivered = [json.loads(x) for x in self.file("delivered").splitlines()]
        self.assertEqual(delivered, [{"to": "steward", "message": f"{turn_origin.WAKE_PREFIX} steward: 1 new in inbox — /inbox"}])
        self.assertIn("wake steward (1) — message", self.dlog())
        self.assertEqual(self.n("--model haiku"), 0, "no model messenger")
        self.assertNotIn("Load tools via ToolSearch", self.calls(), "no prompt for a model")
        self.assertEqual(self.streaks(), {})
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.assertIn("NOT read within", self.dlog(), "the wake is verified by the cursor as before")

    def test_an_unread_message_names_the_gate_of_claude_code_and_the_adapters_alone_do(self):
        self.once()
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.assertIn("(crossSessionInbound)", self.dlog())
        self.assertEqual([r["data"].get("hint") for r in trace.read_all() if r["code"] == "wake-verdict"],
                         ["crossSessionInbound"])

    def test_the_model_messenger_by_choice(self):
        self.once(AIMOST_WAKE_COURIER="model")
        self.assertEqual(self.n("-p --model haiku"), 1)
        self.assertIn("named 'steward'", self.calls())
        self.assertFalse(wakecourier.alive(), "the courier is not started")
        self.assertFalse(wakecourier.settings_path().exists())
        self.assertEqual(self.file("delivered"), "")

    def test_the_courier_launch_carries_no_credential_and_no_role_settings(self):
        settings = self.tmp / "settings"
        settings.write_text('#!/bin/sh\necho "$2" >> %s/resolver\necho \'{"env":{"X":"1"}}\'\n' % self.tmp.as_posix())
        settings.chmod(0o755)
        self.once(ANTHROPIC_API_KEY="real-key", CLAUDE_CODE_OAUTH_TOKEN="real-oauth",
                  AIMOST_WAKE_ARGS="--settings /home/go/go.json", AIMOST_WAKE_SETTINGS=f"{settings} settings")
        calls = self.calls()
        self.assertIn(f"--settings {wakecourier.settings_path()}", calls)
        self.assertEqual(calls.count("--settings"), 1)
        self.assertNotIn("go.json", calls)
        self.assertNotIn('"X"', calls)
        self.assertFalse((self.tmp / "resolver").exists(), "the role's settings resolver is behind the model path")
        env = self.file("env")
        self.assertEqual(env.strip(), "{}", "no ANTHROPIC_*, no OAuth token, no role")
        self.assertNotIn("real-", env + calls)
        self.assertIn("--permission-mode bypassPermissions", calls)
        self.assertTrue(self.file("delivered"), "the wake itself was delivered")

    def test_the_courier_and_the_model_messenger_drop_the_dispatchers_proxy(self):
        proxy = {"HTTPS_PROXY": "http://127.0.0.1:1108", "NO_PROXY": "localhost"}
        self.once(**proxy)
        self.wake_n(1, AIMOST_WAKE_COURIER="model", **proxy)
        penv = self.file("penv").splitlines()
        self.assertEqual(len(penv), 2, "the courier's launch and the model messenger's launch")
        self.assertEqual(penv, ["{}", "{}"], "no claude -p launch carries the dispatcher's proxy")
        self.assertTrue(self.file("delivered"), "the courier wake was delivered")

    def test_the_courier_runs_in_the_private_wake_directory_in_one_call(self):
        self.once()
        self.assertEqual(self.p_calls(), 1)
        self.assertIn(f"@{paths.state_dir() / 'wake'}\n", self.calls())

    def test_a_courier_fault_falls_back_to_the_model(self):
        for m in ("garbage", "noloader", "down"):
            self.mode(m)
            self.wake_n()
        self.assertEqual(self.streak("courier"), 3)
        self.assertEqual(self.n("-p --model haiku"), 3, "the model messenger woke the session in the same pass")
        self.assertEqual(self.streak("-p"), 0)
        self.assertEqual(self.dlog().count("woken by the model messenger"), 3)
        self.assertRegex(self.dlog(), r"wake steward \(3\) — message")

    def test_a_courier_fault_streak_alerts_while_the_fallback_succeeds(self):
        self.mode("garbage")
        self.wake_n(4)
        self.assertEqual(self.notices_text(), "")
        self.wake_n(1)
        self.assertRegex(self.dlog(), r"ALERT wake steward: 5 failures in a row \(courier\)")
        self.assertEqual(self.notice("alert:steward:courier").count("(courier)"), 1)
        told = lambda: len([c for c in self.nrecs.calls if c[:2] == ("tell", "alert:steward:courier")])
        self.assertEqual(told(), 1)
        self.wake_n(1)
        self.assertEqual(told(), 1, "inside the cooldown")
        self.assertEqual(self.n("-p --model haiku"), 6, "every wake was still delivered")

    def test_a_courier_alert_does_not_hide_the_alert_that_events_are_not_delivered(self):
        """Courier garbage and a failing model messenger both reach the threshold in one pass: the owner must be told
        that events are NOT delivered, and no alert is stamped as sent when nothing went out."""
        self.mode("garbage")
        (self.tmp / "claude" / "model_rc").write_text("1")
        self.wake_n(5)
        posted = self.notices_text()
        self.assertIn("are not delivered", posted)
        self.assertEqual(posted.count("not delivered"), 1)
        self.assertGreater(self.streaks()["steward" + SEP + "-p"]["alerted"], 0)
        told = lambda: len([c for c in self.nrecs.calls if c[:2] == ("tell", "alert:steward:-p")])
        self.assertEqual(told(), 1)
        self.wake_n(1)
        self.assertEqual(self.notices_text().count("are not delivered"), 1, "inside the cooldown")

    def test_a_courier_alert_does_not_hide_the_alert_that_events_are_not_delivered(self):
        """Courier garbage and a failing model messenger both reach the threshold in one pass: the owner is told that
        events are NOT delivered (never that the model messenger delivers them), and the alert that was not sent is not
        stamped as sent."""
        self.mode("garbage")
        (self.tmp / "claude" / "model_rc").write_text("1")
        self.wake_n(5)
        posted = self.notices_text()
        self.assertIn("are not delivered", posted)
        self.assertNotIn("delivers the wakes meanwhile", posted)
        st = self.streaks()
        self.assertGreater(st["steward" + SEP + "-p"]["alerted"], 0)
        self.assertEqual(st["steward" + SEP + "courier"]["alerted"], 0, "a suppressed alert is not stamped")
        told = lambda: len([c for c in self.nrecs.calls if c[:2] == ("tell", "alert:steward:-p")])
        self.assertEqual(told(), 1)
        self.assertEqual([c for c in self.nrecs.calls if c[:2] == ("tell", "alert:steward:courier")], [],
                         "the suppressed alert went out nowhere in this pass")
        self.wake_n(1)
        self.assertEqual(self.notices_text().count("are not delivered"), 1, "inside the cooldown")

    def test_a_courier_that_times_out_is_a_fault(self):
        self.mode("hang")
        t = time.time()
        self.once(AIMOST_WAKE_TIMEOUT_S="1")
        self.assertLess(time.time() - t, 20)
        self.assertEqual((self.streak("courier"), self.n("-p --model haiku")), (1, 1))

    def test_a_model_fallback_that_fails_too_is_the_wakes_failure(self):
        self.mode("garbage")
        (self.tmp / "claude" / "model_rc").write_text("1")
        self.once()
        self.assertEqual((self.streak("courier"), self.streak("-p")), (1, 1))
        self.assertRegex(self.dlog(), r"claude nudge failed \(claude -p exit 1\), retry on the next pass")
        self.once()
        self.assertEqual(self.n("-p --model haiku"), 2, "retried on the next pass")

    def test_a_missing_target_is_not_retried_through_the_model(self):
        self.mode("target")
        self.once()
        self.assertEqual(self.n("--model haiku"), 0)
        self.assertEqual(self.p_calls(), 1)
        self.assertEqual((self.streak("-p"), self.streak("courier")), (1, 0))
        self.assertRegex(self.dlog(), r"wake steward \(1\) — claude nudge failed \(.*No agent named 'steward' is reachable")
        self.once()
        self.assertEqual(self.p_calls(), 2, "retried on the next pass, as a failed wake is")

    def test_a_refused_target_resets_the_courier_streak(self):
        """The courier did its whole turn; only the target said no — so the courier's own streak starts again."""
        (paths.private_dir(paths.inbox_dir()) / "wake-failures.json").write_text(json.dumps({
            "steward" + SEP + "courier": {"streak": 3, "alerted": 0}}))
        self.mode("target")
        self.once()
        self.assertEqual((self.streak("courier"), self.streak("-p")), (0, 1))

    def test_a_claude_that_is_slow_to_exit_after_its_final_turn_is_not_a_courier_fault(self):
        """The message was delivered and the courier saw the success: a timeout after that must not send a second one."""
        (self.tmp / "claude" / "slow").write_text("1")
        t = time.time()
        self.once(AIMOST_WAKE_TIMEOUT_S="1")
        self.assertLess(time.time() - t, 20)
        self.assertEqual(self.n("--model haiku"), 0, "no model fallback")
        self.assertEqual(len(self.file("delivered").splitlines()), 1, "one message, not two")
        self.assertEqual((self.streak("courier"), self.streak("-p")), (0, 0))

    def test_two_streaks_reaching_the_threshold_in_one_pass_are_one_message(self):
        (paths.private_dir(paths.inbox_dir()) / "wake-failures.json").write_text(json.dumps({
            "steward" + SEP + "courier": {"streak": 4, "alerted": 0}, "steward" + SEP + "-p": {"streak": 4, "alerted": 0}}))
        self.mode("garbage")
        (self.tmp / "claude" / "model_rc").write_text("1")
        self.wake_n()
        self.assertEqual(self.dlog().count("ALERT wake steward"), 1, "the worse alert alone is raised")
        self.assertEqual(self.notice("alert:steward:-p").count("in a row"), 1, "the owner gets one message for the role")
        self.assertIn("are not delivered", self.notice("alert:steward:-p"))

    def test_a_courier_success_resets_the_streaks_of_both_kinds(self):
        (paths.private_dir(paths.inbox_dir()) / "wake-failures.json").write_text(json.dumps({
            "steward" + SEP + "courier": {"streak": 3, "alerted": 0}, "steward" + SEP + "-p": {"streak": 2, "alerted": 0}}))
        self.once()
        self.assertEqual(self.streaks(), {})

    def test_the_courier_is_started_once_and_serves_every_wake(self):
        self.once()
        port = wakecourier.address()[1]
        self.wake_n(1)
        self.assertEqual(wakecourier.address()[1], port)
        self.assertEqual(len(self.file("delivered").splitlines()), 2)

    def courier_ok_then_update(self, new="2.1.400 (Claude Code)"):
        self.once()   # a success under the version the fake reports: it is recorded
        (self.tmp / "claude" / "version").write_text(new)
        claude_adapter._forget_version()   # a dispatcher start (the version is read once per start)

    def test_a_version_is_recorded_at_the_first_courier_success_and_read_once(self):
        self.once()
        rec = json.loads((paths.state_dir() / "wake" / "courier.json").read_text())
        self.assertEqual(rec["version"], "2.1.329 (Claude Code)")
        self.assertIn("verified", rec)
        self.wake_n(2)
        self.assertEqual(self.file("vcalls").count("v"), 1, "read once per dispatcher start, not per wake")

    def test_a_version_change_is_logged_once_and_named(self):
        self.courier_ok_then_update()
        self.mode("garbage")
        self.wake_n()
        log = self.dlog()
        self.assertEqual(log.count("claude changed from 2.1.329 (Claude Code) to 2.1.400 (Claude Code)"), 1)
        self.assertRegex(log, r"courier fault: .*after the claude change 2\.1\.329 \(Claude Code\) → 2\.1\.400")
        self.wake_n()
        self.assertEqual(self.dlog().count("claude changed from"), 1, "not again while the version stays")
        self.assertEqual(self.dlog().count("after the claude change"), 2, "every fault after it names it")

    def test_a_version_change_alone_does_not_switch_the_path(self):
        self.courier_ok_then_update()
        self.wake_n()
        self.assertEqual(self.n("--model haiku"), 0)
        self.assertEqual(len(self.file("delivered").splitlines()), 2)
        rec = json.loads((paths.state_dir() / "wake" / "courier.json").read_text())
        self.assertEqual(rec["version"], "2.1.400 (Claude Code)", "a success under the new version verifies it")

    def test_the_alert_after_a_change_names_the_versions(self):
        self.courier_ok_then_update()
        self.mode("garbage")
        self.wake_n(5)
        self.assertRegex(self.notice("alert:steward:courier"),
                         r"\(courier\).*2\.1\.329 \(Claude Code\) → 2\.1\.400 \(Claude Code\)")

    def test_a_change_logged_before_a_restart_is_not_logged_again(self):
        self.courier_ok_then_update()
        self.mode("garbage")
        self.wake_n()
        claude_adapter._forget_version()   # the dispatcher restarts, the version is still the new one
        self.wake_n()
        self.assertEqual(self.dlog().count("claude changed from"), 1)

    def test_a_version_that_cannot_be_read_is_silent(self):
        self.courier_ok_then_update(new="fail")
        self.mode("garbage")
        self.wake_n()
        self.assertNotIn("claude changed", self.dlog())
        self.assertNotIn("after the claude change", self.dlog())
        self.assertEqual(self.streak("courier"), 1)

    def test_a_fault_with_no_record_yet_names_nothing(self):
        self.mode("garbage")
        self.wake_n()
        self.assertNotIn("claude changed", self.dlog())


class Wake(DispatchTest):
    def test_activity_gets_the_session_list(self):
        from unittest import mock
        from aimost import activity
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "waiting", "waitingFor": "permission",
                          "kind": "background", "cwd": "/w"}])
        rows = [{"name": "steward", "status": "waiting", "waiting_for": "permission", "cwd": "/w", "background": True,
                 "role_session": False, "session_id": "SID-1", "last_active_at": mock.ANY}]
        with mock.patch.object(activity, "status_sync") as ss, mock.patch.object(activity, "waiting_notify") as wn:
            self.once()
        ss.assert_called_once_with(rows)
        wn.assert_called_once_with(rows)

    def test_activity_gets_the_rows_of_the_adapter_not_the_raw_list(self):
        from unittest import mock
        from aimost import activity
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "waiting"}])   # the raw list: not read
        self.shadow_claude("def sessions():\n    return [{'name': 'steward', 'status': 'busy'}]\n")
        with mock.patch.object(activity, "status_sync") as ss, mock.patch.object(activity, "waiting_notify") as wn:
            self.once()
        ss.assert_called_once_with([{"name": "steward", "status": "busy"}])
        wn.assert_called_once_with([{"name": "steward", "status": "busy"}])

    def test_an_adapter_without_sessions_has_no_status_and_no_reminder_and_no_error(self):
        from unittest import mock
        from aimost import activity
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "waiting"}])
        self.shadow_claude("def agents():\n    return [{'name': 'steward', 'status': 'waiting'}]\n")
        with mock.patch.object(activity, "status_sync") as ss, mock.patch.object(activity, "waiting_notify") as wn:
            self.once()
        ss.assert_not_called()
        wn.assert_not_called()
        self.assertNotIn("sessions", self.dlog())   # the role is left to its own wake; the list is no error

    def test_a_sessions_that_raises_leaves_the_pass_standing(self):
        from unittest import mock
        from aimost import activity
        self.shadow_claude("def sessions():\n    raise RuntimeError('boom')\n")
        with mock.patch.object(activity, "status_sync") as ss:
            self.once()
        ss.assert_not_called()

    def test_waiting_for_permission_not_woken(self):
        os.utime(self.transcript("SID-1"), (time.time() - 3600,) * 2)
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "waiting"}])
        self.once()
        self.assertEqual(self.calls(), "")

    def test_idle_message_and_verify(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual(self.n("-p --model haiku"), 1)
        self.assertIn("named 'steward'", self.calls())
        self.assertIn("aimost dispatch → steward: 1 new in inbox — /inbox", self.calls())
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.assertIn("wake steward — NOT read within", self.dlog())
        # a message wake that never lands is held by the platform's inbound review; the log must name it
        self.assertIn("crossSessionInbound", self.dlog())
        self.box.put("two")
        self.once()
        self.box.unread(ack=True)
        self.once()
        self.assertIn("wake steward — read within", self.dlog())

    def test_idle_wake_is_provider_aware_too(self):
        # the -p messenger runs where the role's sessions live: AIMOST_WAKE_ARGS and the per-role settings reach it too
        settings = self.tmp / "settings"
        settings.write_text('#!/bin/sh\n[ "$2" = steward ] && echo \'{"env":{"X":"1"}}\'\nexit 0\n')
        settings.chmod(0o755)
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once(AIMOST_WAKE_ARGS="--settings /home/go/go.json", AIMOST_WAKE_SETTINGS=f"{settings} settings")
        c = self.calls()
        self.assertEqual(self.n("-p --settings /home/go/go.json --model haiku"), 1)
        self.assertIn('--permission-mode bypassPermissions --settings {"env":{"X":"1"}}', c)

    def test_only_new_lines_wake_and_min_interval(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.clear_calls()
        self.once()
        self.assertEqual(self.calls(), "", "no new lines since the last wake")
        self.box.put("two")
        self.once(AIMOST_WAKE_MIN_S="120")
        self.assertEqual(self.calls(), "", "not more often than AIMOST_WAKE_MIN_S")
        self.once()
        self.assertEqual(self.n("-p --model"), 1)

    def test_a_session_that_read_the_last_wake_is_woken_again_at_once(self):
        """The floor holds an unread nudge back; an idle session that read its inbox gets the owner's next post at once."""
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual(self.n("-p --model"), 1)
        self.clear_calls()
        self.box.unread(ack=True)                      # the session read the wake, a moment later
        later = time.time() + 2
        os.utime(self.box._f(".cursor"), (later, later))
        self.box.put("two")
        self.once(AIMOST_WAKE_MIN_S="120")
        self.assertEqual(self.n("-p --model"), 1, "read since the last wake: no floor")
        self.clear_calls()
        earlier = time.time() - 5                      # its last read was before this wake
        os.utime(self.box._f(".cursor"), (earlier, earlier))
        self.box.put("three")                          # and the wake is not read
        self.once(AIMOST_WAKE_MIN_S="120")
        self.assertEqual(self.calls(), "", "an unread wake keeps the floor")

    def test_ended_after_message_is_resumed_with_retry_window(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.set_agents([])
        self.clear_calls()
        self.once()
        self.assertEqual(self.n("--resume SID-1"), 1, "closed with unread events after a message wake")
        self.clear_calls()
        self.once()
        self.assertEqual(self.n("--resume"), 0, "a repeated resume — not at once")
        self.once(AIMOST_RESUME_RETRY_S="0")
        self.assertEqual(self.n("--resume"), 1)

    def test_resume_same_name_dir_args_model_settings(self):
        proj = self.tmp / "proj"
        proj.mkdir()
        self.session("side", cwd=str(proj), sid="SID-2")
        self.wake_list("steward --model sonnet", "side")
        inbox.Inbox("side").put("one")
        settings = self.tmp / "settings"
        settings.write_text('#!/bin/sh\n[ "$2" = steward ] && echo \'{"env":{"X":"1"}}\'\nexit 0\n')
        settings.chmod(0o755)
        self.once(AIMOST_WAKE_ARGS="--dangerously-skip-permissions", AIMOST_WAKE_SETTINGS=f"{settings} settings")
        c = self.calls()
        self.assertIn('--bg --dangerously-skip-permissions -n steward --settings {"env":{"X":"1"}} --resume SID-1 '
                      "--model sonnet /ai-most:inbox @", c)
        self.assertIn(f"--bg --dangerously-skip-permissions -n side --resume SID-2 /ai-most:inbox @{proj}\n", c,
                      "from the session's own directory; settings silent for this role — no --settings")

    def test_bad_model_not_passed(self):
        self.wake_list("steward --model x;rm")
        self.once()
        self.assertEqual(self.n("--resume SID-1"), 1)
        self.assertNotIn("--model", self.calls())

    def test_finished_background_is_closed_not_busy(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "kind": "background", "state": "blocked"}])
        self.once()
        self.assertEqual((self.n("--resume SID-1"), self.n("-p --model")), (1, 0))

    def test_busy_left_alone_unless_turn_ended_or_silent(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "busy"}])
        self.once()
        self.assertEqual(self.calls(), "", "busy and the transcript fresh")
        self.append("SID-1", {"type": "assistant"}, {"type": "system", "subtype": "turn_duration"},
                    {"type": "queue-operation"})
        self.once()
        self.assertEqual(self.n("-p --model"), 1)
        self.assertIn("busy, but the turn has ended", self.dlog())
        self.box.put("two")
        self.append("SID-1", {"type": "user"})
        os.utime(self.transcript("SID-1"), (time.time() - 300,) * 2)
        self.clear_calls()
        self.once()
        self.assertEqual(self.n("-p --model"), 1)
        self.assertIn("silent for", self.dlog())

    def test_failed_message_retried_next_pass(self):
        exe = self.tmp / "claude" / "claude"
        exe.write_text('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then cat "$d/agents.json"; else '
                       'echo "$* @$PWD" >> "$d/calls"; exit 1; fi\n')
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.once()
        self.assertEqual(self.n("-p --model"), 2)
        self.assertRegex(self.dlog(), r"claude nudge failed \(claude -p exit 1\), retry on the next pass")

    def test_nobody_to_wake_tells_the_owner_once(self):
        self.wake_list("ghost")
        inbox.set_mode("lonely", "chat")
        inbox.Inbox("lonely").put("hi", via="it")
        self.box.unread(ack=True)
        self.once()
        rec = self.nrecs.recs["nobody:lonely"]
        self.assertEqual((rec["via"], rec["role"]), ("it", "lonely"))
        self.assertRegex(rec["text"], r"^✋ lonely: 1 unread .*not in the wake list.*`claude -n lonely`")
        self.assertEqual(self.n("--resume"), 0)
        self.once()
        self.assertEqual(len([c for c in self.nrecs.calls if c[:2] == ("tell", "nobody:lonely")]), 1,
                         "the same inbox lines — not repeated")
        inbox.Inbox("ghost").put("hey", via="it")
        self.once(AIMOST_WAKE_HINT="`agent open {role}`")
        self.assertRegex(self.notice("nobody:ghost"), r"no session with this name exists.*`agent open ghost`")

    def test_nobody_to_wake_notice_goes_when_the_inbox_is_read(self):
        inbox.set_mode("lonely", "chat")
        lonely = inbox.Inbox("lonely")
        lonely.put("hi", via="it")
        self.box.unread(ack=True)
        self.once()
        self.assertIn("nobody:lonely", self.nrecs.recs)
        lonely.unread(ack=True)
        self.once()
        self.assertNotIn("nobody:lonely", self.nrecs.recs)

    def test_role_served_by_a_service_is_not_woken(self):
        """A role answered by a unit reads its own inbox: no wake-up, no "nobody to wake" notice to the owner."""
        (paths.config_dir()).mkdir(parents=True, exist_ok=True)
        (paths.config_dir() / "services").write_text("# roles served by a unit\nargus systemd argus-chat.service\n")
        self.wake_list()
        inbox.set_mode("argus", "chat")
        inbox.Inbox("argus").put("hi", via="it")
        self.box.unread(ack=True)
        self.once()
        self.assertEqual(self.posted(), "")
        self.assertEqual(self.n("--resume"), 0)

    def test_no_via_no_dm(self):
        self.wake_list()
        inbox.set_mode("steward", "chat")
        self.once()
        self.assertEqual(self.posted(), "")
        self.assertIn("nobody to wake — it is not in the wake list", self.dlog())


class Policy(DispatchTest):
    """The dispatcher keeps policy only: whom to wake and when, around the adapters' commands (group 3)."""

    def registry(self, *tables):
        paths.wake_list().write_text("version = 1\n" + "".join("\n[[entry]]\n" + t + "\n" for t in tables))

    def codex_bin(self):
        exe = self.tmp / "codex-bin"
        exe.write_text('#!/bin/sh\necho "$AIMOST_ROLE $* @$PWD" >> %s/codex-calls\n' % self.tmp.as_posix())
        exe.chmod(0o755)
        os.environ["AIMOST_CODEX_BIN"] = str(exe)
        self.addCleanup(os.environ.pop, "AIMOST_CODEX_BIN", None)
        self.work = self.tmp / "cxwork"
        self.work.mkdir(exist_ok=True)
        codex_adapter._dropped_logged = False

    def codex_entry(self, role="steward", session="sess-1", extra=""):
        self.codex_bin()
        if session:
            codex_adapter.note_session(role, session)
        relaunch = "" if "relaunch" in extra else 'relaunch = "on"\n'
        return f'name = "{role}"\nadapter = "codex"\n{relaunch}args = ["-C", {json.dumps(str(self.work))}]\n{extra}'

    def codex_calls(self):
        for _ in range(100):   # a detached launch is not awaited
            if (self.tmp / "codex-calls").exists():
                break
            time.sleep(0.05)
        time.sleep(0.2)
        try:
            return (self.tmp / "codex-calls").read_text()
        except FileNotFoundError:
            return ""

    def streaks(self):
        try:
            return json.loads((paths.inbox_dir() / "wake-failures.json").read_text())
        except OSError:
            return {}

    def claude_silent(self):
        exe = self.tmp / "claude" / "claude"
        exe.write_text('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then exit 1; fi\necho "$* @$PWD" >> "$d/calls"\n')

    # ── the module and the closed launch
    def test_no_closed_launch_mechanics_left_in_dispatch(self):
        src = (Path(dispatch.__file__)).read_text()
        self.assertNotIn("customTitle", src)
        for gone in ("def session_id_of", "def session_dir", "--resume"):
            self.assertNotIn(gone, src.split("# ── wake list")[1], gone)
        self.assertNotIn("Claude Code support", src.split('from __future__')[0], "the nudge is the adapter's (6c)")
        self.assertNotIn("one role per line", src.split('from __future__')[0])

    def test_busy_path_still_nudges_after_the_turn_ended(self):
        # the busy-after-turn rule is the claude adapter's (test_adapters: Live), the nudge is still the dispatcher's
        self.registry('name = "steward"\nrelaunch = "off"')
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "busy"}])
        self.append("SID-1", {"type": "assistant"}, {"type": "system", "subtype": "turn_duration"})
        self.once()
        self.assertEqual(self.n("-p --model haiku"), 1)

    # ── the adapter's `live` for every harness (session-contract, group 6)
    def count_agents(self):
        exe = self.tmp / "claude" / "claude"
        exe.write_text('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then echo q >> "$d/agents-calls"; '
                       'cat "$d/agents.json"; else echo "$* @$PWD" >> "$d/calls"; fi\n')

    def agents_calls(self):
        try:
            return (self.tmp / "claude" / "agents-calls").read_text().count("q")
        except FileNotFoundError:
            return 0

    def test_five_roles_cost_one_agents_query_in_a_pass(self):
        self.count_agents()
        roles = ["r1", "r2", "r3", "r4", "r5"]
        self.registry(*(f'name = "{r}"\nrelaunch = "off"' for r in roles))
        for r in roles:
            self.session(r)
            inbox.Inbox(r).put("x")
        self.set_agents([{"name": r, "sessionId": "S", "status": "waiting"} for r in roles])
        self.once(AIMOST_LIVE_TTL_S="10")
        self.assertEqual(self.agents_calls(), 1)

    def test_a_silent_query_is_told_by_the_generic_hourly_line_of_the_adapter(self):
        self.claude_silent()
        self.once()
        self.once()
        self.assertEqual(self.dlog().count("adapter 'claude' live() did not answer"), 1, "once an hour, not every pass")
        self.assertNotIn("claude agents --json did not answer", self.dlog())

    def test_a_claude_live_that_raises_is_an_adapter_failure_of_its_role_only(self):
        d = self.tmp / "ad"
        d.mkdir()
        (d / "claude.py").write_text("def live(name):\n    raise RuntimeError('boom')\n")
        (d / "lv.py").write_text("def live(name):\n    return 'none'\n"
                                 "def wake(name, **kw):\n    open(%r, 'a').write(name); return ['true'], '/'\n"
                                 % str(self.tmp / "lv-calls"))
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.registry('name = "steward"\nrelaunch = "on"', 'name = "side"\nadapter = "lv"\nrelaunch = "on"')
        inbox.Inbox("side").put("x")
        self.once()
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 1)
        self.assertEqual(self.lv_calls(), ["side"], "the other harness goes on")
        self.assertRegex(self.dlog(), r"wake steward — adapter 'claude' live\(\) raised RuntimeError: boom")

    def test_the_dispatcher_holds_no_claude_liveness(self):
        src = Path(dispatch.__file__).read_text()
        for gone in ("own_list", "def _resolve_busy", "turn_ended", 'aname == "claude"'):
            self.assertNotIn(gone, src, gone)

    # ── relaunch
    def test_relaunch_off_closed_launches_nothing_and_dms_nobody(self):
        self.registry('name = "steward"\nrelaunch = "off"')
        self.box.put("two", via="chan9")
        with mock.patch.object(adapters, "hint_of") as hint:
            self.once()
            self.once()
        self.assertEqual((self.n("--resume"), self.posted()), (0, ""))
        hint.assert_not_called()      # the hint is not asked of the adapter
        self.assertEqual(self.dlog().count("relaunch is off"), 1, "the leave-alone is named once an hour, not every pass")
        os.utime(paths.inbox_dir() / "steward.relaunch-log", (time.time() - 7200,) * 2)
        self.once()
        self.assertEqual(self.dlog().count("relaunch is off"), 2)
        self.assertNotIn("nobody to wake", self.dlog())

    def test_relaunch_off_still_nudges_a_live_idle_session(self):
        self.registry('name = "steward"\nrelaunch = "off"')
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual((self.n("-p --model haiku"), self.n("--resume")), (1, 0))

    def test_relaunch_warn_tells_once_per_batch_and_never_by_timer(self):
        self.registry('name = "steward"')       # absent = warn
        self.box.put("two", via="chan9")
        self.once()
        self.assertEqual(self.n("--resume"), 0)
        told = lambda: len([c for c in self.nrecs.calls if c[:2] == ("tell", "nobody:steward")])
        self.assertEqual(told(), 1)
        self.assertIn("`claude -n steward`", self.notice("nobody:steward"))
        for _ in range(3):
            self.once(AIMOST_RESUME_RETRY_S="0")
        self.assertEqual(told(), 1, "a timer never repeats the telling")
        self.assertEqual(self.n("--resume"), 0)
        self.box.put("three", via="chan9")
        self.once()
        self.assertEqual(told(), 2, "a new batch of events edits the same notice")
        self.assertEqual(list(self.nrecs.recs), ["nobody:steward"], "one notice, not a second DM")

    def test_relaunch_warn_does_not_resume_after_a_message_wake_ended(self):
        self.registry('name = "steward"')
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.set_agents([])
        self.once(AIMOST_RESUME_RETRY_S="0")
        self.assertEqual(self.n("--resume"), 0)

    def test_relaunch_on_resumes(self):
        self.registry('name = "steward"\nrelaunch = "on"')
        self.once()
        self.assertEqual(self.n("--resume SID-1"), 1)
        self.assertEqual(self.posted(), "")

    # ── the installation's default relaunch (AIMOST_DEFAULT_RELAUNCH)
    def two_closed(self):
        """steward (relaunch = "warn", its own) and side (none), both closed with unread events."""
        self.registry('name = "steward"\nrelaunch = "warn"', 'name = "side"')
        self.box.put("two", via="chan9")
        self.session("side", sid="SID-2")
        inbox.Inbox("side").put("x", sender="owner1", via="chan9")

    def test_default_relaunch_on_resumes_an_entry_with_no_relaunch_only(self):
        self.two_closed()
        self.once(AIMOST_DEFAULT_RELAUNCH="on")
        self.assertEqual((self.n("--resume SID-2"), self.n("--resume SID-1")), (1, 0))
        self.assertIn("claude -n steward", self.notice("nobody:steward"),
                      "the entry's own warn tells the owner with the start hint")
        self.assertNotIn("nobody:side", self.nrecs.recs)

    def test_an_entrys_own_off_wins_over_the_default_relaunch(self):
        self.registry('name = "steward"\nrelaunch = "off"')
        self.box.put("two", via="chan9")
        self.once(AIMOST_DEFAULT_RELAUNCH="on")
        self.assertEqual((self.n("--resume"), self.posted()), (0, ""))
        self.assertIn("relaunch is off", self.dlog())

    def test_default_relaunch_off_leaves_an_entry_with_none_alone(self):
        self.registry('name = "steward"')
        self.box.put("two", via="chan9")
        self.once(AIMOST_DEFAULT_RELAUNCH="off")
        self.assertEqual((self.n("--resume"), self.posted()), (0, ""))

    def test_default_relaunch_never_launches_an_unlisted_role(self):
        self.registry('name = "steward"')
        self.session("ghost", sid="SID-9")
        inbox.Inbox("ghost").put("x", sender="owner1", via="chan9")
        inbox.set_mode("ghost", "chat")
        self.once(AIMOST_DEFAULT_RELAUNCH="on")
        self.assertEqual(self.n("--resume SID-9"), 0)
        self.assertIn("claude -n ghost", self.notice("nobody:ghost"), "told, not launched")

    def test_without_the_default_an_absent_relaunch_is_warn(self):
        self.two_closed()
        self.once()
        self.assertEqual(self.n("--resume"), 0)
        self.assertIn("claude -n side", self.notices_text())

    # ── a silent live-session query
    def test_a_silent_query_leaves_only_that_harness_roles(self):
        self.claude_silent()
        out = self.tmp / "cmd.out"
        self.registry('name = "steward"\nrelaunch = "on"',
                      f'name = "boxer"\ncmd = {json.dumps(TOUCH + [str(out)])}',
                      self.codex_entry("coder"))
        inbox.Inbox("boxer").put("x")
        inbox.Inbox("coder").put("x")
        self.once()          # does not abort
        self.assertTrue(out.exists(), "the cmd wake ran")
        self.assertIn("coder exec -C", self.codex_calls())
        self.assertEqual(self.calls(), "", "no Claude role resumed blind")
        self.assertIn("did not answer", self.dlog())
        self.assertNotIn("nobody to wake", self.dlog())

    def test_a_silent_query_leaves_an_unregistered_role_alone_too(self):
        self.claude_silent()
        self.wake_list()
        inbox.set_mode("steward", "chat")
        self.box.put("two", via="chan9")
        self.once()
        self.assertEqual((self.calls(), self.posted()), ("", ""))

    # ── fire-and-forget
    def test_a_fire_and_forget_role_fires_once_per_batch_not_by_the_floor(self):
        d = self.tmp / "ffad"
        d.mkdir()
        calls = self.tmp / "ff-calls"
        (d / "ff.py").write_text("def wake(name, **kw):\n    with open(%r, 'a') as f:\n        f.write('woke\\n')\n"
                                 "    return ['true'], '/'\n" % str(calls))
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)
        self.registry('name = "steward"\nadapter = "ff"')
        self.once()
        for _ in range(20):
            if calls.exists():
                break
            time.sleep(0.05)
        self.assertEqual(calls.read_text().count("woke"), 1)
        for _ in range(3):
            self.once(AIMOST_RESUME_RETRY_S="0")
        self.assertEqual(calls.read_text().count("woke"), 1, "no re-fire by the 15-minute floor")
        self.box.put("again")
        self.once()
        for _ in range(20):
            if calls.read_text().count("woke") > 1:
                break
            time.sleep(0.05)
        self.assertEqual(calls.read_text().count("woke"), 2)

    def test_the_resume_floor_stays_for_a_harness_that_reports_its_end(self):
        self.registry('name = "steward"\nrelaunch = "on"')
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.set_agents([])
        self.once()
        self.assertEqual(self.n("--resume"), 1)
        self.once()
        self.assertEqual(self.n("--resume"), 1, "a repeated resume — not at once")
        self.once(AIMOST_RESUME_RETRY_S="0")
        self.assertEqual(self.n("--resume"), 2)

    def test_a_fire_and_forget_not_read_feeds_the_streak_and_a_resume_never_does(self):
        self.registry(self.codex_entry("steward"))
        self.once()
        self.codex_calls()
        self.assertIn("steward.verify", " ".join(x.name for x in paths.inbox_dir().iterdir()))
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.assertIn("NOT read within", self.dlog())
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 1)
        self.box.unread(ack=True)     # a read one ends it
        self.box.put("again")
        self.once()
        self.codex_calls()
        self.box.unread(ack=True)
        self.once()
        self.assertNotIn("steward" + SEP + "adapter", self.streaks())
        # a Claude resume that never lands: logged, the streak stays out
        self.registry('name = "steward"\nrelaunch = "on"')
        self.box.put("more")
        self.once()
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.assertIn("NOT read within", self.dlog().splitlines()[-1])
        self.assertEqual(self.streaks(), {}, "a NOT-read resume leaves every streak key untouched")

    def test_a_detached_launch_is_a_transient_unit_with_the_same_memory_cap(self):
        with mock.patch.object(dispatch, "_scope_available", return_value=True), \
                mock.patch.object(dispatch.subprocess, "run") as run:
            run.return_value.returncode = 0
            self.assertEqual(dispatch.wake_detached("r1", ["codex", "exec"], "/srv/x"), 0)
        argv = run.call_args[0][0]
        self.assertEqual(argv[:3], ["systemd-run", "--user", "--quiet"])
        self.assertNotIn("--scope", argv)
        self.assertIn("MemoryMax=4G", argv)
        self.assertIn("--working-directory=/srv/x", argv)
        self.assertEqual(argv[argv.index("--") + 1:], ["codex", "exec"])
        self.assertEqual(run.call_args[1].get("timeout"), 30, "the hand-off alone is bounded, the launch is not awaited")
        self.assertIn("--setenv=AIMOST_ROLE=r1", argv)

    def test_a_detached_launch_that_cannot_start_is_a_failure_retried_next_pass(self):
        self.registry(self.codex_entry("steward"))
        with mock.patch.object(dispatch, "wake_detached", return_value=127):
            self.once()
            self.once()
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 2)
        self.assertIn("failed to start", self.dlog())

    # ── nobody to wake, asked of the adapter
    def test_nobody_to_wake_asks_the_adapter_and_the_owner_hint_wins(self):
        self.registry(self.codex_entry("steward", session=""))
        self.box.put("two", via="chan9")
        self.once()
        self.assertFalse((self.tmp / "codex-calls").exists())
        rec = self.nrecs.recs["nobody:steward"]
        self.assertEqual((rec["via"], rec["role"]), ("chan9", "steward"))
        self.assertRegex(rec["text"], r"nobody to wake — no session with this name exists")
        self.box.put("three", via="chan9")
        self.once(AIMOST_WAKE_HINT="`agent open {role}`")
        self.assertIn("`agent open steward`", self.notice("nobody:steward"))
        self.assertEqual(len([c for c in self.nrecs.calls if c[:2] == ("tell", "nobody:steward")]), 2,
                         "the new batch edits the same notice")

    def test_a_broken_adapter_feeds_the_streak_and_the_pass_goes_on(self):
        d = self.tmp / "ad"
        d.mkdir()
        (d / "bad.py").write_text("raise RuntimeError('x')\n")
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.registry('name = "steward"\nadapter = "bad"', 'name = "side"\nrelaunch = "on"')
        self.session("side", sid="SID-2")
        inbox.Inbox("side").put("x")
        self.once()
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 1)
        self.assertEqual(self.n("--resume SID-2"), 1)

    def test_a_third_party_liveness_harness_is_not_launched_over_a_live_session(self):
        d = self.tmp / "ad"
        d.mkdir()
        (d / "lv.py").write_text("def live(name):\n    return LIVE[0]\nLIVE=['idle']\n"
                                 "def wake(name, **kw):\n    open(%r, 'a').write('x'); return ['true'], '/'\n"
                                 % str(self.tmp / "lv-calls"))
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)
        self.registry('name = "steward"\nadapter = "lv"\nrelaunch = "on"')
        self.once()
        self.assertFalse((self.tmp / "lv-calls").exists(), "live: nothing to launch")

    def lv_adapter(self, live_body, name="lv"):
        d = self.tmp / "ad"
        d.mkdir(exist_ok=True)
        (d / f"{name}.py").write_text(
            f"def live(name):\n{live_body}\n"
            "def wake(name, **kw):\n    open(%r, 'a').write(name + '\\n'); return ['true'], '/'\n"
            % str(self.tmp / f"{name}-calls"))
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)

    def lv_calls(self, name="lv"):
        try:
            return (self.tmp / f"{name}-calls").read_text().split()
        except FileNotFoundError:
            return []

    def test_a_third_party_silent_query_leaves_only_its_role(self):
        self.lv_adapter("    return None")
        self.registry('name = "steward"\nadapter = "lv"\nrelaunch = "on"', 'name = "side"\nrelaunch = "on"')
        self.session("side", sid="SID-2")
        inbox.Inbox("side").put("x")
        self.once()
        self.assertEqual(self.lv_calls(), [], "the silent role is not launched")
        self.assertEqual(self.n("--resume SID-2"), 1, "the other role still gets woken")
        self.assertRegex(self.dlog(), r"wake steward — adapter 'lv' live\(\) did not answer")
        self.assertEqual(self.streaks(), {}, "an unanswered query is not a failure")

    def test_a_third_party_live_that_raises_is_logged_fed_and_isolated(self):
        self.lv_adapter("    raise RuntimeError('boom')")
        self.registry('name = "steward"\nadapter = "lv"\nrelaunch = "on"', 'name = "side"\nrelaunch = "on"')
        self.session("side", sid="SID-2")
        self.box.put("two", via="chan9")
        inbox.Inbox("side").put("first")
        for _ in range(6):
            self.once()
            inbox.Inbox("side").put("again")
        self.assertEqual(self.lv_calls(), [])
        self.assertRegex(self.dlog(), r"wake steward — adapter 'lv' live\(\) raised RuntimeError: boom")
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 6)
        self.assertEqual(self.notice("alert:steward:adapter").count("in a row"), 1,
                         "the fifth failure alerts the owner once")
        self.assertEqual(self.n("--resume SID-2"), 6, "the other role is woken on every pass")

    def test_a_third_party_live_that_hangs_is_bounded(self):
        self.lv_adapter("    import time; time.sleep(30)")
        self.registry('name = "steward"\nadapter = "lv"\nrelaunch = "on"')
        t = time.time()
        self.once(AIMOST_WAKE_TIMEOUT_S="1")
        self.assertLess(time.time() - t, 10)
        self.assertRegex(self.dlog(), r"live\(\) did not return within 1 s")
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 1)

    # ── a re-armed verdict is not lost
    def test_every_launch_gets_its_verdict_when_events_outpace_the_window(self):
        self.registry(self.codex_entry("steward"))
        for i in range(4):          # a new event before each 300 s window ends; the session never reads
            self.once()
            self.codex_calls()
            self.box.put(f"e{i}")
        self.once()
        self.assertEqual(self.codex_calls().count("resume sess-1"), 5)
        self.assertEqual(self.dlog().count("NOT read"), 4)
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 4)
        self.assertNotIn("steward — read within", self.dlog())

    def test_a_read_launch_survives_a_rearm_as_read(self):
        self.registry(self.codex_entry("steward"))
        self.once()
        self.codex_calls()
        self.box.unread(ack=True)
        self.box.put("again")
        self.once()
        self.assertEqual(self.dlog().count("steward — read within"), 1)
        self.assertNotIn("NOT read", self.dlog())

    # ── the launch of a liveness adapter is bounded
    def test_a_synchronous_launch_that_never_returns_does_not_stall_the_pass(self):
        d = self.tmp / "ad"
        d.mkdir()
        (d / "lv.py").write_text("def live(name):\n    return 'none'\n"
                                 "def wake(name, **kw):\n    return %r, '/'\n" % [sys.executable, "-c", "import time; time.sleep(60)"])
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)
        self.registry('name = "steward"\nadapter = "lv"\nrelaunch = "on"')
        t = time.time()
        self.once(AIMOST_WAKE_TIMEOUT_S="1")
        self.assertLess(time.time() - t, 10)
        self.assertRegex(self.dlog(), r"wake steward — resume \(lv\) timed out after 1 s")
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 1)

    def test_a_wake_that_hangs_is_bounded(self):
        d = self.tmp / "ad"
        d.mkdir()
        (d / "hang.py").write_text("def wake(name, **kw):\n    import time; time.sleep(30)\n")
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)
        self.registry('name = "steward"\nadapter = "hang"')
        t = time.time()
        self.once(AIMOST_WAKE_TIMEOUT_S="1")
        self.assertLess(time.time() - t, 10)
        self.assertRegex(self.dlog(), r"wake\(\) did not return within 1 s")
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 1)

    # ── one module decides policy and launch
    def test_the_loaded_module_is_the_one_launched(self):
        self.registry('name = "steward"\nrelaunch = "on"')
        real = adapters.load
        with mock.patch.object(adapters, "load", side_effect=real) as ld, \
                mock.patch.object(dispatch, "_session_list", return_value=[]):   # the pass-level list loads it too
            self.once()
        self.assertEqual([c[0][0] for c in ld.call_args_list].count("claude"), 1)

    def test_a_broken_adapter_with_relaunch_off_runs_nothing_and_counts_nothing(self):
        d = self.tmp / "ad"
        d.mkdir()
        (d / "bad.py").write_text("raise RuntimeError('x')\n")
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)
        self.registry('name = "steward"\nadapter = "bad"\nrelaunch = "off"')
        for _ in range(3):
            self.once()
        self.assertEqual(self.streaks(), {})
        self.assertIn("relaunch is off", self.dlog())

    # ── the detached hand-off
    def test_a_detached_unit_and_the_fallback_get_the_same_environment(self):
        with mock.patch.dict(os.environ, {"PYTHONPATH": "/opt/aimost/src", "AIMOST_STATE": "/s", "SECRET_KEY": "k",
                                          "AIMOST_LAUNCH_ENV": "listed"}):
            with mock.patch.object(dispatch, "_scope_available", return_value=True), \
                    mock.patch.object(dispatch.subprocess, "run") as run:
                run.return_value.returncode = 0
                dispatch.wake_detached("r1", ["codex"], "/srv/x")
            argv = run.call_args[0][0]
            with mock.patch.object(dispatch, "_scope_available", return_value=False), \
                    mock.patch.object(dispatch.subprocess, "Popen") as po:
                dispatch.wake_detached("r1", ["codex"], "/srv/x")
            fb = po.call_args[1]["env"]
        setenv = {a[len("--setenv="):].split("=", 1)[0]: a[len("--setenv="):].split("=", 1)[1] for a in argv if a.startswith("--setenv=")}
        for k in ("PYTHONPATH", "AIMOST_STATE", "PATH"):
            self.assertIn(k, setenv)
            self.assertIn(k, fb)
        self.assertEqual((setenv["AIMOST_ROLE"], fb["AIMOST_ROLE"]), ("r1", "r1"))
        self.assertNotIn("SECRET_KEY", setenv)
        self.assertNotIn("SECRET_KEY", fb)

    def test_a_timed_out_hand_off_is_not_launched_a_second_time(self):
        self.registry(self.codex_entry("steward"))
        with mock.patch.object(dispatch, "wake_detached", return_value=124) as wd:
            self.once()
            self.once()
            self.box.put("two")
            self.once()
        self.assertEqual(wd.call_count, 2, "once per batch, no retry of an unknown hand-off")
        self.assertIn("steward.verify", " ".join(x.name for x in paths.inbox_dir().iterdir()))

    # ── a bug in one role
    def test_a_bug_in_one_role_is_logged_fed_and_throttled(self):
        self.registry('name = "steward"\nrelaunch = "on"')
        with mock.patch.object(adapters, "attempt", side_effect=RuntimeError("bug")):
            self.once(AIMOST_WAKE_MIN_S="120")
            self.once(AIMOST_WAKE_MIN_S="120")
            self.once(AIMOST_WAKE_MIN_S="120")
        self.assertEqual(self.dlog().count("failed — RuntimeError: bug"), 1, "the floor throttles the repeat")
        self.assertEqual(self.streaks()["steward" + SEP + "internal"]["streak"], 1)

    # ── the registry's own alerts
    def unknown_registry(self):
        paths.wake_list().write_text('version = 1\n\n[[entry]]\nname = "steward"\nsandbox = "x"\n')

    def test_an_unsent_unknown_field_dm_is_retried_not_forgotten(self):
        self.unknown_registry()
        with mock.patch.object(dispatch, "_dm_owner", return_value=False) as dm:
            self.once()
        self.assertEqual(dm.call_count, 1)
        self.assertEqual(json.loads((paths.inbox_dir() / "registry-unknown.json").read_text())["dm"], [])
        st = paths.inbox_dir() / "registry-unknown.json"
        d = json.loads(st.read_text())
        d["tried"] = {"steward": 1}
        st.write_text(json.dumps(d))
        with mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.once()
            self.once()
        self.assertEqual(dm.call_count, 1, "the retry goes out and is then remembered")
        self.assertEqual(json.loads(st.read_text())["dm"], ["steward"])

    def test_the_unknown_state_is_written_only_when_it_changes(self):
        self.unknown_registry()
        with mock.patch.object(dispatch, "_dm_owner", return_value=True):
            self.once()
            st = paths.inbox_dir() / "registry-unknown.json"
            m = st.stat().st_mtime_ns
            time.sleep(0.02)
            self.once()
        self.assertEqual(st.stat().st_mtime_ns, m)
        self.assertEqual([p.name for p in paths.inbox_dir().glob("registry-unknown.json*")], ["registry-unknown.json"])

    def test_an_unsent_unreadable_registry_dm_is_retried(self):
        paths.wake_list().write_text("version = 1\n[[entry]\n")
        with mock.patch.object(dispatch, "_dm_owner", return_value=False) as dm:
            self.once()
            self.once()
        self.assertEqual(dm.call_count, 1, "a failed DM is retried only after a pause, not every pass")
        self.assertEqual(self.dlog().count("ALERT"), 1)
        f = paths.inbox_dir() / "registry-alert.json"
        d = json.loads(f.read_text())
        self.assertFalse(d["sent"])
        d["tried"] = 1
        f.write_text(json.dumps(d))
        with mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.once()
            self.once()
        self.assertEqual(dm.call_count, 1)
        self.assertEqual(self.dlog().count("ALERT"), 1)

    def test_a_registry_that_does_not_load_sends_no_per_role_dm(self):
        paths.wake_list().write_text("version = 1\n[[entry]\n")
        self.session("other", sid="SID-2")
        inbox.Inbox("other").put("hello", via="chan9")
        self.box.put("two", via="chan9")
        inbox.set_mode("other", "chat")
        inbox.set_mode("steward", "chat")
        with mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.once()
        self.assertEqual(dm.call_count, 1, "one owner-level signal")
        self.assertNotIn("not in the wake list", self.dlog())
        self.assertEqual(self.posted(), "", "no per-role DM")

    # ── the knob is taught
    def test_the_claude_hint_and_the_warn_dm_teach_the_relaunch_knob(self):
        self.assertIn("aimost wake add steward --relaunch on", adapters.load("claude").hint("steward"))
        self.registry('name = "steward"')
        self.box.put("two", via="chan9")
        self.once()
        self.assertIn("aimost wake add steward --relaunch on", self.notice("nobody:steward"))


class DetachedWake(DispatchTest):
    """A liveness adapter that declares ``WAKE_DETACHED`` (spec: delivery — "A closed mcode role is woken over the
    agent-client protocol", scenario "the dispatcher does not wait for the worker")."""

    SLEEP = 1.0
    streaks = Policy.streaks

    def setUp(self):
        super().setUp()
        self.dir = self.tmp / "adapters"
        self.dir.mkdir()
        os.environ["AIMOST_ADAPTERS_DIR"] = str(self.dir)
        self.out = self.tmp / "det.out"
        code = 'import sys, time; time.sleep(%r); open(sys.argv[1], "a").write("ok\\n")' % self.SLEEP
        (self.dir / "det.py").write_text(
            "NAME = 'det'\n"
            "WAKE_DETACHED = True\n"
            "def live(name):\n"
            "    return 'none'\n"
            "def wake(name, *, model, args, flags, unread):\n"
            "    return [%r, '-c', %r, %r], '/'\n"
            % (sys.executable, code, str(self.out)))
        self.wake_list("version = 1", "", "[[entry]]", 'name = "steward"', 'adapter = "det"', 'relaunch = "on"')

    def outs(self) -> int:
        try:
            return len(self.out.read_text().splitlines())
        except OSError:
            return 0

    def wait_outs(self, n: int, timeout: float = 10.0) -> int:
        deadline = time.time() + timeout
        while time.time() < deadline and self.outs() < n:
            time.sleep(0.05)
        return self.outs()

    def woke(self) -> list:
        return (paths.inbox_dir() / "steward.woke").read_text().split()

    def verify_mode(self) -> str:
        v = (paths.inbox_dir() / "steward.verify").read_text().split()
        return v[2] if len(v) > 2 else ""

    def test_the_launch_is_detached_and_the_cursor_decides(self):
        t = time.time()
        self.once()
        self.assertLess(time.time() - t, self.SLEEP * 0.8, "the pass returns before the worker ends")
        self.assertEqual(self.outs(), 0, "the command still runs when the pass has returned")
        self.assertEqual(self.woke()[2], "resume", "a detached launch of a liveness adapter keeps the resume floor")
        self.assertEqual(self.verify_mode(), "adapter:det")
        self.assertIn("det launched detached", self.dlog())
        self.assertEqual(self.wait_outs(1), 1, "the launch did run detached")
        self.once(AIMOST_WAKE_VERIFY_S="0")   # the cursor has not moved: an adapter failure of the role
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 1)
        self.assertIn("NOT read within", self.dlog())

    def test_an_unread_batch_is_resumed_only_after_the_floor(self):
        self.once()
        self.assertEqual(self.wait_outs(1), 1)
        self.once()                              # the cursor stays unread: no re-fire before AIMOST_RESUME_RETRY_S
        self.assertEqual(self.wait_outs(1, timeout=0.5), 1)
        self.once(AIMOST_RESUME_RETRY_S="0")     # the floor passed: another launch
        self.assertEqual(self.wait_outs(2), 2)

    def test_a_detached_resume_that_died_is_caught_by_settle(self):
        self.once()
        settle = paths.inbox_dir() / "steward.settle"
        self.assertTrue(settle.exists(), "a detached wake of a liveness adapter arms the settle check")
        self.assertEqual(settle.read_text().split()[2], "det")
        self.assertEqual(self.wait_outs(1), 1)
        self.once(AIMOST_WAKE_SETTLE_S="0")
        self.assertIn("resume (det) did not start", self.dlog())
        self.assertEqual(self.streaks()["steward" + SEP + "resume"]["streak"], 1)
        self.assertNotIn("steward" + SEP + "adapter", self.streaks(),
                         "the settle verdict stands for the window's: no adapter streak")


class CodexWake(DispatchTest):
    """delivery: "Codex uses the same inboxes" — a resume refused because another process holds the session."""

    registry, codex_bin, codex_calls, streaks = Policy.registry, Policy.codex_bin, Policy.codex_calls, Policy.streaks

    def codex_entry(self, role="steward", session="sess-1", extra=""):
        return Policy.codex_entry(self, role, session, extra)

    def held_codex(self, message):
        self.codex_entry("steward")
        exe = self.tmp / "codex-bin"
        exe.write_text('#!/bin/sh\necho "$AIMOST_ROLE $* @$PWD" >> %s/codex-calls\necho "%s" >&2\nexit 1\n'
                       % (self.tmp.as_posix(), message))
        exe.chmod(0o755)

    def test_an_active_writer_is_a_live_session(self):
        self.registry(self.codex_entry("steward"))
        self.held_codex("Error: thread sess-1 already has an active writer")
        self.once()
        self.assertIn("resume sess-1", self.codex_calls())
        self.once(AIMOST_WAKE_VERIFY_S="0")
        log = self.dlog()
        self.assertEqual(log.count("held by another process"), 1, log)
        self.assertIn("sess-1", log.splitlines()[-1])
        self.assertNotIn("NOT read within", log)
        self.assertNotIn("steward" + SEP + "adapter", self.streaks(), "no wake failure is counted")
        self.assertEqual(self.box.count(), 1, "the event stays unread")

    def test_another_refusal_still_counts(self):
        self.registry(self.codex_entry("steward"))
        self.held_codex("Error: model not found")
        self.once()
        self.codex_calls()
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.assertIn("NOT read within", self.dlog())
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 1)

    def test_a_held_note_of_an_earlier_wake_is_not_reused(self):
        self.registry(self.codex_entry("steward"))
        self.held_codex("Error: thread sess-1 already has an active writer")
        self.once()
        self.codex_calls()
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.codex_bin()                                      # the session is free now, but the launch reads nothing
        (self.tmp / "codex-calls").unlink()
        self.box.put("again")
        self.once()
        self.codex_calls()
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.assertEqual(self.streaks()["steward" + SEP + "adapter"]["streak"], 1)

    def codex_live(self, sid="sess-1", state="idle"):
        """A held writer lock and a rollout tail for the role's session in the fake CODEX_HOME."""
        from aimost import oslock
        home = self.tmp / "codex-home"
        (home / "thread-writer-locks").mkdir(parents=True, exist_ok=True)
        day = home / "sessions" / "2026" / "12" / "20"
        day.mkdir(parents=True, exist_ok=True)
        os.environ["CODEX_HOME"] = str(home)
        self.addCleanup(os.environ.pop, "CODEX_HOME", None)
        f = open(home / "thread-writer-locks" / f"{sid}.lock", "a+")
        oslock.flock(f, oslock.LOCK_EX | oslock.LOCK_NB)
        self.addCleanup(f.close)
        events = ["task_started", "task_complete"] if state == "idle" else ["task_started"]
        (day / f"rollout-2026-12-20T00-00-00-{sid}.jsonl").write_text(
            "\n".join(json.dumps({"type": "event_msg", "payload": {"type": e}}) for e in events) + "\n")

    def test_a_live_idle_codex_session_is_nudged_through_its_queue(self):
        self.registry(self.codex_entry("steward"))
        self.codex_live("sess-1", "idle")
        self.once()
        calls = self.codex_calls()
        self.assertIn("queue --thread sess-1 --message", calls)
        self.assertIn("aimost inbox unread steward --ack", calls)
        self.assertNotIn("resume sess-1", calls)
        self.assertIn("wake steward (1) — message", self.dlog())
        self.box.unread(ack=True)
        self.once()
        self.assertIn("wake steward — read within", self.dlog())
        self.assertIn("(message)", self.dlog())

    def test_a_live_busy_codex_session_is_left_to_its_hooks(self):
        self.registry(self.codex_entry("steward"))
        self.codex_live("sess-1", "busy")
        self.once()
        self.assertFalse((self.tmp / "codex-calls").exists(), "a busy session gets neither a nudge nor a resume")
        log = paths.inbox_dir() / "dispatch.log"
        self.assertNotIn("did not answer", log.read_text() if log.exists() else "",
                         "the session was seen busy, not unreadable")


class NudgeContract(DispatchTest):
    """Group 6c: the nudge is a capability of the harness — the dispatcher asks the role's adapter's ``nudge`` for any
    harness, keeps the streaks, the floors and the cursor verdict, and runs no courier and no ``claude`` for a role of
    another adapter."""

    NX = ("def live(name):\n    return LIVE\nLIVE = 'idle'\n"
          "def nudge(name, text, *, fallback=False):\n"
          "    open(%(calls)r, 'a').write(f'{name}|{fallback}|{text}\\n')\n"
          "    v = open(%(dir)r + '/v-' + str(fallback)).read().split(None, 1)\n"
          "    return v[0] if len(v) == 1 else (v[0], v[1])\n")
    NOFB = ("def live(name):\n    return 'idle'\n"
            "def nudge(name, text):\n    open(%(calls)r, 'a').write(f'{name}|{text}\\n')\n    return 'fault'\n")
    NONUDGE = ("def live(name):\n    return 'idle'\n"
               "def wake(name, **kw):\n    open(%(calls)r, 'a').write('woke\\n'); return ['true'], '/'\n")

    def registry(self, *tables):
        paths.wake_list().write_text("version = 1\n" + "".join("\n[[entry]]\n" + t + "\n" for t in tables))

    def install(self, body=None, verdict="ok", fallback_verdict="ok"):
        d = self.tmp / "nxad"
        d.mkdir(exist_ok=True)
        (d / "nx.py").write_text((body or self.NX) % {"calls": str(self.tmp / "nx-calls"), "dir": str(d)})
        (d / "v-False").write_text(verdict)
        (d / "v-True").write_text(fallback_verdict)
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)
        self.registry('name = "steward"\nadapter = "nx"\nrelaunch = "on"')

    def nx_calls(self):
        try:
            return (self.tmp / "nx-calls").read_text().splitlines()
        except FileNotFoundError:
            return []

    def streaks(self):
        try:
            return json.loads((paths.inbox_dir() / "wake-failures.json").read_text())
        except OSError:
            return {}

    def streak(self, kind):
        return (self.streaks().get("steward" + SEP + kind) or {}).get("streak", 0)

    def recs(self, *codes):
        return [r for r in trace.read_all() if not codes or r["code"] in codes]

    def test_a_live_role_of_another_adapter_is_nudged_by_its_own_nudge(self):
        self.install()
        self.once()
        self.assertEqual(self.nx_calls(),
                         [f"steward|False|{turn_origin.WAKE_PREFIX} steward: 1 new in inbox — /inbox"])
        self.assertEqual((self.calls(), wakecourier.alive()), ("", False), "no claude run, no courier")
        self.assertIn("wake steward (1) — message", self.dlog())
        self.assertEqual(self.streaks(), {})

    def test_the_sent_wake_record_carries_the_adapters_name(self):
        self.install()
        self.once()
        (r,) = self.recs("wake-sent")
        self.assertEqual(r["data"], {"kind": "message", "adapter": "nx", "result": "ok"})

    def test_a_target_verdict_is_a_p_failure_and_nothing_else_runs(self):
        self.install(verdict="target no such session here")
        self.once()
        self.assertEqual(self.nx_calls(), [f"steward|False|{turn_origin.WAKE_PREFIX} steward: 1 new in inbox — /inbox"],
                         "no second call after a target")
        self.assertEqual((self.streak("-p"), self.streak("courier")), (1, 0))
        self.assertRegex(self.dlog(), r"wake steward \(1\) — nx nudge failed \(no such session here\)")
        self.assertEqual(self.calls(), "")
        (r,) = self.recs("wake-sent")
        self.assertEqual((r["data"]["adapter"], r["data"]["result"]), ("nx", "failed"))

    def test_a_fault_is_a_courier_failure_and_the_fallback_is_asked(self):
        self.install(verdict="fault the way is broken", fallback_verdict="ok")
        self.once()
        self.assertEqual([c.split("|")[1] for c in self.nx_calls()], ["False", "True"])
        self.assertEqual((self.streak("courier"), self.streak("-p")), (1, 0))
        self.assertIn("wake steward (1) — message", self.dlog())

    def test_a_fault_then_a_failed_fallback_counts_both_kinds(self):
        self.install(verdict="fault", fallback_verdict="target gone")
        self.once()
        self.assertEqual((self.streak("courier"), self.streak("-p")), (1, 1))

    def test_a_fault_of_an_adapter_whose_nudge_takes_no_fallback_is_asked_once(self):
        self.install(self.NOFB)
        self.once()
        self.assertEqual(len(self.nx_calls()), 1)
        self.assertEqual((self.streak("courier"), self.streak("-p")), (1, 0))
        self.once()
        self.assertEqual(len(self.nx_calls()), 2, "retried on the next pass")

    def test_the_note_of_a_fault_reaches_the_owner_in_the_courier_alert(self):
        self.install(verdict="fault after the nx change 1 -> 2", fallback_verdict="ok")
        for _ in range(5):
            self.box.put("more", via="chan9")
            self.once()
        self.assertRegex(self.notice("alert:steward:courier"), r"nx.*\(courier\).*After the nx change 1 -> 2")
        self.assertEqual(self.notice("alert:steward:courier").count("in a row"), 1)

    def test_a_live_session_of_an_adapter_without_nudge_is_left_to_its_hooks(self):
        # cannot be red on the old code: the old seam also skipped every adapter but claude
        self.install(self.NONUDGE)
        self.once()
        self.assertEqual((self.nx_calls(), self.calls(), self.streaks()), (["woke"][:0], "", {}))
        self.assertFalse((self.box.dir / "steward.woke").exists(), "nothing was sent, no wake floor stamped")
        self.assertEqual(self.recs("wake-sent"), [])

    def test_the_cursor_not_the_adapters_verdict_decides_read(self):
        self.install(verdict="ok")
        self.once()
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.assertRegex(self.dlog(), r"wake steward — NOT read within \d+ s \(message\)")
        self.assertNotIn("crossSessionInbound", self.dlog(), "another harness's gate is not named for it")
        self.assertEqual(self.recs("wake-verdict")[-1]["data"]["result"], "not-read", "'ok' is not 'read'")
        self.box.put("again", via="chan9")
        self.once()
        self.box.unread(ack=True)
        self.once(AIMOST_WAKE_VERIFY_S="0")
        self.assertRegex(self.dlog(), r"wake steward — read within \d+ s \(message\)")
        self.assertEqual(self.recs("wake-verdict")[-1]["data"]["result"], "read")

    def test_an_adapter_that_raises_in_nudge_is_an_adapter_failure_of_its_role(self):
        self.install("def live(name):\n    return 'idle'\ndef nudge(name, text):\n    raise RuntimeError('boom')\n")
        self.once()
        self.assertEqual(self.streak("adapter"), 1)
        self.assertRegex(self.dlog(), r"wake steward — adapter 'nx' nudge\(\) raised RuntimeError: boom")

    def test_the_dispatcher_runs_no_courier_and_names_no_harness_program(self):
        src = Path(dispatch.__file__).read_text()
        for gone in ("wakecourier", "_BRIDGE_NUDGES", "_courier_wake", "_version_change", "SendMessage",
                     "crossSessionInbound", "AIMOST_WAKE_COURIER", "AIMOST_WAKE_MODEL"):
            self.assertNotIn(gone, src, gone)

    def test_an_adapter_without_wake_has_nobody_to_wake_with_its_hint(self):
        d = self.tmp / "nxad"
        d.mkdir()
        (d / "nw.py").write_text("def live(name):\n    return 'none'\ndef hint(name):\n    return 'open ' + name + ' by hand'\n")
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.addCleanup(os.environ.pop, "AIMOST_ADAPTERS_DIR", None)
        self.registry('name = "steward"\nadapter = "nw"\nrelaunch = "on"')
        self.box.put("two", via="chan9")
        self.once()
        self.assertRegex(self.notice("nobody:steward"), r"nobody to wake.*open steward by hand")
        self.assertEqual(self.streaks(), {}, "a missing wake is a shape, not a failure")


class OwnCommand(DispatchTest):
    def test_cmd_line_wakes_with_env_even_live(self):
        out = self.tmp / "cmd.out"
        self.wake_list(f'steward cmd echo "$AIMOST_WAKE_ROLE $AIMOST_WAKE_COUNT $AIMOST_WAKE_PROMPT" > {out.as_posix()}')
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "busy"}])
        self.once()
        self.assertTrue(out.read_text().startswith("steward 1 aimost dispatch → steward: 1 new in the inbox"))
        self.assertIn("own command", self.dlog())
        self.assertEqual(self.calls(), "")

    def test_cmd_failure_retried(self):
        self.wake_list("steward cmd exit 3")
        self.once()
        self.once()
        self.assertEqual(self.dlog().count("own command failed (code 3)"), 2)

    def test_without_claude_only_cmd(self):
        os.environ["AIMOST_CLAUDE_BIN"] = str(self.tmp / "no-such-claude")
        out = self.tmp / "cmd.out"
        self.wake_list(f"steward cmd touch {out.as_posix()}")
        self.once()
        self.assertTrue(out.exists())


class CliMode(DispatchTest):
    def test_cli_never_woken_logged_hourly(self):
        sid = self.session("hand")
        inbox.Inbox("hand").put("task", sender="owner1", via="conn")
        self.set_agents([{"name": "hand", "sessionId": sid, "status": "idle", "kind": "interactive"}])
        self.box.unread(ack=True)
        self.once()
        self.once()
        self.assertEqual(self.n("-p --model"), 0)
        self.assertEqual(self.dlog().count("hand: cli, 1 in the inbox"), 1)

    def test_cli_label_beats_wake_list(self):
        inbox.set_mode("steward", "cli")
        self.once()
        self.assertEqual(self.n("--resume"), 0)
        inbox.set_mode("steward", "chat")
        self.once()
        self.assertEqual(self.n("--resume SID-1"), 1)

    def test_live_background_or_role_without_label_becomes_chat(self):
        self.box.unread(ack=True)
        g = self.session("ghost")
        inbox.Inbox("ghost").put("job")
        self.set_agents([{"name": "ghost", "sessionId": g, "status": "idle", "kind": "background"}])
        self.once()
        self.assertEqual(self.n("named 'ghost'"), 1)
        r = self.session("idler")
        self.append(r, {"type": "agent-setting", "agentSetting": "devops", "sessionId": r})
        inbox.Inbox("idler").put("job")
        self.set_agents([{"name": "idler", "sessionId": r, "status": "idle", "kind": "interactive"}])
        # a transcript is never read whole: they grow to hundreds of MB, the service has a memory cap
        real = Path.read_text
        def guard(path, *a, **kw):
            if str(path).endswith(".jsonl") and "projects" in str(path):
                raise AssertionError(f"a transcript read whole: {path}")
            return real(path, *a, **kw)
        with mock.patch.object(Path, "read_text", guard):
            self.once()
        self.assertEqual(self.n("named 'idler'"), 1)
        self.assertFalse((self.box.dir / "idler.mode").exists(), "the dispatcher writes no label")


class CliModeRows(DispatchTest):
    """delivery spec, "Session mode": the `chat` default of an unlabelled live session comes from the adapter's row
    (`background`, `role_session`), not from the raw list or the transcript."""

    def setUp(self):
        super().setUp()
        self.box.unread(ack=True)
        self.ghost = inbox.Inbox("ghost")
        self.ghost.put("job")

    def rows(self, row):
        self.shadow_claude(f"def sessions():\n    return [{row!r}]\n")

    def test_a_background_row_in_auto_is_woken_as_chat_and_writes_no_label(self):
        self.rows({"name": "ghost", "status": "idle", "background": True, "role_session": False})
        self.once()
        self.assertFalse((self.box.dir / "ghost.mode").exists())
        self.assertNotIn("mode-cli", [r["data"]["reason"] for r in trace.read_all() if r["code"] == "wake-skipped"])

    def test_a_role_session_row_in_auto_writes_no_label(self):
        self.rows({"name": "ghost", "status": "idle", "background": False, "role_session": True})
        self.once()
        self.assertFalse((self.box.dir / "ghost.mode").exists())
        self.assertNotIn("mode-cli", [r["data"]["reason"] for r in trace.read_all() if r["code"] == "wake-skipped"])

    def test_an_explicit_cli_beats_a_background_row(self):
        inbox.set_mode("ghost", "cli")
        self.rows({"name": "ghost", "status": "idle", "background": True, "role_session": False})
        self.once()
        self.assertEqual(inbox.mode_of("ghost")[0], "cli")

    def test_a_plain_row_stays_cli_whatever_the_raw_list_says(self):
        self.set_agents([{"name": "ghost", "sessionId": "x", "status": "idle", "kind": "background"}])
        self.rows({"name": "ghost", "status": "idle", "background": False, "role_session": False})
        self.once()
        self.assertEqual(inbox.mode_of("ghost")[0], "cli")

    def test_the_dispatcher_does_not_sniff_the_transcript(self):
        g = self.session("ghost")
        self.append(g, {"type": "agent-setting", "agentSetting": "devops", "sessionId": g})
        self.shadow_claude("def sessions():\n    return [{'name': 'ghost', 'status': 'idle'}]\n")
        self.once()
        self.assertEqual(inbox.mode_of("ghost")[0], "cli")


class CliPeerWake(DispatchTest):
    """delivery spec, "Session mode": in `cli` a local peer's message wakes an idle live session; nothing else does."""

    def setUp(self):
        super().setUp()
        self.box.unread(ack=True)
        self.sid = self.session("hand")
        self.hand = inbox.Inbox("hand")
        inbox.set_mode("hand", "cli")

    def live(self, status="idle"):
        self.set_agents([{"name": "hand", "sessionId": self.sid, "status": status, "kind": "interactive"}])

    def test_a_peer_message_wakes_an_idle_cli_session_with_the_peer_count(self):
        self.hand.put("from a peer", sender="peer-a")
        self.hand.put("from chat", sender="owner1", via="conn")
        self.hand.put("from another peer", sender="peer-b")
        self.live()
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1)
        self.assertIn("hand: 2 new in inbox", self.calls())
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1, "once per batch")

    def test_chat_events_wake_nobody_in_cli(self):
        self.hand.put("from chat", sender="owner1", via="conn")
        self.hand.put("a reaction", sender="owner1", kind="reaction", via="conn")
        self.live()
        self.once()
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.skips_of("mode-cli"), 1)

    def test_an_answer_wakes_an_idle_cli_session(self):
        self.hand.put("from chat", sender="owner1", via="conn")
        self.live()
        self.once()
        self.assertEqual(self.calls(), "", "a chat message alone wakes nobody")
        self.hand.put("answer to ask-1: yes", sender="owner1", kind="answer", via="conn", role="owner")
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1)
        self.assertIn("hand: 1 new in inbox", self.calls(), "the chat message beside it is not counted")
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1, "once per batch")

    def test_a_panel_answer_without_via_wakes_too(self):
        self.hand.put("answer to ask-1 from the panel: yes", sender="owner1", kind="answer", role="owner")
        self.live()
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1)

    def question(self, q="ask-1", **kw):
        from aimost import askstore
        askstore.ask_record("hand", dict({"q": q, "post": "card1", "via": "conn", "thread": "root1", "state": "open"}, **kw))

    def words(self, thread="root1", **kw):
        self.hand.put("yes, go on", **dict(dict(sender="owner1", role="owner", via="conn", thread=thread), **kw))

    def test_the_owners_words_beside_an_open_question_wake(self):
        self.question()
        self.live()
        self.words()
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1)
        self.assertIn("hand: 1 new in inbox", self.calls())
        self.words(sender="colleague", role="peer")
        self.words(thread="root2")
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1, "a colleague there and the owner elsewhere wake nobody")

    def test_a_broken_registry_line_does_not_stop_the_wake(self):
        from aimost import askstore
        d = askstore.asks_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "hand.jsonl").write_bytes(b'5\n[]\nnull\n{"q": ["a"]}\n\xff\xfe\n')
        self.words()
        self.live()
        self.once()
        self.assertEqual(self.calls(), "", "no open question can be read: the words wake nobody")
        self.assertEqual(self.skips_of("mode-cli"), 1)
        self.hand.put("from a peer", sender="peer-a")
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1, "a peer's message still wakes the session")

    def test_a_good_record_survives_a_broken_line(self):
        from aimost import askstore
        d = askstore.asks_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "hand.jsonl").write_bytes(
            b'5\n{"q": "ask-9", "post": "c9", "via": "conn", "thread": "root9", "state": "open"}\n\xff\n')
        self.assertEqual(list(askstore.asks("hand")), ["ask-9"])

    def test_words_that_wake_nobody_in_cli(self):
        self.question()
        self.question("ask-2", post="card2", thread="root2", state="answered")
        self.question("ask-3", post=None, thread=None, via=None)
        self.live()
        self.words(sender="colleague", role="peer")
        self.words(sender="colleague", role="person")
        self.words(thread="root2")
        self.words(thread="")
        self.words(via="other")
        self.words(kind="reaction")
        self.once()
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.skips_of("mode-cli"), 1)

    def test_words_under_the_cards_own_post_wake(self):
        """A card at the root of a channel or a direct message: the replies come under the card's own post id."""
        self.question(thread=None)
        self.live()
        self.words(thread="card1", kind="question")
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1)

    def test_held_words_of_an_open_question_do_not_count(self):
        self.question()
        self.words(held=True)
        self.live()
        with mock.patch.object(inbox.Inbox, "hours_open", return_value=False):
            self.once()
        self.assertEqual(self.calls(), "")
        with mock.patch.object(inbox.Inbox, "_visible", return_value=[(1, json.loads(self.hand._lines()[0]))]):
            self.assertEqual(dispatch._peer_lines(self.hand), [], "held, even where the inbox shows it")

    def test_the_registry_is_read_only_for_the_owners_words(self):
        from aimost import askstore
        self.hand.put("from a peer", sender="peer-a")
        self.words(sender="colleague", role="peer")
        with mock.patch.object(askstore, "open_asks", side_effect=AssertionError("read")) as reads:
            self.assertEqual(dispatch._peer_lines(self.hand), [1])
            reads.side_effect, reads.return_value = None, []
            self.words()
            self.words()
            self.assertEqual(dispatch._peer_lines(self.hand), [1])
            self.assertEqual(reads.call_count, 1, "once, whatever the number of events")

    def test_an_answer_leaves_a_closed_cli_session_alone(self):
        self.hand.put("answer to ask-1: yes", sender="owner1", kind="answer", via="conn", role="owner")
        self.set_agents([])
        self.once()
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.posted(), "")
        self.assertEqual(self.skips_of("cli-no-live"), 1)

    def test_an_answer_the_dialog_already_told_wakes_nobody(self):
        from aimost import mirror
        self.hand.put("answer to ask-1: yes", sender="owner1", kind="answer", via="conn", role="owner",
                      extra={"mirror": "tu1", "q": "ask-1", "parts": ["1"]})
        mirror.dialog_returned("hand", "tu1")
        self.live()
        self.once()
        self.assertEqual(self.calls(), "")
        self.hand.put("from chat", sender="owner1", via="conn")
        self.once()
        self.assertEqual(self.calls(), "", "nor with a chat message beside it")
        self.hand.put("from a peer", sender="peer-a")
        self.once()
        self.assertIn("hand: 1 new in inbox", self.calls(), "only the peer's message is counted")

    def test_a_closed_cli_session_is_left_alone(self):
        self.hand.put("from a peer", sender="peer-a")
        self.set_agents([])
        self.once()
        self.once()
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.posted(), "")
        self.assertEqual(self.dlog().count("hand: cli, 1 unread peer"), 1)
        self.assertEqual(self.skips_of("cli-no-live"), 1)

    def test_a_busy_cli_session_is_not_woken(self):
        self.hand.put("from a peer", sender="peer-a")
        self.live("busy")
        self.once()
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.skips_of("busy"), 1)

    def test_a_busy_cli_session_with_an_ended_turn_is_woken(self):
        self.hand.put("from a peer", sender="peer-a")
        self.live("busy")
        self.append(self.sid, {"type": "assistant"}, {"type": "system", "subtype": "turn_duration"},
                    {"type": "queue-operation"})
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1)
        self.assertIn("hand: busy, but the turn has ended", self.dlog())

    def test_a_waiting_cli_session_is_not_woken(self):
        self.hand.put("from a peer", sender="peer-a")
        self.live("waiting")
        self.once()
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.skips_of("waiting"), 1)

    def test_a_chat_event_before_the_peer_one_is_not_counted(self):
        self.hand.put("from chat", sender="owner1", via="conn")
        self.hand.put("from a peer", sender="peer-a")
        self.live()
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1)
        self.assertIn("hand: 1 new in inbox", self.calls())

    def test_a_held_peer_event_does_not_count(self):
        self.hand.put("held", sender="peer-a", held=True)
        self.live()
        with mock.patch.object(inbox.Inbox, "hours_open", return_value=False):
            self.once()
        self.assertEqual(self.calls(), "")

    def skips_of(self, reason):
        return len([r for r in trace.read_all() if r["code"] == "wake-skipped" and r["data"]["reason"] == reason])


class Scope(DispatchTest):
    """The scope of a launch: capped where the command is the session, uncapped where it only hands the session to a
    daemon (delivery: "The memory cap applies to what it bounds")."""

    def registry(self, *tables):
        paths.wake_list().write_text("version = 1\n" + "".join("\n[[entry]]\n" + t + "\n" for t in tables))

    def scoped_argv(self, role_table, role="steward"):
        self.registry(role_table)
        got = []

        def run(argv, **kw):
            got.append(list(argv))
            r = mock.Mock()
            r.returncode, r.stdout = 0, ""
            return r
        real = subprocess.run
        with mock.patch.object(dispatch, "_scope_available", return_value=True), \
                mock.patch.object(dispatch.subprocess, "run", lambda argv, **kw: run(argv, **kw)
                                  if argv and argv[0] == "systemd-run" else real(argv, **kw)):
            self.once()
        return [a for a in got if a[0] == "systemd-run"]

    def test_a_hands_off_launch_has_no_cap(self):
        argv, = self.scoped_argv('name = "steward"\nrelaunch = "on"')
        self.assertIn("--scope", argv)
        self.assertNotIn("MemoryMax", " ".join(argv))
        self.assertNotIn("MemorySwapMax", " ".join(argv))
        self.assertEqual(argv[argv.index("--") + 1:][:2], [os.environ["AIMOST_CLAUDE_BIN"], "--bg"])

    def daemon_calls(self, active_rc=3, start_rc=0, bg_mem=None, outside=()):
        """The systemctl calls around one resume of a ``claude`` role, the unit's file in place."""
        from aimost import bgdaemon, install
        install.unit_dir().mkdir(parents=True, exist_ok=True)
        (install.unit_dir() / bgdaemon.UNIT).write_text("[Service]\n")
        if bg_mem:
            (paths.config_dir() / "bg-mem").write_text(bg_mem + "\n")
        self.registry('name = "steward"\nrelaunch = "on"')
        got = []

        def run(argv, **kw):
            got.append(list(argv))
            r = mock.Mock()
            r.returncode, r.stdout, r.stderr = 0, "", ""
            if argv[0] == install.systemctl() and "is-active" in argv:
                r.returncode = active_rc
            if argv[0] == install.systemctl() and "start" in argv:
                r.returncode = start_rc
            return r
        real = subprocess.run
        mine = lambda argv, **kw: run(argv, **kw) if argv and argv[0] in ("systemd-run", install.systemctl()) \
            else real(argv, **kw)  # noqa: E731
        with mock.patch.object(dispatch, "_scope_available", return_value=True), \
                mock.patch.object(dispatch.subprocess, "run", mine), \
                mock.patch.object(bgdaemon, "running_outside", return_value=list(outside)):
            self.once()
        return [a[:1] + [x for x in a[1:] if x != "--user"] for a in got]

    def test_the_daemon_unit_is_started_before_a_hands_off_launch(self):
        from aimost import bgdaemon, install
        calls = self.daemon_calls()
        start = [install.systemctl(), "start", bgdaemon.UNIT]
        self.assertIn(start, calls)
        launch = next(i for i, a in enumerate(calls) if a[0] == "systemd-run")
        self.assertLess(calls.index(start), launch, "the unit first, the launch after")

    def test_an_active_daemon_unit_is_left_alone(self):
        from aimost import install
        calls = self.daemon_calls(active_rc=0)
        self.assertFalse([a for a in calls if a[0] == install.systemctl() and "start" in a])
        self.assertTrue([a for a in calls if a[0] == "systemd-run"])

    def test_a_failed_daemon_unit_does_not_stop_the_wake(self):
        from aimost import bgdaemon
        calls = self.daemon_calls(start_rc=1)
        self.assertTrue([a for a in calls if a[0] == "systemd-run"], "the role is still resumed")
        log = (paths.inbox_dir() / "dispatch.log").read_text()
        self.assertEqual(log.count(bgdaemon.UNIT), 1, log)

    def test_a_daemon_running_outside_the_unit_is_not_doubled(self):
        from aimost import install
        calls = self.daemon_calls(outside=[4242])
        self.assertFalse([a for a in calls if a[0] == install.systemctl() and "start" in a], "no second daemon")
        self.assertTrue([a for a in calls if a[0] == "systemd-run"], "the role is still resumed")

    def test_with_the_cap_off_no_unit_is_started(self):
        from aimost import install
        calls = self.daemon_calls(bg_mem="off")
        self.assertFalse([a for a in calls if a[0] == install.systemctl() and ("start" in a or "is-active" in a)])
        self.assertTrue([a for a in calls if a[0] == "systemd-run"])

    def test_a_session_that_is_the_process_keeps_its_cap(self):
        with mock.patch.object(dispatch, "_scope_available", return_value=True), \
                mock.patch.object(dispatch.subprocess, "run") as run:
            run.return_value.returncode = 0
            dispatch.wake_run("r1", ["sh", "-c", "true"], "/", env={})   # a cmd entry, the messenger, the courier
            dispatch.wake_detached("r1", ["codex"], "/srv/x")              # the detached unit of a fire-and-forget adapter
        for call in run.call_args_list:
            argv = call[0][0]
            self.assertIn("MemoryMax=4G", argv)
            self.assertIn("MemorySwapMax=0", argv)

    def test_the_cap_follows_AIMOST_WAKE_MEM_for_a_capped_scope(self):
        with mock.patch.dict(os.environ, {"AIMOST_WAKE_MEM": "1G"}), \
                mock.patch.object(dispatch, "_scope_available", return_value=True), \
                mock.patch.object(dispatch.subprocess, "run") as run:
            run.return_value.returncode = 0
            dispatch.wake_run("r1", ["true"], "/", capped=True)
        self.assertIn("MemoryMax=1G", run.call_args[0][0])

    def test_only_an_adapter_that_says_so_is_hands_off(self):
        self.assertIs(claude_adapter.HANDS_OFF, True)
        self.assertFalse(getattr(codex_adapter, "HANDS_OFF", False))

    @unittest.skipUnless(shutil.which("systemd-run") and subprocess.run(
        ["systemctl", "--user", "show-environment"], capture_output=True).returncode == 0, "no user systemd")
    def test_wakes_run_in_their_own_scope(self):
        os.environ.pop("AIMOST_WAKE_NO_SCOPE")
        dispatch._scope_ok = None
        self.addCleanup(setattr, dispatch, "_scope_ok", None)
        exe = self.tmp / "claude" / "claude"
        exe.write_text('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then cat "$d/agents.json"; '
                       'else cat /proc/self/cgroup >> "$d/calls"; fi\n')
        self.once()
        self.assertIn("aimost-wake-steward-", self.calls())


class Trace(DispatchTest):
    """delivery spec, the decision log: the dispatcher writes ``wake-sent``, ``wake-skipped`` and ``wake-verdict``, and the
    ``released`` that goes before a wake over held events; never a change in what the dispatcher does."""

    def recs(self, *codes):
        return [r for r in trace.read_all() if not codes or r["code"] in codes]

    def skips(self):
        return [(r["data"]["reason"], r.get("lines")) for r in self.recs("wake-skipped")]

    def chat_batch(self):
        """The steward's setUp event is a local peer message; a `cli` skip is about a chat event (via set)."""
        f = self.box.dir / "steward.jsonl"
        f.write_text("".join(json.dumps(dict(json.loads(x), via="conn")) + "\n" for x in f.read_text().splitlines()))

    def test_cli_role_is_skipped_once_per_batch(self):
        inbox.set_mode("steward", "cli")
        self.chat_batch()
        for _ in range(3):
            self.once()
        (r,) = self.recs("wake-skipped")
        self.assertEqual((r["src"], r["role"], r["lines"], r["data"]["reason"]), ("dispatch", "steward", [1, 1], "mode-cli"))
        self.assertRegex(r["data"]["source"], r"^label since \d\d\.\d\d \d\d:\d\d$")
        self.assertEqual((self.recs("wake-sent"), self.calls()), ([], ""))
        self.box.put("two", sender="owner1", via="conn")
        self.once()
        self.once()
        self.assertEqual(self.skips(), [("mode-cli", [1, 1]), ("mode-cli", [1, 2])], "a new event is a new batch")

    def test_a_cli_role_by_default_names_the_default(self):
        self.wake_list()
        inbox.Inbox("plain").put("x", sender="owner1", via="conn")
        self.once()
        (r,) = [r for r in self.recs("wake-skipped") if r["role"] == "plain"]
        self.assertEqual((r["role"], r["data"]["reason"], r["data"]["source"]), ("plain", "mode-cli", "default"))

    def test_the_registry_is_read_a_bounded_number_of_times_per_pass(self):
        from aimost import wake_registry
        self.wake_list()
        inbox.Inbox("plain").put("x")
        real = wake_registry.load
        n = []
        with mock.patch.object(wake_registry, "load", lambda *a, **k: (n.append(1), real(*a, **k))[1]):
            self.once()
        self.assertLessEqual(len(n), 3, "the pass, and the mode of each role once (it was 3 + 1 per role)")
        self.assertEqual(len(n), 1 + len({"steward", "plain"}))

    def test_a_read_inbox_forgets_the_batch(self):
        inbox.set_mode("steward", "cli")
        self.chat_batch()
        self.once()
        self.box.unread(ack=True)
        self.once()
        self.box.put("again", sender="owner1", via="conn")
        self.once()
        self.assertEqual(self.skips(), [("mode-cli", [1, 1]), ("mode-cli", [2, 2])])

    def test_wake_sent_by_message(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        (r,) = self.recs("wake-sent")
        self.assertEqual((r["src"], r["role"], r["lines"], r["data"]),
                         ("dispatch", "steward", [1, 1], {"kind": "message", "adapter": "claude", "result": "ok"}))
        self.assertNotIn("haiku", json.dumps(r), "no argv")
        self.assertEqual(self.recs("wake-skipped"), [])

    def test_wake_sent_failed_and_timeout(self):
        exe = self.tmp / "claude" / "claude"
        exe.write_text('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then cat "$d/agents.json"; else '
                       'echo "$* @$PWD" >> "$d/calls"; exit 1; fi\n')
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        with mock.patch.object(dispatch, "wake_run", return_value=124):
            self.once()
        # a nudge is judged by the adapter's verdict: how the adapter's own run ended is not the dispatcher's to name
        self.assertEqual([r["data"]["result"] for r in self.recs("wake-sent")], ["failed", "failed"])

    def test_wake_sent_by_own_command_and_resume(self):
        out = self.tmp / "cmd.out"
        self.registry(f'name = "boxer"\ncmd = {json.dumps(TOUCH + [str(out)])}', 'name = "steward"\nrelaunch = "on"')
        inbox.Inbox("boxer").put("x")
        self.once()
        self.assertEqual(sorted((r["role"], r["data"]["kind"], r["data"]["result"]) for r in self.recs("wake-sent")),
                         [("boxer", "cmd", "ok"), ("steward", "resume", "ok")])

    def test_a_launch_is_a_wake_sent_too(self):
        self.registry(self.codex_entry("steward"))
        self.once()
        self.codex_calls()
        (r,) = self.recs("wake-sent")
        self.assertEqual(r["data"], {"kind": "launch", "adapter": "codex", "result": "ok"})

    def codex_entry(self, role="steward", session="sess-1", extra=""):
        return Policy.codex_entry(self, role, session, extra)

    codex_bin = Policy.codex_bin
    codex_calls = Policy.codex_calls
    registry = Policy.registry

    def test_busy_and_waiting_are_skips(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "busy"}])
        self.once()
        self.once()
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "waiting"}])
        os.utime(self.transcript("SID-1"), (time.time() - 3600,) * 2)
        self.once()
        self.assertEqual(self.skips(), [("busy", [1, 1]), ("waiting", [1, 1])])

    def test_served_and_unknown_fields_are_skips(self):
        paths.config_dir().mkdir(parents=True, exist_ok=True)
        (paths.config_dir() / "services").write_text("argus systemd argus-chat.service\n")
        inbox.set_mode("argus", "chat")
        inbox.Inbox("argus").put("hi")
        self.registry('name = "steward"\nbogus = 1')
        with mock.patch.object(dispatch, "_dm_owner", return_value=True):
            self.once()
            self.once()
        got = {r["role"]: r["data"]["reason"] for r in self.recs("wake-skipped")}
        self.assertEqual(got, {"argus": "served", "steward": "unknown-fields"})
        self.assertEqual(len(self.recs("wake-skipped")), 2, "once each")

    def test_nobody_and_the_relaunch_choices_are_skips(self):
        self.wake_list("ghost")
        inbox.set_mode("lonely", "chat")
        inbox.Inbox("lonely").put("hi", via="it")
        self.box.unread(ack=True)
        self.once()
        self.once()
        self.assertEqual([(r["role"], r["data"]["reason"]) for r in self.recs("wake-skipped")], [("lonely", "nobody")])
        self.registry('name = "steward"\nrelaunch = "off"', 'name = "quiet"')
        inbox.Inbox("quiet").put("hi")
        self.box.put("two", via="chan9")
        self.once()
        self.once()
        got = {(r["role"], r["data"]["reason"]) for r in self.recs("wake-skipped")}
        self.assertEqual(got, {("lonely", "nobody"), ("steward", "relaunch-off"), ("quiet", "relaunch-warn")})

    def test_adapter_error_and_silent_are_skips(self):
        d = self.tmp / "ad"
        d.mkdir()
        (d / "bad.py").write_text("raise RuntimeError('x')\n")
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        self.registry('name = "steward"\nadapter = "bad"')
        self.once()
        self.assertEqual([r["data"]["reason"] for r in self.recs("wake-skipped")], ["adapter-error"])
        exe = self.tmp / "claude" / "claude"
        exe.write_text('#!/bin/sh\nif [ "$1" = agents ]; then exit 1; fi\n')
        inbox.Inbox("side").put("x")
        self.registry('name = "side"\nrelaunch = "on"')
        self.once()
        self.assertIn(("side", "silent"), [(r["role"], r["data"]["reason"]) for r in self.recs("wake-skipped")])

    def test_wake_verdict_is_recorded(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.once(AIMOST_WAKE_VERIFY_S="0")
        (r,) = self.recs("wake-verdict")
        self.assertEqual((r["src"], r["role"], r["data"]["result"], r["data"]["kind"]), ("dispatch", "steward", "not-read", "message"))
        self.assertIsInstance(r["data"]["seconds"], int)
        self.assertEqual(r["data"]["hint"], "crossSessionInbound")
        self.box.put("two")
        self.once()
        self.box.unread(ack=True)
        self.once()
        r = self.recs("wake-verdict")[-1]
        self.assertEqual((r["data"]["result"], r["data"]["kind"], "hint" in r["data"]), ("read", "message", False))

    def test_wake_after_release(self):
        self.box.unread(ack=True)
        d = paths.config_dir() / "connections"
        d.mkdir(parents=True, exist_ok=True)

        def conn(v):
            (d / "one.env").write_text(f"URL=http://127.0.0.1:1\nTEAM=t\nOWNER=o\nSESSIONS=steward\nHOURS={v}\n")
        conn(f"{hours.DAYS[(time.localtime().tm_wday + 1) % 7]} 00-23")
        self.box.put("late", role="person", held=True)
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual((self.recs("wake-sent"), self.recs("released")), ([], []), "closed hours: no wake, no release")
        conn("*")
        self.once()
        self.once()
        codes = [r["code"] for r in self.recs() if r["code"] in ("released", "wake-sent")]
        self.assertEqual(codes, ["released", "wake-sent"])
        self.assertEqual(self.recs("released")[0]["lines"], [2, 2])

    def test_released_has_one_writer_across_the_wake_and_the_read(self):
        d = paths.config_dir() / "connections"
        d.mkdir(parents=True, exist_ok=True)
        (d / "one.env").write_text("URL=http://127.0.0.1:1\nTEAM=t\nOWNER=o\nSESSIONS=steward\nHOURS=*\n")
        self.box.put("late", role="person", held=True)
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.box.unread(ack=True)
        self.assertEqual(len(self.recs("released")), 1, "the wake told it, the read does not tell it again")
        self.box.put("later", role="person", held=True)
        self.box.unread(ack=True)
        self.assertEqual(len(self.recs("released")), 2, "a new held range is a new release")

    def test_a_dead_log_changes_nothing(self):
        shutil.rmtree(paths.trace_dir())    # the setUp event made it
        (paths.state_dir() / "trace").write_text("a file where the directory should be")
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        with contextlib.redirect_stderr(io.StringIO()):
            self.once()
            inbox.set_mode("side", "cli")
            inbox.Inbox("side").put("x")
            self.once()
        self.assertEqual(self.n("-p --model haiku"), 1)
        self.assertIn("wake steward (1) — message", self.dlog())
        self.assertIn("side: cli", self.dlog())

    def test_off_writes_nothing(self):
        os.environ["AIMOST_TRACE"] = "0"
        self.addCleanup(os.environ.pop, "AIMOST_TRACE", None)
        shutil.rmtree(paths.trace_dir())
        inbox.set_mode("steward", "cli")
        self.once()
        self.assertEqual(self.recs("wake-skipped", "wake-sent"), [])
        self.assertFalse(any(r["src"] == "dispatch" for r in self.recs()))


class Cli(DispatchTest):
    def test_usage(self):
        self.assertEqual(self.aimost("dispatch").returncode, 2)
        self.assertEqual(self.aimost("dispatch", "once").returncode, 0)



class LaunchEnv(DispatchTest):
    """One environment for every launch of an adapter (delivery: "A launch of an adapter starts in an environment the
    dispatcher chose")."""

    def registry(self, *tables):
        paths.wake_list().write_text("version = 1\n" + "".join("\n[[entry]]\n" + t + "\n" for t in tables))

    def bg_env(self):
        out = {}
        for line in (self.tmp / "claude" / "bgenv").read_text().splitlines():
            k, _, v = line.partition("=")
            out[k] = v
        return out

    def closed_env(self, extra, **owner):
        """The environment of the process a closed launch of ``steward`` starts, the dispatcher's carrying ``extra``."""
        self.registry('name = "steward"\nrelaunch = "on"')
        with mock.patch.dict(os.environ, dict(extra, **owner)):
            self.once()
        self.assertEqual(self.n("--resume SID-1"), 1)
        return self.bg_env()

    def test_a_closed_launch_drops_the_agent_view_switch(self):
        env = self.closed_env({"CLAUDE_CODE_DISABLE_AGENT_VIEW": "1", "UNIT_ONLY_VAR": "x"})
        self.assertNotIn("CLAUDE_CODE_DISABLE_AGENT_VIEW", env, "a tab without /background must not disable --bg")
        self.assertEqual(env["UNIT_ONLY_VAR"], "x")

    def test_a_closed_launch_drops_the_provider_variables_and_keeps_the_rest(self):
        gateway = {"ANTHROPIC_BASE_URL": "http://gw.example", "ANTHROPIC_API_KEY": "sk-secret",
                   "CLAUDE_CODE_USE_BEDROCK": "1", "CLAUDE_CODE_OAUTH_TOKEN": "tok"}
        env = self.closed_env(dict(gateway, UNIT_ONLY_VAR="x", SSH_AUTH_SOCK="/run/agent.sock"))
        for k in gateway:
            self.assertNotIn(k, env)
        self.assertEqual(env["AIMOST_ROLE"], "steward")
        self.assertEqual(env["SSH_AUTH_SOCK"], "/run/agent.sock")
        self.assertEqual(env["UNIT_ONLY_VAR"], "x")
        self.assertEqual(env["PATH"], os.environ["PATH"])

    def test_the_owner_drops_a_variable(self):
        env = self.closed_env({"DISPLAY": ":0", "GTK_MODULES": "gail", "UNIT_ONLY_VAR": "x"},
                              AIMOST_LAUNCH_ENV_DROP="DISPLAY, GTK_*")
        self.assertNotIn("DISPLAY", env)
        self.assertNotIn("GTK_MODULES", env)
        self.assertEqual(env["UNIT_ONLY_VAR"], "x")

    def test_the_drop_list_takes_commas_or_spaces(self):
        env = self.closed_env({"A_ONE": "1", "B_TWO": "2", "C_THREE": "3"}, AIMOST_LAUNCH_ENV_DROP="A_ONE,B_*  ")
        self.assertEqual([k in env for k in ("A_ONE", "B_TWO", "C_THREE")], [False, False, True])

    def test_only_the_listed_variables(self):
        env = self.closed_env({"NODE_EXTRA_CA_CERTS": "/ca.pem", "ANTHROPIC_BASE_URL": "http://gw.example",
                               "SSH_AUTH_SOCK": "/run/agent.sock", "UNIT_ONLY_VAR": "x", "https_proxy": "http://p:1"},
                              AIMOST_LAUNCH_ENV="listed", AIMOST_LAUNCH_ENV_KEEP="NODE_EXTRA_CA_CERTS, ANTHROPIC_BASE_URL")
        self.assertEqual(env["NODE_EXTRA_CA_CERTS"], "/ca.pem")
        self.assertEqual(env["SSH_AUTH_SOCK"], "/run/agent.sock")
        self.assertEqual(env["AIMOST_ROLE"], "steward")
        self.assertNotIn("UNIT_ONLY_VAR", env)
        self.assertNotIn("https_proxy", env, "a proxy the claude adapter names in its DROP_ENV is never passed to it")
        self.assertNotIn("ANTHROPIC_BASE_URL", env, "a provider variable is never passed, even when kept")

    def test_the_claude_adapter_drops_the_dispatchers_proxy(self):
        proxy = {"HTTP_PROXY": "http://127.0.0.1:1108", "HTTPS_PROXY": "http://127.0.0.1:1108",
                 "ALL_PROXY": "socks5://127.0.0.1:1080", "NO_PROXY": "localhost", "SSH_AUTH_SOCK": "/run/agent.sock"}
        if os.name != "nt":
            proxy["https_proxy"] = "http://127.0.0.1:1108"   # Windows keeps one case of a variable's name
        env = self.closed_env(proxy)
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "https_proxy", "ALL_PROXY", "NO_PROXY"):
            self.assertNotIn(k, env, "Claude Code reaches its providers directly: the dispatcher's proxy is codex's")
        self.assertEqual(env["SSH_AUTH_SOCK"], "/run/agent.sock")

    def test_the_drop_is_the_adapters_own_and_holds_under_a_keep_list(self):
        from aimost.adapters import mcode as mcode_adapter3
        self.assertEqual(claude_adapter.DROP_ENV, ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
                                                   "CLAUDE_CODE_DISABLE_AGENT_VIEW"))
        self.assertFalse(getattr(codex_adapter, "DROP_ENV", ()))
        self.assertFalse(getattr(mcode_adapter3, "DROP_ENV", ()))
        self.registry('name = "steward"\nrelaunch = "on"', 'name = "coder"\nadapter = "codex"\nrelaunch = "on"')
        base = {"HTTPS_PROXY": "http://127.0.0.1:1108", "ALL_PROXY": "socks5://127.0.0.1:1080", "UNIT_ONLY_VAR": "x"}
        cases = (("all", {}, ["HTTPS_PROXY", "ALL_PROXY"], True),
                 ("listed", {}, ["HTTPS_PROXY"], False),
                 ("listed", {"AIMOST_LAUNCH_ENV_KEEP": "HTTPS_PROXY, ALL_PROXY, UNIT_ONLY_VAR"},
                  ["HTTPS_PROXY", "ALL_PROXY"], True))
        for mode, extra, kept, unit in cases:
            with self.subTest(mode=mode, keep=bool(extra)):
                with mock.patch.dict(os.environ, dict(base, AIMOST_LAUNCH_ENV=mode, **extra), clear=False):
                    claude_env, codex_env = dispatch.launch_env("steward"), dispatch.launch_env("coder")
                for k in ("HTTPS_PROXY", "ALL_PROXY"):
                    self.assertNotIn(k, claude_env, f"{mode}: the claude adapter's DROP_ENV")
                for k in kept:
                    self.assertEqual(codex_env.get(k), base[k], f"{mode}: another adapter keeps it")
                self.assertEqual((claude_env.get("UNIT_ONLY_VAR"), codex_env.get("UNIT_ONLY_VAR")),
                                 (("x", "x") if unit else (None, None)), f"{mode}: the listed rule as it was")

    def test_a_shadowing_claude_adapter_without_drop_env_keeps_the_proxy(self):
        self.shadow_claude('NAME = "claude"')
        self.registry('name = "steward"\nrelaunch = "on"')
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://127.0.0.1:1108"}, clear=False):
            env = dispatch.launch_env("steward")
        self.assertEqual(env.get("HTTPS_PROXY"), "http://127.0.0.1:1108",
                         "DROP_ENV is the adapter's own declaration, not a rule of the dispatcher about `claude`")

    def test_an_adapter_that_fails_to_load_drops_nothing(self):
        self.shadow_claude("raise RuntimeError('broken adapter')")
        self.registry('name = "steward"\nrelaunch = "on"')
        with mock.patch.dict(os.environ, {"HTTPS_PROXY": "http://127.0.0.1:1108"}, clear=False):
            env = dispatch.launch_env("steward")
        self.assertEqual(env.get("HTTPS_PROXY"), "http://127.0.0.1:1108")

    def test_closed_and_detached_launches_share_one_environment(self):
        self.registry('name = "steward"\nrelaunch = "on"')
        seen = {}

        def run(name, argv, cwd, timeout=None, env=None, **kw):
            seen["closed"] = env
            return 0
        with mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": "k", "UNIT_ONLY_VAR": "x", "AIMOST_LAUNCH_ENV": "listed"}):
            with mock.patch.object(dispatch, "wake_run", run):
                self.once()
            with mock.patch.object(dispatch.subprocess, "Popen") as po:
                dispatch.wake_detached("coder", ["codex"], str(self.tmp))
        seen["detached"] = po.call_args[1]["env"]
        self.assertIsNotNone(seen["closed"], "an adapter launch passes the environment it chose")
        a, b = dict(seen["closed"]), dict(seen["detached"])
        self.assertEqual((a.pop("AIMOST_ROLE"), b.pop("AIMOST_ROLE")), ("steward", "coder"))
        self.assertEqual(a, b)
        self.assertNotIn("UNIT_ONLY_VAR", a)

    def test_an_own_command_keeps_the_dispatcher_environment(self):
        out = self.tmp / "cmd.env"
        self.registry(f'name = "steward"\ncmd = ["sh", "-c", "env > {out.as_posix()}"]')
        with mock.patch.dict(os.environ, {"UNIT_ONLY_VAR": "kept", "AIMOST_LAUNCH_ENV": "listed"}):
            self.once()
        text = out.read_text()
        self.assertIn("UNIT_ONLY_VAR=kept", text)
        self.assertIn("AIMOST_WAKE_ROLE=steward", text)

    def test_the_start_up_line_names_provider_variables_never_values(self):
        with mock.patch.dict(os.environ, {"ANTHROPIC_BASE_URL": "http://gw.example", "ANTHROPIC_API_KEY": "sk-secret",
                                          "UNIT_ONLY_VAR": "x"}):
            dispatch.note_provider_env()
        log = self.dlog()
        self.assertIn("ANTHROPIC_BASE_URL", log)
        self.assertIn("ANTHROPIC_API_KEY", log)
        self.assertNotIn("UNIT_ONLY_VAR", log)
        self.assertNotIn("sk-secret", log)
        self.assertNotIn("gw.example", log)

    def test_the_start_up_line_is_silent_without_provider_variables(self):
        with mock.patch.dict(os.environ, {"UNIT_ONLY_VAR": "x"}):
            for k in list(os.environ):
                if k.startswith(("ANTHROPIC_", "CLAUDE_CODE_USE_", "AWS_BEARER_")) or k == "CLAUDE_CODE_OAUTH_TOKEN":
                    del os.environ[k]
            dispatch.note_provider_env()
        self.assertFalse((paths.inbox_dir() / "dispatch.log").exists())

    def test_the_dispatcher_holds_no_harness_variable_name(self):
        src = Path(dispatch.__file__).read_text()
        self.assertNotIn("ANTHROPIC", src)
        self.assertEqual(wakecourier.PROVIDER_ENV, claude_adapter.PROVIDER_ENV, "one constant, not two lists")
        self.assertEqual(wakecourier.DROP_ENV, claude_adapter.DROP_ENV, "one constant, not two lists")

    def test_codex_and_mcode_provider_env_are_stripped_in_both_modes(self):
        from aimost.adapters import codex as codex_adapter2, mcode as mcode_adapter
        self.assertEqual(codex_adapter2.PROVIDER_ENV, ("OPENAI_", "LLM_API_KEY"))
        self.assertEqual(mcode_adapter.PROVIDER_ENV, ("MINIMAX_",))
        self.registry('name = "steward"\nadapter = "codex"\nrelaunch = "on"',
                      'name = "coder"\nadapter = "mcode"\nrelaunch = "on"')
        secrets = {"OPENAI_API_KEY": "sk-openai", "OPENAI_BASE_URL": "http://api.example", "LLM_API_KEY": "sk-llm",
                   "MINIMAX_SUB_KEY": "sk-mini", "MINIMAX_API_KEY": "sk-mini2", "UNIT_ONLY_VAR": "x"}
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in list(os.environ):
                if k.startswith(("OPENAI_", "MINIMAX_")) or k == "LLM_API_KEY":
                    del os.environ[k]
            os.environ.update(secrets)
            spec = dispatch._provider_env()
            self.assertIn("OPENAI_", spec)
            self.assertIn("LLM_API_KEY", spec)
            self.assertIn("MINIMAX_", spec)
            for mode, extra in (("all", {}),
                                ("listed", {"AIMOST_LAUNCH_ENV_KEEP": "OPENAI_API_KEY, MINIMAX_SUB_KEY, UNIT_ONLY_VAR"})):
                with self.subTest(mode=mode):
                    env = dispatch.launch_env("steward") if mode == "all" else None
                    if mode == "listed":
                        with mock.patch.dict(os.environ, dict({"AIMOST_LAUNCH_ENV": "listed"},
                                                               **extra), clear=False):
                            env = dispatch.launch_env("steward")
                    for k in ("OPENAI_API_KEY", "OPENAI_BASE_URL", "LLM_API_KEY", "MINIMAX_SUB_KEY",
                              "MINIMAX_API_KEY"):
                        self.assertNotIn(k, env, f"{mode}: a provider variable is never passed")
                    if mode == "all":
                        self.assertEqual(env["UNIT_ONLY_VAR"], "x")
                    else:
                        self.assertEqual(env["AIMOST_ROLE"], "steward")

    def test_the_start_up_line_names_codex_and_mcode_provider_variables_once(self):
        self.registry('name = "steward"\nadapter = "codex"\nrelaunch = "on"',
                      'name = "coder"\nadapter = "mcode"\nrelaunch = "on"')
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in list(os.environ):
                if k.startswith(("OPENAI_", "MINIMAX_")) or k == "LLM_API_KEY":
                    del os.environ[k]
            os.environ.update({"OPENAI_API_KEY": "sk-openai", "LLM_API_KEY": "sk-llm",
                               "MINIMAX_SUB_KEY": "sk-mini", "UNIT_ONLY_VAR": "x"})
            dispatch.note_provider_env()
        log = self.dlog()
        for name in ("OPENAI_API_KEY", "LLM_API_KEY", "MINIMAX_SUB_KEY"):
            self.assertEqual(log.count(name), 1, log)
        for secret in ("sk-openai", "sk-llm", "sk-mini", "UNIT_ONLY_VAR"):
            self.assertNotIn(secret, log)


class DeadResume(DispatchTest):
    """A role that cannot start is reported at once, by its own bot (delivery: "A role that cannot start is reported at
    once, by its own bot")."""

    def setUp(self):
        super().setUp()
        paths.wake_list().write_text('version = 1\n\n[[entry]]\nname = "steward"\nrelaunch = "on"\n')
        self.box.put("please look", sender="colleague", via="chan9", thread="root1", post="post1", channel="town")
        patcher = mock.patch.object(dispatch.connections, "has_bot", return_value=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def resume(self):
        self.once()
        self.assertEqual(self.n("--resume SID-1"), 1, "the resume went out")

    def settle(self, **env):
        self.once(AIMOST_WAKE_SETTLE_S="0", **env)

    def test_a_resume_that_died_is_reported_in_the_thread_and_to_the_owner(self):
        self.resume()
        self.assertEqual((self.posted(), self.notices_text()), ("", ""), "nothing is said before the settle time")
        self.once()   # the default settle time (60 s) has not passed
        self.assertEqual((self.posted(), self.notices_text()), ("", ""))
        self.settle()
        lines = self.posted().splitlines()
        reply = [x for x in lines if "--thread root1" in x]
        self.assertEqual(len(reply), 1, lines)
        self.assertTrue(reply[0].startswith("steward --via chan9 "), "from the role's own bot")
        self.assertIn("steward could not start — its owner is told", reply[0])
        rec = self.nrecs.recs["gone:steward"]
        self.assertEqual((rec["via"], rec["role"]), ("chan9", "steward"))
        self.assertIn("please look", rec["text"], "the post it could not answer")
        self.assertIn("claude -n steward", rec["text"], "the adapter's start hint")
        self.assertEqual([r["data"]["result"] for r in trace.read_all() if r["code"] == "wake-verdict"], ["gone"])

    def test_every_waiting_post_gets_a_reply_in_its_own_thread(self):
        self.box.put("second ask", sender="other", via="chan9", thread="root2", post="post2", channel="town")
        self.resume()
        self.settle()
        threads = sorted(x.split("--thread ")[1].split()[0] for x in self.posted().splitlines() if "--thread" in x)
        self.assertEqual(threads, ["root1", "root2"])

    def test_the_failure_is_a_resume_failure_of_the_streak(self):
        self.resume()
        self.settle()
        self.assertEqual(self.streak("resume"), 1)

    def test_a_second_failure_without_new_events_reports_nothing(self):
        self.resume()
        self.settle()
        before = self.posted()
        self.once(AIMOST_RESUME_RETRY_S="0")   # the retry resumes again
        self.assertEqual(self.n("--resume SID-1"), 2)
        self.settle()
        self.assertEqual(self.posted(), before)
        self.assertEqual(self.streak("resume"), 2, "still counted")

    def test_new_events_are_reported_again(self):
        self.resume()
        self.settle()
        self.box.put("again", sender="colleague", via="chan9", thread="root3", post="post3", channel="town")
        self.once(AIMOST_RESUME_RETRY_S="0")
        self.settle()
        self.assertIn("--thread root3", self.posted())

    def test_a_live_session_is_not_reported(self):
        for status in ("idle", "busy", "waiting"):
            with self.subTest(status):
                dispatch._wake_memo.clear()
                self.set_agents([])
                paths.inbox_dir().joinpath("steward.settle").unlink(missing_ok=True)
                self.once(AIMOST_RESUME_RETRY_S="0")
                self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": status}])
                self.settle()
                self.assertEqual(self.posted(), "")

    def test_no_answer_is_not_a_verdict(self):
        self.resume()
        self.claude_silent()
        self.settle()
        self.assertEqual(self.posted(), "")
        self.assertEqual(self.streak("resume"), 0)

    def test_a_read_inbox_is_not_reported(self):
        self.resume()
        self.box.unread(ack=True)
        self.settle()
        self.assertEqual(self.posted(), "")
        self.assertEqual(self.streak("resume"), 0)

    def test_a_role_without_its_own_bot_goes_through_the_relay_dm_only(self):
        told = []
        with mock.patch.object(dispatch.connections, "has_bot", return_value=False), \
                mock.patch.object(dispatch, "_dm_owner", lambda text, *a, **k: told.append(text) or True):
            self.resume()
            self.settle()
        self.assertEqual(self.posted(), "")
        self.assertEqual(len(told), 1)
        self.assertIn("steward", told[0])
        self.assertIn("claude -n steward", told[0])

    def claude_silent(self):
        exe = self.tmp / "claude" / "claude"
        exe.write_text('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then exit 1; fi\necho "$* @$PWD" >> "$d/calls"\n')

    def streak(self, kind):
        try:
            st = json.loads((paths.inbox_dir() / "wake-failures.json").read_text())
        except OSError:
            return 0
        return (st.get("steward" + SEP + kind) or {}).get("streak", 0)


class Ambiguous(DispatchTest):
    """Two live sessions under one name are woken by none, and the owner is told which is which (delivery: "A role with
    two live sessions is not woken, and its owner is told at once which is which")."""

    def setUp(self):
        super().setUp()
        paths.wake_list().write_text('version = 1\n\n[[entry]]\nname = "steward"\nrelaunch = "on"\n')
        self.box.put("please look", sender="colleague", via="chan9", thread="root1", post="post1", channel="town")
        self.old = self.session("steward", sid="SID-OLD")
        os.utime(self.transcript("SID-OLD"), (time.time() - 7200,) * 2)
        os.utime(self.transcript("SID-1"), (time.time() - 60,) * 2)
        self.two()

    def two(self):
        self.set_agents([
            {"name": "steward", "sessionId": "SID-1", "status": "idle", "kind": "interactive", "cwd": "/w/term",
             "startedAt": 1796312274967},
            {"name": "steward", "sessionId": "SID-OLD", "status": "idle", "kind": "background", "cwd": "/w/bg",
             "startedAt": 1796300000000}])

    def dms(self):
        return list(self.nrecs.recs.values())

    def skips(self):
        return [r["data"]["reason"] for r in trace.read_all() if r["code"] == "wake-skipped"]

    def test_two_sessions_are_neither_nudged_nor_resumed_and_the_owner_is_told(self):
        self.once()
        self.assertEqual(self.calls(), "", "no nudge, no resume")
        self.assertEqual(len(self.dms()), 1)
        rec = self.nrecs.recs["ambiguous:steward"]
        self.assertEqual((rec["via"], rec["role"]), ("chan9", "steward"), "from the role's own bot")
        dm = rec["text"]
        for must in ("SID-1", "SID-OLD", "terminal", "background", "/w/term", "/w/bg", "started", "last active"):
            self.assertIn(must, dm)
        self.assertRegex(dm, r"Keep SID-1 \(active last\)", "the one active last")
        self.assertIn("ambiguous", self.skips())

    def test_no_new_events_no_second_message(self):
        self.once()
        self.once()
        self.once()
        self.assertEqual(len(self.dms()), 1)
        self.assertEqual(self.calls(), "")

    def test_new_events_tell_again_while_there_are_still_two(self):
        self.once()
        self.box.put("more", sender="colleague", via="chan9", thread="root2", post="post2", channel="town")
        self.once()
        self.assertEqual(len(self.dms()), 1, "one notice, edited")
        self.assertEqual(len([c for c in self.nrecs.calls if c[:2] == ("tell", "ambiguous:steward")]), 2)
        self.assertIn("unread wait in the inbox", self.notice("ambiguous:steward"))
        self.assertEqual(self.calls(), "")

    def test_one_session_again_is_woken_as_before(self):
        self.once()
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle", "kind": "interactive"}])
        self.box.put("again", sender="colleague", via="chan9", thread="root2", post="post2", channel="town")
        self.once()
        self.assertEqual(self.n("-p --model haiku"), 1, "nudged")
        self.assertEqual(len(self.dms()), 0, "the notice goes when one session remains")

    def test_a_role_with_one_live_session_is_never_told_about_two(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"},
                         {"name": "other", "sessionId": "SID-9", "status": "idle"}])
        self.once()
        self.assertEqual(self.dms(), [])
        self.assertEqual(self.n("-p --model haiku"), 1)

    def test_a_finished_background_row_is_not_a_second_session(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"},
                         {"name": "steward", "sessionId": "SID-OLD", "kind": "background"}])   # no status: finished
        self.once()
        self.assertEqual(self.dms(), [])
        self.assertEqual(self.n("-p --model haiku"), 1)

    def test_an_adapter_without_sessions_is_woken_as_before(self):
        self.shadow_claude("def live(name):\n    return 'idle'\n"
                           "def nudge(name, text, *, fallback=False):\n"
                           f"    open({str(self.tmp / 'nudged')!r}, 'a').write(name)\n    return 'ok'\n")
        self.once()
        self.assertTrue((self.tmp / "nudged").exists())
        self.assertEqual(self.dms(), [])

    def test_the_claude_rows_carry_the_start_and_the_last_activity(self):
        rows = {r["session_id"]: r for r in claude_adapter.sessions()}
        self.assertEqual(rows["SID-1"]["started_at"], 1796312274)
        self.assertAlmostEqual(rows["SID-1"]["last_active_at"], time.time() - 60, delta=5)
        self.assertAlmostEqual(rows["SID-OLD"]["last_active_at"], time.time() - 7200, delta=5)


class ContinuedIn(DispatchTest):
    """A session continued in another live one is not a second live session: the current one is woken and no
    ambiguous-session notice goes out; a closed role resumes the latest session of the chain (delivery: "A session
    continued in another live one is superseded while the new one is live")."""

    def setUp(self):
        super().setUp()
        self.new = self.session("steward", sid="SID-2")
        self.append("SID-1", {"type": "continued-in", "sessionId": "SID-1", "continuedInSessionId": "SID-2"})
        newer = time.time() + 100
        os.utime(self.transcript("SID-1"), (newer, newer))
        os.utime(self.transcript("SID-2"), (1, 1))

    def skips(self):
        return [r["data"]["reason"] for r in trace.read_all() if r["code"] == "wake-skipped"]

    def test_a_live_superseded_session_is_not_ambiguous_and_the_current_one_is_woken(self):
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle", "kind": "interactive"},
                         {"name": "steward", "sessionId": "SID-2", "status": "idle", "kind": "background"}])
        self.once()
        self.assertEqual(self.nrecs.recs, {}, "no ambiguous-session notice")
        self.assertEqual(self.n("-p --model haiku"), 1, "the current idle session is nudged")
        self.assertNotIn("ambiguous", self.skips())

    def test_a_closed_role_resumes_the_latest_session_of_the_chain(self):
        self.set_agents([])
        self.once()
        self.assertEqual(self.n("--resume SID-2"), 1)
        self.assertEqual(self.n("--resume SID-1"), 0, "not the superseded old session")

    def test_a_cycle_of_continuations_marks_nothing_and_stays_ambiguous(self):
        self.append("SID-2", {"type": "continued-in", "sessionId": "SID-2", "continuedInSessionId": "SID-1"})
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"},
                         {"name": "steward", "sessionId": "SID-2", "status": "idle"}])
        self.once()
        self.assertIn("ambiguous", self.skips())
        self.assertEqual(self.calls(), "")

    def test_a_continuation_that_is_not_live_keeps_two_live_sessions_ambiguous(self):
        self.session("steward", sid="SID-3")   # exists, not live; and the last record in the tail wins
        self.append("SID-1", {"type": "continued-in", "sessionId": "SID-1", "continuedInSessionId": "SID-3"})
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"},
                         {"name": "steward", "sessionId": "SID-2", "status": "idle"}])
        self.once()
        self.assertIn("ambiguous", self.skips())
        self.assertEqual(self.calls(), "")


class BgMem(DispatchTest):
    """(delivery) the cap of the harness daemon's unit is a setting the owner changes live: ``aimost wake bg-mem``."""

    def setUp(self):
        super().setUp()
        from aimost import install
        self.calls = []

        def run(argv, **kw):
            self.calls.append([x for x in argv if x != "--user"])
            r = mock.Mock()
            r.returncode, r.stderr = 0, ""
            r.stdout = "MemoryCurrent=1073741824\n" if "show" in argv else ""
            return r
        p = mock.patch.object(subprocess, "run", run)
        p.start()
        self.addCleanup(p.stop)
        self.unit = install.unit_dir() / "aimost-claude-daemon.service"

    def cli(self, *args):
        from aimost import cli
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            try:
                rc = cli.main(["wake", "bg-mem", *args])
            except SystemExit as e:
                rc = e.code
        return rc or 0, out.getvalue()

    def test_the_default_is_half_the_memory_and_the_env_wins(self):
        from aimost import bgdaemon
        self.assertEqual(bgdaemon.setting(), "50%")
        (paths.config_dir() / "bg-mem").write_text("24G\n")
        self.assertEqual(bgdaemon.setting(), "24G")
        with mock.patch.dict(os.environ, {"AIMOST_BG_MEM": "30%"}):
            self.assertEqual(bgdaemon.setting(), "30%")

    def test_a_new_size_applies_without_a_restart(self):
        from aimost import install
        rc, out = self.cli("24G")
        self.assertEqual(rc, 0, out)
        self.assertEqual((paths.config_dir() / "bg-mem").read_text().strip(), "24G")
        self.assertIn("MemoryMax=24G", self.unit.read_text())
        self.assertIn("MemorySwapMax=0", self.unit.read_text())
        sc = install.systemctl()
        self.assertIn([sc, "set-property", "--runtime", "aimost-claude-daemon.service", "MemoryMax=24G"], self.calls)
        self.assertFalse([a for a in self.calls if a[0] == sc and ("restart" in a or "stop" in a)])
        self.assertIn("1.0G", out, "the unit's current use is named next to the new size")

    def test_off_and_a_bad_value(self):
        self.cli("24G")
        rc, out = self.cli("lots")
        self.assertEqual(rc, 64, out)
        self.assertEqual((paths.config_dir() / "bg-mem").read_text().strip(), "24G", "nothing changed")
        self.assertTrue(self.unit.exists())
        rc, out = self.cli("off")
        self.assertEqual(rc, 0, out)
        self.assertFalse(self.unit.exists())
        self.assertEqual((paths.config_dir() / "bg-mem").read_text().strip(), "off")

    def test_without_a_value_it_shows_the_setting(self):
        rc, out = self.cli()
        self.assertEqual(rc, 0)
        self.assertIn("50%", out)



class Reminders(DispatchTest):
    """reminders spec: the dispatcher fires a due reminder into the inbox and wakes the role as for a session's message."""

    registry, codex_bin, codex_calls = Policy.registry, Policy.codex_bin, Policy.codex_calls

    def setUp(self):
        super().setUp()
        self.box.unread(ack=True)

    def due(self, role="steward", **kw):
        from aimost import reminders
        return reminders.add(role, "+5m", "the window", role, now=time.time() - 600, **kw)

    def test_a_due_reminder_is_written_and_wakes_the_role(self):
        self.due()
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        (e,) = [e for _, e in self.box.unread()]
        self.assertEqual(e["kind"], "reminder")
        self.assertEqual(self.n("named 'steward'"), 1)

    def test_a_cli_session_is_woken_by_a_reminder_with_or_without_a_connection(self):
        sid = self.session("hand")
        inbox.set_mode("hand", "cli")
        self.set_agents([{"name": "hand", "sessionId": sid, "status": "idle", "kind": "interactive"}])
        self.due("hand", via="conn", thread="a" * 26)
        self.due("hand")
        self.once()
        self.assertEqual(self.n("named 'hand'"), 1)
        self.assertIn("hand: 2 new in inbox", self.calls())

    def test_a_codex_role_is_woken_by_a_reminder(self):
        self.registry(Policy.codex_entry(self, "steward"))
        self.due()
        self.once()
        self.assertIn("resume sess-1", self.codex_calls())

    def test_an_unread_reminder_is_reported_once(self):
        r = self.due()
        with mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.once()
            told = lambda: [c for c in dm.call_args_list if "has not read its reminder" in c[0][0]]
            self.assertEqual(told(), [], "not before AIMOST_REMIND_ALERT_S")
            self.once(AIMOST_REMIND_ALERT_S="0")
            (call,) = told()
            self.assertIn("steward", call[0][0])
            self.assertIn("the window", call[0][0])
            self.once(AIMOST_REMIND_ALERT_S="0")
            self.assertEqual(len(told()), 1, "once per firing")
        (rec,) = [x for x in trace.read_all() if x["code"] == "reminder-unread"]
        self.assertEqual((rec["role"], rec["data"]["id"]), ("steward", r["id"]))
        self.assertNotIn("the window", json.dumps(trace.read_all()))

    def test_an_unsent_report_is_tried_again(self):
        from aimost import reminders
        self.due()
        (self.tmp / "post").write_text('#!/bin/sh\nexit 1\n')
        with mock.patch.object(dispatch, "_dm_owner", return_value=False) as dm:
            self.once(AIMOST_REMIND_ALERT_S="0")
            self.assertEqual(dm.call_count, 1)
            self.once(AIMOST_REMIND_ALERT_S="0")
            self.assertEqual(dm.call_count, 1, "not every pass: at most every AIMOST_REMIND_RETRY_S")
        self.assertEqual([r for r in trace.read_all() if r["code"] == "reminder-unread"], [])
        with mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.once(AIMOST_REMIND_ALERT_S="0", AIMOST_REMIND_RETRY_S="0")
            self.once(AIMOST_REMIND_ALERT_S="0", AIMOST_REMIND_RETRY_S="0")
            self.assertEqual(dm.call_count, 1, "sent once, then done")
        self.assertEqual(len([r for r in trace.read_all() if r["code"] == "reminder-unread"]), 1)

    def test_many_reports_do_not_stall_a_pass(self):
        for _ in range(5 + 3):
            self.due()
        with mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.once()
            self.once(AIMOST_REMIND_ALERT_S="0")
            self.assertEqual(dm.call_count, 5, "AIMOST_REMIND_REPORTS_PER_PASS, 5 by default")
            self.once(AIMOST_REMIND_ALERT_S="0", AIMOST_REMIND_REPORTS_PER_PASS="2")
            self.assertEqual(dm.call_count, 7)
            self.once(AIMOST_REMIND_ALERT_S="0")
            self.assertEqual(dm.call_count, 8)

    def test_a_read_reminder_is_not_reported(self):
        self.due()
        with mock.patch.object(dispatch, "_dm_owner", return_value=True) as dm:
            self.once()
            self.box.unread(ack=True)
            self.once(AIMOST_REMIND_ALERT_S="0")
            self.assertFalse([c for c in dm.call_args_list if "reminder" in c[0][0]])


class SessionMap(DispatchTest):
    """A pass over roles the map has no valid entry for: each is looked up among all transcripts at most once, though
    both the admission by directory and the adapter's ``find`` ask for it."""

    def test_a_pass_looks_each_role_up_among_all_transcripts_at_most_once(self):
        from aimost import claude_store, connections
        claude_store.forget()
        self.addCleanup(claude_store.forget)
        d = paths.config_dir() / "connections"
        d.mkdir(parents=True)
        (d / "work.env").write_text("SESSIONS=listed\nSESSIONS_CWD=/w\n")
        roles = ["steward"] + [f"r{i}" for i in range(4)]
        for i in range(4):
            self.session(f"r{i}", cwd=f"/w/r{i}", sid=f"S{i}")
            inbox.Inbox(f"r{i}").put("x", sender="owner1")
        paths.wake_list().write_text("version = 1\n" + "".join(f'\n[[entry]]\nname = "{r}"\nrelaunch = "on"\n'
                                                                for r in roles))
        connections._cwd_mem.clear()
        connections._cwd_cache_file().unlink(missing_ok=True)
        claude_store.session_map_file().unlink(missing_ok=True)
        from collections import Counter
        real, asked = claude_store.newest_titled, Counter()

        def spy(name):
            asked[name] += 1
            return real(name)
        with mock.patch.object(claude_store, "newest_titled", spy):
            dispatch.pass_once()
        for r, sid in [("steward", "SID-1")] + [(f"r{i}", f"S{i}") for i in range(4)]:
            self.assertIn(f"-n {r} --resume {sid} ", self.calls())
        self.assertEqual(set(asked), set(roles), "every role without an entry is looked up among all transcripts")
        self.assertEqual(max(asked.values()), 1, f"lookups among all transcripts per role: {dict(asked)}")


class Quiet(DispatchTest):
    """delivery spec, "A quiet session is not handed messages while it compacts itself": a fresh quiet marker of the
    role stops the pass — no nudge, no resume, no owner notice; the pass after the window wakes as before."""

    def mark_quiet(self, role="steward", at=None, name="SID-Q"):
        from aimost import quiet
        d = quiet.quiet_dir()
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{name}.json"
        p.write_text(json.dumps({"sid": name, "title": role, "at": time.time() if at is None else at,
                                 "action": "compact"}))
        return p

    def test_a_quiet_role_is_not_nudged_nor_resumed(self):
        p = self.mark_quiet()
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.box.count(), 1, "the unread event stays in the inbox")
        reasons = [r["data"]["reason"] for r in trace.read_all() if r["code"] == "wake-skipped"]
        self.assertIn("quiet", reasons)
        p.unlink()
        self.once()
        self.assertIn("aimost dispatch → steward: 1 new in inbox — /inbox", self.calls())

    def test_a_closed_quiet_role_is_not_resumed_and_the_owner_is_not_told(self):
        self.mark_quiet()
        self.set_agents([])
        self.once()
        self.assertEqual(self.calls(), "")
        self.assertEqual(self.nrecs.recs, {}, "nobody-to-wake notices wait for the end of the window")

    def test_another_roles_marker_does_not_silence_the_role(self):
        self.mark_quiet(role="someone-else")
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertIn("aimost dispatch → steward: 1 new in inbox — /inbox", self.calls())

    def test_an_expired_marker_does_not_silence_the_role(self):
        self.mark_quiet(at=time.time() - 4000)
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertIn("aimost dispatch → steward: 1 new in inbox — /inbox", self.calls())

    def test_the_skip_is_recorded_once_per_batch(self):
        self.mark_quiet()
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.once()
        skips = [r for r in trace.read_all() if r["code"] == "wake-skipped" and r["data"].get("reason") == "quiet"]
        self.assertEqual(len(skips), 1, "one record per charge of the same unread batch")


class CommandArgv(unittest.TestCase):
    @unittest.skipIf(os.name == "nt", "POSIX quoting")
    def test_a_setting_is_split_in_shell_words_on_posix_even_when_it_names_a_file(self):
        import tempfile
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "my post"
            p.write_text("")
            self.assertEqual(dispatch.command_argv(str(p)), [str(Path(t) / "my"), "post"])


if __name__ == "__main__":
    unittest.main()


class NoWakeNotice(IsolatedTest):
    """The nobody-to-wake message is one owner notice: edited by a new batch of events, deleted by its term."""

    def setUp(self):
        super().setUp()
        self.w = notice_world(self, role="s")
        self.box = inbox.Inbox("s")
        self.box.put("hello", sender="ann", via="t")

    def dm(self):
        return self.w.owner_posts(author=self.w.bot_id)

    def test_one_post_edited_by_a_new_batch_and_deleted_by_its_term(self):
        dispatch.orphan(self.box, 1, "no session", "`claude -n s`")
        (first,) = self.dm()
        self.assertIn("1 unread", first["message"])
        self.assertIn("`claude -n s`", first["message"])
        dispatch.orphan(self.box, 3, "no session", "`claude -n s`")
        (again,) = self.dm()
        self.assertEqual(again["id"], first["id"], "the new batch edits the same post")
        self.assertIn("3 unread", again["message"])
        os.environ["AIMOST_NOTICE_TTL_H"] = "0.0001"
        self.addCleanup(os.environ.pop, "AIMOST_NOTICE_TTL_H", None)
        self.assertEqual(notices.sweep(now=time.time() + 1.0), 1)
        self.assertEqual(self.dm(), [], "the term ended the notice")


class RegistryNotice(IsolatedTest):
    """Registry alerts are owner notices through the relay: one post per cause, edited on a hash change, closed when
    the registry loads again, deleted by their term."""

    def setUp(self):
        super().setUp()
        self.w = notice_world(self)
        self.p = self.tmp / "wake.list"

    def dm(self):
        return self.w.owner_posts(author=self.w.relay_id)

    def test_unreadable_registry_notice_is_edited_on_change_and_closed_when_read(self):
        self.p.write_text("broken\n")
        dispatch._unreadable_registry(self.p, types.SimpleNamespace(error="version 2"))
        (first,) = self.dm()
        self.assertIn("cannot be read", first["message"])
        self.assertIn("version 2", first["message"])
        writes = len(self.w.chat.writes)
        dispatch._unreadable_registry(self.p, types.SimpleNamespace(error="version 2"))
        self.assertEqual(len(self.w.chat.writes), writes, "the same content tells nothing")
        self.p.write_text("broken again\n")
        dispatch._unreadable_registry(self.p, types.SimpleNamespace(error="neither shape"))
        (again,) = self.dm()
        self.assertEqual(again["id"], first["id"], "the changed content edits the same post")
        self.assertIn("neither shape", again["message"])
        dispatch._clear_registry_alert()
        self.assertEqual(self.dm(), [])
        self.assertEqual(notices.keys(), [])

    def test_the_term_deletes_it_and_the_same_broken_file_does_not_repost(self):
        os.environ["AIMOST_NOTICE_TTL_H"] = "0.0001"
        self.addCleanup(os.environ.pop, "AIMOST_NOTICE_TTL_H", None)
        self.p.write_text("broken\n")
        dispatch._unreadable_registry(self.p, types.SimpleNamespace(error="broken"))
        self.assertEqual(len(self.dm()), 1)
        self.assertEqual(notices.sweep(now=time.time() + 1.0), 1)
        self.assertEqual(self.dm(), [])
        dispatch._unreadable_registry(self.p, types.SimpleNamespace(error="broken"))
        self.assertEqual(self.dm(), [], "one notice per change of the file")

    def test_unknown_fields_notices_follow_the_entries(self):
        self.p.write_text("one\n")
        a = {"a": {"unknown_fields": ["x"]}}
        dispatch._tell_unknown_fields(self.p, a)
        (pa,) = self.dm()
        self.assertIn("fields this bridge does not know (x)", pa["message"])
        self.p.write_text("two\n")
        dispatch._tell_unknown_fields(self.p, {"a": {"unknown_fields": ["x"]}, "b": {"unknown_fields": ["y"]}})
        posts = self.dm()
        self.assertEqual(len(posts), 2)
        self.assertEqual(next(p for p in posts if p["id"] != pa["id"])["message"].count("(y)"), 1)
        self.assertEqual(pa["id"], next(p["id"] for p in posts if "fields this bridge does not know (x)"
                                        in p["message"]))
        dispatch._tell_unknown_fields(self.p, {"b": {"unknown_fields": ["y"]}})
        posts = self.dm()
        self.assertEqual(len(posts), 1, "the entry that is gone loses its notice")
        self.assertIn("(y)", posts[0]["message"])
        dispatch._tell_unknown_fields(self.p, {})
        self.assertEqual(self.dm(), [])
        self.assertEqual(notices.keys("registry-unknown:"), [])
