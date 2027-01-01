"""Stop guard: a turn does not end waiting for the owner's answer without a question card (authority spec)."""

from __future__ import annotations

import json
import shutil
import time
import unittest
from pathlib import Path

from fakes import SessionTest

from aimost import askstore, confirm, hooks, inbox, paths, waitguard

CONN = "URL=http://127.0.0.1:1\nOWNER=owner1\nTEAM=t\nSESSIONS=probe,nobot\n"


class Phrases(unittest.TestCase):
    def test_first_person_waits_for_the_owner(self):
        for text in ("Жду ответа l17.",
                     "Итог: сделано. Жду твоего слова по выбору варианта.",
                     "Ждём вашего решения.",
                     "Жду подтверждения.",
                     "Жду вашего одобрения.",
                     "Пока владелец не ответит, дальше не иду.",
                     "Жду ответа от тебя.",
                     "I'm waiting for the owner's answer.",
                     "Waiting for your decision.",
                     "Waiting for your decisions.",
                     "Waiting until the owner answers.",
                     "Awaiting approval from you.",
                     "Waiting for an answer.",
                     "Waiting for replies.",
                     "Жду твоего согласования.",
                     "Жду ответа от ai-plan и жду вашего решения."):
            self.assertTrue(waitguard.waiting_for_owner(text), text)

    def test_not_a_wait_for_the_owner(self):
        for text in ("Готово, всё зелёное.",
                     "Ждёт ответа владельца sl-clients.",          # third person: another role waits
                     "Жду ответа от ai-plan.",
                     "От ai-plan жду ответа.",
                     "From ai-plan I'm waiting for an answer.",
                     "Waiting for ai-plan's answer.",
                     "The CI job is waiting for your approval.",   # third person in English
                     "The agent is waiting for your answer.",
                     "He's waiting for your answer.",
                     "Не жду ответа, продолжаю работу.",
                     "I'm not waiting for your answer.",
                     "I don't wait for your answer.",
                     "We aren't waiting for your answer.",
                     "Жду ответа в inbox.",
                     "Жду, пока ты не ответишь в inbox.",
                     "Жду ответа от ai-plan, пока владелец не ответит.",
                     "«Жду ответа l17» — так было сказано в отчёте.",
                     "В логе было `жду ответа`.",
                     "Доброе утро, отчёт в треде."):
            self.assertIsNone(waitguard.waiting_for_owner(text), text)


class Guard(SessionTest):
    def setUp(self):
        super().setUp()
        cfg = paths.config_dir() / "connections"
        cfg.mkdir(parents=True)
        (cfg / "it.env").write_text(CONN)
        (paths.config_dir() / "bots" / "it").mkdir(parents=True)
        (paths.config_dir() / "bots" / "it" / "probe").write_text("tok")
        self.sid = self.session("probe")
        self.tp = str(self.transcript(self.sid))
        inbox.set_mode("probe", "chat")

    def turn(self, text, uid="u1", sid=None, kind="human", thinking=""):
        sid = sid or self.sid
        rec = {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "thinking", "thinking": thinking}, {"type": "text", "text": text}]}}
        self.append(sid, self.user(kind, "go", uid=uid), rec)

    def stop(self, sid=None, **kw):
        sid = sid or self.sid
        inp = {"hook_event_name": "Stop", "session_id": sid, "transcript_path": str(self.transcript(sid))}
        inp.update(kw)
        return hooks.run("wait-guard", json.dumps(inp))

    def blocked(self, r) -> bool:
        return bool(r.stdout) and json.loads(r.stdout).get("decision") == "block"

    def card(self, q="ask-1", to=("owner1",), state="open", post="P1"):
        askstore.ask_record("probe", {"q": q, "post": post, "via": "it", "to": list(to), "state": state,
                                      "title": "ship?", "at": int(time.time() * 1000)})

    def test_blocks_a_wait_without_a_card(self):
        self.turn("Сделано. Жду ответа l17.")
        r = self.stop()
        self.assertTrue(self.blocked(r), r.stdout)
        reason = json.loads(r.stdout)["reason"]
        self.assertIn("wait-guard", reason)
        self.assertIn("aimost post", reason)
        self.assertIn("no question, no answer", reason)

    def test_an_open_card_to_the_owner_lets_it_pass(self):
        self.card()
        self.turn("Жду ответа l17.")
        self.assertFalse(self.blocked(self.stop()))

    def test_an_answered_or_foreign_question_is_no_card(self):
        self.card(state="answered")
        self.turn("Жду ответа l17.")
        self.assertTrue(self.blocked(self.stop()), "an answered question is not an open card")

    def test_a_question_to_someone_else_is_no_card(self):
        self.card(to=("colleague",))
        self.turn("Жду ответа l17.")
        self.assertTrue(self.blocked(self.stop()))

    def test_a_live_confirmation_is_a_card(self):
        confirm.save("probe", {"id": "abcd1234", "at": time.time(), "used": False, "post": "P2", "life": "15m"})
        self.turn("Жду подтверждения владельца.")
        self.assertFalse(self.blocked(self.stop()), "a confirmation card still waits for the owner's press")

    def test_a_spent_confirmation_is_no_card(self):
        confirm.save("probe", {"id": "abcd1234", "at": time.time() - 1000, "used": True, "used_at": time.time(),
                               "post": "P2", "life": "15m"})
        self.turn("Жду подтверждения владельца.")
        self.assertTrue(self.blocked(self.stop()))

    def test_once_per_turn(self):
        self.turn("Жду ответа l17.", uid="u1")
        self.assertTrue(self.blocked(self.stop()))
        self.assertFalse(self.blocked(self.stop()), "second Stop of the same turn — silent")
        self.turn("Жду ответа l17.", uid="u2")
        self.assertTrue(self.blocked(self.stop()), "a new turn reminds again")

    def test_quiet_when_not_waiting(self):
        self.turn("Готово, всё зелёное.")
        self.assertEqual(self.stop().stdout, "")

    def test_quoted_or_coded_wait_is_not_counted(self):
        self.turn("В отчёте было «жду ответа l17» и `жду ответа`.")
        self.assertEqual(self.stop().stdout, "")

    def test_wait_for_another_role_is_quiet(self):
        self.turn("Жду ответа от ai-plan.")
        self.assertEqual(self.stop().stdout, "")

    def test_last_assistant_message_without_a_transcript(self):
        r = hooks.run("wait-guard", json.dumps({"hook_event_name": "Stop", "session_id": self.sid,
                                                "last_assistant_message": "Waiting for your answer."}))
        self.assertTrue(self.blocked(r), r.stdout)

    def test_stop_hook_active_without_a_turn_id(self):
        inp = {"hook_event_name": "Stop", "session_id": self.sid, "last_assistant_message": "Жду ответа l17."}
        self.assertTrue(self.blocked(hooks.run("wait-guard", json.dumps(inp))))
        inp["stop_hook_active"] = True
        self.assertEqual(hooks.run("wait-guard", json.dumps(inp)).stdout, "", "no turn id to remember: once")

    def test_unread_inbox_skips_the_stop(self):
        inbox.Inbox("probe").put("hello", via="it", role="peer", kind="message", sender="bob")
        self.turn("Жду ответа l17.")
        self.assertEqual(self.stop().stdout, "", "the inbox hook hands the events now; the guard judges after them")

    def test_a_fresh_inbox_cursor_skips_the_stop(self):
        """The hooks of one Stop run at once: when the inbox hook has just handed events (the cursor moved in the last
        seconds), the guard stays silent too, instead of blocking beside it."""
        box = inbox.Inbox("probe")
        box.put("hello", via="it", role="peer", kind="message", sender="bob")
        box.unread(ack=True)
        self.turn("Жду ответа l17.")
        self.assertEqual(self.stop().stdout, "")

    def test_the_owner_sitting_in_the_terminal_is_not_blocked(self):
        inbox.set_mode("probe", "cli")
        self.turn("Жду ответа l17.")
        self.assertEqual(self.stop().stdout, "", "the owner sits in the terminal: the words are seen there")

    def test_a_role_without_a_card_way_is_silent(self):
        sid2 = self.session("nobot")
        self.turn("Жду вашего ответа.", sid=sid2, kind="peer")
        self.assertEqual(self.stop(sid=sid2).stdout, "", "no bot and no relay: no way to ask with a card")

    def test_a_subagent_is_silent(self):
        self.turn("Жду ответа l17.")
        self.assertEqual(self.stop(agent_id="sub").stdout, "")

    def test_a_quiet_session_is_not_blocked(self):
        from aimost import quiet
        self.turn("Жду ответа l17.")
        d = quiet.quiet_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "q.json").write_text(json.dumps({"sid": "q", "title": "probe", "at": time.time(), "action": "compact"}))
        self.assertEqual(self.stop().stdout, "", "the session compacts itself: the guard does not hold its turn open")

    def test_no_role_no_guard(self):
        r = hooks.run("wait-guard", json.dumps({"hook_event_name": "Stop", "session_id": "nobody",
                                                "last_assistant_message": "Жду ответа l17."}))
        self.assertEqual(r.stdout, "")

    def test_not_installed_is_silent_and_writes_nothing(self):
        shutil.rmtree(paths.inbox_dir(), ignore_errors=True)
        shutil.rmtree(paths.marks_dir(), ignore_errors=True)
        self.turn("Жду ответа l17.")
        self.assertEqual(self.stop().stdout, "")
        self.assertFalse(paths.inbox_dir().exists(), "the guard writes no inbox directory where the bridge is not set up")

    def test_the_relay_hint_names_the_via(self):
        at = inbox.AskPlace("chat", False, "relayconn", "", 0, 0, None)
        how = hooks._wait_how(at)
        self.assertIn("--via relayconn --to", how)
        own = inbox.AskPlace("chat", False, "", "", 0, 0, {"NAME": "it"})
        self.assertIn("ask skill", hooks._wait_how(own))

    def test_the_wrapper_and_the_manifest_name_wait_guard(self):
        root = Path(paths.__file__).resolve().parents[2]
        script = (root / "bin" / "aimost-hook").read_text(encoding="utf-8")
        self.assertIn("wait-guard)", script)
        self.assertIn("wait-guard) [ -d", script)
        manifest = (root / "hooks" / "hooks.json").read_text(encoding="utf-8")
        self.assertIn("wait-guard --harness claude", manifest)


if __name__ == "__main__":
    unittest.main()
