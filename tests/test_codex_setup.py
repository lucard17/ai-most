"""``aimost setup --codex`` writes the bridge's hooks into Codex's user hooks file next to the owner's own (delivery spec:
"Setup writes the Codex hooks next to the owner's own")."""

from __future__ import annotations

import json
import os
import shlex
from pathlib import Path
from unittest import mock

from helpers import IsolatedTest

from aimost import codex_setup, firstrun, paths

EVENTS = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
OWNER_PRE = {"matcher": "^Bash$", "hooks": [{"type": "command", "command": "/home/me/bin/audit-bash", "timeout": 5}]}
OWNER_STOP = {"hooks": [{"type": "command", "command": "notify-send done", "statusMessage": "my notify"}]}


class CodexSetupTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "codex-home"
        self.home.mkdir()
        os.environ["CODEX_HOME"] = str(self.home)
        self.file = self.home / "hooks.json"
        self.root = Path(codex_setup.__file__).resolve().parents[2]
        shell = self.tmp / "login-shell"
        shell.write_text("#!/bin/sh\necho /usr/local/bin/aimost\n")
        shell.chmod(0o755)
        os.environ["AIMOST_LOGIN_SHELL"] = str(shell)
        self.out = []

    def tearDown(self):
        os.environ.pop("AIMOST_LOGIN_SHELL", None)
        super().tearDown()

    def write(self, doc):
        self.file.write_text(json.dumps(doc, indent=1))

    def doc(self):
        return json.loads(self.file.read_text())

    def setup(self, **kw):
        self.out = []
        return codex_setup.install(out=self.out.append, root=kw.pop("root", self.root), **kw)

    def remove(self):
        self.out = []
        return codex_setup.remove(out=self.out.append)

    def backups(self):
        return sorted(p.name for p in self.home.glob("hooks.json.aimost-*.bak"))

    def said(self):
        return "\n".join(self.out)

    def bridge(self, doc=None):
        """[(event, group index, handler)] of the bridge's handlers."""
        doc = doc or self.doc()
        shim = str(codex_setup.shim_path())
        return [(ev, gi, h) for ev, gs in doc["hooks"].items() for gi, g in enumerate(gs) for h in g["hooks"]
                if shlex.split(h["command"])[0] == shim]


class HooksFile(CodexSetupTest):
    def test_empty(self):
        self.assertEqual(self.setup(), 0, self.out)
        doc = self.doc()
        self.assertEqual(list(doc["hooks"]), list(EVENTS))
        names = sorted((ev, shlex.split(h["command"])[1]) for ev, _, h in self.bridge(doc))
        self.assertEqual(names, [("PostToolUse", "inbox"), ("PreToolUse", "confirm-guard"), ("PreToolUse", "peer-guard"),
                                 ("PreToolUse", "quote-guard"), ("Stop", "inbox"), ("UserPromptSubmit", "inbox")])
        self.assertEqual(self.backups(), [], "nothing to back up")
        self.assertIn("/hooks", self.said())
        self.assertIn("Settings → Hooks", self.said())

    def test_owner_entries_kept(self):
        self.write({"hooks": {"PreToolUse": [OWNER_PRE], "Stop": [OWNER_STOP]}, "other": {"keep": 1}})
        before = self.file.read_text()
        self.assertEqual(self.setup(), 0, self.out)
        doc = self.doc()
        self.assertEqual(doc["hooks"]["PreToolUse"][0], OWNER_PRE, "the owner's group first and unchanged")
        self.assertEqual(json.dumps(doc["hooks"]["PreToolUse"][0]), json.dumps(OWNER_PRE), "same keys in the same order")
        self.assertEqual(doc["hooks"]["Stop"][0], OWNER_STOP)
        self.assertEqual(doc["other"], {"keep": 1})
        peer = [g for g in doc["hooks"]["PreToolUse"][1:] if "peer-guard" in g["hooks"][0]["command"]]
        self.assertEqual(peer[0]["matcher"], ".*")
        self.assertEqual(len(self.backups()), 1)
        self.assertEqual((self.home / self.backups()[0]).read_text(), before)
        self.assertIn("/hooks", self.said())

    def test_peer_guard_matches_every_tool_and_every_hook_names_its_harness(self):
        self.setup()
        for ev, gi, h in self.bridge():
            self.assertIn("--harness codex", h["command"], h)
            self.assertNotIn("plugins/cache", h["command"])
            self.assertTrue(h["command"].startswith(shlex.quote(str(codex_setup.shim_path()))))
        pre = self.doc()["hooks"]["PreToolUse"]
        matchers = {shlex.split(h["command"])[1]: g.get("matcher") for g in pre for h in g["hooks"]}
        self.assertEqual(matchers, {"peer-guard": ".*", "confirm-guard": "^Bash$", "quote-guard": "^Bash$"})
        post = self.doc()["hooks"]["PostToolUse"][0]
        self.assertEqual(post["matcher"], ".*")
        self.assertEqual(post["hooks"][0]["additionalContextLimit"], 0, "a batch is not cut")

    def test_handlers_are_named(self):
        self.setup()
        msgs = {shlex.split(h["command"])[1]: h["statusMessage"] for _, _, h in self.bridge()}
        self.assertEqual(msgs, {"inbox": "aimost: inbox", "confirm-guard": "aimost: confirmation guard",
                                "quote-guard": "aimost: quote guard", "peer-guard": "aimost: peer guard"})

    def test_twice_is_a_no_op(self):
        self.write({"hooks": {"Stop": [OWNER_STOP]}})
        self.setup()
        text, mtime, baks = self.file.read_text(), self.file.stat().st_mtime_ns, self.backups()
        self.assertEqual(self.setup(), 0)
        self.assertEqual((self.file.read_text(), self.file.stat().st_mtime_ns, self.backups()), (text, mtime, baks))
        self.assertIn("current", self.said())

    def test_stale_block_rewritten_in_place(self):
        self.write({"hooks": {"Stop": [OWNER_STOP]}})
        self.setup()
        doc = self.doc()
        doc["hooks"]["PreToolUse"][1]["matcher"] = "^Bash$"           # the peer guard's matcher narrowed
        doc["hooks"]["Stop"].append(dict(OWNER_STOP, statusMessage="mine, after"))
        self.write(doc)
        self.assertEqual(self.setup(), 0)
        new = self.doc()
        self.assertEqual(new["hooks"]["PreToolUse"][1]["matcher"], ".*")
        self.assertEqual(new["hooks"]["Stop"][0], OWNER_STOP)
        self.assertEqual(new["hooks"]["Stop"][2]["statusMessage"], "mine, after", "the owner's group keeps its place")
        self.assertIn("aimost-hook", new["hooks"]["Stop"][1]["hooks"][0]["command"])

    def test_partial_block_completed(self):
        self.setup()
        doc = self.doc()
        del doc["hooks"]["PostToolUse"]
        self.write(doc)
        self.setup()
        self.assertIn("PostToolUse", self.doc()["hooks"])

    def test_invalid_json_refused(self):
        self.file.write_text('{"hooks": {"Stop": [')
        self.assertEqual(self.setup(), 1)
        self.assertEqual(self.file.read_text(), '{"hooks": {"Stop": [')
        self.assertIn("not valid JSON", self.said())
        self.assertEqual(self.backups(), [])
        self.file.write_text('{"hooks": []}')
        self.assertEqual(self.setup(), 1)
        self.assertEqual(self.file.read_text(), '{"hooks": []}')

    def test_inline_hooks_refused(self):
        toml = self.home / "config.toml"
        toml.write_text('model = "x"\n\n[hooks.state."/x/hooks.json:stop:0:0"]\ntrusted_hash = "abc"\n\n'
                        '[[hooks.Stop]]\n[[hooks.Stop.hooks]]\ntype = "command"\ncommand = "mine"\n')
        self.assertEqual(self.setup(), 1)
        self.assertFalse(self.file.exists())
        said = self.said()
        self.assertIn("[hooks]", said)
        self.assertIn("[[hooks.PreToolUse]]", said)
        self.assertIn('matcher = ".*"', said)
        self.assertIn("peer-guard --harness codex", said)

    def test_trust_state_alone_is_not_inline_hooks(self):
        (self.home / "config.toml").write_text('[hooks.state]\n\n[hooks.state."/x/hooks.json:stop:0:0"]\n'
                                               'trusted_hash = "abc"\n')
        self.assertEqual(self.setup(), 0, self.out)
        self.assertTrue(self.file.exists())

    def test_a_bare_hooks_table_is_refused_even_without_tomllib(self):
        (self.home / "config.toml").write_text('model = "x"\n\n[hooks]\n')
        with mock.patch.object(codex_setup, "tomllib", return_value=None):
            self.assertTrue(codex_setup.inline_hooks())
            self.assertEqual(self.setup(), 1)
            self.assertIn("[[hooks.PreToolUse]]", self.said())
            self.assertFalse(self.file.exists())
            (self.home / "config.toml").write_text('[hooks.state."/x/hooks.json:stop:0:0"]\ntrusted_hash = "abc"\n')
            self.assertFalse(codex_setup.inline_hooks())
        if codex_setup.tomllib() is not None:
            (self.home / "config.toml").write_text('model = "x"\n\n[hooks]\n')
            self.assertTrue(codex_setup.inline_hooks(), "the parsed path detects an empty [hooks] table too")

    def test_backup_before_every_write(self):
        self.write({"hooks": {"Stop": [OWNER_STOP]}})
        self.setup()
        self.assertEqual(len(self.backups()), 1)
        self.remove()
        self.assertEqual(len(self.backups()), 2)

    def test_remove_keeps_owner_entries(self):
        self.write({"hooks": {"PreToolUse": [OWNER_PRE], "Stop": [OWNER_STOP]}})
        self.setup()
        doc = self.doc()
        doc["hooks"]["Stop"].append({"hooks": [{"type": "command", "command": "my-after-stop"}]})
        self.write(doc)
        self.assertEqual(self.remove(), 0)
        new = self.doc()
        self.assertEqual(self.bridge(new), [])
        self.assertEqual(new["hooks"]["PreToolUse"], [OWNER_PRE])
        self.assertEqual(new["hooks"]["Stop"], [OWNER_STOP, {"hooks": [{"type": "command", "command": "my-after-stop"}]}])
        said = self.said()
        self.assertIn("Stop group 3", said)
        self.assertIn("/hooks", said)
        self.assertNotIn("PreToolUse group", said, "nothing of the owner's followed the bridge there")

    def test_remove_keeps_a_hand_copied_handler(self):
        hand = {"hooks": [{"type": "command", "command": "aimost-hook inbox --harness codex"}]}
        self.write({"hooks": {"Stop": [hand]}})
        self.setup()
        self.remove()
        self.assertEqual(self.doc()["hooks"]["Stop"], [hand])

    def test_login_shell_path(self):
        Path(os.environ["AIMOST_LOGIN_SHELL"]).write_text("#!/bin/sh\nexit 1\n")
        self.setup()
        said = self.said()
        self.assertIn("login shell", said)
        self.assertIn("login-shell -lc 'command -v aimost'", said)
        self.assertIn(self.root.name + "/bin/aimost", said.replace("\\", "/"))
        self.assertTrue(all(h["statusMessage"].startswith("aimost:") for _, _, h in self.bridge()))
        Path(os.environ["AIMOST_LOGIN_SHELL"]).write_text("#!/bin/sh\necho /usr/local/bin/aimost\n")
        self.setup()
        self.assertNotIn("login shell", self.said())

    def test_login_shell_defaults_to_the_users_shell(self):
        """macOS: the profile lives in zsh's, not bash's — the check probes the user's own login shell."""
        import sys
        import types
        from unittest import mock
        saved = os.environ.get("SHELL")   # AIMOST_LOGIN_SHELL is IsolatedTest's own to restore

        def restore():
            if saved is None:
                os.environ.pop("SHELL", None)
            else:
                os.environ["SHELL"] = saved
        self.addCleanup(restore)
        os.environ.pop("AIMOST_LOGIN_SHELL", None)
        zsh = self.tmp / "zsh"
        zsh.write_text("#!/bin/sh\necho /usr/local/bin/aimost\n")
        zsh.chmod(0o755)
        os.environ["SHELL"] = str(zsh)
        with mock.patch.object(codex_setup.os, "name", "posix"):
            self.assertEqual(codex_setup.login_shell(), str(zsh))
            self.assertTrue(codex_setup.login_shell_finds_aimost())
            self.assertIn("zsh -lc 'command -v aimost'", codex_setup._login_line(self.tmp))
        zsh.write_text("#!/bin/sh\nexit 1\n")
        with mock.patch.object(codex_setup.os, "name", "posix"):
            self.assertFalse(codex_setup.login_shell_finds_aimost())
        for bad in (self.tmp / "gone" / "zsh", self.tmp / "csh", self.tmp / "nologin"):
            if bad.name in ("csh", "nologin"):
                bad.write_text("#!/bin/sh\nexit 0\n")
                bad.chmod(0o755)
            os.environ["SHELL"] = str(bad)
            with mock.patch.object(codex_setup.os, "name", "posix"):
                self.assertEqual(codex_setup.login_shell(), "bash", bad)
        good = self.tmp / "good-shell"
        good.write_text("#!/bin/sh\necho /usr/local/bin/aimost\n")
        good.chmod(0o755)
        os.environ["AIMOST_LOGIN_SHELL"] = str(good)
        with mock.patch.object(codex_setup.os, "name", "posix"):
            self.assertEqual(codex_setup.login_shell(), str(good))
            self.assertTrue(codex_setup.login_shell_finds_aimost())
        os.environ.pop("AIMOST_LOGIN_SHELL", None)
        os.environ.pop("SHELL", None)
        fake = types.ModuleType("pwd")
        fake.getpwuid = lambda uid: types.SimpleNamespace(pw_shell=str(zsh))
        with mock.patch.dict(sys.modules, {"pwd": fake}), mock.patch.object(codex_setup.os, "name", "posix"):
            self.assertEqual(codex_setup.login_shell(), str(zsh))   # the account's shell when $SHELL is unset
        with mock.patch.object(codex_setup.os, "name", "nt"):
            self.assertEqual(codex_setup.login_shell(), "bash")

    def test_the_link_hint_on_windows_writes_a_wrapper_into_home_bin(self):
        from pathlib import PurePosixPath, PureWindowsPath
        from unittest import mock
        with mock.patch.object(codex_setup.os, "name", "posix"):
            self.assertEqual(codex_setup._link_hint(PurePosixPath("/opt/ai-most")),
                             "`ln -s /opt/ai-most/bin/aimost ~/.local/bin/aimost`")
        with mock.patch.object(codex_setup.os, "name", "nt"):
            hint = codex_setup._link_hint(PureWindowsPath(r"C:\Users\u\ai-most"))
        self.assertIn("> ~/bin/aimost", hint)
        self.assertIn("'/c/Users/u/ai-most/bin/aimost'", hint)
        self.assertNotIn("ln -s", hint)
        with mock.patch.object(codex_setup.os, "name", "nt"):
            hint = codex_setup._link_hint(PureWindowsPath(r"C:\Users\O'Neil\ai-most"))
        self.assertIn("'/c/Users/O'\\''Neil/ai-most/bin/aimost'", hint)

    def test_the_link_hint_points_to_the_installed_console_script(self):
        root = self.tmp / "site" / "aimost"
        root.mkdir(parents=True)
        (root / "codex_setup.py").write_text("")
        (root / "__init__.py").write_text("")
        script = self.tmp / "venv" / "bin" / "aimost"
        script.parent.mkdir(parents=True)
        script.write_text("#!/bin/sh\n")
        with mock.patch.object(codex_setup.os, "name", "posix"), \
                mock.patch.object(codex_setup.shutil, "which", return_value=str(script)):
            hint = codex_setup._link_hint(root)
        self.assertIn(f"ln -s {script} ~/.local/bin/aimost", hint)
        self.assertNotIn(str(root / "bin" / "aimost"), hint)

    def test_the_link_hint_wraps_python_when_an_installed_package_has_no_console_script(self):
        root = self.tmp / "site" / "aimost"
        root.mkdir(parents=True)
        (root / "codex_setup.py").write_text("")
        with mock.patch.object(codex_setup.os, "name", "posix"), \
                mock.patch.object(codex_setup, "_launcher_path", return_value=None), \
                mock.patch.object(codex_setup.sys, "executable", "/usr/bin/python3"):
            hint = codex_setup._link_hint(root)
        self.assertIn("-m aimost", hint)
        self.assertIn("/usr/bin/python3", hint)
        self.assertNotIn(str(root / "bin" / "aimost"), hint)

    def test_code_root_names_an_installed_package_without_an_executable_hook(self):
        root = self.tmp / "site" / "aimost"
        (root / "bin").mkdir(parents=True)
        (root / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (root / "codex_setup.py").write_text("")
        with mock.patch.object(codex_setup, "__file__", str(root / "codex_setup.py")):
            self.assertEqual(codex_setup.code_root(), root)
            self.assertFalse(codex_setup._has_entry(codex_setup.code_root()))

    def test_version_reads_an_installed_package_root(self):
        root = self.tmp / "site" / "aimost"
        root.mkdir(parents=True)
        (root / "__init__.py").write_text('__version__ = "1.2.3"\n')
        self.assertEqual(codex_setup._version(root), "1.2.3")

    def test_refresh_does_not_roll_back_between_installed_package_roots(self):
        def installed(parent, version):
            root = parent / "aimost"
            (root / "bin").mkdir(parents=True)
            hook = root / "bin" / "aimost-hook"
            hook.write_text("#!/bin/sh\n")
            hook.chmod(0o755)
            (root / "__init__.py").write_text(f'__version__ = "{version}"\n')
            return root
        old = installed(self.tmp / "site-old", "2.0.0")
        codex_setup.write_shim(old)
        self.assertEqual(codex_setup.code_root_file().read_text().strip(), str(old))
        older = installed(self.tmp / "site-older", "1.0.0")
        self.assertFalse(codex_setup.refresh_code_root(older), "an older installed root is not taken")
        self.assertEqual(codex_setup.code_root_file().read_text().strip(), str(old))
        newer = installed(self.tmp / "site-newer", "3.0.0")
        self.assertTrue(codex_setup.refresh_code_root(newer))
        self.assertEqual(codex_setup.code_root_file().read_text().strip(), str(newer))

    def test_shim_is_constant_and_silent(self):
        self.setup()
        shim = codex_setup.shim_path()
        self.assertEqual(shim.read_text(), codex_setup.SHIM)
        self.assertTrue(os.access(shim, os.X_OK))
        self.assertEqual((shim.parent / "code-root").read_text().strip(), str(self.root))
        import subprocess
        (shim.parent / "code-root").write_text(str(self.tmp / "gone") + "\n")
        r = subprocess.run([str(shim), "inbox", "--harness", "codex"], input="{}", capture_output=True, text=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))

    def test_update_keeps_commands(self):
        self.setup()
        hooks_before, shim_before = self.file.read_text(), codex_setup.shim_path().read_text()
        new = self.tmp / "plugins" / "cache" / "ai-most" / "ai-most" / "9.9.9"
        (new / "bin").mkdir(parents=True)
        (new / "bin" / "aimost-hook").write_text("#!/bin/sh\n")
        (new / "bin" / "aimost-hook").chmod(0o755)
        (new / "src" / "aimost").mkdir(parents=True)
        (new / "src" / "aimost" / "__init__.py").write_text('__version__ = "9.9.9"\n')
        claude = self.tmp / "claude"
        (claude / "plugins").mkdir(parents=True)
        (claude / "plugins" / "installed_plugins.json").write_text(
            json.dumps({"plugins": {"ai-most@ai-most": [{"installPath": str(new)}]}}))
        os.environ["AIMOST_CLAUDE_HOME"] = str(claude)
        os.environ["AIMOST_SERVICE_MANAGER"] = "none"
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")
        firstrun.fix(out=lambda s: None)
        self.assertEqual((codex_setup.shim_path().parent / "code-root").read_text().strip(), str(new))
        self.assertEqual(self.file.read_text(), hooks_before)
        self.assertEqual(codex_setup.shim_path().read_text(), shim_before)

    def test_the_code_root_is_not_written_where_the_block_was_never_set_up(self):
        self.assertFalse(codex_setup.refresh_code_root(self.root))
        self.assertFalse(codex_setup.shim_path().exists())
        self.assertFalse((paths.config_dir() / "codex" / "code-root").exists())

    def test_a_code_root_without_the_hook_entry_is_refused(self):
        self.assertEqual(self.setup(root=self.tmp), 1)
        self.assertFalse(self.file.exists())
        self.assertIn("bin/aimost-hook", self.said())
