"""The bridge's background services on Windows: tasks of the Windows Task Scheduler (``aimost setup``).

Windows has no systemd. ``aimost setup`` registers one task per core service in the folder ``\\aimost\\`` of the Task
Scheduler: it starts when the user logs on, runs without a window (``pythonw.exe``) and with the user's own rights —
no administrator is needed. The bridge lives while the user is logged on; so do the user's Claude Code and Codex sessions
it serves.

    \\aimost\\aimost-link       aimost link serve       (listens to the chat)
    \\aimost\\aimost-dispatch   aimost dispatch serve   (wakes the sessions)

A task runs ``pythonw.exe -X utf8 -m aimost.winservice <log> <command…>`` in the directory holding the ``aimost``
package. This module, run that way, is the service's supervisor, as systemd's ``Restart=on-failure`` is on Linux: it
sends the output into ``<state>/log/<task>.log``, reads ``<config>/service.env`` into the environment, runs the command
and runs it again ``RESTART_S`` seconds after it stopped with an error.

``<config>/service.env`` — ``NAME=value`` lines, ``#`` a comment — is what a systemd unit's ``Environment=`` is: the
variables a service needs that the logon environment lacks, such as ``HTTPS_PROXY`` for a harness that reaches its
provider through a proxy (the dispatcher hands the proxy variables on to the sessions it wakes).

The task definitions are kept as ``<state>/schtasks/<task>.xml``: the file is what was registered, so a repeated
``aimost setup`` registers again only what changed, and the code directory in it tells the version the task runs.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import Callable, Dict, List, Optional
from xml.sax.saxutils import escape

from . import paths

FOLDER = "\\aimost\\"
TASKS = {"aimost-link": "link serve", "aimost-dispatch": "dispatch serve"}
RESTART_S = 30
LOG_MAX = 5 * 1024 * 1024   # a log over this is moved to <log>.1 at the service's start


def schtasks() -> str:
    return os.environ.get("AIMOST_SCHTASKS", "schtasks")


def task_dir() -> Path:
    return paths.state_dir() / "schtasks"


def env_file() -> Path:
    return paths.config_dir() / "service.env"


def _pythonw(python: str) -> str:
    """The windowless interpreter next to ``python`` (a console one would open a window at every logon)."""
    w = Path(python).with_name("pythonw.exe")
    return str(w) if w.is_file() else python


def _user() -> str:
    """``machine\\user`` of this logon, as ``whoami`` says it (``USERDOMAIN`` is not to be trusted: under OpenSSH it is
    the workgroup, which the Task Scheduler cannot map to an account)."""
    try:
        r = subprocess.run(["whoami"], capture_output=True, text=True, errors="replace", timeout=10)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        pass
    return f"{os.environ.get('COMPUTERNAME', '')}\\{os.environ.get('USERNAME', '')}".lstrip("\\")


def task_xml(name: str, vals: Dict[str, str]) -> str:
    """The Task Scheduler definition of one service (schema 1.2): at logon of this user, least privilege, no time limit,
    one instance, on battery too."""
    log = str(Path(vals["LOG"]) / f"{name}.log")
    args = f'-X utf8 -m aimost.winservice "{log}" {TASKS[name]}'
    user = escape(_user())
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>ai-most: {escape(TASKS[name])}</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <UserId>{user}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{user}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Hidden>false</Hidden>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>999</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{escape(_pythonw(vals["PYTHON"]))}</Command>
      <Arguments>{escape(args)}</Arguments>
      <WorkingDirectory>{escape(vals["PYTHONPATH"])}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def _run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([schtasks(), *args], capture_output=True, text=True, errors="replace")


def registered(name: str) -> bool:
    return _run("/Query", "/TN", FOLDER + name).returncode == 0


def running(name: str) -> bool:
    """Whether the task runs now. Asked of PowerShell: its state is an enum, the text of ``schtasks /Query`` is in the
    system's language."""
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                        f"(Get-ScheduledTask -TaskPath '{FOLDER}' -TaskName '{name}').State"],
                       capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() == "Running"


def install(start: bool, out: Callable[[str], None] = print, vals: Optional[Dict[str, str]] = None) -> List[str]:
    """Register the tasks whose definition changed (or that are missing); start what changed or is not running when
    ``start``. Returns the changed task names. ``vals`` as for ``install.install_systemd``."""
    from . import install as inst
    vals = vals or inst.values()
    paths.private_dir(Path(vals["LOG"]))
    d = paths.private_dir(task_dir())
    changed = []
    for name in TASKS:
        p, text = d / f"{name}.xml", task_xml(name, vals)
        try:
            same = p.read_text(encoding="utf-16") == text
        except OSError:
            same = False
        if same and registered(name):
            continue
        p.write_text(text, encoding="utf-16")
        r = _run("/Create", "/TN", FOLDER + name, "/XML", str(p), "/F")
        if r.returncode != 0:
            out(f"✗ task {FOLDER}{name} not registered: {(r.stderr or r.stdout).strip()}")
            p.unlink()
            continue
        out(f"+ task {FOLDER}{name}")
        changed.append(name)
    if not start:
        out("! no bots yet — tasks registered but not started: put a bot token into "
            f"{paths.config_dir() / 'bots'}/<connection>/<role> (or `aimost bot add`), then run `aimost setup` again")
        return changed
    for name in TASKS:
        if name in changed or not running(name):
            _run("/End", "/TN", FOLDER + name)
            _run("/Run", "/TN", FOLDER + name)
    return changed


def task_version(name: str) -> Optional[str]:
    """Version of the ``aimost`` package a task runs, as ``install.unit_version``: None — no task file, "" — its code
    directory is gone."""
    try:
        text = (task_dir() / f"{name}.xml").read_text(encoding="utf-16")
    except OSError:
        return None
    m = re.search(r"<WorkingDirectory>(.+?)</WorkingDirectory>", text)
    if not m:
        return None
    try:
        init = (Path(m.group(1).replace("&amp;", "&")) / "aimost" / "__init__.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    v = re.search(r'^__version__\s*=\s*"([^"]+)"', init, re.M)
    return v.group(1) if v else ""


def check(out: Callable[[str], None] = print) -> int:
    bad = 0
    for name in TASKS:
        if running(name):
            out(f"  ✓ task {FOLDER}{name} running")
        else:
            state = "registered, not running" if registered(name) else "not registered"
            out(f"  ✗ task {FOLDER}{name} {state} (aimost setup; log {paths.state_dir() / 'log' / (name + '.log')})")
            bad = 1
    return bad


def load_env(p: Path) -> Dict[str, str]:
    """``NAME=value`` lines of a service environment file; a missing file is empty."""
    got: Dict[str, str] = {}
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return got
    for line in lines:
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", k.strip()):
            got[k.strip()] = v.strip().strip('"')
    return got


def _open_log(log: Path):
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        if log.stat().st_size > LOG_MAX:
            os.replace(log, log.with_name(log.name + ".1"))
    except OSError:
        pass
    return open(log, "a", encoding="utf-8", buffering=1)


def serve(argv: List[str], sleep: Callable[[float], None] = time.sleep) -> int:
    """``<log> <command…>``: run the command as a service — output into the log, ``service.env`` read, run again after
    an error."""
    if len(argv) < 2:
        print("usage: python -m aimost.winservice <log> <command…>", file=sys.stderr)
        return 2
    f = _open_log(Path(argv[0]))
    sys.stdout = sys.stderr = f
    os.environ["PYTHONUTF8"] = "1"
    os.environ.update(load_env(env_file()))
    from .cli import main
    while True:
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} aimost {' '.join(argv[1:])} — start", flush=True)
        try:
            rc = main(argv[1:])
        except SystemExit as e:
            rc = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
        except Exception:
            traceback.print_exc()
            rc = 1
        if rc == 0:
            return 0
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} exit {rc} — again in {RESTART_S} s", flush=True)
        sleep(RESTART_S)


if __name__ == "__main__":
    sys.exit(serve(sys.argv[1:]))
