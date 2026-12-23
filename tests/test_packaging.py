"""Packaging: the wheel carries the package data and the console script (built offline in a temp copy)."""

from __future__ import annotations

import io
import os
import subprocess
import shutil
import sys
import json
import tarfile
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import helpers  # noqa: F401  (sys.path)

ROOT = Path(__file__).resolve().parent.parent

try:
    import setuptools
    from setuptools import build_meta
    MODERN = int(setuptools.__version__.split(".")[0]) >= 61   # pyproject.toml asks for it; a real build installs it
except ImportError:  # pragma: no cover
    build_meta, MODERN = None, False


@unittest.skipUnless(build_meta and MODERN, "setuptools >= 61 not available (a real build installs it)")
class Wheel(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.src = self._copy_project(self.tmp / "build")
        self.whl = self._build_wheel(self.src, self.tmp / "dist")

    @staticmethod
    def _copy_project(dest):
        dest.mkdir(parents=True)
        for f in ("pyproject.toml", "setup.py", "MANIFEST.in", "README.md", "LICENSE"):
            shutil.copy(ROOT / f, dest / f)
        shutil.copytree(ROOT / "src", dest / "src", ignore=shutil.ignore_patterns("__pycache__", "*.egg-info"))
        for d in ("bin", "mcode-skills", "opencode-skills", "opencode-plugin", "skills"):
            shutil.copytree(ROOT / d, dest / d)
        return dest

    @staticmethod
    def _build_wheel(src, dist_dir):
        cwd = os.getcwd()
        os.chdir(src)
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                name = build_meta.build_wheel(str(dist_dir))
        finally:
            os.chdir(cwd)
        return dist_dir / name

    @staticmethod
    def unpack(whl, dest):
        """Unpack a wheel keeping the executable bits of the zip entries (the wheel's own mode record).

        The executable bit is asserted at the wheel level (zip ``external_attr``); a real ``pip install`` is not run here
        because the test stays offline and host-independent."""
        with zipfile.ZipFile(whl) as z:
            for info in z.infolist():
                z.extract(info, dest)
                mode = (info.external_attr >> 16) & 0o777
                if mode:
                    os.chmod(dest / info.filename, mode)

    def assert_wheel_assets(self, whl):
        z = zipfile.ZipFile(whl)
        names = set(z.namelist())
        hook = "aimost/bin/aimost-hook"
        self.assertIn(hook, names)
        self.assertTrue(z.getinfo(hook).external_attr >> 16 & 0o111, "the hook entry must stay executable")
        for rel in ("aimost/mcode-skills/inbox/SKILL.md", "aimost/mcode-skills/session-mode/SKILL.md",
                    "aimost/opencode-skills/inbox/SKILL.md", "aimost/opencode-skills/session-mode/SKILL.md",
                    "aimost/opencode-plugin/index.js", "aimost/skills/remind/SKILL.md"):
            self.assertIn(rel, names)

    def test_wheel_has_data_and_script(self):
        with zipfile.ZipFile(self.whl) as z:
            names = set(z.namelist())
            data = {str(p.relative_to(ROOT / "src")) for p in (ROOT / "src" / "aimost" / "data").rglob("*")
                    if p.is_file()}
            self.assertTrue(data and data <= names, data - names)
            for pkg in ("aimost_gitlab", "aimost_health", "aimost_alerts"):          # the built-in plugins ship in the same wheel
                self.assertIn(f"{pkg}/__init__.py", names)
            ep = next(n for n in names if n.endswith("entry_points.txt"))
            self.assertIn("aimost = aimost.cli:main", z.read(ep).decode())

    def test_wheel_carries_the_hook_entry_and_skills_setup_needs(self):
        self.assert_wheel_assets(self.whl)

    def test_sdist_carries_the_assets_and_a_wheel_built_from_it_keeps_them(self):
        cwd = os.getcwd()
        os.chdir(self.src)
        try:
            with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                sdist_name = build_meta.build_sdist(str(self.tmp / "sdist"))
        finally:
            os.chdir(cwd)
        sdist = self.tmp / "sdist" / sdist_name
        with tarfile.open(sdist) as tf:
            names = tf.getnames()
            for wanted in ("bin/aimost-hook", "mcode-skills/inbox/SKILL.md", "mcode-skills/session-mode/SKILL.md",
                           "opencode-skills/inbox/SKILL.md", "opencode-skills/session-mode/SKILL.md",
                           "opencode-plugin/index.js", "skills/remind/SKILL.md"):
                self.assertTrue(any(n.endswith("/" + wanted) for n in names), f"{wanted} missing from the sdist")
            unpacked = self.tmp / "from-sdist"
            tf.extractall(str(unpacked))
        top = next(unpacked.iterdir())
        whl = self._build_wheel(top, self.tmp / "dist-from-sdist")
        self.assert_wheel_assets(whl)

    def test_build_fails_loudly_when_an_asset_is_missing(self):
        src = self._copy_project(self.tmp / "missing-asset")
        (src / "bin" / "aimost-hook").unlink()
        with self.assertRaises(RuntimeError) as cm:
            self._build_wheel(src, self.tmp / "dist-missing")
        self.assertIn("bin/aimost-hook", str(cm.exception))

    def test_an_installed_wheel_sets_up_codex_and_mcode(self):
        site = self.tmp / "site"
        self.unpack(self.whl, site)
        home = self.tmp / "home"
        home.mkdir()
        shell = self.tmp / "login-shell"
        shell.write_text("#!/bin/sh\necho /usr/local/bin/aimost\n")
        shell.chmod(0o755)
        env = {k: v for k, v in os.environ.items() if not k.startswith("AIMOST_") and k not in ("PYTHONPATH", "CODEX_HOME")}
        env.update({
            "PYTHONPATH": str(site), "HOME": str(home),
            "AIMOST_CONFIG_DIR": str(self.tmp / "config"), "AIMOST_STATE_DIR": str(self.tmp / "state"),
            "CODEX_HOME": str(self.tmp / "codex-home"), "AIMOST_MCODE_HOME": str(self.tmp / "minimax"),
            "AIMOST_OPENCODE_HOME": str(self.tmp / "opencode-home"),
            "AIMOST_WAKE_LIST": str(self.tmp / "wake.list"), "AIMOST_LOGIN_SHELL": str(shell),
            "AIMOST_CODEX_BIN": str(self.tmp / "no-codex"), "AIMOST_MCODE_BIN": str(self.tmp / "no-mcode"),
            "AIMOST_OPENCODE_BIN": str(self.tmp / "no-opencode"),
        })

        def run(*args):
            r = subprocess.run([sys.executable, *args], cwd=self.tmp, env=env, capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            return r.stdout

        installed = site / "aimost"
        probe = run("-c", "from aimost import codex_setup, mcode_setup, opencode_setup; "
                         "print(codex_setup.code_root()); print(codex_setup._has_entry(codex_setup.code_root())); "
                         "print(mcode_setup.code_root() == codex_setup.code_root()); "
                         "print((mcode_setup.code_root() / mcode_setup.SKILL_FILES['inbox']).is_file()); "
                         "print(opencode_setup.code_root() == codex_setup.code_root()); "
                         "print(opencode_setup.render_plugin(opencode_setup.code_root()) is not None)")
        self.assertEqual(probe.split(), [str(installed), "True", "True", "True", "True", "True"])

        run("-m", "aimost", "setup", "--codex")
        codex_hooks = self.tmp / "codex-home" / "hooks.json"
        self.assertTrue(codex_hooks.is_file())
        self.assertIn("--harness codex", codex_hooks.read_text())
        root_file = self.tmp / "config" / "codex" / "code-root"
        self.assertEqual(root_file.read_text().strip(), str(installed))
        self.assertTrue(os.access(installed / "bin" / "aimost-hook", os.X_OK))

        run("-m", "aimost", "setup", "--mcode")
        mcode_hooks = self.tmp / "minimax" / "hooks.json"
        self.assertTrue(mcode_hooks.is_file())
        self.assertIn("--harness mcode", mcode_hooks.read_text())
        mcode_root = self.tmp / "config" / "mcode" / "code-root"
        self.assertEqual(mcode_root.read_text().strip(), str(installed))
        for name, rel in (("inbox", "mcode-skills/inbox/SKILL.md"), ("remind", "skills/remind/SKILL.md"),
                          ("session-mode", "mcode-skills/session-mode/SKILL.md")):
            self.assertEqual((self.tmp / "minimax" / "skills" / name / "SKILL.md").read_text(),
                             (ROOT / rel).read_text())

        mcode_shim = self.tmp / "config" / "mcode" / "aimost-hook"
        self.assertTrue(os.access(mcode_shim, os.X_OK))
        self.assertTrue(os.access(mcode_shim.parent / "code-root", os.R_OK))
        # the shim runs from a foreign directory with no PYTHONPATH: bin/aimost-hook finds the installed package itself
        (self.tmp / "state" / "inbox").mkdir(parents=True, exist_ok=True)
        foreign = self.tmp / "foreign"
        foreign.mkdir()
        hook_env = {k: v for k, v in env.items() if k != "PYTHONPATH"}
        hook_env["AIMOST_ROLE"] = "ops"
        r = subprocess.run([str(mcode_shim), "inbox", "--harness", "mcode"], cwd=foreign, env=hook_env, text=True,
                           input='{"session_id": "S1", "turn_id": "T1", "hook_event_name": "UserPromptSubmit"}',
                           capture_output=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), "the installed shim runs the hook")
        sessions = self.tmp / "state" / "adapters" / "mcode-sessions.json"
        self.assertEqual(json.loads(sessions.read_text()), {"ops": "S1"},
                         "the hook reached the installed package and noted the session")

        run("-m", "aimost", "setup", "--opencode")
        oc_conf = self.tmp / "opencode-home" / "opencode.json"
        self.assertTrue(oc_conf.is_file())
        self.assertIn(str(self.tmp / "config" / "opencode" / "plugin"), json.loads(oc_conf.read_text())["plugins"])
        oc_plugin = self.tmp / "config" / "opencode" / "plugin" / "index.js"
        self.assertTrue(oc_plugin.is_file())
        self.assertIn(str(self.tmp / "config" / "opencode" / "aimost-hook"), oc_plugin.read_text())
        self.assertNotIn("__AIMOST_", oc_plugin.read_text(), "every placeholder is filled from the installed package")
        for name, rel in (("inbox", "opencode-skills/inbox/SKILL.md"), ("remind", "skills/remind/SKILL.md"),
                          ("session-mode", "opencode-skills/session-mode/SKILL.md")):
            self.assertEqual((self.tmp / "opencode-home" / "skills" / name / "SKILL.md").read_text(),
                             (ROOT / rel).read_text())
        oc_shim = self.tmp / "config" / "opencode" / "aimost-hook"
        self.assertTrue(os.access(oc_shim, os.X_OK))
        r = subprocess.run([str(oc_shim), "inbox", "--harness", "opencode"], cwd=foreign, env=hook_env, text=True,
                           input=json.dumps({"session_id": "S2", "turn_id": "M1", "hook_event_name": "UserPromptSubmit",
                                             "prompt": "hi", "aimost_wake": True}),
                           capture_output=True)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), "the installed shim runs the hook")
        sessions = self.tmp / "state" / "adapters" / "opencode-sessions.json"
        self.assertEqual(json.loads(sessions.read_text()), {"ops": "S2"},
                         "the opencode hook reached the installed package and noted the session")


class CheckoutRoot(unittest.TestCase):
    def test_checkout_code_root_is_the_repository_root(self):
        from aimost import codex_setup, mcode_setup, opencode_setup
        self.assertEqual(codex_setup.code_root(), ROOT)
        self.assertTrue(codex_setup._has_entry(ROOT))
        self.assertEqual(mcode_setup.code_root(), ROOT)
        self.assertEqual(opencode_setup.code_root(), ROOT)


if __name__ == "__main__":
    unittest.main()


class CachedLauncher(unittest.TestCase):
    """bin/aimost of an older version in the Claude Code plugin cache runs the newest version installed next to it."""

    def make(self, base, version):
        d = Path(base) / "plugins" / "cache" / "m" / "ai-most" / version
        (d / "bin").mkdir(parents=True)
        shutil.copy(ROOT / "bin" / "aimost", d / "bin" / "aimost")
        (d / "src" / "aimost").mkdir(parents=True)
        (d / "src" / "aimost" / "__init__.py").write_text("")
        (d / "src" / "aimost" / "__main__.py").write_text(f"print('{version}')\n")
        return d / "bin" / "aimost"

    def run_it(self, launcher):
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        sh = "sh"
        if os.name == "nt":   # the sh of Git for Windows, as Claude Code runs it there
            from aimost import winexec
            sh = winexec.bash()
        return subprocess.run([sh, str(launcher)], capture_output=True, text=True, env=env).stdout.strip()

    def test_old_runs_newest_never_older(self):
        with tempfile.TemporaryDirectory() as t:
            old, new = self.make(t, "0.1.3"), self.make(t, "0.1.10")
            self.make(t, "0.1.9")
            self.assertEqual(self.run_it(old), "0.1.10", "semantic order, not text order")
            self.assertEqual(self.run_it(new), "0.1.10")

    def test_outside_the_cache_runs_itself(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "checkout"
            (d / "bin").mkdir(parents=True)
            shutil.copy(ROOT / "bin" / "aimost", d / "bin" / "aimost")
            (d / "src" / "aimost").mkdir(parents=True)
            (d / "src" / "aimost" / "__init__.py").write_text("")
            (d / "src" / "aimost" / "__main__.py").write_text("print('checkout')\n")
            self.assertEqual(self.run_it(d / "bin" / "aimost"), "checkout")

    def test_utf8_mode_is_asked_for_on_windows_only(self):
        # POSIX: the environment the launcher was given, nothing added; Git Bash: PYTHONUTF8=1 (a pipe carries the code page)
        with tempfile.TemporaryDirectory() as t:
            d = Path(t) / "checkout"
            (d / "bin").mkdir(parents=True)
            shutil.copy(ROOT / "bin" / "aimost", d / "bin" / "aimost")
            (d / "src" / "aimost").mkdir(parents=True)
            (d / "src" / "aimost" / "__init__.py").write_text("")
            (d / "src" / "aimost" / "__main__.py").write_text("import os\nprint(os.environ.get('PYTHONUTF8', '-'))\n")
            old = os.environ.pop("PYTHONUTF8", None)
            try:
                got = self.run_it(d / "bin" / "aimost")
            finally:
                if old is not None:
                    os.environ["PYTHONUTF8"] = old
            self.assertEqual(got, "1" if os.name == "nt" else "-")
