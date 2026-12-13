"""The bridge's background services on Windows: tasks of the Windows Task Scheduler (``aimost setup``).

Windows has no systemd. ``aimost setup`` registers one task per core service in the folder ``\\aimost\\`` of the Task
Scheduler: it starts when the user logs on, runs without a window (``pythonw.exe``) and with the user's own rights —
no administrator is needed. The bridge lives while the user is logged on; so do the user's Claude Code and Codex sessions
it serves.

    \\aimost\\aimost-link       aimost link serve       (listens to the chat)
    \\aimost\\aimost-dispatch   aimost dispatch serve   (wakes the sessions)

A task runs ``pythonw.exe -X utf8 -m aimost.winservice <log> <command…>`` in the directory holding the ``aimost``
package. This module, run that way, is the service's supervisor, as systemd's ``Restart=on-failure`` is on Linux: it
reads ``<config>/service.env`` into the environment and runs ``python.exe -m aimost <command…>`` as its child, output
into ``<state>/log/<task>.log`` and no window, again ``RESTART_S`` seconds after it stopped with an error — each attempt
a fresh process, so nothing of a failed run stays and an update is picked up. The child is in a job object that ends
with the supervisor: the Task Scheduler's ``/End`` stops the service whole, as stopping a systemd unit kills its cgroup.
A path with ``%`` is refused: the Task Scheduler expands ``%NAME%`` in a task's command line and has no escape for it.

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
    one instance (a new start stops the running one), on battery too. ``ValueError`` for a path with ``%``."""
    log = str(Path(vals["LOG"]) / f"{name}.log")
    for p in (log, vals["PYTHON"], vals["PYTHONPATH"]):
        if "%" in p:
            raise ValueError(f"the Task Scheduler would expand the % in {p}")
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
    <MultipleInstancesPolicy>StopExisting</MultipleInstancesPolicy>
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


def running(name: str) -> Optional[bool]:
    """Whether the task runs now; None — unknown (no PowerShell, or it failed). Asked of PowerShell: its state is an
    enum, the text of ``schtasks /Query`` is in the system's language."""
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command",
                            f"$t = Get-ScheduledTask -TaskPath '{FOLDER}' -TaskName '{name}' -ErrorAction SilentlyContinue; "
                            "if ($t) { [string]$t.State } else { 'Missing' }"],
                           capture_output=True, text=True, errors="replace", timeout=60, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    state = r.stdout.strip()
    if r.returncode != 0 or not state:
        return None
    return state == "Running"


def install(start: bool, out: Callable[[str], None] = print, vals: Optional[Dict[str, str]] = None) -> List[str]:
    """Register the tasks whose definition changed (or that are missing); start what changed or is not running when
    ``start``. Returns the changed task names. ``vals`` as for ``install.install_systemd``."""
    from . import install as inst
    vals = vals or inst.values()
    paths.private_dir(Path(vals["LOG"]))
    d = paths.private_dir(task_dir())
    changed = []
    for name in TASKS:
        try:
            p, text = d / f"{name}.xml", task_xml(name, vals)
        except ValueError as e:
            out(f"✗ task {FOLDER}{name} not registered: {e}")
            continue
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
        state = True if name in changed else running(name)
        if state is None:
            out(f"? task {FOLDER}{name}: state unknown (PowerShell did not answer) — left as it is")
        elif name in changed or not state:   # one /Run: the task's policy stops a running instance first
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
        state = running(name)
        if state:
            out(f"  ✓ task {FOLDER}{name} running")
        elif state is None and registered(name):
            out(f"  ? task {FOLDER}{name} registered, state unknown (PowerShell did not answer)")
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
            v = v.strip()
            got[k.strip()] = v[1:-1] if len(v) > 1 and v[0] == v[-1] and v[0] in "'\"" else v   # one pair of quotes
    return got


def _open_log(log: Path):
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        if log.stat().st_size > LOG_MAX:
            paths.replace(log, log.with_name(log.name + ".1"))
    except OSError:
        pass
    return open(log, "a", encoding="utf-8", buffering=1)


def _console_python() -> str:
    """``python.exe`` next to the ``pythonw.exe`` the supervisor runs under: the service itself is a console program
    (started without a window), so it and the programs it starts have standard handles."""
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").is_file():
        return str(exe.with_name("python.exe"))
    return sys.executable


_job = None


def _in_job(proc: subprocess.Popen) -> None:
    """Put ``proc`` (and so all it starts) into a job object that kills its processes when its last handle closes — the
    supervisor holds the only one, so the service ends with it however it ends. Windows only; best effort."""
    global _job
    if os.name != "nt":
        return
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    if _job is None:
        class Basic(ctypes.Structure):
            _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                        ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                        ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                        ("SchedulingClass", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("Basic", Basic), ("Io", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                        ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                        ("PeakJobMemoryUsed", ctypes.c_size_t)]

        k.CreateJobObjectW.restype = wintypes.HANDLE
        k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
        k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
        job = k.CreateJobObjectW(None, None)
        info = Extended()
        info.Basic.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not job or not k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)):
            print(f"no job object (error {ctypes.get_last_error()}): the Task Scheduler's /End may leave the service "
                  "running", flush=True)
            return
        _job = job
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    if not k.AssignProcessToJobObject(_job, int(proc._handle)):   # type: ignore[attr-defined]
        print(f"not in the job object (error {ctypes.get_last_error()})", flush=True)


def command(args: List[str]) -> List[str]:
    return [_console_python(), "-X", "utf8", "-m", "aimost", *args]


def serve(argv: List[str], sleep: Callable[[float], None] = time.sleep,
          cmd: Callable[[List[str]], List[str]] = command) -> int:
    """``<log> <command…>``: run the command as a service — ``service.env`` read, a child process per attempt with its
    output into the log, run again after an error."""
    if len(argv) < 2:
        print("usage: python -m aimost.winservice <log> <command…>", file=sys.stderr)
        return 2
    f = _open_log(Path(argv[0]))
    sys.stdout = sys.stderr = f
    env = dict(os.environ, PYTHONUTF8="1")
    env.update(load_env(env_file()))
    pkg = str(Path(__file__).resolve().parent.parent)   # the child runs this very package, wherever it is started
    env["PYTHONPATH"] = pkg + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    flags = 0x08000000 if os.name == "nt" else 0   # CREATE_NO_WINDOW
    while True:
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} aimost {' '.join(argv[1:])} — start", flush=True)
        try:
            p = subprocess.Popen(cmd(argv[1:]), stdin=subprocess.DEVNULL, stdout=f, stderr=f, env=env,
                                 creationflags=flags)
            _in_job(p)
            rc = p.wait()
        except OSError:
            traceback.print_exc()
            rc = 1
        if rc == 0:
            return 0
        print(f"{time.strftime('%Y-%m-%d %H:%M:%S')} exit {rc} — again in {RESTART_S} s", flush=True)
        sleep(RESTART_S)


if __name__ == "__main__":
    sys.exit(serve(sys.argv[1:]))
