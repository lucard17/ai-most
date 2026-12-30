"""Mirror cards of terminal questions and the one answer of every question (questions spec: "Every question is in the
registry", "A question asked in the terminal gets a mirror card", "One answer closes the question everywhere"; delivery:
"Relay bot for sessions without a bot" — the mirror exception).

The world: a fake chat with a real edge behind ``/commands/execute`` (``attested.ChatWorld``), the owner ``ann``, the role
``ops`` with its own bot, the relay bot ``relay``; the hooks are run as Claude Code runs them (``hooks.run``)."""

from __future__ import annotations

import json
import os
import time
from unittest import mock

from attested import CARD, ChatWorld
from fakes import SessionTest
from helpers import IsolatedTest

from aimost import askstore, attest, dispatch, hooks, inbox, mirror, paths, post as postmod, questions, waiting
from aimost.names import P

DIALOG = {"questions": [{"question": "Restart the worker?", "header": "Restart", "multiSelect": False,
                         "options": [{"label": "now", "description": "drops the queue"},
                                     {"label": "tonight", "description": "after the batch"}]}]}
TWO = {"questions": [DIALOG["questions"][0],
                     {"question": "Which hosts?", "header": "Hosts", "multiSelect": True,
                      "options": [{"label": "a1", "description": ""}, {"label": "a2", "description": ""},
                                  {"label": "a3", "description": ""}]}]}


class MirrorWorld(ChatWorld, IsolatedTest):
    ROLE = "ops"
    ENV = "EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\nRELAY=relay\n"

    def setUp(self):
        super().setUp()
        self.chat_world(self.ROLE, env=self.ENV)
        self.relay = self.chat.user("ann-relay", bot=True, owner=self.ann)
        (paths.config_dir() / "bots" / "t" / "relay").write_text("tok-relay")
        self.tok["tok-relay"] = self.relay
        (paths.config_dir() / "default").write_text("t\n")
        self.start_edge()
        inbox.Inbox(self.ROLE)                         # the bridge is installed: the inbox directory exists
        inbox.set_mode(self.ROLE, "cli")
        os.environ["AIMOST_ROLE"] = self.ROLE
        self.work = self.chat.channel(self.team, "work", "O", {self.ann, self.bot})
        self.root = self.chat.post(self.work, self.ann, "deploy the worker")

    # ── the hooks as Claude Code runs them
    def dialog(self, tool="tu1", tool_input=DIALOG, role=None, **kw):
        if role:
            os.environ["AIMOST_ROLE"] = role
            inbox.Inbox(role)
            inbox.set_mode(role, "cli")
        inp = dict(session_id="s1", hook_event_name="PreToolUse", tool_name="AskUserQuestion", tool_use_id=tool,
                   tool_input=tool_input, **kw)
        # the owner sits in the session: they typed into it a minute ago, so the ask guard lets the dialog through
        inp.setdefault("transcript_path", str(self.tmp / "typed.jsonl"))
        with open(inp["transcript_path"], "a") as f:
            f.write(json.dumps(SessionTest.user("human", "do X", offset_s=-60)) + "\n")
        return hooks.run("ask-guard", json.dumps(inp), harness="claude")

    def answered(self, answers, tool="tu1", tool_input=DIALOG):
        inp = dict(session_id="s1", hook_event_name="PostToolUse", tool_name="AskUserQuestion", tool_use_id=tool,
                   tool_input=tool_input, tool_response={"questions": tool_input["questions"], "answers": answers})
        return hooks.run("ask-mirror", json.dumps(inp), harness="claude")

    def inbox_after(self, tool="tu1"):
        inp = dict(session_id="s1", hook_event_name="PostToolUse", tool_name="AskUserQuestion", tool_use_id=tool,
                   tool_input=DIALOG)
        return hooks.run("inbox", json.dumps(inp), harness="claude")

    def rec(self, role=None):
        (r,) = askstore.asks(role or self.ROLE).values()
        return r

    def card(self):
        (c,) = self.cards()
        return self.chat.posts[c["id"]]

    def text_of(self, post):
        return post["message"] + "\n" + "\n".join(
            (a.get("title") or "") + "\n" + (a.get("text") or "") for a in post["props"].get("attachments") or [])

    def chat_event(self, thread, via="t", role=None):
        box = inbox.Inbox(role or self.ROLE)
        box.put("go on", sender="ann", kind="message", via=via, role="owner", thread=thread)
        box.unread(ack=True)

    def seen(self, pid):
        waiting.on_post(self.conn(), json.loads(json.dumps(self.chat.posts[pid])), force=True)

    def events(self, role=None):
        return [e for _, e in inbox.Inbox(role or self.ROLE).unread(ack=True)]


class Registry(MirrorWorld):
    def test_a_question_without_a_bot(self):
        """A session no connection can reach: the record only — asked terminal, the ids, the spec, no card."""
        t = paths.config_dir() / "connections" / "t.env"
        t.write_text(t.read_text().replace("RELAY=relay\n", ""))
        dialog = {"questions": [{"question": "Deploy now?", "header": "", "multiSelect": False,
                                 "options": [{"label": "yes"}, {"label": "later"}]}]}
        r = self.dialog(tool="tu9", tool_input=dialog, role="probe")
        self.assertEqual(r.stdout, "", "the dialog opens")
        rec = self.rec("probe")
        self.assertEqual((rec["asked"], rec["session"], rec["tool"], rec["post"], rec["state"], rec["mirror"]),
                         ("terminal", "s1", "tu9", None, "open", "no-connection"))
        self.assertEqual(rec["spec"]["parts"][0]["options"], ["yes", "later"])
        self.assertEqual(rec["spec"]["parts"][0]["title"], "Deploy now?")
        self.assertEqual(self.cards(), [])

    def test_a_card_question_keeps_asked_chat_and_its_spec(self):
        postmod.Poster(self.ROLE, via="t", warn=lambda m: None).ask(
            {"context": "", "parts": [{"title": "Merge?", "text": "", "options": ["yes :: ship it", "no"], "rec": 1}]})
        rec = self.rec()
        self.assertEqual(rec["asked"], "chat")
        self.assertEqual(rec["spec"]["parts"][0], {"title": "Merge?", "options": ["yes", "no"],
                                                   "explain": ["ship it", ""], "rec": 1})

    def test_an_answered_record_is_not_reopened(self):
        self.dialog()
        self.answered({"Restart the worker?": "tonight"})
        card = self.card()
        self.assertTrue(card["message"].startswith("✅ Ответ дан в терминале: tonight"), card["message"])
        postmod.open_asks(self.ROLE)                                   # the session's reconciliation with the server
        waiting.expire_asks(waiting.context(self.conn()), now_ms=time.time() * 1000 + 10 ** 9)
        askstore.ask_record(self.ROLE, {"q": self.rec()["q"], "state": "cancelled"})   # any later fold
        rec = self.rec()
        self.assertEqual((rec["state"], rec["where"], rec["answer"]), ("answered", "terminal", {"1": "tonight"}))

    def test_a_local_question_posts_nothing(self):
        rec = mirror.new(self.ROLE, mirror.dialog_spec(DIALOG), local=True)
        self.assertEqual((rec["asked"], rec["post"]), ("local", None))
        self.assertEqual(self.cards(), [])


class Post(MirrorWorld):
    def test_a_session_in_cli_asks_in_the_terminal(self):
        r = self.dialog()
        self.assertEqual(r.stdout, "", "the dialog opens")
        card = self.card()
        self.assertEqual(card["channel_id"], self.dm, "the owner's direct message with the ops bot")
        self.assertEqual(card["props"][CARD]["requester"], self.bot)
        text = self.text_of(card)
        self.assertIn("Restart the worker?", text)
        self.assertIn("asked in the terminal of session ops — a press here reaches the session when its dialog "
                      "closes", text)
        names = list(self.buttons(card))
        self.assertTrue(any(n.endswith("now") for n in names) and any(n.endswith("tonight") for n in names), names)
        self.assertIn(questions.CUSTOM, names, "every part takes a free-text answer")
        rec = self.rec()
        self.assertEqual((rec["post"], rec["mirror"], rec["asked"], rec["tool"]), (card["id"], "dm", "terminal", "tu1"))

    def test_a_multiple_choice_is_typed_as_numbers(self):
        self.dialog(tool_input=TWO)
        part = self.rec()["spec"]["parts"][1]
        self.assertTrue(part["multi"])
        self.assertIn("• 1 — a1", part["text"])
        self.assertIn("• 3 — a3", part["text"])
        self.assertEqual(mirror.map_multi(part, "1,3"), "a1, a3")
        self.assertEqual(mirror.map_multi(part, "all of them"), "all of them")
        names = [a["name"] for att in self.card()["props"]["attachments"] for a in att.get("actions") or []]
        self.assertEqual(names.count(questions.CUSTOM), 2, "both parts take free text")

    def test_the_edge_is_down(self):
        self.edge_down()
        r = self.dialog()
        self.assertEqual(r.stdout, "", "the dialog opens")
        rec = self.rec()
        self.assertEqual((rec["post"], rec["mirror"]), (None, "edge-down"))
        # the edge draws the card a minute later: found by its ask id on the next pass and adopted
        late = self.chat.post(self.dm, self.edge, "❓ late", props={
            P("question"): rec["q"], P("ask"): rec["spec"],
            CARD: {"kind": "ask", "q": rec["q"], "requester": self.bot, "request": "r", "agent": "ops", "nonce": "n",
                   "at": 1}})
        mirror.pass_once(lambda role: "busy")
        self.assertEqual(self.rec()["post"], late)

    def test_a_late_card_of_an_answered_question_is_closed(self):
        self.edge_down()
        self.dialog()
        self.answered({"Restart the worker?": "now"})
        self.start_edge()
        q = self.rec()["q"]
        late = self.chat.post(self.dm, self.edge, "❓ late", props={
            P("question"): q, P("ask"): self.rec()["spec"],
            CARD: {"kind": "ask", "q": q, "requester": self.bot, "request": "r", "agent": "ops", "nonce": "n", "at": 1}})
        from aimost import edgecards
        edgecards.remember_edit(self.edge_obj, late, 0, self.chat.posts[late])
        mirror.pass_once(lambda role: "busy")
        self.assertTrue(self.chat.posts[late]["message"].startswith("✅ Ответ дан в терминале: now"),
                        self.chat.posts[late]["message"])
        self.assertIsNone(self.rec()["post"], "the answered record is not given a card")

    def test_a_late_card_not_closed_is_tried_again(self):
        self.edge_down()
        self.dialog()
        self.answered({"Restart the worker?": "now"})
        self.start_edge()
        q = self.rec()["q"]
        late = self.chat.post(self.dm, self.edge, "❓ late", props={
            P("question"): q, P("ask"): self.rec()["spec"],
            CARD: {"kind": "ask", "q": q, "requester": self.bot, "request": "r", "agent": "ops", "nonce": "n", "at": 1}})
        from aimost import edgecards
        edgecards.remember_edit(self.edge_obj, late, 0, self.chat.posts[late])
        with mock.patch.object(mirror, "_close", lambda *a, **k: False):
            mirror.pass_once(lambda role: "busy")
        self.assertEqual(self.rec().get("mirror"), "edge-down", "not marked late-closed when the close failed")
        self.assertFalse(self.chat.posts[late]["message"].startswith("✅"))
        mirror.pass_once(lambda role: "busy")
        self.assertTrue(self.chat.posts[late]["message"].startswith("✅ Ответ дан в терминале: now"),
                        self.chat.posts[late]["message"])
        self.assertEqual(self.rec().get("mirror"), "late-closed")

    def test_the_timeout_bounds_the_card_request(self):
        os.environ["AIMOST_MIRROR_TIMEOUT_S"] = "0.0001"
        self.addCleanup(os.environ.pop, "AIMOST_MIRROR_TIMEOUT_S", None)
        self.api_hook = lambda m, p: time.sleep(0.01)
        self.dialog()
        self.assertEqual((self.rec()["post"], self.rec()["mirror"]), (None, "edge-down"))

    def test_a_subagents_dialog_is_not_mirrored(self):
        self.assertEqual(self.dialog(agent_id="sub").stdout, "")
        self.assertEqual(askstore.asks(self.ROLE), {})
        self.assertEqual(self.cards(), [])


class Place(MirrorWorld):
    def test_the_role_works_in_a_thread(self):
        self.chat_event(self.root)
        self.dialog()
        card = self.card()
        self.assertEqual((card["channel_id"], card["root_id"]), (self.work, self.root))
        self.assertIn("@ann", card["message"], "addressed to the owner")
        self.assertEqual(self.rec()["mirror"], "thread")

    def test_auto_without_a_thread_is_the_dm(self):
        self.dialog()
        self.assertEqual((self.card()["channel_id"], self.rec()["mirror"]), (self.dm, "dm"))

    def test_the_thread_is_on_another_server(self):
        (paths.config_dir() / "connections" / "b.env").write_text("URL=http://other\nTEAM=bt\nOWNER=ann\nSESSIONS=ops\n")
        self.chat_event("t3" * 13, via="b")
        self.dialog()
        card = self.card()
        self.assertEqual(card["channel_id"], self.dm)
        self.assertIn("http://other/bt/pl/" + "t3" * 13, self.text_of(card))

    def test_the_thread_is_too_old(self):
        os.environ["AIMOST_MIRROR_THREAD_H"] = "0"
        self.addCleanup(os.environ.pop, "AIMOST_MIRROR_THREAD_H", None)
        self.chat_event(self.root)
        self.dialog()
        card = self.card()
        self.assertEqual(card["channel_id"], self.dm)
        self.assertIn(f"/t/pl/{self.root}", self.text_of(card))

    def setting(self, line):
        t = paths.config_dir() / "connections" / "t.env"
        t.write_text(t.read_text() + line + "\n")

    def test_dm(self):
        self.setting("ASK_MIRROR=dm")
        self.chat_event(self.root)
        self.dialog()
        self.assertEqual((self.card()["channel_id"], self.rec()["mirror"]), (self.dm, "dm"))

    def test_thread_only(self):
        self.setting("ASK_MIRROR=thread")
        self.dialog()
        self.assertEqual(self.cards(), [])
        self.assertEqual((self.rec()["mirror"], self.rec()["post"]), ("no-thread", None))

    def test_a_channel(self):
        self.setting("ASK_MIRROR=channel:work")
        self.dialog()
        card = self.card()
        self.assertEqual((card["channel_id"], card["root_id"]), (self.work, ""))
        self.assertIn("@ann", card["message"])
        self.assertEqual(self.rec()["mirror"], "channel:work")

    def test_off_and_per_role(self):
        self.setting("ASK_MIRROR=dm\nASK_MIRROR_ROLES=x*=dm,o*=off")
        self.dialog()
        self.assertEqual(self.cards(), [])
        self.assertEqual((self.rec()["mirror"], self.rec()["asked"]), ("off", "terminal"))

    def test_a_bad_value_reads_as_auto(self):
        self.setting("ASK_MIRROR=somewhere")
        self.dialog()
        self.assertEqual(self.rec()["mirror"], "dm")

    # ── the relay
    def relay_thread(self, member):
        members = {self.ann, self.relay} if member else {self.ann}
        ch = self.chat.channel(self.team, "lab", "O", members)
        t2 = self.chat.post(ch, self.ann, "probe the lab")
        return ch, t2

    def test_a_mirror_into_a_thread_the_relay_is_in(self):
        ch, t2 = self.relay_thread(member=True)
        self.chat_event(t2, role="probe")
        self.dialog(role="probe")
        card = self.card()
        self.assertEqual((card["channel_id"], card["root_id"]), (ch, t2))
        self.assertEqual(card["props"][CARD]["requester"], self.relay)
        self.assertIn("from session probe", self.text_of(card))
        with self.assertRaises(postmod.PostError) as c:          # a plain post of the role there is still refused
            os.environ["AIMOST_ROLE"] = "probe"
            p = postmod.Poster("probe", via="t", warn=lambda m: None)
            p.send("hello", thread=t2)
        self.assertEqual(c.exception.code, 3)

    def test_a_role_without_a_bot_the_relay_outside_the_channel(self):
        ch, t2 = self.relay_thread(member=False)
        self.chat_event(t2, role="probe")
        self.dialog(role="probe")
        card = self.card()
        dm = next(c for c, v in self.chat.channels.items() if v["type"] == "D" and self.relay in self.chat.members[c])
        self.assertEqual((card["channel_id"], card["root_id"]), (dm, ""))
        text = self.text_of(card)
        self.assertIn("from session probe", text)
        self.assertIn(f"/t/pl/{t2}", text)
        self.assertNotIn(self.relay, self.chat.members[ch], "the relay does not join the channel")

    def test_a_relay_mirrors_a_role_its_connection_does_not_admit(self):
        self.dialog(role="drone")                                # drone is in no SESSIONS
        card = self.card()
        self.assertEqual(card["props"][CARD]["requester"], self.relay)
        self.press_button(card, next(n for n in self.buttons(card) if n.endswith("now")))
        self.seen(card["id"])
        (e,) = self.events("drone")
        self.assertEqual((e["kind"], e["role"], e["mirror"]), ("answer", "owner", "tu1"))


class Answer(MirrorWorld):
    def press(self, label):
        card = self.card()
        return self.press_button(card, next(n for n in self.buttons(card) if n.endswith(label)))

    def test_the_terminal_answers_first(self):
        self.dialog()
        stale = next(iter(self.buttons(self.card()).values()))   # a client that still shows the buttons
        r = self.answered({"Restart the worker?": "tonight"})
        self.assertEqual(r.stdout, "", "the session holds its own answer: nothing to add")
        rec = self.rec()
        self.assertEqual((rec["state"], rec["where"], rec["by"]), ("answered", "terminal", "ann"))
        card = self.card()
        self.assertTrue(card["message"].startswith("✅ Ответ дан в терминале: tonight"), card["message"])
        self.assertEqual((card["props"]["aimost_answered"]["where"], card["props"]["aimost_answered"]["answer"]),
                         ("terminal", "tonight"))
        self.assertEqual(self.buttons(card), {}, "no button is left")
        self.assertEqual(self.events(), [], "no answer event")
        code, res = self.edge_obj.handle_action({"user_id": self.ann, "post_id": card["id"], "trigger_id": "T",
                                                 "context": stale})
        self.assertEqual(code, 200)
        self.assertIn("the press is not taken", res["ephemeral_text"])
        self.assertIn("answered in the terminal: tonight", res["ephemeral_text"])
        self.assertEqual(self.chat.posts[card["id"]]["message"], card["message"], "the card is unchanged")

    def test_chat_answers_first(self):
        self.dialog()
        self.press("now")
        self.seen(self.card()["id"])
        box = inbox.Inbox(self.ROLE)
        self.assertEqual(box.count(), 1, "the answer event waits in the inbox")
        r = self.answered({"Restart the worker?": "tonight"})
        ctx = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("answered first in chat: now — act on that answer, not on the dialog's", ctx)
        rec = self.rec()
        self.assertEqual((rec["where"], rec["answer"]), ("chat", {"1": "now"}))
        self.assertEqual(self.inbox_after().stdout, "", "the event is not handed")
        self.assertEqual(box.count(), 0, "dropped unread")

    def test_a_press_reaches_the_edge_before_the_bridge_records_it(self):
        self.dialog()
        self.press("now")                                        # attested; the bridge has not passed yet
        r = self.answered({"Restart the worker?": "tonight"})
        self.assertIn("answered first in chat: now", r.stdout)
        self.assertEqual((self.rec()["where"], self.rec()["answer"]), ("chat", {"1": "now"}))
        self.assertFalse(self.card()["message"].startswith("⏹"), "the card keeps its answer")

    def test_one_part_pressed_on_a_two_part_card(self):
        self.dialog(tool_input=TWO)
        card = self.card()
        self.press_record(card["id"], "answer", part="1", option=1)
        r = self.answered({"Restart the worker?": "tonight", "Which hosts?": "a1, a2"}, tool_input=TWO)
        ctx = json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("answered first in chat: now", ctx)
        self.assertIn("still waiting on the card: part 2 «Hosts»", ctx)
        self.assertEqual((self.rec()["where"], self.rec()["answer"], self.rec()["pending"]), ("chat", {"1": "now"}, ["2"]))
        self.inbox_after()
        self.claim(card["id"], P("answers"), {"1": {"option": 1, "by": "ann", "user_id": self.ann, "at": 1}})
        self.seen(card["id"])
        self.assertEqual(self.events(), [], "part 1 was told by the dialog's hook")
        self.press_record(card["id"], "answer", part="2", text="1,3")
        self.claim(card["id"], P("answers"), {"1": {"option": 1, "by": "ann", "user_id": self.ann, "at": 1},
                                              "2": {"text": "1,3", "by": "ann", "user_id": self.ann, "at": 2}})
        self.seen(card["id"])
        (e,) = self.events()
        self.assertEqual((e["kind"], e["mirror"], e["parts"]), ("answer", "tu1", ["2"]))
        self.assertIn("a1, a3", e["text"], "numbers mapped back to the labels")

    def test_a_dialog_whose_answer_cannot_be_read(self):
        self.dialog()
        inp = dict(session_id="s1", hook_event_name="PostToolUse", tool_name="AskUserQuestion", tool_use_id="tu1",
                   tool_input=DIALOG, tool_response="the owner said: restart it after lunch")
        hooks.run("ask-mirror", json.dumps(inp), harness="claude")
        rec = self.rec()
        self.assertEqual((rec["state"], rec["where"], rec["told"]), ("answered", "terminal", []))
        self.assertIn("Ответ дан в терминале: the owner said: restart it after lunch", self.card()["message"])
        self.assertNotIn(mirror.ORPHAN, self.card()["message"])

    def test_a_second_answer_gets_the_first(self):
        self.dialog()
        self.answered({"Restart the worker?": "tonight"})
        res = mirror.answer(self.ROLE, self.rec()["q"], {"1": "now"}, "terminal")
        self.assertEqual((res["result"], res["where"], res["answer"]), ("already", "terminal", {"1": "tonight"}))

    def test_an_older_edge_gets_the_cancelled_close(self):
        self.dialog()
        calls = []
        real = mirror.cardreq.change

        def change(api, conn, card, payload, props=None):
            calls.append(dict(payload))
            if payload.get("outcome") == "answered":
                raise mirror.cardreq.EdgeDown("the edge refused: close: the outcome is expired or cancelled",
                                              refused=True)
            return real(api, conn, card, payload, props=props)

        with mock.patch.object(mirror.cardreq, "change", change):
            self.answered({"Restart the worker?": "tonight"})
        self.assertEqual([c["outcome"] for c in calls], ["answered", "cancelled"])
        self.assertEqual(calls[1]["why"], "answered in the terminal: tonight")
        self.assertTrue(self.card()["message"].startswith("⏹ Question cancelled: answered in the terminal: tonight"),
                        self.card()["message"])
        self.assertTrue(self.rec()["closed"])

    def test_a_card_whose_close_failed_is_closed_on_the_next_pass(self):
        self.dialog()
        with mock.patch.object(mirror, "_close", lambda *a, **k: False):
            self.answered({"Restart the worker?": "tonight"})
        rec = self.rec()
        self.assertEqual((rec["where"], rec["closed"]), ("terminal", False))
        self.assertFalse(self.card()["message"].startswith("✅"))
        mirror.pass_once(lambda role: "busy")
        self.assertTrue(self.card()["message"].startswith("✅ Ответ дан в терминале: tonight"),
                        self.card()["message"])
        self.assertTrue(self.rec()["closed"])


class NoNudge(SessionTest):
    """No wake and no nudge is typed into a session that sits in an open terminal question."""

    def setUp(self):
        super().setUp()
        os.environ["AIMOST_WAKE_MIN_S"] = "0"
        os.environ["AIMOST_WAKE_NO_SCOPE"] = "1"
        paths.config_dir().mkdir(parents=True)
        dispatch._wake_memo.clear()
        d = self.tmp / "nxad"
        d.mkdir()
        self.calls = self.tmp / "nx-calls"
        (d / "nx.py").write_text("def live(name):\n    return 'idle'\n"
                                 "def nudge(name, text, *, fallback=False):\n"
                                 f"    with open({str(self.calls)!r}, 'a') as f:\n        f.write(name + '\\n')\n"
                                 "    return 'ok'\n")
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        paths.wake_list().write_text('version = 1\n\n[[entry]]\nname = "ops"\nadapter = "nx"\nrelaunch = "on"\n')
        for fn in ("tell", "close", "close_prefix", "keys", "sweep"):
            p = mock.patch.object(dispatch.notices, fn, (lambda *a, **k: []) if fn == "keys" else (lambda *a, **k: None))
            p.start()
            self.addCleanup(p.stop)
        self.box = inbox.Inbox("ops")
        self.box.put("answer to ask-1 item 1 «Restart»: now", sender="ann", kind="answer", role="owner", via="t",
                     extra={"mirror": "tu1", "q": "ask-1", "parts": ["1"]})

    def nudged(self):
        return self.calls.read_text().split() if self.calls.exists() else []

    def open_record(self, **answered):
        askstore.ask_record("ops", {"q": "ask-1", "asked": "terminal", "state": "open", "post": None, "tool": "tu1",
                                    "at": int(time.time() * 1000),
                                    "spec": {"parts": [{"title": "Restart", "options": ["now", "tonight"]}]}})
        if answered:
            askstore.ask_record("ops", dict({"q": "ask-1", "state": "answered", "answer": {"1": "now"}}, **answered))

    def test_no_nudge_into_an_open_dialog(self):
        self.open_record()
        dispatch.pass_once()
        self.assertEqual(self.nudged(), [], "nothing is typed while the dialog is open")
        mirror.dialog_returned("ops", "tu1")       # its answer event is the dialog hook's to tell: dropped unread
        self.box.put("next task", sender="ann", kind="message", role="owner", via="t")
        dispatch.pass_once()
        self.assertEqual(self.nudged(), ["ops"], "after the dialog the usual nudge")

    def test_chat_answered_while_the_dialog_is_still_open(self):
        self.open_record(where="chat")
        dispatch.pass_once()
        self.assertEqual(self.nudged(), [], "the question is answered, the dialog is not closed")

    def test_panel_answered_while_the_dialog_is_still_open(self):
        self.open_record(where="panel")
        dispatch.pass_once()
        self.assertEqual(self.nudged(), [])


class Dismissed(MirrorWorld):
    def test_a_subagent_works_while_the_dialog_is_open(self):
        self.dialog()
        base = dict(session_id="s1", agent_id="sub-1", tool_use_id="tu7")
        hooks.run("inbox", json.dumps(dict(base, hook_event_name="PostToolUse", tool_name="Read")), harness="claude")
        hooks.run("ask-guard", json.dumps(dict(base, hook_event_name="PreToolUse", tool_name="Bash",
                                               tool_input={"command": "ls"})), harness="claude")
        hooks.run("inbox", json.dumps(dict(base, hook_event_name="Stop")), harness="claude")
        self.assertEqual(self.rec()["state"], "open")
        self.assertFalse(self.card()["message"].startswith("⏹"))

    def test_the_dialog_is_dismissed(self):
        self.dialog()
        r = hooks.run("session-mode", json.dumps(dict(session_id="s1", hook_event_name="UserPromptSubmit",
                                                      prompt="never mind, do Y")), harness="claude")
        self.assertEqual(r.stdout, "")
        self.assertEqual((self.rec()["state"], self.rec()["why"]), ("cancelled", mirror.ORPHAN))
        self.assertTrue(self.card()["message"].startswith(f"⏹ Question cancelled: {mirror.ORPHAN}"))

    def test_a_dialog_that_failed_is_closed_by_its_own_hook(self):
        self.dialog()
        hooks.run("ask-mirror", json.dumps(dict(session_id="s1", hook_event_name="PostToolUseFailure",
                                                tool_name="AskUserQuestion", tool_use_id="tu1")), harness="claude")
        self.assertEqual(self.rec()["state"], "cancelled")

    def test_the_session_died(self):
        self.dialog()
        self.shadow_claude("def live(name):\n    return 'none'\n")
        dispatch._mirrors({})
        self.assertEqual((self.rec()["state"], self.rec()["why"]), ("cancelled", mirror.ORPHAN))
        self.assertTrue(self.card()["message"].startswith("⏹ Question cancelled"))

    def test_an_interrupted_dialog_is_found_in_the_transcript(self):
        tp = self.tmp / "s1.jsonl"
        tp.write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": "tu1", "name": "AskUserQuestion"}]}}) + "\n")
        self.dialog(transcript_path=str(tp))
        mirror.pass_once(lambda role: "idle")
        self.assertEqual(self.rec()["state"], "open", "the dialog still waits")
        with open(tp, "a") as f:     # Esc: the harness writes the interrupt as the tool's result
            f.write(json.dumps({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "tu1", "is_error": True,
                 "content": "The user doesn't want to proceed with this tool use."}]}}) + "\n")
        mirror.pass_once(lambda role: "idle")
        self.assertEqual((self.rec()["state"], self.rec()["why"]), ("cancelled", mirror.ORPHAN))
        self.assertFalse(mirror.any_open(), "no open dialog is left")

    def test_a_dialog_older_than_the_limit_is_an_orphan(self):
        self.dialog()
        os.environ["AIMOST_MIRROR_DIALOG_MAX_H"] = "0"
        self.addCleanup(os.environ.pop, "AIMOST_MIRROR_DIALOG_MAX_H", None)
        mirror.pass_once(lambda role: "idle")
        self.assertEqual((self.rec()["state"], self.rec()["why"]), ("cancelled", mirror.ORPHAN))

    def test_the_marker_lives_as_long_as_the_dialog(self):
        self.dialog()
        card = self.card()
        self.press_button(card, next(n for n in self.buttons(card) if n.endswith("now")))
        self.seen(card["id"])
        self.assertTrue(mirror.any_open(), "chat answered, the dialog is still open")
        self.answered({"Restart the worker?": "tonight"})
        self.assertFalse(mirror.any_open(), "the dialog returned: no marker is left")

    def test_an_old_dialog_stays_closed_when_the_list_moves_on(self):
        self.dialog()
        self.answered({"Restart the worker?": "tonight"})
        for n in range(60):                       # more returned dialogs than the fast list keeps
            mirror.dialog_returned(self.ROLE, f"other-{n}")
        self.assertNotIn("tu1", mirror._returned(self.ROLE))
        self.assertEqual(mirror.open_dialogs(self.ROLE), [])

    def test_an_unchanged_transcript_is_not_read_again(self):
        tp = self.tmp / "s1.jsonl"
        tp.write_text(json.dumps({"type": "assistant"}) + "\n")
        self.dialog(transcript_path=str(tp))
        from aimost import claude_store
        with mock.patch.object(claude_store, "tail_lines", wraps=claude_store.tail_lines) as tl:
            mirror.pass_once(lambda role: "idle")
            mirror.pass_once(lambda role: "idle")
            self.assertEqual(tl.call_count, 1, "unchanged size and mtime: not read again")
            with open(tp, "a") as f:
                f.write(json.dumps({"type": "user"}) + "\n")
            mirror.pass_once(lambda role: "idle")
            self.assertEqual(tl.call_count, 2)

    def test_a_live_session_keeps_its_dialog(self):
        self.dialog()
        self.shadow_claude("def live(name):\n    return 'busy'\n")
        dispatch._mirrors({})
        self.assertEqual(self.rec()["state"], "open")
