"""``aimost setup --opencode`` writes the bridge's plugin for OpenCode V2: the plugin file and its hook shim under the
bridge's config, the plugin in OpenCode's config ``plugins``, the hook entry and the bridge's skills (delivery spec:
"Setup writes the ``opencode`` plugin and skills next to the owner's own")."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from unittest import mock

from helpers import IsolatedTest

from aimost import codex_setup, opencode_setup, paths

SKILL_NAMES = ("inbox", "remind", "session-mode")


class OpencodeSetupTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "opencode-home"
        self.home.mkdir()
        os.environ["AIMOST_OPENCODE_HOME"] = str(self.home)
        self.file = self.home / "opencode.json"
        self.root = Path(codex_setup.__file__).resolve().parents[2]
        shell = self.tmp / "login-shell"
        shell.write_text("#!/bin/sh\necho /usr/local/bin/aimost\n")
        shell.chmod(0o755)
        os.environ["AIMOST_LOGIN_SHELL"] = str(shell)
        self.out = []

    def write(self, doc, path=None):
        (path or self.file).write_text(json.dumps(doc, indent=1))

    def doc(self, path=None):
        return json.loads((path or self.file).read_text())

    def setup(self, **kw):
        self.out = []
        return opencode_setup.install(out=self.out.append, root=kw.pop("root", self.root), **kw)

    def remove(self):
        self.out = []
        return opencode_setup.remove(out=self.out.append)

    def backups(self):
        return sorted(p.name for p in self.home.glob("opencode.json*.aimost-*.bak"))

    def said(self):
        return "\n".join(self.out)


class ConfigFile(OpencodeSetupTest):
    def test_empty(self):
        self.assertEqual(self.setup(), 0, self.out)
        doc = self.doc()
        self.assertEqual(doc, {"plugins": [opencode_setup.entry()]})
        self.assertTrue(Path(opencode_setup.entry()).is_absolute())
        self.assertEqual(self.backups(), [], "nothing to back up")
        self.assertIn("reload", self.said())

    def test_owner_entries_kept_and_the_entry_appended(self):
        self.write({"model": "opencode/big-pickle", "plugins": ["/opt/other-plugin"], "providers": {"x": {"package": "p"}}})
        before = self.file.read_text()
        self.assertEqual(self.setup(), 0, self.out)
        doc = self.doc()
        self.assertEqual(doc["plugins"], ["/opt/other-plugin", opencode_setup.entry()], "the owner's entry first")
        self.assertEqual(doc["model"], "opencode/big-pickle")
        self.assertEqual(doc["providers"], {"x": {"package": "p"}})
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual((self.home / self.backups()[0]).read_text(), before)

    def test_twice_is_a_no_op(self):
        self.write({"plugins": ["/opt/other-plugin"]})
        self.setup()
        text, mtime, baks = self.file.read_text(), self.file.stat().st_mtime_ns, self.backups()
        self.assertEqual(self.setup(), 0)
        self.assertEqual((self.file.read_text(), self.file.stat().st_mtime_ns, self.backups()), (text, mtime, baks))
        self.assertIn("current", self.said())

    def test_an_already_present_entry_is_not_duplicated(self):
        self.write({"plugins": [opencode_setup.entry()]})
        self.assertEqual(self.setup(), 0, self.out)
        self.assertEqual(self.doc()["plugins"], [opencode_setup.entry()])

    def test_jsonc_with_comments_is_refused_and_never_rewritten(self):
        self.file = self.home / "opencode.jsonc"
        text = '{\n  // my comment\n  "plugins": []\n}\n'
        self.file.write_text(text)
        self.assertEqual(self.setup(), 1)
        self.assertEqual(self.file.read_text(), text, "the file is unchanged")
        self.assertEqual(self.backups(), [])
        self.assertIn("JSONC", self.said())
        self.assertIn(opencode_setup.entry(), self.said(), "the entry to add by hand is printed")
        self.assertEqual(self.remove(), 1)

    def test_jsonc_without_comments_is_edited_in_place(self):
        self.file = self.home / "opencode.jsonc"
        self.write({"model": "m"}, self.file)
        self.assertEqual(self.setup(), 0, self.out)
        self.assertEqual(self.doc()["plugins"], [opencode_setup.entry()], "the existing .jsonc is the file edited")
        self.assertFalse((self.home / "opencode.json").exists())

    def test_invalid_json_refused(self):
        self.file.write_text('{"plugins": [')
        self.assertEqual(self.setup(), 1)
        self.assertEqual(self.file.read_text(), '{"plugins": [')
        self.assertEqual(self.backups(), [])
        self.assertIn("not plain JSON", self.said())
        self.file.write_text("[1]")
        self.assertEqual(self.setup(), 1)

    def test_a_plugins_value_that_is_not_a_list_is_refused(self):
        self.write({"plugins": {"a": 1}})
        before = self.file.read_text()
        self.assertEqual(self.setup(), 1)
        self.assertEqual(self.file.read_text(), before)
        self.assertIn("not a list", self.said())

    def test_an_empty_or_whitespace_only_file_is_valid_empty_json(self):
        for text in ("", " \n\t\n"):
            self.file.write_text(text)
            self.assertEqual(self.setup(), 0, self.out)
            self.assertEqual(self.doc(), {"plugins": [opencode_setup.entry()]})
            self.file.unlink()

    def test_remove_takes_only_the_bridge_entry(self):
        self.write({"plugins": ["/opt/other-plugin"], "model": "m"})
        self.setup()
        self.assertEqual(self.remove(), 0, self.out)
        self.assertEqual(self.doc(), {"plugins": ["/opt/other-plugin"], "model": "m"})
        self.assertEqual(self.remove(), 0)
        self.assertIn("no bridge plugin entry", self.said())

    def test_remove_drops_an_empty_plugins_key(self):
        self.setup()
        self.assertEqual(self.remove(), 0, self.out)
        self.assertEqual(self.doc(), {})

    def test_remove_on_an_empty_home_writes_no_file(self):
        self.assertEqual(self.remove(), 0, self.out)
        self.assertFalse(self.file.exists())
        self.assertIn("no bridge plugin entry", self.said())

    def test_backup_name_gets_a_unique_suffix_on_collision(self):
        self.write({"plugins": ["/opt/other-plugin"]})
        with mock.patch.object(opencode_setup.time, "strftime", return_value="20260101T000000Z"):
            self.assertEqual(self.setup(), 0)
            self.assertEqual(self.remove(), 0)
        self.assertEqual(self.backups(), ["opencode.json.aimost-20260101T000000Z-2.bak",
                                           "opencode.json.aimost-20260101T000000Z.bak"])

    def test_the_file_mode_is_kept(self):
        self.write({"plugins": []})
        os.chmod(self.file, 0o644)
        self.assertEqual(self.setup(), 0, self.out)
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o644)

    def test_a_missing_entry_point_is_refused(self):
        self.assertEqual(self.setup(root=self.tmp / "no-code"), 1)
        self.assertFalse(self.file.exists())


class PluginFile(OpencodeSetupTest):
    def test_the_plugin_is_rendered_with_the_paths_filled_in(self):
        self.assertEqual(self.setup(), 0, self.out)
        text = opencode_setup.plugin_file().read_text(encoding="utf-8")
        self.assertNotIn("__AIMOST_", text, "every placeholder is replaced")
        for want in ('"' + str(opencode_setup.shim_path()) + '"', '"' + str(paths.config_dir()) + '"',
                     '"' + str(paths.state_dir()) + '"'):
            self.assertIn(want, text)
        self.assertIn('Plugin.define', text)
        self.assertIn('--harness', text)
        self.assertIn('"opencode"', text)
        self.assertIn('execFile(', text)
        self.assertIn('session.hook("prompt"', text)
        self.assertIn('execute.before', text)

    def test_a_changed_plugin_file_is_rewritten(self):
        self.setup()
        f = opencode_setup.plugin_file()
        f.write_text("mine\n")
        self.assertEqual(self.setup(), 0, self.out)
        self.assertEqual(f.read_text(encoding="utf-8"), opencode_setup.render_plugin(self.root))
        self.assertIn(str(f), self.said())

    def test_a_missing_template_is_refused_before_anything_is_written(self):
        root = self.tmp / "code"
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (root / "bin" / "aimost-hook").chmod(0o755)
        self.assertEqual(self.setup(root=root), 1)
        self.assertFalse(self.file.exists(), "no config touched when the plugin cannot be rendered")
        self.assertIn("opencode-plugin", self.said())

    def test_remove_takes_the_plugin_file_and_its_directory(self):
        self.setup()
        self.assertTrue(opencode_setup.plugin_file().exists())
        self.assertEqual(self.remove(), 0, self.out)
        self.assertFalse(opencode_setup.plugin_file().exists())
        self.assertFalse(opencode_setup.plugin_dir().exists())


class Shim(OpencodeSetupTest):
    def test_the_shim_and_its_code_root(self):
        self.setup()
        shim = opencode_setup.shim_path()
        self.assertTrue(os.access(shim, os.X_OK))
        self.assertEqual(opencode_setup.code_root_file().read_text().strip(), str(self.root))
        self.assertNotEqual(shim, codex_setup.shim_path())
        self.assertTrue(shim.read_text().startswith("#!/bin/sh"))

    def test_the_shim_runs_the_code_of_its_root_and_stays_silent_without(self):
        self.setup()
        (opencode_setup.shim_path().parent / "code-root").write_text(str(self.tmp / "gone") + "\n")
        r = subprocess.run([str(opencode_setup.shim_path()), "inbox"], input="{}", capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_a_current_run_does_not_rewrite_the_shim(self):
        self.setup()
        shim, root = opencode_setup.shim_path(), opencode_setup.code_root_file()
        old = (1_600_000_000, 1_600_000_000)
        for f in (shim, root):
            os.utime(f, old)
        self.assertEqual(self.setup(), 0)
        self.assertIn("current", self.said())
        for f in (shim, root):
            self.assertEqual(f.stat().st_mtime, float(old[0]), f"{f} was rewritten although the entry was current")


class Skills(OpencodeSetupTest):
    def shipped(self, name):
        return (self.root / opencode_setup.SKILL_FILES[name]).read_text(encoding="utf-8")

    def test_setup_installs_the_bridge_skills_and_remove_takes_them_out(self):
        self.assertEqual(self.setup(), 0, self.out)
        for name in SKILL_NAMES:
            self.assertEqual(opencode_setup.skill_file(name).read_text(encoding="utf-8"), self.shipped(name))
        out = []
        self.assertEqual(opencode_setup.install(out=out.append, root=self.root), 0)
        self.assertIn("the bridge's skills are current", "\n".join(out))
        self.assertEqual(self.remove(), 0, self.out)
        for name in SKILL_NAMES:
            self.assertFalse(opencode_setup.skill_file(name).exists(), name)

    def test_the_skills_land_in_the_opencode_skills_directory(self):
        self.setup()
        self.assertEqual(opencode_setup.skills_dir(), self.home / "skills")
        for name in SKILL_NAMES:
            self.assertTrue((self.home / "skills" / name / "SKILL.md").is_file(), name)

    def test_setup_rewrites_a_changed_skill_and_remove_leaves_it(self):
        self.setup()
        f = opencode_setup.skill_file("inbox")
        f.write_text("mine\n")
        self.assertEqual(self.setup(), 0, self.out)
        self.assertEqual(f.read_text(encoding="utf-8"), self.shipped("inbox"))
        f.write_text("mine\n")
        self.assertEqual(self.remove(), 1, "a changed skill is left as it is")
        self.assertTrue(f.exists())
        self.assertIn(str(f), self.said())
        self.assertIn("differs from the shipped one", self.said())
        for name in ("remind", "session-mode"):
            self.assertFalse(opencode_setup.skill_file(name).exists(), name)

    def test_an_unreadable_skill_file_is_written_again(self):
        self.setup()
        f = opencode_setup.skill_file("inbox")
        f.write_bytes(b"\xff\xfe not utf-8\n")
        self.assertEqual(self.setup(), 0, self.out)
        self.assertEqual(f.read_text(encoding="utf-8"), self.shipped("inbox"))

    def test_a_missing_shipped_skill_is_refused_and_the_rest_installed(self):
        root = self.tmp / "code"
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (root / "bin" / "aimost-hook").chmod(0o755)
        (root / "opencode-plugin").mkdir(parents=True)
        (root / "opencode-plugin" / "index.js").write_text("// plugin\n")
        (root / "opencode-skills" / "inbox").mkdir(parents=True)
        (root / "opencode-skills" / "inbox" / "SKILL.md").write_text("inbox skill\n")
        (root / "skills" / "remind").mkdir(parents=True)
        (root / "skills" / "remind" / "SKILL.md").write_text("remind skill\n")
        self.assertEqual(self.setup(root=root), 1, "session-mode has no shipped file in this code root")
        self.assertEqual(opencode_setup.skill_file("inbox").read_text(encoding="utf-8"), "inbox skill\n")
        self.assertEqual(opencode_setup.skill_file("remind").read_text(encoding="utf-8"), "remind skill\n")
        self.assertFalse(opencode_setup.skill_file("session-mode").exists())
        self.assertIn("session-mode", self.said())
        self.assertEqual(opencode_setup.skills_state(root)["session-mode"], "no-source")


    def test_remove_follows_the_code_root_the_skills_came_from(self):
        root = self.tmp / "code"
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (root / "bin" / "aimost-hook").chmod(0o755)
        (root / "opencode-plugin").mkdir(parents=True)
        (root / "opencode-plugin" / "index.js").write_text("// plugin\n")
        for name in SKILL_NAMES:
            rel = opencode_setup.SKILL_FILES[name]
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(f"older {name}\n", encoding="utf-8")
        self.assertEqual(self.setup(root=root), 0, self.out)
        self.assertEqual(opencode_setup.skill_file("inbox").read_text(encoding="utf-8"), "older inbox\n")
        self.assertEqual(self.remove(), 0, "the installed file matches what that code root shipped: it goes")
        for name in SKILL_NAMES:
            self.assertFalse(opencode_setup.skill_file(name).exists(), name)


class Refresh(OpencodeSetupTest):
    def new_root(self, version="9.9.9"):
        new = self.tmp / "plugins" / "cache" / "ai-most" / "ai-most" / version
        (new / "bin").mkdir(parents=True)
        (new / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (new / "bin" / "aimost-hook").chmod(0o755)
        (new / "src" / "aimost").mkdir(parents=True)
        (new / "src" / "aimost" / "__init__.py").write_text(f'__version__ = "{version}"\n')
        (new / "opencode-plugin").mkdir(parents=True)
        (new / "opencode-plugin" / "index.js").write_text("// plugin of " + version + "\n")
        for rel in opencode_setup.SKILL_FILES.values():
            (new / rel).parent.mkdir(parents=True, exist_ok=True)
            (new / rel).write_text((self.root / rel).read_text(encoding="utf-8"), encoding="utf-8")
        return new

    def test_refresh_moves_the_code_root_and_re_renders_the_plugin(self):
        self.assertEqual(self.setup(), 0, self.out)
        conf_before, shim_before = self.file.read_text(), opencode_setup.shim_path().read_text()
        new = self.new_root()
        out = []
        self.assertTrue(opencode_setup.refresh_code_root(new, out.append))
        self.assertEqual(opencode_setup.code_root_file().read_text().strip(), str(new))
        self.assertEqual(self.file.read_text(), conf_before, "the opencode plugin entry is unchanged")
        self.assertEqual(opencode_setup.shim_path().read_text(), shim_before)
        self.assertIn("plugin of 9.9.9", opencode_setup.plugin_file().read_text(encoding="utf-8"))
        self.assertIn("re-rendered", "\n".join(out))
        self.assertFalse(opencode_setup.refresh_code_root(new), "a second refresh writes nothing")

    def test_refresh_never_goes_back_to_an_older_version(self):
        self.assertEqual(self.setup(), 0, self.out)
        old = self.new_root("0.0.1")
        self.assertFalse(opencode_setup.refresh_code_root(old))
        self.assertEqual(opencode_setup.code_root_file().read_text().strip(), str(self.root))

    def test_refresh_writes_nothing_where_the_plugin_was_never_set_up(self):
        new = self.new_root()
        self.assertFalse(opencode_setup.refresh_code_root(new))
        self.assertFalse(opencode_setup.shim_path().exists())
        self.assertFalse(opencode_setup.code_root_file().exists())

    def test_firstrun_fix_moves_the_opencode_code_root(self):
        from aimost import firstrun
        self.assertEqual(self.setup(), 0, self.out)
        new = self.new_root()
        claude = self.tmp / "claude"
        (claude / "plugins").mkdir(parents=True)
        (claude / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"ai-most@ai-most": [{"installPath": str(new)}]}}))
        os.environ["AIMOST_CLAUDE_HOME"] = str(claude)
        os.environ["AIMOST_SERVICE_MANAGER"] = "none"
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")
        firstrun.fix(out=lambda s: None)
        self.assertEqual(opencode_setup.code_root_file().read_text().strip(), str(new))

    def test_units_hook_moves_the_opencode_code_root(self):
        from aimost import hooks, install
        old = self.new_root("0.0.1")
        self.assertEqual(self.setup(root=old), 0, self.out)
        self.assertEqual(opencode_setup.code_root_file().read_text().strip(), str(old))
        with mock.patch.object(install, "refresh_after_update", lambda out: False):
            hooks.units_hook({})
        self.assertEqual(opencode_setup.code_root_file().read_text().strip(), str(opencode_setup.code_root()))


class Check(OpencodeSetupTest):
    def setUp(self):
        super().setUp()
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")

    def entries(self, *rows, relaunch="warn"):
        (self.tmp / "wake.list").write_text("version = 1\n" + "".join(
            f'\n[[entry]]\nname = "{n}"\nadapter = "opencode"\nrelaunch = "{relaunch}"\nargs = {json.dumps(a)}\n'
            for n, a in rows))

    def lines(self):
        out = []
        bad = opencode_setup.check(out=out.append)
        return bad, "\n".join(out)

    def test_no_opencode_no_lines(self):
        self.home.rmdir()
        self.assertEqual(self.lines(), (0, ""))

    def test_installed_without_a_role_needs_nothing(self):
        bad, text = self.lines()
        self.assertEqual(bad, 0)
        self.assertIn("no role of the wake list runs on it", text)

    def test_missing_entry_with_a_role_fails_and_names_the_command(self):
        self.entries(("cx", ["--cwd", str(self.tmp)]))
        bad, text = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("aimost setup --opencode", text)

    def test_current_entry_passes(self):
        self.entries(("cx", ["--cwd", str(self.tmp)]), relaunch="on")
        opencode_setup.install(out=lambda s: None, root=self.root)
        bad, text = self.lines()
        self.assertEqual(bad, 0, text)
        self.assertIn("plugin entry", text)
        self.assertIn("plugin in", text)
        self.assertIn("skills", text)

    def test_a_stale_plugin_file_fails(self):
        self.entries(("cx", ["--cwd", str(self.tmp)]), relaunch="on")
        opencode_setup.install(out=lambda s: None, root=self.root)
        opencode_setup.plugin_file().write_text("// old\n")
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("stale", text)
        self.assertIn("aimost setup --opencode", text)

    def test_a_missing_plugin_file_fails(self):
        self.entries(("cx", ["--cwd", str(self.tmp)]), relaunch="on")
        opencode_setup.install(out=lambda s: None, root=self.root)
        opencode_setup.plugin_file().unlink()
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("missing", text)

    def test_a_missing_skill_fails(self):
        self.entries(("cx", ["--cwd", str(self.tmp)]), relaunch="on")
        opencode_setup.install(out=lambda s: None, root=self.root)
        opencode_setup.skill_file("inbox").unlink()
        bad, text = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("inbox", text)
        self.assertIn("aimost setup --opencode", text)

    def test_a_changed_skill_is_stale(self):
        self.entries(("cx", ["--cwd", str(self.tmp)]), relaunch="on")
        opencode_setup.install(out=lambda s: None, root=self.root)
        opencode_setup.skill_file("remind").write_text("mine\n")
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("remind stale", text)

    def test_a_broken_shim_fails(self):
        self.entries(("cx", ["--cwd", str(self.tmp)]), relaunch="on")
        opencode_setup.install(out=lambda s: None, root=self.root)
        opencode_setup.code_root_file().write_text(str(self.tmp / "gone") + "\n")
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("runs no code", text)

    def test_aimost_not_in_a_login_shell_fails(self):
        self.entries(("cx", ["--cwd", str(self.tmp)]), relaunch="on")
        opencode_setup.install(out=lambda s: None, root=self.root)
        shell = self.tmp / "login-shell"
        shell.write_text("#!/bin/sh\nexit 1\n")
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("login shell", text)

    def test_a_role_without_cwd_or_relaunch_is_a_warning(self):
        self.entries(("cx", []), relaunch="warn")
        opencode_setup.install(out=lambda s: None, root=self.root)
        bad, text = self.lines()
        self.assertEqual(bad, 0, text)
        self.assertIn("--cwd", text)
        self.assertIn("--relaunch on", text)
        self.assertIn("aimost wake add cx", text)

    def test_a_jsonc_config_with_comments_fails_in_check(self):
        self.home.joinpath("opencode.json").unlink(missing_ok=True)
        (self.home / "opencode.jsonc").write_text('{\n  // c\n  "plugins": []\n}\n')
        bad, text = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("JSONC", text)


class Cli(OpencodeSetupTest):
    def test_setup_takes_the_opencode_flag(self):
        from aimost import cli_setup
        self.assertEqual(cli_setup.main(["--opencode", "--bogus"]), 2)
        with mock.patch.object(opencode_setup, "install", return_value=0) as inst:
            self.assertEqual(cli_setup.main(["--opencode"]), 0)
            inst.assert_called_once()
        with mock.patch.object(opencode_setup, "remove", return_value=0) as rem:
            self.assertEqual(cli_setup.main(["--opencode", "--remove"]), 0)
            rem.assert_called_once()
