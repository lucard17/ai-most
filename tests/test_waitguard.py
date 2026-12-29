"""Stop guard: a turn does not end waiting for the owner's answer without a question card (authority spec)."""

from __future__ import annotations

import json
import time
import unittest

from fakes import SessionTest

from aimost import askstore, confirm, hooks, inbox, paths, waitguard

CONN = "URL=http://127.0.0.1:1\nOWNER=owner1\nTEAM=t\nSESSIONS=probe\n"


class Phrases(unittest.TestCase):
    def test_first_person_waits_for_the_owner(self):
        for text in ("Жду ответа l17.",
                     "Итог: сделано. Жду твоего слова по выбору варианта.",
                     "Ждём вашего решения.",
                     "Жду подтверждения.",
                     "Пока владелец не ответит, дальше не иду.",
                     "Жду ответа от тебя.",
                     "I'm waiting for the owner's answer.",
                     "Waiting for your decision.",
                     "Awaiting approval from you.",
                     "Waiting for an answer."):
            self.assertTrue(waitguard.waiting_for_owner(text), text)

    def test_not_a_wait_for_the_owner(self):
        for text in ("Готово, всё зелёное.",
                     "Ждёт ответа владельца sl-clients.",          # third person: another role waits
                     "Жду ответа от ai-plan.",
                     "Waiting for ai-plan's answer.",
                     "Жду ответа в inbox.",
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
        self.sid = self.session("probe")
        self.tp = str(self.transcript(self.sid))
        inbox.set_mode("probe", "chat")

    def turn(self, text, uid="u1", thinking=""):
        rec = {"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "thinking", "thinking": thinking}, {"type": "text", "text": text}]}}
        self.append(self.sid, self.user("human", "go", uid=uid), rec)

    def stop(self, **kw):
        inp = {"hook_event_name": "Stop", "session_id": self.sid, "transcript_path": self.tp}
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

    def test_unread_inbox_skips_the_stop(self):
        inbox.Inbox("probe").put("hello", via="it", role="peer", kind="message", sender="bob")
        self.turn("Жду ответа l17.")
        self.assertEqual(self.stop().stdout, "", "the inbox hook hands the events now; the guard judges after them")

    def test_no_role_no_guard(self):
        r = hooks.run("wait-guard", json.dumps({"hook_event_name": "Stop", "session_id": "nobody",
                                                "last_assistant_message": "Жду ответа l17."}))
        self.assertEqual(r.stdout, "")

    def test_the_hook_script_names_wait_guard(self):
        from pathlib import Path
        script = (Path(paths.__file__).resolve().parents[2] / "bin" / "aimost-hook").read_text(encoding="utf-8")
        self.assertIn("wait-guard", script)


if __name__ == "__main__":
    unittest.main()
