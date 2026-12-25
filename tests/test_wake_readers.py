"""The readers of the wake registry (delivery: "The wake registry belongs to the bridge and is written through its CLI",
"Session mode" — the broken registry keeps the role's shape, "aimost setup --check" — the registry shape the running
dispatcher cannot read): ``inbox.mode_of``, ``firstrun`` and the dispatcher's ``wake_entries``/``pass_once`` read and
write the registry through ``wake_registry``, never lines."""

from __future__ import annotations

import helpers  # noqa: F401
import hashlib
import json
import os
import re
import sys
import unittest

import test_dispatch as td
from helpers import IsolatedTest

import aimost
from aimost import dispatch, firstrun, inbox, install, paths, wake_registry

NEITHER = 'name = "foo"\n[[entry]]\nname = "baz"\n'     # TOML-looking, not a legal registry; the scan finds foo and baz
NEWER = 'version = 2\n\n[[entry]]\nname = "foo"\n'
GOOD = 'version = 1\n\n[[entry]]\nname = "steward"\nadapter = "claude"\nrelaunch = "on"\n\n[[entry]]\nname = "other"\n'
NO_BOT = lambda r: False   # noqa: E731


class ModeOf(IsolatedTest):
    def put(self, text):
        paths.wake_list().parent.mkdir(parents=True, exist_ok=True)
        paths.wake_list().write_text(text)

    def test_role_in_a_toml_registry_is_chat(self):
        self.put(GOOD)
        self.assertEqual(inbox.mode_of("other", has_bot=NO_BOT), ("chat", "wake list"))
        self.assertEqual(inbox.mode_of("stranger", has_bot=NO_BOT)[0], "cli")

    def test_role_in_a_legacy_file_is_chat(self):
        self.put("steward --model sonnet\nside cmd echo hi\n")
        self.assertEqual(inbox.mode_of("steward", has_bot=NO_BOT), ("chat", "wake list"))
        self.assertEqual(inbox.mode_of("side", has_bot=NO_BOT), ("chat", "wake list"))

    def test_an_entry_with_an_unknown_field_keeps_its_role_chat(self):
        self.put('version = 1\n\n[[entry]]\nname = "foo"\nfuture = "x"\n')
        self.assertEqual(inbox.mode_of("foo", has_bot=NO_BOT)[0], "chat")

    def test_a_registry_that_does_not_load_keeps_the_recovered_names_chat(self):
        for text in (NEITHER, NEWER):
            self.put(text)
            self.assertEqual(inbox.mode_of("foo", has_bot=NO_BOT)[0], "chat", text)
        self.put(NEITHER)
        self.assertEqual(inbox.mode_of("baz", has_bot=NO_BOT)[0], "chat")

    def test_scan_interprets_nothing_but_names(self):
        # a name that fails NAME_RE is not recovered; a `cmd` word or a model is no name
        self.put('name = "../x"\ncmd = ["worker"]\nmodel = "y"\n[[entry\n')
        for role in ("worker", "y", "x"):
            self.assertEqual(inbox.mode_of(role, has_bot=NO_BOT)[0], "cli", role)

    def test_nothing_recovers_derives_unlisted_and_names_the_file(self):
        self.put("[[[\n= = =\n")
        mode, source = inbox.mode_of("foo", has_bot=NO_BOT)
        self.assertEqual(mode, "cli")
        self.assertIn(str(paths.wake_list()), source)
        self.assertEqual(inbox.mode_of("bar", has_bot=lambda r: True)[0], "chat", "an own bot still decides")

    def test_no_registry_at_all_stays_plain_default(self):
        self.assertEqual(inbox.mode_of("foo", has_bot=NO_BOT), ("cli", "default"))


class FirstRunRegistry(IsolatedTest):
    def setUp(self):
        super().setUp()
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True)
        (cfg / "connections" / "w.env").write_text("URL=http://127.0.0.1:1\nTEAM=t\nOWNER=o\nSESSIONS=review\n")
        (cfg / "bots" / "w").mkdir(parents=True)
        (cfg / "bots" / "w" / "review").write_text("tok")
        self.home = self.tmp / "claude"
        self.cached = self.home / "plugins" / "cache" / "ai-most" / "ai-most" / aimost.__version__
        (self.cached / "src" / "aimost").mkdir(parents=True)
        (self.cached / "src" / "aimost" / "__init__.py").write_text(
            f'__version__ = "{aimost.__version__}"\n')
        (self.home / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {firstrun.PLUGIN_KEY: [{"installPath": str(self.cached)}]}}))
        settings = self.home / "settings.json"
        settings.write_text(json.dumps({"enabledPlugins": {firstrun.PLUGIN_KEY: True}, "crossSessionInbound": "accept"}))
        self.units = self.tmp / "units"
        self.units.mkdir()
        self.registry = self.tmp / "wake.list"
        for k, v in (("AIMOST_CLAUDE_HOME", str(self.home)), ("AIMOST_CLAUDE_SETTINGS", str(settings)),
                     ("AIMOST_UNIT_DIR", str(self.units)), ("AIMOST_SYSTEMCTL", self.true_program()),
                     ("AIMOST_WAKE_LIST", str(self.registry)), ("AIMOST_SERVICE_MANAGER", "systemd")):
            os.environ[k] = v

    def unit_at(self, version):
        """The dispatch unit running a given release (and the link unit beside it, current)."""
        code = self.tmp / f"code-{version}"
        (code / "aimost").mkdir(parents=True, exist_ok=True)
        (code / "aimost" / "__init__.py").write_text(f'__version__ = "{version}"\n')
        (self.units / "aimost-dispatch.service").write_text(f"Environment=PYTHONPATH={code}\n")
        (self.units / "aimost-link.service").write_text(f"Environment=PYTHONPATH={self.cached / 'src'}\n")

    def check(self):
        out = []
        firstrun.check(out=out.append)
        return out

    def test_check_advises_the_writer_for_a_toml_registry_not_a_bare_line(self):
        self.registry.write_text('version = 1\n\n[[entry]]\nname = "keep"\n')
        text = "\n".join(self.check())
        self.assertIn("aimost wake add review", text)
        self.assertNotIn("add the line", text)

    def test_fix_adds_a_missing_role_through_the_writer_and_touches_nothing_else(self):
        self.registry.write_text('version = 1\n\n[[entry]]\nname = "keep"\nadapter = "codex"\n'
                                 'args = ["-C", "/srv"]\nmodel = "m1"\n')
        firstrun.fix(out=lambda s: None)
        r = wake_registry.load(self.registry)
        self.assertEqual(r.shape, "toml")
        self.assertEqual(sorted(r.entries), ["keep", "review"])
        self.assertEqual(r.entries["keep"]["adapter"], "codex")
        self.assertEqual(r.entries["keep"]["args"], ["-C", "/srv"])
        self.assertEqual(r.entries["keep"]["model"], "m1")
        self.assertNotIn("\nreview\n", self.registry.read_text(), "a line was never appended")

    def test_fix_leaves_a_registry_that_does_not_load_unwritten(self):
        self.registry.write_text(NEITHER)
        out = []
        firstrun.fix(out=out.append)
        self.assertEqual(self.registry.read_text(), NEITHER)
        self.assertTrue(any(str(self.registry) in line for line in out), out)

    def test_fix_migrates_a_legacy_file_only_behind_a_provably_current_unit(self):
        self.registry.write_text("keep\n")
        self.unit_at(aimost.__version__)   # "provably current" is the running release, which later releases move
        out = []
        firstrun.fix(out=out.append)
        self.assertEqual(sorted(wake_registry.load(self.registry).entries), ["keep", "review"])

    def test_fix_refuses_to_migrate_under_an_unknown_reader(self):
        self.registry.write_text("keep\n")
        os.environ["AIMOST_SERVICE_MANAGER"] = "launchd"
        out = []
        firstrun.fix(out=out.append)
        self.assertEqual(self.registry.read_text(), "keep\n")
        self.assertTrue(any("aimost setup --fix" in line or "not provably current" in line for line in out), out)

    def test_check_cannot_tell_when_the_unit_version_is_unknown(self):
        self.registry.write_text(GOOD)   # no dispatch unit at all
        out = self.check()
        line = [x for x in out if "cannot tell" in x]
        self.assertEqual(len(line), 1, out)
        self.assertIn(str(self.registry), line[0])
        self.assertFalse(any("cannot read" in x for x in out), out)

    def test_check_cannot_tell_under_launchd_either(self):
        os.environ["AIMOST_SERVICE_MANAGER"] = "launchd"
        self.registry.write_text(GOOD)
        self.assertTrue(any("cannot tell" in x for x in self.check()))

    def test_check_names_a_toml_registry_under_a_lagging_unit(self):
        self.registry.write_text(GOOD)
        self.unit_at("0.1.1")
        out = self.check()
        line = [x for x in out if str(self.registry) in x and "cannot read" in x]
        self.assertEqual(len(line), 1, out)
        self.assertIn("0.1.1", line[0])
        self.assertIn("aimost setup --fix", line[0])
        self.assertEqual(firstrun.check(out=lambda s: None), 1)

    def test_check_is_quiet_about_the_shape_for_a_unit_that_reads_toml(self):
        self.registry.write_text(GOOD + '\n[[entry]]\nname = "review"\n')
        self.unit_at(firstrun.TOML_REGISTRY_FIRST_RELEASE)
        out = self.check()
        self.assertFalse(any("cannot tell" in x or "cannot read" in x for x in out), out)

    def test_check_is_quiet_about_the_shape_for_a_legacy_file_under_any_unit(self):
        self.registry.write_text("review\n")
        self.unit_at("0.1.1")
        self.assertFalse(any(str(self.registry) in x and "cannot" in x for x in self.check()), self.check())

    def test_check_names_the_registry_that_does_not_load_and_still_sees_recovered_roles(self):
        self.registry.write_text('name = "review"\n[[entry\n')
        self.unit_at(firstrun.TOML_REGISTRY_FIRST_RELEASE)
        out = self.check()
        self.assertTrue(any(str(self.registry) + ":1" in x for x in out), out)
        self.assertFalse(any("role review is not in" in x for x in out), out)

    def test_the_floor_is_a_named_constant_not_the_running_version(self):
        self.assertEqual(firstrun.TOML_REGISTRY_FIRST_RELEASE, "0.1.25")
        # the floor is the release that ships the reader: it never rises with later releases
        self.assertLessEqual(install._version_key(firstrun.TOML_REGISTRY_FIRST_RELEASE),
                             install._version_key(aimost.__version__))


class DispatcherReadsTheRegistry(td.DispatchTest):
    def relay(self):
        cfg = paths.config_dir()
        (cfg / "connections").mkdir(parents=True, exist_ok=True)
        (cfg / "connections" / "w.env").write_text("URL=http://127.0.0.1:1\nTEAM=t\nOWNER=o\nRELAY=hub\nSESSIONS=*\n")
        (cfg / "bots" / "w").mkdir(parents=True, exist_ok=True)
        (cfg / "bots" / "w" / "hub").write_text("tok")

    def put(self, text):
        paths.wake_list().write_bytes(text.encode())   # these bytes, no newline translation (the alert hashes them)

    def test_entries_keep_their_keys_from_a_toml_registry(self):
        self.put('version = 1\n\n[[entry]]\nname = "steward"\nmodel = "sonnet"\n\n[[entry]]\nname = "side"\n'
                 'cmd = ["sh", "-c", "echo hi"]\n')
        e = dispatch.wake_entries()
        self.assertEqual(e["steward"]["listed"], True)
        self.assertEqual(e["steward"]["model"], "sonnet")
        self.assertIsNone(e["steward"]["cmd"])
        self.assertEqual(e["side"]["cmd"], "echo hi")

    def test_a_listed_role_is_woken_as_before(self):
        self.put(GOOD)
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertEqual(self.n("-p --model haiku"), 1)
        self.set_agents([])
        self.box.put("two")
        self.once()
        self.assertEqual(self.n("--resume SID-1"), 1)

    def test_a_legacy_file_still_wakes(self):
        self.wake_list("steward --model sonnet")
        self.once()
        self.assertIn("--resume SID-1 --model sonnet", self.calls())

    def test_an_own_command_entry_in_toml_runs_through_sh_c(self):
        out = self.tmp / "out"
        self.put(f'version = 1\n\n[[entry]]\nname = "steward"\ncmd = ["sh", "-c", "touch {out.as_posix()}"]\n')
        self.once()
        self.assertTrue(out.exists())

    def test_an_argv_cmd_reaches_the_launch_as_one_element_each(self):
        out = self.tmp / "out"
        touch = [sys.executable, "-c", "import sys; open(sys.argv[1], 'w')"]   # a program on every OS
        self.put(f'version = 1\n\n[[entry]]\nname = "steward"\ncmd = {json.dumps(touch + [str(out), "a;b"])}\n')
        self.once()
        self.assertTrue(out.exists())
        self.assertFalse((self.tmp / "b").exists(), "the semicolon was no shell syntax")

    def test_an_unreadable_registry_wakes_nobody_and_alerts_once_per_content(self):
        self.relay()
        self.put(NEITHER)
        self.once()
        self.assertEqual(self.calls(), "", "nobody woken")
        self.assertEqual(self.dlog().count("ALERT"), 1, self.dlog())
        self.assertIn(str(paths.wake_list()), self.dlog())
        rec = self.nrecs.recs["registry-unreadable"]
        self.assertEqual((rec["via"], rec["role"]), ("w", "hub"))
        self.assertIn(str(paths.wake_list()), rec["text"])
        self.once()
        self.once()
        self.assertEqual(self.dlog().count("ALERT"), 1, "same bytes: no new ALERT")
        self.assertEqual(len([c for c in self.nrecs.calls if c[:2] == ("tell", "registry-unreadable")]), 1,
                         "same bytes: no new notice")
        os.utime(paths.wake_list(), (1, 1))   # a touch is not a change
        self.once()
        self.assertEqual(len([c for c in self.nrecs.calls if c[:2] == ("tell", "registry-unreadable")]), 1,
                         "mtime does not count")
        self.put(NEWER)
        self.once()
        self.assertEqual(len([c for c in self.nrecs.calls if c[:2] == ("tell", "registry-unreadable")]), 2,
                         "changed bytes: the same notice is edited")
        self.assertEqual(len(self.nrecs.recs), 1)
        self.assertEqual(self.dlog().count("ALERT"), 2)
        self.assertIn("version 2", self.notice("registry-unreadable"))

    def test_a_registry_that_heals_wakes_again_and_a_new_break_alerts_again(self):
        self.relay()
        self.put(NEITHER)
        self.once()
        self.assertIn("registry-unreadable", self.nrecs.recs)
        self.put(GOOD)
        self.set_agents([{"name": "steward", "sessionId": "SID-1", "status": "idle"}])
        self.once()
        self.assertNotIn("registry-unreadable", self.nrecs.recs, "the notice goes when the registry loads")
        self.assertEqual(self.n("-p --model haiku"), 1)
        self.put(NEITHER)
        self.once()
        self.assertIn("registry-unreadable", self.nrecs.recs)
        self.assertEqual(len([c for c in self.nrecs.calls if c[:2] == ("tell", "registry-unreadable")]), 2)

    def test_the_alert_is_keyed_on_a_hash_of_the_bytes(self):
        self.relay()
        self.put(NEITHER)
        self.once()
        st = (paths.inbox_dir() / "registry-alert.json").read_text()
        self.assertIn(hashlib.sha256(NEITHER.encode()).hexdigest(), st)

    def test_no_relay_no_dm_but_the_alert_stays(self):
        self.put(NEITHER)
        self.once()
        self.assertEqual(self.posted(), "")
        self.assertEqual(self.dlog().count("ALERT"), 1)

    def test_an_unknown_field_entry_is_not_woken_and_the_owner_is_told(self):
        self.relay()
        self.put('version = 1\n\n[[entry]]\nname = "steward"\nsandbox = "x"\n')
        self.once()
        self.assertEqual((self.calls(), self.n("--resume")), ("", 0), "nothing woken for it")
        self.assertNotIn("nobody to wake", self.dlog())
        self.assertEqual(self.dlog().count("ALERT"), 1)
        self.assertIn("sandbox", self.dlog())
        rec = self.nrecs.recs["registry-unknown:steward"]
        self.assertEqual((rec["via"], rec["role"]), ("w", "hub"))
        self.assertIn("steward", rec["text"])
        self.assertIn("sandbox", rec["text"])
        told = lambda: len([c for c in self.nrecs.calls if c[:2] == ("tell", "registry-unknown:steward")])
        for _ in range(3):
            self.once()
        self.assertEqual((self.dlog().count("ALERT"), told()), (1, 1), "not per pass")
        os.utime(paths.wake_list(), (1, 1))
        self.once()
        self.assertEqual(told(), 1, "a touch is not a change")
        # the ALERT line comes again after an hour; the notice only after the content changes
        st = paths.inbox_dir() / "registry-unknown.json"
        d = json.loads(st.read_text())
        d["alert"]["steward"] -= 7200
        st.write_text(json.dumps(d))
        self.once()
        self.assertEqual((self.dlog().count("ALERT"), told()), (2, 1))
        self.put('version = 1\n\n[[entry]]\nname = "steward"\nsandbox = "y"\n')
        self.once()
        self.assertEqual(told(), 2, "changed content: the same notice is edited")
        self.assertEqual(len(self.nrecs.recs), 1)
        self.assertIn("sandbox", self.notice("registry-unknown:steward"))

    def test_an_unknown_field_entry_does_not_stop_the_known_ones(self):
        self.put('version = 1\n\n[[entry]]\nname = "steward"\nsandbox = "x"\n\n[[entry]]\nname = "side"\n'
                 'relaunch = "on"\n')
        self.session("side", sid="SID-2")
        inbox.Inbox("side").put("x")
        self.once()
        self.assertEqual(self.n("--resume SID-2"), 1)

    def test_entries_learn_the_adapter_and_relaunch_keys(self):
        self.put('version = 1\n\n[[entry]]\nname = "a"\nadapter = "codex"\nargs = ["-C", "/x"]\n\n[[entry]]\n'
                 'name = "b"\nrelaunch = "off"\n')
        e = dispatch.wake_entries()
        self.assertEqual((e["a"]["adapter"], e["a"]["listed"], e["a"]["args"]), ("codex", True, ["-C", "/x"]))
        self.assertEqual((e["b"]["adapter"], e["b"]["relaunch"]), ("claude", "off"))


class DefaultRelaunchReader(IsolatedTest):
    """delivery: "the installation's default relaunch" — a value that is not on, warn or off is named in the log once and
    read as warn; the default never reaches the file (a rewrite does not make it the entry's own)."""

    def setUp(self):
        super().setUp()
        dispatch._told.clear()

    def put(self, text):
        paths.wake_list().parent.mkdir(parents=True, exist_ok=True)
        paths.wake_list().write_text(text)

    def log(self):
        try:
            return (paths.inbox_dir() / "dispatch.log").read_text()
        except FileNotFoundError:
            return ""

    def entries(self, value):
        old = os.environ.get("AIMOST_DEFAULT_RELAUNCH")
        os.environ["AIMOST_DEFAULT_RELAUNCH"] = value
        try:
            return dispatch.wake_entries()
        finally:
            os.environ.pop("AIMOST_DEFAULT_RELAUNCH", None) if old is None else os.environ.update(AIMOST_DEFAULT_RELAUNCH=old)

    def test_a_value_that_is_not_on_warn_or_off_is_named_once_and_read_as_warn(self):
        self.put('version = 1\n\n[[entry]]\nname = "a"\n\n[[entry]]\nname = "b"\nrelaunch = "on"\n')
        for _ in range(3):
            got = self.entries("yes")
        self.assertEqual((got["a"]["relaunch"], got["b"]["relaunch"]), ("warn", "on"))
        self.assertEqual(self.log().count("AIMOST_DEFAULT_RELAUNCH"), 1)
        self.assertIn("'yes'", self.log())

    def test_the_valid_values_are_read_silently(self):
        self.put('version = 1\n\n[[entry]]\nname = "a"\n')
        for v in ("on", "off", "warn"):
            self.assertEqual(self.entries(v)["a"]["relaunch"], v)
        self.assertNotIn("AIMOST_DEFAULT_RELAUNCH", self.log())

    def test_the_default_is_not_written_back_by_a_rewrite(self):
        self.put('version = 1\n\n[[entry]]\nname = "a"\n')
        os.environ["AIMOST_DEFAULT_RELAUNCH"] = "on"
        self.addCleanup(os.environ.pop, "AIMOST_DEFAULT_RELAUNCH", None)
        wake_registry.update(paths.wake_list(), lambda e: e)
        self.assertNotIn("relaunch", paths.wake_list().read_text())


if __name__ == "__main__":
    unittest.main()
