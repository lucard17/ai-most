"""Starting programs on Windows the way POSIX does.

On POSIX a program is any executable file: a binary or a script with a ``#!`` line. Windows starts only ``.exe`` (and,
through ``cmd``, ``.cmd``/``.bat``), and finds ``claude.cmd`` for ``claude`` only through ``PATHEXT``. ``install()`` —
called once at import of the package, on Windows only — makes every ``subprocess`` launch of the bridge resolve its
program the POSIX way: ``sh`` and ``bash`` (bare or as ``/bin/…``) are Git Bash; a name or path is looked up with
``PATHEXT``; a script with a ``#!`` line runs under the interpreter it names when that is a Windows program (a native
path, or ``/usr/bin/env <name>`` on ``PATH``), else under Git Bash (``AIMOST_BASH``, else the ``bash.exe`` of the Git for
Windows on ``PATH``, else its default install). Never the
``bash.exe`` of ``System32``: that one is WSL, another machine. On POSIX nothing changes.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from typing import List, Optional

_WIN_EXT = (".exe", ".com", ".cmd", ".bat")
_SHELLS = ("sh", "bash", "/bin/sh", "/bin/bash", "/usr/bin/sh", "/usr/bin/bash")
_bash: Optional[str] = None


def bash() -> Optional[str]:
    """Git Bash's ``bash.exe``, None when there is none."""
    global _bash
    if _bash:
        return _bash
    cands = [os.environ.get("AIMOST_BASH")]
    git = shutil.which("git")
    if git:   # …\Git\cmd\git.exe → …\Git\bin\bash.exe
        cands.append(os.path.join(os.path.dirname(os.path.dirname(git)), "bin", "bash.exe"))
    cands += [os.path.join(os.environ.get(v) or "", "Git", "bin", "bash.exe") for v in ("ProgramW6432", "ProgramFiles")]
    for c in cands:
        if c and os.path.isfile(c) and "system32" not in c.lower():
            _bash = c
            return c
    return None


def _shebang(path: str) -> Optional[List[str]]:
    """The words of a script's ``#!`` line, None when the file is not a script."""
    try:
        with open(path, "rb") as f:
            head = f.readline(512)
    except OSError:
        return None
    if not head.startswith(b"#!"):
        return None
    return head[2:].decode("utf-8", "replace").strip().split()


def _interpreter(words: List[str]) -> Optional[List[str]]:
    """A Windows program for a ``#!`` line that names one Windows can start: a native path (``#!C:\\Python312\\python.exe``)
    or ``/usr/bin/env <name>`` found on ``PATH`` (``python3`` falls back to ``python``). None — leave it to Git Bash."""
    if not words:
        return None
    if words[0] in ("/usr/bin/env", "/bin/env") and len(words) > 1:
        name = words[1]
        exe = shutil.which(name) or (shutil.which("python") if name.startswith("python") else None)
        if exe and exe.lower().endswith(_WIN_EXT) and "windowsapps" not in exe.lower():
            return [exe, *words[2:]]
        return None
    if os.path.isfile(words[0]) and words[0].lower().endswith(_WIN_EXT):
        return list(words)
    return None


def resolve(argv: List[str]) -> List[str]:
    """The argv Windows can start for a POSIX-style one; unchanged when it is not a program we can place."""
    if not argv or not isinstance(argv[0], (str, os.PathLike)):
        return argv
    prog = os.fspath(argv[0])
    if prog.lower().endswith(_WIN_EXT):
        return argv
    if prog in _SHELLS:   # ``sh -c …``: Git Bash; a ``bash`` on PATH may be the WSL one
        b = bash()
        return [b, *argv[1:]] if b else argv
    found = shutil.which(prog) or (prog if os.path.isfile(prog) else None)
    if not found:
        return argv
    if found.lower().endswith(_WIN_EXT):
        return [found, *argv[1:]]
    words = _shebang(found)
    if words is not None:
        interp = _interpreter(words)
        if interp:
            return [*interp, found, *argv[1:]]
        b = bash()
        if b:   # forward slashes: the script's own ``dirname "$0"`` must split it
            return [b, found.replace("\\", "/"), *argv[1:]]
    return argv


def pid_alive(pid: int) -> bool:
    """Whether process ``pid`` is running, on Windows (where ``os.kill(pid, 0)`` is not a look: it sends Ctrl+C or ends
    the process). A process that cannot be opened for lack of rights exists."""
    import ctypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    h = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return ctypes.get_last_error() == 5   # ERROR_ACCESS_DENIED: there, not ours
    try:
        code = ctypes.c_ulong()
        return not k.GetExitCodeProcess(h, ctypes.byref(code)) or code.value == 259   # STILL_ACTIVE
    finally:
        k.CloseHandle(h)


def install() -> None:
    """Route every ``subprocess.Popen`` (``run`` and friends use it) through ``resolve``. Windows only; idempotent."""
    if os.name != "nt" or getattr(subprocess.Popen, "_aimost_winexec", False):
        return
    orig = subprocess.Popen.__init__

    def init(self, args, *a, **kw):
        if not kw.get("shell") and isinstance(args, (list, tuple)):
            args = resolve(list(args))
        orig(self, args, *a, **kw)

    subprocess.Popen.__init__ = init
    subprocess.Popen._aimost_winexec = True
