"""``aimost post`` against the disposable real Mattermost (specs: text, questions, delivery → relay).

Each test class makes its own channel (uuid name) in the shared team; nothing of other suites is touched.
"""

from __future__ import annotations

import json
from unittest import mock
import os
import unittest
import uuid

from attested import ChatWorld
from dialogworld import DialogWorld
from helpers import IsolatedTest
from itenv import IT, requires_mattermost

from aimost import askstore, attest, cli_post, dialogs, mattermost as mm, paths, post, questions

def owner_call(method, path, body=None, token=None):
    return mm.api({"URL": IT["AIMOST_IT_URL"]}, method, path, body, token=token or IT["AIMOST_IT_TOKEN_OWNER"])


def bot_call(role, method, path, body=None):
    return mm.api({"URL": IT["AIMOST_IT_URL"]}, method, path, body, token=IT[f"AIMOST_IT_BOT_{role.upper()}"])


def new_channel(members=("deployer",), people=("owner",)) -> dict:
    ch = owner_call("POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"], "name": "t" + uuid.uuid4().hex[:20],
                                          "display_name": "test", "type": "O"})
    for b in members:
        owner_call("POST", f"/channels/{ch['id']}/members", {"user_id": IT[f"AIMOST_IT_BOT_ID_{b.upper()}"]})
    for u in people:
        if u != "owner":
            owner_call("POST", f"/channels/{ch['id']}/members", {"user_id": IT[f"AIMOST_IT_USER_ID_{u.upper()}"]})
    return ch


class World(IsolatedTest):
    """A connection ``it`` to the disposable server: deployer and devops have bots, relay is the relay bot."""
    role = "deployer"
    conn_extra = ""

    def setUp(self):
        super().setUp()
        c = paths.config_dir()
        (c / "connections").mkdir(parents=True)
        (c / "connections" / "it.env").write_text(
            f"URL={IT['AIMOST_IT_URL']}\nOWNER=owner\nTEAM=it\nSESSIONS=deployer,devops,probe,other\nRELAY=relay\n"
            f"EDGE_PUBLIC=edge.test:8767\nEDGE_SECRET=sec\nEDGE_KEY_ID=k1\n"
            f"EDGE_ACCOUNT={IT.get('AIMOST_IT_EDGE_LOGIN', 'edge')}\n{self.conn_extra}")
        (c / "bots" / "it").mkdir(parents=True)
        for b in ("deployer", "devops", "relay"):
            (c / "bots" / "it" / b).write_text(IT[f"AIMOST_IT_BOT_{b.upper()}"])
        os.environ["AIMOST_ROLE"] = self.role

    def run_post(self, *args, role=None):
        r = self.aimost("post", *args, env={"AIMOST_ROLE": role or self.role})
        return r.returncode, r.stdout, r.stderr

    def ok(self, *args, role=None) -> str:
        rc, out, err = self.run_post(*args, role=role)
        self.assertEqual(rc, 0, err)
        return out

    def refused(self, code, *args, role=None) -> str:
        rc, out, err = self.run_post(*args, role=role)
        self.assertEqual(rc, code, out + err)
        self.assertNotIn("posted", out)
        return err

    @staticmethod
    def post_id(out: str) -> str:
        return out.split("post ")[1].split(",")[0].split(")")[0]

    def get(self, pid):
        return owner_call("GET", f"/posts/{pid}")

    def dm_id(self, bot="deployer", user="OWNER"):
        return owner_call("POST", "/channels/direct",
                          [IT[f"AIMOST_IT_BOT_ID_{bot.upper()}"], IT[f"AIMOST_IT_USER_ID_{user}"]])["id"]


class Args(unittest.TestCase):
    def test_flags_before_and_after_ask(self):
        o, f, fl, a = cli_post.parse(["--via", "it", "--ask", "q.json", "--to", "ann,bob", "--blocking"])
        self.assertEqual((o, fl, a), ({"via": "it", "to": "ann,bob"}, {"blocking"}, ["--ask", "q.json"]))
        o, f, fl, a = cli_post.parse(["--ask", "Q?", "yes", "no", "--rec", "1", "--to", "ann", "--file", "x"])
        self.assertEqual((o, f, a), ({"to": "ann"}, ["x"], ["--ask", "Q?", "yes", "no", "--rec", "1"]))
        o, f, fl, a = cli_post.parse(["--plain", "--file", "a.md", "--file", "b.png", "text --to x"])
        self.assertEqual((f, fl, a), (["a.md", "b.png"], {"plain"}, ["text --to x"]))


class Offline(IsolatedTest):
    def test_usage_errors_before_network(self):
        for args, code in ((["--blocking", "x"], 2), (["--ttl", "0", "--ask", "Q?", "yes", "no"], 2),
                           (["--ask", "Q?", "a"], 2), (["--ask", "x" * 301, "yes", "no"], 4), (["x"], 2),
                           (["--ask", "Q?", "x" * 200, "no"], 4),
                           (["--sink", "plan", "x"], 2), (["--ref", "Q-1", "--ask", "Q?", "yes", "no"], 2)):
            r = self.aimost("post", *args, env={"AIMOST_ROLE": "nobody" if args != ["x"] else ""})
            self.assertEqual(r.returncode, code, (args, r.stderr))

    def test_a_file_with_a_question_is_refused_not_dropped(self):
        r = self.aimost("post", "--file", "retelling.md", "--ask", "Understood right?", "1 :: yes", "2 :: no",
                        "--rec", "1", env={"AIMOST_ROLE": "nobody"})
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("separate post", r.stderr)
        r = self.aimost("post", "--ask", "Understood right?", "yes", "no", "--file", "retelling.md",
                        env={"AIMOST_ROLE": "nobody"})
        self.assertEqual(r.returncode, 2, "--file after --ask too: " + r.stderr)

    def test_what_a_card_or_a_pin_would_drop_is_refused(self):
        for args in (["--pin", "k", "--ask", "Q?", "yes", "no"], ["--attach", "--ask", "Q?", "yes", "no"],
                     ["--ask", "Q?", "yes", "no", "--plain"], ["--channel", "c", "--pin", "k", "--file", "a.png", "x"],
                     ["--channel", "c", "--pin", "k", "--file", "a.md", "--file", "b.md"],
                     ["--channel", "c", "--pin", "k", "--file", "a.md", "text"],
                     ["--channel", "c", "--pin", "k", "--file", "a.md", "--attach"]):
            r = self.aimost("post", *args, env={"AIMOST_ROLE": "nobody"})
            self.assertEqual(r.returncode, 2, (args, r.stderr))
        r = self.aimost("post", "--channel", "c", "--pin", "k", "--file", "a.md", env={"AIMOST_ROLE": "nobody"})
        self.assertNotEqual(r.returncode, 2, "one .md as the pin's text stays allowed: " + r.stderr)

    def test_dash_reads_the_text_from_stdin(self):
        r = self.aimost("post", "--invite", "-", env={"AIMOST_ROLE": "nobody"}, input="   \n")
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("standard input is empty", r.stderr)

    def test_a_file_without_text_that_would_post_an_empty_message_is_refused(self):
        txt = self.tmp / "ps-post-1.txt"
        txt.write_text("plain text\n")
        r = self.aimost("post", "--file", str(txt), env={"AIMOST_ROLE": "nobody"})
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn(str(txt), r.stderr)
        self.assertIn("empty post", r.stderr)
        self.assertIn("`.md`", r.stderr)
        self.assertIn("`-`", r.stderr)
        self.assertIn("`--attach`", r.stderr)
        md = self.tmp / "doc.md"
        md.write_text("# T\n")
        for args, why in ((["--file", str(md)], "a single .md document is the post's text"),
                          (["--file", str(txt), "--attach"], "--attach is an attachment-only post on purpose"),
                          (["--file", str(txt), "caption"], "text beside the file is fine"),
                          (["--file", str(txt), "-"], "text from stdin is fine"),
                          (["--file", str(md), "   "], "a blank text with a .md document leaves the document as the text"),
                          (["--file", str(txt), "--attach", ""], "--attach with a blank text is attachment-only")):
            r = self.aimost("post", *args, env={"AIMOST_ROLE": "nobody"}, input="text\n")
            self.assertNotEqual(r.returncode, 2, why + ": " + r.stderr)
        for blank in ("", "   "):
            r = self.aimost("post", "--file", str(txt), blank, env={"AIMOST_ROLE": "nobody"})
            self.assertEqual(r.returncode, 2, f"blank text {blank!r} counts as no text: " + r.stderr)
            self.assertIn("empty post", r.stderr)
        r = self.aimost("post", "--file", str(txt), "--file", str(md), env={"AIMOST_ROLE": "nobody"})
        self.assertEqual(r.returncode, 2, "two files without text: " + r.stderr)
        r = self.aimost("post", "--file", str(self.tmp / "nope.txt"), env={"AIMOST_ROLE": "nobody"})
        self.assertNotIn("empty post", r.stderr, "a missing file is a missing file, not this refusal")
        r = self.aimost("post", "--file", str(txt), "--open-asks", env={"AIMOST_ROLE": "nobody"})
        self.assertEqual(r.returncode, 2)
        self.assertIn("--open-asks", r.stderr, "its own refusal comes first")


@requires_mattermost
class Basics(World):
    def test_dm_by_default(self):
        pid = self.post_id(self.ok("hello owner"))
        p = self.get(pid)
        self.assertEqual((p["message"], p["channel_id"], p["props"]["agent"]), ("hello owner", self.dm_id(), "deployer"))

    def test_text_from_stdin_and_the_link(self):
        r = self.aimost("post", "--invite", "-", env={"AIMOST_ROLE": self.role}, input="reminder from `a file`\n")
        self.assertEqual(r.returncode, 0, r.stderr)
        pid = self.post_id(r.stdout)
        self.assertEqual(self.get(pid)["message"].strip(), "reminder from `a file`")
        self.assertIn(f"/it/pl/{pid}", r.stdout)

    def test_dm_with_person_and_thread_channel(self):
        pid = self.post_id(self.ok("--channel", "dm:colleague", "hi"))
        self.assertEqual(self.get(pid)["channel_id"], self.dm_id(user="COLLEAGUE"))
        rid = self.post_id(self.ok("--thread", pid, "reply"))
        r = self.get(rid)
        self.assertEqual((r["root_id"], r["channel_id"]), (pid, self.dm_id(user="COLLEAGUE")))

    def test_kind_and_expire_go_into_the_props(self):
        """``--kind`` and ``--expire`` (text spec): the edge's pass reads them from the post's props."""
        import time
        before = int(time.time() * 1000)
        pid = self.post_id(self.ok("--kind", "mr", "--expire", "2h", "MR is ready"))
        props = self.get(pid)["props"]
        self.assertEqual(props["aimost_post_kind"], "mr")
        self.assertGreaterEqual(props["aimost_expires_at"], before + 2 * 3600_000)
        self.assertLess(props["aimost_expires_at"], before + 2 * 3600_000 + 120_000)

    def test_not_admitted_and_no_bot(self):
        self.refused(3, "x", role="stranger")
        rc, out, err = self.run_post("--channel", "general", "x", role="other")    # admitted, no bot → relay → refuse
        self.assertEqual(rc, 3, err)

    def test_two_questions_as_text(self):
        self.refused(4, "Deploy? Or wait?")
        self.ok("--plain", "log: Deploy? Or wait?")

    def test_wall_of_text(self):
        wall = "We looked at the failing upload and " + "found that the retry loop gives up too early, " * 12
        err = self.refused(11, wall)
        self.assertIn("the first line", err)
        self.ok("--plain", wall)
        doc = self.tmp / "notes.md"
        doc.write_text(wall + "\n")
        self.ok("--file", str(doc))                       # a document goes as written
        pid = self.post_id(self.ok("A short point."))
        self.assertEqual(self.run_post("--edit", pid, wall)[0], 11, "an edit too")

    def test_unknown_login(self):
        err = self.refused(6, "ping @nosuchperson")
        self.assertIn("@nosuchperson", err)
        self.ok("code `@nosuchperson` is fine")

    def test_private_guard(self):
        with (paths.config_dir() / "connections" / "it.env").open("a") as f:
            f.write("PRIVATE_GUARD=on\n")
        self.refused(5, "x")
        (paths.config_dir() / "private-patterns").write_text("my-hobby\n")
        self.refused(5, "news about my-hobby")
        pid = self.post_id(self.ok("work news"))
        self.refused(5, "--edit", pid, "now about my-hobby")
        self.refused(5, "--ask", "Join my-hobby?", "yes", "no")
        self.assertEqual(self.get(pid)["message"], "work news")


@requires_mattermost
class Channels(World):
    def setUp(self):
        super().setUp()
        self.ch = new_channel()

    def test_members_invite_and_bot_not_in_channel(self):
        err = self.refused(7, "--channel", self.ch["name"], "--why", "a test of the channel", "@colleague look")
        self.assertIn("@colleague", err)
        pid = self.post_id(self.ok("--channel", self.ch["name"], "--invite", "--why", "a test of the channel", "@colleague look"))
        self.assertEqual(self.get(pid)["channel_id"], self.ch["id"])
        err = self.refused(8, "--channel", self.ch["name"], "--why", "a test of the channel", "x", role="devops")
        self.assertIn("@devops", err)

    def test_no_such_channel(self):
        self.refused(2, "--channel", "nope-" + uuid.uuid4().hex[:8], "x")

    def test_pin_edited_in_place(self):
        out = self.ok("--channel", self.ch["name"], "--pin", "rules", "rule one")
        self.assertIn("created", out)
        pid = self.post_id(out)
        self.assertIn("unchanged", self.ok("--channel", self.ch["name"], "--pin", "rules", "rule one"))
        self.assertIn("updated", self.ok("--channel", self.ch["name"], "--pin", "rules", "rule two"))
        pinned = owner_call("GET", f"/channels/{self.ch['id']}/pinned")["posts"]
        self.assertEqual(list(pinned), [pid])
        self.assertEqual((pinned[pid]["message"], pinned[pid]["props"]["aimost_pin"]), ("rule two", "rules"))

    def test_edit_own_only(self):
        pid = self.post_id(self.ok("--channel", self.ch["name"], "--why", "a test of the channel", "first"))
        self.ok("--edit", pid, "second")
        self.assertEqual(self.get(pid)["message"], "second")
        self.refused(4, "--edit", pid, "A? B?")
        mine = owner_call("POST", "/posts", {"channel_id": self.ch["id"], "message": "owner's"})
        self.refused(3, "--edit", mine["id"], "hijack")
        self.assertEqual(self.get(mine["id"])["message"], "owner's")


@requires_mattermost
class Files(World):
    def test_md_as_text_without_attachment(self):
        f = self.tmp / "report.md"
        f.write_text("# Result\n\nall good\n")
        p = self.get(self.post_id(self.ok("--file", str(f))))
        self.assertEqual(p["message"], "# Result\n\nall good\n")
        self.assertFalse(p.get("file_ids"))
        p = self.get(self.post_id(self.ok("--file", str(f), "--attach")))
        self.assertEqual(len(p["file_ids"]), 1)

    def test_long_md_in_parts(self):
        f = self.tmp / "long.md"
        f.write_text("\n".join(f"## section {i}\n" + "word " * 1500 for i in range(4)))
        out = self.ok("--file", str(f))
        self.assertIn("parts)", out)
        pid = self.post_id(out)
        th = owner_call("GET", f"/posts/{pid}/thread")
        self.assertGreaterEqual(len(th["order"]), 2)
        self.assertIn("part 1 of", self.get(pid)["message"])

    def test_attachment_with_text(self):
        f = self.tmp / "data.txt"
        f.write_text("1,2,3\n")
        p = self.get(self.post_id(self.ok("--file", str(f), "numbers")))
        self.assertEqual((p["message"], len(p["file_ids"])), ("numbers", 1))

    def test_a_text_file_without_text_is_refused_not_posted_empty(self):
        f = self.tmp / "ps-post-1.txt"
        f.write_text("plain text\n")
        err = self.refused(2, "--file", str(f))
        self.assertIn("empty post", err)
        self.assertIn(str(f), err)
        err = self.refused(2, "--file", str(self.tmp / "nope.txt"))
        self.assertIn("no file", err, "a missing file is a missing file, not this refusal")

    def test_mermaid_image_into_thread(self):
        fake = self.tmp / "mmdc"
        fake.write_text("#!/bin/sh\nprintf 'PNG' > \"$2\"\n")
        fake.chmod(0o755)
        r = self.aimost("post", "graph:\n```mermaid\ngraph TD; A-->B\n```",
                       env={"AIMOST_ROLE": "deployer", "AIMOST_MERMAID_BIN": str(fake),
                            "AIMOST_MERMAID_DIR": str(self.tmp / "mm")})
        self.assertEqual(r.returncode, 0, r.stderr)
        th = owner_call("GET", f"/posts/{self.post_id(r.stdout)}/thread")
        imgs = [p for p in th["posts"].values() if p.get("file_ids")]
        self.assertEqual(len(imgs), 1)
        self.assertIn("for phones", imgs[0]["message"])


@requires_mattermost
class TurnThread(World):
    def turn(self, **kw):
        d = self.tmp / "state" / "activity"
        d.mkdir(parents=True, exist_ok=True)
        (d / "deployer.json").write_text(json.dumps({"via": "it", **kw}))

    def test_post_goes_into_the_turn_thread(self):
        root = self.post_id(self.ok("--new-thread", "turn root"))
        self.turn(root=root, ended=None)
        rc, out, err = self.run_post("reply")
        self.assertEqual(self.get(self.post_id(out))["root_id"], root)
        self.assertIn(f"into the turn's thread {root}", err)
        rc, out, err = self.run_post("--new-thread", "new topic")
        self.assertEqual(self.get(self.post_id(out))["root_id"], "")
        self.turn(root=root, ended=1)
        self.assertEqual(self.get(self.post_id(self.ok("after")))["root_id"], "")

    def test_turn_author_mentioned_in_channel(self):
        ch = new_channel(people=("owner", "colleague"))
        root = owner_call("POST", "/posts", {"channel_id": ch["id"], "message": "@deployer status?"},
                          token=IT["AIMOST_IT_TOKEN_COLLEAGUE"])
        self.turn(root=root["id"], ended=None, **{"from": "colleague", "role": "person"})
        pid = self.post_id(self.ok("--thread", root["id"], "--channel", "dm", "all green"))
        self.assertEqual(self.get(pid)["message"], "@colleague all green")
        self.turn(root=root["id"], ended=None, **{"from": "devops", "role": "peer"})
        pid = self.post_id(self.ok("--thread", root["id"], "all green"))
        self.assertEqual(self.get(pid)["message"], "all green")


@requires_mattermost
class Asks(World):
    def test_dm_ask_to_owner(self):
        out = self.ok("--ask", "Deploy now?", "yes", "no", "--rec", "1")
        pid = self.post_id(out)
        qid = out.split("question ")[1].split()[0]
        p = self.get(pid)
        props = p["props"]
        self.assertEqual((props["aimost_question"], props["aimost_ask"]["to"], props["aimost_ask"]["discuss"]),
                         (qid, ["owner"], False))
        acts = props["attachments"][0]["actions"]
        # the server hides button integrations (url, signed context) from readers; their shape — test_questions
        self.assertEqual([a["name"] for a in acts], ["⭐ yes", "no", questions.CUSTOM])
        self.assertNotIn("integration", acts[0])
        rec = askstore.asks("deployer")[qid]
        self.assertEqual((rec["post"], rec["via"], rec["state"], rec["to"]), (pid, "it", "open", ["owner"]))

    def test_channel_ask_needs_to_and_flags_after_ask(self):
        ch = new_channel(people=("owner", "colleague"))
        err = self.refused(2, "--channel", ch["name"], "--why", "a test of the channel", "--ask", "Merge?", "yes", "no")
        self.assertIn("--to", err)
        spec = self.tmp / "q.json"
        spec.write_text(json.dumps({"context": "", "parts": [{"title": "Merge?", "options": ["yes", "no"]},
                                                             {"title": "Notify?", "options": ["yes", "no"]}]}))
        out = self.ok("--channel", ch["name"], "--why", "a test of the channel", "--ask", str(spec), "--to", "owner,colleague")
        p = self.get(self.post_id(out))
        self.assertEqual(p["props"]["aimost_ask"]["to"], ["owner", "colleague"])
        self.assertTrue(p["props"]["aimost_ask"]["discuss"])
        self.assertEqual(p["message"].split("\n")[:3], ["@owner @colleague 🗂 for @deployer", "❓ • Merge?", "• Notify?"])

    def test_bot_addressee_and_non_member(self):
        ch = new_channel()
        err = self.refused(6, "--channel", ch["name"], "--why", "a test of the channel", "--ask", "Q?", "yes", "no", "--to", "devops")
        self.assertIn("bot does not press", err)
        self.assertIn("mention @devops in the thread", err)
        self.assertIn("A card `--ask` is for people", err)
        self.refused(7, "--channel", ch["name"], "--why", "a test of the channel", "--ask", "Q?", "yes", "no", "--to", "colleague")
        self.ok("--channel", ch["name"], "--why", "a test of the channel", "--ask", "Q?", "yes", "no", "--to", "colleague", "--invite")

    def test_long_question_refused(self):
        self.refused(4, "--ask", "x" * 301, "yes", "no")

    def test_a_long_option_posts_nothing(self):
        err = self.refused(4, "--ask", "Deploy now?", "Yes (Recommended): I will do A, then B, because " + "x" * 150, "No")
        self.assertIn("at most 40", err)
        self.assertEqual(self.ok("--open-asks").count("ask-"), 0)

    def test_a_plain_post_has_no_option_rule(self):
        self.ok("--plain", "log: " + "x" * 200)

    def test_the_sink_path_refuses_a_long_option(self):
        with self.assertRaises(questions.AskError) as e:
            post.Poster("deployer").ask({"parts": [{"title": "Approve?", "options": ["x" * 200, "no"]}]}, sink="tracker")
        self.assertEqual(e.exception.code, 4)

    def test_cancel_open_asks(self):
        out1 = self.ok("--ask", "Drop the flag?", "yes", "no", "--ttl", "2")
        out2 = self.ok("--ask", "Keep?", "yes", "no")
        q1, p1 = out1.split("question ")[1].split()[0], self.post_id(out1)
        q2 = out2.split("question ")[1].split()[0]
        listed = self.ok("--open-asks")
        self.assertIn(q1, listed)
        self.assertIn("deadline 2 h", listed)
        self.assertIn("cancelled", self.ok("--cancel", q1, "moot now"))
        p = self.get(p1)
        self.assertTrue(p["message"].startswith("⏹ Question cancelled: moot now\n"))
        self.assertNotIn("actions", p["props"]["attachments"][0])
        self.assertEqual(p["props"]["aimost_cancelled"]["why"], "moot now")
        self.assertEqual((p["props"]["agent"], p["props"]["aimost_ask"]["to"]), ("deployer", ["owner"]))
        self.assertIn("already cancelled", self.ok("--cancel", p1, "again"))
        listed = self.ok("--open-asks")
        self.assertNotIn(q1, listed)
        self.assertIn(q2, listed)
        self.refused(2, "--cancel", "ask-00000000", "x")
        ch = new_channel(members=("deployer", "devops"), people=("owner", "colleague"))
        theirs = self.post_id(self.ok("--channel", ch["name"], "--why", "a test of the channel", "--ask", "Q?", "yes", "no", "--to", "colleague"))
        self.refused(3, "--cancel", theirs, "not mine", role="devops")
        self.refused(2, "--cancel", self.post_id(out2), "closed to devops", role="devops")

    def test_answered_or_deleted_leaves_the_list(self):
        out = self.ok("--ask", "Done?", "yes", "no")
        qid, pid = out.split("question ")[1].split()[0], self.post_id(out)
        owner_call("POST", f"/posts/{pid}/actions/p1o1", {})        # the owner presses "yes": the edge answers on its card
        self.assertNotIn(qid, self.ok("--open-asks"))
        self.assertEqual(askstore.asks("deployer")[qid]["state"], "answered")

    def test_unknown_sink_refused_on_the_command_line(self):
        rc, _, err = self.run_post("--ask", "Approve?", "yes", "no", "--sink", "nope")
        self.assertEqual(rc, 2, err)
        self.assertIn("no such answer sink", err)

    def test_sink_question_through_the_api(self):
        lines = post.Poster("deployer").ask({"parts": [{"title": "Approve?", "options": ["yes", "no"]}]},
                                             sink="tracker")
        qid = lines[1].split("question ")[1].split()[0]
        self.assertEqual(askstore.asks("deployer")[qid]["sink"], "tracker")
        self.assertEqual(self.get(self.post_id(lines[0]))["props"]["aimost_ask"]["sink"], "tracker")


@requires_mattermost
class Relay(World):
    role = "probe"

    def test_relay_posts_signed_into_owner_dm_only(self):
        pid = self.post_id(self.ok("hello"))
        p = self.get(pid)
        self.assertEqual(p["message"], "from session probe · via relay relay\nhello")
        self.assertEqual((p["channel_id"], p["props"]["relay"], p["props"]["agent"]),
                         (self.dm_id("relay"), "relay", "probe"))
        self.refused(3, "--channel", "agents", "x")
        self.refused(3, "--channel", "dm:colleague", "x")
        # editing keeps the signature; another session's relay post is not ours
        self.ok("--edit", pid, "hello again")
        self.assertEqual(self.get(pid)["message"], "from session probe · via relay relay\nhello again")
        self.refused(3, "--edit", pid, "hijack", role="other")
        # own thread — yes; another session's thread — no
        self.ok("--thread", pid, "more")
        self.refused(3, "--thread", pid, "intrude", role="other")

    def test_relay_ask_signed(self):
        out = self.ok("--ask", "Go?", "yes", "no")
        p = self.get(self.post_id(out))
        self.assertEqual(p["message"].split("\n")[0], "🗂 for @relay", "the first line names the bot that asked")
        self.assertTrue(p["message"].split("\n")[1].startswith("❓ from session probe · via relay relay"))
        self.assertTrue(p["props"]["attachments"][0]["actions"])

    def test_own_bot_wins(self):
        p = self.get(self.post_id(self.ok("hi", role="deployer")))
        self.assertNotIn("relay", p["props"])


@requires_mattermost
class Conclude(World):
    def test_conclude_own_discussion(self):
        ch = new_channel(people=("owner",))
        q = owner_call("POST", "/posts", {"channel_id": ch["id"], "message": "question"})
        dm = self.dm_id()
        droot = bot_call("deployer", "POST", "/posts", {"channel_id": dm, "message": "Discussion: question"})
        d = paths.link_state_dir()
        d.mkdir(parents=True)
        askstore.discussions_path("it").write_text(json.dumps({droot["id"]: {
            "asker": "deployer", "channel": ch["id"], "thread": q["id"], "user": "owner", "dm_channel": dm}}))
        self.refused(3, "--conclude", droot["id"], "done", role="devops")
        self.ok("--conclude", droot["id"], "we agreed  to ship")
        th = owner_call("GET", f"/posts/{q['id']}/thread")["posts"]
        self.assertIn("💬 Outcome of the discussion with @owner: we agreed to ship",
                      [p["message"] for p in th.values()])
        dth = owner_call("GET", f"/posts/{droot['id']}/thread")["posts"]
        self.assertTrue(any(p["message"].startswith("✅ outcome sent") for p in dth.values()))


if __name__ == "__main__":
    unittest.main()


class EdgeAsks(ChatWorld, IsolatedTest):
    """(questions: "A question card is published by the edge") ``Poster.ask`` asks the edge for the card, ``cancel`` asks it to
    close it, and with the edge down nothing is posted; offline, on the in-memory chat with a real ``Edge`` behind
    ``/commands/execute``."""

    SPEC = {"context": "c", "parts": [{"title": "deploy now?", "text": "", "options": ["yes", "no"]}]}

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")
        self.start_edge()

    def poster(self):
        return post.Poster("deployer", via="t", warn=lambda m: None)

    def ask(self, **kw):
        out = self.poster().ask(json.loads(json.dumps(self.SPEC)), **kw)
        return out, out[1].split()[1]

    def test_numbered_buttons_without_meaning_post_nothing(self):
        before = len(self.chat.posts)
        with self.assertRaises(questions.AskError) as e:
            self.poster().ask({"parts": [{"title": "What do we do with repo!58?", "options": ["1", "2", "3"], "rec": 1}]})
        self.assertEqual(e.exception.code, 4)
        self.assertEqual(len(self.chat.posts), before, "nothing is posted")

    def test_a_question_goes_through_the_edge(self):
        out, q = self.ask()
        (card,) = self.cards()
        self.assertEqual(out[0], f"posted (t, post {card['id']}) http://srv/t/pl/{card['id']}")
        self.assertEqual((card["props"]["aimost_card"]["q"], card["props"]["aimost_card"]["requester"]), (q, self.bot))
        self.assertEqual(card["props"]["aimost_question"], q)
        rec = askstore.asks("deployer")[q]
        self.assertEqual((rec["post"], rec["state"], rec["hash"]), (card["id"], "open", attest.text_hash(card["message"])),
                         "the registry holds the card's id and the text the edge drew")
        self.assertEqual(self.requests(), [], "the request post is gone")
        self.assertIn("🚫 Decline", self.buttons(card))
        self.assertEqual([p for p in self.chat.posts.values() if p["user_id"] == self.bot and q in str(p["props"])], [],
                         "the bot drew no question of its own")

    MEANT = {"context": "c", "parts": [{"title": "merge?", "text": "why", "rec": 1, "options": [
        {"label": "✅ Merge", "text": "merge the spec, code starts"}, "⏳ Wait :: not yet"]}]}

    def test_the_meanings_stand_next_to_the_buttons_and_the_agent_sees_the_card(self):
        out = self.poster().ask(json.loads(json.dumps(self.MEANT)))
        (card,) = self.cards()
        att = card["props"]["attachments"][0]
        self.assertEqual(att["text"], "why\n\n⭐ **✅ Merge** — merge the spec, code starts\n**⏳ Wait** — not yet",
                         "the edge took the fold out and drew the meanings above the buttons")
        self.assertNotIn("fold", card["props"]["aimost_ask"]["parts"][0])
        self.assertTrue(out[-1].startswith("the card as the person sees it:\n"), out)
        self.assertIn("⭐ **✅ Merge** — merge the spec, code starts", out[-1])
        self.assertIn("[⭐ ✅ Merge]  [⏳ Wait]", out[-1])
        self.assertIn("[🚫 Decline]", out[-1])

    def test_an_edge_older_than_the_meanings_still_shows_them(self):
        # an old edge: no fold taken out, no meaning lines drawn — it draws the part's text as it comes
        with mock.patch.object(questions, "unfold", lambda part: None), \
                mock.patch.object(questions, "legend", lambda part, pick=0: ""):
            self.poster().ask(json.loads(json.dumps(self.MEANT)))
        (card,) = self.cards()
        self.assertEqual(card["props"]["attachments"][0]["text"],
                         "why\n\n✅ Merge — merge the spec, code starts\n⏳ Wait — not yet")

    def test_the_question_button_follows_the_setting(self):
        self.ask()
        self.assertNotIn("❓", self.buttons(self.cards()[0]), "off unless the connection says so")
        env = self.tmp / "config" / "connections" / "t.env"
        env.write_text(env.read_text() + "ASK_BUTTON=on\n")
        self.chat.posts.clear()
        out, _ = self.ask()
        self.assertIn("❓", self.buttons(self.cards()[0]))
        self.assertIn("[🚫 Decline]  [❓]", out[-1], "the agent sees the button too")

    def test_cancel_goes_through_the_edge(self):
        out, q = self.ask()
        (card,) = self.cards()
        self.poster().cancel(q, "moot")
        got = self.chat.posts[card["id"]]
        self.assertTrue(got["message"].startswith("⏹ Question cancelled: moot"), got["message"])
        self.assertEqual(self.buttons(got), {})
        self.assertEqual(askstore.asks("deployer")[q]["state"], "cancelled")
        self.assertEqual([c["command"].split()[1] for c in self.commands_seen], ["card", "card"], "ask, then close")
        self.assertEqual(self.requests(), [])

    def test_a_question_the_bot_drew_before_the_update_is_cancelled_by_the_bot(self):
        q = "ask-0ld0ld01"
        pid = self.chat.post(self.dm, self.bot, "❓ old question\n_Answered 0 of 1._",
                             props={"aimost_question": q, "aimost_ask": {"parts": [{"title": "Old?", "options": ["yes", "no"]}]},
                                    "attachments": [{"title": "1. Old?", "actions": [{"id": "p1o1", "name": "yes"}]}]})
        askstore.ask_record("deployer", {"q": q, "post": pid, "state": "open"})
        out = self.poster().cancel(q, "moot")
        self.assertIn("cancelled", out[0])
        got = self.chat.posts[pid]
        self.assertTrue(got["message"].startswith("⏹ Question cancelled: moot"), got["message"])
        self.assertEqual(self.buttons(got), {})
        self.assertEqual(askstore.asks("deployer")[q]["state"], "cancelled")
        self.assertEqual(self.commands_seen, [], "no card request for a card the edge never drew")

    def test_another_bots_old_question_is_not_cancelled(self):
        pid = self.chat.post(self.dm, self.rogue, "❓ q", props={"aimost_question": "ask-0ther001"})
        with self.assertRaises(post.PostError) as e:
            self.poster().cancel(pid, "moot")
        self.assertEqual(e.exception.code, 3)

    def test_the_edge_down_refuses_a_question(self):
        self.edge_down()
        with self.assertRaises(post.PostError) as e:
            self.ask()
        self.assertEqual(e.exception.code, 3)
        self.assertIn("the edge did not answer", str(e.exception))
        self.assertEqual(self.requests(), [], "the request post is deleted")
        self.assertEqual([p for p in self.chat.posts.values() if p["user_id"] == self.bot], [],
                         "no question in the thread, neither as a card nor as text")
        self.assertEqual(askstore.asks("deployer"), {})


class CancelConfirm(ChatWorld, IsolatedTest):
    """(authority, "A session closes its confirmation card") ``aimost post --cancel <confirmation id|post id>`` closes the
    role's own confirmation card, and after ✅ withdraws the confirmation; offline, on the in-memory chat with a real
    ``Edge`` behind ``/commands/execute``."""

    SPEC = {"do": "deploy api", "why": "the owner asked", "steps": ["the new image starts"], "keeps": "the database",
            "rollback": "redeploy", "commands": ["deploy.sh prod"]}

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")
        os.environ["AIMOST_CONFIRM_EVERY_S"] = "0.05"
        self.addCleanup(os.environ.pop, "AIMOST_CONFIRM_EVERY_S", None)
        self.start_edge()

    def poster(self, role="deployer"):
        return post.Poster(role, via="t", warn=lambda m: None)

    def waited(self, role="deployer", **spec):
        """A confirmation whose wait ended unpressed: (its card, its id)."""
        from aimost import confirm
        with self.assertRaises(confirm.ConfirmError):
            confirm.request(role, dict(self.SPEC, **spec), via="t", timeout=0.2)
        card = self.cards()[-1]
        return card, card["props"]["aimost_card"]["id"]

    def pressed(self, **spec):
        """A confirmation the owner pressed ✅ while ``aimost confirm`` waited: (its card, its id)."""
        import threading
        from aimost import confirm
        out = {}
        t = threading.Thread(target=lambda: out.update(id=confirm.request("deployer", dict(self.SPEC, **spec), via="t",
                                                                           timeout=20)))
        t.start()
        for _ in range(500):
            if self.cards() and (paths.marks_dir() / "deployer" / "pending").exists() \
                    and list((paths.marks_dir() / "deployer" / "pending").glob("*.json")):
                break
            import time
            time.sleep(0.02)
        card = self.cards()[-1]
        self.press_button(card, "✅ Confirm", self.ann)
        t.join(20)
        return self.chat.posts[card["id"]], out["id"]

    def guard_spend(self, cid, cmd):
        from aimost import confirm
        return confirm.spend("deployer", cid, command=cmd)

    def test_a_confirmation_id_closes_the_card(self):
        from aimost import confirm
        card, cid = self.waited()
        stale = self.buttons(card)["✅ Confirm"]                  # what a screen that was not refreshed still shows
        out = self.poster().cancel(cid, "the fix went into the next release")
        self.assertIn(f"confirmation {cid} cancelled", out[0])
        got = self.chat.posts[card["id"]]
        self.assertTrue(got["message"].endswith("⏹ cancelled: the fix went into the next release"), got["message"])
        self.assertEqual(self.buttons(got), {})
        outcome = confirm.pending_record("deployer", cid)["outcome"]
        self.assertEqual((outcome["closed"], outcome["why"]), ("cancelled", "the fix went into the next release"),
                         "the close is the record's outcome")
        r = self.edge_obj.handle_action({"user_id": self.ann, "post_id": card["id"], "trigger_id": "T",
                                         "context": stale})
        self.assertIn("This confirmation is closed", r[1]["ephemeral_text"])

    def test_a_confirmation_id_through_the_command_line(self):
        import contextlib
        import io
        card, cid = self.waited()
        os.environ["AIMOST_ROLE"] = "deployer"
        self.addCleanup(os.environ.pop, "AIMOST_ROLE", None)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cli_post.main(["--cancel", cid, "moot"]), 0)      # --via from the record
        self.assertIn("cancelled", buf.getvalue())
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(cli_post.main(["--cancel", cid, "moot"]), 2)
        self.assertIn("closed already: ⏹ cancelled: moot", err.getvalue())

    def test_a_post_id_closes_the_card(self):
        card, cid = self.waited()
        self.poster().cancel(card["id"], "moot")
        self.assertTrue(self.chat.posts[card["id"]]["message"].endswith("⏹ cancelled: moot"))
        self.assertEqual(self.chat.posts[card["id"]]["props"]["aimost_closed"]["outcome"], "cancelled")

    def test_a_confirmed_one_is_withdrawn(self):
        from aimost import confirm
        card, cid = self.pressed()
        out = self.poster().cancel(cid, "the fix went into the next release")
        self.assertIn(f"confirmation {cid} withdrawn", out[0])
        got = self.chat.posts[card["id"]]
        self.assertIn("✅ confirmed — @ann", got["message"])
        self.assertTrue(got["message"].endswith("⏹ withdrawn: the fix went into the next release"), got["message"])
        self.assertEqual(got["props"]["aimost_closed"]["outcome"], "withdrawn")
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn")
        self.assertEqual(confirm.pending_record("deployer", cid)["outcome"]["closed"], "withdrawn")

    def test_a_confirmed_one_is_withdrawn_with_the_edge_down(self):
        card, cid = self.pressed()
        before = dict(self.chat.posts[card["id"]])
        self.edge_down()
        with self.assertRaises(post.PostError) as e:
            self.poster().cancel(cid, "moot")
        self.assertEqual(e.exception.code, 3)
        self.assertIn("the card was not changed", str(e.exception))
        self.assertEqual(self.chat.posts[card["id"]]["message"], before["message"])
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn", "the mark is withdrawn all the same")

    def test_a_spent_confirmation_is_not_withdrawn(self):
        from aimost import confirm
        card, cid = self.pressed()
        self.assertIsNone(self.guard_spend(cid, "deploy.sh prod"))
        mark = confirm.peek("deployer", cid)
        msg = self.chat.posts[card["id"]]["message"]
        with self.assertRaises(post.PostError) as e:
            self.poster().cancel(cid, "moot")
        self.assertEqual(e.exception.code, 2)
        self.assertIn("already ran", str(e.exception))
        self.assertEqual(self.chat.posts[card["id"]]["message"], msg, "the card is unchanged")
        self.assertEqual(confirm.peek("deployer", cid), mark, "the mark is unchanged")

    def test_a_partly_run_confirmation_is_withdrawn_for_the_rest(self):
        card, cid = self.pressed(commands=["migrate.sh", "deploy.sh prod"])
        self.assertIsNone(self.guard_spend(cid, "migrate.sh"))
        out = self.poster().cancel(cid, "rolled back")
        self.assertIn("withdrawn", out[0])
        self.assertIn("already ran, not withdrawn: migrate.sh", out[1])
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn")

    def test_a_declined_confirmation_names_the_answer(self):
        from aimost import confirm, connections, mattermost
        card, cid = self.waited()
        self.press_button(card, "❌ Cancel", self.ann)
        conn = connections.connections()["t"]
        confirm.late_presses(conn, "deployer", lambda m, path, b=None: mattermost.api(conn, m, path, b, token="tok-deployer"),
                             card["id"], lambda *a, **k: None)                 # the bridge told the session
        msg = self.chat.posts[card["id"]]["message"]
        with self.assertRaises(post.PostError) as e:
            self.poster().cancel(cid, "moot")
        self.assertEqual(e.exception.code, 2)
        self.assertIn("❌ declined by @ann", str(e.exception))
        self.assertEqual(self.chat.posts[card["id"]]["message"], msg)

    def test_a_press_the_record_does_not_know_is_read_first(self):
        card, cid = self.waited()
        self.press_button(card, "❌ Cancel", self.ann)                   # nobody has told it yet
        with self.assertRaises(post.PostError) as e:
            self.poster().cancel(cid, "moot")
        self.assertEqual(e.exception.code, 2)
        self.assertIn("❌ declined by @ann", str(e.exception))

    def test_a_closed_one_is_refused(self):
        card, cid = self.waited()
        self.poster().cancel(cid, "moot")
        with self.assertRaises(post.PostError) as e:
            self.poster().cancel(card["id"], "again")
        self.assertEqual(e.exception.code, 2)
        self.assertIn("⏹ cancelled: moot", str(e.exception))

    def test_another_roles_card_is_refused(self):
        card, cid = self.waited(role="rogue")
        msg = self.chat.posts[card["id"]]["message"]
        with self.assertRaises(post.PostError) as e:
            self.poster().cancel(card["id"], "moot")
        self.assertEqual(e.exception.code, 3)
        self.assertEqual(self.chat.posts[card["id"]]["message"], msg)

    def test_an_unknown_id_is_refused(self):
        with self.assertRaises(post.PostError) as e:
            self.poster().cancel("0badc0de", "moot")
        self.assertEqual(e.exception.code, 2)
        self.assertIn("no record of confirmation 0badc0de", str(e.exception))

    # ── review of #244 ──
    def held_request(self):
        """``aimost confirm`` waiting, held after its first read of the card until the test lets it go: (thread, out,
        first read done, go)."""
        import threading
        from aimost import confirm
        real, first, go, n = confirm.look, threading.Event(), threading.Event(), []

        def look(call, want):
            n.append(1)
            if len(n) == 2:
                first.set()
                go.wait(20)
            return real(call, want)
        p = mock.patch.object(confirm, "look", look)
        p.start()
        self.addCleanup(p.stop)
        out = {}

        def run():
            try:
                out["id"] = confirm.request("deployer", dict(self.SPEC), via="t", timeout=20)
            except confirm.ConfirmError as e:
                out["code"], out["why"] = e.code, str(e)
        t = threading.Thread(target=run)
        t.start()
        self.assertTrue(first.wait(20))
        return t, out, go

    def test_a_yes_the_waiting_command_has_not_seen_stays_withdrawn_with_the_edge_down(self):
        """A ✅ that neither the record nor a mark knows yet, then --cancel with the edge down: the waiting command must
        not write a fresh mark that passes."""
        from aimost import confirm
        t, out, go = self.held_request()
        card = self.cards()[-1]
        cid = card["props"]["aimost_card"]["id"]
        self.press_button(card, "✅ Confirm", self.ann)
        self.edge_down()
        with self.assertRaises(post.PostError) as e:
            self.poster().cancel(cid, "moot")
        self.assertEqual(e.exception.code, 3)
        go.set()
        t.join(20)
        self.assertEqual(out.get("code"), 2, out)
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn")

    def test_a_withdrawn_card_does_not_confirm_the_waiting_command(self):
        from aimost import confirm
        t, out, go = self.held_request()
        card = self.cards()[-1]
        cid = card["props"]["aimost_card"]["id"]
        self.press_button(card, "✅ Confirm", self.ann)
        self.poster().cancel(cid, "moot")
        go.set()
        t.join(20)
        self.assertEqual(out.get("code"), 2, out)
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn")

    def test_look_reads_a_withdrawn_card_as_closed(self):
        from aimost import confirm, connections, mattermost
        card, cid = self.pressed()
        self.poster().cancel(cid, "moot")
        conn = connections.connections()["t"]
        got = confirm.look(lambda m, path, b=None: mattermost.api(conn, m, path, b, token="tok-deployer"),
                           confirm.pending_record("deployer", cid))
        self.assertEqual((got[0], got[1]["outcome"]), ("closed", "withdrawn"))

    def test_an_older_edge_that_leaves_a_pressed_card_is_named(self):
        from aimost import cardreq
        card, cid = self.pressed()
        msg = self.chat.posts[card["id"]]["message"]
        with mock.patch.object(cardreq, "change", lambda *a, **k: None):    # answered, changed nothing
            with self.assertRaises(post.PostError) as e:
                self.poster().cancel(cid, "moot")
        self.assertEqual(e.exception.code, 3)
        self.assertIn("the card was not changed", str(e.exception))
        self.assertEqual(self.chat.posts[card["id"]]["message"], msg)
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn")

    def test_a_restored_mark_stays_withdrawn(self):
        from aimost import confirm
        card, cid = self.pressed()
        f = confirm.record_path("deployer", cid)
        copy = f.read_text()
        self.edge_down()
        with self.assertRaises(post.PostError):
            self.poster().cancel(cid, "moot")
        f.write_text(copy)                                   # the marks file set back from a copy
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn")

    def test_the_bridge_writes_no_mark_over_a_withdrawal(self):
        from aimost import confirm, connections, mattermost
        card, cid = self.waited()
        self.press_button(card, "✅ Confirm", self.ann)
        self.assertEqual(confirm.withdraw("deployer", cid, "moot"), ("withdrawn", []), "a tombstone with no mark yet")
        conn = connections.connections()["t"]
        events = []
        confirm.late_presses(conn, "deployer", lambda m, path, b=None: mattermost.api(conn, m, path, b, token="tok-deployer"),
                             card["id"], lambda *a, **k: events.append(a))
        self.assertEqual(events, [], "the session withdrew it itself: no event")
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn")

    # ── re-review of #244: races ──
    def test_a_withdrawal_and_a_run_written_at_once_both_stay(self):
        """Every ledger write takes one lock: a withdrawal journaled while ``spend`` writes its run is not lost."""
        import threading
        import time
        from aimost import confirm
        card, cid = self.pressed()
        real, other = confirm.ledger_write, []

        def slow_write(role, d):
            if not other:
                t = threading.Thread(target=confirm._journal_withdrawal, args=("deployer", "0000aaaa", "moot"))
                other.append(t)
                t.start()
                time.sleep(0.2)                 # the other writer reads the ledger now, unless a lock holds it
            real(role, d)
        with mock.patch.object(confirm, "ledger_write", slow_write):
            self.assertIsNone(self.guard_spend(cid, "deploy.sh prod"))
            other[0].join(5)
        ledger = confirm.ledger_read("deployer")
        self.assertIn("\0withdrawn:0000aaaa", ledger, "the withdrawal stays")
        self.assertTrue(any("deploy.sh prod" in v for v in ledger.values()), "the run stays")

    def test_a_tombstone_written_before_the_mark_is_not_replaced(self):
        """The bridge writes a mark only where none is: a tombstone that lands between its check and its write stays."""
        from aimost import confirm, connections, mattermost
        card, cid = self.waited()
        self.press_button(card, "✅ Confirm", self.ann)
        real = confirm.mark_of

        def tomb_first(want, done):
            confirm.save("deployer", {"id": cid, "at": 0, "used": False, "withdrawn": {"why": "moot", "at": 0}})
            return real(want, done)
        conn = connections.connections()["t"]
        events = []
        with mock.patch.object(confirm, "mark_of", tomb_first):
            confirm.late_presses(conn, "deployer",
                                 lambda m, path, b=None: mattermost.api(conn, m, path, b, token="tok-deployer"),
                                 card["id"], lambda *a, **k: events.append(a))
        self.assertTrue(confirm.peek("deployer", cid)["withdrawn"])
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn")
        self.assertEqual(events, [])

    def test_a_card_not_read_back_is_named_so(self):
        from aimost import cardreq
        import fakechat
        card, cid = self.pressed()
        real = cardreq.change

        def then_unreadable(*a, **k):
            real(*a, **k)

            def fail(method, path):
                if method == "GET" and path == f"/posts/{card['id']}":
                    raise fakechat.err(path, 502)
            self.api_hook = fail
        with mock.patch.object(cardreq, "change", then_unreadable):
            with self.assertRaises(post.PostError) as e:
                self.poster().cancel(cid, "moot")
        self.assertEqual(e.exception.code, 3)
        self.assertIn("could not be read back; the withdrawal holds", str(e.exception))
        self.api_hook = None
        self.assertEqual(self.guard_spend(cid, "deploy.sh prod"), "withdrawn")


class Why(DialogWorld, IsolatedTest):
    """(dialogs, "A post that opens a dialog in a channel names its reason") the rule is decided on the resolved target,
    before anything is posted; offline, on the in-memory chat."""

    def setUp(self):
        super().setUp()
        self.dialog_world(env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")

    def test_a_new_thread_needs_a_reason(self):
        err = self.refused_post("--channel", "team", "--new-thread", "text")
        self.assertIn("--why", err)
        self.assertIn("new thread", err)
        self.refused_post("--channel", "team", "text")             # no --thread: a new thread as well
        self.start_edge()
        self.refused_post("--channel", "team", "--to", "ann", "--ask", "Deploy now?", "yes", "no")
        pid = self.posted("--channel", "team", "--new-thread", "--why", "the owner asked for a deploy window", "text")
        part = self.part(pid)
        self.assertEqual((part["why"], part["opened_by"], part["state"]), ("the owner asked for a deploy window", "post",
                                                                            "open"))
        self.assertNotIn("deploy window", self.chat.posts[pid]["message"], "the reason is not added to the post")
        (d,) = self.rows("SELECT * FROM dialogs WHERE thread = ?", pid)
        self.assertEqual((d["channel"], d["channel_type"], d["channel_name"], d["title"]), (self.team_ch, "O", "team",
                                                                                              "text"))

    def test_a_foreign_thread_needs_a_reason_once(self):
        t = self.person_thread()
        err = self.refused_post("--thread", t, "looking")
        self.assertIn("--why", err)
        self.posted("--thread", t, "--why", "asked by the owner to check the deploy", "looking")
        part = self.part(t)
        self.assertEqual((part["why"], part["opened_by"]), ("asked by the owner to check the deploy", "post"))
        self.posted("--thread", t, "still looking")
        self.posted("--thread", t, "--why", "another reason", "done")
        self.assertEqual(self.part(t)["why"], "asked by the owner to check the deploy", "the first reason stays")
        self.assertEqual([m["dir"] for m in self.msgs(t)], ["out", "out", "out"])

    def test_direct_messages_need_no_reason(self):
        pid = self.posted("the deploy window is at 9:00")
        self.assertEqual(self.chat.posts[pid]["channel_id"], self.dm)
        self.assertEqual((self.part(pid)["opened_by"], self.part(pid)["why"]), ("reply", None))
        self.posted("--channel", "dm:bob", "--new-thread", "hello bob")
        self.posted("--channel", "grp", "--new-thread", "hello both")
        t = self.chat.post(self.grp, self.bob, "a group thread")
        self.posted("--thread", t, "a reply in a group thread")
        pid = self.posted("--why", "a reason nobody needed", "with a reason")
        self.assertEqual(self.part(pid)["why"], "a reason nobody needed", "kept: the dialog had none")

    def test_a_reply_needs_no_reason(self):
        t = self.person_thread()
        r = self.chat.post(self.team_ch, self.bob, "a reply in it", root=t)
        self.chat_event(t, post=r, text="a reply in it")
        pid = self.posted("--thread", t, "on it")
        self.assertEqual(self.chat.posts[pid]["root_id"], t)
        self.assertEqual([m["dir"] for m in self.msgs(t)], ["in", "out"], "one dialog, in and out")
        self.assertTrue(dialogs.has_dialog("deployer", "t", r), "found by any recorded post id")
        self.assertEqual(self.part(t)["opened_by"], "event")

    def test_the_turns_thread_needs_no_reason(self):
        self.break_database()
        t = self.person_thread()
        self.chat_event(t, post=t)                       # the database could not record it
        self.turn(t)
        pid = self.posted("on it")
        self.assertEqual(self.chat.posts[pid]["root_id"], t, "into the turn's thread")
        dialogs.path().rmdir()                           # a working database that knows nothing of the thread
        self.turn(t, ended=1)
        self.refused_post("--thread", t, "the turn is over")
        self.turn(t)
        self.posted("--thread", t, "explicitly into the turn's thread")

    def test_pin_edit_cancel_conclude_need_no_reason(self):
        self.posted("--channel", "team", "--pin", "status", "all green")
        old = self.chat.post(self.team_ch, self.bot, "old words", props={"agent": "deployer"})
        rc, out, err = self.run_post("--edit", old, "new words")
        self.assertEqual(rc, 0, out + err)
        self.start_edge()
        rc, out, err = self.run_post("--channel", "team", "--new-thread", "--why", "the deploy needs a yes", "--to", "ann",
                                     "--ask", "Deploy now?", "yes", "no")
        self.assertEqual(rc, 0, out + err)
        q = out.split("question ", 1)[1].split()[0]
        card = out.split("post ", 1)[1].split(")")[0]
        self.assertEqual(self.part(card)["why"], "the deploy needs a yes")
        self.assertEqual([m["kind"] for m in self.msgs(card)], ["question"])
        rc, out, err = self.run_post("--cancel", q, "moot")
        self.assertEqual(rc, 0, out + err)
        t = self.person_thread()
        dm_root = self.chat.post(self.dm, self.bot, "discussion")
        askstore.discussions_path("t").parent.mkdir(parents=True, exist_ok=True)
        askstore.discussions_path("t").write_text(json.dumps({dm_root: {
            "asker": "deployer", "channel": self.team_ch, "thread": t, "user": "ann", "dm_channel": self.dm}}))
        rc, out, err = self.run_post("--conclude", dm_root, "we deploy at nine")
        self.assertEqual(rc, 0, out + err)
        (m,) = self.msgs(t)
        self.assertEqual(m["dir"], "out", "the conclusion is recorded in the source thread")
        self.assertIn("we deploy at nine", m["text"])
        self.assertEqual(self.msgs(self.posted("x"))[0]["kind"], "post")
        self.assertFalse([m for m in self.msgs() if "all green" in (m["text"] or "")], "a pin is not recorded")

    def test_the_relay_is_decided_on_its_target(self):
        env = self.tmp / "config" / "connections" / "t.env"
        env.write_text(env.read_text().replace("SESSIONS=deployer,rogue", "SESSIONS=deployer,rogue,solo") + "RELAY=relay\n")
        relay = self.chat.user("relay", bot=True, owner=self.ann)
        (self.tmp / "config" / "bots" / "t" / "relay").write_text("tok-relay")
        self.tok["tok-relay"] = relay
        os.environ["AIMOST_ROLE"] = "solo"
        pid = self.posted("--new-thread", "a report from solo")
        post_ = self.chat.posts[pid]
        self.assertEqual(self.chat.channels[post_["channel_id"]]["type"], "D", "the relay resolved the owner's DM")
        self.assertEqual(self.part(pid, role="solo")["opened_by"], "reply")

    def test_a_multi_line_or_long_reason_is_refused(self):
        for why in ("two\nlines", "x" * 301, "  "):
            err = self.refused_post("--channel", "team", "--new-thread", "--why", why, "text")
            self.assertIn("--why", err)
        self.posted("--channel", "team", "--new-thread", "--why", "x" * 300, "text")

    def test_structural_rule_without_the_database(self):
        os.environ["AIMOST_DIALOGS"] = "0"
        t = self.person_thread()
        self.posted("--thread", t, "a reply into a thread nobody recorded")
        self.refused_post("--channel", "team", "--new-thread", "a new thread")
        self.assertFalse(dialogs.path().exists())


class WhyReview(DialogWorld, IsolatedTest):
    """Fixes after review of the reason rule and the recording of a question."""

    def setUp(self):
        super().setUp()
        self.dialog_world(env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")

    def test_a_database_that_cannot_be_created_keeps_the_structural_rule(self):
        t = self.person_thread()
        blocker = self.tmp / "a-file"
        blocker.write_text("")
        os.environ["AIMOST_STATE_DIR"] = str(blocker / "state")      # no file, and none can be made
        self.posted("--thread", t, "a reply into an existing thread passes")
        self.refused_post("--channel", "team", "--new-thread", "a new thread still needs its reason")

    def test_a_question_is_recorded_from_what_the_card_returned(self):
        self.start_edge()
        self.chat.calls.clear()
        out = self.posted("--channel", "team", "--new-thread", "--why", "the deploy needs a yes", "--to", "ann",
                          "--ask", "Deploy now?", "yes", "no")
        self.assertEqual(self.chat.calls.count(("GET", f"/channels/{self.team_ch}")), 1, "the channel is read once")
        self.assertEqual([m["post"] for m in self.msgs(out)], [out])

    def test_nothing_raises_after_the_card_went_out(self):
        self.start_edge()
        with mock.patch.object(post.Poster, "record", side_effect=RuntimeError("boom")):
            rc, out, err = self.run_post("--channel", "team", "--new-thread", "--why", "the deploy needs a yes", "--to",
                                         "ann", "--ask", "Deploy now?", "yes", "no")
        self.assertEqual(len(self.cards()), 1, "the card went out")
        self.assertEqual(rc, 0, out + err)
