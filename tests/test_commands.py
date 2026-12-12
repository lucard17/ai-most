"""Slash commands (commands spec): registry, roles, built-in edge commands, command posts — offline; heartbeat (status spec)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import time
import types
import urllib.parse
from unittest.mock import patch

import test_admin
from fakemm import FakeMM
from helpers import IsolatedTest

from aimost import commands, edgecmds, heartbeat, hours, paths
from aimost.names import P
from aimost import edge as edgemod
from aimost import link as linkmod

H = 3600


class Base(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.mm = FakeMM()
        self.mm.user("UO", "owner")
        self.mm.user("UC", "colleague")
        self.mm.user("BD", "owner-deployer", bot=True, owner="UO")
        self.mm.user("BV", "owner-devops", bot=True, owner="UO")
        self.mm.user("BX", "other-bot", bot=True, owner="UC")
        self.lines = []
        self.e = edgemod.Edge(env={"EDGE_BOT_TOKEN": "t", "EDGE_SECRET": "s3", "EDGE_PUBLIC": "edge:1",
                                   "EDGE_KEYS_FILE": str(self.tmp / "keys.json")}, call=self.mm.call,
                              log=self.lines.append)

    def run_cmd(self, name, user, text, **extra):
        form = {"user_id": user, "user_name": self.mm.users.get(user, {}).get("username", ""), "team_id": "T",
                "channel_id": "CH", "text": text, **extra}
        code, r = self.e.handle(f"/{name}?k={self.e.slash_key(name)}", urllib.parse.urlencode(form).encode())
        self.assertEqual((code, r.get("response_type")), (200, "ephemeral"))
        return r["text"]

    def beat(self, uid, state="idle", unread=0, age_s=10, role=None, last_turn=None):
        now_ms = int((time.time() - age_s) * 1000)
        self.mm.prefs[(uid, heartbeat.CATEGORY)] = {heartbeat.NAME: heartbeat.value(
            role or self.mm.users[uid]["username"], state, unread, last_turn, now_ms=now_ms)}


class Registry(Base):
    def test_declaration_rules(self):
        with self.assertRaises(ValueError):
            commands.Command("x", "", "edge", "h")                          # edge without handler
        with self.assertRaises(ValueError):
            commands.Command("x", "", "bridge", "h", handler=lambda c: "")  # bridge with handler
        with self.assertRaises(ValueError):
            commands.Command("x", "", "nowhere", "h")
        with self.assertRaises(ValueError):
            commands.Command("x", "", "session", "h", who=("admin",))
        with self.assertRaises(ValueError):
            commands.register(commands.Command("agent", "who", "session", "dup"))
        with self.assertRaises(ValueError):
            commands.register(commands.Command("unfollow", "more", "session", "a trigger with own args"))

    def test_v1_commands(self):
        got = {(n, s): c.kind for n in commands.names() for s, c in commands.subcommands(n).items()}
        self.assertEqual(got, {("unfollow", ""): "edge", ("bot-token", ""): "edge", ("agent", "status"): "edge",
                               ("agent", "who"): "edge", ("agent", "waiting"): "bridge", ("agent", "mute"): "bridge",
                               ("agent", "follow"): "bridge", ("agent", "mode"): "bridge", ("agent", "hours"): "bridge",
                               ("agent", "ask"): "session", ("agent", "card"): "edge", ("agent", "edge"): "edge",
                               ("agent", "remind"): "bridge", ("agent", "reminders"): "bridge", ("bot", "add"): "edge", ("bot", "prefix"): "edge",
                               ("bot", "rename"): "edge",
                               ("user", "invite"): "edge", ("post", "delete"): "edge", ("post", "expire"): "edge",
                               ("post", "purge"): "edge", ("merge", ""): "bridge"})

    def test_help_lists_only_what_the_caller_may_use(self):
        self.mm.user("UH", "nobots")
        person = self.run_cmd("agent", "UH", "help")
        self.assertIn("/agent ask", person)
        self.assertNotIn("/agent status", person)
        self.assertNotIn("/agent mute", person)
        owner = self.run_cmd("agent", "UO", "help")
        for sub in ("status", "who", "waiting", "mute", "follow", "hours", "ask"):
            self.assertIn(f"/agent {sub}", owner)
        self.assertIn("Unknown subcommand `nope`", self.run_cmd("agent", "UO", "nope"))

    def test_agent_card_is_for_bots_only(self):
        self.mm.user("UH", "nobots")
        self.assertEqual(commands.subcommands("agent")["card"].who, ("peer",))
        for uid in ("UH", "UO"):
            self.assertNotIn("/agent card", self.run_cmd("agent", uid, "help"), "a person's help does not list it")
        self.assertIn("is not open to you", self.run_cmd("agent", "UO", "card SOMEPOST"))
        self.assertEqual(self.mm.requests("POST", r"^/posts$"), [], "no card")

    def test_agent_edge_is_for_bots_only(self):
        """(commands: "/agent edge tells a bot the edge's version and props prefix")"""
        from aimost import __version__, names
        self.mm.user("UH", "nobots")
        self.assertEqual(commands.subcommands("agent")["edge"].who, ("peer",))
        for uid in ("UH", "UO"):
            self.assertNotIn("/agent edge", self.run_cmd("agent", uid, "help"), "a person's help does not list it")
            self.assertIn("is not open to you", self.run_cmd("agent", uid, "edge"))
        self.assertEqual(self.run_cmd("agent", "BD", "edge"), f"edge {__version__} prefix {names.PREFIX}")
        self.assertEqual(self.mm.requests("POST", r"^/posts"), [], "no post is written")

    def test_registration_urls_are_keyed(self):
        regs = {r["trigger"]: r for r in commands.registration("edge:1", "sl4sh", "T")}
        self.assertEqual(sorted(regs), ["agent", "bot", "bot-token", "merge", "post", "unfollow", "user"])
        self.assertEqual(regs["agent"]["url"], f"http://edge:1/agent?k={commands.slash_key('sl4sh', 'agent')}")
        self.assertEqual(regs["agent"]["method"], "P")
        self.assertEqual(self.e.handle("/agent?k=" + commands.slash_key("other", "agent"), b"user_id=UO")[0], 403)

    def test_sign_verify(self):
        p = {"name": "agent", "sub": "mute", "args": ["deployer"], "caller": {"id": "UO"}}
        p["sig"] = commands.sign(p, "k")
        self.assertTrue(commands.verify(p, "k"))
        self.assertFalse(commands.verify(dict(p, args=["devops"]), "k"))
        self.assertFalse(commands.verify(p, "other"))
        self.assertFalse(commands.verify(p, ""))

    def test_parse_quotes(self):
        self.assertEqual(commands.parse('ask deployer "deploy now"'), ["ask", "deployer", "deploy now"])
        self.assertEqual(commands.parse('ask deployer "unbalanced'), ["ask", "deployer", '"unbalanced'])


class RegisterCli(IsolatedTest):
    """``aimost commands register`` without --create: what it prints must be honest about the team id."""

    def run_register(self, argv, **env):
        from aimost import cli_commands
        changes = {"EDGE_SLASH_SECRET": "sl4sh-secret-value-0123456789ab", "EDGE_SECRET": None,
                   "EDGE_PUBLIC": None, "AIMOST_MM_TOKEN": None, "AIMOST_MM_URL": None, **env}
        out, err = io.StringIO(), io.StringIO()
        with patch.dict(os.environ, {k: v for k, v in changes.items() if v is not None}, clear=False), \
             contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            for k, v in changes.items():   # patch.dict cannot delete keys; popped inside are restored on exit
                if v is None:
                    os.environ.pop(k, None)
            code = cli_commands.main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_public_flag_without_edge_public_env(self):
        code, out, err = self.run_register(["register", "--team", "acme", "--public", "edge.example:8770"])
        self.assertEqual(code, 0, err)
        regs = {r["trigger"]: r for r in json.loads(out)}
        key = commands.slash_key("sl4sh-secret-value-0123456789ab", "agent")
        self.assertEqual(regs["agent"]["url"], f"http://edge.example:8770/agent?k={key}")

    def test_the_user_trigger_is_printed(self):
        code, out, err = self.run_register(["register", "--team", "acme", "--public", "edge:1"])
        self.assertEqual(code, 0, err)
        regs = {r["trigger"]: r for r in json.loads(out)}
        self.assertIn("user", regs, "the chat server learns the trigger from `aimost commands register`")
        self.assertEqual(regs["user"]["url"], "http://edge:1/user?k=" + commands.slash_key(
            "sl4sh-secret-value-0123456789ab", "user"))
        self.assertIn("invite", regs["user"]["auto_complete_hint"])

    def test_print_mode_marks_the_unresolved_team_id(self):
        code, out, err = self.run_register(["register", "--team", "acme", "--public", "edge:1"])
        self.assertEqual(code, 0, err)
        self.assertTrue(all(r["team_id"] == "acme" for r in json.loads(out)))
        self.assertIn("team id", err)

    def test_print_mode_resolves_team_id_when_a_token_is_given(self):
        def fake_api(conn, method, path, body=None):
            self.assertEqual((method, path), ("GET", "/teams/name/acme"))
            return {"id": "TEAMID26CHARS0000000000AA"}
        with patch("aimost.mattermost.api", side_effect=fake_api):
            code, out, err = self.run_register(["register", "--team", "acme", "--public", "edge:1",
                                                "--url", "http://mm"], AIMOST_MM_TOKEN="tok")
        self.assertEqual(code, 0, err)
        self.assertTrue(all(r["team_id"] == "TEAMID26CHARS0000000000AA" for r in json.loads(out)))
        self.assertNotIn("team id", err)


class Authority(Base):
    def test_role_is_checked_before_the_handler(self):
        self.beat("BX", age_s=5)
        out = self.run_cmd("agent", "UO", "mute other-bot")
        self.assertIn("not open to you (you are person here)", out)
        self.assertEqual(self.mm.requests("POST", "^/posts$"), [], "no command post for a refused caller")
        self.assertIn("not open to you (you are peer here)", self.run_cmd("agent", "BD", "who"))
        self.assertEqual(self.run_cmd("agent", "nobody", "who"), "Unknown caller — refused.")

    def test_colleague_session_command_carries_the_caller(self):
        self.beat("BD", age_s=5)
        out = self.run_cmd("agent", "UC", 'ask owner-deployer "deploy now"')
        self.assertEqual(out, "Sent to @owner-deployer.")
        post = self.mm.posts["new1"]
        cmd = post["props"]["aimost_command"]
        self.assertEqual((cmd["sub"], cmd["args"], cmd["caller"]), ("ask", ["owner-deployer", "deploy now"],
                                                                   {"id": "UC", "username": "colleague"}))
        self.assertEqual(post["channel_id"], "dm-BD-UC", "in the caller's DM with the target bot")
        self.assertTrue(commands.verify(cmd, "s3"), "signed with the bot owner's key")
        self.assertNotIn("role", cmd, "the bridge resolves the sender role itself")

    def test_usage_and_unknown_role(self):
        self.assertEqual(self.run_cmd("agent", "UO", "ask deployer"), 'Usage: `/agent ask <role> "<text>"`')
        self.assertEqual(self.run_cmd("agent", "UO", "mute"), "Usage: `/agent mute <role>`")
        self.assertEqual(self.run_cmd("agent", "UO", "mute nobody"), "No bot for role `nobody`.")


class CommandPosts(Base):
    def test_role_by_prefix_and_owner_key(self):
        self.e.master = "m4ster"
        self.e.keys_file.write_text(json.dumps({"k1": {"owner_id": "UO", "gen": 2}}))
        self.beat("BD", age_s=5)
        self.assertEqual(self.run_cmd("agent", "UO", "mute deployer", root_id="R1"), "Sent to @owner-deployer.")
        cmd = self.mm.posts["new1"]["props"]["aimost_command"]
        self.assertEqual((cmd["kid"], cmd["root_id"], cmd["bot"]), ("k1", "R1", "BD"))
        self.assertTrue(commands.verify(cmd, self.e.key_for("k1", 2)))
        self.assertFalse(commands.verify(cmd, "s3"))

    def test_bridge_offline(self):
        self.beat("BD", age_s=10 * 60)
        out = self.run_cmd("agent", "UO", "follow deployer")
        self.assertTrue(out.startswith("Bridge offline since "), out)
        self.assertIn("will deliver to @owner-deployer when it is back", out)
        self.assertIn("aimost_command", self.mm.posts["new1"]["props"], "the command post stays")
        self.assertIn("never seen", self.run_cmd("agent", "UO", "follow devops"))

    def test_waiting_goes_to_the_freshest_bot(self):
        self.beat("BD", age_s=100)
        self.beat("BV", age_s=5)
        self.assertEqual(self.run_cmd("agent", "UO", "waiting"), "Sent to @owner-devops.")

    def test_no_key_for_that_owner(self):
        self.e.owner_login = "colleague"           # the shared key belongs to another owner
        self.beat("BD", age_s=5)
        self.assertIn("has no button key", self.run_cmd("agent", "UO", "mute deployer"))
        self.assertEqual(self.mm.requests("POST", "^/posts$"), [])


class StatusWho(Base):
    def test_fresh_heartbeat(self):
        lt = int((time.time() - 120) * 1000)
        self.beat("BD", "running", unread=2, age_s=30, role="deployer", last_turn=lt)
        self.beat("BV", "idle", age_s=40, role="devops")
        out = self.run_cmd("agent", "UO", "status deployer")
        self.assertIn("@owner-deployer (deployer) — running · unread 2 · last turn "
                      + commands._when(lt), out)          # "HH:MM" today, with the date otherwise (near midnight)
        self.assertIn("_data 30 s old_", out)
        self.assertNotIn("owner-devops", out)
        who = self.run_cmd("agent", "UO", "who")
        self.assertIn("@owner-devops (devops) — idle · unread 0", who)
        self.assertIn("@owner-deployer", who)
        self.assertNotIn("other-bot", who)
        self.assertEqual(self.run_cmd("agent", "UO", "status"), who)

    def test_renamed_bot(self):
        """@owner-ext-ai became @owner-ai-delegate (same id): the status answers for the role's new name (status spec,
        "Status and the directory follow a rename")."""
        self.mm.user("BR", "owner-ext-ai", bot=True, owner="UO")
        self.beat("BR", "running", unread=1, age_s=20, role="ext-ai")
        self.assertIn("@owner-ext-ai (ext-ai) — running", self.run_cmd("agent", "UO", "status ext-ai"))
        self.mm.users["BR"]["username"] = "owner-ai-delegate"          # the server renamed the bot in place
        # before the bridge restart the heartbeat still names the old role: the new name is found by the login
        out = self.run_cmd("agent", "UO", "status ai-delegate")
        self.assertIn("@owner-ai-delegate (ext-ai) — running · unread 1", out)
        self.beat("BR", "running", unread=1, age_s=5, role="ai-delegate")    # the first write after the restart
        out = self.run_cmd("agent", "UO", "status ai-delegate")
        self.assertIn("- @owner-ai-delegate (ai-delegate) — running · unread 1", out, "the row under the new login, new role")
        self.assertNotIn("ext-ai", out)
        self.assertEqual(self.run_cmd("agent", "UO", "status owner-ai-delegate"), out, "by the full login as well")
        self.assertEqual(self.run_cmd("agent", "UO", "status ext-ai"), "No bot for role `ext-ai`.")
        who = self.run_cmd("agent", "UO", "who")
        self.assertIn("@owner-ai-delegate", who)
        self.assertNotIn("owner-ext-ai", who)
        self.assertEqual(self.run_cmd("agent", "UC", "status owner-ai-delegate"), "@owner-ai-delegate is not your bot.",
                         "still the owner's, nobody else's")

    def test_machine_off(self):
        at = time.time() - 2 * H
        self.beat("BD", "running", age_s=2 * H)
        self.beat("BV", "idle", age_s=3 * H)
        out = self.run_cmd("agent", "UO", "who")
        self.assertTrue(out.startswith("Bridge offline since " + commands._when(int(at * 1000))), out)
        self.assertIn("@owner-deployer — running", out)
        self.assertIn("@owner-devops — idle", out)

    def test_offline_after_three_minutes(self):
        self.beat("BD", "idle", age_s=heartbeat.STALE_S - 20)
        self.assertNotIn("offline", self.run_cmd("agent", "UO", "status deployer"))
        self.beat("BD", "idle", age_s=heartbeat.STALE_S + 60)
        self.assertIn("Bridge offline since", self.run_cmd("agent", "UO", "status deployer"))

    def test_not_your_bot_and_no_bots(self):
        self.assertEqual(self.run_cmd("agent", "UC", "status owner-deployer"), "@owner-deployer is not your bot.",
                         "a colleague with own bots is owner only of those")
        self.mm.user("UN", "nobots")
        self.assertIn("not open to you (you are person here)", self.run_cmd("agent", "UN", "who"))
        self.assertIn("no heartbeat yet", self.run_cmd("agent", "UO", "who"))


class Heartbeat(IsolatedTest):
    def test_value_parse_age(self):
        hb = heartbeat.parse(heartbeat.value("deployer", "waiting", 3, 1000, now_ms=5000))
        self.assertEqual(hb, {"seen": 5000, "role": "deployer", "state": "waiting", "unread": 3, "last_turn": 1000,
                              "hours": None, "tz": None, "confirmers": []})
        self.assertEqual(heartbeat.age_s(hb, now=15), 10)
        hb = heartbeat.parse(heartbeat.value("deployer", "idle", now_ms=5000, confirmers=["UB", "UA"]))
        self.assertEqual(hb["confirmers"], ["UA", "UB"], "whom the edge routes a /merge naming the role from")
        self.assertFalse(heartbeat.offline(hb, now=5 + heartbeat.STALE_S))
        self.assertTrue(heartbeat.offline(hb, now=6 + heartbeat.STALE_S))
        self.assertTrue(heartbeat.offline(None))
        for bad in (None, "", "x", "[1]", '{"seen": "x"}', '{"role": "r"}'):
            self.assertIsNone(heartbeat.parse(bad), bad)
        self.assertEqual(heartbeat.parse('{"seen": 1}')["state"], "?")
        with self.assertRaises(ValueError):
            heartbeat.value("r", "sleeping")

    def test_hours_and_tz_round_trip(self):
        h = {"open": False, "next_open": 900000, "until": None}
        hb = heartbeat.parse(heartbeat.value("r", "idle", now_ms=5, hours=h, tz=180))
        self.assertEqual(hb["hours"], h)
        self.assertEqual(hb["tz"], 180, "the owner's UTC offset in minutes")
        # an older bridge writes neither — parse reads that as always open, offset unknown
        old = heartbeat.parse('{"seen": 5, "role": "r", "state": "idle"}')
        self.assertIsNone(old["hours"])
        self.assertIsNone(old["tz"])
        self.assertIsNone(heartbeat.parse('{"seen": 5, "hours": 7, "tz": "x"}')["hours"], "a wrong shape is absent")

    def test_fetch(self):
        mm = FakeMM()
        self.assertIsNone(heartbeat.fetch(mm.call, "B"), "never written")
        mm.prefs[("B", heartbeat.CATEGORY)] = {heartbeat.NAME: heartbeat.value("r", "idle", now_ms=7)}
        self.assertEqual(heartbeat.fetch(mm.call, "B")["seen"], 7)


class Hours(Base):
    """/agent hours (bot-hours spec): the edge gate, then the bridge handler on a stub link."""

    def test_edge_gate(self):
        self.mm.user("UH", "nobots")
        self.beat("BD")                                            # the freshest bot carries the command post
        self.beat("BV", age_s=500)
        self.assertEqual(self.run_cmd("agent", "UO", "hours"), "Sent to @owner-deployer.")
        self.assertIn("not open to you", self.run_cmd("agent", "UH", "hours off"))

    def test_report_off_on(self):
        closed = hours.DAYS[(time.localtime().tm_wday + 1) % 7] + " 00-23"   # opens tomorrow
        x = types.SimpleNamespace(c={"NAME": "stub", "HOURS": closed}, bots={"review": "t", "rly": "t"}, relay="rly")
        out = linkmod._hours(x, "review", {"args": []}, "owner")
        self.assertIn("review: closed until", out)
        self.assertNotIn("rly:", out, "the relay is not a role")
        out = linkmod._hours(x, "review", {"args": ["off", "2h"]}, "owner")
        self.assertTrue(out.startswith("review: no schedule until "), out)
        self.assertIsNotNone(hours.exception_until(paths.state_dir(), "review"))
        self.assertIn("review: no schedule until", linkmod._hours(x, "review", {"args": []}, "owner"))
        self.assertEqual(linkmod._hours(x, "review", {"args": ["on"]}, "owner"), "review: schedule restored")
        self.assertIn("closed until", linkmod._hours(x, "review", {"args": []}, "owner"))
        self.assertIn("not on your bridge", linkmod._hours(x, "review", {"args": ["elsewhere", "off"]}, "owner"))
        self.assertIn("a term", linkmod._hours(x, "review", {"args": ["off", "tomorrow"]}, "owner"))


class Unfollow(Base):
    def setUp(self):
        super().setUp()
        now = time.time() * 1000
        hms = H * 1000

        def t(tid, by, last, mentions=0):
            return {"id": tid, "post": {"user_id": by, "create_at": now - 9 * hms}, "last_reply_at": last,
                    "unread_mentions": mentions}
        self.mm.threads["UC"] = [t("t_old", "BD", now - 3 * hms), t("t_fresh", "BD", now - 1 * hms),
                                 t("t_mention", "BD", now - 5 * hms, 1), t("t_human", "UO", now - 5 * hms),
                                 t("t_other", "BV", now - 5 * hms), t("t_broken", "BD", 0)]
        self.mm.fail[r"threads/t_broken/following"] = 500

    def unfollowed(self):
        return sorted(r[1].split("/")[-2] for r in self.mm.requests("DELETE") if "t_broken" not in r[1])

    def test_commands_and_sweep(self):
        self.assertIn("is not a bot", self.run_cmd("unfollow", "UC", "@owner"))
        self.assertEqual(self.mm.prefs, {})
        self.assertIn("out of bounds", self.run_cmd("unfollow", "UC", "@owner-deployer 10m"))
        self.assertTrue(self.run_cmd("unfollow", "UC", "@owner-deployer 2h").startswith("On:"))
        self.assertEqual(json.loads(self.mm.prefs[("UC", "aimost_unfollow")]["BD"]), {"hours": 2.0})
        self.assertIn("UC", self.mm.prefs[("uEDGE", "aimost_unfollow_users")])
        self.assertIn("@owner-deployer — after 2 h of quiet", self.run_cmd("unfollow", "UC", ""))
        self.assertIn("No unfollows", self.run_cmd("unfollow", "UC", "list"))
        edgecmds.unfollow_sweep(self.e)
        self.assertEqual(self.unfollowed(), ["t_old"])
        self.assertTrue(any("t_broken" in ln for ln in self.lines), "a failing thread is logged, the sweep goes on")
        self.assertIn("@owner-deployer · https://chat.example/team-T/pl/t_old", self.run_cmd("unfollow", "UC", "list"))
        self.assertIn("is off", self.run_cmd("unfollow", "UC", "@owner-deployer off"))
        self.assertNotIn("UC", self.mm.prefs[("uEDGE", "aimost_unfollow_users")])
        self.mm.log.clear()
        edgecmds.unfollow_sweep(self.e)
        self.assertEqual(self.unfollowed(), [])

    def test_hours(self):
        self.assertEqual(edgecmds.parse_hours("30m"), 0.5)
        self.assertEqual(edgecmds.parse_hours("1d"), 24)
        self.assertEqual(edgecmds.parse_hours("1,5"), 1.5)
        self.assertIsNone(edgecmds.parse_hours("soon"))


class BotToken(Base):
    def test_owner_only_and_never_logged(self):
        self.assertIn("only they issue", self.run_cmd("bot-token", "UC", "owner-deployer"))
        self.mm.bots["BV"] = None
        self.assertIn("no human owner", self.run_cmd("bot-token", "UO", "owner-devops"))
        self.assertIn("is not a bot", self.run_cmd("bot-token", "UO", "colleague"))
        out = self.run_cmd("bot-token", "UO", "owner-deployer")
        self.assertIn("```\nTOKEN-VALUE\n```", out)
        self.assertFalse(any("TOKEN-VALUE" in ln for ln in self.lines))
        self.assertTrue(any("id TID" in ln for ln in self.lines))
        self.assertNotIn("EDGE_KEY_ID", out, "no EDGE_MASTER — no key offered")

    def test_bot_callers_and_bot_owners_refused(self):
        self.assertIn("not open to you (you are peer here)", self.run_cmd("bot-token", "BD", "owner-deployer"))
        self.mm.user("BB", "bot-owned-bot", bot=True, owner="BD")
        self.assertIn("no human owner", self.run_cmd("bot-token", "UO", "bot-owned-bot"))

    def test_revoke_walks_all_pages(self):
        self.mm.tokens["BD"] = [f"t{i}" for i in range(205)]
        self.assertIn("revoked: 205", self.run_cmd("bot-token", "UO", "owner-deployer revoke"))
        self.assertEqual(len(self.mm.requests("POST", "/users/tokens/revoke")), 205)
        self.assertTrue(any("revoked 205 of 205" in ln for ln in self.lines))
        self.assertIn("only they issue", self.run_cmd("bot-token", "UC", "owner-deployer revoke"))


if __name__ == "__main__":
    import unittest
    unittest.main()


class Mode(IsolatedTest):
    """`/agent mode <role> [cli|chat|auto]` — the bridge side (commands spec: the owner sets a session's mode from chat).
    Who may call it is the core's check, as for every bridge command (test_link: test_command_closed_to_the_caller)."""

    def run_mode(self, *args, agents=()):
        """`agents` are the rows of the `claude` adapter's `sessions()`: the group 2 function reads them."""
        from aimost import link
        self.shadow_claude(f"def sessions():\n    return {list(agents)!r}\n")
        return link.BRIDGE_COMMANDS[("agent", "mode")](None, "workbench", {"args": ["workbench", *args]}, "owner")

    def test_away_from_the_laptop(self):
        from aimost import inbox
        out = self.run_mode("chat")
        self.assertIn("workbench: chat (since", out)
        self.assertIn("questions in chat", out)
        self.assertEqual(inbox.mode_of("workbench")[0], "chat")
        self.assertIn("workbench: auto \u2192 ", self.run_mode("auto"))

    def test_show_and_bad_value(self):
        self.assertIn("workbench: auto \u2192 cli (default)", self.run_mode())
        self.assertIn("mode is cli, chat or auto", self.run_mode("phone"))

    def test_background_never_cli(self):
        from aimost import inbox
        out = self.run_mode("cli", agents=[{"name": "workbench", "background": True, "status": "idle"}])
        self.assertIn("refused", out)
        self.assertNotEqual(inbox.mode_of("workbench")[1][:5], "label")

    BG = [{"name": "workbench", "background": True, "status": "idle"}]

    def test_a_refusal_leaves_the_label_alone(self):
        from aimost import inbox
        inbox.set_mode("workbench", "chat")
        self.assertIn("refused", self.run_mode("cli", agents=self.BG))
        self.assertEqual(inbox.mode_of("workbench")[0], "chat")

    def test_a_closed_background_session_is_not_refused(self):
        from aimost import inbox
        out = self.run_mode("cli", agents=[])   # a finished session has no row
        self.assertNotIn("refused", out)
        mode, src = inbox.mode_of("workbench")
        self.assertEqual((mode, src[:5]), ("cli", "label"))

    def test_chat_and_auto_are_never_refused(self):
        for value in ("chat", "auto"):
            self.assertNotIn("refused", self.run_mode(value, agents=self.BG))

    def test_the_raw_kind_is_not_the_row(self):
        out = self.run_mode("cli", agents=[{"name": "workbench", "kind": "background", "status": "idle",
                                            "background": False}])
        self.assertNotIn("refused", out)

    def test_both_doors_give_the_same_reason(self):
        out = self.run_mode("cli", agents=self.BG)
        r = self.aimost("inbox", "mode", "workbench", "cli", env=self.shadow_claude(
            f"def sessions():\n    return {self.BG!r}\n"))
        self.assertEqual(r.returncode, 3, r.stderr)
        self.assertEqual(r.stderr.strip(), out)


class Remind(Base):
    """reminders spec, "Reminders from the chat": the edge lets the owner and a person (a co-owner is a person to the
    edge) through, the bridge keeps it for the owner and the role's co-owners only."""

    def link(self):
        return types.SimpleNamespace(name="it", c={"NAME": "it"}, bots={"deployer": "t", "rly": "t"}, relay="rly",
                                     role=lambda uid, who=None: "owner" if uid in ("UO", "UC") else "person")

    def run_bridge(self, sub, args, caller=("UO", "owner"), crole="owner", root=""):
        return linkmod.BRIDGE_COMMANDS[("agent", sub)](self.link(), "deployer", {
            "args": args, "caller": {"id": caller[0], "username": caller[1]}, "root_id": root}, crole)

    def test_the_edge_sends_it_to_the_roles_bot(self):
        self.beat("BD", age_s=5)
        self.assertEqual(self.run_cmd("agent", "UO", "remind deployer 08:40 window list"), "Sent to @owner-deployer.")
        cmd = self.mm.posts["new1"]["props"]["aimost_command"]
        self.assertEqual((cmd["sub"], cmd["args"], cmd["bot"]), ("remind", ["deployer", "08:40", "window", "list"], "BD"))
        self.assertEqual(self.run_cmd("agent", "UO", "remind rm deployer a1b2c3"), "Sent to @owner-deployer.")
        self.assertEqual(self.run_cmd("agent", "UC", "remind owner-deployer 08:40 x"), "Sent to @owner-deployer.",
                         "a co-owner is a person to the edge; the bridge decides")
        self.assertEqual(self.run_cmd("agent", "UO", "reminders deployer"), "Sent to @owner-deployer.")
        self.assertIn("not open to you", self.run_cmd("agent", "BX", "remind owner-deployer 08:40 x"))
        self.assertEqual(self.run_cmd("agent", "UO", "remind deployer"), "Usage: `/agent remind <role> <when> <text> | rm <role> <id>`")

    def test_the_owner_sets_and_lists(self):
        from aimost import reminders
        out = self.run_bridge("remind", ["deployer", "08:40", "window", "list"])
        self.assertIn("next", out)
        (r,) = reminders.items("deployer")
        self.assertEqual((r["text"], r["setter"], r["weight"]), ("window list", "owner", "owner"))
        listing = self.run_bridge("reminders", ["deployer"])
        self.assertIn(r["id"], listing)
        self.assertIn("window list", listing)
        self.assertIn("deployer", self.run_bridge("reminders", []), "without a role: every role of the bridge")
        self.assertIn("removed", self.run_bridge("remind", ["rm", "deployer", r["id"]]))
        self.assertEqual(reminders.items("deployer"), [])
        self.assertIn("HH:MM", self.run_bridge("remind", ["deployer", "tomorrow", "x"]))

    def test_a_co_owner_sets_one_in_a_thread(self):
        from aimost import reminders
        self.run_bridge("remind", ["deployer", "*/30 10-19 * * 1-5", "check"], caller=("UC", "colleague"), root="r" * 26)
        (r,) = reminders.items("deployer")
        self.assertEqual((r["setter"], r["weight"], r["via"], r["thread"]), ("colleague", "owner", "it", "r" * 26))

    def test_anyone_else_is_refused(self):
        from aimost import reminders
        for crole in ("person", "peer"):
            self.assertIn("only the owner", self.run_bridge("remind", ["deployer", "08:40", "x"], crole=crole))
            self.assertIn("only the owner", self.run_bridge("reminders", ["deployer"], crole=crole))
        self.assertEqual(reminders.items("deployer"), [])


class Merge(Base):
    """/merge (commands spec, "/merge allows one merge request to a role"): the edge side — the forms of the merge
    request, the bot the command post goes to, the usage."""

    USAGE = "Usage: `/merge <repo>!<N>|<repo>#<N> [<role>]`"

    def setUp(self):
        super().setUp()
        self.mm.user("UF", "friend")                                   # a confirmer with no bots of their own
        self.mm.kinds["CH"] = "O"
        self.beat("BD", age_s=100)
        self.beat("BV", age_s=5)                                       # the owner's freshest bot
        self.mm.post("R1", "BD", message="merge #230?", channel="CH")
        self.mm.post("R2", "uEDGE", message="Confirm: merge", channel="CH",
                     props={P("card"): {"kind": "confirm", "requester": "BD", "id": "a1b2c3d4"}})
        self.mm.post("R3", "UC", message="lunch?", channel="CH")

    def sent(self):
        return [p for p in self.mm.posts.values() if P("command") in (p.get("props") or {})]

    def test_the_forms_of_a_ref(self):
        for ref in ("ai-most#230", "ai-most!230", "web.app_2!7"):
            self.assertEqual(self.run_cmd("merge", "UO", f"{ref} deployer"), "Sent to @owner-deployer.", ref)
            cmd = self.sent()[-1]["props"][P("command")]
            self.assertEqual((cmd["name"], cmd["sub"], cmd["args"], cmd["bot"]), ("merge", "", [ref, "deployer"], "BD"))
        n = len(self.sent())
        for text in ("230 deployer", "o/ai-most#230 deployer", "ai-most#x deployer", "ai-most deployer", "",
                     "ai-most#230 deployer extra", "#230 deployer"):
            out = self.run_cmd("merge", "UO", text)
            self.assertTrue(out.startswith(self.USAGE), (text, out))
        self.assertEqual(len(self.sent()), n, "a malformed command writes nothing")

    def test_the_role_from_the_thread(self):
        self.assertEqual(self.run_cmd("merge", "UO", "ai-most#230", root_id="R1"), "Sent to @owner-deployer.",
                         "the bot that asked in the thread, not the freshest bot")
        self.assertEqual(self.sent()[-1]["props"][P("command")]["bot"], "BD")
        self.assertEqual(self.run_cmd("merge", "UO", "ai-most#230", root_id="R2"), "Sent to @owner-deployer.",
                         "a card the bot requested is its thread too")
        self.assertEqual(self.sent()[-1]["props"][P("command")]["root_id"], "R2")

    def test_a_command_without_a_role_outside_a_thread(self):
        for root in ("", "R3", "NOPE"):
            out = self.run_cmd("merge", "UO", "ai-most#230", root_id=root)
            self.assertTrue(out.startswith(self.USAGE), (root, out))
            self.assertIn("<role>", out)
        self.assertEqual(self.sent(), [], "nothing written")

    def test_a_card_of_another_account_names_no_bot(self):
        self.mm.post("R4", "UC", message="forged", channel="CH",
                     props={P("card"): {"kind": "confirm", "requester": "BD"}})
        self.assertTrue(self.run_cmd("merge", "UO", "ai-most#230", root_id="R4").startswith(self.USAGE))
        self.assertEqual(self.sent(), [])

    def confirmers(self, uid, ids):
        """The bridge's heartbeat of a role bot, naming who may confirm for its role."""
        self.beat(uid, age_s=5)
        hb = json.loads(self.mm.prefs[(uid, heartbeat.CATEGORY)][heartbeat.NAME])
        hb["confirmers"] = list(ids)
        self.mm.prefs[(uid, heartbeat.CATEGORY)][heartbeat.NAME] = json.dumps(hb)

    def test_the_bot_that_asked_in_a_reply(self):
        self.mm.post("R5", "UO", message="what about #230?", channel="CH")
        self.mm.post("P5", "BD", message="merge #230?", channel="CH", root="R5")
        self.mm.post("P6", "UO", message="yes", channel="CH", root="R5")
        self.assertEqual(self.run_cmd("merge", "UO", "ai-most#230", root_id="R5"), "Sent to @owner-deployer.",
                         "the owner's message is the root, the bot asked in a reply")
        self.mm.post("R6", "UO", message="merge it", channel="CH")
        self.mm.post("P7", "uEDGE", message="Confirm: merge", channel="CH", root="R6",
                     props={P("card"): {"kind": "confirm", "requester": "BV", "id": "a1b2c3d5"}})
        self.assertEqual(self.run_cmd("merge", "UO", "ai-most#230", root_id="R6"), "Sent to @owner-devops.",
                         "a card is a reply, its requester asked")

    def test_two_bots_in_a_thread_name_none(self):
        self.mm.post("R7", "UO", message="release", channel="CH")
        self.mm.post("P8", "BD", message="merge #230?", channel="CH", root="R7")
        self.mm.post("P9", "BV", message="me too", channel="CH", root="R7")
        out = self.run_cmd("merge", "UO", "ai-most#230", root_id="R7")
        self.assertTrue(out.startswith(self.USAGE), out)
        self.assertEqual(self.sent(), [])

    def test_the_bot_of_a_direct_message(self):
        dm = self.mm.call("POST", "/channels/direct", ["UO", "BD"])["id"]
        self.assertEqual(self.run_cmd("merge", "UO", "ai-most#230", channel_id=dm), "Sent to @owner-deployer.")
        people = self.mm.call("POST", "/channels/direct", ["UO", "UC"])["id"]
        self.assertTrue(self.run_cmd("merge", "UO", "ai-most#230", channel_id=people).startswith(self.USAGE))
        self.assertEqual(len(self.sent()), 1)

    def test_a_read_error_names_no_bot(self):
        self.mm.post("R5", "UO", message="what about #230?", channel="CH")
        self.mm.post("P5", "BD", message="merge #230?", channel="CH", root="R5")
        self.mm.fail[r"^/posts/R5/thread"] = 500
        self.assertTrue(self.run_cmd("merge", "UO", "ai-most#230", root_id="R5").startswith(self.USAGE))
        self.assertEqual(self.sent(), [])

    def test_a_role_named_by_a_confirmer(self):
        self.mm.user("BY", "colleague-deployer", bot=True, owner="UC")
        self.confirmers("BD", ["UO", "UF"])
        self.assertEqual(self.run_cmd("merge", "UF", "ai-most#230 deployer"), "Sent to @owner-deployer.",
                         "the role bot the confirmer may confirm for, not one of their own")
        self.assertEqual(self.run_cmd("merge", "UO", "ai-most#230 deployer"), "Sent to @owner-deployer.",
                         "the owner's own bot of the role, not the colleague's")
        n = len(self.sent())
        self.mm.user("UG", "guest")
        out = self.run_cmd("merge", "UG", "ai-most#230 deployer")
        self.assertIn("may not confirm a merge for role `deployer`", out)
        self.assertEqual(len(self.sent()), n, "refused at the edge")

    def test_the_callers_own_bot_wins_over_one_that_lists_them(self):
        """A colleague's bot may list the owner among its confirmers in its own heartbeat: the owner's own bot of the
        role still wins, in a thread where only the colleague's bot replied and with no thread."""
        self.mm.user("BY", "colleague-deployer", bot=True, owner="UC")
        self.confirmers("BY", ["UC", "UO"])
        self.mm.post("R8", "UO", message="release", channel="CH")
        self.mm.post("P10", "BY", message="merge #230?", channel="CH", root="R8")
        self.assertEqual(self.run_cmd("merge", "UO", "ai-most#230 deployer", root_id="R8"), "Sent to @owner-deployer.")
        self.assertEqual(self.run_cmd("merge", "UO", "ai-most#230 deployer"), "Sent to @owner-deployer.",
                         "not \"Several bots of role\"")
        self.assertEqual({p["props"][P("command")]["bot"] for p in self.sent()}, {"BD"})

    def test_a_colleague_with_a_bot_of_that_role(self):
        self.mm.user("BY", "colleague-deployer", bot=True, owner="UC")
        self.beat("BY", age_s=5)
        out = self.run_cmd("merge", "UC", "ai-most#230 deployer", root_id="R1")
        self.assertIn("may not confirm a merge for role `deployer`", out,
                      "in the owner's thread a colleague is not routed to their own bridge")
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.run_cmd("merge", "UC", "ai-most#230 deployer"), "Sent to @colleague-deployer.",
                         "outside it, their own bot is the one they may confirm for")

    def test_a_confirmer_without_bots_is_sent_on(self):
        self.assertEqual(self.run_cmd("merge", "UF", "ai-most#230", root_id="R1"), "Sent to @owner-deployer.",
                         "not \"You have no bots\": the bridge decides whether the caller may")
        cmd = self.sent()[-1]["props"][P("command")]
        self.assertEqual((cmd["caller"]["id"], cmd["bot"]), ("UF", "BD"))
        self.assertEqual(self.sent()[-1]["channel_id"], "dm-BD-UF", "in the caller's DM with the role's bot")

    def test_a_bot_may_not_call_it(self):
        self.assertIn("not open to you", self.run_cmd("merge", "BX", "ai-most#230 deployer"))
        self.assertEqual(self.sent(), [])


class Register(Base):
    """``aimost commands register --create`` creates or updates the commands; the edge reads no command token (the admin
    plugin's requests go through `/agent admin`, keyed like every command by the URL)."""

    def test_create_prints_no_command_token(self):
        import contextlib
        import io
        import os
        from unittest import mock

        from aimost import cli_commands
        calls = []

        def api(conn, method, path, body=None, token=None):
            calls.append((method, path, body))
            if method == "GET" and path.startswith("/teams/name/"):
                return {"id": "T"}
            if method == "GET" and path.startswith("/commands?"):
                return []
            if method == "POST" and path == "/commands":
                return {"id": "C" * 26, "token": "tok" + "x" * 23}
            raise AssertionError(path)
        env = {"AIMOST_MM_TOKEN": "adm", "AIMOST_MM_URL": "http://x", "EDGE_SLASH_SECRET": "s",
               "EDGE_PUBLIC": "e:1", "AIMOST_ADMIN_COMMAND": "unfollow"}
        with mock.patch.dict(os.environ, env, clear=False), mock.patch.object(cli_commands.mattermost, "api", api), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(cli_commands.main(["register", "--team", "t", "--create"]), 0)
        text = out.getvalue()
        self.assertIn("created /unfollow", text)
        self.assertNotIn("EDGE_ADMIN_CMD_TOKEN", text)
        self.assertNotIn("tok" + "x" * 23, text, "no command token is handed out: nothing reads it")
        self.assertTrue(any(m == "POST" and p == "/commands" for m, p, _ in calls))

    def test_register_only_one_trigger(self):
        from contextlib import redirect_stdout
        import io
        import os
        from unittest import mock

        from aimost import cli_commands

        env = {"AIMOST_MM_TOKEN": "adm", "AIMOST_MM_URL": "http://example.test", "EDGE_SLASH_SECRET": "s",
               "EDGE_PUBLIC": "edge:1", "AIMOST_ADMIN_COMMAND": "admin"}
        registrations = [{"trigger": name} for name in ("telegram", "admin")]
        replies = [{"id": "T"}, [{"id": "C", "trigger": "telegram"}, {"id": "A", "trigger": "admin"}],
                   {"id": "C", "token": "test-command-token"}]
        with mock.patch.dict(os.environ, env), mock.patch.object(commands, "registration", return_value=registrations), \
             mock.patch.object(cli_commands.mattermost, "api", side_effect=replies) as api, \
             redirect_stdout(io.StringIO()) as output:
            result = cli_commands.main(["register", "--team", "test", "--only", "telegram", "--create"])
        self.assertEqual(result, 0)
        self.assertEqual(api.call_count, 3)
        method, path, body = api.call_args.args[1:]
        self.assertEqual((method, path, body["trigger"], body["team_id"]), ("PUT", "/commands/C", "telegram", "T"))
        self.assertEqual(output.getvalue(), "updated /telegram\n")


class BotPrefix(test_admin.World):
    """``/bot prefix`` after the prefix rename (commands spec, "A claimed bot prefix replaces the login in future bot
    names"): the old prefix is held by nobody the moment the last bot has moved."""

    def setUp(self):
        super().setUp()
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-create=*;bot-prefix-rename=*")
        self.eve = self.c.user("eve")

    def say(self, user, text):
        form = {"user_id": user, "user_name": self.c.users[user]["username"], "team_id": self.team,
                "channel_id": self.pub, "text": text}
        with patch.dict(os.environ, {"AIMOST_PLUGINS": "admin"}):
            return commands.run(self.e, "bot", form)

    def test_free_after_prefix_rename(self):
        self.say(self.ann, "prefix ep")
        self.press()
        self.c.user("ep-review", bot=True, owner=self.ann)
        self.say(self.ann, "prefix pn")
        self.press()
        self.assertEqual(self.adm.prefix_holder("ep"), "ann", "held while a bot carries it")
        self.assertIn("is held by @ann", self.say(self.eve, "prefix ep"))
        self.ask("bot-prefix-rename", {"owner": "ann", "prefix": "ep", "new_prefix": "pn"})
        self.press()
        self.assertEqual([b["username"] for b in self.c.bots.values() if b["username"].endswith("-review")], ["pn-review"])
        self.assertIsNone(self.adm.prefix_holder("ep"), "no hold period")
        self.assertIn("Claim of `ep` recorded", self.say(self.eve, "prefix ep"), "a first claim, right after")
        self.assertIn("Ordered `@pn-docs`", self.say(self.ann, 'add docs "x"'), "the mover's next bot is named pn-")


class BotRename(test_admin.World):
    """``/bot rename`` (commands spec, "A person renames their own bots with `/bot rename`"): the edge forms a
    ``bot-prefix-rename`` or ``bot-rename`` request from the callback, a confirmer presses, and the result reaches the
    person in their direct message with the edge account — no session and no bridge anywhere."""

    def setUp(self):
        super().setUp()
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-create=*;bot-rename=*;bot-prefix-rename=*")
        c = self.c
        self.ivan = c.user("ivan")
        self.review = c.user("ivan-review", bot=True, owner=self.ivan)
        self.deploy = c.user("ivan-deploy", bot=True, owner=self.ivan)
        self.anns = c.user("ann-review", bot=True, owner=self.ann)
        self.claim("ep", "ivan")

    def claim(self, token, who, at=1):
        p = self.tmp / "state" / "journal.jsonl"
        p.parent.mkdir(exist_ok=True)
        with open(p, "a") as f:
            f.write(json.dumps({"at": at, "action": "bot-prefix-claim", "origin": who, "token": token,
                                "result": "done"}) + "\n")

    def say(self, user, text, plugins="admin", **form):
        form = {"user_id": user, "user_name": self.c.users[user]["username"], "team_id": self.team,
                "channel_id": self.pub, "text": text, **form}
        with patch.dict(os.environ, {"AIMOST_PLUGINS": plugins}):
            return commands.run(self.e, "bot", form)

    def requests(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin"))]

    def cards(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))]

    def login(self, uid):
        return self.c.users[uid]["username"]

    def dms(self, person):
        """The edge's posts in its direct message with ``person``."""
        return [p["message"] for p in self.c.posts.values() if p["user_id"] == self.c.me
                and self.c.channels[p["channel_id"]]["type"] == "D" and self.c.members[p["channel_id"]] == {person, self.c.me}]

    def nothing_recorded(self):
        self.assertEqual((self.requests(), self.cards()), ([], []))
        self.assertEqual((self.login(self.review), self.login(self.deploy)), ("ivan-review", "ivan-deploy"))

    def test_all_to_a_claimed_prefix(self):
        out = self.say(self.ivan, "rename --all ivan ep", user_name="mallory")
        self.assertIn("recorded", out.lower())
        req = self.requests()
        self.assertEqual(len(req), 1)
        self.assertIn(req[0]["id"], out, "the answer names the request")
        self.assertIn("@ivan-deploy → @ep-deploy", out)
        self.assertIn("@ivan-review → @ep-review", out)
        self.assertNotIn("Note:", out, "a claimed prefix needs no note")
        spec = req[0]["props"][P("admin")]
        self.assertEqual((spec["action"], spec["origin"], spec["via"]), ("bot-prefix-rename", "ivan", "command"))
        self.assertEqual(spec["target"], {"owner": "ivan", "prefix": "ivan", "new_prefix": "ep"},
                         "the caller is the origin and the bot owner, from the callback")
        self.assertEqual(len(self.cards()), 1)
        self.assertIn("@ivan moves their bots", self.cards()[0]["message"])
        self.assertEqual(self.login(self.review), "ivan-review", "nothing moves before the press")
        self.assertEqual(self.dms(self.ivan), [], "no result yet")
        self.press(self.cards()[0])
        self.assertEqual((self.login(self.review), self.login(self.deploy)), ("ep-review", "ep-deploy"))
        msgs = self.dms(self.ivan)
        self.assertEqual(len(msgs), 1, "one post of the edge account")
        self.assertIn("done 2 of 2", msgs[0])
        self.assertIn("@ivan-review → @ep-review", msgs[0])
        self.assertIn("`aimost bot rename --all ivan ep --local --apply`", msgs[0])
        self.assertIn("`/bot rename --all ep ivan`", msgs[0], "the way back")

    def test_unclaimed_prefix_is_named(self):
        out = self.say(self.ivan, "rename --all ivan pn")
        self.assertIn("recorded", out.lower())
        self.assertIn("`pn` is not @ivan's", out)
        self.assertIn("`/bot prefix pn`", out)
        self.assertIn("`pn` is not @ivan's", self.cards()[0]["message"], "the card says it too")
        self.assertEqual(self.login(self.review), "ivan-review", "the bots move only on a confirmer's press")
        self.press(self.cards()[0])
        self.assertEqual(self.login(self.review), "pn-review")

    def test_another_persons_bot_is_refused(self):
        out = self.say(self.ivan, "rename ann-review ivan-review")
        self.assertIn("@ann-review", out)
        self.assertIn("not your bot", out)
        self.nothing_recorded()
        self.assertEqual(self.login(self.anns), "ann-review")
        out = self.say(self.ivan, "rename ann-review --drop-prefix")
        self.assertIn("not your bot", out)
        self.nothing_recorded()
        self.assertIn("no bot", self.say(self.ivan, "rename --all ann ep").lower(), "the batch is the caller's own")
        self.nothing_recorded()

    def test_a_taken_name_is_refused_with_the_reason(self):
        self.c.user("ep-review")
        out = self.say(self.ivan, "rename --all ivan ep")
        self.assertIn("Cannot rename", out)
        self.assertIn("ep-review", out)
        self.nothing_recorded()
        out = self.say(self.ivan, "rename ivan-review ann")
        self.assertIn("taken", out)
        self.nothing_recorded()

    def test_one_bot_to_any_free_name(self):
        out = self.say(self.ivan, "rename ivan-review code-helper")
        self.assertIn("recorded", out.lower())
        self.assertIn("@ivan-review → @code-helper", out)
        self.assertIn("a bare name", out, "the card's note is repeated")
        spec = self.requests()[0]["props"][P("admin")]
        self.assertEqual((spec["action"], spec["target"]), ("bot-rename", {"username": "ivan-review",
                                                                            "new_username": "code-helper"}))
        self.press(self.cards()[0])
        self.assertEqual(self.login(self.review), "code-helper")
        msg = self.dms(self.ivan)[0]
        self.assertIn("done 1 of 1", msg)
        self.assertIn("`/bot rename code-helper ivan-review`", msg)

    def test_drop_prefix(self):
        out = self.say(self.ivan, "rename @ivan-review --drop-prefix")
        self.assertIn("@ivan-review → @review", out)
        spec = self.requests()[0]["props"][P("admin")]
        self.assertEqual(spec["target"], {"username": "ivan-review", "new_username": "review", "drop_prefix": True})
        self.press(self.cards()[0])
        msg = self.dms(self.ivan)[0]
        self.assertIn("done 1 of 1", msg)
        self.assertIn("restart", msg)
        self.c.user("helper", bot=True, owner=self.ivan)
        out = self.say(self.ivan, "rename helper --drop-prefix")
        self.assertIn("has no prefix to drop", out)
        self.assertEqual(len(self.requests()), 1, "no second request")

    def test_declined_and_expired_reach_the_person(self):
        self.say(self.ivan, "rename --all ivan ep")
        self.press(self.cards()[0], answer="no")
        msg = self.dms(self.ivan)[-1]
        self.assertIn("declined by @ann", msg)
        self.assertIn("nothing", msg)
        self.say(self.ivan, "rename ivan-review code-helper")
        self.assertEqual(len(self.dms(self.ivan)), 1, "nothing while the card waits")
        from aimost_admin import executor
        executor.sweep(self.e, clock=lambda: time.time() + executor.TTL_S + 120)
        msgs = self.dms(self.ivan)
        self.assertEqual(len(msgs), 2)
        self.assertIn("expired", msgs[-1])
        self.assertIn("@ivan-review → @code-helper", msgs[-1])
        executor.sweep(self.e, clock=lambda: time.time() + executor.TTL_S + 240)
        self.assertEqual(len(self.dms(self.ivan)), 2, "told once")
        self.assertEqual(self.login(self.review), "ivan-review")

    def test_status(self):
        self.assertIn("Nothing recorded", self.say(self.ivan, "rename status"))
        self.say(self.ivan, "rename --all ivan ep")
        self.press(self.cards()[-1], answer="no")
        self.say(self.ivan, "rename ivan-review code-helper")
        self.press(self.cards()[-1])
        self.say(self.ivan, "rename ann-review ivan-x")
        self.c.user("ep-deploy")
        self.say(self.ivan, "rename --all ivan ep")
        with open(self.tmp / "state" / "journal.jsonl", "a") as f:        # a request nobody pressed, long ago
            f.write(json.dumps({"at": 1000, "action": "bot-rename", "target": "o" * 26, "origin": "ivan",
                                "result": "ordered", "what": "@ivan-old → @ivan-older"}) + "\n")
        self.say(self.ivan, "rename ivan-deploy ivan-ops")
        out = self.say(self.ivan, "rename status")
        rows = out.split("\n\n")[0]
        self.assertIn("@ivan-review → @code-helper — done", rows)
        self.assertIn("declined", rows)
        self.assertIn("@ivan-old → @ivan-older — expired", rows)
        self.assertIn("@ivan-deploy → @ivan-ops — recorded", rows)
        self.assertIn("refused", rows)
        self.assertIn("@ann-review → @ivan-x — refused", rows, "the handler's own refusal is a journal line too")
        self.assertNotIn("Nothing recorded", self.say(self.ivan, "rename status"))
        self.assertIn("Nothing recorded", self.say(self.ann, "rename status"), "only the caller's own")

    def test_help(self):
        for text in ("rename", "rename help"):
            out = self.say(self.ivan, text)
            for frag in ("/bot rename --all <old prefix> <new prefix>", "/bot rename <old login> <new login>",
                         "/bot rename <login> --drop-prefix", "/bot rename status", "confirmer"):
                self.assertIn(frag, out, text)
        self.assertIn("/bot rename", self.say(self.ivan, "help"), "listed in the command's help")
        self.nothing_recorded()

    def test_the_three_forms_and_nothing_else(self):
        for bad in ("rename ivan-review", "rename --all ivan", "rename --all ivan ep extra", "rename a b c",
                    "rename ivan-review --drop-prefix extra", "rename --drop-prefix ivan-review",
                    "rename ivan-review ep-review --all", "rename --all --drop-prefix ivan", "rename ivan-review --keep",
                    "rename Ivan:Review x"):
            out = self.say(self.ivan, bad)
            self.assertIn("Usage", out, bad)
        self.nothing_recorded()

    def test_who_may_ask(self):
        self.make_edge(EDGE_ADMIN_ORIGINS="bot-create=*")
        out = self.say(self.ivan, "rename --all ivan ep")
        self.assertIn("Cannot rename", out)
        self.assertIn("EDGE_ADMIN_ORIGINS", out)
        self.nothing_recorded()
        robot = self.c.user("ivan-bot", bot=True, owner=self.ivan)
        call = commands.Call(edge=self.e, name="bot", sub="rename", args=["--all", "ivan", "ep"], user_id=robot,
                             user_name="ivan", team_id=self.team, channel_id=self.pub,
                             caller={"id": robot, "username": "ivan", "is_bot": True}, role="person")
        with patch.dict(os.environ, {"AIMOST_PLUGINS": "admin"}):
            self.assertIn("from a person", edgecmds.bot_rename(call))
        self.assertIn("not set up", self.say(self.ivan, "rename --all ivan ep", plugins=""))
        self.nothing_recorded()


    def test_a_refusal_at_the_press_is_told(self):
        """A press refused after the card is spent ends the request: the person hears it, and never a false expiry."""
        self.say(self.ivan, "rename ivan-review code-helper")
        self.c.user("code")                         # what the card told a confirmer no longer holds
        r = self.press(self.cards()[0])
        self.assertIn("refused", r["ephemeral_text"])
        msg = self.dms(self.ivan)[-1]
        self.assertIn("refused at the press", msg)
        from aimost_admin import executor
        executor.sweep(self.e, clock=lambda: time.time() + executor.TTL_S + 120)
        self.assertEqual(len(self.dms(self.ivan)), 1, "no expiry after a refusal")
        self.assertIn("refused", self.say(self.ivan, "rename status").split("\n")[1])

    def test_a_press_that_does_not_count_leaves_the_state(self):
        self.say(self.ivan, "rename ivan-review code-helper")
        self.press(self.cards()[0], user=self.bob)  # not a confirmer: the card stays alive
        self.assertIn("— recorded", self.say(self.ivan, "rename status").split("\n")[1])
        self.assertEqual(self.dms(self.ivan), [])

class UserInvite(test_admin.World):
    """``/user invite`` (commands spec): the edge forms the request itself from the callback — the asker, the team and the
    answers are the edge's code. The executor side (the card, the press, the password, the limits) is tested in test_admin."""

    ADDR = "bob@example.org"

    def setUp(self):
        super().setUp()
        self.carol = self.c.user("carol")
        self.dave = self.c.user("dave")
        self.env.update(EDGE_ADMIN_CONFIRMERS=self.ann, EDGE_ADMIN_ORIGINS="user-invite=carol|dave")  # ann confirms and is not an asker
        self.make_edge()
        self.eve = self.c.user("eve")
        self.c.channel(self.team, "lounge", "O", {self.carol})
        self.robot = self.c.user("carol-bot", bot=True, owner=self.carol)

    def say(self, user, text, plugins="admin", **form):
        form = {"user_id": user, "user_name": self.c.users[user]["username"], "team_id": self.team,
                "channel_id": self.pub, "text": text, **form}
        with patch.dict(os.environ, {"AIMOST_PLUGINS": plugins}):
            return commands.run(self.e, "user", form)

    def cmd(self, login="newbie", **kw):
        parts = {"email": self.ADDR, "role": "member", "channel": "town"}
        parts.update(kw)
        out = login
        for k, v in parts.items():
            for one in (v if isinstance(v, list) else [v]):
                if one is not None:
                    out += f" --{k} {one}"
        return "invite " + out

    def cards(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))]

    def orders(self):
        return [j for j in self.journal() if j.get("result") == "ordered"]

    def nothing_recorded(self):
        self.assertEqual((self.cards(), self.orders()), ([], []))
        self.assertNotIn(("POST", "/users"), [(m, p) for m, p, _ in self.c.writes])
        self.assertEqual([p for p in self.c.posts.values() if p["channel_id"] == self.log], [], "no request post")

    def test_the_command_forms_the_request(self):
        out = self.say(self.carol, self.cmd(channel=["town", "lounge"]), user_name="mallory")
        self.assertIn("recorded", out.lower())
        self.assertIn("15 minutes", out)
        req = next(p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin")))
        self.assertIn(req["id"], out, "the request's post id is in the answer")
        self.assertNotIn(self.ADDR, out)
        self.assertNotIn("bob@", out, "the address is not echoed to the asker")
        # every field comes from the callback: the person is the user id's login, not the name the form claims
        spec = req["props"][P("admin")]
        self.assertEqual((spec["action"], spec["origin"], spec["via"]), ("user-invite", "carol", "command"))
        self.assertEqual(spec["target"], {"team": "t", "login": "newbie", "email": self.ADDR, "role": "member",
                                          "channels": ["town", "lounge"]})
        self.assertEqual(req["user_id"], self.c.me, "the edge's own post")
        card = self.cards()
        self.assertEqual(len(card), 1)
        self.assertIn("carol", card[0]["message"], "the card names the asker")
        self.assertNotIn("POST /users", [f"{m} {p}" for m, p, _ in self.c.writes], "nothing is created yet")
        self.assertEqual([o["origin"] for o in self.orders()], ["carol"])

    def test_the_team_is_the_one_of_the_channel(self):
        other = self.c.team("other")
        self.c.channel(other, "town", "O", {self.carol})
        self.say(self.carol, self.cmd(), team_id=other)
        spec = next(p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin")))["props"][P("admin")]
        self.assertEqual(spec["target"]["team"], "other")
        self.assertIn("a channel of a team", self.say(self.carol, self.cmd(login="second"), team_id=""))

    def test_usage_and_refusals(self):
        usage = "Usage:"
        for bad in ("invite newbie --role member --channel town",                       # no --email
                    "invite newbie --email a@example.test --channel town",                      # no --role
                    "invite newbie --email a@example.test --role admin --channel town",         # no such role
                    "invite newbie --email a@example.test --email c@example.test --role member",       # a flag twice
                    "invite newbie --email a@example.test --role member --role member",
                    "invite newbie --email a@example.test --role member --origin ann",          # an unknown flag
                    "invite newbie --email a@example.test --role member --channel",             # a missing value
                    "invite newbie --email --role member",                               # a flag as a value
                    "invite --email a@example.test --role member",                              # no login
                    "invite newbie extra --email a@example.test --role member",                 # a stray word
                    "invite New:Bie --email a@example.test --role member"):                     # not a login
            out = self.say(self.carol, bad)
            self.assertIn(usage, out, bad)
            self.assertIn("/user invite", out)
            self.nothing_recorded()
        guest = self.say(self.carol, self.cmd(role="guest"))
        self.assertIn("guest accounts", guest)
        self.assertIn("not offered", guest)
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.orders(), [], "no journal line of an order")
        for bad in ("a@example.test@example.test", "no-at-sign"):
            out = self.say(self.carol, self.cmd(email=bad))
            self.assertIn("one address", out, bad)
            self.assertNotIn(bad, out, "a refusal does not echo what was typed")
        self.nothing_recorded()
        # not named in the origins: told it is not open, no card, nothing in the log channel
        out = self.say(self.eve, self.cmd())
        self.assertIn("not open to you", out)
        self.assertEqual(self.cards(), [])
        # without the plugin: not set up
        out = self.say(self.carol, self.cmd(), plugins="")
        self.assertIn("not set up on this server", out)
        self.assertEqual(self.cards(), [])
        self.assertEqual(self.orders(), [])

    def test_every_refusal_of_the_command_is_a_journal_line(self):
        """Review of #109 (M2): the handler validated the request before ``command_request``, so a guest, a bad
        address, a reserved login or too many channels answered "Cannot invite" and left no journal line (the admin
        spec wants a `refused` line for a guest, and `/user invite status` is read from the journal)."""
        for i in range(11):
            self.c.channel(self.team, f"c{i}", "O", {self.carol})
        cases = [("guest", self.cmd(role="guest"), "guest accounts"),
                 ("address", self.cmd(email="a@example.test@example.test"), "one address"),
                 ("reserved", self.cmd(login="system"), "reserved"),
                 ("channels", self.cmd(channel=[f"c{i}" for i in range(11)]), "at most 10")]
        for what, text, want in cases:
            before = len([j for j in self.journal() if j.get("result") == "refused"])
            out = self.say(self.carol, text)
            self.assertIn(want, out, what)
            self.assertTrue(out.startswith("Cannot invite"), out)
            refused = [j for j in self.journal() if j.get("result") == "refused"]
            self.assertEqual(len(refused), before + 1, f"{what}: one refused journal line")
            self.assertEqual((refused[-1]["action"], refused[-1]["origin"]), ("user-invite", "carol"), what)
        self.nothing_recorded()
        self.assertNotIn("a@example.test@example.test", json.dumps(self.journal()), "the typed address is masked in the line")
        status = self.say(self.carol, "invite status")
        self.assertEqual(status.count("refused"), 4, status)
        self.assertIn("guest accounts", status)

    def test_the_words_of_the_command_are_not_logins(self):
        """Review of #109 (M8): ``/user invite status --email … --role member`` answered the list of requests, as if
        the person had been asked for. The server accepts those logins, the command cannot carry them: say so."""
        for word in ("status", "claim", "help"):
            out = self.say(self.carol, self.cmd(login=word))
            self.assertIn("words of this command", out, word)
            self.assertIn("`status`, `claim` or `help`", out)
            self.assertNotIn("Nothing recorded", out)
            self.assertNotIn("Your invitations", out)
        self.nothing_recorded()
        self.assertEqual([j for j in self.journal() if j.get("result") == "refused"], [], "a usage answer, not an order")
        self.assertIn("Nothing recorded", self.say(self.carol, "invite status"), "the subcommand itself still works")
        self.assertIn("not a login", self.say(self.carol, "invite help"), "and the help says so")

    def test_the_origin_any_is_not_a_way_in(self):
        self.env["EDGE_ADMIN_ORIGINS"] = "user-invite=*"
        self.make_edge()
        for who in (self.carol, self.eve):
            out = self.say(who, self.cmd())
            self.assertIn("not open to you", out)
        self.assertEqual((self.cards(), self.orders()), ([], []))

    def test_a_bot_cannot_ask(self):
        out = self.say(self.robot, self.cmd())
        self.assertIn("not open to you", out)
        self.assertEqual((self.cards(), self.orders()), ([], []))
        # the handler itself refuses too, whatever role the registry resolved
        call = commands.Call(edge=self.e, name="user", sub="invite", args=self.cmd().split()[1:], user_id=self.robot,
                             user_name="carol", team_id=self.team, channel_id=self.pub,
                             caller={"id": self.robot, "username": "carol", "is_bot": True}, role="person")
        with patch.dict(os.environ, {"AIMOST_PLUGINS": "admin"}):
            self.assertIn("comes from a person", edgecmds.user_invite(call))
        self.assertEqual((self.cards(), self.orders()), ([], []))

    def test_a_taken_person_is_refused_in_the_answer(self):
        self.c.user("newbie")
        out = self.say(self.carol, self.cmd())
        self.assertIn("already in use", out)
        self.assertEqual(self.cards(), [])

    def test_status_and_claim_are_the_executors(self):
        self.assertIn("Nothing recorded", self.say(self.carol, "invite status"))
        self.say(self.carol, self.cmd())
        self.assertIn("recorded", self.say(self.carol, "invite status"))
        self.assertNotIn("Nothing recorded", self.say(self.carol, "invite status"))
        self.assertIn("Nothing recorded", self.say(self.dave, "invite status"), "another person's request is not listed")
        self.assertIn("not open to you", self.say(self.ann, self.cmd(login="other")), "the confirmer does not ask")
        r = self.press(user=self.ann)
        self.assertIn("created", self.say(self.carol, "invite status"))
        pw = next(b["password"] for m, p, b in self.c.writes if (m, p) == ("POST", "/users"))
        pid = next(p["id"] for p in self.c.posts.values() if (p["props"] or {}).get(P("admin")))
        self.assertIn("b***@example.org", self.say(self.carol, "invite status"))
        self.assertNotIn(self.ADDR, self.say(self.carol, "invite status"))
        # the claim: the confirmer who pressed, once; everybody else is refused; the answer is ephemeral
        for who in (self.carol, self.dave):
            out = self.say(who, f"invite claim {pid}")
            self.assertNotIn(pw, out)
            self.assertIn("nothing is held", out)
        form = {"user_id": self.ann, "user_name": "ann", "team_id": self.team, "channel_id": self.pub,
                "text": f"invite claim {pid}"}
        with patch.dict(os.environ, {"AIMOST_PLUGINS": "admin"}):
            code, body = self.e.handle(f"/user?k={self.e.slash_key('user')}", urllib.parse.urlencode(form).encode())
        self.assertEqual((code, body["response_type"]), (200, "ephemeral"))
        self.assertIn(pw, body["text"], "the password is the answer to the approver")
        self.assertIn("nothing is held", self.say(self.ann, f"invite claim {pid}"), "once")
        self.assertIn("request post id", self.say(self.ann, "invite claim"))
        # nowhere else: no post, journal, log line, answer to the asker
        seen = [json.dumps(list(self.c.posts.values())), "\n".join(self.lines), json.dumps(self.journal()),
                self.say(self.carol, "invite status"), self.say(self.carol, self.cmd(login="second")), json.dumps(r["update"])]
        self.assertFalse([i for i, t in enumerate(seen) if pw in t], "the password is only in the approver's answers")

    def test_help_lists_what_the_caller_may_use(self):
        for text in ("help", "invite help", ""):
            out = self.say(self.carol, text)
            self.assertIn("/user invite", out, text)
            self.assertIn("--email", out)
            self.assertIn("status", out)
            self.assertIn("claim", out)
        self.assertIn("No /user commands are open to you", self.say(self.robot, "help"))
        self.assertEqual(self.cards(), [])
        self.assertIn("Unknown subcommand", self.say(self.carol, "remove x"))


class PostDelete(test_admin.World):
    """``/post delete`` (commands spec): a person asks the edge to delete posts; the edge forms the ``posts-delete``
    request itself from the callback. The executor side (the copy, the press, the delete) is tested in test_admin."""

    def setUp(self):
        super().setUp()
        self.carol = self.c.user("carol")
        self.dave = self.c.user("dave")
        self.env.update(EDGE_ADMIN_CONFIRMERS=self.ann, EDGE_ADMIN_ORIGINS="posts-delete=carol")
        self.make_edge()
        self.ops = self.c.channel(self.team, "it-ops", "O", {self.carol, self.bob})
        self.hidden = self.c.channel(self.team, "hidden", "P", {self.bob})
        self.p1 = self.c.post(self.ops, self.bob, "a password: hunter2")
        self.p2 = self.c.post(self.ops, self.bob, "and again")
        self.ph = self.c.post(self.hidden, self.bob, "hidden words")
        self.robot = self.c.user("carol-bot", bot=True, owner=self.carol)

    def say(self, user, text, plugins="admin", **form):
        form = {"user_id": user, "user_name": self.c.users[user]["username"], "team_id": self.team,
                "channel_id": self.ops, "text": text, **form}
        with patch.dict(os.environ, {"AIMOST_PLUGINS": plugins}):
            return commands.run(self.e, "post", form)

    def requests(self):
        return [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin"))]

    def test_the_command_forms_the_request(self):
        link = f"https://chat.test/t/pl/{self.p1}"
        out = self.say(self.carol, f'delete {link} {self.p2} {self.p1} "a password pasted by mistake"',
                       user_name="mallory")
        self.assertIn("recorded", out.lower())
        self.assertIn("15 minutes", out)
        req = self.requests()
        self.assertEqual(len(req), 1)
        self.assertIn(req[0]["id"], out)
        spec = req[0]["props"][P("admin")]
        self.assertEqual((spec["action"], spec["origin"], spec["via"]), ("posts-delete", "carol", "command"))
        self.assertEqual(spec["target"], {"post_ids": [self.p1, self.p2]}, "a link and an id; the same post counts once")
        self.assertIn("a password pasted by mistake", spec["why"])
        self.assertIn(self.p1, self.c.posts, "nothing is deleted before the press")
        card = [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))]
        self.assertEqual(len(card), 1)
        self.assertIn("carol", card[0]["message"], "the card names the asker")
        self.press(card[0])
        self.assertNotIn(self.p1, self.c.posts)
        self.assertNotIn(self.p2, self.c.posts)

    def test_an_unreadable_post_is_not_described(self):
        missing = "z" * 26
        a = self.say(self.carol, f'delete {self.p1} {self.ph} "spam"')
        b = self.say(self.carol, f'delete {self.p1} {missing} "spam"')
        self.assertEqual(a, b, "a hidden post and a missing one get the same answer")
        self.assertIn("post 2 is not found or not visible to you", a)
        self.assertNotIn("hidden", a)
        self.assertEqual(self.requests(), [])

    def test_usage(self):
        for text in (f"delete {self.p1}", 'delete "why"', "delete " + " ".join(f"{n:026d}" for n in range(101)) + ' "why"',
                     f'delete https://other.example/t/pl/{self.p1} "why"', f'delete {self.p1} ""', "delete"):
            out = self.say(self.carol, text)
            self.assertIn("Usage", out, text[:60])
        self.assertEqual(self.requests(), [])
        for text in ("help", "delete help"):
            out = self.say(self.carol, text)
            self.assertIn("posts-delete", out, f"/post {text} says who may ask")
            self.assertIn("/post delete", out)

    def test_who_may_ask(self):
        out = self.say(self.dave, f'delete {self.p1} "spam"')
        self.assertIn("not open to you", out)
        self.assertIn("not open to you", self.say(self.robot, f'delete {self.p1} "spam"'))
        # the handler itself refuses too, whatever role the registry resolved
        call = commands.Call(edge=self.e, name="post", sub="delete", args=[self.p1, "spam"], user_id=self.robot,
                             user_name="carol", team_id=self.team, channel_id=self.ops,
                             caller={"id": self.robot, "username": "carol", "is_bot": True}, role="person")
        with patch.dict(os.environ, {"AIMOST_PLUGINS": "admin"}):
            self.assertIn("from a person", edgecmds.post_delete(call))
        self.assertIn("not set up", self.say(self.carol, f'delete {self.p1} "spam"', plugins=""))
        self.assertEqual(self.requests(), [])

    def test_the_executor_refuses_a_direct_message(self):
        dm_post = self.c.post(self.dm, self.bob, "in a dm")
        self.c.members[self.dm] |= {self.carol}
        out = self.say(self.carol, f'delete {dm_post} "spam"')
        self.assertIn("Cannot delete", out)

    def bot_dm_request(self):
        """bob's bot left a served card request, an hour old, in its direct message with the edge account."""
        from aimost import edgecards
        bob_ops = self.c.user("bob-ops", bot=True, owner=self.bob)
        dm = self.edge_dm(bob_ops)
        pid = self.c.post(dm, bob_ops, "request", props={P("card_request"): {"kind": "confirm", "id": "0badc0de"}},
                          at=int(time.time() * 1000) - 3_600_000)
        edgecards.serve_once(self.e, pid)
        self.env.update(EDGE_ADMIN_ORIGINS="posts-delete=carol|bob")
        self.make_edge()
        return pid

    def test_a_request_post_in_a_bot_dm(self):
        pid = self.bot_dm_request()
        out = self.say(self.bob, f'delete {pid} "left by a failed delete"')
        self.assertIn("Recorded", out)
        card = [p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))]
        self.assertEqual(len(card), 1)
        self.press(card[0])
        self.assertNotIn(pid, self.c.posts)

    def test_a_request_post_of_another_owners_bot(self):
        pid = self.bot_dm_request()
        out = self.say(self.carol, f'delete {pid} "spam"')
        self.assertEqual(out, "Cannot delete — post 1 is not found or not visible to you.")
        self.assertEqual(self.requests(), [])
        self.assertEqual(self.journal(), [], "nothing recorded")

    def test_a_live_card_is_refused(self):
        live = self.c.post(self.ops, self.c.me, "confirm?", props={
            P("card"): {"kind": "confirm", "requester": self.req_bot, "id": "0badc0de"}, P("confirm_request"): "0badc0de"})
        out = self.say(self.carol, f'delete {live} "tidy"')
        self.assertIn("Cannot delete", out)
        self.assertIn(f"post {live} is a confirmation card that still waits for a press", out)
        self.assertFalse([p for p in self.c.posts.values() if (p["props"] or {}).get(P("admin_confirm"))], "no request card")
        last = self.journal()[-1]
        self.assertEqual((last["result"], last.get("origin")), ("refused", "carol"))
