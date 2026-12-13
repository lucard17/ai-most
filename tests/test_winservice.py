"""The bridge's services on Windows: tasks of the Task Scheduler (winservice). A fake ``schtasks`` logs its calls on any
OS; the last class registers real tasks on Windows only."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from helpers import IsolatedTest

from aimost import install, paths, winservice

FAKE = r"""#!%(py)s
import os, sys
d = os.path.dirname(os.path.abspath(__file__))
open(os.path.join(d, "calls"), "a", encoding="utf-8").write(" ".join(sys.argv[1:]) + "\n")
if sys.argv[1] == "/Query" and not os.path.exists(os.path.join(d, "registered")):
    sys.exit(1)
if sys.argv[1] == "/Create":
    open(os.path.join(d, "registered"), "w").close()
    sys.exit(int(open(os.path.join(d, "create_rc")).read()) if os.path.exists(os.path.join(d, "create_rc")) else 0)
"""


class Tasks(IsolatedTest):
    def setUp(self):
        super().setUp()
        d = self.tmp / "st"
        d.mkdir()
        exe = d / "schtasks"
        exe.write_text(FAKE % {"py": sys.executable})
        exe.chmod(0o755)
        self.d = d
        old = os.environ.get("AIMOST_SCHTASKS")
        os.environ["AIMOST_SCHTASKS"] = str(exe)
        self.addCleanup(lambda: os.environ.pop("AIMOST_SCHTASKS") if old is None else os.environ.update(AIMOST_SCHTASKS=old))
        p = mock.patch.object(winservice, "running", return_value=False)
        p.start()
        self.addCleanup(p.stop)
        self.out = []

    def calls(self):
        try:
            return (self.d / "calls").read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            return []

    def vals(self):
        return {"PYTHON": sys.executable, "PYTHONPATH": str(Path(winservice.__file__).resolve().parent.parent),
                "PATH": "", "LOG": str(paths.state_dir() / "log")}

    def test_the_task_starts_at_logon_windowless_with_least_privilege_and_no_time_limit(self):
        x = winservice.task_xml("aimost-link", self.vals())
        for needle in ("<LogonTrigger>", "<RunLevel>LeastPrivilege</RunLevel>", "<ExecutionTimeLimit>PT0S</ExecutionTimeLimit>",
                       "<MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>",
                       "-m aimost.winservice", "link serve", "aimost-link.log"):
            self.assertIn(needle, x)
        self.assertIn(f"<WorkingDirectory>{self.vals()['PYTHONPATH']}</WorkingDirectory>", x)

    def test_both_tasks_are_registered_and_started(self):
        changed = winservice.install(start=True, out=self.out.append, vals=self.vals())
        self.assertEqual(changed, ["aimost-link", "aimost-dispatch"])
        creates = [c for c in self.calls() if c.startswith("/Create")]
        self.assertEqual(len(creates), 2)
        self.assertIn("/TN \\aimost\\aimost-link /XML", creates[0])
        self.assertEqual(sum(c.startswith("/Run") for c in self.calls()), 2)
        self.assertTrue((winservice.task_dir() / "aimost-link.xml").read_text(encoding="utf-16").startswith("<?xml"))

    def test_a_repeated_setup_registers_nothing_again(self):
        winservice.install(start=False, out=self.out.append, vals=self.vals())
        (self.d / "calls").unlink()
        self.assertEqual(winservice.install(start=False, out=self.out.append, vals=self.vals()), [])
        self.assertFalse([c for c in self.calls() if c.startswith("/Create")])

    def test_a_new_code_directory_registers_again(self):
        winservice.install(start=False, out=self.out.append, vals=self.vals())
        v = dict(self.vals(), PYTHONPATH=str(self.tmp / "other"))
        self.assertEqual(winservice.install(start=False, out=self.out.append, vals=v), ["aimost-link", "aimost-dispatch"])

    def test_no_bots_registers_but_does_not_start(self):
        winservice.install(start=False, out=self.out.append, vals=self.vals())
        self.assertFalse([c for c in self.calls() if c.startswith("/Run")])
        self.assertIn("not started", "\n".join(self.out))

    def test_a_refused_registration_is_said_and_not_remembered(self):
        (self.d / "create_rc").write_text("1")
        self.assertEqual(winservice.install(start=False, out=self.out.append, vals=self.vals()), [])
        self.assertIn("not registered", "\n".join(self.out))
        self.assertFalse((winservice.task_dir() / "aimost-link.xml").exists())

    def test_the_version_a_task_runs_comes_from_its_code_directory(self):
        from aimost import __version__
        self.assertIsNone(winservice.task_version("aimost-dispatch"))
        winservice.install(start=False, out=self.out.append, vals=self.vals())
        self.assertEqual(winservice.task_version("aimost-dispatch"), __version__)
        winservice.install(start=False, out=self.out.append, vals=dict(self.vals(), PYTHONPATH=str(self.tmp / "gone")))
        self.assertEqual(winservice.task_version("aimost-dispatch"), "")

    def test_setup_on_windows_chooses_the_task_scheduler(self):
        with mock.patch.object(install.os, "name", "nt"), mock.patch.object(install.sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {"AIMOST_SERVICE_MANAGER": ""}), \
                mock.patch.object(install.shutil, "which", lambda n: n if n == winservice.schtasks() else None):
            self.assertEqual(install.service_manager(), "schtasks")


class Supervisor(IsolatedTest):
    def test_the_environment_file_is_read(self):
        p = self.tmp / "service.env"
        p.write_text('# proxy\nHTTPS_PROXY=http://127.0.0.1:1108\nNO_PROXY="localhost"\nbad line\n1X=no\n', encoding="utf-8")
        self.assertEqual(winservice.load_env(p), {"HTTPS_PROXY": "http://127.0.0.1:1108", "NO_PROXY": "localhost"})
        self.assertEqual(winservice.load_env(self.tmp / "none"), {})

    def test_a_failed_command_runs_again_and_a_clean_exit_ends(self):
        rcs, slept = [3, 0], []
        log = self.tmp / "log" / "t.log"
        out, err = sys.stdout, sys.stderr
        try:
            with mock.patch("aimost.cli.main", side_effect=lambda a: rcs.pop(0)):
                rc = winservice.serve([str(log), "link", "serve"], sleep=slept.append)
        finally:
            sys.stdout.close()
            sys.stdout, sys.stderr = out, err
        self.assertEqual((rc, slept), (0, [winservice.RESTART_S]))
        text = log.read_text(encoding="utf-8")
        self.assertEqual(text.count("— start"), 2)
        self.assertIn("exit 3", text)


@unittest.skipUnless(os.name == "nt" and os.environ.get("AIMOST_WIN_TASKS") == "1",
                     "registers real tasks: Windows with AIMOST_WIN_TASKS=1 only")
class RealTaskScheduler(IsolatedTest):
    def test_a_task_registers_runs_and_is_removed(self):
        name = "aimost-test"
        old = dict(winservice.TASKS)
        winservice.TASKS.clear()
        winservice.TASKS[name] = "--version"
        self.addCleanup(lambda: (winservice.TASKS.clear(), winservice.TASKS.update(old)))
        self.addCleanup(lambda: subprocess.run(["schtasks", "/Delete", "/TN", winservice.FOLDER + name, "/F"],
                                               capture_output=True))
        vals = {"PYTHON": sys.executable, "PYTHONPATH": str(Path(winservice.__file__).resolve().parent.parent),
                "PATH": "", "LOG": str(self.tmp / "log")}
        self.assertEqual(winservice.install(start=True, out=print, vals=vals), [name])
        self.assertTrue(winservice.registered(name))
        import time
        for _ in range(30):
            log = self.tmp / "log" / f"{name}.log"
            if log.exists() and "start" in log.read_text(encoding="utf-8"):
                break
            time.sleep(1)
        self.assertIn("— start", (self.tmp / "log" / f"{name}.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
