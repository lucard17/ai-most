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

from fakemm import FakeMM
from helpers import IsolatedTest

from aimost import commands, edgecmds, heartbeat, hours, paths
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
                               ("agent", "ask"): "session", ("bot", "add"): "edge", ("bot", "prefix"): "edge"})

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

    def test_registration_urls_are_keyed(self):
        regs = {r["trigger"]: r for r in commands.registration("edge:1", "sl4sh", "T")}
        self.assertEqual(sorted(regs), ["agent", "bot", "bot-token", "unfollow"])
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
                              "hours": None, "tz": None})
        self.assertEqual(heartbeat.age_s(hb, now=15), 10)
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
        from aimost import dispatch, link
        old = dispatch.agents_list
        dispatch.agents_list = lambda: list(agents)
        try:
            return link.BRIDGE_COMMANDS[("agent", "mode")](None, "workbench", {"args": ["workbench", *args]}, "owner")
        finally:
            dispatch.agents_list = old

    def test_away_from_the_laptop(self):
        from aimost import inbox
        out = self.run_mode("chat")
        self.assertIn("workbench: chat (label", out)
        self.assertIn("questions in chat", out)
        self.assertEqual(inbox.mode_of("workbench")[0], "chat")
        self.assertIn("auto: ", self.run_mode("auto"))

    def test_show_and_bad_value(self):
        self.assertIn("workbench: cli (auto: default)", self.run_mode())
        self.assertIn("mode is cli, chat or auto", self.run_mode("phone"))

    def test_background_never_cli(self):
        from aimost import inbox
        out = self.run_mode("cli", agents=[{"name": "workbench", "kind": "background", "status": "idle"}])
        self.assertIn("refused", out)
        self.assertNotEqual(inbox.mode_of("workbench")[1][:5], "label")


class Register(Base):
    """``aimost commands register --create`` hands the operator the one value the edge cannot derive: the server's
    own token of the admin command (EDGE_ADMIN_CMD_TOKEN)."""

    def test_create_prints_the_admin_command_token(self):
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
        self.assertIn("EDGE_ADMIN_CMD_TOKEN=tok" + "x" * 23, text)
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
