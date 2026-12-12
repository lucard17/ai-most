"""Agent directory from bot profiles (status spec): offline table rules, publishing against the real server."""

from __future__ import annotations

import contextlib
import io
import json
import os
import time
import uuid
from unittest import mock

import test_admin
from helpers import IsolatedTest
from itenv import IT, requires_mattermost

from aimost import agents, cli_agents
from aimost import mattermost as mm
from aimost.names import P
from aimost_admin import executor


class Table(IsolatedTest):
    def test_owner_by_longest_prefix(self):
        conn = {"BOT_OWNERS": "ann:ann, ann-x:bob"}
        self.assertEqual(agents.owner_of("ann-deploy", conn), "@ann")
        self.assertEqual(agents.owner_of("ann-x-review", conn), "@bob")
        self.assertEqual(agents.owner_of("annex", conn), agents.SHARED)
        self.assertEqual(agents.owner_of("ops", {}), agents.SHARED)

    def test_rows_sorted_shared_first_service_apart(self):
        conn = {"BOT_OWNERS": "ann:ann", "BOT_SERVICE": "buttons"}
        users = [{"username": "ann-b", "bot_description": "does b"},
                 {"username": "zeta", "bot_description": "shared |pipe|\n  spaced"},
                 {"username": "ann-a", "bot_description": ""},
                 {"username": "buttons", "bot_description": "x"}]
        t = agents.table(conn, users)
        rows = [r for r in t.splitlines() if r.startswith("| @")]
        self.assertEqual(rows, ["| @zeta | shared | shared /pipe/ spaced |",
                                "| @ann-a | @ann | no description |",
                                "| @ann-b | @ann | does b |"])
        self.assertTrue(t.rstrip().endswith("@buttons"))

    def test_renamed_bot(self):
        """A bot renamed in place: the directory carries it under the new login, owner and description unchanged."""
        conn = {"BOT_OWNERS": "ann:ann"}
        before = [{"username": "ann-ext-ai", "bot_description": "ext-ai does things"},
                  {"username": "ann-review", "bot_description": "reviews"}]
        after = [dict(before[0], username="ann-ai-delegate"), before[1]]       # same account, same description
        rows = lambda users: [r for r in agents.table(conn, users).splitlines() if r.startswith("| @")]
        self.assertEqual(rows(after), ["| @ann-ai-delegate | @ann | ext-ai does things |",
                                       "| @ann-review | @ann | reviews |"])
        self.assertEqual([r for r in rows(before) if "ext-ai" in r], ["| @ann-ext-ai | @ann | ext-ai does things |"])
        self.assertNotIn("@ann-ext-ai", agents.table(conn, after))

    def test_renamed_bot_through_the_server_list(self):
        """What the publication reads from the server: the same account answers under the new login, so the directory has
        the new row and no old one, and the description (the profile's, not the login's) is as it was."""
        acct = {"id": "b1", "username": "ann-ext-ai", "is_bot": True, "delete_at": 0, "bot_description": "ext-ai does things"}

        def api(method, path, body=None):
            if path.startswith("/teams/name/"):
                return {"id": "T1"}
            if path.startswith("/users?in_team=T1"):
                return [dict(acct)]
            raise AssertionError(path)
        conn = {"NAME": "t", "TEAM": "t", "BOT_OWNERS": "ann:ann"}
        first = agents.table(conn, agents.bots(conn, api))
        self.assertIn("| @ann-ext-ai | @ann | ext-ai does things |", first)
        acct["username"] = "ann-ai-delegate"                            # PUT /bots/b1 {"username": …}
        second = agents.table(conn, agents.bots(conn, api))
        self.assertIn("| @ann-ai-delegate | @ann | ext-ai does things |", second)
        self.assertNotIn("ann-ext-ai", second)

    def test_long_description_cut(self):
        self.assertEqual(len(agents.clean("x" * 500)), agents.DESC_MAX + 1)


@requires_mattermost
class PublishOnServer(IsolatedTest):
    """`aimost agents publish` on the disposable server: pinned once, edited in place, unchanged → no write."""

    def setUp(self):
        super().setUp()
        self.conn = {"NAME": "it", "URL": IT["AIMOST_IT_URL"]}
        self.owner = IT["AIMOST_IT_TOKEN_OWNER"]
        self.prefix = "t" + uuid.uuid4().hex[:6]
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True)
        (cfg / "bots" / "it").mkdir(parents=True)
        (cfg / "connections" / "it.env").write_text(
            f"URL={IT['AIMOST_IT_URL']}\nTEAM={IT['AIMOST_IT_TEAM']}\nOWNER=owner\nBOT_OWNERS={self.prefix}:owner\n")
        (cfg / "bots" / "it" / "deployer").write_text(IT["AIMOST_IT_BOT_DEPLOYER"])
        self.channel = "dir-" + uuid.uuid4().hex[:8]
        ch = self.call("POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"], "name": self.channel,
                                             "display_name": self.channel, "type": "O"})
        self.ch_id = ch["id"]
        self.call("POST", f"/channels/{ch['id']}/members", {"user_id": IT["AIMOST_IT_BOT_ID_DEPLOYER"]})
        self.bot = self.call("POST", "/bots", {"username": f"{self.prefix}-scout",
                                               "display_name": "scout", "description": "finds things"})
        self.call("POST", f"/teams/{IT['AIMOST_IT_TEAM_ID']}/members",
                  {"team_id": IT["AIMOST_IT_TEAM_ID"], "user_id": self.bot["user_id"]})

    def tearDown(self):
        try:
            self.call("POST", f"/bots/{self.bot['user_id']}/disable")
        except mm.HTTPError:
            pass
        super().tearDown()

    def call(self, method, path, body=None):
        return mm.api(self.conn, method, path, body, token=self.owner)

    def run_publish(self):
        return self.aimost("agents", "publish", "--via", "it", "--channel", self.channel, env={"AIMOST_ROLE": "deployer"})

    def pinned(self):
        return list((self.call("GET", f"/channels/{self.ch_id}/pinned").get("posts") or {}).values())

    def test_created_unchanged_updated(self):
        r = self.run_publish()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("directory created", r.stdout)
        pins = self.pinned()
        self.assertEqual(len(pins), 1)
        self.assertIn(f"| @{self.prefix}-scout | @owner | finds things |", pins[0]["message"])
        first = pins[0]

        # The table lists every bot of the team, and other tests add and disable bots on the shared server meanwhile:
        # a run may legitimately say "updated". Repeat until a quiet moment; the quiet run must not write.
        for _ in range(5):
            before = self.call("GET", f"/posts/{first['id']}")["update_at"]
            r = self.run_publish()
            if "directory unchanged" in r.stdout:
                break
            self.assertIn(f"directory updated (post {first['id']})", r.stdout)
        self.assertIn("directory unchanged", r.stdout)
        self.assertEqual(self.call("GET", f"/posts/{first['id']}")["update_at"], before)

        self.call("PUT", f"/bots/{self.bot['user_id']}", {"username": f"{self.prefix}-scout",
                                                          "display_name": "scout", "description": "finds more"})
        r = self.run_publish()
        self.assertIn(f"directory updated (post {first['id']})", r.stdout)
        pins = self.pinned()
        self.assertEqual([p["id"] for p in pins], [first["id"]])
        self.assertIn("finds more", pins[0]["message"])
        self.assertTrue(pins[0]["props"].get(agents.MARK), "an edit keeps the mark, so the next run finds the post")

    def test_disabled_bot_left_out(self):
        self.call("POST", f"/bots/{self.bot['user_id']}/disable")
        r = self.aimost("agents", "table", "--via", "it", env={"AIMOST_ROLE": "deployer"})
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(f"{self.prefix}-scout", r.stdout)
        self.assertIn("@deployer", r.stdout)

    def test_private_guard_blocks(self):
        env = self.tmp / "config" / "connections" / "it.env"
        env.write_text(env.read_text() + "PRIVATE_GUARD=on\n")
        r = self.run_publish()
        self.assertEqual(r.returncode, 5)
        self.assertIn("no private-patterns", r.stderr)
        (self.tmp / "config" / "private-patterns").write_text("# comment\nfinds\\s+thing\n")
        r = self.run_publish()
        self.assertEqual(r.returncode, 5)
        self.assertIn("finds\\s+thing", r.stderr)
        self.assertEqual(self.pinned(), [])

    def test_session_without_bot(self):
        r = self.aimost("agents", "table", "--via", "it", env={"AIMOST_ROLE": "nobody"})
        self.assertEqual(r.returncode, 3)


class DirectoryWorld(test_admin.World):
    """The edge keeps the directory (status spec): bots of the team, their owners as the server records them."""

    def setUp(self):
        super().setUp()
        c = self.c
        self.agents_ch = c.channel(self.team, "agents", "O", {self.ann, self.bob, c.me})
        self.bob_notes = c.user("bob-notes", bot=True, owner=self.bob)
        self.helper = c.user("helper", bot=True, owner=c.me)
        self.buttons = c.user("buttons", bot=True, owner=self.ann)
        c.bots[self.bob_notes]["description"] = "keeps notes"
        c.team_members[self.team] = {self.ann, self.bob, self.req_bot, self.bob_notes, self.helper, self.buttons, c.me}
        self.env.update(EDGE_AGENTS_CHANNEL=self.agents_ch, EDGE_AGENTS_SERVICE="buttons")
        self.make_edge()

    def directories(self, channel=None):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(agents.MARK)
                and p["channel_id"] == (channel or self.agents_ch)]

    def rows(self, post):
        return [r for r in post["message"].splitlines() if r.startswith("| @")]

    def create_bot(self, name):
        self.ask("bot-create", {"team": "t", "username": name, "owner": "ann", "description": "reviews"})
        return self.press()


class EdgeDirectory(DirectoryWorld):
    def test_no_channel_no_directory(self):
        self.env.pop("EDGE_AGENTS_CHANNEL")
        self.make_edge()
        r = self.create_bot("ann-review")
        self.assertIn("✅ done", r["update"]["message"])
        executor.sweep(self.e)
        self.assertEqual([p for p in self.c.posts.values() if (p["props"] or {}).get(agents.MARK)], [],
                         "no directory, in town-square or anywhere")

    def test_a_bot_action_republishes(self):
        self.assertTrue(self.adm.publish_directory())
        first = self.directories()
        self.assertEqual(len(first), 1)
        self.assertTrue(first[0]["is_pinned"])
        self.assertEqual(first[0]["user_id"], self.c.me)
        r = self.create_bot("ann-review")
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        now = self.directories()
        self.assertEqual([p["id"] for p in now], [first[0]["id"]], "edited in place, no second post")
        self.assertIn("| @ann-review | @ann | reviews |", now[0]["message"])

    def test_whose_comes_from_the_server(self):
        self.make_edge(EDGE_AGENTS_SHARED="ann-ops")
        self.adm.publish_directory()
        post = self.directories()[0]
        self.assertEqual(self.rows(post), ["| @ann-ops | shared | no description |",
                                           "| @helper | shared | no description |",
                                           "| @bob-notes | @bob | keeps notes |"])
        self.assertTrue(post["message"].rstrip().endswith("@buttons"), "service bots apart")
        self.assertNotIn("BOT_OWNERS", json.dumps(self.env), "no client file decides")

    def test_copies_are_unpinned_not_deleted(self):
        copies = []
        for who in (self.req_bot, self.bob_notes):
            pid = self.c.post(self.agents_ch, who, "📇 old directory", props={agents.MARK: True})
            self.c.posts[pid]["is_pinned"] = True
            copies.append(pid)
        persons = self.c.post(self.agents_ch, self.bob, "my own list", props={agents.MARK: True})
        self.c.posts[persons]["is_pinned"] = True
        self.adm.publish_directory()
        mine = [p for p in self.directories() if p["user_id"] == self.c.me]
        self.assertEqual(len(mine), 1)
        self.assertTrue(mine[0]["is_pinned"])
        for pid in copies:
            self.assertIn(pid, self.c.posts, "never deleted")
            self.assertFalse(self.c.posts[pid]["is_pinned"], "unpinned")
        self.assertTrue(self.c.posts[persons]["is_pinned"], "a person's marked post is left alone")
        lines = [j for j in self.journal() if j.get("action") == "agents-directory"]
        self.assertEqual(sorted((j["target"], j["result"]) for j in lines), sorted((p, "unpinned") for p in copies))
        self.assertEqual({j["author"] for j in lines}, {"ann-ops", "bob-notes"})

    def test_older_own_copies_are_deleted(self):
        old = self.c.post(self.agents_ch, self.c.me, "📇 older", props={agents.MARK: True}, at=1)
        new = self.c.post(self.agents_ch, self.c.me, "📇 newer", props={agents.MARK: True}, at=2)
        for pid in (old, new):
            self.c.posts[pid]["is_pinned"] = True
        self.adm.publish_directory()
        self.assertNotIn(old, self.c.posts)
        self.assertEqual([p["id"] for p in self.directories()], [new], "the newest is edited in place")
        self.assertIn(("DELETE", f"/posts/{old}"), self.c.calls, "an ordinary delete of its own post")
        self.assertEqual([(j["target"], j["result"]) for j in self.journal() if j.get("action") == "agents-directory"],
                         [(old, "deleted")])

    def test_unchanged_writes_nothing(self):
        self.adm.publish_directory()
        before = len(self.c.writes)
        self.adm.publish_directory()
        self.assertEqual(self.c.writes[before:], [])

    def test_the_sweep_republishes(self):
        t0 = time.time()
        executor.sweep(self.e, clock=lambda: t0)
        post = self.directories()[0]
        self.c.bots[self.bob_notes]["description"] = "keeps better notes"
        executor.sweep(self.e, clock=lambda: t0 + 5 * 3600)
        self.assertNotIn("better", self.c.posts[post["id"]]["message"], "not before EDGE_AGENTS_EVERY_H")
        executor.sweep(self.e, clock=lambda: t0 + 6 * 3600)
        self.assertIn("| @bob-notes | @bob | keeps better notes |", self.c.posts[post["id"]]["message"])
        self.assertEqual(len(self.directories()), 1)
        self.make_edge(EDGE_AGENTS_EVERY_H="0")
        self.c.bots[self.bob_notes]["description"] = "zero"
        executor.sweep(self.e, clock=lambda: t0 + 600 * 3600)
        self.assertNotIn("zero", self.c.posts[post["id"]]["message"], "0 publishes only after bot actions")

    def test_a_failed_publication_does_not_change_the_result(self):
        self.c.fail_always = [(rf"GET /channels/{self.agents_ch}/pinned", 500)]
        r = self.create_bot("ann-review")
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertTrue(any("agent directory not published" in x for x in self.lines), self.lines)
        self.assertEqual(self.directories(), [])
        self.c.fail_always = []
        executor.sweep(self.e)
        self.assertEqual(len(self.directories()), 1, "the next sweep tries again")
        self.assertIn("@ann-review", self.directories()[0]["message"])


class Publish(DirectoryWorld):
    """`aimost agents publish` on a client: the channel is named, and a directory is never doubled (status spec)."""

    def setUp(self):
        super().setUp()
        self.me_bot = self.c.user("ann-dev", bot=True, owner=self.ann)
        self.c.team_members[self.team].add(self.me_bot)
        self.conn_file(extra="")

    def conn_file(self, extra):
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True, exist_ok=True)
        (cfg / "bots" / "c").mkdir(parents=True, exist_ok=True)
        (cfg / "connections" / "c.env").write_text(f"URL=http://chat.test\nTEAM=t\nOWNER=ann\nBOT_OWNERS=ann:ann\n"
                                                   f"EDGE_ACCOUNT=edge\n{extra}")
        tok = cfg / "bots" / "c" / "dev"
        tok.write_text("x" * 26)
        tok.chmod(0o600)

    def run_cli(self, *args):
        def api(conn, method, path, body=None, token=None, timeout=None):
            saved, self.c.me = self.c.me, self.me_bot
            try:
                return self.c(method, path, body)
            finally:
                self.c.me = saved
        err, out = io.StringIO(), io.StringIO()
        with mock.patch.object(mm, "api", api), mock.patch.dict(os.environ, {"AIMOST_ROLE": "dev"}), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            code = cli_agents.main(["publish", "--via", "c", *args])
        return code, out.getvalue(), err.getvalue()

    def pin(self, channel, who):
        pid = self.c.post(channel, who, "📇 directory", props={agents.MARK: True})
        self.c.posts[pid]["is_pinned"] = True
        return pid

    def test_no_channel_is_refused(self):
        code, _, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("--channel", err)
        self.assertIn("AGENTS_CHANNEL", err)
        self.assertEqual(self.c.writes, [], "nothing is posted, in town-square or anywhere")

    def test_the_edges_directory_is_not_doubled(self):
        self.pin(self.agents_ch, self.c.me)
        before = len(self.c.posts)
        code, _, err = self.run_cli("--channel", "agents")
        self.assertEqual(code, 2)
        self.assertIn("the edge keeps the directory in ~agents", err)
        self.assertEqual(len(self.c.posts), before)

    def test_another_bots_directory_is_not_doubled(self):
        self.pin(self.agents_ch, self.bob_notes)
        before = len(self.c.posts)
        self.conn_file("AGENTS_CHANNEL=agents\n")
        code, _, err = self.run_cli()
        self.assertEqual(code, 2)
        self.assertIn("@bob-notes", err)
        self.assertEqual(len(self.c.posts), before)

    def test_its_own_directory_is_edited(self):
        town = self.pub
        own = self.pin(town, self.me_bot)
        persons = self.pin(town, self.bob)
        code, out, err = self.run_cli("--channel", "town")
        self.assertEqual(code, 0, err)
        self.assertIn(f"directory updated (post {own})", out)
        self.assertTrue(self.c.posts[persons]["is_pinned"], "a person's marked post is not a directory")
        self.conn_file("AGENTS_CHANNEL=agents\n")
        code, out, err = self.run_cli()
        self.assertEqual(code, 0, err)
        self.assertIn("directory created", out, "AGENTS_CHANNEL names the channel")
