"""`aimost bot add` (status spec: one bot per role; bots for other people) — names offline, the rest on the real server."""

from __future__ import annotations

import io
import json
import os
import stat
import uuid
from unittest import mock

from helpers import IsolatedTest
from itenv import IT, requires_mattermost

from aimost import botadmin, cli_bot, dispatch, linkctx, services
from aimost import mattermost as mm
from aimost import oslock as fcntl


class Names(IsolatedTest):
    def test_prefix_rules(self):
        c = {"NAME": "x", "OWNER": "ann"}
        self.assertEqual(botadmin.bot_name(c, "deploy"), "ann-deploy")
        self.assertEqual(botadmin.bot_name(c, "ann-deploy"), "ann-deploy")
        self.assertEqual(botadmin.bot_name(c, "deploy", prefix="ax"), "ax-deploy")
        self.assertEqual(botadmin.bot_name(c, "deploy", owner="bob"), "bob-deploy")
        self.assertEqual(botadmin.bot_name(c, "deploy", shared=True), "deploy")

    def test_refusals(self):
        for kw, role, conn in (({}, "Bad Name", {"NAME": "x", "OWNER": "a"}), ({}, "deploy", {"NAME": "x"}),
                               ({"shared": True, "owner": "bob"}, "deploy", {"NAME": "x"}),
                               ({"owner": "Bob!"}, "deploy", {"NAME": "x"})):
            with self.assertRaises(botadmin.Refused) as e:
                botadmin.bot_name(conn, role, **kw)
            self.assertEqual(e.exception.code, 2)

    def test_description_required(self):
        with self.assertRaises(botadmin.Refused) as e:
            botadmin.add({"NAME": "x", "OWNER": "a"}, lambda *a: None, "deploy", "  ")
        self.assertEqual(e.exception.code, 2)

    def test_admit_session(self):
        p = self.tmp / "c.env"
        p.write_text("URL=u\nSESSIONS=a, b\n")
        self.assertTrue(botadmin.admit_session(p, "c"))
        self.assertFalse(botadmin.admit_session(p, "a"))
        self.assertIn("SESSIONS=a,b,c\n", p.read_text())
        q = self.tmp / "d.env"
        q.write_text("URL=u\n")
        botadmin.admit_session(q, "z")
        self.assertEqual(q.read_text(), "URL=u\nSESSIONS=z\n")

    def test_team_refusal_is_code_5(self):
        def api(method, path, body=None):
            if path.startswith("/users/username/"):
                raise mm.HTTPError(path, 404, "nf", {}, io.BytesIO(b"{}"))
            if path == "/bots":
                return {"user_id": "b1"}
            if path.startswith("/teams/name/"):
                return {"id": "t1"}
            if path == "/teams/t1/members":
                raise mm.HTTPError(path, 400, "full", {}, io.BytesIO(b'{"message": "team is full"}'))
            raise AssertionError(path)
        with self.assertRaises(botadmin.Refused) as e:
            botadmin.add({"NAME": "x", "OWNER": "a", "TEAM": "t"}, api, "deploy", "does")
        self.assertEqual(e.exception.code, 5)
        self.assertIn("team is full", str(e.exception))
        self.assertFalse(botadmin.token_path({"NAME": "x"}, "deploy").exists())


@requires_mattermost
class Real(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.conn = {"NAME": "it", "URL": IT["AIMOST_IT_URL"]}
        self.pre = "b" + uuid.uuid4().hex[:6]
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True)
        self.env_file = cfg / "connections" / "it.env"
        self.env_file.write_text(f"URL={IT['AIMOST_IT_URL']}\nTEAM={IT['AIMOST_IT_TEAM']}\nOWNER={self.pre}\nSESSIONS=x\n")
        self.made = []

    def tearDown(self):
        for n in self.made:
            try:
                u = self.owner("GET", f"/users/username/{n}")
            except mm.HTTPError:
                continue  # the account is gone — the test retired it
            if u.get("is_bot"):
                self.owner("POST", f"/bots/{u['id']}/disable")
        super().tearDown()

    def owner(self, method, path, body=None):
        return mm.api(self.conn, method, path, body, token=IT["AIMOST_IT_TOKEN_OWNER"])

    def add(self, *args):
        return self.aimost("bot", "add", *args, "--via", "it",
                          env={"AIMOST_ADMIN_TOKEN": IT["AIMOST_IT_TOKEN_OWNER"], "AIMOST_NO_RESTART": "1"})

    def test_own_bot_then_retry_then_bring_back(self):
        name = f"{self.pre}-scout"
        self.made.append(name)
        r = self.add("scout", "--desc", "finds things", "--channel", "agents")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"checked: @{name}", r.stdout)
        tp = self.tmp / "config" / "bots" / "it" / "scout"
        tok = tp.read_text()
        self.assertNotIn(tok, r.stdout + r.stderr)
        self.assertMode(tp.stat(), 0o600)
        self.assertMode(tp.parent.stat(), 0o700)
        self.assertIn("SESSIONS=x,scout", self.env_file.read_text())
        u = self.owner("GET", f"/users/username/{name}")
        self.assertEqual(self.owner("GET", f"/bots/{u['id']}")["description"], "finds things")
        self.owner("GET", f"/channels/{IT['AIMOST_IT_CHANNEL_AGENTS']}/members/{u['id']}")

        r = self.add("scout", "--desc", "finds things")
        self.assertEqual(r.returncode, 1)

        self.owner("POST", f"/bots/{u['id']}/disable")
        tp.unlink()
        r = self.add("scout", "--desc", "finds more")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotEqual(tp.read_text(), tok)
        b = self.owner("GET", f"/bots/{u['id']}")
        self.assertEqual((b["delete_at"], b["description"]), (0, "finds more"))
        self.assertEqual(self.env_file.read_text().count("scout"), 1)

    def test_person_login_refused(self):
        r = self.add("colleague", "--shared", "--desc", "x")
        self.assertEqual(r.returncode, 4, r.stderr)
        self.assertFalse(self.owner("GET", "/users/username/colleague").get("is_bot"))

    def test_bot_for_a_colleague(self):
        before = self.env_file.read_text()
        name = f"{self.pre}-helper"
        self.made.append(name)
        r = self.add("helper", "--owner", "colleague", "--prefix", self.pre, "--desc", "helps")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(f"/bot-token {name}", r.stdout)
        u = self.owner("GET", f"/users/username/{name}")
        self.assertEqual(self.owner("GET", f"/bots/{u['id']}")["owner_id"], IT["AIMOST_IT_USER_ID_COLLEAGUE"])
        self.assertFalse((self.tmp / "config" / "bots").exists(), "no token is issued for someone else's bot")
        self.assertEqual(self.env_file.read_text(), before)

        r = self.add("helper", "--owner", "outsider", "--prefix", self.pre, "--desc", "helps")
        self.assertEqual(r.returncode, 7, r.stderr)
        self.assertEqual(self.owner("GET", f"/bots/{u['id']}")["owner_id"], IT["AIMOST_IT_USER_ID_COLLEAGUE"])

    def test_owner_must_be_a_person(self):
        self.assertEqual(self.add("hh", "--owner", "deployer", "--desc", "x").returncode, 6)
        self.assertEqual(self.add("h2", "--owner", "nobody-" + self.pre, "--desc", "x").returncode, 6)

    def test_no_admin_token(self):
        r = self.aimost("bot", "add", "scout", "--desc", "x", "--via", "it")
        self.assertEqual(r.returncode, 2)
        self.assertIn("/bot add", r.stderr, "no admin token and no bot of the asking role — the first bot is ordered in the chat")

    def rm(self, *args):
        return self.aimost("bot", "rm", *args, "--via", "it",
                           env={"AIMOST_ADMIN_TOKEN": IT["AIMOST_IT_TOKEN_OWNER"], "AIMOST_NO_RESTART": "1"})

    def rename(self, *args):
        return self.aimost("bot", "rename", *args, "--via", "it",
                           env={"AIMOST_ADMIN_TOKEN": IT["AIMOST_IT_TOKEN_OWNER"], "AIMOST_NO_RESTART": "1"})

    def test_rename_with_an_admin_token(self):
        old, new = f"{self.pre}-scout", f"{self.pre}-finder"
        self.made += [old, new]
        r = self.add("scout", "--desc", "finds things", "--channel", "agents")
        self.assertEqual(r.returncode, 0, r.stderr)
        bots = self.tmp / "config" / "bots" / "it"
        tok = (bots / "scout").read_text().strip()
        uid = self.owner("GET", f"/users/username/{old}")["id"]

        r = self.rename("scout", "finder")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("plan", (r.stdout + r.stderr).lower(), "without --apply it is a plan")
        self.assertEqual(self.owner("GET", f"/users/{uid}")["username"], old, "a plan writes nothing")

        r = self.rename("scout", "finder", "--apply")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn(tok, r.stdout + r.stderr)
        me = mm.api(self.conn, "GET", "/users/me", token=tok)
        self.assertEqual((me["id"], me["username"]), (uid, new), "the token answers the new login")
        self.assertEqual(self.owner("GET", f"/bots/{uid}")["description"], "finds things")
        self.owner("GET", f"/channels/{IT['AIMOST_IT_CHANNEL_AGENTS']}/members/{uid}")
        with self.assertRaises(mm.HTTPError) as e:
            self.owner("GET", f"/users/username/{old}")
        self.assertEqual(e.exception.code, 404)
        self.assertFalse((bots / "scout").exists(), "the token file moved with the role")
        self.assertEqual((bots / "finder").read_text().strip(), tok)
        self.assertMode((bots / "finder").stat(), 0o600)
        sessions = self.env_file.read_text().split("SESSIONS=")[1].split("\n")[0].split(",")
        self.assertIn("finder", sessions)
        self.assertNotIn("scout", sessions)

        r = self.rename("scout", "finder", "--apply")
        self.assertEqual(r.returncode, 10, "a rerun without the record is refused, not resumed: " + r.stderr)
        self.assertIn("is not in the chat", r.stderr)
        self.assertEqual(self.owner("GET", f"/users/{uid}")["username"], new)

    def test_retire_with_an_admin_token(self):
        name = f"{self.pre}-gone"
        r = self.add("gone", "--desc", "leaves")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.made.append(name)  # before reading: the token file and the SESSIONS line exist
        tp = self.tmp / "config" / "bots" / "it" / "gone"
        tok = tp.read_text().strip()
        u = self.owner("GET", f"/users/username/{name}")

        r = self.rm("gone")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("gone → @", r.stdout)
        self.assertTrue(self.owner("GET", f"/bots/{u['id']}?include_deleted=true")["delete_at"], "the server's delete")
        self.assertFalse(tp.exists(), "the token file is gone")
        self.assertNotIn("gone", self.env_file.read_text().split("SESSIONS=")[1].split("\n")[0].split(","))
        with self.assertRaises(mm.HTTPError) as e:
            mm.api({"NAME": "it", "URL": IT["AIMOST_IT_URL"]}, "GET", "/users/me", token=tok)
        self.assertIn(e.exception.code, (401, 403), "the bot's token is dead")
        self.made.remove(name)  # the account is deleted; nothing left to clean in tearDown

        r = self.rm("gone")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("already retired", r.stdout, "the second run is a no-op")


class Rm(IsolatedTest):
    """``aimost bot rm`` on a fake chat (status spec: "The owner retires a role's bot")."""

    UID = "bot" + "0" * 23

    def setUp(self):
        super().setUp()
        os.environ["AIMOST_NO_RESTART"] = "1"
        self.addCleanup(os.environ.pop, "AIMOST_NO_RESTART", None)
        self.conn = {"NAME": "probe", "OWNER": "probe", "TEAM": "t"}
        cfg = self.tmp / "config" / "connections"
        cfg.mkdir(parents=True, exist_ok=True)
        self.env_file = cfg / "probe.env"
        self.env_file.write_text("URL=u\nTEAM=t\nOWNER=probe\nSESSIONS=x,deploy\n")
        self.tok = botadmin.token_path(self.conn, "deploy")
        botadmin.write_secret(self.tok, "secret-token")
        p = mock.patch.object(botadmin, "_me", mock.Mock(side_effect=mm.HTTPError("u", 401, "no", {}, io.BytesIO(b"{}"))))
        p.start()                      # the default token of these tests is a revoked one: it says nothing
        self.addCleanup(p.stop)

    def chat(self, bot_owner_id="ownid", exists=True, is_bot=True, tokens=("tk1", "tk2")):
        state = {"revoked": [], "disabled": False}
        self.state = state

        def api(method, path, body=None):
            if path.startswith("/users/username/probe-deploy"):
                if not exists:
                    raise mm.HTTPError(path, 404, "nf", {}, io.BytesIO(b"{}"))
                return {"id": self.UID, "is_bot": is_bot}
            if path == "/users/me":
                return {"id": "adminid"}
            if path.startswith("/users/username/probe"):
                return {"id": "ownid"}
            if path.startswith("/bots/"):
                if method == "POST" and path.endswith("/disable"):
                    state["disabled"] = True
                    return {}
                return {"user_id": self.UID, "owner_id": bot_owner_id, "delete_at": 1 if state["disabled"] else 0}
            if path == "/users/tokens/revoke":
                state["revoked"].append(body["token_id"])
                return {}
            if path.startswith(f"/users/{self.UID}/tokens"):
                if "page=0" not in path:
                    return []
                return [{"id": t, "is_active": t not in state["revoked"]} for t in tokens]
            raise AssertionError(path)
        return api

    def test_retire_then_noop(self):
        api = self.chat()
        out = botadmin.rm(self.conn, api, "deploy")
        self.assertIn("deploy → @probe-deploy: retired", out)
        self.assertEqual(sorted(self.state["revoked"]), ["tk1", "tk2"], "the tokens die with the bot")
        self.assertTrue(self.state["disabled"])
        self.assertFalse(self.tok.exists(), "the token file is gone")
        self.assertEqual(self.env_file.read_text().splitlines()[3], "SESSIONS=x")
        out = botadmin.rm(self.conn, api, "deploy")
        self.assertIn("already retired", out)
        self.assertEqual(self.env_file.read_text().splitlines()[3], "SESSIONS=x", "the second run changes nothing")

    def test_retire_from_afar_names_the_owner_copies(self):
        """A retire run where the owner's files are not must say so (status spec: "A retire names the owner's own copies")."""
        botadmin.forget(self.conn, "deploy")      # this machine holds no state for the role — like the edge host
        out = botadmin.rm(self.conn, self.chat(), "deploy")
        self.assertIn("retired", out)
        self.assertIn("--forget", out, "the result names the local cleanup the owner must still do")

    def test_missing_bot_is_a_noop(self):
        out = botadmin.rm(self.conn, self.chat(exists=False), "deploy")
        self.assertIn("not in the chat (retired or never was)", out)
        self.assertFalse(self.tok.exists(), "local state is cleaned anyway")

    def test_refusals(self):
        with self.assertRaises(botadmin.Refused) as e:
            botadmin.rm(self.conn, self.chat(is_bot=False), "deploy")
        self.assertEqual(e.exception.code, 4)
        with self.assertRaises(botadmin.Refused) as e:
            botadmin.rm(self.conn, self.chat(bot_owner_id="eveid"), "deploy")
        self.assertEqual(e.exception.code, 7, "not silently retiring someone else's bot")
        self.assertFalse(self.state["disabled"])
        self.assertTrue(self.tok.exists(), "local state untouched on refusal")
        with self.assertRaises(botadmin.Refused) as e:
            botadmin.rm({"NAME": "probe", "TEAM": "t"}, self.chat(), "deploy", shared=True)
        self.assertEqual(e.exception.code, 2, "a shared bot without OWNER — whose is it?")

    def test_refuses_a_stranded_bot(self):
        """After a prefix drop the rule `<prefix>-<role>` finds nothing, but the role's token answers the bare login:
        `rm` must not forget the role locally and leave a live bot behind (status spec, "rm finds a dropped bot")."""
        with mock.patch.object(botadmin, "_me", lambda conn, token: "deploy"):
            with self.assertRaises(botadmin.Refused) as e:
                botadmin.rm(self.conn, self.chat(exists=False), "deploy")
        self.assertEqual(e.exception.code, 2)
        self.assertIn("@deploy", str(e.exception))
        self.assertIn("--shared", str(e.exception))
        self.assertTrue(self.tok.exists(), "the token file stays")
        self.assertIn("deploy", self.env_file.read_text().splitlines()[3], "the SESSIONS entry stays")
        with mock.patch.object(botadmin, "_me", lambda conn, token: "probe-deploy"):
            self.assertIn("not in the chat", botadmin.rm(self.conn, self.chat(exists=False), "deploy"),
                          "a token that answers the login by the rule is no stranded bot")

    def test_a_refused_token_says_nothing(self):
        for err in (mm.HTTPError("u", 401, "no", {}, io.BytesIO(b"{}")), OSError("down")):
            self.setUp()
            with mock.patch.object(botadmin, "_me", mock.Mock(side_effect=err)):
                self.assertIn("not in the chat", botadmin.rm(self.conn, self.chat(exists=False), "deploy"))

    def test_forget_is_local_only_and_safe_twice(self):
        self.assertEqual(botadmin.forget(self.conn, "deploy"), (True, True))
        self.assertFalse(self.tok.exists())
        self.assertEqual(botadmin.forget(self.conn, "deploy"), (False, False))
        self.assertEqual(self.env_file.read_text().splitlines()[3], "SESSIONS=x")

    def test_unadmit_session(self):
        p = self.tmp / "c.env"
        p.write_text("SESSIONS=a,b\n")
        self.assertTrue(botadmin.unadmit_session(p, "b"))
        self.assertEqual(p.read_text(), "SESSIONS=a\n")
        self.assertFalse(botadmin.unadmit_session(p, "b"))
        self.assertTrue(botadmin.unadmit_session(p, "a"))
        self.assertEqual(p.read_text(), "SESSIONS=\n")


class DropNames(IsolatedTest):
    """``drop_names``: the two logins of a prefix drop (status spec, "The owner drops a role bot's prefix in place")."""

    def setUp(self):
        super().setUp()
        self.conn = {"NAME": "probe", "OWNER": "ann", "TEAM": "t"}

    def test_the_prefixed_login_and_the_bare_one(self):
        self.assertEqual(botadmin.drop_names(self.conn, "ai-most", ""), ("ann-ai-most", "ai-most"))
        self.assertEqual(botadmin.drop_names(self.conn, "review", "ep"), ("ep-review", "review"))

    def test_refusals_are_exit_2(self):
        for role, prefix, word in (("ann-ai-most", "", "rename ann-ai-most"), ("ep-review", "ep", "--shared"),
                                   ("channel", "", "username rule"), ("system", "", "username rule"),
                                   ("Bad_Role", "", "bad role name")):
            with self.assertRaises(botadmin.Refused, msg=role) as e:
                botadmin.drop_names(self.conn, role, prefix)
            self.assertEqual(e.exception.code, 2, role)
            self.assertIn(word, str(e.exception), role)
        with self.assertRaises(botadmin.Refused) as e:
            botadmin.drop_names(self.conn, "ai-most", "", shared=True)
        self.assertEqual(e.exception.code, 2)
        with self.assertRaises(botadmin.Refused) as e:
            botadmin.drop_names({"NAME": "probe", "TEAM": "t"}, "ai-most", "")
        self.assertEqual(e.exception.code, 2, "no OWNER and no --prefix: nothing to drop")


class FakeChat:
    """Just what a rename reads and writes: users by login, bots by id, a log of the writes."""

    def __init__(self):
        self.users = {"ann": {"id": "u-ann", "is_bot": False}, "ann-ext-ai": {"id": "b-1", "is_bot": True}}
        self.bots = {"b-1": {"owner_id": "u-ann", "display_name": "ann-ext-ai", "description": "ext-ai does things",
                             "delete_at": 0}}
        self.me_id = "u-admin"
        self.writes = []

    def __call__(self, method, path, body=None):
        if method != "GET":
            self.writes.append((method, path, body))
        if method == "GET" and path.startswith("/users/username/"):
            u = self.users.get(path.rsplit("/", 1)[1])
            if not u:
                raise mm.HTTPError(path, 404, "nf", {}, io.BytesIO(b"{}"))
            return dict(u, username=path.rsplit("/", 1)[1])
        if method == "GET" and path == "/users/me":
            who = next((k for k, v in self.users.items() if v["id"] == self.me_id), None)
            return dict(self.users[who], username=who) if who else {"id": self.me_id}
        if method == "GET" and path.startswith("/users/"):
            uid = path.rsplit("/", 1)[1]
            who = next((k for k, v in self.users.items() if v["id"] == uid), None)
            if who is None:
                raise mm.HTTPError(path, 404, "nf", {}, io.BytesIO(b"{}"))
            return dict(self.users[who], username=who)
        if method == "GET" and path.startswith("/bots/"):
            uid = path.split("/")[2].split("?")[0]
            return dict(self.bots[uid], user_id=uid)
        if method == "PUT" and path.startswith("/bots/"):
            uid = path.split("/")[2]
            old = next(k for k, v in self.users.items() if v["id"] == uid)
            self.users[body["username"]] = self.users.pop(old)
            if "display_name" in body:
                self.bots[uid]["display_name"] = body["display_name"]
            return self.bots[uid]
        raise AssertionError((method, path))


class RenameBase(IsolatedTest):
    """A fake chat, a connection and one role's files — shared by the rename tests."""

    def setUp(self):
        super().setUp()
        os.environ["AIMOST_NO_RESTART"] = "1"
        self.addCleanup(os.environ.pop, "AIMOST_NO_RESTART", None)
        self.conn = {"NAME": "probe", "OWNER": "ann", "TEAM": "t"}
        cfg = self.tmp / "config" / "connections"
        cfg.mkdir(parents=True)
        self.env_file = cfg / "probe.env"
        self.env_file.write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,ext-ai,review\n")
        botadmin.write_secret(botadmin.token_path(self.conn, "ext-ai"), "secret-token")
        ib = self.tmp / "state" / "inbox"
        ib.mkdir(parents=True)
        (ib / "ext-ai.jsonl").write_text('{"n":1}\n')
        (ib / "review.jsonl").write_text('{"n":2}\n')
        self.chat = FakeChat()
        self.agents = []
        for p in (mock.patch.object(dispatch, "agents_list", lambda: self.agents),
                  mock.patch.object(services, "served", lambda: {}),
                  mock.patch.object(botadmin, "_me", self._me)):
            p.start()
            self.addCleanup(p.stop)
        self.me_ok = True

    def _me(self, conn, token):
        if isinstance(self.me_ok, Exception):
            raise self.me_ok
        return "ann-ai-delegate" if "ann-ai-delegate" in self.chat.users else "ann-ext-ai"

    def tree(self):
        return {str(p): p.read_bytes() for p in sorted((self.tmp).rglob("*")) if p.is_file()
                and not (p.suffix == ".lock" and p.parent.name == "rename")}      # a batch lock file is no state: it stays

    def rename(self, old="ext-ai", new="ai-delegate", **kw):
        return botadmin.rename(self.conn, kw.pop("api", self.chat), old, new, **kw)

    def refused(self, code, **kw):
        before, writes = self.tree(), list(self.chat.writes)
        with self.assertRaises(botadmin.Refused) as e:
            self.rename(apply=True, **kw)
        self.assertEqual(e.exception.code, code, str(e.exception))
        self.assertEqual(self.tree(), before, "nothing written on disk")
        self.assertEqual(self.chat.writes, writes, "nothing written on the server")
        return str(e.exception)


class Rename(RenameBase):
    """``aimost bot rename`` on a fake chat (status spec: "The owner renames a role's bot in place")."""

    def test_plan_writes_nothing(self):
        (self.tmp / "state" / "asks").mkdir()
        (self.tmp / "state" / "asks" / "ext-ai.jsonl").write_text('{"q": "q1", "state": "open"}\n')
        (self.tmp / "config" / "services").write_text("ext-ai systemd ext-ai.service\n")
        before = self.tree()
        out = self.rename()
        self.assertEqual(self.tree(), before)
        self.assertEqual(self.chat.writes, [])
        self.assertIn("@ann-ext-ai → @ann-ai-delegate", out)
        self.assertIn("token file: will move", out)
        self.assertIn("mark .chat: not there", out)
        self.assertIn("open questions: 1", out)
        self.assertIn("settle them first", out)
        self.assertIn("/rename ai-delegate", out)
        self.assertIn("services:1:", out, "the services line is named")
        self.assertIn("aimost agents publish", out)

    def test_plan_through_the_cli_sends_nothing(self):
        before = self.tree()
        with mock.patch.object(cli_bot.mattermost, "api") as api, \
                mock.patch.dict(os.environ, {"AIMOST_ADMIN_TOKEN": "adm"}):
            api.side_effect = lambda conn, m, p, b=None, token=None: self.chat(m, p, b)
            self.assertEqual(cli_bot.main(["rename", "ext-ai", "ai-delegate", "--via", "probe"]), 0)
        self.assertEqual((self.chat.writes, self.tree()), ([], before))

    def test_with_admin_token(self):
        out = self.rename(apply=True)
        self.assertEqual(self.chat.users["ann-ai-delegate"]["id"], "b-1", "the same id")
        self.assertNotIn("ann-ext-ai", self.chat.users)
        self.assertEqual(self.chat.writes, [("PUT", "/bots/b-1", {"username": "ann-ai-delegate",
                                                                   "display_name": "ann-ai-delegate"})],
                         "no description in the patch")
        self.assertFalse(botadmin.token_path(self.conn, "ext-ai").exists())
        self.assertEqual(botadmin.token_path(self.conn, "ai-delegate").read_text(), "secret-token")
        self.assertIn("SESSIONS=x,ai-delegate,review", self.env_file.read_text())
        self.assertIn("checked: the role's token answers @ann-ai-delegate", out)
        self.assertIn("residue:", out)
        self.assertEqual((self.tmp / "state" / "inbox" / "review.jsonl").read_text(), '{"n":2}\n')

    def test_chosen_display_name_stays(self):
        self.chat.bots["b-1"]["display_name"] = "The Delegate"
        self.rename(apply=True)
        self.assertEqual(self.chat.writes[0][2], {"username": "ann-ai-delegate"})

    def test_patch_without_effect_is_not_done(self):
        self.chat.__class__ = type("Dead", (FakeChat,), {"__call__": lambda s, m, p, b=None:
                                   {} if m == "PUT" else FakeChat.__call__(s, m, p, b)})
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:
            self.rename(apply=True)
        self.assertEqual(e.exception.code, 3)
        self.assertEqual(self.tree(), before, "nothing local moved after a patch that did not take")

    def test_local_waits_for_the_server(self):
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:
            self.rename(api=None, apply=True, local=True)          # the token still answers the old login
        self.assertEqual(e.exception.code, 3)
        self.assertIn("still answers @ann-ext-ai", str(e.exception))
        self.me_ok = OSError("down")
        with self.assertRaises(botadmin.Refused) as e:
            self.rename(api=None, apply=True, local=True)
        self.assertEqual(e.exception.code, 3)
        self.assertEqual(self.tree(), before, "the local state never runs ahead of the server")
        self.me_ok = True
        self.chat.users["ann-ai-delegate"] = self.chat.users.pop("ann-ext-ai")     # the press happened
        out = self.rename(api=None, apply=True, local=True)
        self.assertEqual(self.chat.writes, [], "--local touches nothing on the server")
        self.assertTrue(botadmin.token_path(self.conn, "ai-delegate").exists())
        self.assertIn("SESSIONS=x,ai-delegate,review", self.env_file.read_text())
        self.assertIn("token file: moved", out)

    def test_refusals(self):
        self.assertIn("bad role name", self.refused(2, new="ai_delegate!"))
        self.assertIn("nothing to rename", self.refused(2, new="ext-ai"))
        for bad in ("Ai-Delegate", "x.", "a..b", ".a"):      # outside the role rule: refused before the server is read
            self.refused(2, new=bad, shared=True)
        self.assertIn("username rule", self.refused(2, new="all", shared=True))

    def test_person_old_login(self):
        self.chat.users["ann-ext-ai"]["is_bot"] = False
        self.refused(4)

    def test_foreign_bot(self):
        self.chat.bots["b-1"]["owner_id"] = "u-eve"
        self.refused(7)

    def test_live_session_and_silent_view(self):
        self.agents = [{"name": "ext-ai", "status": "idle"}]
        self.assertIn("ext-ai is live", self.refused(8))
        self.agents = [{"name": "ai-delegate", "status": "busy"}]
        self.refused(8)
        self.agents = None
        self.refused(8)
        self.agents = []
        with mock.patch.object(services, "served", lambda: {"ext-ai": ("systemd", "ext-ai.service")}), \
                mock.patch.object(services, "active", lambda m, u: True):
            self.refused(8)

    def test_new_login_taken(self):
        self.chat.users["ann-ai-delegate"] = {"id": "u-p", "is_bot": False}
        self.assertIn("held by a person", self.refused(9))
        self.chat.users["ann-ai-delegate"] = {"id": "u-d", "is_bot": False, "delete_at": 5}
        self.assertIn("deactivated", self.refused(9))
        self.assertNotIn("PUT", [w[0] for w in self.chat.writes], "a taken name never reaches the server")

    def test_local_state_under_the_new_name(self):
        botadmin.write_secret(botadmin.token_path(self.conn, "ai-delegate"), "other")
        self.assertIn("token file", self.refused(9))

    def test_no_bot_to_rename(self):
        del self.chat.users["ann-ext-ai"]
        self.refused(10)
        self.chat.users["ann-ext-ai"] = {"id": "b-1", "is_bot": True}
        self.chat.bots["b-1"]["delete_at"] = 7
        self.assertIn("disabled", self.refused(10))

    def test_cli_exit_on_an_edge_answer_that_is_not_the_dry_run(self):
        """The old command's answer (an edge newer than this bridge's request) or no answer is no success: exit 2 or 3,
        no `--local` advice."""
        from aimost_admin import executor, request
        for edge, code in ((executor.OLD_COMMAND, 2), (request.NO_ANSWER, 3), ("something unexpected", 2)):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(request, "send", lambda conn, req, **kw: f"admin: request {'p' * 26} by @x; edge: {edge}"), \
                    mock.patch.object(cli_bot.connections, "bot", lambda c, n: None), \
                    mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
                rc = cli_bot.main(["rename", "ext-ai", "ai-delegate", "--apply", "--via", "probe"])
            self.assertEqual(rc, code, edge)
            self.assertNotIn("--local", out.getvalue() + err.getvalue(), edge)

    def test_cli_exit_codes_and_ask(self):
        """Without an admin token the CLI asks the edge; every refusal is its exit code, written nothing."""
        sent = []
        from aimost_admin import request
        with mock.patch.object(request, "send", lambda conn, req, **kw: sent.append(req) or "admin: dry run ready, confirmation post x waits for a press."), \
                mock.patch.object(cli_bot.connections, "bot", lambda c, n: None):
            r = cli_bot.main(["rename", "ext-ai", "ai-delegate", "--apply", "--via", "probe"])
        self.assertEqual(r, 0)
        self.assertEqual(sent[0]["target"], {"username": "ann-ext-ai", "new_username": "ann-ai-delegate"})
        self.assertEqual(cli_bot.main(["rename", "ext-ai", "ext-ai", "--via", "probe"]), 2)
        self.assertEqual(cli_bot.main(["rename", "ext-ai", "--via", "probe"]), 2)
        self.agents = [{"name": "ext-ai", "status": "idle"}]
        with mock.patch.object(request, "send", lambda *a, **k: self.fail("sent")), \
                mock.patch.object(cli_bot.connections, "bot", lambda c, n: None):
            self.assertEqual(cli_bot.main(["rename", "ext-ai", "ai-delegate", "--apply", "--via", "probe"]), 8)


class DropPrefix(RenameBase):
    """``aimost bot rename <role> --drop-prefix`` on a fake chat (status spec: "The owner drops a role bot's prefix in
    place"): the role keeps its name, so the bot is patched and the bridge restarted, and no file moves."""

    def setUp(self):
        super().setUp()
        self.env_file.write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,ext-ai,review\nBOT_SERVICE=ann-ext-ai,ann-review\n")
        self.chat.users["ann-review"] = {"id": "b-2", "is_bot": True}
        self.chat.bots["b-2"] = {"owner_id": "u-ann", "display_name": "ann-review", "description": "", "delete_at": 0}
        botadmin.write_secret(botadmin.token_path(self.conn, "review"), "review-token")
        self.units = []
        for p in (mock.patch.object(botadmin, "_unit_active", lambda u: True),
                  mock.patch.object(botadmin, "_unit_ctl", lambda a, u: self.units.append((a, u)))):
            p.start()
            self.addCleanup(p.stop)

    def _me(self, conn, token):
        if isinstance(self.me_ok, Exception):
            raise self.me_ok
        return next(k for k, v in self.chat.users.items() if v["id"] == "b-1")

    def rename(self, role="ext-ai", **kw):
        return botadmin.drop_prefix(self.conn, kw.pop("api", self.chat), role, kw.pop("prefix", ""), **kw)

    def test_plan_writes_nothing(self):
        before = self.tree()
        out = self.rename()
        self.assertEqual((self.tree(), self.chat.writes, self.units), (before, [], []))
        self.assertIn("@ann-ext-ai → @ext-ai", out)
        self.assertIn("role ext-ai unchanged", out)
        self.assertIn("BOT_SERVICE: will change", out)
        self.assertIn("aimost-link.service", out)
        self.assertIn("reaches nobody", out)
        self.assertIn('"shared"', out)
        self.assertIn("residue:", out)
        self.assertIn("rm ext-ai --shared", out)
        self.assertIn("aimost agents publish", out)

    def test_with_admin_token_and_a_live_session(self):
        self.agents = [{"name": "ext-ai", "status": "busy"}]
        tok = botadmin.token_path(self.conn, "ext-ai")
        out = self.rename(apply=True)
        self.assertEqual(self.chat.users["ext-ai"]["id"], "b-1", "the same id")
        self.assertNotIn("ann-ext-ai", self.chat.users)
        self.assertEqual(self.chat.writes, [("PUT", "/bots/b-1", {"username": "ext-ai", "display_name": "ext-ai"})])
        self.assertEqual(tok.read_text(), "secret-token", "the token file stays where it is")
        self.assertEqual(self.env_file.read_text(),
                         "URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,ext-ai,review\nBOT_SERVICE=ext-ai,ann-review\n")
        self.assertEqual(self.units, [("stop", "aimost-link.service"), ("stop", "aimost-dispatch.service"),
                                      ("start", "aimost-link.service"), ("start", "aimost-dispatch.service")])
        self.assertIn("checked: the role's token answers @ext-ai", out)
        self.assertFalse(botadmin._record_path("ext-ai").exists(), "the record is gone")

    def test_local_waits_for_the_server(self):
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:
            self.rename(api=None, apply=True, local=True)          # the token still answers the prefixed login
        self.assertEqual(e.exception.code, 3)
        self.assertIn("still answers @ann-ext-ai", str(e.exception))
        self.assertEqual((self.tree(), self.units), (before, []), "the local half never runs ahead of the server")
        self.chat.users["ext-ai"] = self.chat.users.pop("ann-ext-ai")      # the press happened
        out = self.rename(api=None, apply=True, local=True)
        self.assertEqual(self.chat.writes, [], "--local touches nothing on the server")
        self.assertIn("BOT_SERVICE=ext-ai,ann-review", self.env_file.read_text())
        self.assertEqual(len(self.units), 4)
        self.assertIn("BOT_SERVICE: changed", out)

    def test_resume_and_twice(self):
        """A run that patched the bot and stopped before the units came back is finished by the same command; the next
        one is the "already bare" refusal."""
        real = botadmin._unit_ctl
        calls = []
        def broken(a, u):
            calls.append(a)
            if a == "stop":
                raise OSError("no bus")
        with mock.patch.object(botadmin, "_unit_ctl", broken):
            with self.assertRaises(botadmin.Refused) as e:
                self.rename(apply=True)
        self.assertEqual(e.exception.code, 3)
        self.assertIn("ext-ai", self.chat.users, "the server half is done")
        self.assertTrue(botadmin._record_path("ext-ai").exists(), "the record stays")
        self.assertIn("BOT_SERVICE=ann-ext-ai", self.env_file.read_text(), "the local half did not run")
        n = len(self.chat.writes)
        out = self.rename(apply=True)
        self.assertIn("@ext-ai already, same id", out)
        self.assertEqual(len(self.chat.writes), n, "no second patch")
        self.assertIn("BOT_SERVICE=ext-ai,ann-review", self.env_file.read_text())
        self.assertFalse(botadmin._record_path("ext-ai").exists())
        self.assertIn("already bare", self.refused(10))

    def test_record_is_a_drop_record(self):
        def broken(a, u):
            raise OSError("no bus")
        with mock.patch.object(botadmin, "_unit_ctl", broken), self.assertRaises(botadmin.Refused):
            self.rename(apply=True)
        rec = json.loads(botadmin._record_path("ext-ai").read_text())
        self.assertEqual((rec["kind"], rec["old"], rec["new"], rec["id"]), ("drop-prefix", "ext-ai", "ext-ai", "b-1"))
        with self.assertRaises(botadmin.Refused) as e:          # a rename of a role with an unfinished drop
            botadmin.rename(self.conn, self.chat, "ext-ai", "ai-delegate", shared=True, apply=True)
        self.assertEqual(e.exception.code, 9)
        self.assertIn("drop", str(e.exception))

    def test_refusals(self):
        self.assertIn("rename ann-ext-ai", self.refused(2, role="ann-ext-ai"))
        self.chat.users["ext-ai"] = {"id": "u-p", "is_bot": False}
        self.assertIn("held by a person", self.refused(9))
        del self.chat.users["ext-ai"]
        self.chat.bots["b-1"]["owner_id"] = "u-eve"
        self.refused(7)
        self.chat.bots["b-1"]["owner_id"] = "u-ann"
        self.chat.users["ann-ext-ai"]["is_bot"] = False
        self.refused(4)
        self.chat.users["ann-ext-ai"]["is_bot"] = True
        self.chat.bots["b-1"]["delete_at"] = 7
        self.assertIn("disabled", self.refused(10))
        self.chat.bots["b-1"]["delete_at"] = 0
        del self.chat.users["ann-ext-ai"]
        self.assertIn("not in the chat", self.refused(10))
        self.chat.users["ext-ai"] = {"id": "b-1", "is_bot": True}     # already bare, no record
        self.assertIn("already bare", self.refused(10))

    def test_neighbour_untouched(self):
        keep = {p: p.read_bytes() for p in (botadmin.token_path(self.conn, "review"),
                                            self.tmp / "state" / "inbox" / "review.jsonl")}
        self.rename(apply=True)
        self.assertEqual({p: p.read_bytes() for p in keep}, keep)
        self.assertIn("ann-review", self.env_file.read_text())
        self.assertEqual(self.chat.users["ann-review"]["id"], "b-2")

    def test_a_patch_without_effect_is_not_done(self):
        self.chat.__class__ = type("Dead", (FakeChat,), {"__call__": lambda s, m, p, b=None:
                                   {} if m == "PUT" else FakeChat.__call__(s, m, p, b)})
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:
            self.rename(apply=True)
        self.assertEqual((e.exception.code, self.tree(), self.units), (3, before, []))

    def cli(self, *args, admin=True):
        out, err = io.StringIO(), io.StringIO()
        env = {"AIMOST_ADMIN_TOKEN": "adm"} if admin else {}
        with mock.patch.object(cli_bot.mattermost, "api") as api, mock.patch.dict(os.environ, env), \
                mock.patch.object(cli_bot.botadmin, "admin_token_file", lambda c: None), \
                mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            api.side_effect = lambda conn, m, p, b=None, token=None: self.chat(m, p, b)
            rc = cli_bot.main(["rename", *args, "--via", "probe"])
        return rc, out.getvalue(), err.getvalue()

    def test_cli_plan_sends_nothing(self):
        before = self.tree()
        rc, out, _ = self.cli("ext-ai", "--drop-prefix")
        self.assertEqual((rc, self.chat.writes, self.tree()), (0, [], before))
        self.assertIn("@ann-ext-ai → @ext-ai", out)

    def test_cli_with_an_admin_token(self):
        rc, out, err = self.cli("ext-ai", "--drop-prefix", "--apply")
        self.assertEqual(rc, 0, out + err)
        self.assertIn("ext-ai", self.chat.users)
        self.assertIn("BOT_SERVICE=ext-ai,ann-review", self.env_file.read_text())

    def test_cli_usage_errors(self):
        for args in (("ext-ai", "ai-delegate", "--drop-prefix"), ("ext-ai", "--drop-prefix", "--shared"),
                     ("ext-ai", "--drop-prefix", "--all"), ("ext-ai", "--drop-prefix", "--owner-id", "x"),
                     ("--drop-prefix",)):
            before = self.tree()
            rc, _, _ = self.cli(*args)
            self.assertEqual((rc, self.chat.writes, self.tree()), (2, [], before), args)

    def test_cli_exit_codes(self):
        self.assertEqual(self.cli("ann-ext-ai", "--drop-prefix", "--apply")[0], 2)
        self.chat.bots["b-1"]["owner_id"] = "u-eve"
        self.assertEqual(self.cli("ext-ai", "--drop-prefix", "--apply")[0], 7)
        self.chat.bots["b-1"]["owner_id"] = "u-ann"
        self.chat.users["ext-ai"] = {"id": "u-p", "is_bot": False}
        self.assertEqual(self.cli("ext-ai", "--drop-prefix", "--apply")[0], 9)
        self.assertEqual(self.chat.writes, [])

    def test_cli_local_without_a_token_file_names_the_owner_machine(self):
        botadmin.token_path(self.conn, "ext-ai").unlink()
        rc, out, _ = self.cli("ext-ai", "--drop-prefix", "--local", "--apply")
        self.assertEqual(rc, 0)
        self.assertIn("--drop-prefix --local --apply", out)

    def test_local_never_wipes_a_rename_record(self):
        botadmin._write_record(self.conn, "ext-ai", "ai-delegate", "b-1")
        self.chat.users["ext-ai"] = self.chat.users.pop("ann-ext-ai")
        self.rename(api=None, apply=True, local=True)
        self.assertEqual(json.loads(botadmin._record_path("ext-ai").read_text())["new"], "ai-delegate")

    def test_the_edge_path_leaves_a_rename_record_alone(self):
        botadmin._write_record(self.conn, "ext-ai", "ai-delegate", "b-1")
        from aimost_admin import request
        with mock.patch.object(request, "send", lambda *a, **k: self.fail("sent")):
            rc, out, err = self.cli("ext-ai", "--drop-prefix", "--apply", admin=False)
        self.assertEqual(rc, 9, out + err)
        self.assertIn("rename", err)
        self.assertTrue(botadmin._record_path("ext-ai").exists())

    def test_rm_advises_the_prefix_the_token_answers(self):
        with mock.patch.object(botadmin, "_me", lambda c, t: "ep-ext-ai"), self.assertRaises(botadmin.Refused) as e:
            botadmin.rm(self.conn, self.chat, "ext-ai", prefix="zz")
        self.assertEqual(e.exception.code, 2)
        self.assertIn("rm ext-ai --prefix ep", str(e.exception))
        self.assertNotIn("by hand", str(e.exception))

    def test_a_prefix_option_names_the_prefix(self):
        self.chat.users["ep-ext-ai"] = self.chat.users.pop("ann-ext-ai")
        self.assertIn("@ep-ext-ai → @ext-ai", self.rename(prefix="ep"))


class ResumeNeedsProof(RenameBase):
    def test_a_live_bot_under_the_new_name_is_not_resumed_without_the_role_s_proof(self):
        """The role `ghost` was purged on the server; `ext-ai` is another role's live bot: no merge into it."""
        ib = self.tmp / "state" / "inbox"
        (ib / "ghost.jsonl").write_text('{"ghost":1}\n')
        botadmin.write_secret(botadmin.token_path(self.conn, "ghost"), "dead-token")
        self.chat.users["ann-ext-ai"]["is_bot"] = True
        real = self._me

        def me(conn, token):                                    # a purged bot's token is revoked
            if token == "dead-token":
                raise mm.HTTPError("/users/me", 401, "unauthorized", {}, io.BytesIO(b"{}"))
            return real(conn, token)
        before = self.tree()
        with mock.patch.object(botadmin, "_me", me), self.assertRaises(botadmin.Refused) as e:
            self.rename("ghost", "ext-ai", apply=True)
        self.assertEqual(e.exception.code, 10)
        self.assertEqual((self.tree(), self.chat.writes), (before, []), "no merge into the live role, nothing written")

    def test_the_new_roles_own_token_is_no_proof_for_a_purged_old_role(self):
        """`ghost` was purged and its token file is gone; `ext-ai` is live and its token answers its own login."""
        ib = self.tmp / "state" / "inbox"
        (ib / "ghost.jsonl").write_text('{"ghost":1}\n')
        self.chat.users["ann-ext-ai"]["is_bot"] = True
        self.assertTrue(botadmin.token_path(self.conn, "ext-ai").is_file(), "the live role's token is on the machine")
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:
            self.rename("ghost", "ext-ai", apply=True)
        self.assertEqual(e.exception.code, 10)
        self.assertEqual((ib / "ext-ai.jsonl").read_text(), '{"n":1}\n', "no event of ghost lands in the live role's inbox")
        self.assertEqual((self.tree(), self.chat.writes), (before, []))

    def test_a_purged_role_s_connection_entries_do_not_move_onto_a_live_role(self):
        """`ghost` was purged: no file, no inbox, no SESSIONS entry — but `EXCLUDE`, `HOURS` and `THREAD_ROUTE` still name
        it, and `ext-ai` is live. Its own token is no proof: the entries must not become the live role's."""
        self.env_file.write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,ext-ai,review\nEXCLUDE=ghost\n"
                                 "HOURS=mon-fri 10-19;ghost:sat 1-2\nTHREAD_ROUTE=ghost=cmd z\n")
        self.chat.users["ann-ext-ai"]["is_bot"] = True
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:
            self.rename("ghost", "ext-ai", apply=True)
        self.assertEqual(e.exception.code, 10)
        self.assertEqual((self.tree(), self.chat.writes), (before, []), "EXCLUDE, HOURS and THREAD_ROUTE are as they were")

    def test_local_does_not_take_the_new_role_s_token_as_proof_either(self):
        """The same purged `ghost` through `--local --apply`: the live role's token answers its own login, which is no
        proof that ghost's rename was done, so nothing here moves."""
        self.env_file.write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,ext-ai,review\nEXCLUDE=ghost\n")
        self.chat.users["ann-ext-ai"]["is_bot"] = True
        before = self.tree()
        out = self.rename("ghost", "ext-ai", apply=True, local=True)
        self.assertIn("no token file on this machine", out)
        self.assertEqual((self.tree(), self.chat.writes), (before, []), "EXCLUDE is as it was")

    def test_a_finished_rename_without_its_record_is_refused_not_resumed(self):
        """The record is gone and nothing of the old role is left: the new role's token alone proves nothing, so a third
        run is refused (10), never a silent no-op that could move a live role's entries."""
        self.chat.users["ann-ai-delegate"] = self.chat.users.pop("ann-ext-ai")
        self.env_file.write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,ai-delegate,review\n")
        botadmin.token_path(self.conn, "ext-ai").rename(botadmin.token_path(self.conn, "ai-delegate"))
        (self.tmp / "state" / "inbox" / "ext-ai.jsonl").rename(self.tmp / "state" / "inbox" / "ai-delegate.jsonl")
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:
            self.rename(apply=True)
        self.assertEqual(e.exception.code, 10)
        self.assertEqual((self.tree(), self.chat.writes), (before, []))

    def test_resume_with_the_role_s_own_token_answering_the_new_login(self):
        self.chat.users["ann-ai-delegate"] = self.chat.users.pop("ann-ext-ai")      # the press renamed it
        out = self.rename(apply=True)
        self.assertIn("already, same id", out)
        self.assertEqual(self.chat.writes, [])


class RenameLocal(RenameBase):
    """The local half of a rename: order, resume, neighbours (status spec: "A rename moves the role's local state in a
    fixed order and resumes")."""

    ENV = ("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,ext-ai,review\nEXCLUDE=ext-ai\n"
           "CO_OWNERS=ext-ai:bob,review:eve\nCONFIRMERS=ext-ai:ann,review:bob\n"
           "HOURS=mon-fri 10-19;ext-ai:sat,sun 11-18;review:*\nCHANNEL_OWNERS=ops:ext-ai,dev:review\n"
           "BOT_SHARED=ext-*:ext-ai\nTHREAD_ROUTE=ext-ai=cmd a,review=cmd b\nBOT_SERVICE=ann-ext-ai,ann-hook\n")
    ROLES = ("ext-ai", "review")

    def setUp(self):
        super().setUp()
        st = self.tmp / "state"
        self.env_file.write_text(self.ENV)
        for r in self.ROLES:
            botadmin.write_secret(botadmin.token_path(self.conn, r), f"tok-{r}")
            ib = st / "inbox"
            (ib / f"{r}.jsonl").write_text(f'{{"n":"{r}1"}}\n{{"n":"{r}2"}}\n')
            for e in ("cursor", "mode", "mute", "follow", "held", "released", "lock"):
                (ib / f"{r}.{e}").write_text(f"{e}-{r}\n")
            (ib / ".modes").mkdir(exist_ok=True)
            (ib / ".modes" / r).write_text("bot")
            mk = st / "marks"
            (mk / r).mkdir(parents=True, exist_ok=True)
            (mk / r / "c1.json").write_text(f'{{"used": false, "agent": "{r}"}}')
            for e in ("chat", "peer", "owner-words", "owner-at"):
                (mk / f"{r}.{e}").write_text(f"{e}-{r}")
            (st / "activity").mkdir(exist_ok=True)
            (st / "activity" / f"{r}.json").write_text(json.dumps({"name": r, "step": 3}))
            (st / "hours").mkdir(exist_ok=True)
            (st / "hours" / f"{r}.json").write_text(json.dumps({"until": 5, "by": r}))
            (st / "asks").mkdir(exist_ok=True)
            (st / "asks" / f"{r}.jsonl").write_text(f'{{"q": "{r}-q"}}\n')
            (st / "link").mkdir(exist_ok=True)
            (st / "link" / f"probe.{r}.json").write_text(f'{{"cursor": "{r}"}}')
        (st / "inbox" / "wake-failures.json").write_text(json.dumps(
            {"ext-aicmd": {"streak": 2}, "reviewcmd": {"streak": 1}, "review-pcmd": {"streak": 4}}))
        (st / "activity" / "status.json").write_text(json.dumps(
            {"probe:ext-ai": ["x", "t"], "probe:review": ["y", "u"]}))
        (st / "activity" / "waiting.json").write_text(json.dumps({"sess-1": {"since": 1}, "probe:review": {"since": 2}}))
        for r in self.ROLES:
            self.wake("add", r, "--adapter", "claude", "--model", f"m-{r}", "--args=-C", "--args=/w/" + r)
        self.units = {"aimost-link.service": True, "aimost-dispatch.service": True}
        self.unit_calls = []
        for p in (mock.patch.object(botadmin, "_unit_active", lambda u: self.units.get(u, False)),
                  mock.patch.object(botadmin, "_unit_ctl", self._ctl)):
            p.start()
            self.addCleanup(p.stop)
        self.fault = None

    def _ctl(self, action, unit):
        self.unit_calls.append((action, unit))

    def wake(self, *argv):
        from aimost import cli_wake
        with mock.patch("sys.stdout", io.StringIO()):
            self.assertEqual(cli_wake.main(list(argv)), 0)

    def role_files(self, role):
        return {str(p.relative_to(self.tmp)): p.read_bytes() for p in sorted(self.tmp.rglob("*"))
                if p.is_file() and (p.name.startswith(role + ".") or role in p.parts or p.name == role
                                    or p.name.startswith(f"probe.{role}."))
                and "state/rename" not in str(p) and "config/wake" not in str(p)}

    def server_done(self):
        self.chat.users["ann-ai-delegate"] = self.chat.users.pop("ann-ext-ai")

    def record(self):
        return self.tmp / "state" / "rename" / "ext-ai.json"

    def at(self, name):
        return self.tmp / "state" / name

    def failing(self, suffix):
        """os.rename fails for a path ending in ``suffix`` — a step that breaks halfway."""
        real = os.rename

        def rename(src, dst, *a, **k):
            if str(src).endswith(suffix):
                raise OSError(28, "No space left on device")
            return real(src, dst, *a, **k)
        return mock.patch.object(botadmin.os, "rename", rename)

    def test_resume_and_twice(self):
        with self.failing("ext-ai.chat"), self.assertRaises(botadmin.Refused) as e:
            self.rename(apply=True)                    # patched the bot, moved the early steps, broke on a mark
        self.assertEqual(e.exception.code, 3)
        self.assertIn("run the same command again", str(e.exception))
        self.assertIn("ann-ai-delegate", self.chat.users, "the server half is done")
        self.assertTrue(self.record().is_file(), "the record stays until the last step")
        self.assertEqual(json.loads(self.record().read_text())["new"], "ai-delegate")
        self.chat.writes.clear()
        out = self.rename(apply=True)
        self.assertEqual(self.chat.writes, [], "no second patch")
        self.assertIn("@ann-ai-delegate already, same id", out)
        self.assertIn("mark .chat: moved", out)
        self.assertFalse(self.record().exists())
        self.assertEqual(self.role_files("ext-ai"), {})
        self.assertEqual(self.at("inbox/ai-delegate.jsonl").read_text(), '{"n":"ext-ai1"}\n{"n":"ext-ai2"}\n')
        self.assertEqual(botadmin.token_path(self.conn, "ai-delegate").read_text(), "tok-ext-ai")
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:          # nothing of the old role and no record: not resumed
            self.rename(apply=True)
        self.assertEqual(e.exception.code, 10)
        self.assertIn("is not in the chat", str(e.exception))
        self.assertEqual((self.tree(), self.chat.writes), (before, []))

    def test_resume_when_the_patch_never_happened(self):
        """The record was written, then the run died before the patch: the rerun patches, it does not skip it."""
        self.record().parent.mkdir(parents=True)
        self.record().write_text(json.dumps({"old": "ext-ai", "new": "ai-delegate", "connection": "probe", "id": "b-1"}))
        out = self.rename(apply=True)
        self.assertEqual([w[0] for w in self.chat.writes], ["PUT"])
        self.assertIn("ann-ai-delegate", self.chat.users)
        self.assertIn("token file: moved", out)
        self.assertFalse(self.record().exists())

    def test_record_written_before_the_first_write(self):
        seen = []
        real = FakeChat.__call__

        def spy(s, method, path, body=None):
            if method == "PUT":
                seen.append(self.record().is_file())
            return real(s, method, path, body)
        with mock.patch.object(FakeChat, "__call__", spy):
            self.rename(apply=True)
        self.assertEqual(seen, [True])
        rec_gone = not self.record().exists()
        self.assertTrue(rec_gone)

    def test_refused_patch_leaves_no_record(self):
        self.chat.__class__ = type("Dead", (FakeChat,), {"__call__": lambda s, m, p, b=None:
                                   {} if m == "PUT" else FakeChat.__call__(s, m, p, b)})
        with self.assertRaises(botadmin.Refused):
            self.rename(apply=True)
        self.assertFalse(self.record().exists())

    def test_units_restarted_on_failure(self):
        order = []
        self._ctl = lambda action, unit: order.append((action, unit))
        with mock.patch.object(botadmin, "_unit_ctl", self._ctl), self.failing("ext-ai.peer"), \
                self.assertRaises(botadmin.Refused):
            self.rename(apply=True)
        self.assertEqual(order, [("stop", "aimost-link.service"), ("stop", "aimost-dispatch.service"),
                                 ("start", "aimost-link.service"), ("start", "aimost-dispatch.service")])
        self.assertTrue(self.record().is_file())

    def test_only_the_active_units_are_touched(self):
        self.units["aimost-dispatch.service"] = False
        order = []
        with mock.patch.object(botadmin, "_unit_ctl", lambda a, u: order.append((a, u))):
            self.rename(apply=True)
        self.assertEqual(order, [("stop", "aimost-link.service"), ("start", "aimost-link.service")])

    def test_units_stopped_before_the_first_local_move(self):
        order = []
        real = os.rename
        with mock.patch.object(botadmin, "_unit_ctl", lambda a, u: order.append(a + ":" + u)), \
                mock.patch.object(botadmin.os, "rename", lambda s, d, *a: order.append("move") or real(s, d, *a)):
            self.rename(apply=True)
        self.assertEqual(order[:2], ["stop:aimost-link.service", "stop:aimost-dispatch.service"])
        self.assertEqual(order[-2:], ["start:aimost-link.service", "start:aimost-dispatch.service"])
        self.assertNotIn("stop:aimost-link.service", order[2:])

    def test_moves_land_where_the_spec_says(self):
        out = self.rename(apply=True)
        for rel in ("inbox/ai-delegate.jsonl", "inbox/ai-delegate.cursor", "inbox/ai-delegate.mode",
                    "inbox/ai-delegate.mute", "inbox/ai-delegate.follow", "inbox/ai-delegate.held", "inbox/ai-delegate.released",
                    "marks/ai-delegate.chat", "marks/ai-delegate.peer", "marks/ai-delegate.owner-words",
                    "marks/ai-delegate.owner-at", "marks/ai-delegate/c1.json", "hours/ai-delegate.json",
                    "asks/ai-delegate.jsonl", "link/probe.ai-delegate.json"):
            self.assertTrue(self.at(rel).exists(), rel)
        self.assertFalse(self.at("inbox/ext-ai.lock").exists())
        self.assertFalse(self.at("inbox/.modes/ext-ai").exists())
        self.assertTrue(self.at("inbox/.modes/review").exists())
        self.assertEqual(json.loads(self.at("activity/ai-delegate.json").read_text()), {"name": "ai-delegate", "step": 3})
        self.assertEqual(json.loads(self.at("inbox/wake-failures.json").read_text()),
                         {"ai-delegatecmd": {"streak": 2}, "reviewcmd": {"streak": 1}, "review-pcmd": {"streak": 4}})
        self.assertEqual(json.loads(self.at("activity/status.json").read_text()),
                         {"probe:ai-delegate": ["x", "t"], "probe:review": ["y", "u"]})
        self.assertEqual(json.loads(self.at("activity/waiting.json").read_text()),
                         {"sess-1": {"since": 1}, "probe:review": {"since": 2}})
        self.assertMode(botadmin.token_path(self.conn, "ai-delegate").stat(), 0o600)
        self.assertIn("inbox log: moved", out)
        self.assertIn("activity: moved", out)

    def test_a_leftover_admin_bot_line_is_not_a_role_key(self):
        """``ADMIN_BOT`` is read by nothing since a role's own bot asks the edge (admin spec): a rename leaves such a line
        as it stands, for ``aimost setup --check`` to name."""
        self.env_file.write_text(self.ENV + "ADMIN_BOT=ext-ai\n")
        self.rename(apply=True)
        self.assertIn("\nADMIN_BOT=ext-ai\n", self.env_file.read_text())

    def test_connection_file_entries_in_place(self):
        self.rename(apply=True)
        self.assertEqual(self.env_file.read_text(), (
            "URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,ai-delegate,review\nEXCLUDE=ai-delegate\n"
            "CO_OWNERS=ai-delegate:bob,review:eve\nCONFIRMERS=ai-delegate:ann,review:bob\n"
            "HOURS=mon-fri 10-19;ai-delegate:sat,sun 11-18;review:*\nCHANNEL_OWNERS=ops:ai-delegate,dev:review\n"
            "BOT_SHARED=ext-*:ai-delegate\nTHREAD_ROUTE=ai-delegate=cmd a,review=cmd b\n"
            "BOT_SERVICE=ann-ai-delegate,ann-hook\n"))

    def test_pattern_entries_are_named_not_rewritten(self):
        self.env_file.write_text(self.ENV.replace("CO_OWNERS=ext-ai:bob,review:eve",
                                                  "CO_OWNERS=ai-*:bob,ext-*:ann,ext-ai:cy,review:eve"))
        out = self.rename(apply=True)
        line = [x for x in self.env_file.read_text().splitlines() if x.startswith("CO_OWNERS=")][0]
        self.assertEqual(line, "CO_OWNERS=ai-*:bob,ext-*:ann,ai-delegate:cy,review:eve")
        self.assertIn("CO_OWNERS: `ai-*` matches the new name", out)
        self.assertIn("CO_OWNERS: `ext-*` does not match the new name", out)

    def test_connection_file_untouched_when_nothing_names_the_role(self):
        self.env_file.write_text("URL=u\nOWNER=ann\nSESSIONS=review")
        self.rename(apply=True)
        self.assertEqual(self.env_file.read_text(), "URL=u\nOWNER=ann\nSESSIONS=review", "not even a newline added")

    def test_wake_entry_added_before_removed(self):
        from aimost import cli_wake
        calls = []
        real = cli_wake.main
        with mock.patch.object(cli_wake, "main", lambda argv: calls.append(argv[:2]) or real(argv)), \
                mock.patch("sys.stdout", io.StringIO()):
            out = self.rename(apply=True)
        self.assertEqual(calls, [["add", "ai-delegate"], ["rm", "ext-ai"]])
        from aimost import wake_registry as wr
        r = wr.load(self.tmp / "config" / "wake.list")
        self.assertEqual(sorted(r.entries), ["ai-delegate", "review"])
        self.assertEqual(r.entries["ai-delegate"]["model"], "m-ext-ai")
        self.assertEqual(r.entries["ai-delegate"]["args"], ["-C", "/w/ext-ai"])
        self.assertEqual(r.entries["review"]["model"], "m-review")
        self.assertIn("wake registry entry: moved", out)

    def test_wake_stop_between_add_and_remove(self):
        from aimost import cli_wake, wake_registry as wr
        real = cli_wake.main
        with mock.patch.object(cli_wake, "main", lambda argv: 2 if argv[0] == "rm" else real(argv)), \
                mock.patch("sys.stdout", io.StringIO()), mock.patch("sys.stderr", io.StringIO()), \
                self.assertRaises(botadmin.Refused):
            self.rename(apply=True)
        self.assertEqual(sorted(wr.load(self.tmp / "config" / "wake.list").entries),
                         ["ai-delegate", "ext-ai", "review"], "both stay, never none")
        with mock.patch("sys.stdout", io.StringIO()):
            self.rename(apply=True)
        self.assertEqual(sorted(wr.load(self.tmp / "config" / "wake.list").entries), ["ai-delegate", "review"])

    def test_without_the_registry_writer_the_wake_list_is_named(self):
        wl = self.tmp / "config" / "wake.list"
        before = wl.read_bytes()
        with mock.patch.object(botadmin, "_wake_writer", lambda: None):
            out = self.rename(apply=True)
        self.assertEqual(wl.read_bytes(), before)
        self.assertIn(str(wl), out)
        self.assertIn("not touched", out)
        self.assertFalse(self.record().exists(), "the rest finished")

    def test_neighbour_untouched(self):
        before = self.role_files("review")
        shared = {n: json.loads(self.at(n).read_text()) for n in ("activity/status.json", "activity/waiting.json",
                                                                 "inbox/wake-failures.json")}
        env_before = self.env_file.read_text().splitlines()
        self.rename(apply=True)
        self.assertEqual(self.role_files("review"), before, "every byte of review's files")
        for n, d in shared.items():
            now = json.loads(self.at(n).read_text())
            for k in d:
                if "review" in k or k.startswith("sess"):
                    self.assertEqual(now[k], d[k], (n, k))
        self.assertIn("CONFIRMERS=ai-delegate:ann,review:bob", self.env_file.read_text())
        for a, b in zip(env_before, self.env_file.read_text().splitlines()):
            if "ext-ai" not in a:
                self.assertEqual(a, b)
        self.assertEqual(botadmin.token_path(self.conn, "review").read_text(), "tok-review")

    def test_inbox_moved_under_the_old_lock(self):
        held = []
        real = fcntl.flock

        def spy(fd, op):
            held.append((getattr(fd, "name", fd), op))
            return real(fd, op)
        with mock.patch.object(botadmin.oslock, "flock", spy):
            self.rename(apply=True)
        self.assertTrue(any(str(n).endswith("ext-ai.lock") and op == fcntl.LOCK_EX for n, op in held), held)

    def test_stray_event_merged(self):
        self.rename(apply=True)
        botadmin._write_record(self.conn, "ext-ai", "ai-delegate", "id")   # a crash left the record: the new token is no proof
        cur = self.at("inbox/ai-delegate.cursor").read_bytes()
        self.at("inbox/ext-ai.jsonl").write_text('{"n":"late"}\n')
        self.at("inbox/ext-ai.lock").write_text("")
        self.at("asks/ext-ai.jsonl").write_text('{"q": "late-q"}\n')
        self.at("inbox/ext-ai.mute").write_text("stray-mute")
        out = self.rename(apply=True)
        self.assertEqual(self.at("inbox/ai-delegate.jsonl").read_text(),
                         '{"n":"ext-ai1"}\n{"n":"ext-ai2"}\n{"n":"late"}\n')
        self.assertFalse(self.at("inbox/ext-ai.jsonl").exists())
        self.assertEqual(self.at("inbox/ai-delegate.cursor").read_bytes(), cur, "the cursor is unchanged")
        self.assertEqual(self.at("asks/ai-delegate.jsonl").read_text(), '{"q": "ext-ai-q"}\n{"q": "late-q"}\n')
        self.assertIn("appended", out)
        self.assertTrue(self.at("inbox/ext-ai.mute").exists(), "another stray file is left")
        self.assertIn("ext-ai.mute", out, "and named")
        self.assertEqual(self.at("inbox/ai-delegate.mute").read_text(), "mute-ext-ai\n")

    def test_stray_event_without_a_newline_at_the_end(self):
        self.rename(apply=True)
        botadmin._write_record(self.conn, "ext-ai", "ai-delegate", "id")   # a crash left the record: the new token is no proof
        p = self.at("inbox/ai-delegate.jsonl")
        p.write_text(p.read_text().rstrip("\n"))
        self.at("inbox/ext-ai.jsonl").write_text('{"n":"late"}\n')
        self.rename(apply=True)
        self.assertEqual(p.read_text().splitlines()[-2:], ['{"n":"ext-ai2"}', '{"n":"late"}'])

    def test_a_stray_old_file_after_a_finished_rename_without_a_record_is_refused(self):
        self.rename(apply=True)
        self.at("inbox/ext-ai.jsonl").write_text('{"n":"late"}\n')
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:
            self.rename(apply=True)
        self.assertEqual((e.exception.code, self.tree()), (10, before), "nothing merged on a guess")

    def test_the_plan_sees_the_wake_entry_and_writes_nothing(self):
        before = self.tree()
        out = self.rename()
        self.assertEqual(self.tree(), before)
        self.assertIn("wake registry entry: will move", out)
        self.assertEqual(self.unit_calls, [])

    def test_local_run_moves_everything_too(self):
        self.server_done()
        out = self.rename(api=None, apply=True, local=True)
        self.assertEqual(self.chat.writes, [])
        self.assertEqual(self.role_files("ext-ai"), {})
        self.assertIn("wake registry entry: moved", out)
        self.assertFalse(self.record().exists())
        self.assertIn(("stop", "aimost-link.service"), self.unit_calls)

    def test_a_crash_after_the_token_file_moved_resumes_with_local_apply(self):
        """The record stands, the token file already carries the new name and the server renamed: `--local --apply` resumes."""
        self.chat.users["ann-ai-delegate"] = self.chat.users.pop("ann-ext-ai")
        botadmin._write_record(self.conn, "ext-ai", "ai-delegate", "x")
        botadmin.token_path(self.conn, "ext-ai").rename(botadmin.token_path(self.conn, "ai-delegate"))
        self.rename(apply=True, local=True)
        self.assertFalse(botadmin._record_path("ext-ai").exists())
        self.assertTrue((self.tmp / "state" / "inbox" / "ai-delegate.jsonl").exists())


class FakeChatAll(FakeChat):
    """A chat for the prefix rename: two people, four bots of two owners (one disabled), a person under the same words;
    ``GET /bots`` lists disabled bots only with ``include_deleted``; a patch can be made to fail for a bot id."""

    def __init__(self):
        super().__init__()
        self.users = {"ann": {"id": "u-ann", "is_bot": False}, "bob": {"id": "u-bob", "is_bot": False},
                      "ep-person": {"id": "u-ep", "is_bot": False}}
        self.bots, self.fail_put, self.paths = {}, set(), []
        for login, bid, owner, dis in (("ep-review", "b-r", "u-ann", 0), ("ep-deploy", "b-d", "u-ann", 0),
                                       ("ep-old", "b-o", "u-ann", 1), ("ep-x", "b-x", "u-bob", 0)):
            self.add(login, bid, owner, dis)

    def add(self, login, bid, owner, dis=0):
        self.users[login] = {"id": bid, "is_bot": True}
        self.bots[bid] = {"owner_id": owner, "display_name": login, "description": f"{login} does things",
                          "delete_at": 1 if dis else 0}

    def login_of(self, bid):
        return next(k for k, v in self.users.items() if v["id"] == bid)

    def __call__(self, method, path, body=None):
        self.paths.append((method, path))
        if method == "GET" and path.startswith("/bots?"):
            out = [dict(b, user_id=i, username=self.login_of(i)) for i, b in self.bots.items()
                   if "include_deleted" in path or not b["delete_at"]]
            page = int(path.split("page=")[1].split("&")[0]) if "page=" in path else 0
            return out[page * 200:(page + 1) * 200]
        if method == "PUT" and path.startswith("/bots/") and path.split("/")[2] in self.fail_put:
            self.writes.append((method, path, body))
            raise mm.HTTPError(path, 500, "boom", {}, io.BytesIO(b"{}"))
        return super().__call__(method, path, body)


class RenameAll(RenameBase):
    """``aimost bot rename --all <old> <new>`` — the prefix rename (status spec, "The owner moves all their bots to a new
    prefix in one operation")."""

    ENV = "URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,review,deploy\nBOT_OWNERS=ep:ann\nBOT_SERVICE=ep-deploy,ep-hook\n"
    TOKENS = {"tok-review": "b-r", "tok-deploy": "b-d", "tok-ep-review": "b-r"}

    def setUp(self):
        super().setUp()
        self.chat = FakeChatAll()
        self.env_file.write_text(self.ENV)
        botadmin.token_path(self.conn, "ext-ai").unlink()
        ib = self.tmp / "state" / "inbox"
        (ib / "ext-ai.jsonl").unlink()
        for r in ("review", "deploy"):
            botadmin.write_secret(botadmin.token_path(self.conn, r), "tok-" + r)
            (ib / f"{r}.jsonl").write_text(f'{{"n":"{r}"}}\n')
        self.owner_answers = True
        for p in (mock.patch.object(botadmin, "_login_answers", lambda conn, token, login: login in self.chat.users),
                  mock.patch.object(botadmin, "_unit_active", lambda u: False)):
            p.start()
            self.addCleanup(p.stop)

    def _me(self, conn, token):
        if isinstance(self.me_ok, Exception):
            raise self.me_ok
        return self.chat.login_of(self.TOKENS[token])

    def all(self, old="ep", new="pn", **kw):
        return botadmin.rename_all(self.conn, kw.pop("api", self.chat), old, new, **kw)

    def refused_all(self, code, old="ep", new="pn", **kw):
        before, writes = self.tree(), list(self.chat.writes)
        with self.assertRaises(botadmin.Refused) as e:
            self.all(old, new, apply=True, **kw)
        self.assertEqual(e.exception.code, code, str(e.exception))
        self.assertEqual(self.tree(), before, "nothing written on disk")
        self.assertEqual(self.chat.writes, writes, "nothing written on the server")
        return str(e.exception)

    def record(self, old="ep"):
        return self.tmp / "state" / "rename" / f"prefix-{old}.json"

    def logins(self):
        return {i: self.chat.login_of(i) for i in ("b-r", "b-d", "b-o", "b-x")}

    def test_dry_run_lists_every_pair(self):
        before = self.tree()
        out = self.all()
        self.assertEqual((self.chat.writes, self.tree()), ([], before), "no file changed, no API write")
        self.assertIn("@ep-deploy → @pn-deploy", out)
        self.assertIn("@ep-review → @pn-review", out)
        self.assertIn("disabled", next(x for x in out.splitlines() if "@ep-old → @pn-old" in x))
        self.assertNotIn("@ep-x → ", out)
        self.assertIn("@ep-x", out, "named as staying")
        self.assertNotIn("@ep-person → ", out)
        self.assertLess(out.index("@ep-deploy →"), out.index("@ep-old →"))
        self.assertLess(out.index("@ep-old →"), out.index("@ep-review →"))
        self.assertIn("name unchanged", out)
        self.assertEqual(self.logins(), {"b-r": "ep-review", "b-d": "ep-deploy", "b-o": "ep-old", "b-x": "ep-x"})

    def test_dry_run_through_the_cli_sends_nothing(self):
        before = self.tree()
        with mock.patch.object(cli_bot.mattermost, "api") as api, \
                mock.patch.dict(os.environ, {"AIMOST_ADMIN_TOKEN": "adm"}):
            api.side_effect = lambda conn, m, p, b=None, token=None: self.chat(m, p, b)
            self.assertEqual(cli_bot.main(["rename", "--all", "ep", "pn", "--via", "probe"]), 0)
        self.assertEqual((self.chat.writes, self.tree()), ([], before))

    def test_apply_renames_the_owners_bots_only(self):
        out = self.all(apply=True)
        self.assertEqual(self.logins(), {"b-r": "pn-review", "b-d": "pn-deploy", "b-o": "pn-old", "b-x": "ep-x"},
                         "a bot of another owner and a person's account are not in the batch")
        self.assertIn("ep-person", self.chat.users)
        self.assertEqual([w[1] for w in self.chat.writes], ["/bots/b-d", "/bots/b-o", "/bots/b-r"],
                         "in the order of the old logins, no other write")
        self.assertEqual(self.chat.writes[0][2], {"username": "pn-deploy", "display_name": "pn-deploy"})
        self.assertFalse(self.record().exists())
        self.assertIn("BOT_OWNERS=pn:ann", self.env_file.read_text())
        self.assertIn("BOT_SERVICE=pn-deploy,ep-hook", self.env_file.read_text(), "only the batch's logins")
        self.assertIn("OWNER=ann", self.env_file.read_text(), "ann still answers: OWNER stays")
        self.assertIn("aimost agents publish", out)

    def test_disabled_bot_included(self):
        out = self.all(apply=True)
        self.assertTrue(any("include_deleted=true" in p for m, p in self.chat.paths if p.startswith("/bots?")))
        self.assertEqual(self.chat.users["pn-old"]["id"], "b-o")
        self.assertTrue(self.chat.bots["b-o"]["delete_at"], "stays disabled")
        self.assertNotIn("ep-old", self.chat.users)
        self.assertFalse([w for w in self.chat.writes if "enable" in w[1]])
        self.assertIn("disabled", next(x for x in out.splitlines() if "pn-old" in x))

    def test_a_longer_held_prefix_stays(self):
        self.chat.add("ep-core-x", "b-c", "u-ann")
        self.env_file.write_text(self.ENV.replace("BOT_OWNERS=ep:ann", "BOT_OWNERS=ep:ann,ep-core:ann"))
        self.conn["BOT_OWNERS"] = "ep:ann,ep-core:ann"          # what the parsed connection carries
        self.all(apply=True)
        self.assertEqual(self.chat.login_of("b-c"), "ep-core-x")

    def test_one_taken_target_refuses_all(self):
        self.chat.users["pn-review"] = {"id": "u-p", "is_bot": False}
        msg = self.refused_all(9)
        self.assertIn("pn-review", msg)
        self.assertIn("a person", msg)
        self.assertFalse(self.record().exists())
        self.assertEqual(self.logins()["b-d"], "ep-deploy", "no other bot renamed either")

    def test_the_dry_run_names_every_taken_target(self):
        self.chat.users["pn-review"] = {"id": "u-p", "is_bot": False}
        self.chat.users["pn-deploy"] = {"id": "u-q", "is_bot": False}
        with self.assertRaises(botadmin.Refused) as e:
            self.all()
        self.assertEqual(e.exception.code, 9)
        self.assertIn("pn-review", str(e.exception))
        self.assertIn("pn-deploy", str(e.exception))

    def test_an_empty_batch_and_a_bad_target(self):
        self.assertIn("no bot", self.refused_all(10, old="zz"))
        self.chat.add("ep-b..d", "b-bad", "u-ann")
        self.assertIn("username rule", self.refused_all(2))
        with self.assertRaises(botadmin.Refused) as e:
            self.all("ep", "ep", apply=True)
        self.assertEqual(e.exception.code, 2)

    def test_resume_after_partial(self):
        self.chat.fail_put = {"b-r"}
        with self.assertRaises(botadmin.Refused) as e:
            self.all(apply=True)
        self.assertEqual(e.exception.code, 3)
        self.assertIn("ep-review", str(e.exception))
        self.assertTrue(self.record().is_file(), "the record stays until the last step")
        rec = json.loads(self.record().read_text())
        self.assertEqual([(p["id"], p["old"], p["new"]) for p in rec["pairs"]],
                         [("b-d", "ep-deploy", "pn-deploy"), ("b-o", "ep-old", "pn-old"), ("b-r", "ep-review", "pn-review")])
        self.assertEqual(self.logins()["b-d"], "pn-deploy")
        self.assertNotIn("BOT_OWNERS=pn:ann", self.env_file.read_text(), "the local half waits for the last pair")
        self.chat.fail_put, n = set(), len(self.chat.writes)
        out = self.all(apply=True)
        self.assertEqual([w[1] for w in self.chat.writes[n:]], ["/bots/b-r"], "no second patch of a renamed pair")
        self.assertIn("renamed earlier", out)
        self.assertEqual(self.logins()["b-r"], "pn-review")
        self.assertIn("BOT_OWNERS=pn:ann", self.env_file.read_text())
        self.assertFalse(self.record().exists())
        n = len(self.chat.writes)
        third = self.all(apply=True)
        self.assertIn("finished", third)
        self.assertEqual(len(self.chat.writes), n)

    def test_login_change(self):
        """The server renamed the person ann to anna; the connection still says ann."""
        self.chat.users["anna"] = self.chat.users.pop("ann")
        for bid, login in (("b-r", "ann-review"), ("b-d", "ann-deploy")):
            self.chat.users[login] = self.chat.users.pop(self.chat.login_of(bid))
        self.chat.users["ann-old"] = self.chat.users.pop("ep-old")
        self.chat.users.pop("ep-person")
        self.env_file.write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,review,deploy\nBOT_OWNERS=ann:ann\n")
        linkctx.remember_owner(self.conn, "u-ann")              # the bridge saw `ann` answer as this person
        out = self.all("ann", "anna", apply=True)
        self.assertEqual(self.logins(), {"b-r": "anna-review", "b-d": "anna-deploy", "b-o": "anna-old", "b-x": "ep-x"})
        text = self.env_file.read_text()
        self.assertIn("OWNER=anna\n", text)
        self.assertIn("BOT_OWNERS=anna:anna", text)
        self.assertTrue(botadmin.token_path(self.conn, "review").is_file(), "the role keeps its token file")
        self.assertIn("name unchanged — nothing to restart", out)

    def _taken_login(self):
        """ann became anna (same id); another person now has the login ann; the connection still says OWNER=ann."""
        self._login_changed()
        self.chat.users["ann"] = {"id": "u-new", "is_bot": False}

    def _login_changed(self):
        self.chat.users["anna"] = self.chat.users.pop("ann")
        for bid, login in (("b-r", "ann-review"), ("b-d", "ann-deploy")):
            self.chat.users[login] = self.chat.users.pop(self.chat.login_of(bid))
        self.chat.users["ann-old"] = self.chat.users.pop("ep-old")
        self.chat.users.pop("ep-person")
        self.env_file.write_text("URL=u\nTEAM=t\nOWNER=ann\nSESSIONS=x,review,deploy\nBOT_OWNERS=ann:ann\n")

    def cli_all(self, *extra):
        with mock.patch.object(cli_bot.mattermost, "api") as api, \
                mock.patch.dict(os.environ, {"AIMOST_ADMIN_TOKEN": "adm"}), mock.patch("sys.stderr"):
            api.side_effect = lambda conn, m, p, b=None, token=None: self.chat(m, p, b)
            return cli_bot.main(["rename", "--all", "ann", "anna", "--apply", "--via", "probe", *extra])

    def test_owner_id_finds_the_owner_after_a_login_change(self):
        self._taken_login()
        self.assertEqual(self.cli_all(), 7, "by name the old login is another person: refused, nothing moves")
        self.assertEqual(self.chat.writes, [])
        self.assertEqual(self.cli_all("--owner-id", "u-ann"), 0)
        self.assertEqual(self.logins(), {"b-r": "anna-review", "b-d": "anna-deploy", "b-o": "anna-old", "b-x": "ep-x"})

    def test_a_wrong_owner_id_refuses_and_writes_nothing(self):
        self._taken_login()
        before = self.tree()
        for bad in ("u-bob", "u-nobody", "b-r"):      # another person, no such user, a bot
            self.assertEqual(self.cli_all("--owner-id", bad), 2, bad)
        self.assertEqual((self.chat.writes, self.tree()), ([], before))

    def test_the_batch_stops_and_starts_the_units_once(self):
        """The local half of a batch runs with the bridge and the dispatcher stopped once and started again, as the single
        rename's does (the units are the real ones here, only the systemd calls are recorded)."""
        calls = []
        units = {"aimost-link.service": True, "aimost-dispatch.service": True}
        with mock.patch.object(botadmin, "_unit_active", lambda u: units.get(u, False)), \
                mock.patch.object(botadmin, "_unit_ctl", lambda action, unit: calls.append((action, unit))):
            self.all(apply=True)
        stops = [c for c in calls if c[0] == "stop"]
        starts = [c for c in calls if c[0] == "start"]
        self.assertEqual(sorted(u for _, u in stops), ["aimost-dispatch.service", "aimost-link.service"])
        self.assertEqual(sorted(u for _, u in starts), sorted(u for _, u in stops), "every stopped unit is started again")
        self.assertEqual(len(calls), 4, "once, not once per bot")
        self.assertLess(calls.index(stops[-1]), calls.index(starts[0]), "stopped before the local half, started after it")
        self.assertEqual(self.chat.login_of("b-r"), "pn-review")

    def test_a_local_batch_run_waits_for_the_one_under_way_too(self):
        """`--local --apply` moves inbox and asks: beside the button's unit (or another `--local`) it would move them twice."""
        with botadmin._batch_lock("ep"):
            before = self.tree()
            with self.assertRaises(botadmin.Refused) as e:
                self.all(apply=True, local=True)
            self.assertEqual(e.exception.code, 1)
            self.assertIn("under way", str(e.exception))
            self.assertEqual(self.tree().keys() - before.keys(), set())
        with botadmin._batch_lock("ep"):                         # released by the refused run: it is free again
            pass

    def test_two_runs_of_one_prefix_never_patch_in_parallel(self):
        with botadmin._batch_lock("ep"):                        # a run of the same prefix under way (another connection)
            before = self.tree()
            with self.assertRaises(botadmin.Refused) as e:
                self.all(apply=True)
            self.assertEqual(e.exception.code, 1)
            self.assertIn("under way", str(e.exception))
            self.assertEqual(self.chat.writes, [], "nothing patched")
            self.assertEqual(self.tree().keys() - before.keys(), set(), "the running one's lock file is not removed")
            self.assertTrue(botadmin._batch_path("ep").with_suffix(".lock").exists())
        self.assertTrue(botadmin._batch_path("ep").with_suffix(".lock").exists(),
                        "the file stays after the release: an unlink would let a waiter lock a dead inode")
        fd = os.open(botadmin._batch_path("ep").with_suffix(".lock"), os.O_RDWR)
        try:                                                    # closed here: Windows cannot remove an open file
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)      # and released: the flock went with the descriptor
            fcntl.flock(fd, fcntl.LOCK_UN)
        finally:
            os.close(fd)
        self.all(apply=True)
        self.assertEqual(self.chat.login_of("b-r"), "pn-review")

    def test_the_record_and_the_pairs_are_read_under_the_lock(self):
        """A run that read the batch before another finished it would patch it again: the reads follow the lock."""
        held = []
        real = botadmin._batch_record

        def spy(old, new):
            fd = os.open(botadmin._batch_path(old).with_suffix(".lock"), os.O_RDWR)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                held.append(False)
            except OSError:
                held.append(True)
            finally:
                os.close(fd)
            return real(old, new)
        with mock.patch.object(botadmin, "_batch_record", spy):
            self.all(apply=True)
            self.assertEqual(held, [True], "the record is read while this run holds the lock")
            before = len(self.chat.writes)
            self.assertIn("finished", self.all(apply=True))        # the second run finds the batch done, patches nothing
            self.assertEqual(len(self.chat.writes), before)

    def test_a_stale_owner_never_lets_the_batch_move_another_persons_bots(self):
        self.conn["OWNER"] = "ghost"                            # OWNER answers nobody; the admin token is not bob's
        before = self.logins()
        self.assertIn("@bob", self.refused_all(7, "ep", "bob"))
        self.assertEqual(self.logins(), before, "bob's bot @ep-x is never touched from this connection")

    def test_a_stale_owner_may_move_the_bots_of_the_admin_token_holder_or_the_remembered_owner(self):
        self.conn["OWNER"] = "ghost"
        self.chat.me_id = "u-bob"                               # the admin token is bob's own
        self.all("ep", "bob", apply=True)
        self.assertEqual(self.chat.login_of("b-x"), "bob-x")
        self.chat.me_id = "u-admin"
        linkctx.remember_owner(self.conn, "u-ann")              # "ghost" is the login the memory was made for
        self.chat.users["anna"] = self.chat.users.pop("ann")
        self.assertIn("@ep-review → @anna-review", self.all("ep", "anna"))

    def test_owner_id_accepts_only_a_real_id(self):
        self._taken_login()
        self.chat.me_id = "u-ann"                               # `me` answers the token holder: ann, whose login is anna
        self.assertEqual(self.cli_all("--owner-id", "me"), 2, "`me` is not an id")
        self.assertEqual(self.chat.writes, [])

    def test_owner_is_not_rewritten_while_it_answers(self):
        self.chat.users["ann-review"] = self.chat.users.pop("ep-review")
        self.all("ann", "pn", apply=True)
        self.assertIn("OWNER=ann\n", self.env_file.read_text())

    def test_new_prefix_of_someone_else_is_refused_with_7(self):
        self.assertEqual(self.refused_all(7, new="bob") and 7, 7)
        self.chat.add("pn-z", "b-z", "u-bob")
        self.assertIn("pn-z", self.refused_all(7))

    def test_role_named_with_prefix(self):
        for r in ("ep-review",):
            botadmin.write_secret(botadmin.token_path(self.conn, r), "tok-" + r)
            (self.tmp / "state" / "inbox" / f"{r}.jsonl").write_text('{"n":"x"}\n')
        self.env_file.write_text(self.ENV.replace("SESSIONS=x,", "SESSIONS=x,ep-review,"))
        stay = {k: v for k, v in self.tree().items() if "/deploy" in k or k.endswith("/deploy")}
        self.agents = [{"name": "ep-review", "status": "idle"}]
        self.assertIn("ep-review is live", self.refused_all(8))
        self.agents = []
        out = self.all(apply=True)
        self.assertEqual(botadmin.token_path(self.conn, "pn-review").read_text(), "tok-ep-review")
        self.assertFalse(botadmin.token_path(self.conn, "ep-review").exists())
        self.assertTrue((self.tmp / "state" / "inbox" / "pn-review.jsonl").is_file())
        self.assertIn("SESSIONS=x,pn-review,review,deploy", self.env_file.read_text())
        self.assertIn("/rename pn-review", out)
        self.assertEqual({k: v for k, v in self.tree().items() if "/deploy" in k or k.endswith("/deploy")}, stay,
                         "a role without the prefix keeps its files")

    def test_local_waits_for_every_token(self):
        before = self.tree()
        with self.assertRaises(botadmin.Refused) as e:
            self.all(api=None, apply=True, local=True)        # the tokens still answer the old logins
        self.assertEqual(e.exception.code, 3)
        self.assertIn("still answers @ep-", str(e.exception))
        self.chat.users["pn-deploy"] = self.chat.users.pop("ep-deploy")     # one of two done: still refused
        with self.assertRaises(botadmin.Refused) as e:
            self.all(api=None, apply=True, local=True)
        self.assertIn("@ep-review", str(e.exception))
        self.me_ok = OSError("down")
        with self.assertRaises(botadmin.Refused) as e:
            self.all(api=None, apply=True, local=True)
        self.assertEqual(e.exception.code, 3)
        self.assertEqual(self.tree(), before, "the local state never runs ahead of the server")
        self.me_ok = True
        self.chat.users["pn-review"] = self.chat.users.pop("ep-review")
        self.chat.users["pn-old"] = self.chat.users.pop("ep-old")
        out = self.all(api=None, apply=True, local=True)
        self.assertEqual(self.chat.writes, [], "--local touches nothing on the server")
        self.assertIn("@pn-deploy — taken as renamed by this batch", out, "without a record the guess is named")
        self.assertIn("BOT_OWNERS=pn:ann", self.env_file.read_text())
        self.assertIn("BOT_SERVICE=pn-deploy,ep-hook", self.env_file.read_text())
        self.assertIn("OWNER=ann\n", self.env_file.read_text())
        self.assertIn("name unchanged", out)

    def test_nothing_is_held_for_the_old_prefix(self):
        self.all(apply=True)
        left = [k for k in self.tree() if "prefix-ep" in k or "hold" in k or "held-prefix" in k]
        self.assertEqual(left, [])
        self.assertEqual(sorted(p.name for p in (self.tmp / "state").iterdir() if "ep" in p.name.split("-")[0]
                                and p.name != "inbox"), [])

    def test_cli_usage_and_exit_codes(self):
        argv = ["--via", "probe"]
        with mock.patch.dict(os.environ, {"AIMOST_ADMIN_TOKEN": "adm"}), \
                mock.patch.object(cli_bot.mattermost, "api") as api:
            api.side_effect = lambda conn, m, p, b=None, token=None: self.chat(m, p, b)
            self.assertEqual(cli_bot.main(["rename", "--all", "ep", "pn", "--shared"] + argv), 2)
            self.assertEqual(cli_bot.main(["rename", "--all", "ep", "pn", "--prefix", "x"] + argv), 2)
            self.assertEqual(cli_bot.main(["rename", "--all", "ep"] + argv), 2)
            self.assertEqual(cli_bot.main(["rename", "--all", "ep", "bob", "--apply"] + argv), 7)
            self.assertEqual(self.chat.writes, [])
            self.assertEqual(cli_bot.main(["rename", "--all", "ep", "pn", "--apply"] + argv), 0)
        self.assertEqual(self.logins()["b-r"], "pn-review")

    def test_a_single_rename_never_changes_a_prefix(self):
        self.assertEqual(botadmin.rename_names(self.conn, "review", "pn-review", False, "ep"), ("ep-review", "ep-pn-review"))
        with mock.patch.object(botadmin, "rename") as single:
            single.return_value = "ok"
            with mock.patch.dict(os.environ, {"AIMOST_ADMIN_TOKEN": "adm"}):
                cli_bot.main(["rename", "review", "pn-review", "--prefix", "ep", "--via", "probe"])
        self.assertEqual(self.chat.writes, [])
        self.assertNotIn("rename_all", [c[0] for c in single.mock_calls])
