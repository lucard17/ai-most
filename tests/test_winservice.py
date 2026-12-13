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
                       "<MultipleInstancesPolicy>StopExisting</MultipleInstancesPolicy>",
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
        self.assertFalse([c for c in self.calls() if c.startswith("/End")], "one /Run: the policy stops a running one")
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

    def test_an_unknown_state_starts_nothing_and_is_said(self):
        winservice.install(start=False, out=self.out.append, vals=self.vals())
        (self.d / "calls").unlink()
        with mock.patch.object(winservice, "running", return_value=None):
            winservice.install(start=True, out=self.out.append, vals=self.vals())
            self.assertFalse([c for c in self.calls() if c.startswith("/Run")])
            self.assertIn("state unknown", "\n".join(self.out))
            out = []
            self.assertEqual(winservice.check(out=out.append), 0)
            self.assertIn("state unknown", "\n".join(out))

    def test_a_path_with_a_percent_sign_is_refused(self):
        v = dict(self.vals(), LOG=str(self.tmp / "100%done"))
        self.assertEqual(winservice.install(start=False, out=self.out.append, vals=v), [])
        self.assertIn("would expand the %", "\n".join(self.out))
        self.assertFalse([c for c in self.calls() if c.startswith("/Create")])

    def test_setup_on_windows_chooses_the_task_scheduler(self):
        with mock.patch.object(install.os, "name", "nt"), mock.patch.object(install.sys, "platform", "win32"), \
                mock.patch.dict(os.environ, {"AIMOST_SERVICE_MANAGER": ""}), \
                mock.patch.object(install.shutil, "which", lambda n: n if n == winservice.schtasks() else None):
            self.assertEqual(install.service_manager(), "schtasks")


class Supervisor(IsolatedTest):
    def test_the_environment_file_is_read(self):
        p = self.tmp / "service.env"
        p.write_text('# proxy\nHTTPS_PROXY=http://127.0.0.1:1108\nNO_PROXY="localhost"\nbad line\n1X=no\n'
                     'A=\'"q"\'\nB="x\nC=""\n', encoding="utf-8")
        self.assertEqual(winservice.load_env(p), {"HTTPS_PROXY": "http://127.0.0.1:1108", "NO_PROXY": "localhost",
                                                  "A": '"q"', "B": '"x', "C": ""}, "one matching pair of quotes")
        self.assertEqual(winservice.load_env(self.tmp / "none"), {})

    def test_each_attempt_is_a_fresh_child_with_the_environment_file_and_a_clean_exit_ends(self):
        log, n = self.tmp / "log" / "t.log", self.tmp / "n"
        (paths.config_dir()).mkdir(parents=True, exist_ok=True)
        winservice.env_file().write_text("SVC_X=from-env-file\n", encoding="utf-8")
        child = ("import os, sys\n"
                 "p = sys.argv[1]; k = int(open(p).read()) if os.path.exists(p) else 0\n"
                 "open(p, 'w').write(str(k + 1))\n"
                 "print('pid', os.getpid(), os.environ.get('SVC_X'), flush=True)\n"
                 "sys.exit(3 if k == 0 else 0)\n")
        slept = []
        out, err = sys.stdout, sys.stderr
        try:
            rc = winservice.serve([str(log), "link", "serve"], sleep=slept.append,
                                  cmd=lambda a: [sys.executable, "-c", child, str(n), *a])
        finally:
            sys.stdout.close()
            sys.stdout, sys.stderr = out, err
        self.assertEqual((rc, slept), (0, [winservice.RESTART_S]))
        text = log.read_text(encoding="utf-8")
        self.assertEqual(text.count("— start"), 2)
        self.assertIn("exit 3", text)
        pids = [l.split()[1] for l in text.splitlines() if l.startswith("pid ")]
        self.assertEqual(len(set(pids)), 2, "two processes, not two runs in one")
        self.assertNotIn(str(os.getpid()), pids)
        self.assertIn("from-env-file", text)

    def test_the_command_is_the_console_python_of_the_package(self):
        c = winservice.command(["link", "serve"])
        self.assertEqual(c[1:], ["-X", "utf8", "-m", "aimost", "link", "serve"])
        self.assertFalse(c[0].lower().endswith("pythonw.exe"))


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

    def test_a_second_run_replaces_the_service_and_end_stops_it_whole(self):
        import shutil
        import time
        from aimost import winexec
        name = "aimost-test-end"
        pkg = self.tmp / "pkg"
        shutil.copytree(Path(winservice.__file__).resolve().parent, pkg / "aimost",
                        ignore=shutil.ignore_patterns("__pycache__"))
        (pkg / "aimost" / "__main__.py").write_text(
            "import os, sys, time\nopen(sys.argv[1], 'a').write(f'{os.getpid()}\\n')\ntime.sleep(600)\n")
        pids = self.tmp / "pids"
        old = dict(winservice.TASKS)
        winservice.TASKS.clear()
        winservice.TASKS[name] = f'"{pids}"'
        self.addCleanup(lambda: (winservice.TASKS.clear(), winservice.TASKS.update(old)))
        self.addCleanup(lambda: subprocess.run(["schtasks", "/Delete", "/TN", winservice.FOLDER + name, "/F"],
                                               capture_output=True))
        self.addCleanup(lambda: subprocess.run(["schtasks", "/End", "/TN", winservice.FOLDER + name], capture_output=True))

        def wait_lines(k):
            for _ in range(60):
                got = pids.read_text().split() if pids.exists() else []
                if len(got) >= k:
                    return got
                time.sleep(0.5)
            self.fail(f"{k} service start(s) not seen; log: {(self.tmp / 'log' / (name + '.log')).read_text()}")

        def wait_dead(pid):
            for _ in range(40):
                if not winexec.pid_alive(pid):
                    return True
                time.sleep(0.5)
            return False

        vals = {"PYTHON": sys.executable, "PYTHONPATH": str(pkg), "PATH": "", "LOG": str(self.tmp / "log")}
        self.assertEqual(winservice.install(start=True, out=print, vals=vals), [name])
        first = int(wait_lines(1)[0])
        self.assertTrue(winexec.pid_alive(first))
        subprocess.run(["schtasks", "/Run", "/TN", winservice.FOLDER + name], capture_output=True)
        second = int(wait_lines(2)[1])
        self.assertTrue(wait_dead(first), "a new start stops the running service, its child too")
        self.assertTrue(winexec.pid_alive(second))
        subprocess.run(["schtasks", "/End", "/TN", winservice.FOLDER + name], capture_output=True)
        self.assertTrue(wait_dead(second), "/End stops the service's child")


if __name__ == "__main__":
    unittest.main()
