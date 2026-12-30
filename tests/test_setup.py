"""The first-run chain (first-run-bootstrap spec): --check names every gap with the command that fixes it, and
--fix rewrites a lagging unit and completes wake.list — without ever writing the person's Claude Code settings."""

from __future__ import annotations

import json
import os
import re
import unittest
from pathlib import Path
from unittest import mock

from attested import ChatWorld
from helpers import IsolatedTest

from aimost import attest, cli_setup, firstrun, install, wake_registry

PLUGIN = "ai-most@ai-most"
STALE = "0.9.8"
CACHED = "0.9.9"


class Machine(IsolatedTest):
    """A machine with one connection ``w`` and the role ``review``; the plugin installed, the units not yet written."""

    def setUp(self):
        super().setUp()
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True)
        (cfg / "connections" / "w.env").write_text(f"URL=http://127.0.0.1:1\nTEAM=t\nOWNER=o\nSESSIONS=review\n")
        bots = cfg / "bots" / "w"
        bots.mkdir(parents=True)
        (bots / "review").write_text("tok")
        home = self.tmp / "claude"
        cached = home / "plugins" / "cache" / "ai-most" / "ai-most" / CACHED
        (cached / "src" / "aimost").mkdir(parents=True)
        (cached / "src" / "aimost" / "__init__.py").write_text(f'__version__ = "{CACHED}"\n')
        stale = home / "plugins" / "cache" / "ai-most" / "ai-most" / STALE
        (stale / "src" / "aimost").mkdir(parents=True)
        (stale / "src" / "aimost" / "__init__.py").write_text(f'__version__ = "{STALE}"\n')
        (home / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {PLUGIN: [{"installPath": str(cached)}]}}))
        self.settings = home / "settings.json"
        self.settings.write_text(json.dumps({"enabledPlugins": {PLUGIN: True}, "crossSessionInbound": "accept"}))
        self.units = self.tmp / "units"
        self.units.mkdir()
        for k, v in (("AIMOST_CLAUDE_HOME", str(home)), ("AIMOST_CLAUDE_SETTINGS", str(self.settings)),
                     ("AIMOST_UNIT_DIR", str(self.units)), ("AIMOST_SYSTEMCTL", self.true_program()),
                     ("AIMOST_WAKE_LIST", str(self.tmp / "wake.list")),
                     ("AIMOST_SERVICE_MANAGER", "systemd")):
            os.environ[k] = v
        self.cached, self.stale = cached, stale

    def lines(self):
        out = []
        bad = firstrun.check(out=out.append)
        return bad, out

    def units_current(self):
        for u in install.CORE_UNITS:
            (self.units / u).write_text(install.render(
                (install.DATA / "systemd" / u).read_text(),
                dict(install.values(), PYTHONPATH=str(self.cached / "src"))))


class FirstRun(Machine):
    def test_clean_machine_passes(self):
        for u in install.CORE_UNITS:
            (self.units / u).write_text(install.render(
                (install.DATA / "systemd" / u).read_text(),
                dict(install.values(), PYTHONPATH=str(self.cached / "src"))))
        (self.tmp / "wake.list").write_text("review\n")
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)

    def test_units_lag_behind_the_plugin(self):
        for u in install.CORE_UNITS:
            (self.units / u).write_text(f"Environment=PYTHONPATH={self.stale / 'src'}\n")
        (self.tmp / "wake.list").write_text("review\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any(STALE in line and "aimost setup --fix" in line for line in out), out)
        firstrun.fix(out=lambda s: None)
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)

    def test_bare_install_names_the_plugin_command(self):
        (self.tmp / "wake.list").write_text("review\n")
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text('{"plugins": {}}')
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("/plugin install" in line for line in out), out)

    def test_disabled_or_stale_plugin_named(self):
        self.settings.write_text(json.dumps({"enabledPlugins": {}, "crossSessionInbound": "accept"}))
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("not enabled" in line for line in out), out)
        self.settings.write_text(json.dumps({"enabledPlugins": {PLUGIN: True}, "crossSessionInbound": "accept"}))
        reg = self.tmp / "claude" / "plugins" / "installed_plugins.json"
        reg.write_text(json.dumps({"plugins": {PLUGIN: [{"installPath": str(self.stale)}]}}))
        (self.tmp / "claude" / "plugins" / "cache" / "ai-most" / "ai-most" / "0.9.10").mkdir()
        bad, out = self.lines()
        self.assertTrue(any("/plugin update" in line for line in out), out)

    def clean_machine(self):
        for u in install.CORE_UNITS:
            (self.units / u).write_text(install.render(
                (install.DATA / "systemd" / u).read_text(),
                dict(install.values(), PYTHONPATH=str(self.cached / "src"))))
        (self.tmp / "wake.list").write_text("review\n")

    def test_Ambiguous_role_with_two_live_sessions_is_a_failure_naming_them(self):
        self.clean_machine()
        self.shadow_claude("def sessions():\n    return [\n"
                           "        {'name': 'review', 'status': 'idle', 'session_id': 'SID-A', 'background': False},\n"
                           "        {'name': 'review', 'status': 'idle', 'session_id': 'SID-B', 'background': True},\n"
                           "        {'name': 'other', 'status': 'idle', 'session_id': 'SID-C'}]\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        line, = [x for x in out if "✗" in x]
        self.assertIn("review", line)
        self.assertIn("SID-A", line)
        self.assertIn("SID-B", line)
        self.assertNotIn("SID-C", line)

    def test_Ambiguous_check_is_quiet_with_one_session_or_no_sessions_list(self):
        self.clean_machine()
        self.shadow_claude("def sessions():\n    return [{'name': 'review', 'status': 'idle', 'session_id': 'SID-A'}]\n")
        self.assertEqual(self.lines()[0], 0)
        self.shadow_claude("def live(name):\n    return 'none'\n")
        self.assertEqual(self.lines()[0], 0)

    def test_inbound_gate_is_named_never_written(self):
        self.settings.write_text(json.dumps({"enabledPlugins": {PLUGIN: True}}))
        before = self.settings.read_bytes()
        (self.tmp / "wake.list").write_text("review\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("crossSessionInbound" in line and str(self.settings) in line for line in out), out)
        firstrun.fix(out=lambda s: None)
        self.assertEqual(self.settings.read_bytes(), before, "fix never writes Claude Code settings")

    def test_fix_adds_wake_lines_and_prints_the_residue(self):
        printed = []
        firstrun.fix(out=printed.append)
        self.assertEqual(sorted(wake_registry.load(self.tmp / "wake.list").entries), ["review"])
        residue = "\n".join(printed)
        for frag in ("aimost bot add", "/bot-token", "aimost commands register", "crossSessionInbound"):
            self.assertIn(frag, residue, "the residue names the manual step as a command")
        self.assertEqual(sorted(p.name for p in (self.tmp / "config" / "bots" / "w").iterdir()), ["review"],
                         "fix touched no token and no connection file")

    def test_role_without_admission_named(self):
        (self.tmp / "config" / "connections" / "w.env").write_text("URL=http://127.0.0.1:1\nTEAM=t\nOWNER=o\n")
        (self.tmp / "wake.list").write_text("review\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("aimost bot add review --admit --via w" in line for line in out), out)

    def test_mcode_only_machine_needs_no_claude_plugin_or_inbound_gate(self):
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text('{"plugins": {}}')
        self.settings.write_text(json.dumps({"enabledPlugins": {}}))
        (self.tmp / "wake.list").write_text(
            'version = 1\n\n[[entry]]\nname = "review"\nadapter = "mcode"\nrelaunch = "on"\n')
        os.environ["AIMOST_MCODE_BIN"] = str(self.tmp / "no-mcode")
        os.environ["AIMOST_CODEX_BIN"] = str(self.tmp / "no-codex")
        os.environ["CODEX_HOME"] = str(self.tmp / "no-codex-home")
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        text = "\n".join(out)
        self.assertNotIn("/plugin install", text)
        self.assertNotIn("crossSessionInbound", text)
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {PLUGIN: [{"installPath": str(self.cached)}]}}))
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        self.assertNotIn("crossSessionInbound", "\n".join(out))

    def test_codex_only_machine_needs_no_claude_plugin_or_inbound_gate(self):
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text('{"plugins": {}}')
        self.settings.write_text(json.dumps({"enabledPlugins": {}}))
        (self.tmp / "wake.list").write_text(
            'version = 1\n\n[[entry]]\nname = "review"\nadapter = "codex"\nrelaunch = "on"\n')
        os.environ["AIMOST_CODEX_BIN"] = str(self.tmp / "no-codex")
        os.environ["CODEX_HOME"] = str(self.tmp / "no-codex-home")
        os.environ["AIMOST_MCODE_BIN"] = str(self.tmp / "no-mcode")
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        text = "\n".join(out)
        self.assertNotIn("/plugin install", text)
        self.assertNotIn("crossSessionInbound", text)

    def test_a_claude_role_keeps_the_plugin_and_inbound_gate_required(self):
        (self.tmp / "wake.list").write_text(
            'version = 1\n\n[[entry]]\nname = "review"\nadapter = "claude"\nrelaunch = "on"\n')
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text('{"plugins": {}}')
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("/plugin install" in x for x in out), out)
        (self.tmp / "claude" / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {PLUGIN: [{"installPath": str(self.cached)}]}}))
        self.settings.write_text(json.dumps({"enabledPlugins": {PLUGIN: True}}))
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("crossSessionInbound" in x for x in out), out)




class AdminLeftover(Machine):
    """Admin requests come from the asking role's own bot (admin spec): the token file of the retired ``admin`` bot and an
    ``ADMIN_BOT`` line are read by nothing; ``--check`` names them as unused with the command that removes them, and
    nothing asks through them."""

    def test_a_leftover_admin_token_file(self):
        self.units_current()
        (self.tmp / "config" / "bots" / "w" / "admin").write_text("tok")
        (self.tmp / "wake.list").write_text("review\n")
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        (line,) = [x for x in out if "admin" in x]
        self.assertIn("unused", line)
        self.assertIn(str(self.tmp / "config" / "bots" / "w" / "admin"), line)
        self.assertIn("aimost bot rm admin --forget --via w", line, "the command that removes it")
        firstrun.fix(out=lambda s: None)
        self.assertEqual(sorted(wake_registry.load(self.tmp / "wake.list").entries), ["review"],
                         "not a role to wake: --fix adds nothing for it")

    def test_a_leftover_admin_bot_line(self):
        self.units_current()
        env = self.tmp / "config" / "connections" / "w.env"
        env.write_text(env.read_text() + "ADMIN_BOT=relay\n")
        (self.tmp / "config" / "bots" / "w" / "relay").write_text("tok")
        (self.tmp / "wake.list").write_text("review\n")
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        said = "\n".join(out)
        self.assertIn(f"ADMIN_BOT=relay in {env} is unused", said)
        self.assertIn("aimost connection unset w ADMIN_BOT", said, "the command that removes the line")
        self.assertIn("aimost bot rm relay --forget --via w", said, "and the token file it named")

    def test_nothing_asks_through_it(self):
        from aimost_admin import request
        (self.tmp / "config" / "bots" / "w" / "admin").write_text("tok")
        conn = dict(json.loads(json.dumps({"NAME": "w", "TEAM": "t", "OWNER": "o"})))
        with self.assertRaises(request.RequestError) as e:
            request.asking_bot(conn, role="")
        self.assertEqual(e.exception.code, 2, "no role, no request — the admin bot's token is not a way to ask")


class NoPluginMachine(IsolatedTest):
    def test_services_only_machine_is_not_blamed(self):
        os.environ["AIMOST_CLAUDE_HOME"] = str(self.tmp / "absent")
        out = []
        self.assertEqual(firstrun.check(out=out.append), 0, out)


class GuardCheck(IsolatedTest):
    """``--check`` names, per adapter, which of the guards' harness facts it does not name, and fails for a harness left
    unguarded (delivery: "Setup checks and fixes the first-run chain")."""

    FULL = ("WRITE_TOOLS = {'Bash': 'shell'}\nREAD_TOOLS = ()\nrole_of = lambda hi: None\n"
            "turn_origin = lambda hi, since: 'unknown'\nrefuse = lambda r: ('', r, 2)\n")

    def setUp(self):
        super().setUp()
        os.environ["AIMOST_CLAUDE_HOME"] = str(self.tmp / "absent")   # a services-only machine: the chain itself is quiet
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")
        self.adapters = self.tmp / "adapters"
        self.adapters.mkdir()
        os.environ["AIMOST_ADAPTERS_DIR"] = str(self.adapters)

    def register(self, role, adapter):
        wake_registry.update(self.tmp / "wake.list", lambda e: e.update({role: {"name": role, "adapter": adapter}}))

    def adapter(self, name, source):
        (self.adapters / f"{name}.py").write_text(source)
        self.register(f"{name}-role", name)

    def lines(self):
        out = []
        bad = firstrun.check(out=out.append)
        return bad, out

    def test_bundled_adapters_are_guarded(self):
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        self.assertFalse([x for x in out if "guard" in x or "WRITE_TOOLS" in x], out)

    def test_an_unguarded_harness_is_named(self):
        self.adapter("gemini", "NAME = 'gemini'\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        text = "\n".join(out)
        self.assertIn("the peer guard is not enforced for gemini sessions", text)
        self.assertIn("decide on the marks alone", text)
        self.assertTrue(any("gemini" in x and "WRITE_TOOLS" in x for x in out), out)
        self.assertTrue(any("gemini" in x and "role_of" in x for x in out), out)

    def test_each_missing_fact_has_its_own_line(self):
        from aimost import adapters
        mod = adapters.load("mcode")
        for fact, words in (("WRITE_TOOLS", "not enforced"), ("role_of", "no guard applies"),
                            ("READ_TOOLS", "every tool but the writing ones is refused"),
                            ("turn_origin", "marks alone"), ("refuse", "Claude Code form")):
            with self.subTest(missing=fact), mock.patch.object(mod, fact, None):
                bad, out = self.lines()
                mine = [x for x in out if "mcode" in x and fact in x]
                self.assertEqual(len(mine), 1, out)
                self.assertIn(words, mine[0])
                self.assertEqual(bad, 1 if fact in ("WRITE_TOOLS", "role_of") else 0, out)

    def test_a_third_party_adapter_with_all_the_facts_is_still_unguarded(self):
        self.adapter("probe", self.FULL)
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        mine = [x for x in out if "probe" in x]
        self.assertEqual(len(mine), len(firstrun.GUARD_FACTS), out)
        for line in mine:
            self.assertIn("not bundled", line)
            self.assertIn("hooks read the guards' facts from bundled adapters only", line)
        self.assertTrue(any("WRITE_TOOLS" in x for x in mine), out)
        self.assertTrue(any("role_of" in x for x in mine), out)

    def test_no_guarded_line_without_write_tools_or_role_of(self):
        self.adapter("probe", "READ_TOOLS = ()\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertFalse([x for x in out if re.search(r"(?<!un)guarded", x)], out)

    def test_a_shadowing_file_does_not_change_what_a_bundled_adapter_is_said_to_name(self):
        (self.adapters / "codex.py").write_text("NAME = 'codex'\n")   # shadows the bundled codex for the dispatcher
        self.register("c", "codex")
        bad, out = self.lines()
        self.assertEqual(bad, 0, "the hooks read the bundled codex, and so does the check")
        self.assertFalse([x for x in out if "codex" in x], out)

    def test_an_unreadable_peer_tools_is_named(self):
        cfg = self.tmp / "config"
        cfg.mkdir(exist_ok=True)
        (cfg / "peer-tools").mkdir()   # a directory cannot be read as the file
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("peer-tools" in x and str(cfg / "peer-tools") in x for x in out), out)
        (cfg / "peer-tools").rmdir()
        bad, out = self.lines()
        self.assertEqual(bad, 0, "a missing file is an empty one")
        (cfg / "peer-tools").write_text("mcp__x__read\n")
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        self.assertFalse([x for x in out if "peer-tools" in x], out)

    def test_an_unreadable_peer_state_is_named(self):
        cfg = self.tmp / "config"
        cfg.mkdir(exist_ok=True)
        (cfg / "peer-state").mkdir()   # a directory cannot be read as the file
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("peer-state" in x and str(cfg / "peer-state") in x for x in out), out)
        (cfg / "peer-state").rmdir()
        bad, out = self.lines()
        self.assertEqual(bad, 0, "a missing file is an empty one")
        (cfg / "peer-state").write_text("compact request\n")
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        self.assertFalse([x for x in out if "peer-state" in x], out)

    def test_an_unreadable_api_plugins_is_named(self):
        cfg = self.tmp / "config"
        cfg.mkdir(exist_ok=True)
        (cfg / "api-plugins").mkdir()
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("api-plugins" in x and str(cfg / "api-plugins") in x for x in out), out)
        (cfg / "api-plugins").rmdir()
        self.assertEqual(self.lines()[0], 0, "a missing file allows no plugin")
        (cfg / "api-plugins").write_text("ai-playbooks\n")
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)

    def test_a_broken_api_read_is_named(self):
        cfg = self.tmp / "config"
        cfg.mkdir(exist_ok=True)
        (cfg / "api-read").mkdir()
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("api-read" in x and str(cfg / "api-read") in x for x in out), out)
        (cfg / "api-read").rmdir()
        self.assertEqual(self.lines()[0], 0, "a missing file allows nothing")
        (cfg / "api-read").write_text("ops ai-playbooks\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("api-read" in x and "line 1" in x for x in out), out)
        (cfg / "api-read").write_text("ops ai-playbooks /api/v1/runs/\n")
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)

    def guard_lines(self):
        from aimost import firstrun
        out = []
        bad = firstrun._guard_facts(out.append)
        return bad, out

    def test_a_gateway_bot_without_a_token_is_named(self):
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True, exist_ok=True)
        (cfg / "connections" / "t.env").write_text("URL=http://x\nOWNER=owner\nSESSIONS=ops\nAPI_GATEWAY=gw\n")
        bad, out = self.guard_lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("API_GATEWAY_KEY" in x and "t" in x for x in out), out)
        self.assertTrue(any("API_GATEWAY gw" in x and "token" in x for x in out), out)

    def test_a_gateway_without_key_is_named(self):
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True, exist_ok=True)
        (cfg / "connections" / "t.env").write_text("URL=http://x\nOWNER=owner\nSESSIONS=ops\nAPI_GATEWAY=gw\n")
        (cfg / "bots" / "t").mkdir(parents=True)
        (cfg / "bots" / "t" / "gw").write_text("tok\n")
        bad, out = self.guard_lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("API_GATEWAY_KEY" in x and "t" in x for x in out), out)
        self.assertFalse(any("token" in x for x in out), out)
        (cfg / "connections" / "t.env").write_text(
            "URL=http://x\nOWNER=owner\nSESSIONS=ops\nAPI_GATEWAY=gw\nAPI_GATEWAY_KEY=k\n")
        bad, out = self.guard_lines()
        self.assertEqual(bad, 0, out)


class EdgeAccount(ChatWorld, IsolatedTest):
    """(authority) the edge account is named by the connection, resolved to an id once and remembered; ``--check`` says
    when it is missing or unknown, and warns when the edge's token is within a session's reach."""

    def lines(self, **kw):
        out = []
        bad = cli_setup.check_edge("t", self.conn(), "tok-" + self.role, out.append)
        return bad, out

    def test_setup_resolves_and_remembers_the_id(self):
        self.chat_world("deployer", remember_edge=False)
        out = []
        cli_setup.resolve_edges(out.append)
        self.assertEqual(out, [f"+ t: EDGE_ACCOUNT @edge → {self.edge}"])
        self.assertEqual(attest.remembered_edge(self.conn()), self.edge)
        self.chat.users[self.edge]["username"] = "renamed"      # the id is what is kept, not the login
        self.assertEqual(attest.remembered_edge(self.conn()), self.edge)

    def test_a_changed_login_is_not_remembered_under_the_old_id(self):
        self.chat_world("deployer")
        env = self.tmp / "config" / "connections" / "t.env"
        env.write_text(env.read_text().replace("EDGE_ACCOUNT=edge", "EDGE_ACCOUNT=other"))
        self.assertEqual(attest.remembered_edge(self.conn()), "")

    def test_check_passes_with_a_known_account(self):
        self.chat_world("deployer", remember_edge=False)
        with mock.patch.object(cli_setup, "container_access", lambda: ""):
            bad, out = self.lines()
        self.assertEqual((bad, [l for l in out if "props prefix" not in l]), (0, [f"  ✓ t: EDGE_ACCOUNT @edge → {self.edge}"]))

    def test_check_names_a_missing_or_unknown_account(self):
        self.chat_world("deployer", env="")
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("EDGE_ACCOUNT is not set", out[0])

    def test_check_names_an_account_the_server_does_not_know(self):
        self.chat_world("deployer", env="EDGE_ACCOUNT=nobody\n", remember_edge=False)
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("EDGE_ACCOUNT @nobody not found on the server", out[0])

    def test_warns_when_the_server_is_here_and_the_user_can_run_containers(self):
        self.chat_world("deployer")
        c = dict(self.conn(), URL="http://127.0.0.1:8065")
        with mock.patch.object(cli_setup, "container_access", lambda: "it is in the `docker` group"):
            self.assertIn("docker", cli_setup.edge_reach(c))
            self.assertEqual(cli_setup.edge_reach(dict(c, URL="https://chat.example.org")), "", "the server is elsewhere")
        with mock.patch.object(cli_setup, "container_access", lambda: ""):
            self.assertEqual(cli_setup.edge_reach(c), "", "no container runtime within reach")
        out = []
        with mock.patch.object(cli_setup, "container_access", lambda: "it is in the `docker` group"):
            bad = cli_setup.check_edge("t", c, "tok-deployer", out.append)
        self.assertEqual(bad, 0, "a warning, not a failure")
        self.assertTrue(any(l.startswith("  ! t: the chat server is on this machine and it is in the `docker` group")
                            for l in out), out)

    def test_the_edge_account_is_not_a_bot_of_the_connection(self):
        self.chat_world("deployer", env="EDGE_ACCOUNT=ann-deployer\n", remember_edge=False)
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("is the bot of role deployer", out[-1])

    def test_the_props_prefix_is_compared(self):
        """(edge: "The setup check compares the props prefixes") the edge's prefix, read with ``/agent edge`` through the
        chat server, against the prefix of the process that runs the check."""
        from aimost import names, paths
        mine = names.PREFIX
        other = "chat" if mine != "chat" else "aimost"
        self.chat_world("deployer")
        self.start_edge()
        with mock.patch.object(cli_setup, "container_access", lambda: ""):
            bad, out = self.lines()
            self.assertEqual(bad, 0, out)
            self.assertEqual(out[1], f"  ✓ t: props prefix {mine} — the edge's and this machine's agree",
                             "the line after the edge account line")
            self.assertEqual(self.commands_seen[-1]["command"], "/agent edge")
            self.assertEqual(self.commands_seen[-1]["caller"], self.bot, "called with the first answering bot")
            dm = self.commands_seen[-1]["channel_id"]
            self.assertEqual(self.chat.members[dm], {self.bot, self.edge}, "in its direct message with the edge account")

            self.chat.commands_hook = lambda caller, body: {"text": f"edge 0.2.12 prefix {other}"}
            bad, out = self.lines()
            self.assertEqual(bad, 1, out)
            self.assertIn(f"  ✗ t: props prefix — this machine writes {mine}_*, the edge reads {other}_*: set "
                          f"AIMOST_PROPS_PREFIX={other} where the bridge runs (or {other} in "
                          f"{paths.config_dir() / 'props-prefix'}), then restart the bridge services", out)

            self.chat.commands_hook = lambda caller, body: {"text": "Unknown subcommand `edge`.\n`/agent card` — …"}
            bad, out = self.lines()
            self.assertEqual(bad, 0, out)
            self.assertIn("  ! t: the edge's props prefix not read (the edge answered: Unknown subcommand `edge`.) — an "
                          "edge older than this bridge, or not answering", out)

            for empty in ({}, {"text": ""}):
                self.chat.commands_hook = lambda caller, body, r=empty: r
                bad, out = self.lines()
                self.assertEqual(bad, 0, "an empty answer is a warning")
                self.assertIn("  ! t: the edge's props prefix not read (no answer) — an edge older than this bridge, or "
                              "not answering", out)

            self.chat.commands_hook = None
            bad, out = self.lines()
            self.assertEqual(bad, 0, "an edge that does not answer is a warning")
            self.assertTrue(any(l.startswith("  ! t: the edge's props prefix not read (") for l in out), out)

    def serve_edge(self):
        import http.server
        import threading

        class H(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"version": "x", "props_prefix": "aimost"}')

            def log_message(self, *a):
                pass
        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return srv.server_address[1]

    def test_warns_when_the_edge_answers_from_this_machine(self):
        port = self.serve_edge()
        self.chat_world("deployer", env=f"EDGE_ACCOUNT=edge\nEDGE_PUBLIC=127.0.0.1:{port}\n")
        with mock.patch.object(cli_setup, "container_access", lambda: ""):
            bad, out = self.lines()
        self.assertEqual(bad, 0, "a warning, not a failure")
        self.assertTrue(any(l.startswith("  ! t: the edge answers at 127.0.0.1:%d from this machine" % port) for l in out), out)

    def test_no_warning_when_the_edge_does_not_answer_from_here(self):
        port = self.serve_edge()
        self.chat_world("deployer", env=f"EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge-host-that-does-not-exist.invalid:{port}\n")
        with mock.patch.object(cli_setup, "container_access", lambda: ""):
            bad, out = self.lines()
        self.assertEqual([l for l in out if "props prefix" not in l], [f"  ✓ t: EDGE_ACCOUNT @edge → {self.edge}"])


class CardRights(ChatWorld, IsolatedTest):
    """(edge: "No role's bot can change a card") ``--check`` reads every bot's system, team and channel roles, resolved to
    permissions, and fails on the right to edit or delete other people's posts."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer")
        self.chat.team_members[self.team] = {self.bot, self.rogue, self.ann}

    def lines(self):
        out = []
        bad = cli_setup.check_card_rights("t", self.conn(), out.append)
        return bad, out

    def test_default_roles_pass(self):
        bad, out = self.lines()
        self.assertEqual((bad, out), (0, ["  ✓ t: no bot holds edit_others_posts or delete_others_posts"]))

    def test_a_bot_that_may_edit_others_posts_fails(self):
        self.chat.team_roles[(self.bot, self.team)] = "team_user team_admin"          # made team administrator
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertEqual(len(out), 1, out)
        self.assertIn("deployer", out[0])
        self.assertIn("edit_others_posts", out[0])
        self.assertIn("team", out[0])

    def test_a_system_role_fails_too(self):
        self.chat.users[self.rogue]["roles"] = "system_user system_admin"
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("rogue", out[0])
        self.assertIn("delete_others_posts", out[0])

    def test_a_channel_role_fails_too(self):
        self.chat.role_perms["channel_admin"] = ["manage_channel_roles", "delete_others_posts"]   # a permission scheme's grant
        self.chat.channel_roles[(self.bot, self.dm)] = "channel_user channel_admin"
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("delete_others_posts", out[0])
        self.assertIn("channel", out[0])

    def test_the_check_runs_in_setup_check(self):
        self.chat.team_roles[(self.bot, self.team)] = "team_user team_admin"
        out = []
        bad = cli_setup.check(out=out.append)
        self.assertEqual(bad, 1)
        self.assertTrue(any("edit_others_posts" in line for line in out), out)


if __name__ == "__main__":
    unittest.main()


class Units(IsolatedTest):
    """(delivery) ``aimost setup`` installs the harness daemon's unit under the owner's cap."""

    def install(self, **env):
        from unittest import mock
        from aimost import install
        with mock.patch.dict(os.environ, env), \
                mock.patch.object(install.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="", stderr="")):
            install.install_systemd(start=False, out=lambda s: None)
        return install.unit_dir() / "aimost-claude-daemon.service"

    def test_the_daemon_unit_carries_the_cap(self):
        unit = self.install(AIMOST_BG_MEM="32G")
        text = unit.read_text()
        self.assertIn("MemoryMax=32G", text)
        self.assertIn("MemorySwapMax=0", text)
        self.assertIn("daemon run", text)
        self.assertIn("Restart=always", text)
        os.environ.pop("AIMOST_BG_MEM", None)
        self.assertIn("MemoryMax=50%", self.install().read_text())

    def test_with_the_cap_off_there_is_no_unit(self):
        self.install()
        self.assertFalse(self.install(AIMOST_BG_MEM="off").exists())


class CodexCheck(IsolatedTest):
    """``--check`` reports the bridge's Codex block where Codex is on the machine (delivery: "Setup writes the Codex hooks
    next to the owner's own")."""

    def setUp(self):
        super().setUp()
        os.environ["AIMOST_CLAUDE_HOME"] = str(self.tmp / "absent")   # a services-only machine: the chain is quiet
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")
        self.home = self.tmp / "codex-home"
        self.home.mkdir()
        os.environ["CODEX_HOME"] = str(self.home)
        self.codex = self.tmp / "bin" / "codex"
        self.codex.parent.mkdir()
        self.features("true")
        os.environ["AIMOST_CODEX_BIN"] = str(self.codex)
        shell = self.tmp / "login-shell"
        shell.write_text("#!/bin/sh\necho /usr/local/bin/aimost\n")
        shell.chmod(0o755)
        os.environ["AIMOST_LOGIN_SHELL"] = str(shell)
        self.addCleanup(os.environ.pop, "AIMOST_LOGIN_SHELL", None)

    def features(self, hooks):
        self.codex.write_text(f"#!/bin/sh\n[ \"$1 $2\" = 'features list' ] && printf 'apps   stable   true\\n"
                              f"hooks                stable             {hooks}\\n'\n")
        self.codex.chmod(0o755)

    def lines(self):
        from aimost import codex_setup
        out = []
        bad = codex_setup.check(out=out.append)
        return bad, out

    def setup_block(self):
        from aimost import codex_setup
        codex_setup.install(out=lambda s: None)

    def hooks(self):
        return json.loads((self.home / "hooks.json").read_text())

    def codex_role(self):
        (self.tmp / "wake.list").write_text('version = 1\n\n[[entry]]\nname = "cx"\nadapter = "codex"\n')

    def test_missing_block(self):
        self.codex_role()
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("✗" in x and "aimost setup --codex" in x for x in out), out)
        out2 = []
        firstrun.check(out=out2.append)
        self.assertTrue(any("aimost setup --codex" in x for x in out2), "the first-run check carries the Codex lines")

    def test_missing_block_without_a_codex_role_is_not_a_fault(self):
        (self.tmp / "wake.list").write_text('version = 1\n\n[[entry]]\nname = "cl"\n')
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        self.assertTrue(any("✓" in x and "no role of the wake list runs on it" in x for x in out), out)
        os.environ["AIMOST_DEFAULT_ADAPTER"] = "codex"
        self.addCleanup(os.environ.pop, "AIMOST_DEFAULT_ADAPTER", None)
        self.assertEqual(self.lines()[0], 1, "an unlisted role may run on Codex: the hooks are needed")

    def test_no_codex(self):
        os.environ["AIMOST_CODEX_BIN"] = str(self.tmp / "no-codex")
        os.environ["CODEX_HOME"] = str(self.tmp / "no-codex-home")
        bad, out = self.lines()
        self.assertEqual((bad, out), (0, []))
        out2 = []
        firstrun.check(out=out2.append)
        self.assertFalse([x for x in out2 if "codex" in x.lower() and "adapter" not in x], out2)

    def test_codex_home_alone_is_codex(self):
        self.codex_role()
        os.environ["AIMOST_CODEX_BIN"] = str(self.tmp / "no-codex")
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("aimost setup --codex" in x for x in out), out)

    def test_current(self):
        self.setup_block()
        bad, out = self.lines()
        self.assertTrue(any("✓" in x and "current" in x for x in out), out)
        self.assertTrue(any("/hooks" in x and "Settings → Hooks" in x for x in out), out)

    def test_missing_shim_is_failed_not_current(self):
        from aimost import codex_setup
        self.setup_block()
        codex_setup.shim_path().unlink()
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("✗" in x and "missing" in x and "aimost setup --codex" in x for x in out), out)
        self.assertFalse([x for x in out if "✓" in x and "current" in x], out)

    def test_a_non_executable_shim_is_failed(self):
        from aimost import codex_setup
        self.setup_block()
        codex_setup.shim_path().chmod(0o644)
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("✗" in x and "not executable" in x and "aimost setup --codex" in x for x in out), out)

    def test_missing_code_root_is_failed(self):
        from aimost import codex_setup
        self.setup_block()
        codex_setup.code_root_file().unlink()
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("✗" in x and "runs no code" in x and "aimost setup --codex" in x for x in out), out)
        self.assertFalse([x for x in out if "✓" in x and "current" in x], out)
        codex_setup.code_root_file().write_text(str(self.tmp / "gone") + "\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("✗" in x and "runs no code" in x and str(self.tmp / "gone") in x for x in out), out)

    def test_a_non_executable_hook_in_the_code_root_is_failed(self):
        from aimost import codex_setup
        self.setup_block()
        root = self.tmp / "code"
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        codex_setup.code_root_file().write_text(str(root) + "\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("✗" in x and "runs no code" in x and "aimost setup --codex" in x for x in out), out)
        self.assertFalse([x for x in out if "✓" in x and "current" in x], out)

    def test_stale(self):
        self.setup_block()
        doc = self.hooks()
        doc["hooks"]["PreToolUse"][1]["matcher"] = "^Bash$"
        (self.home / "hooks.json").write_text(json.dumps(doc))
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("stale" in x and "aimost setup --codex" in x for x in out), out)

    def test_partial(self):
        self.setup_block()
        doc = self.hooks()
        del doc["hooks"]["Stop"]
        (self.home / "hooks.json").write_text(json.dumps(doc))
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("partly" in x and "Stop" in x and "aimost setup --codex" in x for x in out), out)

    def test_trust_state(self):
        from aimost import codex_setup
        self.setup_block()
        if codex_setup.tomllib() is None:
            self.skipTest("this Python reads no TOML")
        bad, out = self.lines()
        self.assertTrue(any("not trusted" in x and "/hooks" in x for x in out), out)
        self.assertEqual(bad, 1)
        keys = [f"{self.home / 'hooks.json'}:{codex_setup.snake(ev)}:{gi}:{hi}"
                for ev, gi, hi, _ in codex_setup.bridge_positions(self.hooks())]
        (self.home / "config.toml").write_text("".join(f'[hooks.state.{json.dumps(k)}]\ntrusted_hash = "sha256:x"\n\n'
                                                       for k in keys))
        bad, out = self.lines()
        self.assertEqual(bad, 0, out)
        self.assertTrue(any("trusted" in x and "not trusted" not in x for x in out), out)
        (self.home / "config.toml").write_text("".join(f'[hooks.state.{json.dumps(k)}]\ntrusted_hash = "sha256:x"\n\n'
                                                       for k in keys[1:]))
        bad, out = self.lines()
        self.assertTrue(any("1 of 6" in x and "not trusted" in x for x in out), out)
        with mock.patch.object(codex_setup, "tomllib", return_value=None):
            bad, out = self.lines()
        self.assertTrue(any("cannot tell" in x and "/hooks" in x and "Settings → Hooks" in x for x in out), out)

    def test_hand_copied_block_warned(self):
        self.setup_block()
        doc = self.hooks()
        doc["hooks"]["UserPromptSubmit"].insert(0, {"hooks": [
            {"type": "command", "command": "aimost-hook inbox --harness codex", "timeout": 30}]})
        (self.home / "hooks.json").write_text(json.dumps(doc))
        bad, out = self.lines()
        warn = [x for x in out if "hand-copied" in x]
        self.assertTrue(warn, out)
        self.assertIn("both", warn[0])
        self.assertIn("UserPromptSubmit group 1", warn[0])

    def test_hooks_feature_off(self):
        self.setup_block()
        self.features("false")
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("features.hooks" in x and "codex features enable hooks" in x for x in out), out)

    def test_a_failing_features_query_is_not_read_as_hooks_off(self):
        from aimost import codex_setup
        self.setup_block()
        for value in ("true", "false"):
            self.codex.write_text(f"#!/bin/sh\nprintf 'apps   stable   true\\nhooks stable {value}\\n'\nexit 1\n")
            self.codex.chmod(0o755)
            self.assertIsNone(codex_setup._hooks_feature(), f"a failing query printing hooks {value} cannot tell")
        self.codex.write_text("#!/bin/sh\nprintf 'hooks stable false\\n'\nexit 1\n")
        self.codex.chmod(0o755)
        bad, out = self.lines()
        self.assertFalse([x for x in out if "features.hooks" in x], out)

    def test_login_shell(self):
        self.setup_block()
        Path(os.environ["AIMOST_LOGIN_SHELL"]).write_text("#!/bin/sh\nexit 1\n")
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("login shell" in x for x in out), out)

    def test_invalid_json(self):
        (self.home / "hooks.json").write_text("{")
        bad, out = self.lines()
        self.assertEqual(bad, 1)
        self.assertTrue(any("not valid JSON" in x for x in out), out)
