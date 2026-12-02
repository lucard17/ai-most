"""The optional ``admin`` plugin (admin spec; Oracle: upstream chat-edge-admin.test.sh): the closed action list, the dry
run and the confirmation post, the press by a confirmer on its own post, the fingerprint, copies before deleting,
rollbacks (24 h, once, never into a private channel), failures midway, the request side and ``aimost bot add`` without an
admin token."""

from __future__ import annotations

import json
import os
import time
import unittest
from unittest import mock

import helpers
from helpers import IsolatedTest
from fakechat import Chat

from aimost import edge as edgemod
from aimost.names import P
from aimost_admin import executor, request

ADM, SEC, TOK = "a" * 40, "s" * 40, "cmdtok"


class World(IsolatedTest):
    def setUp(self):
        super().setUp()
        c = self.c = Chat()
        self.team = c.team("t")
        self.ann = c.user("ann")              # the edge owner and the confirmer
        self.bob = c.user("bob")
        self.req_bot = c.user("ann-admin", bot=True, owner=self.ann)
        self.log = c.channel(self.team, "admin-log", "P", {self.ann, self.req_bot, c.me})
        self.pub = c.channel(self.team, "town", "O", {self.ann, self.bob})
        self.priv = c.channel(self.team, "secret", "P", {self.ann, self.bob})
        self.dm = c.channel(self.team, "a__b", "D", {self.ann, self.bob})
        self.env = {"EDGE_BOT_TOKEN": "t" * 26, "EDGE_SECRET": SEC[:-1] + "x", "EDGE_ADMIN_SECRET": ADM, "EDGE_ADMIN_CONFIRMERS": self.ann,
                    "EDGE_ADMIN_CMD_TOKEN": TOK, "EDGE_ADMIN_LOG_CHANNEL": self.log, "EDGE_ADMIN_REQUESTER": self.req_bot,
                    "EDGE_ADMIN_STATE": str(self.tmp / "state"), "EDGE_OWNER": "ann", "EDGE_PUBLIC": "edge:1"}
        self.lines = []
        self.make_edge()

    def make_edge(self, **env):
        self.e = edgemod.Edge(env=dict(self.env, **env), call=self.c, log=self.lines.append)
        self.adm = executor.Admin(self.e)

    # the flow as Mattermost runs it
    def ask(self, action, target, origin="ann", why="tidy up", channel=None, by=None):
        req = {"action": action, "target": target, "why": why, "origin": origin}
        pid = self.c.post(channel or self.log, by or self.req_bot, "request", props={P("admin"): req})
        out = self.adm.command({"user_id": by or self.req_bot, "token": TOK}, [pid])
        return pid, out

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
        out = self.adm.command({"user_id": self.req_bot, "token": TOK}, ["rollback", res_post])
        self.assertIn("dry run ready", out)
        self.assertIn("this is a rollback", self.confirm_post()["message"])
        self.press()
        self.assertEqual([c["display_name"] for c in self.c.cats[(self.bob, self.team)]], ["Mine"], "own category stays")
        self.assertEqual([(c["display_name"], c["channel_ids"]) for c in self.c.cats[(self.ann, self.team)]],
                         [("Rules", [self.priv])], "created by the edge, but holds her channel now — kept")
        self.assertIn("already rolled back", self.adm.command({"user_id": self.req_bot, "token": TOK},
                                                              ["rollback", res_post]))
        del c2

    def test_member_add_and_remove(self):
        carol = self.c.user("carol")
        self.ask("channel-member-add", {"team": "t", "channel": "town", "user": "carol"})
        self.press()
        self.assertIn(carol, self.c.members[self.pub])
        self.ask("channel-member-remove", {"team": "t", "channel": "secret", "user": "bob"})
        self.assertIn("(private)", self.confirm_post()["message"])
        self.press()
        self.assertNotIn(self.bob, self.c.members[self.priv])
        out = self.adm.command({"user_id": self.req_bot, "token": TOK}, ["rollback", self.confirm_post()["id"]])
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
    """``bot-delete``: the tokens die first, the server's delete is disable, the rollback re-enables without the tokens
    (admin spec, "Retiring a bot revokes its tokens first")."""

    def setUp(self):
        super().setUp()
        self.bot_user = self.c.user("ann-old", bot=True, owner=self.ann)
        self.t1, self.t2 = self.c.token(self.bot_user), self.c.token(self.bot_user)
        self.post_of_bot = self.c.post(self.pub, self.bot_user, "old work")

    def test_retire_and_rollback(self):
        _, out = self.ask("bot-delete", {"username": "ann-old"})
        self.assertIn("dry run ready", out)
        msg = self.confirm_post()["message"]
        self.assertIn("Retire the bot @ann-old, owner @ann", msg)
        self.assertIn("**Live tokens: 2 — revoked first; a rollback brings the bot back without them**", msg)
        r = self.press()
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertTrue(self.c.bots[self.bot_user]["delete_at"], "the server's delete: delete_at set")
        self.assertFalse(self.c.tokens[self.t1]["is_active"] or self.c.tokens[self.t2]["is_active"], "tokens die first")
        self.assertIn(self.post_of_bot, self.c.posts, "the bot's posts stay")
        out = self.adm.command({"user_id": self.req_bot, "token": TOK}, ["rollback", self.confirm_post()["id"]])
        self.assertIn("dry run ready", out)
        self.assertIn("its tokens were revoked and stay revoked", self.confirm_post()["message"])
        r = self.press()
        self.assertIn("✅ done 1 of 1", r["update"]["message"])
        self.assertEqual(self.c.bots[self.bot_user]["delete_at"], 0, "enabled again")
        self.assertFalse(self.c.tokens[self.t1]["is_active"], "a rollback does not revive tokens")

    def test_already_retired(self):
        self.c.bots[self.bot_user]["delete_at"] = 1
        self.assertIn("already retired", self.ask("bot-delete", {"username": "ann-old"})[1])

    def test_not_someone_elses_bot(self):
        self.c.user("bob-bot", bot=True, owner=self.bob)
        self.assertIn("not retiring someone else's bot", self.ask("bot-delete", {"username": "bob-bot"})[1])

    def test_only_the_owner_presses(self):
        self.make_edge(EDGE_ADMIN_CONFIRMERS=f"{self.ann},{self.bob}")
        self.ask("bot-delete", {"username": "ann-old"})
        r = self.press(user=self.bob)
        self.assertIn("only its owner retires their own bot", r["ephemeral_text"])
        self.assertTrue(self.c.bots[self.bot_user]["delete_at"] == 0, "nothing was touched")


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
        self.assertIn("a request comes from a person",
                      self.ask("bot-enable", {"username": "ann-old"}, origin="ann-admin")[1])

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
        self.assertIn("only by the admin role's bot", self.ask("posts-delete", {"post_ids": ["a" * 26]}, by=self.ann)[1])
        self.assertIn("only in the admin log channel",
                      self.ask("posts-delete", {"post_ids": ["a" * 26]}, channel=self.pub)[1])
        pid = self.c.post(self.log, self.req_bot, "r", props={P("admin"): {}})
        self.assertIn("token does not match", self.adm.command({"user_id": self.req_bot, "token": "x"}, [pid]))
        self.assertEqual(self.journal()[-1]["why"], "command token")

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
        self.assertIn("irreversible", self.adm.command({"user_id": self.req_bot, "token": TOK},
                                                       ["rollback", self.confirm_post()["id"]]))
        self.c.user("dan")
        self.ask("channel-member-add", {"team": "t", "channel": "town", "user": "dan"})
        self.press()
        res = self.c.posts[self.confirm_post()["id"]]
        res["props"][P("admin_result")]["at"] -= 25 * 3600 * 1000
        self.assertIn("within 24 h", self.adm.command({"user_id": self.req_bot, "token": TOK}, ["rollback", res["id"]]))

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

    def test_origins_setting(self):
        o = executor.parse_origins("posts-delete=ann|steward;*=ann", "ann")
        self.assertEqual(o["bot-create"], ("ann",))
        o = executor.parse_origins("*=ann;posts-delete=ann|steward", "ann")
        self.assertEqual(o["posts-delete"], ("ann", "steward"))
        self.assertEqual(executor.parse_origins("", "")["posts-delete"], (), "no owner, no setting — nobody")


class Requester(IsolatedTest):
    def test_form_and_send(self):
        with self.assertRaises(request.RequestError):
            request.normalize({"action": "x"})
        req = request.normalize({"action": "posts-delete", "target": {"post_ids": ["b" * 26, "b" * 26]}, "why": " w ",
                                 "origin": "ann"})
        self.assertEqual(req["target"], {"post_ids": ["b" * 26]})
        calls = []

        def api(conn, method, path, body=None, token=None):
            calls.append((method, path, body, token))
            return {"id": "p" * 26} if path == "/posts" else {"id": "i" * 26, "text": "admin: dry run ready"}
        with mock.patch.object(request.connections, "bot", return_value="T"), mock.patch.object(request.mattermost, "api", api):
            out = request.send({"NAME": "c", "TEAM": "t", "ADMIN_CHANNEL": "log"}, req)
        self.assertIn("dry run ready", out)
        self.assertEqual(calls[2][2]["props"][P("admin")], req)
        self.assertEqual(calls[3][2]["command"], f"/admin {'p' * 26}")
        self.assertTrue(all(c[3] == "T" for c in calls), "the admin role's bot token")

    def test_no_admin_bot_names_bot_add(self):
        # the dead end of task 3: a person whose machine has no admin-role bot is pointed at the chat command
        req = request.normalize({"action": "bot-create", "target": {"team": "t", "username": "ann-x", "owner": "ann"},
                                 "why": "w", "origin": "ann"})
        with mock.patch.object(request.connections, "bot", return_value=None):
            with self.assertRaises(request.RequestError) as x:
                request.send({"NAME": "c", "TEAM": "t", "ADMIN_CHANNEL": "log"}, req)
        self.assertEqual(x.exception.code, 2)
        self.assertIn("`/bot add <role> \"<purpose>\"`", str(x.exception))

    def test_send_and_claim_use_the_connection_admin_command(self):
        # a server whose admin command is not named “admin” (chat-admin): the connection says so, the request must
        # call it by that name — the process env is the edge's knob, this machine reads the connection file.
        req = request.normalize({"action": "posts-delete", "target": {"post_ids": ["b" * 26]}, "why": "w",
                                 "origin": "ann"})
        calls = []

        def api(conn, method, path, body=None, token=None):
            calls.append((method, path, body))
            return {"id": "p" * 26} if path == "/posts" else {"id": "i" * 26, "text": "ready"}
        conn = {"NAME": "c", "TEAM": "t", "ADMIN_CHANNEL": "log", "AIMOST_ADMIN_COMMAND": "chat-admin"}
        with mock.patch.object(request.connections, "bot", return_value="T"), mock.patch.object(request.mattermost, "api", api):
            request.send(conn, req)
            request.claim(conn, "p" * 26)
        self.assertEqual(calls[3][2]["command"], f"/chat-admin {'p' * 26}")
        self.assertEqual(calls[-1][2]["command"], f"/chat-admin claim {'p' * 26}")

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
        os.chmod(tok, 0o644)
        self.assertEqual(cli_bot.main(["add", "dev", "--admit", "--via", "c"]), 3, "readable by others")
        self.assertNotIn("SESSIONS", (cfg / "c.env").read_text(), "not admitted")
        self.assertEqual(cli_bot.main(["rm", "dev", "--forget", "--via", "c"]), 0)
        self.assertFalse(tok.exists(), "--forget takes the token file")
        self.assertEqual(cli_bot.main(["rm", "dev", "--forget", "--via", "c"]), 0, "safe twice")

    def _wait_env(self):
        cfg = self.tmp / "config" / "connections"
        cfg.mkdir(parents=True)
        (cfg / "c.env").write_text("URL=http://x\nTEAM=t\nOWNER=ann\n")
        os.environ["AIMOST_NO_RESTART"] = "1"
        self.addCleanup(os.environ.pop, "AIMOST_NO_RESTART", None)
        from aimost import cli_bot
        return cfg, cli_bot

    def test_wait_claims_and_self_configures(self):
        cfg, cli_bot = self._wait_env()
        rid, cid, secret = "r" * 26, "c" * 26, "t" * 26
        polls = {"n": 0}

        def api(conn, method, path, body=None, token=None):
            if path == f"/posts/{cid}":
                polls["n"] += 1
                if polls["n"] == 1:
                    return {"id": cid, "message": "🛠 waiting for a press", "props": {}}
                return {"id": cid, "message": "✅ done 1 of 1",
                        "props": {P("admin_result"): {"result": "done"}}}
            if path == "/users/me":
                return {"username": "ann-dev"}
            return {"id": "i" * 26}

        claims = []

        def claim(conn, request_id):
            claims.append(request_id)
            return f"held — one time. The file goes in 0600:\n```\n{secret}\n```"
        with mock.patch.object(request, "send", lambda conn, req, ids=False:
                               ("asked", {"request": rid, "confirm": cid}) if ids else "asked"), \
                mock.patch.object(request, "claim", claim), \
                mock.patch.object(cli_bot.mattermost, "api", api), \
                mock.patch.object(cli_bot.connections, "bot", return_value="T"), \
                mock.patch.object(cli_bot.time, "sleep", lambda s: None):
            self.assertEqual(cli_bot.main(["add", "dev", "--desc", "builds", "--via", "c", "--wait",
                                           "--timeout", "60"]), 0)
        self.assertEqual(claims, [rid], "claimed by the request post id")
        tokf = self.tmp / "config" / "bots" / "c" / "dev"
        self.assertEqual(tokf.read_text(), secret, "the token went straight into the file")
        self.assertEqual(oct(tokf.stat().st_mode)[-3:], "600")
        self.assertIn("dev", (cfg / "c.env").read_text(), "the role is admitted into SESSIONS")

    def test_wait_expired_writes_nothing(self):
        cfg, cli_bot = self._wait_env()
        rid, cid = "r" * 26, "c" * 26
        claims = []
        sent = []

        def api(post):
            def call(conn, method, path, body=None, token=None):
                return post if path == f"/posts/{cid}" else {"id": "i" * 26}
            return call

        def run(post, timeout="30"):
            def claim(conn, request_id):
                claims.append(request_id)
                return "no"
            with mock.patch.object(request, "send", lambda conn, req, ids=False:
                                   sent.append(req) or ("asked", {"request": rid, "confirm": cid})), \
                    mock.patch.object(request, "claim", claim), \
                    mock.patch.object(cli_bot.mattermost, "api", api(post)), \
                    mock.patch.object(cli_bot.connections, "bot", return_value="T"):
                return cli_bot.main(["add", "dev", "--desc", "builds", "--via", "c", "--wait",
                                     "--timeout", timeout])
        rc = run({"id": cid, "message": "⌛ the deadline has passed — the buttons are off, ask again", "props": {}})
        self.assertEqual(rc, 2, "the window on the server passed")
        rc = run({"id": cid, "message": "❌ declined by @ann", "props": {}})
        self.assertEqual(rc, 1, "a decline is not an expiry")
        clock = {"t": 0.0}
        with mock.patch.object(cli_bot.time, "monotonic", lambda: clock["t"]), \
                mock.patch.object(cli_bot.time, "sleep", lambda s: clock.update(t=clock["t"] + s)):
            rc = run({"id": cid, "message": "🛠 waiting for a press", "props": {}}, timeout="9")
        self.assertEqual(rc, 2, "our own deadline")
        self.assertEqual(claims, [], "nothing was claimed — there was nothing to claim")
        self.assertFalse((self.tmp / "config" / "bots" / "c" / "dev").exists(), "nothing half-written")
        self.assertNotIn("dev", (cfg / "c.env").read_text(), "not admitted")


class Switch(IsolatedTest):
    def test_off_unless_listed(self):
        self.assertNotIn("/admin", self.aimost("commands", "list").stdout)
        r = self.aimost("commands", "list", env={"AIMOST_PLUGINS": "admin"})
        self.assertIn("/admin <request post id>", r.stdout)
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
        self.adm.command({"user_id": self.req_bot, "token": TOK}, ["rollback", res["id"]])
        self.assertIn("half-made account", self.confirm_post()["message"])
        self.press()
        self.assertNotIn(uid, self.c.users)
        self.assertEqual(self.journal()[-1]["result"], "done")

    def test_press_after_the_window_marks_the_post(self):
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
    """A confirmed self-create holds the new bot's token for the requester once (admin spec): the claim answers once,
    only to the bot that posted the request, only inside the window; the value stays out of posts and of the journal."""

    def hold_a_bot(self, username):
        pid, _ = self.ask("bot-create", {"team": "t", "username": username, "owner": "ann"})
        r = self.press()
        self.assertIn(f"token held for the requester, once: `/admin claim {pid}`", r["update"]["message"])
        bot = next(b for b in self.c.bots.values() if b["username"] == username)
        tok = next(t for t in self.c.tokens.values() if t["user_id"] == bot["user_id"])
        return pid, bot, tok

    def test_held_once_for_the_requester(self):
        pid, bot, tok = self.hold_a_bot("ann-held")
        self.assertTrue(tok["is_active"], "issued, not revoked")
        f = self.tmp / "state" / "held" / f"{pid}.json"
        self.assertEqual(json.loads(f.read_text())["token"], tok["value"])
        self.assertEqual(oct(os.stat(f).st_mode)[-3:], "600", "the hold is a secret file")
        blob = "\n".join(p["message"] for p in self.c.posts.values()) + \
            "\n".join(json.dumps(j) for j in self.journal())
        self.assertNotIn(tok["value"], blob, "the value is in no post and no journal line")
        self.assertIn("held", [j["result"] for j in self.journal()])

    def test_claim_once_and_author(self):
        pid, bot, tok = self.hold_a_bot("ann-own")
        out = self.adm.command({"user_id": self.req_bot, "token": TOK}, ["claim", pid])
        self.assertIn(tok["value"], out, "the value answers to the requester's bot only")
        self.assertFalse((self.tmp / "state" / "held" / f"{pid}.json").exists(), "gone before the answer")
        self.assertEqual(self.journal()[-1]["result"], "claimed")
        self.assertNotIn(tok["value"], json.dumps(self.journal()[-1]), "the journal names the bot, never the value")
        out = self.adm.command({"user_id": self.req_bot, "token": TOK}, ["claim", pid])
        self.assertIn("nothing is held", out, "once")
        out = self.adm.command({"user_id": self.ann, "token": TOK}, ["claim", pid])
        self.assertIn("only by the admin role's bot", out, "a person typing the command is just another caller")

    def test_only_the_bot_that_posted_the_request(self):
        pid, bot, tok = self.hold_a_bot("ann-other")
        other = self.c.user("bob-admin", bot=True, owner=self.bob)
        self.make_edge(EDGE_ADMIN_REQUESTER=other)      # another machine's admin bot calls
        out = self.adm.command({"user_id": other, "token": TOK}, ["claim", pid])
        self.assertIn("only the requester's bot", out)
        self.assertTrue(tok["is_active"], "a refusal does not burn the hold")
        self.make_edge()                                # back to this machine's admin bot
        out = self.adm.command({"user_id": self.req_bot, "token": TOK}, ["claim", pid])
        self.assertIn(tok["value"], out, "and the real requester can still claim")

    def test_late_claim_revokes(self):
        pid, bot, tok = self.hold_a_bot("ann-waited")
        f = self.tmp / "state" / "held" / f"{pid}.json"
        d = json.loads(f.read_text())
        d["at"] = 1                                     # older than the window
        f.write_text(json.dumps(d))
        out = self.adm.command({"user_id": self.req_bot, "token": TOK}, ["claim", pid])
        self.assertIn("expired", out)
        self.assertFalse(tok["is_active"], "the held token is revoked once the window passed")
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
