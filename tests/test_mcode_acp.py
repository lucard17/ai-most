"""The ACP worker of a woken ``mcode`` turn and its permission cards (spec: delivery — "A closed ``mcode`` role is woken
over the agent-client protocol", "A permission request of a woken ``mcode`` turn is asked as a chat card"). A fake
``mcode`` on ``AIMOST_MCODE_BIN`` speaks the protocol and logs every request; ``post.Poster`` is a fake that records the
card after the real questions checks and hands back a question id."""

from __future__ import annotations

import helpers  # noqa: F401

import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

from helpers import IsolatedTest

from aimost import dispatch, inbox, mcode_acp, post, questions
from aimost.adapters import mcode as mcode_adapter

FAKE_MCODE = r'''#!__PY__
import json, os, sys

d = os.path.dirname(os.path.abspath(__file__))


def load_scenario():
    try:
        with open(os.path.join(d, "scenario.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def rec(kind, obj):
    with open(os.path.join(d, "events.jsonl"), "a") as f:
        f.write(json.dumps({kind: obj}) + "\n")


def reply(rid, result=None, error=None):
    m = {"jsonrpc": "2.0", "id": rid}
    if error is not None:
        m["error"] = error
    else:
        m["result"] = result
    sys.stdout.write(json.dumps(m) + "\n")
    sys.stdout.flush()


def read_msg():
    while True:
        line = sys.stdin.readline()
        if not line:
            return None
        line = line.strip()
        if not line:
            continue
        try:
            return json.loads(line)
        except ValueError:
            continue


sc = load_scenario()
rec("start", {"argv": sys.argv[1:], "cwd": os.getcwd()})
while True:
    msg = read_msg()
    if msg is None:
        break
    if "method" not in msg:
        rec("response", {"id": msg.get("id"), "result": msg.get("result"), "error": msg.get("error")})
        continue
    method, rid, params = msg.get("method"), msg.get("id"), msg.get("params") or {}
    rec("request", {"method": method, "params": params})
    if method == "initialize":
        reply(rid, {"protocolVersion": 1, "agentCapabilities": {}, "agentInfo": {"name": "fake-mcode", "version": "0"}})
    elif method == "session/load":
        if sc.get("load_error"):
            reply(rid, error={"code": -32002, "message": "Resource not found: " + str(params.get("sessionId"))})
        else:
            reply(rid, {"modes": {}, "models": {}, "configOptions": []})
    elif method == "session/set_config_option":
        if sc.get("config_error") == params.get("configId"):
            reply(rid, error={"code": -32602, "message": "Invalid params: Unsupported value"})
        else:
            reply(rid, {"configOptions": []})
    elif method == "session/prompt":
        for n, r in enumerate(sc.get("requests") or []):
            qid = 100 + n
            sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": qid, "method": "session/request_permission",
                                         "params": {"sessionId": params.get("sessionId"),
                                                    "toolCall": r["toolCall"], "options": r["options"]}}) + "\n")
            sys.stdout.flush()
            while True:
                m = read_msg()
                if m is None:
                    break
                if "method" in m:
                    rec("request", {"method": m["method"], "params": m.get("params") or {}})
                    continue
                rec("response", {"id": m.get("id"), "result": m.get("result"), "error": m.get("error")})
                if m.get("id") == qid:
                    break
        reply(rid, {"stopReason": "end_turn", "usage": {}})
    else:
        rec("unknown", {"method": method})
'''.replace("__PY__", sys.executable)

WRITE_TC = {"toolCallId": "perm_1", "title": "write", "name": "write", "kind": "edit",
            "rawInput": {"path": "/etc/app.conf", "content": "key = 1"}, "locations": [{"path": "/etc/app.conf"}]}
WRITE_OPTIONS = [{"optionId": "allow-once", "name": "Allow once", "kind": "allow_once"},
                 {"optionId": "allow-always", "name": "Always allow", "kind": "allow_always"},
                 {"optionId": "deny", "name": "Deny", "kind": "reject_once"}]


class FakePoster:
    """Stands for ``post.Poster``: records the card spec after the real questions checks, hands back a question id,
    records the cancels; ``fail`` raises PostError from the constructor (no bot, not admitted)."""
    instances = []
    fail = None
    owner = "owner1"
    co_owners = "mc:co1"
    confirmers = ""

    def __init__(self, role, via=None, warn=None):
        if FakePoster.fail:
            raise post.PostError(FakePoster.fail, 3)
        self.role = role
        self.via = via
        self.warn = warn or (lambda m: None)
        self.conn = {"NAME": via or "work", "OWNER": FakePoster.owner, "CO_OWNERS": FakePoster.co_owners,
                     "CONFIRMERS": FakePoster.confirmers}
        self.cards = []
        self.cancelled = []
        FakePoster.instances.append(self)

    def ask(self, spec, **kw):
        spec = questions.check(questions.norm_rec(json.loads(json.dumps(spec))))
        qid = questions.new_id()
        self.cards.append({"qid": qid, "spec": spec, "kw": kw})
        return ["posted (work, post p1) http://x/pl/p1",
                f"question {qid} — the answer comes into the inbox as an answer event"]

    def cancel(self, target, why):
        self.cancelled.append({"q": target, "why": why})
        return [f"question {target} cancelled: {why}"]


class AcpTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        FakePoster.instances = []
        FakePoster.fail = None
        self.work = self.tmp / "work"
        self.work.mkdir()
        self.fake_dir = self.tmp / "fake"
        self.fake_dir.mkdir()
        exe = self.fake_dir / "mcode"
        exe.write_text(FAKE_MCODE)
        exe.chmod(0o755)
        os.environ["AIMOST_MCODE_BIN"] = str(exe)
        os.environ["AIMOST_MCODE_ACP_POLL_S"] = "0.05"
        os.environ["AIMOST_MCODE_ACP_PERM_TIMEOUT_S"] = "5"
        self.entries = {}
        self.set_entry("mc", ["--cwd", str(self.work), "--no-ptc"])

    def set_entry(self, role, args, session="mvs_1"):
        self.entries[role] = {"args": [str(a) for a in args]}
        lines = ["version = 1"]
        for r, e in self.entries.items():
            lines += ["", "[[entry]]", f'name = "{r}"', 'adapter = "mcode"',
                      "args = " + json.dumps(e["args"]), 'relaunch = "on"']
        wl = self.tmp / "wake.list"
        wl.write_text("\n".join(lines) + "\n")
        os.environ["AIMOST_WAKE_LIST"] = str(wl)
        if session:
            mcode_adapter.note_session(role, session)

    def reset_events(self):
        (self.fake_dir / "events.jsonl").unlink(missing_ok=True)

    def scenario(self, **sc):
        (self.fake_dir / "scenario.json").write_text(json.dumps(sc))

    def events(self, kind=None):
        try:
            rows = [json.loads(x) for x in (self.fake_dir / "events.jsonl").read_text().splitlines()]
        except OSError:
            return []
        return [r[k] for r in rows for k in r if kind is None or k == kind]

    def requests(self):
        return self.events("request")

    def methods(self):
        return [r["method"] for r in self.requests()]

    def responses(self):
        return self.events("response")

    def start(self, role="mc", unread=1, **kw):
        rc = {}

        def go():
            rc["rc"] = mcode_acp.run(role, unread, **kw)
        t = threading.Thread(target=go, daemon=True)
        t.start()
        return t, rc

    def wait_card(self, timeout=8.0):
        deadline = time.time() + timeout
        while time.time() < deadline:
            for p in FakePoster.instances:
                if p.cards:
                    return p
            time.sleep(0.02)
        self.fail("no card was asked")


class Worker(AcpTest):
    """delivery: "A closed mcode role is woken over the agent-client protocol"."""

    def test_the_worker_resumes_the_role_session(self):
        self.set_entry("mc", ["--cwd", str(self.work), "--no-ptc", "--append-system-prompt", "be brief",
                              "--permission", "full"])
        self.scenario()
        rc = mcode_acp.run("mc", 2)
        self.assertEqual(rc, 0, mcode_acp.log_path("mc").read_text())
        start = self.events("start")[0]
        self.assertEqual(start["argv"], ["acp", "--no-ptc", "--append-system-prompt", "be brief"])
        self.assertNotIn("--permission", start["argv"], "mcode acp has no permission flag")
        self.assertEqual(os.path.realpath(start["cwd"]), os.path.realpath(self.work))
        reqs = self.requests()
        self.assertEqual([r["method"] for r in reqs],
                         ["initialize", "session/load", "session/set_config_option", "session/prompt"])
        self.assertEqual(reqs[0]["params"], {"protocolVersion": 1, "clientCapabilities": {}})
        self.assertEqual(reqs[1]["params"], {"sessionId": "mvs_1", "cwd": str(self.work), "mcpServers": []})
        self.assertEqual(reqs[2]["params"], {"sessionId": "mvs_1", "configId": "permissionMode", "value": "default"})
        self.assertEqual(reqs[3]["params"], {"sessionId": "mvs_1",
                                             "prompt": [{"type": "text", "text": dispatch.wake_prompt("mc", 2)}]})
        self.assertNotIn("session/new", [r["method"] for r in reqs], "a new session is never created")
        self.assertIn("turn ended (end_turn)", mcode_acp.log_path("mc").read_text())
        self.assertFalse(mcode_acp.marker_path("mc").exists(), "the marker is removed after the turn")

    def test_the_entrys_model_is_set(self):
        self.set_entry("mc", ["--cwd", str(self.work), "--no-ptc", "--model", "minimax/DeepSeek-Flash"])
        self.scenario()
        self.assertEqual(mcode_acp.run("mc", 1), 0)
        models = [r["params"] for r in self.requests() if r["method"] == "session/set_config_option"
                  and r["params"].get("configId") == "model"]
        self.assertEqual(models, [{"sessionId": "mvs_1", "configId": "model", "value": "minimax/DeepSeek-Flash"}])
        self.assertNotIn("--model", self.events("start")[0]["argv"], "the model is set on the session, not passed to acp")
        self.reset_events()
        self.assertEqual(mcode_acp.run("mc", 1, model="minimax/M4"), 0)
        models = [r["params"] for r in self.requests() if r["method"] == "session/set_config_option"
                  and r["params"].get("configId") == "model"]
        self.assertEqual(models, [{"sessionId": "mvs_1", "configId": "model", "value": "minimax/M4"}],
                         "the command line's model wins over the entry's")

    def test_a_failed_load_ends_the_worker(self):
        self.scenario(load_error=True)
        rc = mcode_acp.run("mc", 1)
        self.assertNotEqual(rc, 0)
        log = mcode_acp.log_path("mc").read_text()
        self.assertIn("session/load mvs_1 failed", log)
        self.assertIn("Resource not found", log)
        self.assertNotIn("session/prompt", self.methods())
        self.assertNotIn("session/new", self.methods())

    def test_a_mode_that_cannot_be_set_stops_the_worker(self):
        self.scenario(config_error="permissionMode")
        rc = mcode_acp.run("mc", 1)
        self.assertNotEqual(rc, 0)
        self.assertNotIn("session/prompt", self.methods(), "the turn must not run on the configured mode")
        self.assertIn("permissionMode 'default' refused", mcode_acp.log_path("mc").read_text())

    def test_a_running_worker_is_live(self):
        self.assertFalse(mcode_acp.running("mc"))
        with mcode_acp._hold("mc") as held:
            self.assertTrue(held)
            self.assertTrue(mcode_acp.running("mc"))
            self.assertEqual(mcode_adapter.live("mc"), "busy")
        self.assertFalse(mcode_acp.running("mc"))

    def test_a_missing_lock_is_a_read_only_probe(self):
        self.assertFalse(mcode_acp.worker_dir().exists())
        self.assertFalse(mcode_acp.running("mc"))
        self.assertFalse(mcode_acp.worker_dir().exists(), "a read creates neither the lock file nor its directory")
        self.assertFalse(mcode_acp.lock_path("mc").exists())

    def test_a_model_that_cannot_be_set_stops_the_worker(self):
        self.set_entry("mc", ["--cwd", str(self.work), "--no-ptc", "--model", "minimax/M4"])
        self.scenario(config_error="model")
        rc = mcode_acp.run("mc", 1)
        self.assertNotEqual(rc, 0)
        self.assertNotIn("session/prompt", self.methods(), "the turn must not run on another model")
        self.assertIn("model 'minimax/M4' refused", mcode_acp.log_path("mc").read_text())

    def test_the_acp_arguments_come_from_the_entry(self):
        args = ["--cwd", "/w", "--no-ptc", "--append-system-prompt", "be brief",
                "--append-system-prompt-file=/etc/p.txt", "--permission", "full", "--max-steps", "3"]
        self.assertEqual(mcode_acp.acp_args(args),
                         ["--no-ptc", "--append-system-prompt", "be brief", "--append-system-prompt-file=/etc/p.txt"])

    def test_a_second_worker_does_not_start(self):
        with mcode_acp._hold("mc") as held:
            self.assertTrue(held)
            self.assertEqual(mcode_acp.run("mc", 1), 0)
        self.assertEqual(self.events(), [], "no mcode process was started")


class Permission(AcpTest):
    """delivery: "A permission request of a woken mcode turn is asked as a chat card"."""

    def write_scenario(self):
        self.scenario(requests=[{"toolCall": WRITE_TC, "options": WRITE_OPTIONS}])

    def put_answer(self, role, text, declined=False):
        inbox.Inbox(role).put(text, sender="owner1", kind="answer", via="work", role="owner", thread="t1",
                              declined=declined)

    def press(self, role, card, label):
        title = card["spec"]["parts"][0]["title"]
        self.put_answer(role, f"answer to {card['qid']} item 1 «{title}»: {label}")

    def cover(self):
        return mock.patch.object(post, "Poster", FakePoster)

    def card_for(self, role="mc", label=None):
        self.write_scenario()
        t, rc = self.start(role)
        poster = self.wait_card()
        card = poster.cards[-1]
        if label is not None:
            self.press(role, card, label)
        t.join(timeout=10)
        self.assertFalse(t.is_alive(), "the worker finished")
        self.assertEqual(rc["rc"], 0, mcode_acp.log_path(role).read_text())
        return poster, card

    def test_the_card_goes_to_the_thread_of_the_wake(self):
        os.environ["AIMOST_MCODE_ACP_PERM_TIMEOUT_S"] = "7.2"
        inbox.Inbox("mc").put("please do it", sender="owner1", via="work", role="owner", thread="t1")
        with self.cover():
            poster, card = self.card_for(label="Allow once")
        kw = card["kw"]
        self.assertEqual((kw.get("thread"), kw.get("channel")), ("t1", "dm"))
        self.assertEqual(kw.get("to"), "owner1,co1", "the owner and the role's co-owner")
        self.assertAlmostEqual(kw.get("ttl"), 7.2 / 3600, places=9, msg="ttl is the timeout in hours")
        self.assertEqual(poster.via, "work")

    def test_the_card_goes_to_the_owners_last_word_when_the_wake_is_read(self):
        box = inbox.Inbox("mc")
        box.put("please do it", sender="owner1", via="work", role="owner", thread="t9")
        box.unread(ack=True)   # the hook of the turn has read the wake: only the owner's word mark is left
        with self.cover():
            poster, card = self.card_for(label="Allow once")
        kw = card["kw"]
        self.assertEqual((kw.get("thread"), poster.via), ("t9", "work"), "owner_at names the thread of the wake")

    def test_the_card_falls_back_to_the_connections_direct_message(self):
        with mock.patch.object(mcode_acp.connections, "own_connection", return_value={"NAME": "conn7"}):
            with self.cover():
                poster, card = self.card_for(label="Allow once")
        kw = card["kw"]
        self.assertEqual((kw.get("thread"), poster.via), ("", "conn7"), "no thread and no owner request: the DM")

    def test_an_allow_once_press_answers_the_request(self):
        with self.cover():
            poster, card = self.card_for(label="Allow once")
        part = card["spec"]["parts"][0]
        self.assertEqual(part["options"], ["Allow once", "Always allow", "Deny"])
        self.assertEqual(part.get("rec"), 1, "the first allow_once option is recommended")
        self.assertEqual(len(part.get("explain") or []), 3)
        self.assertTrue(all(part["explain"]), "every button carries its meaning")
        self.assertTrue(part["title"].startswith("mcode (mc) asks: write"), part["title"])
        self.assertIn("/etc/app.conf", part["title"])
        self.assertLessEqual(len(part["title"]), questions.TITLE_MAX)
        self.assertIn("write", part["text"])
        self.assertIn("edit", part["text"])
        self.assertIn("key = 1", part["text"])
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "selected", "optionId": "allow-once"}})

    def test_a_deny_press_answers_its_option(self):
        with self.cover():
            poster, card = self.card_for(label="Deny")
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "selected", "optionId": "deny"}})

    def test_a_declined_card_cancels_the_request(self):
        self.write_scenario()
        with self.cover():
            t, rc = self.start()
            poster = self.wait_card()
            card = poster.cards[-1]
            dtitle = " ".join(questions.title(card["spec"]).split())
            self.put_answer("mc", f"question {card['qid']} «{dtitle}» declined by @owner1 — there is no answer to wait "
                                  "for", declined=True)
            t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(rc["rc"], 0)
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "cancelled"}})
        self.assertEqual(poster.cancelled, [])

    def test_a_free_text_answer_cancels_the_request(self):
        self.write_scenario()
        with self.cover():
            t, rc = self.start()
            poster = self.wait_card()
            card = poster.cards[-1]
            title = card["spec"]["parts"][0]["title"]
            self.put_answer("mc", f"answer to {card['qid']} item 1 «{title}»: rewrite the file\n"
                                  f"{inbox.FREE_TEXT_MARK} — before acting, retell it")
            t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(rc["rc"], 0)
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "cancelled"}})
        self.assertEqual(poster.cancelled, [])

    def test_an_unknown_label_cancels_the_request(self):
        self.write_scenario()
        with self.cover():
            t, rc = self.start()
            poster = self.wait_card()
            card = poster.cards[-1]
            self.press("mc", card, "Maybe later")
            t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(rc["rc"], 0)
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "cancelled"}})
        self.assertIn("matches no option", mcode_acp.log_path("mc").read_text())

    def test_no_press_in_time_cancels_the_request(self):
        os.environ["AIMOST_MCODE_ACP_PERM_TIMEOUT_S"] = "0.3"
        self.write_scenario()
        with self.cover():
            t, rc = self.start()
            poster = self.wait_card()
            card = poster.cards[-1]
            t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(rc["rc"], 0)
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "cancelled"}})
        self.assertEqual(len(poster.cancelled), 1)
        self.assertEqual(poster.cancelled[0]["q"], card["qid"])
        self.assertIn("0.3", poster.cancelled[0]["why"])
        self.assertIn("no press within 0.3 s", mcode_acp.log_path("mc").read_text())

    def test_the_answer_is_consumed_only_when_it_is_alone(self):
        self.set_entry("mc2", ["--cwd", str(self.work), "--no-ptc"])
        with self.cover():
            poster, card = self.card_for(label="Allow once")
        box = inbox.Inbox("mc")
        self.assertEqual((box.cursor(), box.unread()), (1, []), "the lone answer event was consumed")
        self.assertEqual(inbox.owner_at("mc")[1:], ("work", "t1"), "the answer's word is recorded for the next card")

        self.reset_events()
        FakePoster.instances = []
        box2 = inbox.Inbox("mc2")
        box2.put("other", sender="owner1", via="work", role="owner", thread="t0")
        self.write_scenario()
        with self.cover():
            t, rc = self.start("mc2")
            poster = self.wait_card()
            card = poster.cards[-1]
            self.press("mc2", card, "Allow once")
            t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(rc["rc"], 0)
        self.assertEqual(box2.cursor(), 0)
        left = box2.unread()
        self.assertEqual(len(left), 2, "the answer stays unread beside the other event")
        self.assertIn("answer to", left[1][1]["text"])
        self.assertEqual(self.responses()[0]["result"],
                         {"outcome": {"outcome": "selected", "optionId": "allow-once"}})

    def test_a_question_of_mcode_gets_its_options(self):
        tc = {"toolCallId": "perm_q", "title": "Which file should I change?", "name": "ask_user", "kind": "other",
              "rawInput": {}}
        opts = [{"optionId": "questionnaire:ask_abc:target_opt1", "name": "src/a.py", "kind": "allow_once"},
                {"optionId": "questionnaire:ask_abc:target_opt2", "name": "src/b.py", "kind": "allow_once"},
                {"optionId": "questionnaire:ask_abc:cancel", "name": "Cancel", "kind": "reject_once"}]
        self.scenario(requests=[{"toolCall": tc, "options": opts}])
        with self.cover():
            t, rc = self.start()
            poster = self.wait_card()
            card = poster.cards[-1]
            self.press("mc", card, "src/b.py")
            t.join(timeout=10)
        self.assertFalse(t.is_alive())
        self.assertEqual(rc["rc"], 0)
        part = card["spec"]["parts"][0]
        self.assertEqual(part["title"], "Which file should I change?")
        self.assertEqual(part["options"], ["src/a.py", "src/b.py", "Cancel"])
        self.assertIsNone(part.get("rec"), "mcode's own question recommends no option")
        self.assertEqual(self.responses()[0]["result"],
                         {"outcome": {"outcome": "selected", "optionId": "questionnaire:ask_abc:target_opt2"}})

    def test_a_card_that_cannot_be_posted_cancels_the_request(self):
        FakePoster.fail = "session mc has no bot in connection work — nothing posted"
        self.write_scenario()
        with self.cover():
            rc = mcode_acp.run("mc", 1)
        self.assertEqual(rc, 0, "the turn goes on")
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "cancelled"}})
        log = mcode_acp.log_path("mc").read_text()
        self.assertIn("could not be posted", log)
        self.assertIn("turn ended (end_turn)", log)

    def test_a_request_with_too_few_options_is_cancelled(self):
        self.scenario(requests=[{"toolCall": WRITE_TC,
                                 "options": [{"optionId": "deny", "name": "Deny", "kind": "reject_once"}]}])
        with self.cover():
            rc = mcode_acp.run("mc", 1)
        self.assertEqual(rc, 0, "the turn goes on")
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "cancelled"}})
        self.assertEqual(FakePoster.instances, [], "no card is asked")
        self.assertIn("cannot be a card", mcode_acp.log_path("mc").read_text())
        # an option with an empty optionId is no usable option either
        self.reset_events()
        self.scenario(requests=[{"toolCall": WRITE_TC,
                                 "options": WRITE_OPTIONS[:2] + [{"optionId": "", "name": "Deny", "kind": "reject_once"}]}])
        with self.cover():
            rc = mcode_acp.run("mc", 1)
        self.assertEqual(rc, 0, "the turn goes on")
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "cancelled"}})
        self.assertEqual(FakePoster.instances, [], "no card is asked")

    def test_a_long_detail_is_clipped_in_the_title(self):
        tc = dict(WRITE_TC, rawInput={"path": "/x/" + "a" * 500})
        self.scenario(requests=[{"toolCall": tc, "options": WRITE_OPTIONS}])
        with self.cover():
            t, rc = self.start()
            poster = self.wait_card()
            card = poster.cards[-1]
            self.press("mc", card, "Deny")
            t.join(timeout=10)
        self.assertFalse(t.is_alive())
        title = card["spec"]["parts"][0]["title"]
        self.assertLessEqual(len(title), questions.TITLE_MAX)
        self.assertTrue(title.endswith("…"), title[-8:])

    def test_long_and_duplicate_option_names_fit_the_button_limit(self):
        long = "Allow this very particular and extremely long action name once"
        opts = [{"optionId": "a", "name": "Allow once", "kind": "allow_once"},
                {"optionId": "b", "name": "Allow once", "kind": "allow_always"},
                {"optionId": "c", "name": long, "kind": "reject_once"}]
        self.scenario(requests=[{"toolCall": WRITE_TC, "options": opts}])
        with self.cover():
            t, rc = self.start()
            poster = self.wait_card()
            card = poster.cards[-1]
            self.press("mc", card, card["spec"]["parts"][0]["options"][1])
            t.join(timeout=10)
        self.assertFalse(t.is_alive())
        labels = card["spec"]["parts"][0]["options"]
        self.assertEqual(labels[:2], ["Allow once", "Allow once (2)"])
        self.assertLessEqual(max(len(x) for x in labels), questions.OPTION_MAX)
        self.assertEqual(self.responses()[0]["result"], {"outcome": {"outcome": "selected", "optionId": "b"}})


if __name__ == "__main__":
    unittest.main()
