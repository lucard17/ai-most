"""The optional ``admin`` plugin (admin spec; Oracle: upstream chat-edge-admin.test.sh): the closed action list, the dry
run and the confirmation post, the press by a confirmer on its own post, the fingerprint, copies before deleting,
rollbacks (24 h, once, never into a private channel), failures midway, the request side and ``aimost bot add`` without an
admin token."""

from __future__ import annotations

import hashlib
import io
import json
import os
import string
import time
import unittest
from unittest import mock

import helpers
from helpers import IsolatedTest
from fakechat import Chat
from attested import _WHO, ChatWorld

from aimost import edge as edgemod
from aimost.names import P
from aimost_admin import executor, request

ADM, SEC = "a" * 40, "s" * 40


class World(IsolatedTest):
    def setUp(self):
        super().setUp()
        c = self.c = Chat()
        self.team = c.team("t")
        self.ann = c.user("ann")              # the edge owner and the confirmer
        self.bob = c.user("bob")
        self.req_bot = c.user("ann-ops", bot=True, owner=self.ann)     # a role's own bot: it asks, ann is its bot owner
        self.log = c.channel(self.team, "admin-log", "P", {self.ann, c.me})
        self.home = c.channel(self.team, "ops", "O", {self.ann, self.req_bot})    # the role's channel: the status line
        self.pub = c.channel(self.team, "town", "O", {self.ann, self.bob})
        self.priv = c.channel(self.team, "secret", "P", {self.ann, self.bob})
        self.dm = c.channel(self.team, "a__b", "D", {self.ann, self.bob})
        self.env = {"EDGE_BOT_TOKEN": "t" * 26, "EDGE_CARD_SECRET": "c" * 40, "EDGE_SECRET": SEC[:-1] + "x", "EDGE_ADMIN_SECRET": ADM, "EDGE_ADMIN_CONFIRMERS": self.ann,
                    "EDGE_ADMIN_LOG_CHANNEL": self.log,
                    "EDGE_ADMIN_STATE": str(self.tmp / "state"), "EDGE_DATA_DIR": str(self.tmp / "edge"),
                    "EDGE_OWNER": "ann", "EDGE_PUBLIC": "edge:1"}
        self.lines = []
        self.asking = {"ann": self.req_bot}
        self.make_edge()

    def make_edge(self, **env):
        self.e = edgemod.Edge(env=dict(self.env, **env), call=self.c, log=self.lines.append)
        self.adm = executor.Admin(self.e)

    def bot_of(self, origin):
        """The asking bot of a person: a role's bot whose bot owner is ``origin`` (made once, a member of the role's channel)."""
        if origin not in self.asking:
            owner = next((u for u, v in self.c.users.items() if v["username"] == origin), None) or self.c.user(origin)
            b = self.c.user(f"{origin}-asker", bot=True, owner=owner)
            self.c.members[self.home].add(b)
            self.asking[origin] = b
        return self.asking[origin]

    def edge_dm(self, user):
        """The direct message of ``user`` with the edge account (made once, as the server makes a DM)."""
        for cid, ch in self.c.channels.items():
            if ch["type"] == "D" and self.c.members[cid] == {user, self.c.me}:
                return cid
        return self.c.channel(self.team, f"{user}__edge", "D", {user, self.c.me})

    def agent(self, args, by=None, channel=None):
        """``/agent admin <args>`` as the chat server delivers it: the caller and the channel come from the callback."""
        from aimost import commands
        by = by or self.req_bot
        u = self.c.users[by]
        call = commands.Call(edge=self.e, name="agent", sub="admin", args=list(args), user_id=by, user_name=u["username"],
                             team_id=self.team, channel_id=channel or self.edge_dm(by), caller=dict(u),
                             role="peer" if u["is_bot"] else "person")
        return self.adm.agent(call)

    # the flow as Mattermost runs it
    def ask(self, action, target, origin="ann", why="tidy up", channel=None, by=None, place=None, body=None):
        """A role's bot writes the request into its direct message with the edge account and calls ``/agent admin``.
        ``origin`` names whose bot asks (the bot owner); the request itself carries no origin."""
        by = by or self.bot_of(origin)
        where = channel or self.edge_dm(by)
        req = dict({"action": action, "target": target, "why": why, "place": place or {"channel_id": self.home}},
                   **(body or {}))
        pid = self.c.post(where, by, "request", props={P("admin"): req})
        out = self.agent([pid], by=by, channel=where)
        return pid, out

    def status_line(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_status"))][-1]

    def confirm_post(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))][-1]

    def press(self, post=None, answer="yes", user=None, ctx=None):
        post = post or self.confirm_post()
        acts = post["props"]["attachments"][0]["actions"]
        c = ctx or next(a["integration"]["context"] for a in acts if a["integration"]["context"]["answer"] == answer)
        r = self.adm.press({"user_id": user or self.ann, "post_id": post["id"], "context": c})
        if "update" in r:                 # Mattermost applies the update to the post
            post = self.c.posts[post["id"]]
            post["message"], post["props"] = r["update"]["message"], r["update"]["props"]
        return r

    def journal(self):
        p = self.tmp / "state" / "journal.jsonl"
        return [json.loads(x) for x in p.read_text().splitlines()] if p.exists() else []


class Flow(World):
    def test_delete_posts_permanently_after_a_copy(self):
        root = self.c.post(self.pub, self.bob, "spam")
        reply = self.c.post(self.pub, self.ann, "re", root=root)
        other = self.c.post(self.pub, self.bob, "more", files=2)
        _, out = self.ask("posts-delete", {"post_ids": [root, other]})
        self.assertIn("dry run ready", out)
        msg = self.confirm_post()["message"]
        self.assertTrue(msg.startswith("🛠 **admin · posts-delete:** Delete permanently 3 post(s)"), msg)
        self.assertIn("**irreversible**", msg)
        self.assertIn("**Attachments: 2", msg)
        self.assertIn("why: `tidy up`", msg)
        self.assertEqual([root, reply, other], [x for x in (root, reply, other) if x in self.c.posts], "nothing yet")
        r = self.press()
        self.assertIn("✅ done 3 of 3", r["update"]["message"])
        self.assertFalse({root, reply, other} & set(self.c.posts))
        res = r["update"]["props"][P("admin_result")]
        bk = json.loads((self.tmp / "state" / "backup" / res["backup"]).read_text())
        self.assertEqual(sorted(p["id"] for p in bk["data"]["posts"]), sorted([root, reply, other]))
        self.assertEqual([j["result"] for j in self.journal()], ["asked", "started", "done"])
        self.assertTrue(any("admin: posts-delete — ✅ done 3 of 3" in p["message"] for p in self.c.posts.values()
                            if p["channel_id"] == self.log), "a line in the log channel")
        self.assertEqual(self.c.posts[self.confirm_post()["id"]]["props"]["attachments"], [], "the buttons are gone")

    def test_status_line_in_the_thread(self):
        root = self.c.post(self.home, self.ann, "tidy the town, please")
        ps = [self.c.post(self.pub, self.bob, f"spam {i}") for i in range(3)]
        pid, out = self.ask("posts-delete", {"post_ids": ps}, place={"channel_id": self.home, "root_id": root})
        card = self.confirm_post()
        self.assertEqual((card["user_id"], card["channel_id"]), (self.c.me, self.log), "the card is the edge's, in the log")
        self.assertIn(f"request card {card['id']}", out, "the answer names the request card")
        line = self.status_line()
        self.assertIn(f"status line {line['id']}", out, "and the status line")
        self.assertEqual((line["user_id"], line["channel_id"], line["root_id"]), (self.c.me, self.home, root),
                         "one line of the edge in the request's thread")
        ctx = card["props"]["attachments"][0]["actions"][0]["integration"]["context"]
        until = (ctx["at"] + executor.TTL_S) * 1000
        self.assertEqual(line["props"][P("admin_status")], {"card": card["id"], "result": "waiting", "until": until})
        hhmm = time.strftime("%H:%M", time.gmtime(until / 1000))
        mins = executor.TTL_S // 60
        self.assertRegex(line["message"], rf"^🛠 posts-delete — waiting for ✅ for ({mins}|{mins - 1}) min \(until {hhmm} UTC\): "
                                          rf"https://chat.test/t/pl/{card['id']}$", "the term both ways: the edge's zone is UTC")
        self.assertIn(pid, self.c.posts, "the edge deletes no post it did not write: the asking bot deletes its own")
        self.press()
        line = self.c.posts[line["id"]]
        self.assertEqual(line["message"], f"🛠 posts-delete — done 3 of 3: https://chat.test/t/pl/{card['id']}")
        self.assertEqual(line["props"][P("admin_status")]["result"], "done")
        self.assertEqual(len([p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_status"))]), 1)
        p = self.c.post(self.pub, self.bob, "more")
        self.ask("posts-delete", {"post_ids": [p]})
        self.press(answer="no")
        self.assertIn("declined", self.status_line()["message"])
        self.assertEqual(self.status_line()["props"][P("admin_status")]["result"], "declined")

    def test_no_copy_no_delete(self):
        p = self.c.post(self.pub, self.bob, "x")
        self.ask("posts-delete", {"post_ids": [p]})
        with mock.patch.object(executor.Admin, "backup_write", side_effect=OSError("disk")):
            r = self.press()
        self.assertIn("the copy was not written", r["ephemeral_text"])
        self.assertIn(p, self.c.posts)
        self.assertFalse(any(m == "DELETE" for m, _ in self.c.calls))

    def test_category_and_its_rollback(self):
        c2 = self.c.channel(self.team, "news", "O", {self.ann})
        own = {"id": "x" * 26, "type": "custom", "display_name": "Mine", "channel_ids": [self.pub]}
        self.c.cats[(self.bob, self.team)] = [own]
        self.ask("sidebar-category", {"team": "t", "name": "Rules", "channels": ["town", "news"], "users": ["ann", "bob"]})
        self.assertIn("People: 2 (create 2, extend 0)", self.confirm_post()["message"])
        r = self.press()
        self.assertIn("done 2 of 2", r["update"]["message"])
        names = {u: [c["display_name"] for c in self.c.cats[(u, self.team)]] for u in (self.ann, self.bob)}
        self.assertEqual(names, {self.ann: ["Rules"], self.bob: ["Mine", "Rules"]})
        res_post = self.confirm_post()["id"]
        self.c.cats[(self.ann, self.team)][0]["channel_ids"].append(self.priv)   # ann put her own channel there
        out = self.agent(["rollback", res_post])
        self.assertIn("dry run ready", out)
        self.assertIn("this is a rollback", self.confirm_post()["message"])
        self.press()
        self.assertEqual([c["display_name"] for c in self.c.cats[(self.bob, self.team)]], ["Mine"], "own category stays")
        self.assertEqual([(c["display_name"], c["channel_ids"]) for c in self.c.cats[(self.ann, self.team)]],
                         [("Rules", [self.priv])], "created by the edge, but holds her channel now — kept")
        self.assertIn("already rolled back", self.agent(["rollback", res_post]))
        del c2

    def test_a_rollback_is_asked_by_the_askers_bot_only(self):
        self.ask("sidebar-category", {"team": "t", "name": "Rules", "channels": ["town"], "users": ["ann", "bob"]})
        self.press()
        res_post = self.confirm_post()["id"]
        out = self.agent(["rollback", res_post], by=self.bot_of("bob"))
        self.assertIn("asked by the bot of the person who asked for the action", out)
        self.assertNotIn("this is a rollback", self.confirm_post()["message"], "no rollback card for a stranger's bot")
        self.assertIn("dry run ready", self.agent(["rollback", res_post], by=self.bot_of("ann")))

    def test_member_add_and_remove(self):
        carol = self.c.user("carol")
        self.ask("channel-member-add", {"team": "t", "channel": "town", "user": "carol"})
        self.press()
        self.assertIn(carol, self.c.members[self.pub])
        self.ask("channel-member-remove", {"team": "t", "channel": "secret", "user": "bob"})
        self.assertIn("(private)", self.confirm_post()["message"])
        self.press()
        self.assertNotIn(self.bob, self.c.members[self.priv])
        out = self.agent(["rollback", self.confirm_post()["id"]])
        self.assertIn("ask a member of that channel", out, "never back into a private channel")

    def test_bot_create_and_enable(self):
        self.ask("bot-create", {"team": "t", "username": "ann-new", "owner": "ann", "channels": ["town"]})
        self.assertIn("No token is issued", self.confirm_post()["message"])
        self.press()
        bot = next(b for b in self.c.bots.values() if b["username"] == "ann-new")
        self.assertEqual(bot["owner_id"], self.ann)
        self.assertIn(bot["user_id"], self.c.members[self.pub])
        old = self.c.user("ann-old", bot=True, owner=self.ann, deleted=True)
        t1, t2 = self.c.token(old), self.c.token(old)
        self.ask("bot-enable", {"username": "ann-old"})
        self.assertIn("**Live tokens: 2", self.confirm_post()["message"])
        self.press()
        self.assertEqual((self.c.bots[old]["delete_at"], self.c.tokens[t1]["is_active"], self.c.tokens[t2]["is_active"]),
                         (0, False, False), "tokens revoked before enabling")

    def test_the_directory_is_published_off_the_press(self):
        """A bot action's republication runs after the press answered, on an Admin of its own (review of #250)."""
        self.make_edge(EDGE_AGENTS_CHANNEL=self.pub)
        jobs, calls = [], []
        real = executor.Admin.publish_directory
        with mock.patch.object(executor.Admin, "spawn", staticmethod(jobs.append)), \
                mock.patch.object(executor.Admin, "publish_directory",
                                  lambda a: calls.append(a) or real(a)):
            self.ask("bot-create", {"team": "t", "username": "ann-new", "owner": "ann"})
            self.press()
            self.assertEqual((len(jobs), calls), (1, []), "the press does not publish itself")
            jobs[0]()
        self.assertEqual(len(calls), 1)
        self.assertIsNot(calls[0], self.adm, "an Admin of its own")

    def test_failure_midway_keeps_the_rollback_data(self):
        self.ask("bot-create", {"team": "t", "username": "ann-x", "owner": "ann"})
        real = self.c.__call__

        def broken(method, path, body=None):
            if "/assign/" in path:
                raise OSError("network")
            return real(method, path, body)
        self.e._call = broken
        r = self.press()
        self.assertIn("❌ failure midway", r["update"]["message"])
        res = r["update"]["props"][P("admin_result")]
        undo = json.loads((self.tmp / "state" / "undo" / res["backup"]).read_text())
        self.assertTrue(undo["bot"])
        self.assertEqual(self.journal()[-1]["result"], "error")
        self.assertEqual(self.status_line()["props"][P("admin_status")]["result"], "error", "the thread learns it")


class DeletionRefusal(World):
    """The server may have ServiceSettings.EnableAPIPostDeletion off: every permanent delete then answers 501."""

    def with_config(self, enabled, delete_fails=None):
        real = self.c.__call__
        delete_fails = (enabled is False) if delete_fails is None else delete_fails

        def call(method, path, body=None):
            if method == "GET" and path == "/config":
                ss = {"SiteURL": "https://chat.test"}
                if enabled is not None:
                    ss["EnableAPIPostDeletion"] = enabled
                return {"ServiceSettings": ss}
            if delete_fails and method == "DELETE" and "permanent=true" in path:
                raise self.http_error(path, 501, {"id": "api.post.delete_post.not_enabled.app_error",
                                                  "message": "Permanent post deletion is disabled."})
            return real(method, path, body)
        self.e._call = call

    @staticmethod
    def http_error(path, code, body):
        import io
        import urllib.error
        return urllib.error.HTTPError(path, code, "x", {}, io.BytesIO(json.dumps(body).encode()))

    def test_dry_run_refuses_when_deletion_is_off(self):
        p = self.c.post(self.pub, self.bob, "x")
        self.with_config(False)
        _, out = self.ask("posts-delete", {"post_ids": [p]})
        self.assertIn("EnableAPIPostDeletion", out)
        self.assertIn("refused", out)
        self.assertNotIn("dry run ready", out)
        self.assertIn(p, self.c.posts)

    def test_system_messages_dry_run_refuses_when_deletion_is_off(self):
        self.c.post(self.pub, self.bob, "joined", type_="system_join_channel")
        self.with_config(False)
        _, out = self.ask("system-messages-delete", {"team": "t", "channel": "town", "since": 0, "until": 2 ** 50,
                                                     "types": ["system_join_channel"]})
        self.assertIn("EnableAPIPostDeletion", out)

    def test_dry_run_passes_when_deletion_is_on(self):
        p = self.c.post(self.pub, self.bob, "x")
        self.with_config(True)
        _, out = self.ask("posts-delete", {"post_ids": [p]})
        self.assertIn("dry run ready", out)
        self.assertNotIn("could not check", self.confirm_post()["message"])

    def test_dry_run_says_so_when_config_cannot_be_read(self):
        p = self.c.post(self.pub, self.bob, "x")
        self.c.config_forbidden = True
        _, out = self.ask("posts-delete", {"post_ids": [p]})
        self.assertIn("dry run ready", out, "prior behaviour kept")
        self.assertIn("could not check", self.confirm_post()["message"])

    def test_result_and_log_carry_the_first_api_error(self):
        p = self.c.post(self.pub, self.bob, "x")
        self.with_config(True, delete_fails=True)      # the server says "on" yet answers 501 (e.g. a proxy or a stale config)
        self.ask("posts-delete", {"post_ids": [p]})
        r = self.press()
        msg = r["update"]["message"]
        self.assertIn("partial 0 of 1", msg)
        self.assertIn("api.post.delete_post.not_enabled.app_error", msg)
        self.assertIn("501", msg)
        self.assertTrue(any("api.post.delete_post.not_enabled.app_error" in l for l in self.lines), self.lines)
        self.assertIn(p, self.c.posts)

    def test_non_json_error_body_falls_back_to_the_code(self):
        import io
        import urllib.error
        p = self.c.post(self.pub, self.bob, "x")
        self.ask("posts-delete", {"post_ids": [p]})
        real = self.c.__call__

        def call(method, path, body=None):
            if method == "DELETE" and "permanent=true" in path:
                raise urllib.error.HTTPError(path, 502, "x", {}, io.BytesIO(b"<html>bad gateway</html>"))
            return real(method, path, body)
        self.e._call = call
        msg = self.press()["update"]["message"]
        self.assertIn("partial 0 of 1", msg)
        self.assertIn("first error: 502", msg)
        self.assertNotIn("html", msg)


class BotDelete(World):
    """``bot-delete``: the tokens die first, the server's delete is disable; a confirmer presses, and the way back is
    ``bot-enable``, not a rollback (admin spec, "Retiring a bot revokes its tokens first")."""

    def setUp(self):
        super().setUp()
        self.bot_user = self.c.user("ann-old", bot=True, owner=self.ann)
        self.t1, self.t2 = self.c.token(self.bot_user), self.c.token(self.bot_user)
        self.post_of_bot = self.c.post(self.pub, self.bot_user, "old work")

    def test_retire_then_enable(self):
        self.make_edge(EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        _, out = self.ask("bot-delete", {"username": "ann-old"})
        self.assertIn("dry run ready", out)
        msg = self.confirm_post()["message"]
        self.assertIn("Retire the bot @ann-old, owner @ann", msg)
        self.assertIn("**Live tokens: 2 — revoked first", msg)
        self.assertIn("`bot-enable`", msg, "the card names the way back")
        self.assertNotIn("/agent admin rollback", msg, "no rollback is offered")
        r = self.press(user=self.bob)
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertIn("`bot-enable`", r["update"]["message"], "the result post names the reverse request")
        self.assertTrue(self.c.bots[self.bot_user]["delete_at"], "the server's delete: delete_at set")
        self.assertFalse(self.c.tokens[self.t1]["is_active"] or self.c.tokens[self.t2]["is_active"], "tokens die first")
        self.assertIn(self.post_of_bot, self.c.posts, "the bot's posts stay")
        out = self.agent(["rollback", self.confirm_post()["id"]])
        self.assertIn("no rollback: ask for the reverse action", out)
        _, out = self.ask("bot-enable", {"username": "ann-old"})
        self.assertIn("dry run ready", out)
        r = self.press(user=self.bob)
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertIn("/bot-token ann-old", r["update"]["message"], "the result says how to take a new token")
        self.assertEqual(self.c.bots[self.bot_user]["delete_at"], 0, "enabled again")
        self.assertFalse(self.c.tokens[self.t1]["is_active"] or self.c.tokens[self.t2]["is_active"],
                         "enabling does not revive tokens")

    def test_already_retired(self):
        self.c.bots[self.bot_user]["delete_at"] = 1
        self.assertIn("already retired", self.ask("bot-delete", {"username": "ann-old"})[1])

    def test_not_someone_elses_bot(self):
        self.c.user("bob-bot", bot=True, owner=self.bob)
        self.assertIn("not retiring someone else's bot", self.ask("bot-delete", {"username": "bob-bot"})[1])

    def test_a_confirmer_presses(self):
        self.make_edge(EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        self.ask("bot-delete", {"username": "ann-old"})
        r = self.press(user=self.bob)
        self.assertIn("✅ done 1 of 1", r["update"]["message"], "a confirmer who is not the bot owner presses")
        self.assertTrue(self.c.bots[self.bot_user]["delete_at"])


class BotEnable(World):
    """``bot-enable``: a confirmer presses it like any other action; there is no rollback of it."""

    def test_a_confirmer_presses(self):
        self.make_edge(EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        old = self.c.user("ann-old", bot=True, owner=self.ann, deleted=True)
        self.ask("bot-enable", {"username": "ann-old"})
        r = self.press(user=self.bob)
        self.assertIn("✅ done 1 of 1", r["update"]["message"], "a confirmer who is not the bot owner presses")
        self.assertEqual(self.c.bots[old]["delete_at"], 0)
        self.assertIn("`bot-delete`", r["update"]["message"], "the result post names the reverse request")
        self.assertIn("no rollback: ask for the reverse action", self.agent(["rollback", self.confirm_post()["id"]]))


class BotRename(World):
    """``bot-rename``: the login changes in place by ``PUT /bots/{id}`` and is read again (admin spec, "Renaming a bot
    keeps its account"); the read-back alone says whether a patch took effect."""

    def setUp(self):
        super().setUp()
        self.bot_user = self.c.user("ann-ext-ai", bot=True, owner=self.ann)
        self.c.bots[self.bot_user].update(display_name="ann-ext-ai", description="runs the outside models")
        self.tok = self.c.token(self.bot_user)
        self.post_of_bot = self.c.post(self.pub, self.bot_user, "hello")

    def rename(self, new="ann-ai-delegate", old="ann-ext-ai", **kw):
        return self.ask("bot-rename", {"username": old, "new_username": new}, **kw)

    def patches(self):
        return [w for w in self.c.writes if w[0] == "PUT" and w[1].startswith("/bots/")]

    def refused(self, out, word):
        self.assertIn("refused", out)
        self.assertIn(word, out)
        self.assertFalse([p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))],
                         "no confirmation post")
        self.assertEqual(self.patches(), [], "nothing patched")
        self.assertEqual(self.journal()[-1]["result"], "refused")

    def test_every_answer_a_requester_gets_is_told_apart(self):
        """Drift guard: the texts the executor really gives, through the CLI's reading of them (``request.refusal``)."""
        said = lambda text: f"admin: request {'p' * 26} by @ann-ops; edge: {text}"
        pid, ok = self.rename()
        self.assertIsNone(request.refusal(said(ok)), "the dry run is the one success")
        _, no = self.rename(old="ann-nobody", new="ann-else")
        self.assertIn("refused", no)
        self.assertIsNotNone(request.refusal(said(no)), "a refusal of a check is one")
        old = self.adm.command({"user_id": self.req_bot}, [pid])
        self.assertEqual(request.refusal(said(old))[0], 2, "the old command's answer is no success")
        self.assertEqual(request.refusal(said(request.NO_ANSWER))[0], 3)
        self.assertEqual(request.refusal(said("something else"))[0], 2, "an answer nobody knows is no success")

    def test_rename_own(self):
        self.assertIn("dry run ready", self.rename()[1])
        msg = self.confirm_post()["message"]
        self.assertIn("@ann-ext-ai", msg)
        self.assertIn("@ann-ai-delegate", msg)
        self.assertIn("Display name", msg)
        self.assertIn("id, tokens, posts, threads, channels", msg)
        self.assertIn("Old posts keep the text `@ann-ext-ai`", msg)
        self.assertEqual(self.patches(), [], "a dry run writes nothing")
        r = self.press()
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertEqual(self.c.users[self.bot_user]["username"], "ann-ai-delegate")
        self.assertEqual(self.c.bots[self.bot_user]["display_name"], "ann-ai-delegate", "the default display name follows")
        self.assertEqual(self.c.bots[self.bot_user]["description"], "runs the outside models")
        self.assertEqual(self.patches()[0][2], {"username": "ann-ai-delegate", "display_name": "ann-ai-delegate"},
                         "no description in the patch")
        with self.assertRaises(Exception):
            self.c("GET", "/users/username/ann-ext-ai")
        self.assertTrue(self.c.tokens[self.tok]["is_active"])
        self.assertIn(self.post_of_bot, self.c.posts)
        self.assertEqual(self.journal()[-1]["result"], "done")

    def test_display_name_kept(self):
        self.c.bots[self.bot_user]["display_name"] = "Delegate"
        self.rename()
        self.press()
        self.assertEqual(self.patches()[0][2], {"username": "ann-ai-delegate"}, "no display_name in the patch")
        self.assertEqual(self.c.bots[self.bot_user]["display_name"], "Delegate")
        self.assertIn("kept", self.confirm_post()["message"])

    def test_refusals(self):
        c = self.c
        c.user("bob-ext-ai", bot=True, owner=self.bob)
        c.user("helper", bot=True, owner=self.ann)
        gone = c.user("ann-gone", bot=True, owner=self.ann, deleted=True)
        c.user("ann-taken")                                    # a person holds the name
        c.user("ann-sleeper", bot=True, owner=self.ann, deleted=True)    # a disabled bot holds the name
        self.refused(self.rename(old="bob-ext-ai", new="bob-x")[1], "not renaming someone else's bot")
        self.refused(self.rename(old="bob", new="ann-x")[1], "is not a bot")
        self.refused(self.rename(old="ann-gone", new="ann-back")[1], "enable it first")
        self.refused(self.rename(new="ann-ext-ai")[1], "different")
        self.refused(self.rename(new="channel")[1], "username rule")
        self.refused(self.rename(new="ann-taken")[1], "taken")
        self.refused(self.rename(new="ann-sleeper")[1], "taken")
        self.refused(self.rename(new="bob-ext-ai")[1], "taken")
        self.assertEqual(c.users[gone]["username"], "ann-gone")

    def relogin(self, name):
        """The bot of this test already carries another login (the user and the bot record agree, as on the server)."""
        self.c.users[self.bot_user]["username"] = self.c.bots[self.bot_user]["username"] = name

    def drop(self, old="ann-ai-most", new="ai-most", **kw):
        return self.ask("bot-rename", {"username": old, "new_username": new, "drop_prefix": True}, **kw)

    def test_drop_prefix(self):
        """Status/admin spec: the prefix comes off, nothing else; the same account answers the bare login."""
        self.relogin("ann-ai-most")
        self.c.bots[self.bot_user]["display_name"] = "ann-ai-most"
        self.assertIn("dry run ready", self.drop()[1])
        self.assertEqual(self.patches(), [], "a dry run writes nothing")
        r = self.press()
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertIn("`/bot rename ai-most ann-ai-most`", r["update"]["message"], "the reverse request")
        self.assertIn("restart", r["update"]["message"], "the bridge restart")
        self.assertIn("BOT_SERVICE", r["update"]["message"])
        self.assertEqual(self.c.users[self.bot_user]["username"], "ai-most")
        with self.assertRaises(Exception):
            self.c("GET", "/users/username/ann-ai-most")
        self.assertTrue(self.c.tokens[self.tok]["is_active"])
        self.assertEqual(self.journal()[-1]["result"], "done")

    def test_drop_prefix_refusals(self):
        """A drop takes the prefix off and nothing else; an edge without the field refuses the same target."""
        c = self.c
        self.relogin("ann-ai-most")
        c.user("helper", bot=True, owner=self.ann)
        self.refused(self.drop(new="ann-ai-delegate")[1], "exactly")
        self.refused(self.drop(new="ai-most-2")[1], "exactly")
        self.refused(self.drop(old="helper", new="helper2")[1], "has no prefix to drop")
        self.refused(self.drop(new="ai-most-x")[1], "exactly")
        c.user("ai-most")
        self.refused(self.drop()[1], "taken")

    def test_the_longest_owned_prefix_comes_off(self):
        """The owner's login `ann` and a held `ann-ep`: the drop of `ann-ep-x` is `x`, not `ep-x`."""
        self.c.user("ann-ep-review", bot=True, owner=self.ann)
        (self.tmp / "state").mkdir(exist_ok=True)
        (self.tmp / "state" / "journal.jsonl").write_text(json.dumps(
            {"at": 1, "action": "bot-prefix-claim", "origin": "ann", "token": "ann-ep", "result": "done"}) + "\n")
        self.refused(self.drop(old="ann-ep-review", new="ep-review")[1], "exactly")
        self.assertIn("dry run ready", self.drop(old="ann-ep-review", new="review")[1])

    def test_a_refusal_has_its_exit_code(self):
        """Drift guard: the drop's refusals through the CLI's reading of them (``request.refusal``)."""
        said = lambda text: f"admin: request {'p' * 26} by @ann-ops; edge: {text}"
        self.relogin("ann-ai-most")
        self.c.user("helper", bot=True, owner=self.ann)
        self.assertEqual(request.refusal(said(self.drop(old="helper", new="h")[1]))[0], 10, "no prefix to drop")
        self.c.user("bob-ext-ai", bot=True, owner=self.bob)
        self.assertEqual(request.refusal(said(self.rename(old="bob-ext-ai", new="bob-x")[1]))[0], 7,
                         "someone else's bot")
        self.assertEqual(request.refusal(said(self.drop(new="ann-x")[1]))[0], 2)

    def test_the_drop_card_says_what_changes_for_others(self):
        self.relogin("ann-ai-most")
        self.c.user("ann-docs", bot=True, owner=self.ann)
        self.drop()
        msg = self.confirm_post()["message"]
        self.assertIn("`ann-`", msg)
        self.assertIn("reaches nobody", msg)
        self.assertIn('"shared"', msg, "the directory")
        self.assertIn("keep the prefix `ann-`: 2", msg, "the count of bots that keep the prefix (ann-docs and ann-ops)")
        self.assertNotIn("released", msg)
        self.assertIn("aimost bot rename ai-most --drop-prefix --local --apply", msg)
        self.assertIn("Old posts keep the text `@ann-ai-most`", msg)

    def test_drop_last_bot_frees_the_claim(self):
        c = self.c
        self.relogin("ep-review")
        (self.tmp / "state").mkdir(exist_ok=True)
        (self.tmp / "state" / "journal.jsonl").write_text(json.dumps(
            {"at": 1, "action": "bot-prefix-claim", "origin": "ann", "token": "ep", "result": "done"}) + "\n")
        self.assertEqual(self.adm.prefix_holder("ep"), "ann")
        eve = c.user("eve")
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-create=ann|eve")
        claim = lambda: self.ask("bot-prefix-claim", {"token": "ep", "claimant": "eve", "claimant_id": eve}, origin="eve")[1]
        self.assertIn("held by @ann", claim(), "while the bot lives, the prefix is held")
        self.drop(old="ep-review", new="review")
        self.assertIn("claim", self.confirm_post()["message"])
        self.assertIn("released", self.confirm_post()["message"])
        self.assertIn("aimost bot rename review --drop-prefix --prefix ep --local --apply", self.confirm_post()["message"])
        self.assertIn("✅ done 1 of 1", self.press()["update"]["message"])
        self.assertIsNone(self.adm.prefix_holder("ep"), "no hold period")
        self.assertIn("dry run ready", claim(), "another person's claim proceeds like a first claim")

    def test_the_card_does_not_suggest_a_prefix_the_cli_refuses(self):
        """The edge's prefix may hold a dot; the CLI's `--prefix` refuses it: the card says what to do instead."""
        self.relogin("e.p-review")
        (self.tmp / "state").mkdir(exist_ok=True)
        (self.tmp / "state" / "journal.jsonl").write_text(json.dumps(
            {"at": 1, "action": "bot-prefix-claim", "origin": "ann", "token": "e.p", "result": "done"}) + "\n")
        self.drop(old="e.p-review", new="review")
        msg = self.confirm_post()["message"]
        self.assertNotIn("--prefix e.p", msg)
        self.assertIn("`e.p`", msg)
        self.assertIn("--local --apply", msg)

    def test_server_name_rules(self):
        """The probe of group 0: the server also refuses a leading, trailing or doubled dot; lower-case only."""
        def form(new):
            return {"action": "bot-rename", "origin": "ann", "why": "w",
                    "target": {"username": "ann-ext-ai", "new_username": new}}
        for bad in ("ann-a.", "ann..a", "ann-a..b", ".ann", "Ann-X", "ann-X", "all", "channel", "matterbot", "system",
                    "a" * 65, "", "ann ai"):
            with self.assertRaises(executor.Refused, msg=bad):
                executor.validate(form(bad))
        for good in ("ann-a.b", "ann-a_b", "ann-1", "a" * 64):
            self.assertEqual(executor.validate(form(good))[1], {"username": "ann-ext-ai", "new_username": good})
        with self.assertRaises(executor.Refused):
            executor.validate(dict(form("ann-x"), target={"username": "ann-ext-ai"}))
        self.refused(self.rename(new="ann-a..b")[1], "username rule")

    def test_held_prefix_is_a_prefix(self):
        self.c.user("ep-review", bot=True, owner=self.ann)
        (self.tmp / "state").mkdir(exist_ok=True)
        (self.tmp / "state" / "journal.jsonl").write_text(json.dumps(
            {"at": 1, "action": "bot-prefix-claim", "origin": "ann", "token": "ep", "result": "done"}) + "\n")
        self.assertIn("dry run ready", self.rename(old="ep-review", new="ep-deploy")[1])
        self.assertNotIn("Note:", self.confirm_post()["message"], "a name under the owner's held prefix needs no note")
        self.assertIn("dry run ready", self.rename(old="ep-review", new="ann-review")[1], "to the owner's login: any free name")
        self.assertNotIn("Note:", self.confirm_post()["message"], "the owner's own login needs no note")
        self.assertEqual(self.patches(), [])

    def test_edge_settings_are_residue(self):
        self.make_edge(EDGE_CHANNEL_OWNERS="town:ann-ext-ai,other:ann-x")
        self.rename()
        self.assertIn("EDGE_CHANNEL_OWNERS", self.confirm_post()["message"])

    def test_done_only_when_both_reads_agree(self):
        self.c.patch_quirk = "silent"            # 200, nothing changed
        self.rename()
        r = self.press()
        self.assertIn("partial 0 of 1", r["update"]["message"])
        self.assertEqual(self.journal()[-1]["result"], "partial")
        self.assertEqual(self.c.users[self.bot_user]["username"], "ann-ext-ai")

    def test_an_answer_400_that_wrote_counts_by_the_read(self):
        self.c.patch_quirk = "applied_400"       # the server: an upper-case name answers 400 and changes the login
        self.rename()
        r = self.press()
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertEqual(self.c.users[self.bot_user]["username"], "ann-ai-delegate")

    def test_a_taken_name_meanwhile_is_not_done(self):
        self.rename()
        self.c.user("ann-ai-delegate")           # taken between the card and the press: the fingerprint no longer fits
        self.assertIn("refused", self.press()["ephemeral_text"])
        self.assertEqual(self.patches(), [])

    def test_the_owners_own_refusal_still_ends_the_card(self):
        self.rename()
        card = self.confirm_post()
        yes = next(a["integration"]["context"] for a in card["props"]["attachments"][0]["actions"]
                   if a["integration"]["context"]["answer"] == "yes")
        r = self.press(card, answer="no")
        self.assertIn("declined", r["update"]["message"])
        again = self.adm.press({"user_id": self.ann, "post_id": card["id"], "context": yes})
        self.assertIn("refused", again["ephemeral_text"])
        self.assertEqual(self.patches(), [], "the card is over: nothing renamed")


    def test_a_confirmer_presses(self):
        self.make_edge(EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        self.rename()
        r = self.press(user=self.bob)
        self.assertIn("✅ done 1 of 1", r["update"]["message"], "a confirmer who is not the bot owner presses")
        self.assertEqual(self.c.users[self.bot_user]["username"], "ann-ai-delegate")

    def test_a_confirmers_decline_ends_the_card(self):
        self.make_edge(EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        self.rename()
        card = self.confirm_post()
        yes = next(a["integration"]["context"] for a in card["props"]["attachments"][0]["actions"]
                   if a["integration"]["context"]["answer"] == "yes")
        r = self.press(card, answer="no", user=self.bob)
        self.assertIn("declined by @bob", r["update"]["message"], "a confirmer who is not the bot owner declines")
        again = self.adm.press({"user_id": self.ann, "post_id": card["id"], "context": yes})
        self.assertIn("refused", again["ephemeral_text"])
        self.assertEqual(self.patches(), [], "nothing renamed")

    def test_no_rollback_the_reverse_is_named(self):
        """Admin spec, "a rename is undone by the reverse rename": no rollback; the result names the reverse request."""
        self.assertIn("dry run ready", self.rename(new="code-helper")[1])
        card = self.confirm_post()["message"]
        self.assertNotIn("/agent admin rollback", card)
        self.assertIn("no rollback", card)
        r = self.press()
        msg = r["update"]["message"]
        self.assertIn("✅ done 1 of 1", msg)
        self.assertIn("`/bot rename code-helper ann-ext-ai`", msg, "the reverse request")
        self.assertIn("no CLI form moves it", msg, "a free name: the local step is by hand")
        self.assertNotIn("aimost bot rename ann-ext-ai", msg, "the CLI takes roles, never logins")
        n = len(self.patches())
        out = self.agent(["rollback", self.confirm_post()["id"]])
        self.assertIn("refused", out)
        self.assertIn("no rollback: ask for the reverse action — `/bot rename code-helper ann-ext-ai`", out)
        self.assertEqual(len(self.patches()), n, "nothing patched")
        self.assertIn("dry run ready", self.rename(old="code-helper", new="ann-ext-ai")[1], "the reverse goes like the first")
        self.assertIn("✅ done 1 of 1", self.press()["update"]["message"])
        self.assertEqual(self.c.users[self.bot_user]["username"], "ann-ext-ai")
        self.assertEqual(self.c.bots[self.bot_user]["display_name"], "ann-ext-ai", "the display name followed both ways")

    def test_the_card_explains_any_free_name(self):
        """Admin spec, "the card explains, the confirmer decides": any free name passes; the card says what the asker
        wants and what a confirmer should know."""
        c = self.c
        deploy = c.user("ann-deploy", bot=True, owner=self.ann)
        self.assertIn("dry run ready", self.rename(new="code-helper")[1])
        msg = self.confirm_post()["message"]
        self.assertIn("@ann renames their bot @ann-ext-ai to @code-helper", msg)
        self.assertIn("a bare name", msg)
        self.assertIn("dry run ready", self.rename(old="ann-deploy", new="bob-deploy")[1])
        msg = self.confirm_post()["message"]
        self.assertIn("`bob` is the login of another person, @bob", msg)
        self.assertNotIn("a bare name", msg)
        c.user("bx-one", bot=True, owner=self.bob)
        with open(self.tmp / "state" / "journal.jsonl", "a") as f:
            f.write(json.dumps({"at": 1, "action": "bot-prefix-claim", "origin": "bob", "token": "bx",
                                "result": "done"}) + "\n")
        self.assertIn("dry run ready", self.rename(old="ann-deploy", new="bx-deploy")[1])
        msg = self.confirm_post()["message"]
        self.assertIn("`bx` is a bot prefix held by @bob", msg)
        self.assertIn("dry run ready", self.rename(new="ann-x")[1])
        self.assertNotIn("Note:", self.confirm_post()["message"], "the owner's own prefix needs no note")
        self.assertEqual(self.patches(), [], "nothing before a press")
        r = self.press(answer="no")
        self.assertIn("declined", r["update"]["message"])
        self.assertEqual(self.patches(), [], "❌ ends it with nothing patched")
        cards = [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))]
        self.press(cards[1])
        self.assertEqual(c.users[deploy]["username"], "bob-deploy", "the confirmer's ✅ decides")

    def test_the_local_step_takes_roles(self):
        """The CLI's single form takes roles under the owner's prefix: the local step strips it, or says it is by hand."""
        self.rename()
        msg = self.press()["update"]["message"]
        self.assertIn("`aimost bot rename ext-ai ai-delegate --local --apply`", msg)
        self.assertNotIn("aimost bot rename ann-ext-ai", msg)
        self.c.user("ep-review", bot=True, owner=self.ann)
        with open(self.tmp / "state" / "journal.jsonl", "a") as f:
            f.write(json.dumps({"at": 1, "action": "bot-prefix-claim", "origin": "ann", "token": "ep",
                                "result": "done"}) + "\n")
        self.rename(old="ep-review", new="ep-deploy")
        self.assertIn("`aimost bot rename review deploy --prefix ep --local --apply`", self.confirm_post()["message"])
        msg = self.press()["update"]["message"]
        self.assertIn("`aimost bot rename review deploy --prefix ep --local --apply`", msg)
        self.rename(old="ann-ai-delegate", new="code-helper")
        msg = self.press()["update"]["message"]
        self.assertIn("no CLI form moves it", msg)
        self.assertIn("aimost connection set <connection> BOT_SERVICE", msg)
        self.assertIn("restart", msg)

    def test_a_fresh_claim_of_another_is_noted(self):
        """A prefix another person claimed last, with no bot under it yet, is theirs too: not a bare name."""
        (self.tmp / "state").mkdir(exist_ok=True)
        with open(self.tmp / "state" / "journal.jsonl", "a") as f:
            f.write(json.dumps({"at": 1, "action": "bot-prefix-claim", "origin": "bob", "token": "bx",
                                "result": "done"}) + "\n")
        self.assertIn("dry run ready", self.rename(new="bx-deploy")[1])
        msg = self.confirm_post()["message"]
        self.assertIn("`bx` is the latest claim of @bob", msg)
        self.assertNotIn("a bare name", msg)

    def test_a_named_asker_does_not_press_for_another_persons_bot(self):
        """A person named for the action may ask for the edge owner's bot, but another confirmer presses it."""
        carol = self.c.user("carol")
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-rename=carol;bot-delete=carol",
                       EDGE_ADMIN_CONFIRMERS=f"{self.ann},{carol}")
        self.assertIn("dry run ready", self.rename(origin="carol")[1])
        card = self.confirm_post()
        r = self.press(card, user=carol)
        self.assertIn("another confirmer presses it", r["ephemeral_text"])
        self.assertEqual(self.patches(), [], "nothing renamed")
        self.assertIn("✅ done 1 of 1", self.press(card)["update"]["message"], "the card is alive for another confirmer")
        self.ask("bot-delete", {"username": "ann-ai-delegate"}, origin="carol")
        self.assertIn("another confirmer presses it", self.press(user=carol)["ephemeral_text"])
        own = self.c.user("carol-x", bot=True, owner=carol)
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-rename=*", EDGE_ADMIN_CONFIRMERS=f"{self.ann},{carol}")
        self.ask("bot-rename", {"username": "carol-x", "new_username": "carol-y"}, origin="carol")
        self.assertIn("✅ done 1 of 1", self.press(user=carol)["update"]["message"], "their own bot: they may press")
        self.assertEqual(self.c.users[own]["username"], "carol-y")


class BotPrefixRename(World):
    """``bot-prefix-rename``: all of an owner's bots under one prefix move to another by one press — the batch derived
    from the server, disabled bots included (admin spec, "A prefix rename moves all of an owner's bots by one press")."""

    OLD, NEW = "ep", "pn"

    def setUp(self):
        super().setUp()
        c = self.c
        self.review = c.user("ep-review", bot=True, owner=self.ann)
        self.deploy = c.user("ep-deploy", bot=True, owner=self.ann)
        self.foreign = c.user("ep-x", bot=True, owner=self.bob)
        self.person = c.user("ep-person")                     # a person's account under the same words
        self.claim("pn", "ann", at=5)

    def claim(self, token, who, at=1):
        p = self.tmp / "state" / "journal.jsonl"
        p.parent.mkdir(exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps({"at": at, "action": "bot-prefix-claim", "origin": who, "token": token,
                                "result": "done"}) + "\n")

    def move(self, owner="ann", old="ep", new="pn", **kw):
        return self.ask("bot-prefix-rename", {"owner": owner, "prefix": old, "new_prefix": new}, **kw)

    def cards(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))]

    def patches(self):
        return [w for w in self.c.writes if w[0] == "PUT" and w[1].startswith("/bots/")]

    def refused(self, out, word):
        self.assertIn("refused", out)
        self.assertIn(word, out)
        self.assertEqual(self.cards(), [], "no confirmation post")
        self.assertEqual(self.patches(), [], "nothing patched")
        self.assertEqual(self.journal()[-1]["result"], "refused")

    def login(self, uid):
        return self.c.users[uid]["username"]

    def test_one_card_whole_batch(self):
        self.assertIn("dry run ready", self.move()[1])
        self.assertEqual(len(self.cards()), 1, "one card for the whole batch, not one per bot")
        msg = self.cards()[0]["message"]
        self.assertIn("@ep-deploy → @pn-deploy", msg)
        self.assertIn("@ep-review → @pn-review", msg)
        self.assertNotIn("ep-x →", msg, "a bot of another owner is never in the batch")
        self.assertNotIn("ep-person →", msg, "a person's account is never in the batch")
        self.assertEqual(self.patches(), [], "a dry run writes nothing")
        r = self.press()
        self.assertIn("✅ done 2 of 2", r["update"]["message"])
        self.assertEqual((self.login(self.review), self.login(self.deploy)), ("pn-review", "pn-deploy"))
        self.assertEqual(self.login(self.foreign), "ep-x")
        self.assertEqual(self.login(self.person), "ep-person")
        self.assertEqual([w[1] for w in self.patches()], [f"/bots/{self.deploy}", f"/bots/{self.review}"],
                         "in the order of the old logins")
        self.assertEqual([j["result"] for j in self.journal() if j["action"] == "bot-prefix-rename"],
                         ["asked", "started", "done"], "one line for the batch")
        self.assertIn("`/bot rename --all pn ep`", r["update"]["message"], "the result names the reverse request")
        self.assertIn("`aimost bot rename --all ep pn --local --apply`", r["update"]["message"])
        pairs = self.journal()[-1]["pairs"]
        self.assertEqual([(x["id"], x["old"], x["new"]) for x in pairs],
                         [(self.deploy, "ep-deploy", "pn-deploy"), (self.review, "ep-review", "pn-review")])
        self.assertIsNone(self.adm.prefix_holder("ep"))
        self.assertIn("no rollback: ask for the reverse action — `/bot rename --all pn ep`",
                      self.agent(["rollback", self.cards()[0]["id"]]))

    def test_disabled_bot_included(self):
        old = self.c.user("ep-old", bot=True, owner=self.ann, deleted=True)
        self.move()
        self.assertTrue(any("include_deleted=true" in p for m, p in self.c.calls if p.startswith("/bots?")),
                        "the batch is read with include_deleted")
        msg = self.cards()[0]["message"]
        line = next(x for x in msg.splitlines() if "@ep-old → @pn-old" in x)
        self.assertIn("disabled", line)
        r = self.press()
        self.assertIn("✅ done 3 of 3", r["update"]["message"])
        self.assertEqual(self.login(old), "pn-old")
        self.assertTrue(self.c.bots[old]["delete_at"], "it stays disabled")
        self.assertFalse([w for w in self.c.writes if w[1].endswith("/enable")], "never enabled")
        last = self.journal()[-1]
        self.assertEqual([x["disabled"] for x in last["pairs"]], [False, True, False])
        self.assertNotIn("ep-old", [u["username"] for u in self.c.users.values()])
        self.assertFalse([u for u in self.c.users.values() if u["username"].startswith("ep-")
                          and u["id"] not in (self.foreign, self.person)], "no login under ep- is left to ann")

    def test_old_prefix_released_at_once(self):
        self.claim("ep", "ann", at=2)
        self.assertEqual(self.adm.prefix_holder("ep"), "ann")
        self.move()
        self.press()
        before = len(self.journal())
        self.assertIsNone(self.adm.prefix_holder("ep"), "released at once")
        self.assertFalse((self.tmp / "state" / "held").exists(), "no hold record")
        self.assertTrue(all(j.get("token") != "ep" or j["action"] == "bot-prefix-claim" for j in
                            [json.loads(x) for x in (self.tmp / "state" / "journal.jsonl").read_text().splitlines()]),
                        "nothing written for the old prefix")
        self.assertEqual(before, len(self.journal()))

    def test_refusals(self):
        c = self.c
        c.user("pn-review")                                       # a person's login holds a target
        self.refused(self.move()[1], "pn-review")
        self.refused(self.move(old="zz")[1], "no bot")          # ann owns nothing under zz-
        self.refused(self.move(owner="bob")[1], "someone else's")
        self.refused(self.move(new="ep")[1], "different")

    def test_new_prefix_may_be_the_owners_login(self):
        self.assertIn("dry run ready", self.move(new="ann")[1])
        self.assertIn("@ep-review → @ann-review", self.cards()[0]["message"])

    def test_a_bot_under_a_longer_held_prefix_stays(self):
        self.claim("ep-core", "ann", at=3)
        core = self.c.user("ep-core-x", bot=True, owner=self.ann)
        self.assertEqual(self.adm.prefix_holder("ep-core"), "ann")
        self.move()
        msg = self.cards()[0]["message"]
        self.assertNotIn("@ep-core-x →", msg)
        self.assertIn("@ep-core-x", msg, "named as staying")
        self.press()
        self.assertEqual(self.login(core), "ep-core-x")

    def test_partial_then_rest(self):
        self.c.fail_once = [rf"PUT /bots/{self.review}"]
        self.move()
        r = self.press()
        self.assertIn("partial 1 of 2", r["update"]["message"])
        self.assertIn("@ep-review", r["update"]["message"], "names the pair that failed")
        self.assertEqual(self.journal()[-1]["result"], "partial")
        self.assertEqual((self.login(self.deploy), self.login(self.review)), ("pn-deploy", "ep-review"))
        self.move()
        msg = self.cards()[-1]["message"]
        self.assertIn("@pn-deploy", msg)
        self.assertIn("renamed earlier", msg)
        self.assertNotIn("@ep-deploy → @pn-deploy", msg)
        self.assertIn("@ep-review → @pn-review", msg)
        r = self.press(self.cards()[-1])
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertEqual(self.login(self.review), "pn-review")
        self.assertEqual([w[1] for w in self.patches()].count(f"/bots/{self.deploy}"), 1, "never patched twice")

    def test_changed_before_press(self):
        self.move()
        self.c.user("ep-new", bot=True, owner=self.ann)
        r = self.press()
        self.assertIn("refused", r["ephemeral_text"])
        self.assertEqual(self.patches(), [])
        self.assertEqual(self.login(self.review), "ep-review")

    def test_a_taken_target_between_card_and_press(self):
        self.move()
        self.c.user("pn-deploy")
        self.assertIn("refused", self.press()["ephemeral_text"])
        self.assertEqual(self.patches(), [])


    def test_a_confirmer_presses(self):
        self.make_edge(EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        self.move()
        r = self.press(user=self.bob)
        self.assertIn("✅ done 2 of 2", r["update"]["message"], "a confirmer who is not the bot owner presses")

    def test_the_card_explains_the_prefix(self):
        """Admin spec, "a prefix that is not ann's": the dry run passes, the card says whose prefix it is."""
        c = self.c
        c.user("pn-x", bot=True, owner=self.bob)
        self.claim("pn", "bob", at=9)                             # bob holds pn now and ann's claim is displaced
        self.assertIn("dry run ready", self.move()[1])
        msg = self.cards()[-1]["message"]
        self.assertIn("@ann moves their bots from `ep-` to `pn-`", msg)
        self.assertIn("`pn` is not @ann's", msg)
        self.assertIn("held by @bob", msg)
        self.assertIn("`/bot prefix pn`", msg)
        self.assertIn("dry run ready", self.move(new="zz")[1], "an unclaimed prefix")
        msg = self.cards()[-1]["message"]
        self.assertIn("`zz` is not @ann's", msg)
        self.assertIn("`/bot prefix zz`", msg)
        self.assertNotIn("held by @", msg)
        self.assertIn("dry run ready", self.move(new="bob")[1], "another person's login")
        self.assertIn("`bob` is the login of another person, @bob", self.cards()[-1]["message"])
        self.assertIn("dry run ready", self.move(new="ann")[1])
        self.assertNotIn("Note:", self.cards()[-1]["message"], "the owner's own login needs no note")
        self.assertEqual(self.patches(), [], "nothing before a press")
        self.press(self.cards()[0])
        self.assertEqual((self.login(self.review), self.login(self.deploy)), ("pn-review", "pn-deploy"),
                         "the confirmer's ✅ moves the batch")

    def test_the_way_back_is_per_pair_when_the_new_prefix_had_bots(self):
        """`--all pn ep` would also move a bot that was under `pn-` before: the way back is then named pair by pair."""
        self.c.user("pn-ops", bot=True, owner=self.ann)
        self.move()
        card = self.cards()[-1]["message"]
        self.assertIn("`/bot rename pn-review ep-review`", card)
        self.assertNotIn("--all pn ep", card)
        msg = self.press()["update"]["message"]
        self.assertIn("`/bot rename pn-deploy ep-deploy`", msg)
        self.assertIn("`/bot rename pn-review ep-review`", msg)
        self.assertNotIn("--all pn ep", msg)
        out = self.agent(["rollback", self.cards()[0]["id"]])
        self.assertIn("`/bot rename pn-review ep-review`", out)
        self.assertNotIn("--all pn ep", out)

    def test_another_persons_fresh_claim_is_named(self):
        self.claim("zz", "bob", at=9)
        self.move(new="zz")
        msg = self.cards()[-1]["message"]
        self.assertIn("`zz` is the latest claim of @bob", msg)
        self.assertIn("would take it from @bob", msg, "the hint says what `/bot prefix zz` would do")
        self.c.user("pn-x", bot=True, owner=self.bob)
        self.claim("pn", "bob", at=10)
        self.move()
        msg = self.cards()[-1]["message"]
        self.assertIn("refused while @bob holds it", msg)


class AnyPerson(World):
    """EDGE_ADMIN_ORIGINS with ``*`` (l17 30.11): any person asks for their own bot; the rest — the named admins."""
    def setUp(self):
        super().setUp()
        self.make_edge(EDGE_OWNER="", EDGE_ADMIN_ORIGINS="*=ann;bot-create=*;bot-enable=*;bot-delete=*")

    def test_a_person_creates_and_enables_own_bot(self):
        self.ask("bot-create", {"team": "t", "username": "bob-dev", "owner": "bob"}, origin="bob")
        self.press()
        bot = next(b for b in self.c.bots.values() if b["username"] == "bob-dev")
        self.assertEqual(bot["owner_id"], self.bob)
        self.c.user("bob-old", bot=True, owner=self.bob, deleted=True)
        self.ask("bot-enable", {"username": "bob-old"}, origin="bob")
        self.assertIn("Enable the bot @bob-old, owner @bob", self.confirm_post()["message"])

    def test_not_for_someone_else_and_not_the_rest(self):
        self.assertIn("only for the person who asks",
                      self.ask("bot-create", {"team": "t", "username": "ann-x", "owner": "ann"}, origin="bob")[1])
        self.c.user("ann-old", bot=True, owner=self.ann, deleted=True)
        self.assertIn("not enabling someone else's bot", self.ask("bot-enable", {"username": "ann-old"}, origin="bob")[1])
        self.assertIn("is asked only by ann", self.ask("posts-delete", {"post_ids": ["a" * 26]}, origin="bob")[1])
        sub = self.c.user("ann-ops-sub", bot=True, owner=self.req_bot)      # a bot whose bot owner is a bot
        self.c.members[self.home].add(sub)
        self.assertIn("a request comes from a person's bot", self.ask("bot-enable", {"username": "ann-old"}, by=sub)[1])

    def test_retire_own_and_foreign(self):
        self.make_edge(EDGE_OWNER="", EDGE_ADMIN_ORIGINS="*=ann;bot-create=*;bot-enable=*;bot-delete=*",
                       EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        self.c.user("bob-old", bot=True, owner=self.bob)
        self.ask("bot-delete", {"username": "bob-old"}, origin="bob")
        self.assertIn("Retire the bot @bob-old, owner @bob", self.confirm_post()["message"])
        self.press(user=self.bob)
        self.assertEqual(self.journal()[-1]["result"], "done")
        self.c.user("ann-old", bot=True, owner=self.ann)
        self.assertIn("not retiring someone else's bot",
                      self.ask("bot-delete", {"username": "ann-old"}, origin="bob")[1])

    def test_rename_own_and_foreign(self):
        self.make_edge(EDGE_OWNER="", EDGE_ADMIN_ORIGINS="*=ann;bot-create=*;bot-enable=*;bot-delete=*;bot-rename=*",
                       EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        bob_bot = self.c.user("bob-old", bot=True, owner=self.bob)
        self.ask("bot-rename", {"username": "bob-old", "new_username": "bob-new"}, origin="bob")
        self.assertIn("@bob-old", self.confirm_post()["message"])
        self.press(user=self.bob)
        self.assertEqual(self.journal()[-1]["result"], "done")
        self.assertEqual(self.c.users[bob_bot]["username"], "bob-new")
        self.c.user("ann-old", bot=True, owner=self.ann)
        self.assertIn("not renaming someone else's bot",
                      self.ask("bot-rename", {"username": "ann-old", "new_username": "ann-new"}, origin="bob")[1])
        self.assertIn("not renaming someone else's bot",
                      self.ask("bot-rename", {"username": "ann-old", "new_username": "bob-new2"}, origin="bob")[1])

    def test_prefix_rename_own_and_foreign(self):
        self.make_edge(EDGE_OWNER="", EDGE_ADMIN_ORIGINS="*=ann;bot-create=*;bot-prefix-rename=*",
                       EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        one = self.c.user("bx-one", bot=True, owner=self.bob)
        self.c.user("ann-old", bot=True, owner=self.ann)
        self.ask("bot-prefix-rename", {"owner": "bob", "prefix": "bx", "new_prefix": "bob"}, origin="bob")
        self.assertIn("@bx-one → @bob-one", self.confirm_post()["message"])
        self.press(user=self.bob)
        self.assertEqual(self.journal()[-1]["result"], "done")
        self.assertEqual(self.c.users[one]["username"], "bob-one")
        n = len(self.c.writes)
        self.assertIn("someone else's", self.ask("bot-prefix-rename", {"owner": "ann", "prefix": "ann", "new_prefix": "bob"},
                                                 origin="bob")[1])
        self.c.user("bob-y", bot=True, owner=self.bob)
        self.assertIn("someone else's", self.ask("bot-prefix-rename", {"owner": "bob", "prefix": "bob", "new_prefix": "ann"},
                                                 origin="ann")[1], "a named admin acts for the edge owner only, and it is empty here")
        self.assertEqual([w for w in self.c.writes[n:] if w[0] == "PUT"], [], "nothing patched")

    def test_a_named_admin_renames_the_edge_owners_bot(self):
        self.make_edge(EDGE_OWNER="ann", EDGE_ADMIN_ORIGINS="bot-rename=*|carol")
        self.c.user("carol")
        self.c.user("ann-old", bot=True, owner=self.ann)
        self.assertIn("dry run ready", self.ask("bot-rename", {"username": "ann-old", "new_username": "ann-new"},
                                                origin="carol")[1])

    def test_a_named_admin_creates_for_another_person(self):
        self.make_edge(EDGE_OWNER="", EDGE_ADMIN_ORIGINS="*=ann;bot-create=*|ann;bot-enable=*")
        self.ask("bot-create", {"team": "t", "username": "bob-y", "owner": "bob"}, origin="ann")
        self.assertIn("owner @bob", self.confirm_post()["message"])

    def test_without_edge_owner_enable_works_for_own_bot(self):
        self.make_edge(EDGE_OWNER="", EDGE_ADMIN_ORIGINS="*=ann")
        self.c.user("ann-old", bot=True, owner=self.ann, deleted=True)
        self.ask("bot-enable", {"username": "ann-old"})
        self.assertIn("Enable the bot @ann-old", self.confirm_post()["message"])


class SelfService(World):
    """``/bot add`` (commands spec): a person orders their first bot in the chat — the origin and the name come from
    the callback, the edge posts every answer itself; no bridge is ever constructed in this world."""

    def setUp(self):
        super().setUp()
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-create=*")

    def order(self, user, text, plugins="admin"):
        from aimost import commands
        if plugins is None:
            return commands.run(self.e, "bot", {"user_id": user, "user_name": self.c.users[user]["username"],
                                                "team_id": self.team, "channel_id": self.pub, "text": text})
        with mock.patch.dict(os.environ, {"AIMOST_PLUGINS": plugins}):
            return commands.run(self.e, "bot", {"user_id": user, "user_name": self.c.users[user]["username"],
                                                "team_id": self.team, "channel_id": self.pub, "text": text})

    def cards(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin"))]

    def test_the_card_names_the_person_the_server_saw(self):
        out = self.order(self.bob, 'add review "code review help"')
        self.assertIn("Ordered `@bob-review`", out)
        self.assertIn("recorded", out)
        cards = self.cards()
        self.assertEqual(len(cards), 1, "one request post")
        req = cards[0]["props"][P("admin")]
        self.assertEqual(req["origin"], "bob")
        self.assertEqual(req["target"]["username"], "bob-review")
        self.assertEqual(req["target"]["owner"], "bob", "owner and origin are the callback's person")
        self.assertEqual(req["target"]["channels"], [], "the bot joins no channel")
        self.assertEqual(cards[0]["user_id"], self.c.me, "the edge's own bot posts the card")
        self.assertIn("Asks: `bob`", self.confirm_post()["message"])
        self.assertEqual([j["result"] for j in self.journal()], ["ordered", "asked"])

    def test_press_creates_the_bot_and_the_owner_learns_it_from_code(self):
        self.order(self.bob, 'add review "code review help"')
        r = self.press()
        self.assertIn("✅ done", r["update"]["message"])
        bot = next(b for b in self.c.bots.values() if b["username"] == "bob-review")
        self.assertEqual(bot["owner_id"], self.bob)
        dms = [p for p in self.c.posts.values()
               if self.c.channels[p["channel_id"]]["type"] == "D" and p["user_id"] == self.c.me
               and self.c.channels[p["channel_id"]]["team_id"] == self.team
               and self.bob in self.c.members[p["channel_id"]]]
        self.assertEqual(len(dms), 1, "the edge DMs the owner")
        for frag in ("you are its owner", "/bot-token bob-review", "joined no channel"):
            self.assertIn(frag, dms[0]["message"])
        self.assertNotIn("```", dms[0]["message"], "no secret in the DM")
        self.assertEqual([j["result"] for j in self.journal()], ["ordered", "asked", "started", "done"],
                         "the token is not held: the person has no bot to claim with — `/bot-token` is the way")

    def test_the_status_tells_the_state(self):
        self.assertIn("Nothing recorded for you yet", self.order(self.bob, "add status"))
        self.order(self.bob, 'add review "x"')
        self.assertIn("@bob-review — recorded", self.order(self.bob, "add status"))
        self.press()
        self.assertIn("@bob-review — created", self.order(self.bob, "add status"))
        self.order(self.bob, 'add ops "watch"')
        self.press(answer="no")
        st = self.order(self.bob, "add status")
        self.assertIn("@bob-ops — refused", st)
        self.assertIn("declined by @ann", st)
        self.assertIn("Nothing recorded for you yet", self.order(self.ann, "add status"), "the journal speaks per person")

    def test_refusals_leave_no_request_post(self):
        self.assertIn("/bot add <role>", self.order(self.bob, "add"))
        self.assertIn("what the bot is for", self.order(self.bob, "add review"))
        self.assertIn("A role is letters", self.order(self.bob, "add ../evil x"))
        self.assertIn("Say it shorter", self.order(self.bob, 'add review "' + "y" * 200 + '"'))
        self.make_edge()                                    # the default list: the edge owner only
        self.assertIn("Cannot order: bot-create is asked only by ann", self.order(self.bob, 'add review "x"'))
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-create=*")
        self.c.user("bob-review")
        self.assertIn("`@bob-review` is taken", self.order(self.bob, 'add review "x"'))
        self.assertEqual(self.cards(), [], "nothing of the above reached the log channel")

    def test_without_the_admin_plugin_the_command_says_so(self):
        self.assertIn("not set up", self.order(self.bob, 'add review "x"', plugins=None))
        self.assertEqual(self.cards(), [])


class PrefixClaims(World):
    """`/bot prefix` (commands spec): a person claims a short bot prefix in the chat — held while a carrying bot
    lives, names only future bots; no bridge is ever constructed in this world."""

    def setUp(self):
        super().setUp()
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-create=*")   # claims travel with the order gate

    def claim(self, user, text, plugins="admin"):
        from aimost import commands
        form = {"user_id": user, "user_name": self.c.users[user]["username"], "team_id": self.team,
                "channel_id": self.pub, "text": text}
        if plugins is None:
            return commands.run(self.e, "bot", form)
        with mock.patch.dict(os.environ, {"AIMOST_PLUGINS": plugins}):
            return commands.run(self.e, "bot", form)

    def cards(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin"))]

    def owner_dms(self, person):
        return [p for p in self.c.posts.values()
                if self.c.channels[p["channel_id"]]["type"] == "D" and p["user_id"] == self.c.me
                and person in self.c.members[p["channel_id"]]]

    def test_a_claim_travels_like_an_order(self):
        out = self.claim(self.bob, "prefix ep")
        self.assertIn("Claim of `ep` recorded", out)
        cards = self.cards()
        self.assertEqual(len(cards), 1, "one request post")
        req = cards[0]["props"][P("admin")]
        self.assertEqual(req["action"], "bot-prefix-claim")
        self.assertEqual(req["origin"], "bob", "the server names the claimant from the callback")
        self.assertEqual(req["target"], {"token": "ep", "claimant": "bob", "claimant_id": self.bob})
        self.assertEqual(cards[0]["user_id"], self.c.me, "the edge's own bot posts the card")
        r = self.press()
        self.assertIn("✅ done", r["update"]["message"])
        self.assertEqual([j["result"] for j in self.journal()], ["ordered", "asked", "started", "done"])
        self.assertEqual(self.journal()[-1].get("token"), "ep", "the claim binds in the journal")
        dms = self.owner_dms(self.bob)
        self.assertEqual(len(dms), 1, "the claimant hears the claim from the code, not from a session")
        self.assertIn("Bot prefix `ep` is yours", dms[0]["message"])

    def test_a_claimed_prefix_names_future_bots(self):
        self.claim(self.bob, "prefix ep")
        self.press()
        out = self.claim(self.bob, 'add review "code review help"')
        self.assertIn("Ordered `@ep-review`", out, "the recording answer echoes the effective name")
        req = self.cards()[-1]["props"][P("admin")]
        self.assertEqual(req["target"]["username"], "ep-review")
        self.press()
        self.assertIn("ep-review", [b["username"] for b in self.c.bots.values()])

    def test_one_prefix_one_person(self):
        self.claim(self.bob, "prefix ep")
        self.press()
        self.claim(self.bob, 'add review "x"')
        self.press()                                        # @ep-review lives — bob holds `ep`
        eve = self.c.user("eve")
        out = self.claim(eve, "prefix ep")
        self.assertIn("`ep` is held by @bob", out)
        self.assertEqual(len(self.cards()), 2, "a foreign claim refused before any card")

    def test_a_freed_prefix_is_free_again(self):
        self.claim(self.bob, "prefix ep")
        self.press()
        self.claim(self.bob, 'add review "x"')
        self.press()
        bid = next(b["user_id"] for b in self.c.bots.values() if b["username"] == "ep-review")
        self.c.bots[bid]["delete_at"] = int(time.time() * 1000)     # retired: the prefix freed by rule
        eve = self.c.user("eve")
        self.assertIn("Claim of `ep` recorded", self.claim(eve, "prefix ep"))
        self.assertEqual(len(self.cards()), 3)

    def test_rebranding_moves_forward_never_sideways(self):
        self.claim(self.bob, "prefix ep")
        self.press()
        self.claim(self.bob, 'add review "x"')
        self.press()                                        # @ep-review lives
        self.claim(self.bob, "prefix pn")
        self.press()                                        # a fresh claim works before any bot carries it
        out = self.claim(self.bob, 'add docs "y"')
        self.assertIn("Ordered `@pn-docs`", out)
        self.press()
        names = [b["username"] for b in self.c.bots.values()]
        self.assertIn("ep-review", names, "a live bot is never renamed")
        self.assertIn("pn-docs", names)

    def test_a_later_claim_by_another_displaces_the_naming(self):
        self.claim(self.bob, "prefix ep")                   # no bot yet: the prefix is free
        self.press()
        eve = self.c.user("eve")
        self.assertIn("Claim of `ep` recorded", self.claim(eve, "prefix ep"))
        self.press()                                        # eve is the last claimant now
        self.assertIn("Ordered `@ep-review`", self.claim(eve, 'add review "x"'))
        self.assertIn("Ordered `@bob-docs`", self.claim(self.bob, 'add docs "y"'),
                      "bob's displaced claim names nothing new")

    def test_the_status_tells_the_state(self):
        self.assertIn("Nothing recorded for you yet", self.claim(self.bob, "prefix status"))
        self.claim(self.bob, "prefix ep")
        self.assertIn("`ep` — recorded", self.claim(self.bob, "prefix status"))
        self.press()
        self.assertIn("`ep` — claimed", self.claim(self.bob, "prefix status"))
        self.claim(self.bob, "prefix pn")
        self.press(answer="no")
        st = self.claim(self.bob, "prefix status")
        self.assertIn("`pn` — refused", st)
        self.assertIn("declined by @ann", st)
        self.assertIn("Nothing recorded for you yet", self.claim(self.ann, "prefix status"),
                      "the journal speaks per person")

    def test_the_form_and_the_command_words(self):
        self.assertIn("/bot prefix <short>", self.claim(self.bob, "prefix"))
        self.assertIn("one short word", self.claim(self.bob, "prefix ep extra"))
        self.assertIn("A prefix is letters", self.claim(self.bob, "prefix ..bad"))
        self.assertEqual(self.cards(), [])
        good = {"action": "bot-prefix-claim", "origin": "bob", "why": "x",
                "target": {"token": "ep", "claimant": "bob", "claimant_id": self.bob}}
        for broken in ({"token": "help"}, {"token": "status"}, {"token": "ep", "claimant": "ann"},
                       {"claimant_id": "x" * 3}):
            req = json.loads(json.dumps(good))
            req["target"].update(broken)
            with self.assertRaises(executor.Refused, msg=str(broken)):
                executor.validate(req)

    def test_origins_travel_with_the_order(self):
        self.make_edge()                                    # the default list: the edge owner only
        self.assertIn("Cannot claim: bot-prefix-claim is asked only by ann", self.claim(self.bob, "prefix ep"))
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-create=ann|bob")
        self.assertIn("Claim of `ep` recorded", self.claim(self.bob, "prefix ep"))

    def test_without_the_admin_plugin_the_command_says_so(self):
        self.assertIn("not set up", self.claim(self.bob, "prefix ep", plugins=None))
        self.assertEqual(self.cards(), [])

    def test_the_id_from_the_callback_is_the_one_that_names(self):
        # a stale card — the login and the id part company — executes as nothing
        self.claim(self.bob, "prefix ep")
        self.cards()[0]["props"][P("admin")]["target"]["claimant_id"] = self.ann
        r = self.press()
        self.assertIn("refused", r.get("ephemeral_text", ""), "the id from the callback must match the login")
        self.assertNotIn("started", [j["result"] for j in self.journal()])


class Refusals(World):
    def refused(self, out):
        self.assertIn("refused", out)
        self.assertFalse([p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))],
                         "no confirmation post")

    def test_closed_list_and_form(self):
        self.refused(self.ask("role-grant", {"user": "bob"})[1])
        self.assertIn("is not in the list", self.ask("role-grant", {})[1])
        self.assertIn("one line", self.ask("posts-delete", {"post_ids": ["a" * 26]}, why="x\ny")[1])
        self.assertIn("is asked only by ann", self.ask("posts-delete", {"post_ids": ["a" * 26]}, origin="eve")[1])

    def test_dm_private_channels_and_foreign_bots(self):
        p = self.c.post(self.dm, self.bob, "x")
        self.assertIn("DM or a group message", self.ask("posts-delete", {"post_ids": [p]})[1])
        self.c.user("carol")
        self.assertIn("ask a member of that channel",
                      self.ask("channel-member-add", {"team": "t", "channel": "secret", "user": "carol"})[1])
        self.assertIn("ask a member of that channel",
                      self.ask("bot-create", {"team": "t", "username": "z", "owner": "ann", "channels": ["secret"]})[1])
        self.c.user("bob-bot", bot=True, owner=self.bob, deleted=True)
        self.assertIn("not enabling someone else's bot", self.ask("bot-enable", {"username": "bob-bot"})[1])
        self.assertIn("is taken", self.ask("bot-create", {"team": "t", "username": "bob", "owner": "ann"})[1])

    def test_who_calls_and_where(self):
        t = {"post_ids": ["a" * 26]}
        body = {"action": "posts-delete", "target": t, "why": "w", "place": {"channel_id": self.home}}
        self.refused(self.ask("posts-delete", t, by=self.ann)[1])
        self.assertIn("asked by a bot", self.ask("posts-delete", t, by=self.ann)[1])
        self.assertIn("direct message with the edge account", self.ask("posts-delete", t, channel=self.home)[1],
                      "a request where people read is refused: it would notify them of a post deleted a second later")
        dm = self.edge_dm(self.req_bot)
        pid = self.c.post(dm, self.bob, "r", props={P("admin"): body})
        self.assertIn("written by another account than the caller", self.agent([pid]))
        pid = self.c.post(dm, self.req_bot, "r", props={P("admin"): body})
        self.assertIn("not in the channel of the call", self.agent([pid], channel=self.home))
        pid = self.c.post(dm, self.req_bot, "r", props={P("admin"): body}, at=int(time.time() * 1000) - 61_000)
        self.assertIn("older than 60 seconds", self.agent([pid]))
        self.assertIn("not a member of the request's place", self.ask("posts-delete", t, place={"channel_id": self.priv})[1])
        self.assertIn("names no place", self.ask("posts-delete", t, body={"place": None})[1])
        root = self.c.post(self.pub, self.bob, "elsewhere")
        self.assertIn("not in the place's channel",
                      self.ask("posts-delete", t, place={"channel_id": self.home, "root_id": root})[1])
        self.assertFalse([p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_status"))], "no status line")
        self.assertTrue(all(j["result"] == "refused" for j in self.journal()), "every refusal is a journal line")
        p = self.c.post(self.pub, self.bob, "x")
        pid, out = self.ask("posts-delete", {"post_ids": [p]})
        self.assertIn("dry run ready", out)
        self.assertIn("served before", self.agent([pid]), "a request post is served once")

    def test_an_admin_request_under_another_prefix_is_named(self):
        """(edge: "A props prefix mismatch is named") an admin request under another prefix is refused with both keys
        and the setting; no card goes to the admins."""
        from aimost import names
        mine = names.PREFIX
        other = "chat" if mine != "chat" else "aimost"
        by = self.bot_of("ann")
        dm = self.edge_dm(by)
        body = {"action": "posts-delete", "target": {"post_ids": ["a" * 26]}, "why": "w", "place": {"channel_id": self.home}}
        pid = self.c.post(dm, by, "request", props={other + "_admin": body})
        out = self.agent([pid], by=by, channel=dm)
        self.refused(out)
        self.assertIn(f"props prefix mismatch — the request carries {other}_admin, this edge reads {P('admin')}: set "
                      f"AIMOST_PROPS_PREFIX={mine} for the bridge (or {mine} in <config>/props-prefix)", out)
        self.assertFalse([p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin"))], "nothing logged")
        self.assertEqual(request.refusal(out)[1].split(" — ")[0], "props prefix mismatch")

    def test_origin_is_the_bots_owner(self):
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-delete=ann")
        self.c.user("ann-old", bot=True, owner=self.ann)
        out = self.ask("bot-delete", {"username": "ann-old"}, origin="bob", body={"origin": "ann"})[1]
        self.assertIn("bot-delete is asked only by ann, not `bob`", out, "the origin is bob, whose bot asks")
        self.refused(out)
        self.assertEqual((self.journal()[-1]["result"], self.journal()[-1]["origin"]), ("refused", "bob"))
        sub = self.c.user("ann-ops-sub", bot=True, owner=self.req_bot)       # a bot that belongs to a bot
        stray = self.c.user("stray", bot=True)                                 # a bot that belongs to nobody
        for b in (sub, stray):
            self.c.members[self.home].add(b)
            self.assertIn("a request comes from a person's bot", self.ask("bot-delete", {"username": "ann-old"}, by=b)[1])
        self.refused("refused")
        p = self.c.post(self.pub, self.bob, "x")
        self.ask("posts-delete", {"post_ids": [p]}, body={"origin": "eve"})
        self.assertIn("Asks: `ann` · bot @ann-ops", self.confirm_post()["message"], "the server's origin, not the field")
        logged = self.c.posts[self.confirm_post()["props"][P("admin_confirm")]["post"]]
        self.assertEqual((logged["user_id"], logged["channel_id"], logged["props"][P("admin")]["origin"]),
                         (self.c.me, self.log, "ann"), "the edge wrote the request into the log channel itself")

    def test_old_command_names_the_new_one(self):
        p = self.c.post(self.pub, self.bob, "x")
        pid = self.c.post(self.log, self.req_bot, "r", props={P("admin"): {
            "action": "posts-delete", "target": {"post_ids": [p]}, "why": "w", "origin": "ann"}})
        n = len(self.c.calls)
        for who in (self.req_bot, self.ann):
            for args in ([pid], ["rollback", pid], ["claim", pid], []):
                self.assertIn("go through `/agent admin`", self.adm.command({"user_id": who}, args))
        self.assertEqual(self.c.calls[n:], [], "the post is not read, nothing is called")
        self.assertFalse([x for x in self.c.posts.values() if (x["props"] or {}).get(P("admin_confirm"))])
        self.assertIn(p, self.c.posts)

    def test_claim_only_by_the_asking_bot(self):
        self.ask("bot-create", {"team": "t", "username": "ann-new", "owner": "ann"})
        card = self.confirm_post()["id"]
        self.press()
        other = self.c.user("ann-docs", bot=True, owner=self.ann)
        out = self.agent(["claim", card], by=other)
        self.assertIn("only the bot that asked", out)
        self.assertEqual((self.journal()[-1]["result"], self.journal()[-1]["target"]), ("refused", card),
                         "the journal line names the request card, never the value")
        self.assertIn("```", self.agent(["claim", card]), "the token stays held for the asking bot")

    def test_audit_posts_are_not_deleted(self):
        p = self.c.post(self.log, self.ann, "audit")
        self.assertIn("the audit is not deleted", self.ask("posts-delete", {"post_ids": [p]})[1])

    def test_press_checks(self):
        p = self.c.post(self.pub, self.bob, "x")
        self.ask("posts-delete", {"post_ids": [p]})
        conf = self.confirm_post()
        ctx = next(a["integration"]["context"] for a in conf["props"]["attachments"][0]["actions"]
                   if a["integration"]["context"]["answer"] == "yes")
        self.assertIn("only a confirmer", self.adm.press({"user_id": self.bob, "post_id": conf["id"], "context": ctx})
                      ["ephemeral_text"])
        forged = dict(ctx)
        forged["sig"] = executor.hmac.new(self.env["EDGE_SECRET"].encode(), b"x", "sha256").hexdigest()
        self.assertIn("signature", self.adm.press({"user_id": self.ann, "post_id": conf["id"], "context": forged})
                      ["ephemeral_text"])
        other = self.c.post(self.log, self.c.me, "elsewhere")
        self.assertIn("not on its own confirmation post",
                      self.adm.press({"user_id": self.ann, "post_id": other, "context": ctx})["ephemeral_text"])
        self.c.post(self.pub, self.ann, "a reply after the dry run", root=p)   # the targets changed
        self.assertIn("fingerprint does not match", self.press()["ephemeral_text"])
        self.assertIn(p, self.c.posts)
        self.assertIn("already pressed", self.press()["ephemeral_text"])

    def test_old_press_and_no(self):
        p = self.c.post(self.pub, self.bob, "x")
        self.ask("posts-delete", {"post_ids": [p]})
        with mock.patch.object(executor.time, "time", return_value=executor.time.time() + 901):
            self.assertIn("15 minutes", self.press()["ephemeral_text"])
        self.ask("posts-delete", {"post_ids": [p]})
        self.assertIn("❌ declined", self.press(answer="no")["update"]["message"])
        self.assertIn(p, self.c.posts)

    def test_rollback_limits(self):
        p = self.c.post(self.pub, self.bob, "x")
        self.ask("posts-delete", {"post_ids": [p]})
        self.press()
        self.assertIn("irreversible", self.agent(["rollback", self.confirm_post()["id"]]))
        self.c.user("dan")
        self.ask("channel-member-add", {"team": "t", "channel": "town", "user": "dan"})
        self.press()
        res = self.c.posts[self.confirm_post()["id"]]
        res["props"][P("admin_result")]["at"] -= 25 * 3600 * 1000
        self.assertIn("within 24 h", self.agent(["rollback", res["id"]]))

    def test_secret_must_be_its_own(self):
        self.make_edge(EDGE_ADMIN_SECRET=self.env["EDGE_SECRET"])
        self.assertIn("equals another edge key", self.ask("posts-delete", {"post_ids": ["a" * 26]})[1])
        self.make_edge(EDGE_ADMIN_SECRET="")
        self.assertIn("no EDGE_ADMIN_SECRET", self.ask("posts-delete", {"post_ids": ["a" * 26]})[1])

    def test_api_paths(self):
        self.assertTrue(executor.path_ok("DELETE", f"/posts/{'a' * 26}?permanent=true", "posts-delete"))
        self.assertFalse(executor.path_ok("DELETE", f"/posts/{'a' * 26}?permanent=true", "sidebar-category"))
        self.assertFalse(executor.path_ok("DELETE", f"/channels/{'a' * 26}/members/{'b' * 26}?permanent=true",
                                          "channel-member-remove"))
        self.assertFalse(executor.path_ok("PUT", f"/users/{'a' * 26}/roles", "posts-delete"))
        self.assertFalse(executor.path_ok("DELETE", f"/posts/{'a' * 26}?permanent=false", "posts-delete"),
                         "permanent only as true")
        self.assertFalse(executor.path_ok("POST", "/bots", None), "writes outside an action")
        self.assertTrue(executor.path_ok("POST", "/posts", None), "the edge's own posts")
        for act in ("bot-create", "rollback:bot-create", "bot-rename"):
            self.assertTrue(executor.path_ok("PUT", f"/bots/{'a' * 26}", act), act)
        for act in ("rollback:bot-rename", "rollback:bot-prefix-rename"):
            self.assertFalse(executor.path_ok("PUT", f"/bots/{'a' * 26}", act), f"no rollback of a rename: {act}")
            self.assertFalse(executor.path_ok("GET", f"/bots/{'a' * 26}?include_deleted=true", act), act)
        self.assertFalse(executor.path_ok("POST", f"/bots/{'a' * 26}/enable", "rollback:bot-delete"), "no rollback of a retire")
        self.assertFalse(executor.path_ok("POST", f"/bots/{'a' * 26}/disable", "rollback:bot-enable"), "no rollback of an enable")
        self.assertTrue(executor.path_ok("POST", f"/bots/{'a' * 26}/disable", "rollback:bot-create"), "bot-create keeps its rollback")
        for act in ("bot-delete", "bot-enable", "channel-member-remove", "sidebar-category", "rollback:bot-delete",
                    "posts-delete", None):
            self.assertFalse(executor.path_ok("PUT", f"/bots/{'a' * 26}", act), f"a bot patch outside the bot actions: {act}")
        for act in ("bot-rename", "bot-prefix-rename"):
            self.assertTrue(executor.path_ok("GET", f"/bots/{'a' * 26}?include_deleted=true", act),
                            f"the owner of a holder is read by {act}")
        self.assertFalse(executor.path_ok("GET", f"/bots/{'a' * 26}?include_deleted=true", "posts-delete"))
        self.assertFalse(executor.path_ok("GET", "/bots?include_deleted=true", "bot-create"))
        self.assertTrue(executor.path_ok("GET", f"/bots/{'a' * 26}?include_deleted=true", "bot-rename"))
        for act in ("bot-prefix-rename",):
            self.assertTrue(executor.path_ok("GET", "/bots?include_deleted=true&page=0&per_page=200", act), act)
            self.assertTrue(executor.path_ok("PUT", f"/bots/{'a' * 26}", act), act)
        for act in ("bot-create", "bot-rename", "rollback:bot-rename", "bot-delete", "bot-enable", "rollback:bot-create",
                    "channel-member-add", "posts-delete", None):
            self.assertFalse(executor.path_ok("GET", "/bots?include_deleted=true&page=0", act),
                             f"include_deleted outside the batch: {act}")
        self.assertTrue(executor.path_ok("GET", "/bots?page=0&per_page=200", None), "the plain list stays open")
        self.assertFalse(executor.path_ok("POST", f"/bots/{'a' * 26}/enable", "bot-prefix-rename"), "never enabled")
        self.assertFalse(executor.path_ok("POST", f"/bots/{'a' * 26}/disable", "bot-prefix-rename"))
        self.assertTrue(executor.path_ok("POST", "/users", "user-invite"), "an invitation makes an account")
        self.assertFalse(executor.path_ok("PUT", f"/users/{'a' * 26}/password", "bot-create"), "no password path for another action")

    def test_origins_setting(self):
        o = executor.parse_origins("posts-delete=ann|steward;*=ann", "ann")
        self.assertEqual(o["bot-create"], ("ann",))
        o = executor.parse_origins("*=ann;posts-delete=ann|steward", "ann")
        self.assertEqual(o["posts-delete"], ("ann", "steward"))
        self.assertEqual(executor.parse_origins("", "")["posts-delete"], (), "no owner, no setting — nobody")


class Requester(ChatWorld, IsolatedTest):
    """The bridge's side (admin spec): the asking role's own bot writes the request into its direct message with the edge
    account and calls `/agent admin`; a real edge stands behind the fake server's `/commands/execute`."""

    def admin_world(self, role="deployer"):
        """The chat world of ``attested`` with the admin plugin's edge: a log channel, a public channel, ``ann`` presses."""
        from aimost import commands
        self.chat_world(role)
        self.log = self.chat.channel(self.team, "admin-log", "P", {self.ann, self.edge})
        self.town = self.chat.channel(self.team, "town", "O", {self.ann, self.cathy})
        self.start_edge(EDGE_ADMIN_SECRET=ADM, EDGE_ADMIN_CONFIRMERS=self.ann, EDGE_ADMIN_LOG_CHANNEL=self.log,
                        EDGE_ADMIN_STATE=str(self.tmp / "state" / "admin"), EDGE_OWNER="ann",
                        EDGE_ADMIN_ORIGINS="*=ann;bot-create=*")
        agent = commands.subcommands("agent")
        if "admin" not in agent:                    # the plugin's verb, as `AIMOST_PLUGINS=admin` registers it
            cmd = commands.Command("agent", "admin", "edge", "admin", who=("peer",), handler=executor.agent_handler,
                                   min_args=1)
            p = mock.patch.dict(commands._REG["agent"], {"admin": cmd})
            p.start()
            self.addCleanup(p.stop)
        os.environ["AIMOST_ROLE"] = role
        os.environ["AIMOST_NO_RESTART"] = "1"
        self.addCleanup(os.environ.pop, "AIMOST_NO_RESTART", None)
        self.calls = []                             # (who, method, path): who read and wrote what

    def _api(self, conn, method, path, body=None, token=None, timeout=None):
        with _WHO:
            made = {t["value"]: t["user_id"] for t in self.chat.tokens.values() if t.get("value")}
            if token in self.tok or token in made:
                self.chat.me = self.tok.get(token) or made[token]
            getattr(self, "calls", []).append((self.chat.me, method, path))
            return self.chat(method, path, body)

    def cards_in_log(self):
        return [p for p in self.chat.posts.values() if (p["props"] or {}).get(P("admin_confirm"))]

    def status_line(self):
        return [p for p in self.chat.posts.values() if (p["props"] or {}).get(P("admin_status"))][-1]

    def press_card(self, answer="yes", late=False):
        card = self.cards_in_log()[-1]
        acts = card["props"]["attachments"][0]["actions"]
        ctx = dict(next(a["integration"]["context"] for a in acts if a["integration"]["context"]["answer"] == answer))
        adm = executor.admin(self.edge_obj)
        if late:
            ctx["at"] -= executor.TTL_S + 60
            ctx["sig"] = adm.sig(ctx)
        with _WHO:
            r = adm.press({"user_id": self.ann, "post_id": card["id"], "context": ctx})
        if "update" in r:
            self.chat.posts[card["id"]].update(message=r["update"]["message"], props=r["update"]["props"])
        return r

    def test_form_and_send(self):
        self.admin_world()
        with self.assertRaises(request.RequestError):
            request.normalize({"action": "x"})
        spam = self.chat.post(self.town, self.cathy, "spam")
        req = request.normalize({"action": "posts-delete", "target": {"post_ids": [spam, spam]}, "why": " w ",
                                 "origin": "eve"})
        self.assertEqual(req, {"action": "posts-delete", "target": {"post_ids": [spam]}, "why": "w"},
                         "no origin travels: the edge takes it from the server")
        out, ids = request.send(self.conn(), req, ids=True)
        self.assertIn("dry run ready", out)
        (seen,) = self.commands_seen
        self.assertEqual(seen["command"], f"/agent admin {ids['request']}")
        self.assertEqual((seen["caller"], self.chat.members[seen["channel_id"]]), (self.bot, {self.bot, self.edge}),
                         "the role's own bot calls, in its direct message with the edge account")
        wrote = [(who, path) for who, m, path in self.calls if m == "POST" and path == "/posts"]
        self.assertEqual(wrote, [(self.bot, "/posts")], "one post of the role's bot: the request, nobody else's")
        self.assertNotIn(ids["request"], self.chat.posts, "the bot deleted its request once the edge answered")
        card = self.chat.posts[ids["card"]]
        self.assertEqual((card["user_id"], card["channel_id"]), (self.edge, self.log))
        self.assertIn("Asks: `ann` · bot @ann-deployer", card["message"], "the bot owner of the calling bot")
        line = self.chat.posts[ids["status"]]
        self.assertEqual((line["user_id"], line["channel_id"]), (self.edge, self.dm),
                         "the status line in the role's place: the bot's direct message with the owner")
        self.assertIn(spam, self.chat.posts, "nothing is executed on the owner's machine")

    def test_no_bot_names_bot_add(self):
        from aimost import cli_admin, cli_bot
        self.admin_world()
        os.environ["AIMOST_ROLE"] = "scout"          # a session whose role has no bot on the connection
        n = len(self.chat.writes)
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.assertEqual(cli_bot.main(["add", "janitor", "--desc", "cleans", "--wait", "--via", "t"]), 2)
        self.assertIn('`/bot add scout "<purpose>"`', err.getvalue(), "the way to the first bot, in the chat")
        spec = self.tmp / "r.json"
        spec.write_text(json.dumps({"action": "posts-delete", "target": {"post_ids": ["b" * 26]}, "why": "w"}))
        err = io.StringIO()
        with mock.patch("sys.stderr", err):
            self.assertEqual(cli_admin.main(["request", "--spec", str(spec), "--via", "t"]), 2)
        self.assertIn("/bot add", err.getvalue())
        self.assertEqual(self.chat.writes[n:], [], "nothing is posted")
        self.assertFalse((self.tmp / "config" / "bots" / "t" / "janitor").exists())

    def test_bot_request_rename(self):
        conn = {"TEAM": "t", "OWNER": "ann"}
        req = request.bot_request(conn, "ann-ext-ai", "ann", "", (), False, rename="ann-ai-delegate")
        self.assertEqual((req["action"], req["target"]),
                         ("bot-rename", {"username": "ann-ext-ai", "new_username": "ann-ai-delegate"}))
        self.assertNotIn("origin", req, "who asks is the server's to say")
        self.assertEqual(request.normalize(req)["target"], req["target"], "the requester's form is the executor's")
        self.assertEqual(request.bot_request(conn, "ann-x", "ann", "", (), False, delete=True)["action"], "bot-delete")

    def test_bot_rename_asks(self):
        """`aimost bot rename --apply` with no admin token posts the request and names `--local --apply`."""
        from aimost import cli_bot, connections, dispatch, services
        cfg = self.tmp / "config" / "connections"
        cfg.mkdir(parents=True)
        (cfg / "c.env").write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x\n")
        sent = []
        with mock.patch.object(request, "send", lambda conn, req, **kw: sent.append(req) or "admin: dry run ready, confirmation post x waits for a press."), \
                mock.patch.object(dispatch, "agents_list", lambda: []), mock.patch.object(services, "served", lambda: {}), \
                mock.patch.object(connections, "bot", lambda c, n: None), \
                mock.patch("sys.stdout") as out:
            self.assertEqual(cli_bot.main(["rename", "ext-ai", "ai-delegate", "--apply", "--via", "c"]), 0)
        self.assertEqual([(r["action"], r["target"]) for r in sent],
                         [("bot-rename", {"username": "ann-ext-ai", "new_username": "ann-ai-delegate"})])
        text = "".join(c.args[0] for c in out.write.call_args_list)
        self.assertIn("aimost bot rename ext-ai ai-delegate --local --apply", text)

    def test_bot_drop_prefix_asks(self):
        """`--drop-prefix --apply` with no admin token posts one `bot-rename` with `drop_prefix` and names the local half."""
        from aimost import cli_bot, connections, dispatch, services
        cfg = self.tmp / "config" / "connections"
        cfg.mkdir(parents=True)
        (cfg / "c.env").write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x\n")
        conn = {"TEAM": "t", "OWNER": "ann"}
        req = request.bot_request(conn, "ann-ai-most", "ann", "", (), False, rename="ai-most", drop_prefix=True)
        self.assertEqual(request.normalize(req)["target"], req["target"], "the requester's form is the executor's")
        sent = []
        with mock.patch.object(request, "send", lambda conn, req, **kw: sent.append(req) or "admin: dry run ready, confirmation post x waits for a press."), \
                mock.patch.object(dispatch, "agents_list", lambda: [{"name": "ai-most", "status": "busy"}]), \
                mock.patch.object(services, "served", lambda: {}), \
                mock.patch.object(connections, "bot", lambda c, n: None), \
                mock.patch("sys.stdout") as out:
            self.assertEqual(cli_bot.main(["rename", "ai-most", "--drop-prefix", "--apply", "--via", "c"]), 0)
        self.assertEqual([(r["action"], r["target"]) for r in sent],
                         [("bot-rename", {"username": "ann-ai-most", "new_username": "ai-most", "drop_prefix": True})])
        text = "".join(c.args[0] for c in out.write.call_args_list)
        self.assertIn("aimost bot rename ai-most --drop-prefix --local --apply", text)

    def test_bot_prefix_rename_asks(self):
        conn = {"TEAM": "t", "OWNER": "ann"}
        req = request.bot_request(conn, "", "ann", "", (), False, prefix_rename=("ep", "pn"))
        self.assertEqual((req["action"], req["target"]),
                         ("bot-prefix-rename", {"owner": "ann", "prefix": "ep", "new_prefix": "pn"}))
        self.assertEqual(request.normalize(req)["target"], req["target"], "the requester's form is the executor's")
        with self.assertRaises(request.RequestError):
            request.normalize(dict(req, target={"owner": "ann", "prefix": "ep", "new_prefix": "ep"}))
        with self.assertRaises(request.RequestError):
            request.normalize(dict(req, target={"owner": "ann", "prefix": "ep"}))
        from aimost import cli_bot, connections, dispatch, services
        cfg = self.tmp / "config" / "connections"
        cfg.mkdir(parents=True)
        (cfg / "c.env").write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x\n")
        sent = []
        with mock.patch.object(request, "send", lambda conn, req, **kw: sent.append(req) or "admin: dry run ready, confirmation post x waits for a press."), \
                mock.patch.object(dispatch, "agents_list", lambda: []), mock.patch.object(services, "served", lambda: {}), \
                mock.patch.object(connections, "bot", lambda c, n: None), \
                mock.patch("sys.stdout") as out:
            self.assertEqual(cli_bot.main(["rename", "--all", "ep", "pn", "--apply", "--via", "c"]), 0)
        self.assertEqual([(r["action"], r["target"]) for r in sent],
                         [("bot-prefix-rename", {"owner": "ann", "prefix": "ep", "new_prefix": "pn"})],
                         "one request for the whole batch")
        text = "".join(c.args[0] for c in out.write.call_args_list)
        self.assertIn("aimost bot rename --all ep pn --local --apply", text)

    def test_a_refusal_of_the_edge_is_an_exit_code_and_advises_no_local_step(self):
        """Without an admin token the CLI asks the edge; the edge's refusal is the exit code of the local rename and the
        `--local --apply` advice is not given (status spec: exit 9, 7, 10)."""
        from aimost import cli_bot, connections, dispatch, services
        cfg = self.tmp / "config" / "connections"
        cfg.mkdir(parents=True)
        (cfg / "c.env").write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x\n")
        rows = (("the name @ann-ai-delegate is taken", 9, ["rename", "ext-ai", "ai-delegate"]),
                ("the owner of @ann-ext-ai is not ann: not renaming someone else's bot", 7, ["rename", "ext-ai", "ai-delegate"]),
                ("the bot @ann-ext-ai is retired: enable it first", 10, ["rename", "ext-ai", "ai-delegate"]),
                ("the batch is refused as a whole — @pn-review is already held by a person", 9, ["rename", "--all", "ep", "pn"]),
                ("@ann owns no bot named `ep-…` — no bot to move", 10, ["rename", "--all", "ep", "pn"]),
                ("@ann is not ann: not moving someone else's bots", 7, ["rename", "--all", "ep", "pn"]))
        for why, code, argv in rows:
            line = f"admin: request {'p' * 26} by @x; edge: admin: refused — {why}"
            err = io.StringIO()
            with mock.patch.object(request, "send", lambda conn, req, **kw: line), \
                    mock.patch.object(dispatch, "agents_list", lambda: []), mock.patch.object(services, "served", lambda: {}), \
                    mock.patch.object(connections, "bot", lambda c, n: None), \
                    mock.patch("sys.stdout") as out, mock.patch("sys.stderr", err):
                self.assertEqual(cli_bot.main(argv + ["--apply", "--via", "c"]), code, why)
            said = "".join(c.args[0] for c in out.write.call_args_list) + err.getvalue()
            self.assertNotIn("--local", said, why)
            self.assertIn(why, said)

    def test_cli_dry_and_actions(self):
        r = self.aimost("admin", "actions")
        self.assertIn("bot-enable", r.stdout)
        spec = self.tmp / "r.json"
        spec.write_text(json.dumps({"action": "bot-enable", "target": {"username": "x", "owner": "eve"}, "why": "w",
                                    "origin": "ann"}))
        r = self.aimost("admin", "request", "--spec", str(spec), "--dry")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(json.loads(r.stdout)["target"], {"username": "x"}, "the owner is never taken from a request")
        spec.write_text(json.dumps({"action": "nope"}))
        self.assertEqual(self.aimost("admin", "request", "--spec", str(spec), "--dry").returncode, 2)

    def test_bot_add_without_an_admin_token_asks(self):
        cfg = self.tmp / "config" / "connections"
        cfg.mkdir(parents=True)
        (cfg / "c.env").write_text("URL=http://x\nTEAM=t\nOWNER=ann\n")
        from aimost import cli_bot
        sent = []
        with mock.patch.object(request, "send", lambda conn, req: sent.append(req) or "admin: request x"):
            self.assertEqual(cli_bot.main(["add", "dev", "--desc", "builds", "--via", "c"]), 0)
            self.assertEqual(cli_bot.main(["add", "dev", "--enable", "--via", "c"]), 0)
            self.assertEqual(cli_bot.main(["add", "dev", "--enable", "--owner", "bob", "--via", "c"]), 2)
            self.assertEqual(cli_bot.main(["rm", "dev", "--via", "c"]), 0)
        self.assertEqual([(r["action"], r["target"]["username"]) for r in sent], [("bot-create", "ann-dev"),
                                                                                  ("bot-enable", "ann-dev"),
                                                                                  ("bot-delete", "ann-dev")])
        self.assertEqual(sent[0]["target"]["owner"], "ann")
        os.environ["AIMOST_NO_RESTART"] = "1"
        self.addCleanup(os.environ.pop, "AIMOST_NO_RESTART", None)
        tok = self.tmp / "config" / "bots" / "c" / "dev"
        self.assertEqual(cli_bot.main(["add", "dev", "--admit", "--via", "c"]), 3, "no token yet")
        tok.parent.mkdir(parents=True)
        tok.write_text("t")
        if os.name != "nt":   # file modes are POSIX
            os.chmod(tok, 0o644)
            self.assertEqual(cli_bot.main(["add", "dev", "--admit", "--via", "c"]), 3, "readable by others")
            self.assertNotIn("SESSIONS", (cfg / "c.env").read_text(), "not admitted")
        self.assertEqual(cli_bot.main(["rm", "dev", "--forget", "--via", "c"]), 0)
        self.assertFalse(tok.exists(), "--forget takes the token file")
        self.assertEqual(cli_bot.main(["rm", "dev", "--forget", "--via", "c"]), 0, "safe twice")

    def wait_run(self, on_poll, timeout="60", role="janitor"):
        """``aimost bot add <role> --wait`` as the session's role's bot; ``on_poll`` runs instead of each sleep."""
        from aimost import cli_bot
        err, out = io.StringIO(), io.StringIO()
        with mock.patch.object(cli_bot.time, "sleep", lambda s: on_poll()), \
                mock.patch("sys.stderr", err), mock.patch("sys.stdout", out):
            rc = cli_bot.main(["add", role, "--desc", "cleans", "--via", "t", "--wait", "--timeout", timeout])
        return rc, out.getvalue() + err.getvalue()

    def test_wait_claims_and_self_configures(self):
        self.admin_world()
        pressed = []
        rc, said = self.wait_run(lambda: pressed or pressed.append(self.press_card()))
        self.assertEqual(rc, 0, said)
        bot = next(b for b in self.chat.bots.values() if b["username"] == "ann-janitor")
        tok = next(t for t in self.chat.tokens.values() if t["user_id"] == bot["user_id"])
        tokf = self.tmp / "config" / "bots" / "t" / "janitor"
        self.assertEqual(tokf.read_text(), tok["value"], "the token went straight into the file")
        self.assertMode(tokf.stat(), 0o600)
        self.assertNotIn(tok["value"], said, "the value is never printed")
        self.assertIn("janitor", (self.tmp / "config" / "connections" / "t.env").read_text(), "admitted into SESSIONS")
        claims = [c for c in self.commands_seen if "claim" in c["command"]]
        self.assertEqual([(c["caller"], c["command"]) for c in claims],
                         [(self.bot, f"/agent admin claim {self.cards_in_log()[-1]['id']}")], "claimed as the same bot")
        self.assertEqual(self.status_line()["props"][P("admin_status")]["result"], "done")
        card = self.cards_in_log()[-1]["id"]
        read = [(who, path) for who, m, path in self.calls if who == self.bot and m == "GET"
                and (path == f"/posts/{card}" or path.startswith(f"/channels/{self.log}"))]
        self.assertEqual(read, [], "--wait reads the status line, never the log channel")

    def test_wait_expired_writes_nothing(self):
        self.admin_world()
        tokf = self.tmp / "config" / "bots" / "t" / "janitor"
        rc, said = self.wait_run(lambda: self.press_card(answer="no"), role="janitor")
        self.assertEqual(rc, 1, "a decline is not an expiry: " + said)
        self.assertIn("declined", said)
        rc, said = self.wait_run(lambda: self.press_card(late=True), role="janitor")
        self.assertEqual(rc, 2, "the window on the server passed: " + said)
        self.assertEqual(self.status_line()["props"][P("admin_status")]["result"], "expired")
        clock = {"t": 0.0}
        from aimost import cli_bot
        with mock.patch.object(cli_bot.time, "monotonic", lambda: clock["t"]):
            rc, said = self.wait_run(lambda: clock.update(t=clock["t"] + 5), timeout="9", role="janitor")
        self.assertEqual(rc, 2, "our own deadline: " + said)
        self.assertEqual([c for c in self.commands_seen if "claim" in c["command"]], [], "nothing was claimed")
        self.assertFalse(tokf.exists(), "nothing half-written")
        self.assertNotIn("janitor", (self.tmp / "config" / "connections" / "t.env").read_text(), "not admitted")
        self.assertFalse([b for b in self.chat.bots.values() if b["username"] == "ann-janitor"], "nothing was made")


class Switch(IsolatedTest):
    def test_off_unless_listed(self):
        self.assertNotIn("/admin", self.aimost("commands", "list").stdout)
        r = self.aimost("commands", "list", env={"AIMOST_PLUGINS": "admin"})
        self.assertIn("/agent admin <request post id> | claim <request card id>", r.stdout)
        self.assertIn("admin requests go through /agent admin now", r.stdout, "the old command only names the new one")
        r = self.aimost("commands", "list", env={"AIMOST_PLUGINS": "admin", "AIMOST_ADMIN_COMMAND": "chat-admin"})
        self.assertIn("/chat-admin", r.stdout, "the command's name is a setting")

    def test_the_edge_routes_presses_to_the_plugin(self):
        from aimost import plugins
        saved = dict(edgemod.POST_ROUTES)
        self.addCleanup(lambda: (edgemod.POST_ROUTES.clear(), edgemod.POST_ROUTES.update(saved)))
        reg = plugins.Registrar(plugins.Plugin("admin", "built-in (optional)", True, optional=True))
        os.environ["AIMOST_PLUGINS"] = "admin"
        self.addCleanup(os.environ.pop, "AIMOST_PLUGINS", None)
        reg.edge_route(executor.BUTTON_PATH, lambda e, b: (200, {"ephemeral_text": "routed"}))
        reg.apply()
        e = edgemod.Edge(env={"EDGE_SECRET": "x"}, call=lambda *a: {}, log=lambda m: None)
        self.assertEqual(e.handle(executor.BUTTON_PATH, b"{}"), (200, {"ephemeral_text": "routed"}))


if __name__ == "__main__":
    unittest.main()


class TwoStep(World):
    """Mattermost 12.1 refuses POST /bots from a bot session (admin spec): the login is made as an account and
    converted; a half-made account rolls back; a press after the window says so in the thread."""

    def test_create_is_two_step(self):
        self.ask("bot-create", {"team": "t", "username": "ann-probe", "owner": "ann", "channels": ["town"],
                                "description": "probe"})
        self.assertIn("ann-probe@bots.chat.test", self.confirm_post()["message"])
        r = self.press()
        self.assertIn("done 1 of 1", r["update"]["message"])
        uid = next(u for u, v in self.c.users.items() if v["username"] == "ann-probe")
        self.assertTrue(self.c.users[uid]["is_bot"])
        b = self.c.bots[uid]
        self.assertEqual((b["owner_id"], b["display_name"], b["description"]), (self.ann, "ann-probe", "probe"))
        self.assertIn(uid, self.c.team_members[self.team])
        self.assertIn(uid, self.c.members[self.pub])
        paths = [(m_, p_) for m_, p_ in self.c.calls]
        self.assertNotIn(("POST", "/bots"), paths)
        self.assertIn(("POST", "/users"), paths)
        self.assertTrue(any(p_.endswith("/convert_to_bot") for _, p_ in paths))

    def test_half_made_account_rolls_back(self):
        self.c.fail_once = ["POST /users/[a-z0-9]{26}/convert_to_bot"]
        self.ask("bot-create", {"team": "t", "username": "ann-half", "owner": "ann"})
        r = self.press()
        self.assertIn("failure midway", r["update"]["message"])
        res = self.confirm_post()
        uid = json.loads((self.tmp / "state" / "undo" / res["props"][P("admin_result")]["backup"]).read_text())["user"]
        self.assertIn(uid, self.c.users)
        self.assertNotIn(uid, self.c.bots)
        self.agent(["rollback", res["id"]])
        self.assertIn("half-made account", self.confirm_post()["message"])
        self.press()
        self.assertNotIn(uid, self.c.users)
        self.assertEqual(self.journal()[-1]["result"], "done")

    def test_expired_press(self):
        self.ask("bot-create", {"team": "t", "username": "ann-late", "owner": "ann"})
        post = self.confirm_post()
        acts = post["props"]["attachments"][0]["actions"]
        ctx = dict(next(a["integration"]["context"] for a in acts if a["integration"]["context"]["answer"] == "yes"),
                   at=int(time.time()) - executor.TTL_S - 60)
        ctx["sig"] = self.adm.sig(ctx)
        r = self.press(ctx=ctx)
        self.assertIn("15 minutes passed", r["ephemeral_text"])
        fresh = self.c.posts[post["id"]]
        self.assertIn("deadline has passed", fresh["message"])
        self.assertNotIn("attachments", fresh["props"])
        self.assertIn((P("admin_confirm") in fresh["props"]), (True,))
        self.assertEqual(self.journal()[-1]["result"], "refused")
        line = self.status_line()
        self.assertEqual(line["props"][P("admin_status")]["result"], "expired")
        self.assertTrue(line["message"].startswith("🛠 bot-create — expired"), line["message"])

    def test_startup_check_proves_manage_system(self):
        self.c.config_forbidden = True
        self.assertIn("no rights to manage the system", executor.startup_check(self.e))
        edgemod.STARTUP_CHECKS.append(executor.startup_check)
        try:
            self.assertIn("no rights", self.e.check())
        finally:
            edgemod.STARTUP_CHECKS.remove(executor.startup_check)
        self.c.config_forbidden = False
        self.assertIsNone(executor.startup_check(self.e))
        self.assertIsNone(self.e.check())


class Claim(World):
    """A confirmed self-create holds the new bot's token for the requester once (admin spec): the claim names the request
    card and answers once, only to the bot that called `/agent admin` for it, only inside the hold time; the value stays
    out of posts and of the journal."""

    def hold_a_bot(self, username):
        self.ask("bot-create", {"team": "t", "username": username, "owner": "ann"})
        card = self.confirm_post()
        r = self.press()
        self.assertIn(f"token held for the requester, once: `/agent admin claim {card['id']}`", r["update"]["message"])
        bot = next(b for b in self.c.bots.values() if b["username"] == username)
        tok = next(t for t in self.c.tokens.values() if t["user_id"] == bot["user_id"])
        held = self.tmp / "state" / "held" / f"{card['props'][P('admin_confirm')]['post']}.json"
        return card["id"], held, tok

    def test_held_once_for_the_requester(self):
        card, f, tok = self.hold_a_bot("ann-held")
        self.assertTrue(tok["is_active"], "issued, not revoked")
        self.assertEqual(json.loads(f.read_text())["token"], tok["value"])
        self.assertMode(os.stat(f), 0o600, "the hold is a secret file")
        blob = "\n".join(p["message"] for p in self.c.posts.values()) + \
            "\n".join(json.dumps(j) for j in self.journal())
        self.assertNotIn(tok["value"], blob, "the value is in no post and no journal line")
        self.assertIn("held", [j["result"] for j in self.journal()])

    def test_claim_once_and_author(self):
        card, f, tok = self.hold_a_bot("ann-own")
        out = self.agent(["claim", card], by=self.ann)
        self.assertIn("refused", out, "a person typing the command is just another caller")
        self.assertTrue(f.exists())
        out = self.agent(["claim", card])
        self.assertIn(tok["value"], out, "the value answers to the requester's bot only")
        self.assertFalse(f.exists(), "gone before the answer")
        self.assertEqual(self.journal()[-1]["result"], "claimed")
        self.assertNotIn(tok["value"], json.dumps(self.journal()[-1]), "the journal names the bot, never the value")
        out = self.agent(["claim", card])
        self.assertIn("nothing is held", out, "once")

    def test_only_the_bot_that_asked(self):
        card, f, tok = self.hold_a_bot("ann-other")
        other = self.c.user("ann-docs", bot=True, owner=self.ann)      # the same bot owner, another bot
        out = self.agent(["claim", card], by=other)
        self.assertIn("only the bot that asked", out)
        self.assertTrue(tok["is_active"], "a refusal does not burn the hold")
        self.assertTrue(f.exists())
        out = self.agent(["claim", card])
        self.assertIn(tok["value"], out, "and the real requester can still claim")

    def test_late_claim_revokes(self):
        card, f, tok = self.hold_a_bot("ann-waited")
        d = json.loads(f.read_text())
        d["at"] = 1                                     # older than the hold time
        f.write_text(json.dumps(d))
        out = self.agent(["claim", card])
        self.assertIn("expired", out)
        self.assertFalse(tok["is_active"], "the held token is revoked once the hold time passed")
        self.assertFalse(f.exists())


class ButtonPath(unittest.TestCase):
    def test_old_path_by_setting(self):
        import subprocess, sys, os
        code = "from aimost_admin import executor; print(executor.BUTTON_PATH)"
        run = lambda v: subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                                       env=dict(os.environ, PYTHONPATH=helpers.SRC, EDGE_ADMIN_BUTTON_PATH=v))
        self.assertEqual(run("").stdout.strip(), "/admin-press")
        self.assertEqual(run("/admin").stdout.strip(), "/admin")
        self.assertNotEqual(run("/../x").returncode, 0)


class UserInvite(World):
    """``user-invite`` (admin spec): a person is created only by a request the edge formed itself from a slash command,
    approved by a confirmer who is not the asker; group 1 — the dry run, the press, the creation (the delivery of the
    one-time password is group 2: here it is only generated and kept out of every post, journal line and log)."""

    COMMON = "that address or login is already in use"

    def setUp(self):
        super().setUp()
        c = self.c
        self.carol = c.user("carol")
        self.dave = c.user("dave")
        self.c.members[self.pub] |= {self.carol}
        self.env.update(EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.carol}", EDGE_ADMIN_ORIGINS="user-invite=carol|dave|ann")
        self.make_edge()

    def target(self, **kw):
        t = {"team": "t", "login": "newbie", "email": "Newbie@Example.Test", "role": "member", "channels": ["town"]}
        t.update(kw)
        return t

    def invite(self, origin="carol", **kw):
        """The command's way: the edge forms the request itself. → the answer text (a refusal as text too)."""
        req = {"action": "user-invite", "origin": origin, "why": "/user invite: a colleague", "target": self.target(**kw)}
        try:
            return self.adm.command_request(req, origin)[1]
        except executor.Refused as e:
            return f"refused — {e}"

    def cards(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))]

    def made(self, login="newbie"):
        return next((u for u in self.c.users.values() if u["username"] == login), None)

    def created_password(self):
        return next(b["password"] for m, p, b in self.c.writes if (m, p) == ("POST", "/users"))

    def refusals(self):
        return [j for j in self.journal() if j.get("result") == "refused"]

    def test_only_the_edge_forms_it(self):
        # a role's bot posts the request itself and calls `/agent admin`
        out = self.ask("user-invite", self.target(), origin="carol")[1]
        self.assertIn("refused — a person is invited from `/user invite` in the chat", out)
        self.assertEqual(self.cards(), [], "no card, no buttons")
        self.assertEqual(len(self.refusals()), 1)
        # the same with the field a command sets: only the edge's own post counts
        out = self.ask("user-invite", self.target(), origin="carol", body={"via": "command"})[1]
        self.assertIn("a person is invited from `/user invite`", out)
        self.assertEqual(self.cards(), [])
        # a card the edge made, whose request post is then replaced by a session's: the press re-checks the author
        self.invite()
        post = next(p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin")) and p["user_id"] == self.c.me)
        post["user_id"] = self.req_bot
        r = self.press(user=self.ann)
        self.assertIn("refused", r["ephemeral_text"])
        self.assertIsNone(self.made(), "nobody was created")
        self.assertNotIn(("POST", "/users"), [(m, p) for m, p, _ in self.c.writes])
        # the edge's own post without the mark a command sets is not a request it formed either
        post["user_id"] = self.c.me
        post["props"][P("admin")].pop("via")
        r = self.press(user=self.ann, ctx=self.confirm_post()["props"]["attachments"][0]["actions"][0]["integration"]["context"])
        self.assertIn("refused", r["ephemeral_text"])
        self.assertIsNone(self.made())

    def test_the_asker_does_not_approve_themselves(self):
        self.invite("carol")
        r = self.press(user=self.carol)
        self.assertIn("refused", r["ephemeral_text"])
        self.assertIn("another confirmer", r["ephemeral_text"])
        self.assertIsNone(self.made(), "nothing is created by the asker's press")
        used = self.tmp / "state" / "used"
        self.assertFalse(used.exists() and list(used.iterdir()), "the card is not spent")
        r = self.press(user=self.ann)                      # another confirmer's press executes the same card
        self.assertIn("✅ done", r["update"]["message"])
        self.assertTrue(self.made())

    def test_the_edge_owner_may_approve_their_own(self):
        self.invite("ann")
        r = self.press(user=self.ann)
        self.assertIn("✅ done", r["update"]["message"], "the operator who is both must still work alone")

    def test_the_asker_may_decline_their_own(self):
        self.invite("carol")
        r = self.press(user=self.carol, answer="no")
        self.assertIn("declined", r["update"]["message"])
        self.assertIsNone(self.made())

    def test_member_end_to_end(self):
        out = self.invite("carol")
        self.assertIn("dry run ready", out)
        card = self.confirm_post()["message"]
        for frag in ("`carol`", "newbie", "newbie@example.test", "member", "~town", "one-time password",
                     "change it", "no rollback exists", "Can press"):
            self.assertIn(frag, card)
        self.assertNotIn("rollback — `/admin rollback", card)
        r = self.press(user=self.ann)
        self.assertIn("✅ done 2 of 2", r["update"]["message"])
        u = self.made()
        self.assertEqual((u["email"], u["is_bot"]), ("newbie@example.test", False), "lower-cased address, a person")
        self.assertIn(u["id"], self.c.team_members[self.team])
        self.assertIn(u["id"], self.c.members[self.pub])
        j = self.journal()
        self.assertEqual([x["result"] for x in j], ["ordered", "asked", "started", "held", "done"])
        self.assertEqual((j[0]["origin"], j[2]["confirmed_by"]), ("carol", "ann"))
        done = j[4]
        self.assertEqual((done["login"], done["role"], done["channels"], done["user_id"]),
                         ("newbie", "member", ["town"], u["id"]))
        # the password exists, signs in, goes to the presser only, and is in no post, journal line or log
        pw = self.created_password()
        self.assertTrue(self.c.sign_in("newbie", pw))
        every = json.dumps(list(self.c.posts.values())) + json.dumps(j) + "\n".join(self.lines)
        self.assertNotIn(pw, every)
        self.assertEqual([m for m, p, b in self.c.writes if p == "/users"], ["POST"])
        self.assertFalse(any(b and b.get("disable_welcome_email") is not True for m, p, b in self.c.writes if p == "/users"),
                         "no welcome mail")

    def test_guest_is_refused_clearly(self):
        out = self.invite(role="guest")
        self.assertIn("guest accounts need a licensed server edition and are not offered", out)
        self.assertIn("--role member", out)
        self.assertIn("`member`", self.invite(role="admin"))
        self.assertIn("member", self.invite(role=None))
        self.assertEqual(self.cards(), [])
        self.assertEqual([m for m, p, b in self.c.writes if p == "/users"], [])
        self.assertEqual(len(self.refusals()), 3, "each refusal is a journal line")

    def test_channels_are_public_and_few(self):
        out = self.invite(channels=["secret"])
        self.assertIn("ask a member of that channel", out)
        t2 = self.c.team("other")
        self.c.channel(t2, "elsewhere", "O", set())
        self.assertIn("no channel ~elsewhere", self.invite(channels=["elsewhere"]), "a channel of another team")
        self.assertIn("no channel ~nope", self.invite(channels=["nope"]))
        many = [f"c{i}" for i in range(11)]
        for n in many:
            self.c.channel(self.team, n, "O", set())
        self.assertIn("channels", self.invite(channels=many))
        self.assertEqual(self.cards(), [])
        self.assertIsNone(self.made())
        # none is fine: a member needs no channel
        self.assertIn("dry run ready", self.invite(channels=[]))
        r = self.press(user=self.ann)
        self.assertIn("✅ done 1 of 1", r["update"]["message"])

    def test_existing_person_is_refused_the_same_way(self):
        c = self.c
        c("POST", "/users", {"username": "bob2", "email": "bob2@example.test", "password": "pw-bob2-1234"})
        gone = c("POST", "/users", {"username": "old", "email": "old@example.test", "password": "pw-old-12345"})
        gone["delete_at"] = 5
        asked = [self.invite(email="BOB2@example.test"), self.invite(login="bob2"), self.invite(email="old@example.test"),
                 self.invite(login="old")]
        for out in asked:
            self.assertIn(self.COMMON, out)
        self.assertEqual(len({o.replace("admin: ", "") for o in asked}), 1, "one answer for every case")
        self.assertNotIn("bob2@", " ".join(asked))
        why = [j["why"] for j in self.refusals()]
        self.assertEqual(len(why), 4)
        self.assertIn("address in use", why[0])
        self.assertIn("login in use", why[1])
        self.assertEqual(self.cards(), [])
        self.assertFalse(any(m == "POST" and p == "/users" for m, p, b in self.c.writes if b and b.get("username") == "newbie"))

    def test_channels_are_deduplicated_before_they_are_counted(self):
        """Review of #109 (M10): ``len(channels) > 10`` was checked before the duplicates were dropped."""
        base = {"action": "user-invite", "origin": "carol", "why": "x"}
        ok = executor.validate(dict(base, target=self.target(channels=["town"] * 11 + ["lounge"])))
        self.assertEqual(ok[1]["channels"], ["lounge", "town"])
        names = [f"c{i}" for i in range(10)]
        self.assertEqual(executor.validate(dict(base, target=self.target(channels=names + names)))[1]["channels"], sorted(names))
        with self.assertRaises(executor.Refused):
            executor.validate(dict(base, target=self.target(channels=names + ["c10"])))
        with self.assertRaises(executor.Refused):
            executor.validate(dict(base, target=self.target(channels=[["town"], "town"])))      # not a list of names
        with self.assertRaises(executor.Refused):
            executor.validate(dict(base, target=self.target(channels=[1])))

    def test_a_later_operation_does_not_inherit_the_addresses(self):
        """Review of #109 (M10): the cached ``Admin`` kept ``addrs`` of the previous operation, and a later ``/admin
        <post id>`` masked that address in its lines."""
        self.invite()
        self.assertTrue(self.adm.addrs, "the invitation's address is masked while it is handled")
        self.agent(["help"])
        self.assertEqual((self.adm.addrs, self.adm.secrets), (set(), set()))
        self.adm.addrs.add("stale@example.test")
        pid, _ = self.ask("channel-member-add", {"team": "t", "channel": "town", "user": "bob"})
        self.assertEqual(self.adm.addrs, set())
        self.assertEqual(self.adm._cl("stale@example.test"), "stale@example.test")

    def test_a_failed_team_step_leaves_no_reach(self):
        self.invite()
        self.c.fail_once = [rf"POST /teams/{self.team}/members"]
        r = self.press(user=self.ann)
        msg = r["update"]["message"]
        u = self.made()
        self.assertIsNotNone(u, "the account exists for an operator to remove")
        self.assertIn("@newbie", msg)
        self.assertIn("failure midway", msg, "the result is an error")
        self.assertNotIn(u["id"], self.c.team_members.get(self.team, set()))
        self.assertNotIn(u["id"], self.c.members[self.pub])
        self.assertIsNone(self.c.sign_in("newbie", self.created_password()), "the password was replaced at once")
        self.assertIn(("PUT", f"/users/{u['id']}/password"), [(m, p) for m, p, _ in self.c.writes])
        self.assertEqual(self.journal()[-1]["result"], "error")

    def test_a_failed_channel_is_partial(self):
        for n in ("a1", "a2"):
            self.c.channel(self.team, n, "O", set())
        self.invite(channels=["a1", "a2"])
        a1 = next(k for k, v in self.c.channels.items() if v["name"] == "a1")
        self.c.fail_once = [rf"POST /channels/{a1}/members"]
        r = self.press(user=self.ann)
        self.assertIn("partial 2 of 3", r["update"]["message"])
        u = self.made()
        self.assertIn(u["id"], self.c.team_members[self.team])
        self.assertTrue(self.c.sign_in("newbie", self.created_password()), "the password stands: it is handed out as usual")
        self.assertEqual(self.journal()[-1]["result"], "partial")

    def test_any_person_origin_is_refused(self):
        self.make_edge(EDGE_ADMIN_ORIGINS="*=ann;user-invite=*")
        out = self.invite("bob")
        self.assertIn("does not accept the origin `*`", out)
        self.assertEqual(self.cards(), [])
        self.make_edge(EDGE_ADMIN_ORIGINS="user-invite=*|carol")
        self.assertIn("dry run ready", self.invite("carol"), "named too: allowed as for the bot actions")
        self.assertIn("does not accept the origin `*`", self.invite("bob"))

    def test_the_password_rule_must_be_readable(self):
        self.c.config_forbidden = True
        out = self.invite()
        self.assertIn("PasswordSettings", out)
        self.assertEqual(self.cards(), [])

    def test_calls_stay_on_the_invitation_paths(self):
        self.invite()
        self.press(user=self.ann)
        for m, p in self.c.calls:
            self.assertTrue(executor.path_ok(m, p, "user-invite") or executor.path_ok(m, p, None), f"{m} {p}")
        writes = {(m, p.split("/")[1] if p != "/users" else "users") for m, p, _ in self.c.writes}
        self.assertEqual(writes, {("POST", "posts"), ("POST", "users"), ("POST", "teams"), ("POST", "channels")},
                         "create, team, channels and the edge's own posts — nothing else")
        i = "a" * 26
        for m, p in (("PUT", f"/users/{i}"), ("DELETE", f"/users/{i}"), ("PUT", f"/users/{i}/roles"),
                     ("POST", f"/users/{i}/convert_to_bot"), ("PUT", f"/users/{i}/active"), ("PUT", f"/users/{i}/patch")):
            self.assertFalse(executor.path_ok(m, p, "user-invite"), f"{m} {p}")
        for act in ("user-invite", None):
            self.assertEqual(executor.path_ok("POST", "/users", act), act == "user-invite")
        for act in ("bot-create", "posts-delete", "channel-member-add", "bot-rename", None):
            self.assertFalse(executor.path_ok("GET", "/users/email/x@example.test", act), act)
            self.assertFalse(executor.path_ok("PUT", f"/users/{i}/password", act), act)
        self.assertTrue(executor.path_ok("GET", "/users/email/x%2Bt@example.test", "user-invite"))
        self.assertTrue(executor.path_ok("PUT", f"/users/{i}/password", "user-invite"))

    def test_a_password_is_set_only_for_its_own_account(self):
        old = self.c.user("oldtimer")
        self.adm.action = "user-invite"
        with self.assertRaises(executor.Refused):
            self.adm.api("PUT", f"/users/{old}/password", {"new_password": "x" * 20})
        self.assertEqual([w for w in self.c.writes if w[1].endswith("/password")], [], "refused before sending")
        self.invite()
        self.press(user=self.ann)
        uid = self.made()["id"]
        self.adm.action = "user-invite"
        self.adm.api("PUT", f"/users/{uid}/password", {"new_password": "y" * 20})
        self.assertEqual(self.c.passwords[uid], "y" * 20, "an account the edge made is its own")
        with self.assertRaises(executor.Refused):
            self.adm.api("PUT", f"/users/{old}/password", {"new_password": "x" * 20})

    def test_form(self):
        o = self.adm.origins()
        base = {"action": "user-invite", "origin": "carol", "why": "w"}
        for bad in (dict(login="All"), dict(login="system"), dict(login="a b"), dict(email="no-at"), dict(email="a@b@c"),
                    dict(email="a b@c.d"), dict(email="a@c.d\u200b"), dict(email="a" * 250 + "@c.d"), dict(channels="town"),
                    dict(channels=["Town!"]), dict(team="")):
            with self.assertRaises(executor.Refused, msg=str(bad)):
                executor.validate(dict(base, target=self.target(**bad)), o)
        a, t = executor.validate(dict(base, target=self.target(channels=["town", "town"])), o)
        self.assertEqual((a, t["email"], t["channels"], t["role"]), ("user-invite", "newbie@example.test", ["town"], "member"))
        with self.assertRaises(executor.Refused):
            executor.validate(dict(base, origin="bob", target=self.target()), o)     # not named for user-invite

    def test_the_help_names_the_action(self):
        self.assertIn("user-invite", executor.ACTIONS)
        self.assertIn("user-invite", executor.ACTIONS_HELP)
        self.assertIn("user-invite", executor.parse_origins("", "ann"))

    # ── groups 2 and 3: the one-time password, the masked address, the limits and the journal ───────────────────────
    def request_post(self):
        return next(p["id"] for p in self.c.posts.values()
                    if (p["props"] or {}).get(P("admin")) and p["user_id"] == self.c.me)

    def state_files(self):
        root = self.tmp / "state"
        return [f for f in root.rglob("*") if f.is_file()] if root.exists() else []

    def hold_file(self, pid=None):
        return self.tmp / "state" / "invite-held" / f"{pid or self.request_post()}.json"

    def invited(self, uid):
        return json.loads((self.tmp / "state" / "invited" / f"{uid}.json").read_text())

    def everywhere(self, secret_text):
        """Every place a value must not reach: posts, journal, log, copies, records (the hold is the one place that has it)."""
        out = [json.dumps(list(self.c.posts.values())), "\n".join(self.lines)]
        out += [f.read_text() for f in self.state_files() if "invite-held" not in f.parts]
        return [i for i, t in enumerate(out) if secret_text in t]

    def sweep(self, at=None, edge=None):
        return executor.sweep(edge or self.e, clock=(lambda: at) if at is not None else None)

    def pressed(self, who="carol"):
        """An invitation asked by ``who`` and approved by ann → (the press answer, the password, the user id)."""
        self.invite(who)
        r = self.press(user=self.ann)
        return r, self.created_password(), self.made()["id"]

    # ── group 2: the one-time password ────────────────────────────────────────────────────────────────────────────
    def test_the_password_generator(self):
        base = {"MinimumLength": 8, "Lowercase": False, "Uppercase": False, "Number": False, "Symbol": False}
        pw = executor.make_password(base)
        self.assertEqual(len(pw), 24)
        for rule, n in ((base, 24), (dict(base, MinimumLength=40), 40), (dict(base, MinimumLength=72), 72),
                        (dict(base, MinimumLength=500), 72), (dict(base, Lowercase=True, Uppercase=True, Number=True,
                                                                  Symbol=True, MinimumLength=20), 24)):
            for _ in range(20):
                pw = executor.make_password(rule)
                self.assertEqual(len(pw), n)
                self.assertTrue(set(pw) <= set(string.ascii_letters + string.digits + "-_"), "url-safe: it is typed by a person")
                self.assertTrue(any(ch.islower() for ch in pw) and any(ch.isupper() for ch in pw)
                                and any(ch.isdigit() for ch in pw) and any(ch in "-_" for ch in pw), "every class is in it")
        self.assertEqual(len({executor.make_password(base) for _ in range(50)}), 50, "random")

    def test_password_goes_to_the_approver_once(self):
        r, pw, uid = self.pressed()
        pid = self.request_post()
        # the press answer carries it as an ephemeral text, to the presser only; the post update does not
        self.assertIn(pw, r["ephemeral_text"])
        self.assertNotIn(pw, json.dumps(r["update"]))
        for frag in ("@newbie", "outside the chat", "change it at the first sign-in", f"/user invite claim {pid}"):
            self.assertIn(frag, r["ephemeral_text"])
        # held in the edge's state for one claim, 0600
        held = self.hold_file(pid)
        self.assertTrue(held.exists())
        self.assertMode(held.stat(), 0o600)
        out = self.adm.invite_claim(self.ann, pid)
        self.assertIn(pw, out, "the first claim answers once")
        self.assertFalse(held.exists(), "nothing is left after the claim")
        self.assertEqual([f for f in self.state_files() if "held" in str(f)], [])
        again = self.adm.invite_claim(self.ann, pid)
        self.assertNotIn(pw, again)
        self.assertIn("nothing is held", again, "the second claim is refused")
        res = [j["result"] for j in self.journal() if j.get("target") == pid]
        self.assertIn("claimed", res)
        self.assertEqual(res[-1], "refused")
        self.assertTrue(self.c.sign_in("newbie", pw), "the password is the account's own")

    def test_the_claim_is_a_single_use_move(self):
        _, pw, _ = self.pressed()
        pid = self.request_post()
        with mock.patch("os.replace", side_effect=OSError("busy")):
            out = self.adm.invite_claim(self.ann, pid)
        self.assertNotIn(pw, out, "nothing is read before the move succeeds")
        self.assertIn("nothing is held", out)
        self.assertTrue(self.hold_file(pid).exists(), "the hold is intact for the next try")
        self.assertIn(pw, self.adm.invite_claim(self.ann, pid))

    def test_password_is_in_no_post_journal_or_log(self):
        r, pw, uid = self.pressed()
        pid = self.request_post()
        shown = [self.adm.invite_claim(self.carol, pid), self.adm.invite_claim(self.bob, pid),
                 self.adm.invite_status("carol"), json.dumps(r["update"]), self.invite("carol")]
        self.adm.invite_claim(self.ann, pid)
        shown.append(self.adm.invite_claim(self.ann, pid))
        self.sweep(time.time() + 25 * 3600)                    # the burn: the replacing value is nobody's either
        newest = self.c.passwords[uid]
        for text in (pw, newest):
            self.assertEqual(self.everywhere(text), [], "a post, the log, the journal or a copy holds it")
            self.assertFalse(any(text in x for x in shown), "an answer holds it")
        # a server error that echoes what it was sent (a team step, a channel): the text carried is clean too
        self.make_edge()
        self.invite(login="second", email="second@example.test")
        self.c.fail_with = [(rf"POST /teams/{self.team}/members", 400, "api.x", "cannot add: no way")]
        r2 = self.press(user=self.ann)
        pw2 = next(b["password"] for m, p, b in self.c.writes if (m, p) == ("POST", "/users") and b["username"] == "second")
        self.assertEqual(self.everywhere(pw2), [])
        self.assertNotIn(pw2, json.dumps(r2))

    def test_a_server_error_that_echoes_the_password_is_scrubbed(self):
        self.invite()
        a = next(k for k, v in self.c.channels.items() if v["name"] == "town")
        pw_holder = {}
        real = self.c.__class__.__call__

        def spy(c, method, path, body=None):
            if (method, path) == ("POST", "/users"):
                pw_holder["pw"] = body["password"]
            if (method, path) == ("POST", f"/channels/{a}/members") and "pw" in pw_holder:
                c.fail_with = [(rf"POST /channels/{a}/members", 400, "api.echo", f"bad request {pw_holder['pw']} here")]
            return real(c, method, path, body)
        with mock.patch.object(self.c.__class__, "__call__", spy):
            r = self.press(user=self.ann)
        pw = pw_holder["pw"]
        self.assertIn("partial", r["update"]["message"])
        self.assertEqual(self.everywhere(pw), [], "the server's echo of the value is not carried")
        self.assertNotIn(pw, json.dumps(r["update"]))

    def test_claim_is_for_the_approver_only(self):
        _, pw, _ = self.pressed("carol")
        pid = self.request_post()
        for who, why in ((self.carol, "the asker"), (self.bob, "a stranger"), (self.dave, "another person")):
            out = self.adm.invite_claim(who, pid)
            self.assertNotIn(pw, out, why)
            self.assertIn("refused", out, why)
        self.assertTrue(self.hold_file(pid).exists(), "the hold is unchanged by a stranger")
        refusals = [j for j in self.journal() if j.get("result") == "refused" and j.get("target") == pid]
        self.assertEqual(len(refusals), 3, "a journal line each, naming the request")
        self.assertNotIn(pw, json.dumps(refusals))
        self.assertIn("nothing is held", self.adm.invite_claim(self.ann, "x" * 26), "an unknown request")
        self.assertIn("request post id is needed", self.adm.invite_claim(self.ann, "no"))
        self.assertIn(pw, self.adm.invite_claim(self.ann, pid), "the approver still gets it")

    def test_a_late_claim_is_refused_and_the_hold_goes(self):
        self.env["EDGE_INVITE_HOLD_S"] = "60"
        self.make_edge()
        _, pw, _ = self.pressed()
        pid = self.request_post()
        self.adm.clock = lambda: time.time() + 61
        out = self.adm.invite_claim(self.ann, pid)
        self.assertNotIn(pw, out)
        self.assertIn("expired", out)
        self.assertFalse(self.hold_file(pid).exists())
        self.assertEqual(self.journal()[-1]["result"], "refused")
        self.assertEqual(self.journal()[-1]["target"], pid)

    def test_a_hold_nobody_claims_is_removed_after_the_window(self):
        _, pw, _ = self.pressed()
        pid = self.request_post()
        self.sweep(time.time() + 100)
        self.assertTrue(self.hold_file(pid).exists(), "inside the window it stays")
        self.sweep(time.time() + 901)
        self.assertFalse(self.hold_file(pid).exists(), "a hold is not left after the window")
        self.assertNotIn(pw, self.adm.invite_claim(self.ann, pid))

    def test_unchanged_password_is_burned(self):
        _, pw, uid = self.pressed()
        t0 = time.time()
        out = self.sweep(t0 + 3600)
        self.assertEqual((out["burned"], out["changed"]), (0, 0))
        self.assertTrue(self.c.sign_in("newbie", pw), "inside the term it still works")
        out = self.sweep(t0 + 24 * 3600 + 5)
        self.assertEqual(out["burned"], 1)
        self.assertIsNone(self.c.sign_in("newbie", pw), "the old password stops working")
        self.assertIsNotNone(self.made(), "the account stays")
        j = self.journal()[-1]
        self.assertEqual((j["result"], j["login"], j["user_id"], j["target"]), ("burned", "newbie", uid, self.request_post()))
        line = [p["message"] for p in self.c.posts.values() if p["channel_id"] == self.log and "burned" in p["message"]]
        self.assertEqual(len(line), 1, "one line in the log channel")
        self.assertIn("@newbie", line[0])
        self.assertEqual(self.invited(uid)["status"], "burned")
        puts = [w for w in self.c.writes if w[0] == "PUT" and w[1].endswith("/password")]
        self.sweep(t0 + 48 * 3600)
        self.assertEqual([w for w in self.c.writes if w[0] == "PUT" and w[1].endswith("/password")], puts, "once")
        self.assertEqual([j["result"] for j in self.journal()].count("burned"), 1)
        self.assertNotEqual(self.c.passwords[uid], pw)

    def test_the_term_is_a_setting(self):
        self.env["EDGE_INVITE_TTL_H"] = "1"
        self.make_edge()
        _, pw, _ = self.pressed()
        self.assertEqual(self.sweep(time.time() + 1800)["burned"], 0)
        self.assertEqual(self.sweep(time.time() + 3700)["burned"], 1)

    def test_changed_password_is_recorded(self):
        _, pw, uid = self.pressed()
        tok = self.c.sign_in("newbie", pw)
        self.c.change_password(tok, pw, "my-own-new-pass-1")
        t0 = time.time()
        out = self.sweep(t0 + 60)
        self.assertEqual((out["changed"], out["burned"]), (1, 0))
        j = self.journal()[-1]
        self.assertEqual((j["result"], j["login"], j["user_id"]), ("changed", "newbie", uid))
        self.assertEqual(self.invited(uid)["status"], "changed")
        self.sweep(t0 + 48 * 3600)                              # past the term: a changed password is never burned
        self.assertTrue(self.c.sign_in("newbie", "my-own-new-pass-1"), "the person's own password stands")
        self.assertEqual([w for w in self.c.writes if w[0] == "PUT" and w[1].endswith("/password")], [])
        self.assertEqual([j["result"] for j in self.journal()].count("changed"), 1)

    def test_a_change_through_users_me_is_recorded(self):
        """Review of #109 (M6): a client that changes the password through ``PUT /users/me/password`` leaves ``me`` in
        the audit line instead of the id (probed on Mattermost 12.1.0); the watch recognises both forms."""
        _, pw, uid = self.pressed()
        tok = self.c.sign_in("newbie", pw)
        self.c.change_password(tok, pw, "my-own-new-pass-1", via="me")
        self.assertEqual([a["action"] for a in self.c.audits[uid]], ["/api/v4/users/me/password"] * 2)
        out = self.sweep(time.time() + 60)
        self.assertEqual((out["changed"], out["burned"]), (1, 0))
        self.assertEqual(self.journal()[-1]["result"], "changed")
        self.sweep(time.time() + 48 * 3600)
        self.assertTrue(self.c.sign_in("newbie", "my-own-new-pass-1"), "the person's own password stands")

    def test_a_line_about_another_account_is_not_a_change(self):
        _, pw, uid = self.pressed()
        for other in (f"/api/v4/users/{'b' * 26}/password", "/api/v4/users/me/passwords", "/api/v4/users/mex/password"):
            self.c.audits.setdefault(uid, []).append({"action": other, "extra_info": "completed", "user_id": uid,
                                                      "create_at": int(time.time() * 1000) + 1000})
        self.assertEqual(self.sweep(time.time() + 60)["changed"], 0)

    def test_a_change_between_the_read_and_the_burn_is_not_overwritten(self):
        """Review of #109 (M5): the person changed the password after the audit read of the pass and before the
        burn's ``PUT``, and the new password was overwritten. The record is read again right before the ``PUT``."""
        _, pw, uid = self.pressed()
        line = {"action": f"/api/v4/users/{uid}/password", "extra_info": "completed", "user_id": uid,
                "create_at": int(time.time() * 1000) + 5000}
        reads = []

        class Audits(dict):
            def get(self, key, default=None):
                reads.append(key)
                return [] if len(reads) == 1 else [line]            # the person changes it right after the first read
        self.c.audits = Audits()
        out = self.sweep(time.time() + 25 * 3600)
        self.assertEqual(len(reads), 2, "read again right before the PUT")
        self.assertEqual((out["burned"], out["changed"], out["errors"]), (0, 1, 0))
        self.assertEqual([w for w in self.c.writes if w[0] == "PUT" and w[1].endswith("/password")], [], "nothing overwritten")
        self.assertEqual(self.invited(uid)["status"], "changed")
        self.assertEqual([j["result"] for j in self.journal() if j["result"] in ("changed", "burned")], ["changed"])
        self.assertFalse([p for p in self.c.posts.values() if "burned" in p["message"]])

    def test_a_watch_that_keeps_failing_tells_the_owner_once(self):
        """Review of #109 (M7): a permanent 403 or 500 on the audit read was only an edge log line; after
        ``EDGE_INVITE_WATCH_FAILS`` (6) passes in a row the log channel gets one line naming the account."""
        _, pw, uid = self.pressed()
        late = time.time() + 25 * 3600
        self.c.fail_always = [(rf"GET /users/{uid}/audits", 403)]
        told = lambda: [p["message"] for p in self.c.posts.values() if "is not being watched" in p["message"]]  # noqa: E731
        for i in range(5):
            self.assertEqual(self.sweep(late)["errors"], 1)
            self.assertEqual(told(), [], f"pass {i + 1}")
        self.sweep(late)
        self.assertEqual(len(told()), 1, "the sixth pass tells")
        self.assertIn("@newbie", told()[0])
        self.assertIn("403", told()[0])
        self.assertIn("n***@example.test", told()[0], "the address, masked")
        self.assertNotIn("newbie@example.test", told()[0].lower())
        for _ in range(3):
            self.sweep(late)
        self.assertEqual(len(told()), 1, "once per account")
        self.assertEqual([w for w in self.c.writes if w[0] == "PUT" and w[1].endswith("/password")], [], "still not burned")
        self.assertTrue(self.c.sign_in("newbie", pw))
        self.assertEqual(self.invited(uid).get("fails"), 9)
        self.make_edge()                                            # the count is in the record: a restart keeps it
        self.assertEqual(self.sweep(late)["errors"], 1)
        self.assertEqual(self.invited(uid).get("fails"), 10)
        self.c.fail_always = []                                     # the chat answers again: burned, the count is reset
        self.assertEqual(self.sweep(late)["burned"], 1)

    def test_the_failure_count_is_for_consecutive_passes_and_the_threshold_is_a_setting(self):
        self.env["EDGE_INVITE_WATCH_FAILS"] = "2"
        self.make_edge()
        _, pw, uid = self.pressed()
        self.c.fail_always = [(rf"GET /users/{uid}/audits", 500)]
        self.sweep()
        self.c.fail_always = []
        self.sweep()                                                # a pass that works resets the count
        self.assertEqual(self.invited(uid).get("fails"), 0)
        self.c.fail_always = [(rf"GET /users/{uid}/audits", 500)]
        self.sweep()
        self.assertFalse([p for p in self.c.posts.values() if "is not being watched" in p["message"]])
        self.sweep()
        self.assertEqual(len([p for p in self.c.posts.values() if "is not being watched" in p["message"]]), 1)

    def test_a_change_on_a_later_page_of_the_audit_record_is_found(self):
        _, pw, uid = self.pressed()
        noise = [{"action": f"/api/v4/users/{uid}/other", "extra_info": "completed", "user_id": uid,
                  "create_at": int(time.time() * 1000) + 10} for _ in range(450)]
        line = {"action": f"/api/v4/users/{uid}/password", "extra_info": "completed", "user_id": uid,
                "create_at": int(time.time() * 1000) + 5000}
        self.c.audits[uid] = noise + [line]
        self.assertEqual(self.sweep(time.time() + 60)["changed"], 1)

    def test_a_failed_attempt_is_not_a_change(self):
        _, pw, uid = self.pressed()
        self.c.audits[uid] = [{"action": f"/api/v4/users/{uid}/password", "extra_info": "attempted", "user_id": uid,
                               "create_at": int(time.time() * 1000)}]
        out = self.sweep(time.time() + 25 * 3600)
        self.assertEqual((out["changed"], out["burned"]), (0, 1), "an attempt alone leaves the password temporary")

    def test_a_change_before_the_account_is_not_a_change(self):
        _, pw, uid = self.pressed()
        self.c.audits[uid] = [{"action": f"/api/v4/users/{uid}/password", "extra_info": "completed", "user_id": uid,
                               "create_at": self.c.users[uid]["create_at"] - 1}]
        self.assertEqual(self.sweep(time.time() + 25 * 3600)["burned"], 1)

    def test_a_server_error_never_burns_and_never_crashes(self):
        _, pw, uid = self.pressed()
        late = time.time() + 25 * 3600
        self.c.fail_once = [rf"GET /users/{uid}/audits"]
        out = self.sweep(late)                                       # the read fails: nothing is known, nothing is burned
        self.assertEqual((out["burned"], out["changed"], out["errors"]), (0, 0, 1))
        self.assertTrue(self.c.sign_in("newbie", pw))
        self.assertTrue(any("sweep" in x and "HTTPError" in x for x in self.lines), self.lines)
        self.c.fail_once = [rf"PUT /users/{uid}/password"]
        out = self.sweep(late)                                       # the replacement fails: tried again next time
        self.assertEqual((out["burned"], out["errors"]), (0, 1))
        self.assertTrue(self.c.sign_in("newbie", pw))
        self.assertEqual(self.sweep(late)["burned"], 1)
        self.assertIsNone(self.c.sign_in("newbie", pw))

    def test_the_loop_survives_an_error(self):
        calls = []

        def sweep(edge, clock=None):
            calls.append(1)
            raise OSError("disk")
        with mock.patch.object(executor, "sweep", sweep):
            executor.sweep_loop(self.e, sleep=lambda s: None, rounds=3)
        self.assertEqual(len(calls), 3)
        self.assertTrue(any("sweep" in x and "OSError" in x for x in self.lines))

    def test_the_sweep_is_registered_as_a_worker(self):
        import aimost_admin
        reg = mock.MagicMock()
        aimost_admin.register(reg)
        reg.edge_worker.assert_called_once_with(executor.sweep_loop)

    def test_a_sweep_that_is_switched_off_still_removes_a_held_password(self):
        """Review of #109 (M3): ``EDGE_INVITE_SWEEP_S=0`` was suggested as "never", and then the plain password stayed
        on disk past its window unless somebody claimed it; the watch is never off and a start of the edge passes once."""
        self.env["EDGE_INVITE_SWEEP_S"] = "0"
        self.env["EDGE_INVITE_HOLD_S"] = "0.001"
        self.make_edge()
        self.invite()
        self.press(user=self.ann)
        self.assertTrue(self.hold_file().exists())
        time.sleep(0.05)
        slept = []
        executor.sweep_loop(self.e, sleep=slept.append, rounds=2)
        self.assertFalse(self.hold_file().exists(), "the hold is removed by the first pass of the loop")
        self.assertEqual(slept, [600.0, 600.0], "0 is the default, not 'never'")
        self.assertTrue(any("EDGE_INVITE_SWEEP_S" in x and "600" in x for x in self.lines), "and the edge log says so")

    def test_the_sweep_interval_is_validated(self):
        """Review of #109 (M4): ``inf`` or ``nan`` ended the thread silently; a value outside 1..86400 seconds is the
        default with a log line, and a failing pass or sleep does not end the loop."""
        for raw, want, logged in (("", 600.0, False), ("30", 30.0, False), ("1", 1.0, False), ("86400", 86400.0, False),
                                  ("0", 600.0, True), ("-5", 600.0, True), ("0.5", 600.0, True), ("86401", 600.0, True),
                                  ("inf", 600.0, True), ("-inf", 600.0, True), ("nan", 600.0, True), ("soon", 600.0, True)):
            self.env["EDGE_INVITE_SWEEP_S"] = raw
            self.make_edge()
            before = len(self.lines)
            slept = []
            executor.sweep_loop(self.e, sleep=slept.append, rounds=1)
            self.assertEqual(slept, [want], raw)
            self.assertEqual(any("EDGE_INVITE_SWEEP_S" in x for x in self.lines[before:]), logged, raw)
        self.env["EDGE_INVITE_SWEEP_S"] = "inf"
        self.make_edge()
        try:
            executor.sweep_loop(self.e, sleep=lambda s: None, rounds=1)
        except Exception as e:                                  # pragma: no cover - the review's probe
            self.fail(f"the worker thread dies: {type(e).__name__}: {e}")

    def test_a_failing_sleep_does_not_end_the_loop(self):
        calls = []

        def sleep(s):
            calls.append(s)
            raise OverflowError("too large")
        with mock.patch.object(executor.time, "sleep") as real:
            executor.sweep_loop(self.e, sleep=sleep, rounds=2)
        self.assertEqual(len(calls), 2, "both rounds ran")
        self.assertEqual(real.call_count, 2, "a pause is still taken, no busy loop")
        self.assertTrue(any("sleep: OverflowError" in x for x in self.lines))

    def test_only_an_account_the_edge_made_is_burned(self):
        old = self.c.user("oldtimer")
        self.c.passwords[old] = "old-timer-pass-1"
        _, pw, uid = self.pressed()
        self.sweep(time.time() + 25 * 3600)
        self.assertEqual(self.c.passwords[old], "old-timer-pass-1", "an account the edge did not make is not touched")
        self.assertEqual([w[1] for w in self.c.writes if w[0] == "PUT" and w[1].endswith("/password")], [f"/users/{uid}/password"])
        # a record that names an account whose file is not its own id is not followed
        d = self.tmp / "state" / "invited"
        (d / (old + ".json")).write_text(json.dumps({"user_id": uid, "login": "newbie", "at": 1}))
        out = self.sweep(time.time() + 25 * 3600)
        self.assertEqual((self.c.passwords[old], out["errors"], out["burned"]), ("old-timer-pass-1", 0, 0))

    def test_a_failed_team_step_is_not_burned_again(self):
        self.invite()
        self.c.fail_once = [rf"POST /teams/{self.team}/members"]
        self.press(user=self.ann)
        uid = self.made()["id"]
        puts = [w for w in self.c.writes if w[1].endswith("/password")]
        self.assertEqual(len(puts), 1)
        self.assertEqual(self.sweep(time.time() + 25 * 3600)["burned"], 0, "already replaced, nobody has it")
        self.assertEqual([w for w in self.c.writes if w[1].endswith("/password")], puts)
        self.assertFalse(self.hold_file().exists(), "nothing is handed out")
        self.assertEqual(self.invited(uid)["status"], "replaced")

    def test_audit_reads_are_for_recorded_accounts_only(self):
        old = self.c.user("oldtimer")
        i = "a" * 26
        self.assertTrue(executor.path_ok("GET", f"/users/{i}/audits?page=0&per_page=200", "user-invite"))
        for act in (None, "bot-create", "posts-delete", "channel-member-add"):
            self.assertFalse(executor.path_ok("GET", f"/users/{i}/audits", act), act)
        self.assertFalse(executor.path_ok("GET", f"/users/{i}/audits?x=1", "user-invite"))
        self.adm.action = "user-invite"
        with self.assertRaises(executor.Refused):
            self.adm.api("GET", f"/users/{old}/audits?page=0&per_page=200")
        self.assertNotIn(("GET", f"/users/{old}/audits?page=0&per_page=200"), self.c.calls, "refused before sending")
        _, pw, uid = self.pressed()
        self.adm.action = "user-invite"
        self.adm.api("GET", f"/users/{uid}/audits?page=0&per_page=200")
        for m in ("POST", "PUT", "DELETE"):
            self.assertFalse(executor.path_ok(m, f"/users/{i}/audits", "user-invite"), m)

    def test_a_settled_account_takes_no_more_passwords(self):
        _, pw, uid = self.pressed()
        self.sweep(time.time() + 25 * 3600)
        self.adm.action = "user-invite"
        with self.assertRaises(executor.Refused):
            self.adm.api("PUT", f"/users/{uid}/password", {"new_password": "z" * 20})

    # ── group 3: the address, the limits, the journal ─────────────────────────────────────────────────────────────
    def test_the_mask_and_the_digest(self):
        self.assertEqual(executor.mask_address("Bob@Example.Org"), "b***@example.org")
        self.assertEqual(executor.mask_address("x@y.zz"), "x***@y.zz")
        self.assertEqual(executor.address_digest("Bob@Example.Org"), hashlib.sha256(b"bob@example.org").hexdigest()[:12])
        self.assertEqual(len(executor.address_digest("a@b.cc")), 12)
        self.assertNotIn("bob", executor.mask_address("bob@example.org").split("@")[0][1:])

    def test_address_is_masked_in_journal_log_and_errors(self):
        full = ("newbie@example.test", "Newbie@Example.Test")
        masked = executor.mask_address("newbie@example.test")
        digest = executor.address_digest("newbie@example.test")
        # the account creation fails and the server's words carry the address
        self.c.fail_with = [("POST /users", 400, "app.user.save.x", "cannot save Newbie@Example.Test: nope")]
        self.invite("carol")
        card = self.confirm_post()["message"]
        r = self.press(user=self.ann)
        shown = [(self.tmp / "state" / "journal.jsonl").read_text(), "\n".join(self.lines), r.get("ephemeral_text", ""),
                 r["update"]["message"].replace(card, "")]
        shown += [p["message"] for p in self.c.posts.values() if p["message"].startswith("admin: user-invite")]
        for text in shown:
            for a in full:
                self.assertNotIn(a, text)
                self.assertNotIn(a.lower(), text.lower())
        self.assertIn(masked, shown[0])
        self.assertIn(digest, shown[0])
        self.assertTrue(any(masked in t for t in shown[1:]), "the carried error shows the masked form")
        # a failing channel step with the address in the words
        self.make_edge()
        self.c.fail_with = []
        self.invite("carol", login="other", email="Other@Example.Test")
        ch = next(k for k, v in self.c.channels.items() if v["name"] == "town")
        self.c.fail_with = [(rf"POST /channels/{ch}/members", 400, "api.y", "no way for Other@Example.Test")]
        card = self.confirm_post()["message"]
        r = self.press(user=self.ann)
        for text in ((self.tmp / "state" / "journal.jsonl").read_text(), "\n".join(self.lines),
                     r["update"]["message"].replace(card, ""), json.dumps(r.get("ephemeral_text"))):
            self.assertNotIn("other@example.test", text.lower())
        # the lines of the journal carry the masked address and the digest; the answer to the asker too
        j = self.journal()
        self.assertEqual({x["address"] for x in j if x.get("result") == "ordered"}, {masked, executor.mask_address("other@example.test")})
        done = [x for x in j if x.get("result") in ("done", "partial")]
        self.assertTrue(all(x.get("address") and len(x.get("digest", "")) == 12 for x in done), done)
        self.assertNotIn("example.test", "".join(str(self.invite("carol", email="x@y.zz"))))
        # the in-use refusal and the validation texts do not carry it either
        c = self.c
        c("POST", "/users", {"username": "bob2", "email": "bob2@example.test", "password": "pw-bob2-1234"})
        out = self.invite(email="bob2@example.test", login="fresh")
        self.assertNotIn("bob2@example.test", out)
        self.assertNotIn("bob2@example.test", (self.tmp / "state" / "journal.jsonl").read_text())
        self.assertEqual(self.refusals()[-1]["address"], executor.mask_address("bob2@example.test"))
        # the copy before: the address is masked there too
        for f in (self.tmp / "state" / "backup").iterdir():
            self.assertNotIn("example.test@", f.read_text())
            self.assertNotRegex(f.read_text(), r"[a-z0-9]+@example\.test")

    def test_a_journal_line_of_the_action_is_masked_at_the_write(self):
        self.adm.addrs.add("newbie@example.test")
        self.adm.journal(action="user-invite", result="refused", why="the chat said: no Newbie@Example.Test here")
        self.adm.journal(action="user-invite", result="refused", why="a stray other@example.org in a text")
        text = (self.tmp / "state" / "journal.jsonl").read_text()
        self.assertNotIn("ewbie@", text)
        self.assertNotIn("other@", text, "an address nobody told the edge about is masked too")
        self.assertIn(executor.address_digest("newbie@example.test"), text)

    def test_the_open_card_limit_is_counted_from_the_journal(self):
        for i in range(3):
            self.assertIn("dry run ready", self.invite("carol", login=f"n{i}", email=f"n{i}@example.test"))
        posts = len(self.c.posts)
        out = self.invite("carol", login="n3", email="n3@example.test")
        self.assertIn("3 open", out)
        self.assertEqual(len(self.cards()), 3, "no fourth card")
        self.assertEqual(len(self.c.posts), posts, "no request post either")
        last = self.refusals()[-1]
        self.assertIn("EDGE_INVITE_OPEN_MAX", last["why"])
        self.assertEqual(last["origin"], "carol")
        self.make_edge()                                              # a restart does not reset it
        self.assertIn("3 open", self.invite("carol", login="n3", email="n3@example.test"))
        self.assertIn("dry run ready", self.invite("dave", login="d1", email="d1@example.test"), "another asker has their own")
        # pressing one (or declining) frees a place
        self.press(post=self.cards()[0], user=self.ann)
        self.assertIn("dry run ready", self.invite("carol", login="n3", email="n3@example.test"))
        self.assertIn("3 open", self.invite("carol", login="n4", email="n4@example.test"))
        self.press(post=self.cards()[1], user=self.ann, answer="no")
        self.assertIn("dry run ready", self.invite("carol", login="n4", email="n4@example.test"))
        # an expired card frees a place
        self.assertIn("3 open", self.invite("carol", login="n5", email="n5@example.test"))
        self.adm.clock = lambda: time.time() + 16 * 60
        self.assertIn("dry run ready", self.invite("carol", login="n5", email="n5@example.test"))

    def test_the_open_limit_is_a_setting(self):
        self.env["EDGE_INVITE_OPEN_MAX"] = "1"
        self.make_edge()
        self.assertIn("dry run ready", self.invite("carol", login="n0", email="n0@example.test"))
        self.assertIn("1 open", self.invite("carol", login="n1", email="n1@example.test"))

    def test_limits_are_counted_from_the_journal(self):
        self.env["EDGE_INVITE_DAILY_MAX"] = "2"
        self.make_edge()
        for i in range(2):
            self.invite("carol", login=f"p{i}", email=f"p{i}@example.test")
            self.press(post=self.cards()[-1], user=self.ann)
        self.assertEqual(len([u for u in self.c.users.values() if u["username"].startswith("p")]), 2)
        n = len(self.cards())
        out = self.invite("dave", login="p2", email="p2@example.test")
        self.assertIn("2 accounts", out)
        self.assertEqual(len(self.cards()), n, "no card for a refused request")
        self.assertIn("EDGE_INVITE_DAILY_MAX", self.refusals()[-1]["why"])
        self.make_edge()                                              # a restart does not reset it
        self.assertIn("2 accounts", self.invite("dave", login="p2", email="p2@example.test"))
        self.adm.clock = lambda: time.time() + 25 * 3600              # a day later
        self.assertIn("dry run ready", self.invite("dave", login="p2", email="p2@example.test"))

    def test_the_daily_limit_holds_at_the_press_too(self):
        self.env["EDGE_INVITE_DAILY_MAX"] = "1"
        self.make_edge()
        self.invite("carol", login="q0", email="q0@example.test")
        self.invite("dave", login="q1", email="q1@example.test")
        first, second = self.cards()
        self.press(post=first, user=self.ann)
        r = self.press(post=second, user=self.ann)
        self.assertIn("EDGE_INVITE_DAILY_MAX", r["ephemeral_text"])
        self.assertIsNone(self.made("q1"))
        used = self.tmp / "state" / "used"
        self.assertEqual(len(list(used.iterdir())), 1, "the refused press spent nothing")
        self.adm.clock = lambda: time.time() + 25 * 3600
        self.assertIn("done", self.press(post=second, user=self.ann)["update"]["message"])

    def test_a_taken_plus_address_is_refused(self):
        """Review of #109 (M9): the address goes into the path with ``+`` as ``%2B``; the check was run against a fake
        that did not decode it, so a taken plus-address was checked nowhere."""
        self.c.users[self.c.user("plusser")]["email"] = "bob+tag@corp.test"
        out = self.invite("carol", login="fresh", email="Bob+Tag@Corp.Test")
        self.assertIn(self.COMMON, out)
        self.assertIn("address in use", self.refusals()[-1]["why"])
        self.assertEqual(self.cards(), [])
        self.assertIn("/users/email/bob%2Btag@corp.test", [p for m, p in self.c.calls if p.startswith("/users/email/")])

    def test_every_refusal_is_a_journal_line(self):
        self.env["EDGE_INVITE_OPEN_MAX"] = "0"
        self.make_edge()
        self.invite("carol")
        self.assertEqual(len(self.refusals()), 1)
        self.assertEqual(self.refusals()[0]["action"], "user-invite")
        self.assertEqual(self.cards(), [])

    def log_requests(self):
        return [p for p in self.c.posts.values() if p["channel_id"] == self.log and (p["props"] or {}).get(P("admin"))]

    def taken(self, n):
        """``n`` accounts whose addresses are ``x<i>@corp.test``: what an asker would probe."""
        for i in range(n):
            self.c.users[self.c.user(f"exists{i}")]["email"] = f"x{i}@corp.test"

    def test_a_refusal_of_the_dry_run_leaves_no_request_post_and_no_address(self):
        """Review of #109 (S1): the dry run's refusals ("already in use") posted a request with the full address into
        the log channel and counted nowhere — an asker could probe without limit and leave every address there."""
        self.taken(2)
        for i in range(2):
            self.assertIn(self.COMMON, self.invite("carol", login=f"fresh{i}", email=f"x{i}@corp.test"))
        self.assertEqual(self.log_requests(), [], "no request post for a refusal")
        self.assertNotIn("@corp.test", json.dumps(list(self.c.posts.values())), "the address is in no post")
        self.assertEqual(self.cards(), [])
        self.assertEqual([j["result"] for j in self.journal()], ["refused", "refused"], "the journal has the refusals only")
        j = self.refusals()[0]
        self.assertEqual((j["origin"], j["stage"], j["address"]), ("carol", "dry-run", "x***@corp.test"))
        self.assertIn("address in use", j["why"], "the journal keeps the precise reason")
        self.assertNotIn("x0@corp.test", json.dumps(self.journal()))
        self.assertIn("refused", self.adm.invite_status("carol"), "the asker sees them in status")

    def test_refusals_are_limited_per_asker(self):
        """Review of #109 (S1): a listed asker probes addresses by the refusals; each asker has
        ``EDGE_INVITE_REFUSED_MAX`` (10) of them in 24 hours, and past it the answer is the same for a taken and a free
        address, so nothing is learned from it."""
        self.env["EDGE_INVITE_REFUSED_MAX"] = "3"
        self.make_edge()
        self.taken(5)
        answers = [self.invite("carol", login=f"fresh{i}", email=f"x{i}@corp.test") for i in range(5)]
        free = self.invite("carol", login="fresh9", email="nobody@corp.test")
        self.assertTrue(all(self.COMMON in a for a in answers[:3]), answers)
        for a in answers[3:] + [free]:
            self.assertIn("too many invitation requests today", a)
            self.assertNotIn("in use", a)
            self.assertEqual(a, free, "a taken and a free address are answered alike")
        self.assertEqual(self.log_requests(), [], "no request post, no card")
        self.assertEqual(len(self.refusals()), 6, "every refusal is a line")
        self.assertIn("EDGE_INVITE_REFUSED_MAX", self.refusals()[-1]["why"])
        for i in list(range(5)) + ["nobody"]:
            self.assertNotIn(f"x{i}@corp.test" if i != "nobody" else "nobody@corp.test", json.dumps(self.journal()))
        n = len(self.refusals())
        self.make_edge()                                                # a restart does not reset it
        self.assertIn("too many", self.invite("carol", login="fresh9", email="nobody@corp.test"))
        self.assertEqual(len(self.refusals()), n + 1)
        self.assertIn("dry run ready", self.invite("dave", login="d1", email="d1@example.test"), "another asker has their own")
        self.adm.clock = lambda: time.time() + 25 * 3600                # a day later
        self.assertIn("dry run ready", self.invite("carol", login="fresh9", email="nobody@corp.test"))

    def test_only_refusals_that_tell_something_count(self):
        """A typo (a bad address, a guest role) reveals nothing about the server and does not use up the day."""
        self.env["EDGE_INVITE_REFUSED_MAX"] = "1"
        self.make_edge()
        for _ in range(3):
            self.assertIn("one address", self.invite("carol", email="no-at-sign"))
            self.assertIn("guest", self.invite("carol", role="guest"))
        self.assertIn("dry run ready", self.invite("carol"))

    def test_the_refusal_limit_defaults_to_ten(self):
        self.taken(11)
        outs = [self.invite("carol", login=f"fresh{i}", email=f"x{i}@corp.test") for i in range(11)]
        self.assertEqual([("in use" in o) for o in outs], [True] * 10 + [False])
        self.assertIn("too many", outs[-1])

    def test_status_lists_only_the_askers_own(self):
        self.invite("carol", login="c1", email="c1@example.test")
        self.press(post=self.cards()[-1], user=self.ann)
        self.invite("carol", role="guest")
        self.invite("dave", login="d1", email="d1@example.test")
        self.invite("carol", email="c1@example.test", login="again")
        out = self.adm.invite_status("carol")
        rows = [x for x in out.splitlines() if x.startswith("- ")]
        self.assertEqual(len(rows), 3, out)
        self.assertTrue(any("created" in x and "`c***@example.test`" in x for x in rows), rows)
        self.assertTrue(any("refused" in x and "guest accounts" in x for x in rows), rows)
        self.assertTrue(any("refused" in x and self.COMMON in x for x in rows), "the asker sees the common text")
        self.assertNotIn("address in use", out)
        self.assertNotIn("d1", out)
        self.assertNotIn("dave", out)
        self.assertNotIn("c1@example.test", out)
        d = self.adm.invite_status("dave")
        self.assertIn("recorded", d)
        self.assertNotIn("c1", d)
        self.assertIn("Nothing recorded", self.adm.invite_status("bob"))
        # the later states: the password changed, burned
        tok = self.c.sign_in("c1", self.created_password())
        self.c.change_password(tok, self.created_password(), "c1-own-new-pass")
        self.sweep(time.time() + 60)
        self.assertIn("password changed", self.adm.invite_status("carol"))
        self.invite("carol", login="c2", email="c2@example.test")
        self.press(post=self.cards()[-1], user=self.ann)
        self.sweep(time.time() + 26 * 3600)
        self.assertIn("password burned", self.adm.invite_status("carol"))
        self.assertIn("recorded", self.adm.invite_status("dave"))


class FakeChatFacts(unittest.TestCase):
    """The fake server answers about an account the edge makes the way the real one did (user-invite design, probe of
    04.12; the same facts are asserted over the real server by `UserInvite.test_probe`)."""

    def setUp(self):
        self.c = Chat()

    def make(self, name="bob", email="Bob@Example.Test", password="pw-bob-1234"):
        return self.c("POST", "/users", {"username": name, "email": email, "password": password})

    def refusal(self, call, *a, **k):
        try:
            call(*a, **k)
        except Exception as e:
            return e.code, json.loads(e.read())["id"]
        self.fail("the server accepted it")

    def test_an_address_in_the_path_is_decoded(self):
        """Review of #109 (M9): the fake did not decode ``%2B``, so a taken plus-address was never found."""
        self.make(name="plus", email="Bob+Tag@Example.Test")
        for path in ("/users/email/bob%2Btag@example.test", "/users/email/BOB%2BTAG@EXAMPLE.TEST",
                     "/users/email/bob%2Btag%40example.test"):
            self.assertEqual(self.c("GET", path)["username"], "plus", path)
        self.assertEqual(self.refusal(self.c, "GET", "/users/email/bob%2Bother@example.test"),
                         (404, "app.user.missing_account.const"))

    def test_audits_are_paged(self):
        """Review of #109 (M9): the fake ignored ``page`` and ``per_page``; the real record is paged."""
        uid = self.make()["id"]
        self.c.audits[uid] = [{"action": f"/a/{i}", "extra_info": "completed", "create_at": i} for i in range(450)]
        pages = [self.c("GET", f"/users/{uid}/audits?page={n}&per_page=200") for n in range(4)]
        self.assertEqual([len(x) for x in pages], [200, 200, 50, 0])
        self.assertEqual([x["action"] for x in pages[2]][:1], ["/a/400"])
        self.assertEqual(len(self.c("GET", f"/users/{uid}/audits?per_page=10")), 10)
        self.assertEqual(len(self.c("GET", f"/users/{uid}/audits")), 60, "the server's default page")

    def test_an_account_signs_in_with_its_password(self):
        u = self.make()
        self.assertEqual(u["email"], "bob@example.test", "the address is stored lower-cased")
        self.assertTrue(self.c.sign_in("bob", "pw-bob-1234"))
        self.assertTrue(self.c.sign_in("bob@example.test", "pw-bob-1234"), "the address is a login too")
        self.assertIsNone(self.c.sign_in("bob", "pw-bob-12345"))

    def test_a_taken_address_or_login(self):
        self.make()
        self.assertEqual(self.refusal(self.make, name="bob2", email="BOB@example.test"),
                         (400, "app.user.save.email_exists.app_error"))
        self.assertEqual(self.refusal(self.make, name="BOB", email="x@example.test"),
                         (400, "app.user.save.username_exists.app_error"))
        self.assertEqual(self.refusal(self.make), (400, "app.user.save.username_exists.app_error"), "the login first")
        self.assertEqual(self.refusal(self.make, name="n", email="nomail"), (400, "model.user.is_valid.email.app_error"))
        self.assertEqual(self.c("GET", "/users/email/BOB@example.test")["username"], "bob")
        self.assertEqual(self.refusal(self.c, "GET", "/users/email/no@example.test"),
                         (404, "app.user.missing_account.const"))
        self.assertEqual(self.refusal(self.c, "GET", "/users/username/nobody"),
                         (404, "app.user.get_by_username.app_error"))

    def test_the_password_rule(self):
        for n, code in ((7, "model.user.is_valid.pwd_min_length.app_error"), (73, "model.user.is_valid.pwd_max_length.app_error")):
            self.assertEqual(self.refusal(self.make, password="a" * n), (400, code))
        self.make(password="a" * 72)
        rule = self.c("GET", "/config")["PasswordSettings"]
        self.assertEqual((rule["MinimumLength"], rule["Symbol"]), (8, False))

    def test_a_change_and_a_replacement_end_sessions(self):
        uid = self.make()["id"]
        a, b = self.c.sign_in("bob", "pw-bob-1234"), self.c.sign_in("bob", "pw-bob-1234")
        self.c.change_password(a, "pw-bob-1234", "pw-bob-new-1")
        self.assertTrue(self.c.alive(a))
        self.assertFalse(self.c.alive(b), "the person's change ends the other sessions")
        self.assertIsNone(self.c.sign_in("bob", "pw-bob-1234"))
        self.assertEqual([x["extra_info"] for x in self.c("GET", f"/users/{uid}/audits")], ["completed", "attempted"])
        self.assertNotIn("last_password_update", self.c("GET", f"/users/{uid}"), "hidden from an admin")
        self.c("PUT", f"/users/{uid}/password", {"new_password": "random-nobody-knows"})
        self.assertFalse(self.c.alive(a), "the replacement ends all of them")
        self.assertIsNone(self.c.sign_in("bob", "pw-bob-new-1"))
        self.assertEqual(len(self.c("GET", f"/users/{uid}/audits")), 2, "the edge's own set is not the person's line")


# ── tool-posts-hygiene: the audit is the log channel and the journal ─────────────────────────────────────────────────
class EdgeResidue(World):
    """Posts of the edge outside the log channel, as the edge writes them (admin spec)."""

    MIN = 60_000

    def setUp(self):
        super().setUp()
        self.now = time.time()
        self.adm.clock = lambda: self.now

    def ms(self, ago_min=0.0):
        return int((self.now - ago_min * 60) * 1000)

    def edge_post(self, channel, props, ago_min=0.0, edited_min=None, root=""):
        pid = self.c.post(channel, self.c.me, "edge", root=root, props=props, at=self.ms(ago_min))
        if edited_min is not None:
            self.c.posts[pid]["edit_at"] = self.ms(edited_min)
        return pid

    def confirm_card(self, channel, answered=None, closed=False, root=""):
        props = {P("card"): {"kind": "confirm", "requester": self.req_bot, "id": "0badc0de"},
                 P("confirm_request"): "0badc0de", "attachments": [{"actions": [{"id": "yes"}]}]}
        if answered is not None:
            props[P("confirm")] = {"answer": "yes", "by": "ann", "id": "0badc0de"}
        if closed:
            props[P("closed")] = {"outcome": "expired"}
        last = answered if answered is not None else (30 if closed else None)
        return self.edge_post(channel, props, ago_min=60, edited_min=last, root=root)

    def question_card(self, channel, answered_min=None, parts=1, given=None):
        props = {P("card"): {"kind": "ask", "requester": self.req_bot, "q": "ask-1"}, P("question"): "ask-1",
                 P("ask"): {"parts": [{"q": f"q{n}"} for n in range(parts)]}}
        n = parts if given is None else given
        if n:
            props[P("answers")] = {str(k): {"option": "a", "by": "ann"} for k in range(1, n + 1)}
        return self.edge_post(channel, props, ago_min=180, edited_min=answered_min)

    def press_record(self, card):
        return self.edge_post(self.c.posts[card]["channel_id"], {P("press"): {"post": card, "kind": "confirm"}},
                              root=self.c.posts[card]["root_id"] or card)

    def status(self, channel, result="done", until_min=-5.0, ago_min=60):
        return self.edge_post(channel, {P("admin_status"): {"card": "c" * 26, "result": result,
                                                            "until": self.ms(until_min)}}, ago_min=ago_min,
                              edited_min=None if result == "waiting" else ago_min - 1)

    def planned(self, ids):
        out = self.ask("posts-delete", {"post_ids": ids})[1]
        self.assertIn("dry run ready", out)
        return out

    def refused_with(self, ids, *words):
        out = self.ask("posts-delete", {"post_ids": ids})[1]
        self.assertIn("refused", out)
        for w in words:
            self.assertIn(w, out)
        self.assertNotIn("dry run ready", out)
        return out


class EdgePosts(EdgeResidue):
    def test_finished_edge_posts_are_deleted(self):
        line = self.status(self.pub)
        q = self.question_card(self.pub, answered_min=120)
        q_rec = self.press_record(q)
        answered = self.confirm_card(self.pub, answered=20)
        a_rec = self.press_record(answered)
        closed = self.confirm_card(self.pub, closed=True)
        self.planned([line, q, answered, closed])
        self.assertIn("Delete permanently 6 post(s)", self.confirm_post()["message"], "the press records come along")
        r = self.press()
        self.assertIn("✅ done 6 of 6", r["update"]["message"])
        self.assertFalse({line, q, q_rec, answered, a_rec, closed} & set(self.c.posts))
        self.assertEqual(self.journal()[-1]["result"], "done", "the journal still holds the outcome")
        self.assertIn(P("admin_result"), self.c.posts[self.confirm_post()["id"]]["props"], "and the request card")

    def test_a_live_card_is_refused(self):
        live = self.confirm_card(self.pub)
        self.refused_with([live], f"post {live} is a confirmation card that still waits for a press")
        root = self.c.post(self.pub, self.bob, "please confirm")
        inner = self.confirm_card(self.pub, root=root)
        self.refused_with([root], f"post {inner} is a confirmation card that still waits for a press")
        q = self.question_card(self.pub, parts=2, given=1)
        self.refused_with([q], f"post {q} is a question card that still waits for an answer")
        rec = self.press_record(live)
        self.refused_with([rec], f"post {rec} is a press record of card {live}")
        self.assertFalse([p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))])

    def test_a_fresh_answer_is_kept(self):
        card = self.confirm_card(self.pub, answered=5)
        self.refused_with([card], "a confirmation card a session may still check", "15 min")
        q = self.question_card(self.pub, answered_min=5)
        self.refused_with([q], "a question card a session may still read")
        for pid in (card, q):                            # the same request after EDGE_CARD_KEEP_MIN
            self.c.posts[pid]["edit_at"] -= 15 * self.MIN
        self.planned([card, q])

    def test_a_waiting_status_line_is_kept(self):
        line = self.status(self.pub, result="waiting", until_min=-10)
        self.refused_with([line], f"post {line} is a status line a session may still read")
        self.c.posts[line]["props"][P("admin_status")]["until"] = self.ms(1)     # the window has passed
        self.planned([line])
        for result in ("declined", "error", "expired", "partial"):
            self.planned([self.status(self.pub, result=result, until_min=-30)])

    def test_an_unknown_edge_post_is_refused(self):
        for props in ({}, {P("admin_result"): {"result": "done"}}, {P("card"): {"kind": "later", "requester": self.req_bot}}):
            pid = self.edge_post(self.pub, props, ago_min=600)
            self.refused_with([pid], f"post {pid} is a post of the edge this release does not know to be finished")

    def test_the_log_channel_stays_refused(self):
        for who in (self.ann, self.bob, self.c.me):
            pid = self.c.post(self.log, who, "audit")
            self.refused_with([pid], f"post {pid} is in the admin log: the audit is not deleted")
        line = self.edge_post(self.log, {P("admin_status"): {"card": "c" * 26, "result": "done"}}, ago_min=600)
        self.refused_with([line], "in the admin log")

    def test_the_kept_directory_is_refused(self):
        self.make_edge(EDGE_AGENTS_CHANNEL=self.pub)
        self.adm.clock = lambda: self.now
        kept = self.edge_post(self.pub, {P("agents"): True}, ago_min=600)
        self.refused_with([kept], f"post {kept} is the agent directory the edge keeps")
        self.planned([self.edge_post(self.priv, {P("agents"): True}, ago_min=600)])

    def test_keep_min_never_under_15(self):
        self.make_edge(EDGE_CARD_KEEP_MIN="5")
        self.adm.clock = lambda: self.now
        card = self.confirm_card(self.pub, answered=10)
        self.refused_with([card], "kept 15 min")
        self.make_edge(EDGE_CARD_KEEP_MIN="30")
        self.adm.clock = lambda: self.now
        self.refused_with([self.confirm_card(self.pub, answered=20)], "kept 30 min")
        self.make_edge(EDGE_CARD_KEEP_MIN="soon")
        self.adm.clock = lambda: self.now
        self.planned([self.confirm_card(self.pub, answered=16)])
        self.assertTrue(any("EDGE_CARD_KEEP_MIN" in x and "15 is used" in x for x in self.lines), self.lines)

    def test_the_press_checks_again(self):
        """The check runs again at the press: a card that came alive meanwhile is refused there."""
        line = self.status(self.pub)
        self.planned([line])
        self.c.posts[line]["props"][P("admin_status")].update(result="waiting", until=self.ms(-10))
        r = self.press()
        self.assertIn("still read", r["ephemeral_text"])
        self.assertIn(line, self.c.posts)


class RequestResidue(EdgeResidue):
    def setUp(self):
        super().setUp()
        self.env.update(EDGE_ADMIN_ORIGINS="posts-delete=ann|bob|carol")
        self.make_edge()
        self.adm.clock = lambda: self.now
        self.c.user("carol")
        self.bob_ops = self.c.user("bob-ops", bot=True, owner=self.bob)
        self.bob_dm = self.edge_dm(self.bob_ops)

    def request_post(self, ago_s, kind="card"):
        props = ({P("card_request"): {"kind": "confirm", "id": "0badc0de"}} if kind == "card" else
                 {P("admin"): {"action": "bot-create", "target": {}, "why": "x"}})
        return self.c.post(self.bob_dm, self.bob_ops, "request", props=props, at=int((self.now - ago_s) * 1000))

    def test_a_finished_request_post_is_deleted(self):
        old = self.request_post(3600)
        out = self.ask("posts-delete", {"post_ids": [old]}, origin="bob")[1]
        self.assertIn("dry run ready", out)
        r = self.press()
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertNotIn(old, self.c.posts)
        served = self.request_post(20)
        from aimost import edgecards
        edgecards.serve_once(self.e, served)
        admin_req = self.request_post(120, kind="admin")
        out = self.ask("posts-delete", {"post_ids": [served, admin_req]}, origin="ann")[1]
        self.assertIn("dry run ready", out, "the edge owner asks too; a served request goes at once")

    def test_a_fresh_request_is_kept(self):
        fresh = self.request_post(20)
        out = self.ask("posts-delete", {"post_ids": [fresh]}, origin="bob")[1]
        self.assertIn(f"post {fresh} is a request the edge may still serve", out)

    def test_someone_elses_bot(self):
        old = self.request_post(3600)
        out = self.ask("posts-delete", {"post_ids": [old]}, origin="carol")[1]
        self.assertEqual(out, f"{executor.REFUSED_AS}no post {old}", "the words a post nobody may read gets")

    def test_other_dm_posts_stay_refused(self):
        ordinary = self.c.post(self.bob_dm, self.bob_ops, "hello", at=self.ms(60))
        edge_there = self.edge_post(self.bob_dm, {P("card_request"): {"kind": "confirm"}}, ago_min=60)
        person = self.c.post(self.dm, self.bob, "x", props={P("card_request"): {"kind": "confirm"}}, at=self.ms(60))
        bob_edge = self.edge_dm(self.bob)
        persons_own = self.c.post(bob_edge, self.bob, "x", props={P("admin"): {"action": "x"}}, at=self.ms(60))
        for pid in (ordinary, edge_there, person, persons_own):
            out = self.ask("posts-delete", {"post_ids": [pid]}, origin="bob")[1]
            self.assertIn(f"post {pid} is in a DM or a group message: not allowed", out)


class StatusExpiry(World):
    H = 3600

    def setUp(self):
        super().setUp()
        self.p = self.c.post(self.pub, self.bob, "spam")

    def line_for(self, press="yes"):
        self.ask("posts-delete", {"post_ids": [self.c.post(self.pub, self.bob, "spam")]})
        line = self.status_line()["id"]
        card = self.confirm_post()
        if press:
            self.press(answer=press)
        return line, card

    def records(self):
        d = self.tmp / "state" / "status"
        return sorted(os.listdir(d)) if d.exists() else []

    def sweep(self, at):
        return executor.sweep(self.e, clock=lambda: at)

    def test_a_line_goes_a_day_after_its_outcome(self):
        line, card = self.line_for()
        rec = json.loads((self.tmp / "state" / "status" / self.records()[0]).read_text())
        self.assertIsInstance(rec["ended"], int)
        self.assertIsInstance(rec["until"], int)
        ended = rec["ended"] / 1000
        self.assertEqual(self.sweep(ended + 23 * self.H)["status_expired"], 0)
        self.assertIn(line, self.c.posts)
        out = self.sweep(ended + 24 * self.H + 300)
        self.assertEqual(out["status_expired"], 1)
        self.assertNotIn(line, self.c.posts)
        self.assertEqual(self.records(), [])
        self.assertIn(("DELETE", f"/posts/{line}"), self.c.calls, "an ordinary delete, not permanent")
        self.assertIn("✅ done 1 of 1", self.c.posts[card["id"]]["message"], "the request card still says done")
        self.assertEqual([j["result"] for j in self.journal()], ["asked", "started", "done"], "the journal gets no line")

    def test_an_unpressed_line_counts_from_its_window(self):
        line, _ = self.line_for(press=None)
        until = self.c.posts[line]["props"][P("admin_status")]["until"] / 1000
        self.sweep(until + 23 * self.H)
        self.assertIn(line, self.c.posts)
        self.sweep(until + 25 * self.H)
        self.assertNotIn(line, self.c.posts)

    def test_a_failed_delete_is_tried_again(self):
        a, _ = self.line_for()
        b, _ = self.line_for()
        self.c.fail_always = [(r"DELETE /posts/.*", 500)]
        later = time.time() + 25 * self.H
        self.sweep(later)
        self.assertIn(a, self.c.posts)
        self.assertEqual(len(self.records()), 2)
        said = [x for x in self.lines if "status lines" in x]
        self.assertEqual(len(said), 1, self.lines)
        self.assertIn("2 not deleted", said[0])
        self.assertIn("500", said[0])
        self.c.fail_always = []
        self.assertEqual(self.sweep(later)["status_expired"], 2)
        self.assertFalse({a, b} & set(self.c.posts))

    def test_only_its_own_lines(self):
        d = self.tmp / "state" / "status"
        d.mkdir(parents=True)
        bobs = self.c.post(self.pub, self.bob, "bob's", props={P("admin_status"): {"card": "c" * 26, "result": "done"}})
        bare = self.c.post(self.pub, self.c.me, "the edge's, no status")
        other = self.c.post(self.pub, self.c.me, "another card's",
                            props={P("admin_status"): {"card": "d" * 26, "result": "done"}})
        for n, pid in enumerate((bobs, bare, other)):
            (d / f"{str(n) * 26}.json").write_text(json.dumps({"post": pid, "card": "c" * 26, "ended": 1}))
        self.sweep(time.time())
        self.assertTrue({bobs, bare, other} <= set(self.c.posts), "nothing deleted")
        self.assertEqual(self.records(), [], "the records are dropped")
        self.assertFalse([w for w in self.c.writes if w[0] == "DELETE"])

    def test_an_older_record_reads_the_post(self):
        d = self.tmp / "state" / "status"
        d.mkdir(parents=True)
        now = time.time()
        old = self.c.post(self.pub, self.c.me, "done", props={P("admin_status"): {"card": "c" * 26, "result": "done"}})
        self.c.posts[old]["edit_at"] = int((now - 25 * self.H) * 1000)
        recent = self.c.post(self.pub, self.c.me, "done", props={P("admin_status"): {"card": "c" * 26, "result": "done"}})
        self.c.posts[recent]["edit_at"] = int((now - self.H) * 1000)
        for n, pid in enumerate((old, recent)):
            (d / f"{str(n) * 26}.json").write_text(json.dumps({"post": pid, "card": "c" * 26, "action": "posts-delete"}))
        self.sweep(now)
        self.assertNotIn(old, self.c.posts)
        self.assertIn(recent, self.c.posts)
        rec = json.loads((d / f"{'1' * 26}.json").read_text())
        self.assertEqual(rec["ended"], int((now - self.H) * 1000), "read once: the outcome is kept in the record")

    def test_zero_keeps_the_lines(self):
        line, _ = self.line_for()
        self.make_edge(EDGE_STATUS_TTL_H="0")
        self.sweep(time.time() + 1000 * self.H)
        self.assertIn(line, self.c.posts)
        self.assertEqual(len(self.records()), 1)

    def test_a_bad_value_takes_the_default(self):
        line, _ = self.line_for()
        self.make_edge(EDGE_STATUS_TTL_H="-1")
        self.sweep(time.time() + 23 * self.H)
        self.assertIn(line, self.c.posts)
        self.assertTrue(any("EDGE_STATUS_TTL_H" in x and "24 is used" in x for x in self.lines), self.lines)
        self.sweep(time.time() + 25 * self.H)
        self.assertNotIn(line, self.c.posts)

    def test_the_paths(self):
        pid = "a" * 26
        self.assertTrue(executor.path_ok("DELETE", f"/posts/{pid}", "status-expire"))
        self.assertFalse(executor.path_ok("DELETE", f"/posts/{pid}?permanent=true", "status-expire"), "never permanent")
        self.assertFalse(executor.path_ok("DELETE", f"/posts/{pid}", None), "not outside the pass")
