"""Starting programs on Windows the way POSIX does.

On POSIX a program is any executable file: a binary or a script with a ``#!`` line. Windows starts only ``.exe`` (and,
through ``cmd``, ``.cmd``/``.bat``), and finds ``claude.cmd`` for ``claude`` only through ``PATHEXT``. ``install()`` —
called once at import of the package, on Windows only — makes every ``subprocess`` launch of the bridge resolve its
program the POSIX way: ``sh`` and ``bash`` (bare or as ``/bin/…``) are Git Bash; a bare name is looked up on ``PATH``
with ``PATHEXT`` (never in the current directory), a path relative to the child's ``cwd``; a script with a ``#!`` line runs under the interpreter it names when that is a Windows program (a native
path, or ``/usr/bin/env <name>`` on ``PATH``), else under Git Bash (``AIMOST_BASH``, else the ``bash.exe`` of the Git for
Windows on ``PATH``, else its default install). Never the ``bash.exe`` of ``System32``: that one is WSL, another machine.
A process without a console (a service under ``pythonw.exe``) starts its console programs without a window. On POSIX
nothing changes.
"""
from __future__ import annotations

import errno
import os
import shutil
import subprocess
from typing import Dict, List, Optional, Tuple

_WIN_EXT = (".exe", ".com", ".cmd", ".bat")
_SHELLS = ("sh", "bash", "/bin/sh", "/bin/bash", "/usr/bin/sh", "/usr/bin/bash")
CREATE_NO_WINDOW = 0x08000000
_OWN_CONSOLE = 0x00000010 | 0x00000008 | CREATE_NO_WINDOW   # CREATE_NEW_CONSOLE, DETACHED_PROCESS: the caller chose
# Git Bash turns an argument that looks like a POSIX path into a Windows one for every Windows program it starts
# (``/inbox`` → ``C:/Program Files/Git/inbox``); arguments are text here. Its environment is still converted (MSYS_NO_PATHCONV
# would stop that too, and ``PYTHONPATH="$root/src"`` of the launcher would reach Python as ``/c/…``).
_BASH_ENV = {"MSYS2_ARG_CONV_EXCL": "*"}
_bash: Optional[str] = None


def _which(name: str) -> Optional[str]:
    """``name`` on ``PATH`` only (with ``PATHEXT``, the name as given first — as ``shutil.which``), never in the current
    directory: Windows' own lookup tries that first, and a ``git.exe`` dropped into a session's directory must not run."""
    pathext = [e for e in (os.environ.get("PATHEXT") or ".COM;.EXE;.BAT;.CMD").split(";") if e]
    seen = set()
    for d in (os.environ.get("PATH") or "").split(os.pathsep):
        d = d.strip().strip('"')
        if not d or not os.path.isabs(d) or os.path.normcase(d) in seen:   # a relative entry is the current directory
            continue
        seen.add(os.path.normcase(d))
        for f in (name, *(name + e for e in pathext)):
            p = os.path.join(d, f)
            if os.path.isfile(p):
                return p
    return None


def bash() -> Optional[str]:
    """Git Bash's ``bash.exe``, None when there is none."""
    global _bash
    if _bash:
        return _bash
    cands = [os.environ.get("AIMOST_BASH")]
    git = _which("git")
    if git:   # …\Git\cmd\git.exe → …\Git\bin\bash.exe
        cands.append(os.path.join(os.path.dirname(os.path.dirname(git)), "bin", "bash.exe"))
    cands += [os.path.join(os.environ.get(v) or "", "Git", "bin", "bash.exe") for v in ("ProgramW6432", "ProgramFiles")]
    for c in cands:
        if c and os.path.isabs(c) and os.path.isfile(c) and "system32" not in c.lower():
            _bash = c
            return c
    return None


def _no_bash(prog: str) -> OSError:
    return FileNotFoundError(errno.ENOENT, "Git Bash not found (install Git for Windows or set AIMOST_BASH); the bash.exe "
                                           "of System32 is WSL and is never used", prog)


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
    or ``/usr/bin/env <name>`` found on ``PATH`` — not ``bash`` or ``sh``, which are Git Bash's (``python3`` falls back to ``python``; the Microsoft Store's stubs in
    ``WindowsApps`` are no interpreter). None — leave it to Git Bash."""
    if not words:
        return None
    if words[0] in ("/usr/bin/env", "/bin/env") and len(words) > 1:
        name = words[1]
        if name in ("bash", "sh"):   # on PATH this may be System32's bash.exe — WSL, another machine
            return None
        for cand in (name, "python") if name.startswith("python") and name != "python" else (name,):
            exe = _which(cand)
            if exe and exe.lower().endswith(_WIN_EXT) and "windowsapps" not in exe.lower():
                return [exe, *words[2:]]
        return None
    if os.path.isfile(words[0]) and words[0].lower().endswith(_WIN_EXT):
        return list(words)
    return None


def resolve(argv: List[str], cwd: Optional[str] = None) -> List[str]:
    """The argv Windows can start for a POSIX-style one. A bare name is looked up on ``PATH`` only; a path with a directory
    part is taken relative to ``cwd`` (the child's directory, as POSIX does), else to this process's. Raises
    ``FileNotFoundError`` for a bare name not on ``PATH`` and for what needs Git Bash where there is none."""
    if not argv or not isinstance(argv[0], (str, os.PathLike)):
        return argv
    prog = os.fspath(argv[0])
    if prog in _SHELLS:   # ``sh -c …``: Git Bash; a ``bash`` on PATH may be the WSL one
        b = bash()
        if not b:
            raise _no_bash(prog)
        return [b, *argv[1:]]
    if "/" in prog or "\\" in prog:
        found = shutil.which(os.path.join(os.fspath(cwd), prog) if cwd and not os.path.isabs(prog) else prog)
        if not found:
            return argv
    else:
        found = _which(prog)
        if not found:
            raise FileNotFoundError(errno.ENOENT, "not found on PATH", prog)
    if found.lower().endswith(_WIN_EXT):
        return [found, *argv[1:]]
    words = _shebang(found)
    if words is not None:
        interp = _interpreter(words)
        if interp:
            return [*interp, found, *argv[1:]]
        b = bash()
        if not b:
            raise _no_bash(found)
        return [b, found.replace("\\", "/"), *argv[1:]]   # forward slashes: the script's own ``dirname "$0"`` splits it
    return [found, *argv[1:]]


def _has_console() -> bool:
    import ctypes
    return bool(ctypes.windll.kernel32.GetConsoleWindow())


def prepare(args, kw: Dict) -> Tuple[object, Dict]:
    """``Popen``'s args and keywords as Windows must get them: the program resolved (``resolve``); no console window for a
    console program started from a process without one (a service under ``pythonw.exe``: every ``git``, ``cmd`` or
    ``claude.cmd`` would open a window on the user's desktop) unless the caller chose its console; Git Bash told to pass
    the arguments as they are."""
    kw = dict(kw)
    if not kw.get("shell") and isinstance(args, (list, tuple)):
        args = resolve(list(args), kw.get("cwd"))
        b = bash()
        if b and args and args[0] == b:
            env = dict(os.environ if kw.get("env") is None else kw["env"])
            for k, v in _BASH_ENV.items():
                env.setdefault(k, v)
            kw["env"] = env
    flags = kw.get("creationflags") or 0
    if not flags & _OWN_CONSOLE and not _has_console():
        kw["creationflags"] = flags | CREATE_NO_WINDOW
    return args, kw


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
    """Route every ``subprocess.Popen`` (``run`` and friends use it) through ``prepare``. Windows only; idempotent."""
    if os.name != "nt" or getattr(subprocess.Popen, "_aimost_winexec", False):
        return
    orig = subprocess.Popen.__init__

    def init(self, args, *a, **kw):
        if not a:   # keywords only (every call of the bridge); a positional bufsize… is left as given
            args, kw = prepare(args, kw)
        orig(self, args, *a, **kw)

    subprocess.Popen.__init__ = init
    subprocess.Popen._aimost_winexec = True
