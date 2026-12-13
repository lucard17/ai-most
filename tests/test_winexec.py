"""Starting programs on Windows the POSIX way (winexec). The lookup and the launch keywords are plain code and run on any
OS; the last class starts real windowless processes on Windows only."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from helpers import IsolatedTest

from aimost import winexec


class Lookup(IsolatedTest):
    def exe(self, d: Path, name: str, text: str = "") -> Path:
        d.mkdir(parents=True, exist_ok=True)
        p = d / name
        p.write_text(text)
        p.chmod(0o755)
        return p

    def test_a_bare_name_is_never_taken_from_the_current_directory(self):
        here, bin_ = self.tmp / "here", self.tmp / "bin"
        self.exe(here, "tool", "#!/bin/sh\n")
        bin_.mkdir()
        cwd = os.getcwd()
        os.chdir(here)
        try:
            with mock.patch.dict(os.environ, {"PATH": str(bin_)}):
                self.assertIsNone(winexec._which("tool"))
                with self.assertRaises(FileNotFoundError):
                    winexec.resolve(["tool", "x"])
        finally:
            os.chdir(cwd)   # before the temp directory goes: Windows cannot remove the current directory

    def test_a_relative_path_is_taken_from_the_childs_directory(self):
        p = self.exe(self.tmp / "work" / "sub", "tool.exe")
        self.assertEqual(winexec.resolve(["sub/tool.exe", "x"], cwd=str(self.tmp / "work")), [str(p), "x"])

    def test_a_shell_without_git_bash_is_refused_never_left_to_the_wsl_bash(self):
        with mock.patch.object(winexec, "bash", return_value=None):
            for sh in ("sh", "bash", "/bin/sh"):
                with self.assertRaisesRegex(FileNotFoundError, "Git Bash"):
                    winexec.resolve([sh, "-c", "true"])

    def test_python3_falls_back_to_python_past_the_store_stub(self):
        stub = self.exe(self.tmp / "WindowsApps", "python3.exe")
        real = self.exe(self.tmp / "Python312", "python.exe")
        with mock.patch.dict(os.environ, {"PATH": os.pathsep.join([str(stub.parent), str(real.parent)]), "PATHEXT": ".exe"}):
            self.assertEqual(winexec._interpreter(["/usr/bin/env", "python3", "-u"]), [str(real), "-u"])

    def test_env_bash_is_git_bashs_even_when_the_wsl_bash_is_first_on_path(self):
        wsl = self.exe(self.tmp / "System32", "bash.exe")
        with mock.patch.dict(os.environ, {"PATH": str(wsl.parent), "PATHEXT": ".exe"}):
            for sh in ("bash", "sh"):
                self.assertIsNone(winexec._interpreter(["/usr/bin/env", sh]))


class Prepare(unittest.TestCase):
    def test_git_bash_gets_the_arguments_as_they_are_and_the_callers_environment_is_left_alone(self):
        env = {"A": "1"}
        with mock.patch.object(winexec, "bash", return_value="C:/Git/bin/bash.exe"), \
                mock.patch.object(winexec, "_has_console", return_value=True):
            args, kw = winexec.prepare(["sh", "-c", "aimost post /inbox"], {"env": env})
            self.assertEqual(args[0], "C:/Git/bin/bash.exe")
            self.assertEqual(kw["env"]["MSYS2_ARG_CONV_EXCL"], "*")
            self.assertEqual(env, {"A": "1"})
            _, kw = winexec.prepare(["sh", "-c", "x"], {})
            self.assertEqual(kw["env"]["MSYS2_ARG_CONV_EXCL"], "*")
            self.assertNotIn("MSYS2_ARG_CONV_EXCL", os.environ)

    def test_no_console_window_from_a_process_without_one_unless_the_caller_chose(self):
        with mock.patch.object(winexec, "_has_console", return_value=False):
            self.assertEqual(winexec.prepare("x", {"shell": True})[1]["creationflags"], winexec.CREATE_NO_WINDOW)
            self.assertEqual(winexec.prepare("x", {"shell": True, "creationflags": 0x10})[1]["creationflags"], 0x10)
        with mock.patch.object(winexec, "_has_console", return_value=True):
            self.assertNotIn("creationflags", winexec.prepare("x", {"shell": True})[1])


@unittest.skipUnless(os.name == "nt", "Windows only")
class Windowless(IsolatedTest):
    def test_a_console_program_started_from_pythonw_gets_no_window(self):
        pyw = Path(sys.executable).with_name("pythonw.exe")
        if not pyw.is_file():
            self.skipTest("no pythonw.exe")
        out = self.tmp / "out.txt"
        code = ("import subprocess, sys, aimost\n"
                "r = subprocess.run([sys.argv[1], '-c', 'import ctypes; print(ctypes.windll.kernel32.GetConsoleWindow())'],"
                " capture_output=True, text=True, stdin=subprocess.DEVNULL)\n"
                "open(sys.argv[2], 'w').write(r.stdout.strip())\n")
        src = str(Path(winexec.__file__).resolve().parent.parent)
        subprocess.run([str(pyw), "-c", code, sys.executable, str(out)], env=dict(os.environ, PYTHONPATH=src), timeout=60)
        self.assertEqual(out.read_text().strip(), "0")


class Replace(unittest.TestCase):
    def test_the_client_replaces_files_only_through_paths_replace(self):
        # Windows refuses a rename over a file a reader holds open; paths.replace waits it out (POSIX: plain os.replace)
        import re
        src = Path(winexec.__file__).resolve().parent.parent
        bad = [f"{f.relative_to(src)}:{n}" for pkg in ("aimost", "aimost_gitlab") for f in sorted((src / pkg).rglob("*.py"))
               if f.name != "paths.py"
               for n, line in enumerate(f.read_text(encoding="utf-8").splitlines(), 1) if re.search(r"\bos\.replace\(", line)]
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
