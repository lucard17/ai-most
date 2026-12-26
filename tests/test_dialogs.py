"""The dialog database records the dialogs of a role (spec: dialogs, "The bridge records the dialogs of a role");
offline, on the in-memory chat."""

from __future__ import annotations

import os
import sqlite3

from dialogworld import DialogWorld
from helpers import IsolatedTest

from aimost import dialogs, inbox, link


class Record(DialogWorld, IsolatedTest):
    def setUp(self):
        super().setUp()
        self.dialog_world()

    def test_incoming_event_opens_a_dialog(self):
        t = self.person_thread("can you check the deploy?\nit looks stuck")
        lk = link.Link.__new__(link.Link)              # the link's own put: what a routed chat post goes through
        lk.c, lk.name = {}, "t"
        lk.put("deployer", "can you check the deploy?\nit looks stuck", sender="bob", kind="message", role="person",
               channel="team", thread=t, post=t)
        (e,) = [e for _, e in inbox.Inbox("deployer")._events(0, 10)]
        self.assertEqual(e.get("src"), "chat", "the bridge's chat path marks its event")
        (d,) = self.rows("SELECT * FROM dialogs")
        self.assertEqual((d["conn"], d["thread"], d["channel_name"], d["title"]), ("t", t, "team", "can you check the deploy?"))
        part = self.part(t)
        self.assertEqual((part["opened_by"], part["state"], part["why"]), ("event", "open", None))
        self.assertEqual([m["who"] for m in self.rows("SELECT * FROM members")], ["bob"])
        (m,) = self.msgs(t)
        self.assertEqual((m["dir"], m["post"], m["who"], m["kind"]), ("in", t, "bob", "message"))
        self.assertEqual(os.stat(dialogs.path()).st_mode & 0o777 if os.name != "nt" else 0o600, 0o600)
        self.assertEqual(self.db().execute("PRAGMA journal_mode").fetchone()[0], "wal")
        self.assertEqual(self.db().execute("PRAGMA user_version").fetchone()[0], dialogs.SCHEMA)

    def test_a_message_is_stored_once(self):
        card = self.chat.post(self.dm, self.edge, "deploy?")
        self.chat_event(card, text="answer to ask-1 item 1 «p1»: yes", kind="answer", sender="ann", role="owner",
                        channel="dm")
        self.chat_event(card, text="answer to ask-1 item 2 «p2»: no", kind="answer", sender="ann", role="owner",
                        channel="dm")
        events = [e for _, e in inbox.Inbox("deployer")._events(0, 10)]
        self.assertEqual(len(events), 2)
        for e in events:                                 # written again (a repeated write, or a backfill)
            self.assertFalse(dialogs.record_in("deployer", e))
            self.assertFalse(dialogs.record_in("deployer", e, opened_by="backfill"))
        self.assertEqual(len(self.msgs(card)), 2, "two answers to one card: two messages, not one and not four")
        t = self.person_thread()
        self.chat_event(t, post=t)
        self.chat_event(t, post=t)                       # the same post delivered again, at another time
        self.assertEqual(len(self.msgs(t)), 1, "a post id keys the message without its time")

    def test_reminders_and_peer_puts_are_not_recorded(self):
        t = self.person_thread()
        box = inbox.Inbox("deployer")
        box.put("check the queue", sender="ann", kind="reminder", via="t", role="owner", thread=t,
                extra={"reminder": "r-1"})
        box.put("look at this thread", sender="devops", kind="message", via="t", thread=t)   # `aimost inbox put --via --thread`
        self.assertEqual(len(box._lines()), 2)
        self.assertEqual(self.msgs(), [], "neither is a chat event of the bridge")
        self.assertEqual(self.part(t), {})

    def test_edit_updates_the_text(self):
        t = self.person_thread()
        self.chat_event(t, post=t)
        pid = self.posted("--thread", t, "first words")
        self.posted("--edit", pid, "second words")
        (m,) = [m for m in self.msgs(t) if m["dir"] == "out"]
        self.assertEqual((m["post"], m["text"]), (pid, "second words"))

    def test_a_broken_database_costs_nothing(self):
        self.break_database()
        t = self.person_thread()
        self.chat_event(t, post=t)
        self.assertEqual(len(inbox.Inbox("deployer")._lines()), 1, "the event is in the inbox")
        rc, out, perr = self.run_post("the deploy window is at 9:00")
        self.assertEqual(rc, 0, out + perr)
        self.assertTrue(any(p["user_id"] == self.bot and p["message"] == "the deploy window is at 9:00"
                            for p in self.chat.posts.values()), "the post went out")
        named = (self.event_err + perr).count("dialog database not written")
        self.assertEqual(named, 1, self.event_err + perr)

    def test_redaction_the_cut_and_the_title(self):
        t = self.chat.post(self.team_ch, self.bob, "x")
        secret = "password=hunter2hunter2"
        text = "deploy " + "t" * 210 + " " + secret + "\n" + "y" * 5000
        self.chat_event(t, post=t, text=text)
        (m,) = self.msgs(t)
        self.assertNotIn("hunter2", m["text"])
        self.assertEqual(len(m["text"]), dialogs.TEXT_MAX)
        (d,) = self.rows("SELECT * FROM dialogs")
        self.assertEqual(len(d["title"]), dialogs.TITLE_MAX)
        self.assertTrue(d["title"].startswith("deploy ttt"))

    def test_a_newer_schema_is_read_only(self):
        t = self.person_thread()
        self.chat_event(t, post=t)
        with sqlite3.connect(str(dialogs.path())) as c:
            c.execute(f"PRAGMA user_version={dialogs.SCHEMA + 1}")
        self.chat_event(t, post=self.chat.post(self.team_ch, self.bob, "again", root=t), text="again")
        self.assertIn("newer", self.event_err)
        self.assertEqual(len(self.msgs(t)), 1, "nothing written by code older than the file")
        self.assertTrue(dialogs.has_dialog("deployer", "t", t), "still read")

    def test_off(self):
        os.environ["AIMOST_DIALOGS"] = "0"
        t = self.person_thread()
        self.chat_event(t, post=t)
        self.assertFalse(dialogs.path().exists())
        self.assertIsNone(dialogs.has_dialog("deployer", "t", t))


class Review(DialogWorld, IsolatedTest):
    """Fixes after review: the channel's type comes from the server, the last activity never goes back."""

    def setUp(self):
        super().setUp()
        self.dialog_world()

    def test_the_channel_type_comes_from_the_server(self):
        t = self.person_thread()
        # a slash command in a channel thread: the link names its channel "dm" whatever it is
        self.chat_event(t, post=self.chat.post(self.team_ch, self.bob, "/agent status", root=t), text="/agent status",
                        kind="command", channel="dm")
        (d,) = self.rows("SELECT * FROM dialogs")
        self.assertIsNone(d["channel_type"], "an incoming event does not know the channel's type")
        self.posted("--thread", t, "status: green")
        (d,) = self.rows("SELECT * FROM dialogs")
        self.assertEqual((d["channel"], d["channel_type"], d["channel_name"]), (self.team_ch, "O", "team"))

    def test_the_last_activity_never_goes_back(self):
        t = self.person_thread()
        old = {"at": "2020-01-01T10:00:00+00:00", "from": "bob", "kind": "message", "text": "very old", "via": "t",
               "thread": t, "post": "a" * 26}
        new = dict(old, at="2026-12-26T10:00:00+00:00", text="newer", post="b" * 26, src="chat")
        self.assertTrue(dialogs.record_in("deployer", new))
        self.assertTrue(dialogs.record_in("deployer", old, opened_by="backfill"))
        self.assertEqual(self.rows("SELECT last_at FROM dialogs")[0]["last_at"], new["at"], "an older event")
        self.assertFalse(dialogs.record_in("deployer", dict(new, at="2021-01-01T00:00:00+00:00")))
        self.assertEqual(self.rows("SELECT last_at FROM dialogs")[0]["last_at"], new["at"], "a duplicate")
