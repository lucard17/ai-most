"""``aimost ask`` — the question registry for hooks and a local panel (questions spec, "The `aimost ask` command";
authority: "A panel answer is the owner's word"; extensions: the command-line contract).

The command runs in-process (``cli_ask.main``) against the fake chat with a real edge (``test_mirror.MirrorWorld``)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import time
from unittest import mock

from fakes import SessionTest
from test_mirror import DIALOG, MirrorWorld

from aimost import askstore, cli_ask, inbox, mirror, paths


HARNESS_ENV = ("CLAUDECODE", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_THREAD_ID")


class AskCli(MirrorWorld):
    def setUp(self):
        super().setUp()
        saved = {k: os.environ.pop(k) for k in list(os.environ) if k in HARNESS_ENV or k.startswith("__MAVIS_MCODE_TOOLS_")}
        self.addCleanup(os.environ.update, saved)

    def run_ask(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cli_ask.main(list(args))
        return code, out.getvalue(), err.getvalue()

    def js(self, *args, code=0):
        rc, out, err = self.run_ask(*args, "--json")
        self.assertEqual(rc, code, out + err)
        return json.loads(out)

    def local(self, title="Deploy now?", options=("yes", "later")):
        return self.js("new", "--role", self.ROLE, "--local", title, *options)["q"]

    def carded(self):
        f = self.tmp / "dialog.json"
        f.write_text(json.dumps(DIALOG))
        d = self.js("new", "--role", self.ROLE, "--dialog", str(f), "--session", "s1", "--tool", "tu1")
        self.assertTrue(d["post"], d)
        return d["q"]

    def events(self, role=None):
        return [e for _, e in inbox.Inbox(role or self.ROLE).unread(ack=True)]


class Command(AskCli):
    def test_new_prints_its_fields(self):
        d = self.js("new", "--role", self.ROLE, "--local", "Deploy now?", "yes", "later")
        self.assertEqual(set(d), {"q", "post", "link", "mirror", "state"})
        self.assertEqual((d["post"], d["link"], d["state"]), (None, None, "open"))
        q = self.carded()
        d = self.js("show", q)
        self.assertEqual((d["asked"], d["mirror"], d["session"], d["tool"]), ("terminal", "dm", "s1", "tu1"))
        self.assertIn(f"/t/pl/{d['post']}", d["link"])

    def test_new_with_a_spec_file(self):
        f = self.tmp / "spec.json"
        f.write_text(json.dumps({"parts": [{"title": "Ship?", "options": ["yes", "no"]}]}))
        d = self.js("new", "--role", self.ROLE, "--spec", str(f))
        self.assertTrue(d["post"])

    def test_ls_and_show(self):
        q = self.local()
        d = self.js("ls", "--open")
        (row,) = d["questions"]
        self.assertEqual(set(row), set(cli_ask.FIELDS))
        self.assertEqual((row["q"], row["role"], row["asked"], row["state"]), (q, self.ROLE, "local", "open"))
        self.assertEqual(row["spec"]["parts"][0]["options"], ["yes", "later"])
        self.assertEqual(self.js("show", q)["q"], q)
        self.assertEqual(self.js("ls", "--role", "nobody")["questions"], [])
        rc, out, _ = self.run_ask("ls")
        self.assertEqual(rc, 0)
        self.assertIn(q, out)

    def test_a_question_closed_in_chat_shows_closed_at_once(self):
        q = self.carded()
        card = self.chat.posts[askstore.asks(self.ROLE)[q]["post"]]
        self.press_button(card, next(n for n in self.buttons(card) if n.endswith("now")))
        self.assertEqual(self.js("show", q)["state"], "answered", "from the server, before the bridge's pass")
        self.assertEqual(self.js("ls", "--open")["questions"], [])

    def test_cancel(self):
        q = self.local()
        d = self.js("cancel", q, "moot")
        self.assertEqual(d["state"], "cancelled")
        q2 = self.carded()
        self.js("cancel", q2, "moot")
        card = self.chat.posts[askstore.asks(self.ROLE)[q2]["post"]]
        self.assertTrue(card["message"].startswith("⏹ Question cancelled: moot"))

    def test_usage(self):
        self.assertEqual(self.run_ask()[0], 2)
        self.assertEqual(self.run_ask("nope")[0], 2)
        self.assertEqual(self.run_ask("new", "Q?", "a", "b")[0], 2, "no --role")
        q = self.local()
        self.assertEqual(self.run_ask("answer", q, "--option", "1")[0], 2, "no --where")
        self.assertEqual(self.run_ask("answer", q, "--option", "9", "--where", "panel")[0], 2)
        self.assertEqual(askstore.asks(self.ROLE)[q]["state"], "open")

    def test_no_by(self):
        q = self.local()
        rc, out, err = self.run_ask("answer", q, "--option", "1", "--where", "panel", "--by", "mallory")
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(askstore.asks(self.ROLE)[q]["state"], "open")
        self.assertEqual(self.events(), [])

    def test_the_command_cannot_answer_for_the_terminal(self):
        q = self.carded()
        before = json.dumps(self.chat.posts[askstore.asks(self.ROLE)[q]["post"]], sort_keys=True)
        rc, out, err = self.run_ask("answer", q, "--option", "1", "--where", "terminal")
        self.assertEqual(rc, 2)
        self.assertIn("--where panel", err)
        rec = askstore.asks(self.ROLE)[q]
        self.assertEqual((rec["state"], rec.get("where")), ("open", None))
        self.assertEqual(json.dumps(self.chat.posts[rec["post"]], sort_keys=True), before, "the card is unchanged")

    def test_a_panel_answers_a_carded_question(self):
        q = self.carded()
        rec = askstore.asks(self.ROLE)[q]
        d = self.js("answer", q, "--option", "1", "--where", "panel")
        self.assertEqual((d["result"], d["where"]), ("accepted", "panel"))
        card = self.chat.posts[rec["post"]]
        self.assertTrue(card["message"].startswith("✅ Ответ дан в панели: now"), card["message"])
        self.assertEqual(self.buttons(card), {})
        self.assertEqual(askstore.asks(self.ROLE)[q]["where"], "panel")
        (e,) = self.events()
        self.assertEqual(e["kind"], "answer")

    def test_already(self):
        q = self.local()
        self.js("answer", q, "--option", "2", "--where", "panel")
        d = self.js("answer", q, "--option", "1", "--where", "panel", code=1)
        self.assertEqual((d["result"], d["where"], d["answer"]), ("already", "panel", {"1": "later"}))


class NoTool(AskCli):
    def test_new_without_a_tool_is_local_and_never_an_orphan(self):
        d = self.js("new", "--role", self.ROLE, "Deploy now?", "yes", "later")
        self.assertTrue(d["post"], "a card is still posted")
        rec = askstore.asks(self.ROLE)[d["q"]]
        self.assertEqual(rec["asked"], "local")
        self.assertEqual(mirror.sweep(self.ROLE), [])
        self.assertEqual(askstore.asks(self.ROLE)[d["q"]]["state"], "open")


class Unreachable(AskCli):
    def test_a_card_for_a_role_no_connection_admits_is_refused(self):
        rc, out, err = self.run_ask("new", "--role", "drone", "Deploy now?", "yes", "later")
        self.assertEqual(rc, 2, out + err)
        self.assertIn("--local", err)
        self.assertEqual(askstore.asks("drone"), {}, "nothing written")
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.run_ask("new", "--role", "drone", "--local", "Deploy now?", "yes", "later")[0], 0)


class InsideASession(AskCli):
    """``new`` and ``answer`` refuse inside an agent harness session's shell, whatever the hooks saw."""

    def test_refused_inside_a_harness_session(self):
        q = self.local()
        for env in ({"CLAUDECODE": "1"}, {"__MAVIS_MCODE_TOOLS_X": "1"}, {"CODEX_SANDBOX": "seatbelt"}):
            with mock.patch.dict(os.environ, env):
                for args in (("answer", q, "--option", "1", "--where", "panel"),
                             ("new", "--role", self.ROLE, "--local", "Q?", "a", "b")):
                    rc, out, err = self.run_ask(*args)
                    self.assertEqual(rc, 2, (env, args, out))
                    self.assertIn("session", err)
                self.assertEqual(self.run_ask("ls")[0], 0, "reading passes")
                self.assertEqual(self.run_ask("show", q)[0], 0)
        self.assertEqual(askstore.asks(self.ROLE)[q]["state"], "open")
        self.assertEqual(len(askstore.asks(self.ROLE)), 1, "nothing new written")


class Contract(AskCli):
    """extensions: a panel reads the questions and answers through the documented command."""

    def test_a_panel_lists_and_answers(self):
        q = self.local()
        (row,) = self.js("ls", "--open")["questions"]
        self.assertEqual((row["q"], row["spec"]["parts"][0]["options"]), (q, ["yes", "later"]))
        d = self.js("answer", q, "--option", "2", "--where", "panel")
        self.assertEqual((d["result"], d["where"], d["by"], d["answer"]), ("accepted", "panel", "ann", {"1": "later"}))
        (e,) = self.events()
        self.assertEqual(e["kind"], "answer")
        self.assertEqual(self.js("ls", "--open")["questions"], [])
        self.assertEqual(self.js("show", q)["where"], "panel")

    def test_place(self):
        """A watchdog asks whether the owner sits: the documented fields, exit 0; in a session's shell too."""
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            d = self.js("place", self.ROLE)
        self.assertEqual(set(d), {"role", "sits", "place", "typed_at", "chat_at", "via", "thread", "window_s"})
        self.assertEqual((d["role"], d["sits"], d["window_s"]), (self.ROLE, False, 600))


class Place(AskCli):
    """questions: ``aimost ask place`` — whether the owner sits in the role's session, and where a question goes."""

    def setUp(self):
        super().setUp()
        inbox.set_mode(self.ROLE, "auto")
        net = mock.patch("aimost.mattermost.api", side_effect=AssertionError("a network call"))
        net.start()
        self.addCleanup(net.stop)

    def session(self, *recs, name=None):
        """The Claude Code session of the role's name, with these records."""
        d = self.tmp / "home" / ".claude" / "projects" / "p"
        d.mkdir(parents=True, exist_ok=True)
        f = d / "5e55.jsonl"
        f.write_text("".join(json.dumps(r) + "\n" for r in (
            {"type": "custom-title", "customTitle": name or self.ROLE, "sessionId": "5e55"},) + recs))
        return f

    def chat_word(self, ago, via="t"):
        paths.marks_dir().mkdir(parents=True, exist_ok=True)
        (paths.marks_dir() / f"{self.ROLE}.owner-at").write_text(f"{int(time.time()) - ago} {via} th1\n")

    def test_sits_after_recent_typing(self):
        self.session(SessionTest.user("human", "do X", offset_s=-300))
        self.chat_word(ago=600)
        d = self.js("place", self.ROLE)
        self.assertEqual((d["sits"], d["place"], d["via"], d["thread"]), (True, "terminal", "", ""))
        self.assertAlmostEqual(d["typed_at"], time.time() - 300, delta=3)
        self.assertAlmostEqual(d["chat_at"], time.time() - 600, delta=3)

    def test_a_later_chat_word_moves_the_question_not_the_owner(self):
        self.session(SessionTest.user("human", "do X", offset_s=-300))
        self.chat_word(ago=60)
        d = self.js("place", self.ROLE)
        self.assertEqual((d["sits"], d["place"], d["via"], d["thread"]), (True, "chat", "t", "th1"))
        inbox.set_mode(self.ROLE, "cli")
        self.assertEqual(self.js("place", self.ROLE)["place"], "terminal", "label cli: sitting is enough")
        inbox.set_mode(self.ROLE, "chat")
        self.assertEqual(self.js("place", self.ROLE)["place"], "chat")

    def test_typing_past_the_window(self):
        f = self.session(SessionTest.user("human", "do X", offset_s=-700))
        for args in ((), ("--transcript", str(f))):
            d = self.js("place", self.ROLE, *args)
            self.assertEqual((d["sits"], d["place"]), (False, "chat"))
            self.assertAlmostEqual(d["typed_at"], time.time() - 700, delta=3)
        with mock.patch.dict(os.environ, {"AIMOST_ASK_TERMINAL_S": "900"}):
            d = self.js("place", self.ROLE)
        self.assertEqual((d["sits"], d["window_s"]), (True, 900))

    def test_typing_in_the_future_does_not_count(self):
        """The clock stepped back: a typing an hour ahead is not sitting, and does not hide the typing of now."""
        self.session(SessionTest.user("human", "do X", offset_s=3600))
        self.assertEqual((self.js("place", self.ROLE)["sits"], self.js("place", self.ROLE)["place"]), (False, "chat"))
        self.session(SessionTest.user("human", "do X", offset_s=3600), SessionTest.queued("human", -5))
        self.assertTrue(self.js("place", self.ROLE)["sits"])
        self.session(SessionTest.user("human", "do X", offset_s=30))
        self.assertTrue(self.js("place", self.ROLE)["sits"], "a small skew is no step")

    def test_a_bad_window_reads_as_the_default(self):
        self.session(SessionTest.user("human", "do X", offset_s=-300))
        for bad in ("ten", "0", "-5", "nan", "inf", " "):
            with mock.patch.dict(os.environ, {"AIMOST_ASK_TERMINAL_S": bad}):
                d = self.js("place", self.ROLE)
            self.assertEqual((d["sits"], d["window_s"]), (True, 600), bad)

    def test_the_transcript_is_named(self):
        f = self.session(SessionTest.user("human", "do X", offset_s=-60), name="another")
        self.assertFalse(self.js("place", self.ROLE)["sits"])
        self.assertTrue(self.js("place", self.ROLE, "--transcript", str(f))["sits"])

    def test_a_role_without_a_bot(self):
        d = self.js("place", "probe")
        self.assertEqual((d["sits"], d["place"]), (False, "chat"))
        f = self.session(SessionTest.user("human", "do X", offset_s=-60), name="probe")
        self.assertEqual(self.js("place", "probe", "--transcript", str(f))["place"], "terminal")

    def test_no_session_does_not_sit(self):
        d = self.js("place", self.ROLE)
        self.assertEqual((d["sits"], d["place"], d["typed_at"]), (False, "chat", 0))
        self.assertEqual(self.run_ask("place", "not a role name", "--json")[0], 2)
        self.assertEqual(self.run_ask("place")[0], 2)

    def test_the_line_without_json(self):
        rc, out, _ = self.run_ask("place", self.ROLE)
        self.assertEqual((rc, out.count("\n")), (0, 1))
        self.assertIn("does not sit", out)
        self.session(SessionTest.user("human", "do X", offset_s=-300))
        rc, out, _ = self.run_ask("place", self.ROLE)
        self.assertEqual(rc, 0)
        self.assertNotIn("does not sit", out)
        self.assertIn(f"sits in {self.ROLE}", out)
        self.assertIn(time.strftime("%H:%M", time.localtime(time.time() - 300)), out)


class PanelWeight(AskCli):
    """authority: a panel answer weighs as the owner's word for a question with or without a card."""

    def test_a_question_without_a_card(self):
        q = self.local()
        self.js("answer", q, "--text", "ship it now", "--where", "panel")
        (e,) = self.events()
        self.assertEqual((e["kind"], e["role"], e["from"]), ("answer", "owner", "ann"))
        self.assertIn("ship it now", e["text"])

    def test_a_question_with_a_card(self):
        q = self.carded()
        card = self.chat.posts[askstore.asks(self.ROLE)[q]["post"]]
        stale = next(iter(self.buttons(card).values()))
        d = self.js("answer", q, "--option", "1", "--where", "panel")
        self.assertEqual((d["result"], d["where"]), ("accepted", "panel"))
        got = self.chat.posts[card["id"]]
        self.assertTrue(got["message"].startswith("✅ Ответ дан в панели: now"), got["message"])
        self.assertEqual(self.buttons(got), {}, "no button is left")
        self.assertEqual(got["props"]["aimost_answered"]["where"], "panel")
        (e,) = self.events()
        self.assertEqual((e["kind"], e["role"], e["q"]), ("answer", "owner", q))
        code, res = self.edge_obj.handle_action({"user_id": self.ann, "post_id": card["id"], "trigger_id": "T",
                                                 "context": stale})
        self.assertIn("the press is not taken", res["ephemeral_text"])
        self.assertEqual(self.rec()["where"], "panel")

    def test_a_local_panel_answers(self):
        """The spec's scenario: a question without a card, then another whose mirror card is open."""
        q1, q2 = self.local(), self.carded()
        self.assertEqual(self.js("answer", q1, "--option", "1", "--where", "panel")["result"], "accepted")
        self.assertEqual(self.js("answer", q2, "--option", "1", "--where", "panel")["result"], "accepted")
        self.assertEqual({e["q"] for e in self.events()}, {q1, q2})

    def test_a_panel_answer_after_a_press_gets_the_chat_answer(self):
        q = self.carded()
        card = self.chat.posts[askstore.asks(self.ROLE)[q]["post"]]
        self.press_button(card, next(n for n in self.buttons(card) if n.endswith("now")))
        d = self.js("answer", q, "--option", "2", "--where", "panel", code=1)
        self.assertEqual((d["result"], d["where"]), ("already", "chat"))
        self.assertNotIn("aimost_answered", self.chat.posts[card["id"]]["props"])
        self.assertEqual(self.events(), [], "no panel answer event")

    def test_without_a_connection_by_is_the_os_user(self):
        for f in (paths.config_dir() / "connections").glob("*.env"):
            f.unlink()
        q = mirror.new("solo", mirror.dialog_spec(DIALOG), local=True)["q"]
        import getpass
        self.assertEqual(self.js("answer", q, "--option", "1", "--where", "panel")["by"], getpass.getuser())
