"""``aimost setup --mcode`` writes the bridge's hooks into mcode's user hooks file next to the owner's own (delivery
spec: "Setup writes the ``mcode`` hooks next to the owner's own")."""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path
from unittest import mock

from helpers import IsolatedTest

from aimost import codex_setup, mcode_setup, paths

EVENTS = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
SKILL_NAMES = ("inbox", "remind", "session-mode")
OWNER_PRE = {"matcher": "bash", "hooks": [{"type": "command", "command": "/home/me/bin/audit-bash", "timeout": 5}]}
OWNER_STOP = {"hooks": [{"type": "command", "command": "notify-send done", "name": "my notify"}]}


class McodeSetupTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "minimax"
        self.home.mkdir()
        os.environ["AIMOST_MCODE_HOME"] = str(self.home)
        self.file = self.home / "hooks.json"
        self.root = Path(codex_setup.__file__).resolve().parents[2]
        shell = self.tmp / "login-shell"
        shell.write_text("#!/bin/sh\necho /usr/local/bin/aimost\n")
        shell.chmod(0o755)
        os.environ["AIMOST_LOGIN_SHELL"] = str(shell)
        self.out = []

    def write(self, doc):
        self.file.write_text(json.dumps(doc, indent=1))

    def doc(self):
        return json.loads(self.file.read_text())

    def setup(self, **kw):
        self.out = []
        return mcode_setup.install(out=self.out.append, root=kw.pop("root", self.root), **kw)

    def remove(self):
        self.out = []
        return mcode_setup.remove(out=self.out.append)

    def backups(self):
        return sorted(p.name for p in self.home.glob("hooks.json.aimost-*.bak"))

    def said(self):
        return "\n".join(self.out)

    def bridge(self, doc=None):
        """[(event, group index, handler)] of the bridge's handlers."""
        doc = doc or self.doc()
        shim = str(mcode_setup.shim_path())
        return [(ev, gi, h) for ev, gs in doc["hooks"].items() for gi, g in enumerate(gs) for h in g["hooks"]
                if shlex.split(h["command"])[0] == shim]


class HooksFile(McodeSetupTest):
    def test_empty(self):
        self.assertEqual(self.setup(), 0, self.out)
        doc = self.doc()
        self.assertIs(doc["enabled"], True, "mcode reads the file only with the switch on")
        self.assertEqual(list(doc["hooks"]), list(EVENTS))
        names = sorted((ev, shlex.split(h["command"])[1]) for ev, _, h in self.bridge(doc))
        self.assertEqual(names, [("PostToolUse", "inbox"), ("PreToolUse", "confirm-guard"), ("PreToolUse", "peer-guard"),
                                 ("PreToolUse", "quote-guard"), ("Stop", "inbox"), ("UserPromptSubmit", "inbox")])
        self.assertEqual(self.backups(), [], "nothing to back up")
        self.assertNotIn("Settings", self.said(), "mcode asks for no trust step")
        self.assertNotIn("--dangerously", self.said())

    def test_every_handler_is_named_timed_and_says_its_harness(self):
        self.setup()
        for ev, gi, h in self.bridge():
            self.assertIn("--harness mcode", h["command"], h)
            self.assertLessEqual(h["timeout"], 10)
            self.assertTrue(h["name"].startswith("aimost: "), h)
        pre = self.doc()["hooks"]["PreToolUse"]
        matchers = {shlex.split(h["command"])[1]: g.get("matcher") for g in pre for h in g["hooks"]}
        self.assertEqual(matchers, {"peer-guard": None, "confirm-guard": "bash|run_code", "quote-guard": "bash|run_code"})

    def test_owner_entries_kept(self):
        self.write({"enabled": True, "hooks": {"PreToolUse": [OWNER_PRE], "Stop": [OWNER_STOP]}, "other": {"keep": 1}})
        before = self.file.read_text()
        self.assertEqual(self.setup(), 0, self.out)
        doc = self.doc()
        self.assertEqual(doc["hooks"]["PreToolUse"][0], OWNER_PRE, "the owner's group first and unchanged")
        self.assertEqual(json.dumps(doc["hooks"]["PreToolUse"][0]), json.dumps(OWNER_PRE), "same keys in the same order")
        self.assertEqual(doc["hooks"]["Stop"][0], OWNER_STOP)
        self.assertEqual(doc["other"], {"keep": 1})
        self.assertIs(doc["enabled"], True)
        self.assertEqual(len(self.bridge(doc)), 6)
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual((self.home / self.backups()[0]).read_text(), before)

    def test_hooks_the_owner_switched_off_stay_off(self):
        self.write({"enabled": False, "hooks": {"Stop": [OWNER_STOP]}})
        before = self.file.read_text()
        self.assertEqual(self.setup(), 1, "the owner's own switch is not the bridge's to turn on")
        self.assertIn('"enabled"', self.said())
        self.assertEqual((self.file.read_text(), self.backups()), (before, []))
        self.assertEqual(self.remove(), 0)
        self.assertEqual(self.doc()["enabled"], False, "remove restores nothing it did not change")

    def test_owner_hooks_without_the_switch_stay_dormant(self):
        self.write({"hooks": {"Stop": [OWNER_STOP]}})
        before = self.file.read_text()
        self.assertEqual(self.setup(), 1, "turning the switch on would start hooks the owner never saw run")
        self.assertIn('"enabled"', self.said())
        self.assertEqual((self.file.read_text(), self.backups()), (before, []))

    def test_a_missing_switch_without_owner_hooks_is_set(self):
        self.write({"other": 1})
        self.assertEqual(self.setup(), 0, self.out)
        self.assertIs(self.doc()["enabled"], True)

    def test_a_file_of_an_odd_shape_is_refused_not_crashed_on(self):
        for odd in ({"hooks": "x"}, {"hooks": {"Stop": {"hooks": []}}}, {"hooks": {"Stop": ["x"]}}):
            self.write(odd)
            before = self.file.read_text()
            self.assertEqual(self.setup(), 1, odd)
            self.assertEqual((self.file.read_text(), self.backups()), (before, []), odd)
            self.assertIn("fix it by hand", self.said())

    def test_twice_is_a_no_op(self):
        self.write({"enabled": True, "hooks": {"Stop": [OWNER_STOP]}})
        self.setup()
        text, mtime, baks = self.file.read_text(), self.file.stat().st_mtime_ns, self.backups()
        self.assertEqual(self.setup(), 0)
        self.assertEqual((self.file.read_text(), self.file.stat().st_mtime_ns, self.backups()), (text, mtime, baks))
        self.assertIn("current", self.said())

    def test_stale_block_rewritten_in_place(self):
        self.write({"enabled": True, "hooks": {"Stop": [OWNER_STOP]}})
        self.setup()
        doc = self.doc()
        doc["hooks"]["PreToolUse"][0]["matcher"] = "bash"            # the guards' matcher narrowed: run_code slips by
        doc["hooks"]["Stop"].append(dict(OWNER_STOP, name="mine, after"))
        self.write(doc)
        self.assertEqual(self.setup(), 0)
        new = self.doc()
        self.assertEqual(new["hooks"]["PreToolUse"][0]["matcher"], "bash|run_code")
        self.assertEqual(new["hooks"]["Stop"][0], OWNER_STOP)
        self.assertEqual(len([h for _, _, h in self.bridge(new)]), 6, "no handler twice")

    def test_an_empty_or_whitespace_only_file_is_valid_empty_json(self):
        for text in ("", " \n\t\n"):
            self.file.write_text(text)
            self.assertEqual(self.setup(), 0, self.out)
            doc = self.doc()
            self.assertIs(doc["enabled"], True)
            self.assertEqual(len(self.bridge(doc)), 6)
            self.file.unlink()

    def test_a_stale_block_keeps_its_place_and_the_owner_group_after_it(self):
        self.write({"enabled": True, "hooks": {"Stop": [OWNER_STOP]}})
        self.setup()
        doc = self.doc()
        doc["hooks"]["PreToolUse"][0]["matcher"] = "bash"
        doc["hooks"]["Stop"].append(dict(OWNER_STOP, name="mine, after"))
        self.write(doc)
        self.assertEqual(self.setup(), 0)
        new = self.doc()
        self.assertEqual(new["hooks"]["PreToolUse"][0]["matcher"], "bash|run_code")
        self.assertEqual(new["hooks"]["Stop"][0], OWNER_STOP)
        self.assertEqual(len(new["hooks"]["Stop"][1]["hooks"]), 1, "the bridge's Stop group stays between the owner's")
        self.assertIn("--harness mcode", new["hooks"]["Stop"][1]["hooks"][0]["command"])
        self.assertEqual(new["hooks"]["Stop"][2]["name"], "mine, after", "the owner's group after the block keeps its place")

    def test_a_surplus_bridge_group_is_dropped_and_the_owner_group_stays(self):
        self.write({"enabled": True, "hooks": {"Stop": [OWNER_STOP]}})
        self.setup()
        doc = self.doc()
        doc["hooks"]["Stop"].insert(1, mcode_setup.block()["Stop"][0])
        doc["hooks"]["Stop"].append(dict(OWNER_STOP, name="mine, after"))
        self.write(doc)
        self.assertEqual(self.setup(), 0)
        stop = self.doc()["hooks"]["Stop"]
        self.assertEqual(stop[0], OWNER_STOP)
        self.assertEqual(len([h for g in stop for h in g["hooks"] if "--harness mcode" in h["command"]]), 1)
        self.assertEqual(stop[-1]["name"], "mine, after")

    def test_backup_name_gets_a_unique_suffix_on_collision(self):
        self.write({"enabled": True, "hooks": {"Stop": [OWNER_STOP]}})
        with mock.patch.object(mcode_setup.time, "strftime", return_value="20260101T000000Z"):
            self.assertEqual(self.setup(), 0)
            self.assertEqual(self.remove(), 0)
        self.assertEqual(self.backups(), ["hooks.json.aimost-20260101T000000Z-2.bak",
                                           "hooks.json.aimost-20260101T000000Z.bak"])

    def test_a_current_run_does_not_rewrite_shim_or_code_root(self):
        self.write({"enabled": True, "hooks": {"Stop": [OWNER_STOP]}})
        self.setup()
        shim, root = mcode_setup.shim_path(), mcode_setup.code_root_file()
        old = (1_600_000_000, 1_600_000_000)
        for f in (shim, root):
            os.utime(f, old)
        self.assertEqual(self.setup(), 0)
        self.assertIn("current", self.said())
        for f in (shim, root):
            self.assertEqual(f.stat().st_mtime, float(old[0]), f"{f} was rewritten although the block was current")

    def test_invalid_json_refused(self):
        self.file.write_text('{"hooks": {')
        self.assertEqual(self.setup(), 1)
        self.assertIn("not valid JSON", self.said())
        self.assertEqual(self.file.read_text(), '{"hooks": {', "the file is unchanged")
        self.assertEqual(self.backups(), [])
        self.assertEqual(self.remove(), 1)
        self.file.write_text("[1]")
        self.assertEqual(self.setup(), 1)

    def test_remove_keeps_owner_entries(self):
        self.write({"hooks": {"PreToolUse": [OWNER_PRE], "Stop": [OWNER_STOP]}})
        self.setup()
        self.assertEqual(self.remove(), 0, self.out)
        doc = self.doc()
        self.assertEqual(doc["hooks"], {"PreToolUse": [OWNER_PRE], "Stop": [OWNER_STOP]})
        self.assertEqual(self.bridge(doc), [])
        self.assertEqual(self.remove(), 0)
        self.assertIn("no bridge handlers", self.said())

    def test_remove_on_an_empty_home_writes_no_file(self):
        self.assertEqual(self.remove(), 0, self.out)
        self.assertFalse(self.file.exists(), "nothing to remove — no hooks file is created")
        self.assertIn("no bridge handlers", self.said())

    def test_a_missing_entry_point_is_refused(self):
        self.assertEqual(self.setup(root=self.tmp / "no-code"), 1)
        self.assertFalse(self.file.exists())


class Skills(McodeSetupTest):
    def shipped(self, name):
        return (self.root / mcode_setup.SKILL_FILES[name]).read_text(encoding="utf-8")

    def test_setup_installs_the_bridge_skills_and_remove_takes_them_out(self):
        self.assertEqual(self.setup(), 0, self.out)
        for name in SKILL_NAMES:
            self.assertEqual(mcode_setup.skill_file(name).read_text(encoding="utf-8"), self.shipped(name))
        out = []
        self.assertEqual(mcode_setup.install(out=out.append, root=self.root), 0)
        self.assertIn("the bridge's skills are current", "\n".join(out))
        self.assertEqual(self.remove(), 0, self.out)
        for name in SKILL_NAMES:
            self.assertFalse(mcode_setup.skill_file(name).exists(), name)

    def test_setup_rewrites_a_changed_skill_and_remove_leaves_it(self):
        self.setup()
        f = mcode_setup.skill_file("inbox")
        f.write_text("mine\n")
        self.assertEqual(self.setup(), 0, self.out)
        self.assertEqual(f.read_text(encoding="utf-8"), self.shipped("inbox"))
        f.write_text("mine\n")
        self.assertEqual(self.remove(), 1, "a changed skill is left as it is")
        self.assertTrue(f.exists())
        self.assertIn(str(f), self.said(), "the output names the file left in place")
        self.assertIn("differs from the shipped one", self.said())
        for name in ("remind", "session-mode"):
            self.assertFalse(mcode_setup.skill_file(name).exists(), name)

    def test_an_unreadable_skill_file_is_written_again(self):
        self.setup()
        f = mcode_setup.skill_file("inbox")
        f.write_bytes(b"\xff\xfe not utf-8\n")
        self.assertEqual(self.setup(), 0, self.out)
        self.assertEqual(f.read_text(encoding="utf-8"), self.shipped("inbox"))
        self.assertIn(str(f), self.said())

    def test_a_missing_shipped_skill_is_refused_and_the_rest_installed(self):
        root = self.tmp / "code"
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (root / "bin" / "aimost-hook").chmod(0o755)
        (root / "mcode-skills" / "inbox").mkdir(parents=True)
        (root / "mcode-skills" / "inbox" / "SKILL.md").write_text("inbox skill\n")
        (root / "skills" / "remind").mkdir(parents=True)
        (root / "skills" / "remind" / "SKILL.md").write_text("remind skill\n")
        self.assertEqual(self.setup(root=root), 1, "session-mode has no shipped file in this code root")
        self.assertEqual(mcode_setup.skill_file("inbox").read_text(encoding="utf-8"), "inbox skill\n")
        self.assertEqual(mcode_setup.skill_file("remind").read_text(encoding="utf-8"), "remind skill\n")
        self.assertFalse(mcode_setup.skill_file("session-mode").exists())
        self.assertIn("session-mode", self.said())
        self.assertEqual(mcode_setup.skills_state(root)["session-mode"], "no-source")

    def test_remove_follows_the_code_root_the_skills_came_from(self):
        root = self.tmp / "code"
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (root / "bin" / "aimost-hook").chmod(0o755)
        for name in SKILL_NAMES:
            rel = mcode_setup.SKILL_FILES[name]
            (root / rel).parent.mkdir(parents=True, exist_ok=True)
            (root / rel).write_text(f"older {name}\n", encoding="utf-8")
        self.assertEqual(self.setup(root=root), 0, self.out)
        self.assertEqual(mcode_setup.skill_file("inbox").read_text(encoding="utf-8"), "older inbox\n")
        self.assertEqual(self.remove(), 0, "the installed file matches what that code root shipped: it goes")
        for name in SKILL_NAMES:
            self.assertFalse(mcode_setup.skill_file(name).exists(), name)


class Shim(McodeSetupTest):
    def test_apart_from_codex(self):
        self.setup()
        shim, root = mcode_setup.shim_path(), mcode_setup.shim_path().parent / "code-root"
        self.assertNotEqual(shim, codex_setup.shim_path())
        self.assertEqual(root.read_text().strip(), str(self.root))
        os.environ["CODEX_HOME"] = str(self.tmp / "codex-home")
        (self.tmp / "codex-home").mkdir()
        other = self.tmp / "released"
        (other / "bin").mkdir(parents=True)
        (other / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (other / "bin" / "aimost-hook").chmod(0o755)
        codex_setup.write_shim(other)                       # the Codex shim now points at the released code
        self.assertEqual(codex_setup.code_root_file().read_text().strip(), str(other))
        self.assertEqual(root.read_text().strip(), str(self.root), "mcode's code-root is as it was")
        self.assertTrue(shim.read_text().startswith("#!/bin/sh"))

    def test_the_shim_runs_the_code_of_its_root_and_stays_silent_without(self):
        import subprocess
        self.setup()
        shim = mcode_setup.shim_path()
        self.assertTrue(os.access(shim, os.X_OK))
        (shim.parent / "code-root").write_text(str(self.tmp / "gone") + "\n")
        r = subprocess.run([str(shim), "inbox"], input="{}", capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))


class Refresh(McodeSetupTest):
    def new_root(self, version="9.9.9"):
        new = self.tmp / "plugins" / "cache" / "ai-most" / "ai-most" / version
        (new / "bin").mkdir(parents=True)
        (new / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (new / "bin" / "aimost-hook").chmod(0o755)
        (new / "src" / "aimost").mkdir(parents=True)
        (new / "src" / "aimost" / "__init__.py").write_text(f'__version__ = "{version}"\n')
        for rel in mcode_setup.SKILL_FILES.values():
            (new / rel).parent.mkdir(parents=True, exist_ok=True)
            (new / rel).write_text((self.root / rel).read_text(encoding="utf-8"), encoding="utf-8")
        return new

    def test_refresh_moves_the_code_root_and_keeps_hooks_and_shim(self):
        self.assertEqual(self.setup(), 0, self.out)
        hooks_before, shim_before = self.file.read_text(), mcode_setup.shim_path().read_text()
        new = self.new_root()
        out = []
        self.assertTrue(mcode_setup.refresh_code_root(new, out.append))
        self.assertEqual(mcode_setup.code_root_file().read_text().strip(), str(new))
        self.assertEqual(self.file.read_text(), hooks_before)
        self.assertEqual(mcode_setup.shim_path().read_text(), shim_before)
        self.assertIn("mcode hook commands are unchanged", "\n".join(out))
        self.assertFalse(mcode_setup.refresh_code_root(new), "a second refresh writes nothing")
        self.assertEqual(mcode_setup.check(out=lambda s: None), 0, "the check stays green after the refresh")

    def test_refresh_writes_nothing_where_the_block_was_never_set_up(self):
        new = self.new_root()
        self.assertFalse(mcode_setup.refresh_code_root(new))
        self.assertFalse(mcode_setup.shim_path().exists())
        self.assertFalse(mcode_setup.code_root_file().exists())

    def test_firstrun_fix_moves_the_mcode_code_root(self):
        from aimost import firstrun
        self.assertEqual(self.setup(), 0, self.out)
        hooks_before, shim_before = self.file.read_text(), mcode_setup.shim_path().read_text()
        new = self.new_root()
        claude = self.tmp / "claude"
        (claude / "plugins").mkdir(parents=True)
        (claude / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"ai-most@ai-most": [{"installPath": str(new)}]}}))
        os.environ["AIMOST_CLAUDE_HOME"] = str(claude)
        os.environ["AIMOST_SERVICE_MANAGER"] = "none"
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")
        firstrun.fix(out=lambda s: None)
        self.assertEqual(mcode_setup.code_root_file().read_text().strip(), str(new))
        self.assertEqual(self.file.read_text(), hooks_before)
        self.assertEqual(mcode_setup.shim_path().read_text(), shim_before)

    def test_units_hook_moves_the_mcode_code_root(self):
        from aimost import hooks, install
        old = self.new_root("0.0.1")
        self.assertEqual(self.setup(root=old), 0, self.out)
        self.assertEqual(mcode_setup.code_root_file().read_text().strip(), str(old))
        with mock.patch.object(install, "refresh_after_update", lambda out: False):
            hooks.units_hook({})
        self.assertEqual(mcode_setup.code_root_file().read_text().strip(), str(mcode_setup.code_root()))


class Check(McodeSetupTest):
    def setUp(self):
        super().setUp()
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")
        os.environ["AIMOST_MCODE_BIN"] = str(self.tmp / "no-such-mcode")   # present only through its home directory

    def entries(self, *rows):
        self.wl = "version = 1\n" + "".join(
            f'\n[[entry]]\nname = "{n}"\nadapter = "mcode"\nargs = {json.dumps(a)}\n' for n, a in rows)
        (self.tmp / "wake.list").write_text(self.wl)

    def entries_with_relaunch(self, relaunch, *rows):
        self.wl = "version = 1\n" + "".join(
            f'\n[[entry]]\nname = "{n}"\nadapter = "mcode"\nrelaunch = "{relaunch}"\nargs = {json.dumps(a)}\n'
            for n, a in rows)
        (self.tmp / "wake.list").write_text(self.wl)

    def lines(self):
        out = []
        bad = mcode_setup.check(out=out.append)
        return bad, "\n".join(out)

    def test_no_mcode_no_lines(self):
        self.home.rmdir()
        self.assertEqual(self.lines(), (0, ""))

    def test_installed_without_a_role_needs_nothing(self):
        bad, text = self.lines()
        self.assertEqual(bad, 0)
        self.assertIn("no role of the wake list runs on it", text)

    def test_a_missing_skill_fails(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        mcode_setup.skill_file("inbox").unlink()
        bad, text = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("skills", text)
        self.assertIn("inbox", text)
        self.assertIn("aimost setup --mcode", text)

    def test_a_changed_skill_is_stale(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        mcode_setup.skill_file("remind").write_text("mine\n")
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("remind stale", text)
        self.assertIn("aimost setup --mcode", text)

    def test_a_skill_whose_shipped_file_is_gone_fails_with_the_setup_fix(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        root = self.tmp / "code"
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (root / "bin" / "aimost-hook").chmod(0o755)
        mcode_setup.install(out=lambda s: None, root=root)          # hooks guessed by the switch, no skills shipped
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("no-source", text)
        self.assertIn("aimost setup --mcode", text)

    def test_missing_block_with_a_role_fails_and_names_the_command(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        bad, text = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("aimost setup --mcode", text)

    def test_current_block_passes_and_a_narrowed_matcher_is_stale(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        bad, text = self.lines()
        self.assertEqual((bad, "current" in text), (0, True), text)
        doc = self.doc()
        doc["hooks"]["PreToolUse"][0]["matcher"] = "bash"
        self.write(doc)
        bad, text = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("stale", text)
        self.assertIn("PreToolUse", text)

    def test_a_missing_or_non_executable_shim_fails(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        shim = mcode_setup.shim_path()
        shim.chmod(0o644)
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("not executable", text)
        shim.unlink()
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("missing", text)

    def test_a_non_executable_hook_in_the_code_root_fails(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        root = self.tmp / "code"
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        mcode_setup.code_root_file().write_text(str(root) + "\n")
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("runs no code", text)

    def test_login_shell_and_relaunch_are_checked(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        bad, text = self.lines()
        self.assertEqual(bad, 0, text)
        self.assertIn("the entry of ops lacks --relaunch on", text)
        self.assertNotIn("login shell", text)
        Path(os.environ["AIMOST_LOGIN_SHELL"]).write_text("#!/bin/sh\nexit 1\n")
        self.entries_with_relaunch("on", ("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("login shell", text)
        self.assertIn("login-shell -lc 'command -v aimost'", text)
        self.assertNotIn("lacks --relaunch on", text)

    def test_the_relaunch_command_preserves_the_entry_when_run(self):
        self.wl = ('version = 1\n\n[[entry]]\nname = "ops"\nadapter = "mcode"\nmodel = "m1"\nargs = '
                   + json.dumps(["--cwd", str(self.tmp), "--no-ptc"]) + "\n")
        (self.tmp / "wake.list").write_text(self.wl)
        mcode_setup.install(out=lambda s: None, root=self.root)
        bad, text = self.lines()
        self.assertEqual(bad, 0, text)
        line = next(x for x in text.splitlines() if "lacks --relaunch on" in x)
        cmd = line.split("`")[1]
        self.assertTrue(cmd.startswith("aimost wake add ops "), cmd)
        self.assertIn("--adapter mcode", cmd)
        self.assertIn("--model m1", cmd)
        self.assertIn("--args --no-ptc", cmd)
        from aimost import cli_wake, wake_registry
        from contextlib import redirect_stdout
        import io
        argv = shlex.split(cmd)
        self.assertEqual(argv[:3], ["aimost", "wake", "add"])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(cli_wake.main(argv[2:]), 0)
        e = wake_registry.load(paths.wake_list()).entries["ops"]
        self.assertEqual((e["adapter"], e["model"], e["args"], e["relaunch"]),
                         ("mcode", "m1", ["--cwd", str(self.tmp), "--no-ptc"], "on"))

    def test_default_relaunch_on_is_resolved_like_the_dispatcher(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        os.environ["AIMOST_DEFAULT_RELAUNCH"] = "on"
        try:
            bad, text = self.lines()
        finally:
            os.environ.pop("AIMOST_DEFAULT_RELAUNCH", None)
        self.assertEqual(bad, 0, text)
        self.assertNotIn("lacks --relaunch on", text)

    def test_a_binary_code_root_is_reported_and_rewritten(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        root_file = mcode_setup.code_root_file()
        root_file.write_bytes(b"\xff\xfe\n")
        bad, text = self.lines()
        self.assertEqual(bad, 1, text)
        self.assertIn("runs no code", text)
        self.assertEqual(self.setup(), 0, self.out)
        self.assertEqual(root_file.read_text().strip(), str(self.root))

    def test_a_shim_whose_code_is_gone_fails(self):
        self.entries(("ops", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        (mcode_setup.shim_path().parent / "code-root").write_text(str(self.tmp / "gone") + "\n")
        bad, text = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn("runs no code", text)

    def test_a_switched_off_file_says_so_and_names_the_key(self):
        self.entries(("a", ["--cwd", str(self.tmp), "--no-ptc"]))
        self.write({"enabled": False, "hooks": {}})
        bad, text = self.lines()
        self.assertEqual(bad, 1)
        self.assertIn('"enabled": false', text)
        self.assertNotIn("aimost setup --mcode", text.split('"enabled"')[1].split("\n")[0], "setup would refuse: no fix named")

    def test_a_switched_off_file_with_no_role_is_not_needed_yet(self):
        self.write({"enabled": False, "hooks": {"Stop": [OWNER_STOP]}})
        bad, text = self.lines()
        self.assertEqual(bad, 0, text)
        self.assertIn("not needed yet", text)

    def test_an_entry_without_an_adapter_follows_the_default(self):
        (self.tmp / "wake.list").write_text(f'version = 1\n\n[[entry]]\nname = "d"\nargs = {json.dumps(["--cwd", str(self.tmp)])}\n')
        mcode_setup.install(out=lambda s: None, root=self.root)
        os.environ["AIMOST_DEFAULT_ADAPTER"] = "mcode"
        try:
            bad, text = self.lines()
        finally:
            os.environ.pop("AIMOST_DEFAULT_ADAPTER", None)
        self.assertIn("the entry of d lacks --no-ptc", text, "a role on mcode through the default is checked as one")

    def test_an_entry_without_no_ptc_or_cwd_or_a_shared_directory_is_a_warning(self):
        self.entries(("a", ["--cwd", str(self.tmp)]), ("b", ["--no-ptc"]), ("c", ["--cwd", str(self.tmp), "--no-ptc"]))
        mcode_setup.install(out=lambda s: None, root=self.root)
        bad, text = self.lines()
        self.assertEqual(bad, 0, "a warning is not a failure")
        self.assertIn("the entry of a lacks --no-ptc", text)
        self.assertIn("the entry of b has no --cwd", text)
        self.assertIn("a and c share the directory", text)
        self.assertNotIn("the entry of c lacks --no-ptc", text)
