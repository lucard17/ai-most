"""``aimost dialog`` reads and closes the role's dialogs (spec: dialogs, "`aimost dialog` reads and closes the role's
dialogs"); offline, on the in-memory chat."""

from __future__ import annotations

import os
from unittest import mock

from dialogworld import DialogWorld
from helpers import IsolatedTest

from aimost import dialogs, inbox


class DialogCli(DialogWorld, IsolatedTest):
    def setUp(self):
        super().setUp()
        self.dialog_world()

    def two_dialogs(self):
        """An open dialog with bob in channel thread ``self.t``, and a closed one ``self.c``."""
        self.t = self.person_thread("can you check the deploy?")
        self.chat_event(self.t, post=self.t)
        self.posted("--thread", self.t, "the deploy is green")
        self.c = self.person_thread("old question")
        self.chat_event(self.c, post=self.c, text="old question")
        rc, out, err = self.run_dialog("close", self.c, "--note", "answered in the call")
        self.assertEqual(rc, 0, out + err)


class Ls(DialogCli):
    def test_open_dialogs_by_default(self):
        self.two_dialogs()
        (d,) = self.dialog_json("ls")
        self.assertEqual((d["conn"], d["thread"], d["title"], d["why"], d["state"], d["members"], d["messages"]),
                         ("t", self.t, "can you check the deploy?", None, "open", ["bob", "deployer"], 2))
        self.assertTrue(d["last_at"])
        self.assertEqual([x["thread"] for x in self.dialog_json("ls", "--state", "closed")], [self.c])
        self.assertEqual({x["thread"] for x in self.dialog_json("ls", "--state", "all")}, {self.t, self.c})
        self.assertEqual(self.dialog_json("ls", "--since", "1d")[0]["thread"], self.t)
        self.assertEqual(self.dialog_json("ls", "--since", "2100-01-01"), [])
        self.assertEqual(self.dialog_json("ls", "--conn", "other"), [])
        rc, out, err = self.run_dialog("ls")
        self.assertEqual(rc, 0, err)
        self.assertIn(self.t, out)


class Show(DialogCli):
    def test_from_the_database_only(self):
        self.two_dialogs()
        self.chat.calls.clear()
        got = self.dialog_json("show", self.t)
        self.assertEqual(self.chat.calls, [], "no call to the chat server")
        d, msgs = got[0], got[1:]
        self.assertEqual((d["type"], d["thread"], d["members"]), ("dialog", self.t, ["bob", "deployer"]))
        self.assertEqual([(m["type"], m["dir"], m["text"]) for m in msgs],
                         [("message", "in", "can you check the deploy?"), ("message", "out", "the deploy is green")])
        out_post = msgs[1]["post"]
        self.assertEqual(self.dialog_json("show", out_post)[0]["thread"], self.t, "any recorded post id names the thread")
        self.assertEqual(len(self.dialog_json("show", self.t, "--last", "1")), 2)
        rc, _, err = self.run_dialog("show", "nosuchthread0000000000000a")
        self.assertEqual(rc, 2, err)

    def test_an_id_two_connections_share_needs_conn(self):
        self.two_dialogs()
        dialogs.record_in("deployer", {"at": "2026-12-26T10:00:00+00:00", "from": "bob", "kind": "message", "text": "x",
                                       "via": "u", "thread": self.t, "post": self.t, "src": "chat"})
        rc, out, err = self.run_dialog("show", self.t)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("--conn", err)
        self.assertEqual(self.dialog_json("show", self.t, "--conn", "u")[0]["conn"], "u")


class Search(DialogCli):
    def test_own_dialogs_only(self):
        self.two_dialogs()
        dialogs.record_out("devops", "t", "z" * 26, "z" * 26, "the deploy of devops", channel_type="D")
        got = self.dialog_json("search", "deploy")
        self.assertEqual([m["text"] for m in got], ["the deploy is green", "can you check the deploy?"], "newest first")
        self.assertEqual({m["role"] for m in got}, {"deployer"})
        self.assertEqual([m["text"] for m in self.dialog_json("search", "deploy", "green")], ["the deploy is green"])
        self.assertEqual(len(self.dialog_json("search", "deploy", "--limit", "1")), 1)

    def test_like_without_fts(self):
        self.two_dialogs()
        with mock.patch.object(dialogs, "_has_fts", lambda db: False):
            self.assertEqual([m["text"] for m in self.dialog_json("search", "green")], ["the deploy is green"])
            self.assertEqual(self.dialog_json("search", "%"), [])


class Log(DialogCli):
    def test_cursor_gives_only_new(self):
        self.two_dialogs()
        first = self.dialog_json("log", "--since-id", "0")
        ids = [m["id"] for m in first]
        self.assertEqual(ids, sorted(ids))
        self.assertTrue(all(m["conn"] and m["thread"] and m["role"] == "deployer" for m in first))
        n = ids[-1]
        self.chat_event(self.t, post=self.chat.post(self.team_ch, self.bob, "one more", root=self.t), text="one more")
        self.posted("--thread", self.t, "and my answer")
        got = self.dialog_json("log", "--since-id", str(n))
        self.assertEqual([m["text"] for m in got], ["one more", "and my answer"])
        self.assertEqual([m["id"] for m in got], sorted(m["id"] for m in got))
        self.assertEqual(len(self.dialog_json("log", "--since-id", str(n), "--limit", "1")), 1)


class Close(DialogCli):
    def test_new_message_reopens(self):
        self.two_dialogs()
        (d,) = self.dialog_json("show", self.c)[:1]
        self.assertEqual((d["state"], d["note"]), ("closed", "answered in the call"))
        self.posted("--thread", self.c, "a word after closing")
        self.assertEqual(self.dialog_json("show", self.c)[0]["state"], "closed", "an outgoing post keeps it closed")
        self.chat_event(self.c, post=self.chat.post(self.team_ch, self.bob, "back again", root=self.c), text="back again")
        d = self.dialog_json("show", self.c)[0]
        self.assertEqual((d["state"], d["note"]), ("open", "answered in the call"))
        rc, out, err = self.run_dialog("show", self.c)
        self.assertIn("answered in the call", out)

    def test_close_is_per_role(self):
        self.two_dialogs()
        dialogs.record_in("devops", {"at": "2026-12-26T10:00:00+00:00", "from": "bob", "kind": "message",
                                     "text": "can you check the deploy?", "via": "t", "thread": self.t, "post": self.t,
                                     "src": "chat"})
        self.run_dialog("close", self.t)
        self.assertEqual(self.part(self.t)["state"], "closed")
        self.assertEqual(self.part(self.t, role="devops")["state"], "open")


class Whose(DialogCli):
    def test_a_role_cannot_read_another(self):
        self.two_dialogs()
        dialogs.record_out("other", "t", "o" * 26, "o" * 26, "the secret plan of other", channel_type="D")
        for args in (("ls", "--role", "other"), ("ls", "--all-roles"), ("search", "plan", "--role", "other"),
                     ("log", "--since-id", "0", "--all-roles"), ("show", "o" * 26, "--role", "other"),
                     ("backfill", "--all-roles")):
            rc, out, err = self.run_dialog(*args, "--json")
            self.assertEqual(rc, 2, (args, out, err))
            self.assertEqual(out, "", args)
        self.assertEqual(self.dialog_json("search", "plan"), [], "its own dialogs only")

    def test_the_owners_shell(self):
        self.two_dialogs()
        dialogs.record_out("other", "t", "o" * 26, "o" * 26, "the plan of other", channel_type="D")
        del os.environ["AIMOST_ROLE"]
        rc, out, err = self.run_dialog("ls")
        self.assertEqual(rc, 2, "no own role and no --role")
        self.assertEqual([d["role"] for d in self.dialog_json("ls", "--role", "other")], ["other"])
        self.assertEqual({d["role"] for d in self.dialog_json("ls", "--all-roles")}, {"deployer", "other"})
        with mock.patch.dict(os.environ, {"CLAUDECODE": "1"}):
            rc, out, err = self.run_dialog("ls", "--role", "other")
            self.assertEqual((rc, out), (2, ""), "an agent harness session's shell is not the owner's")


class Backfill(DialogCli):
    def test_idempotent(self):
        box = inbox.Inbox("deployer")
        ts = [self.person_thread(f"thread {i}") for i in range(3)]
        for t in ts[:2]:                                 # before the mark: no `src`
            box.put("an old chat post", sender="bob", kind="message", via="t", role="person", channel="team", thread=t,
                    post=t)
        box.put("an old answer", sender="ann", kind="answer", via="t", role="owner", channel="dm", thread=ts[2])
        box.put("check the queue", sender="ann", kind="reminder", via="t", role="owner", thread=ts[0],
                extra={"reminder": "r-1"})
        for _ in range(2):
            rc, out, err = self.run_dialog("backfill")
            self.assertEqual(rc, 0, out + err)
        self.assertEqual(len(self.msgs()), 3)
        self.assertEqual({self.part(t)["opened_by"] for t in ts}, {"backfill"})
        self.assertEqual({self.part(t)["why"] for t in ts}, {None})


class Review(DialogCli):
    """Fixes after review: a peer's put is not backfilled, no database is no dialog, a failed backfill says so."""

    def test_a_peers_put_is_not_backfilled(self):
        from aimost import cli_inbox
        t = self.person_thread()
        rc, out, err = self._run(cli_inbox.main, ["put", "deployer", "look at this", "--via", "t", "--thread", t,
                                                  "--role", "peer", "--from", "devops"])
        self.assertEqual(rc, 0, err)
        inbox.Inbox("deployer").put("an old peer put", sender="devops", kind="message", via="t", role="peer", thread=t)
        rc, out, err = self.run_dialog("backfill")
        self.assertEqual(rc, 0, err)
        self.assertIn("backfill: 0 message", out)
        self.assertEqual(self.msgs(), [])

    def test_show_without_a_database(self):
        rc, out, err = self.run_dialog("show", "x" * 26)
        self.assertEqual(rc, 2, out + err)
        self.assertIn("no dialog", err)

    def test_a_failed_backfill_says_so(self):
        t = self.person_thread()
        inbox.Inbox("deployer").put("an old chat post", sender="bob", kind="message", via="t", role="person", thread=t,
                                    post=t)
        self.break_database()
        rc, out, err = self.run_dialog("backfill")
        self.assertNotEqual(rc, 0, out + err)
        self.assertIn("not written", err)
