"""Installing ai-most on a machine: config templates and background services (``aimost setup``).

Package data (``aimost/data``): ``config/*.example`` — templates copied into ``<config>`` once (never over the user's own
file); ``systemd/*.service`` — user units, ``launchd/*.plist`` — macOS agents; on Windows, tasks of the Task Scheduler
(``winservice``). Placeholders in services:

    @PYTHON@      the interpreter running ``aimost setup``
    @PYTHONPATH@  the directory holding the ``aimost`` package (works for a pip install and for a plain checkout or the
                  Claude Code plugin directory, where nothing is installed)
    @PATH@        directory of ``claude`` (the dispatcher wakes sessions with it), ``~/.local/bin`` and the system dirs
    @LOG@         launchd only: ``<state>/log``

A service file is rewritten only when its content changed, so a repeated ``aimost setup`` touches nothing.
Plugins may add services: ``SERVICES`` holds extra (file name, template text) pairs.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import paths

DATA = Path(__file__).resolve().parent / "data"
CORE_UNITS = ("aimost-link.service", "aimost-dispatch.service")
LAUNCHD_PREFIX = "io.github.lucard17."
# Extra services from plugins: (file name, template text) — systemd units or launchd plists by extension.
SERVICES: List[Tuple[str, str]] = []

# template name in data/config → file in <config>
TEMPLATES = {"confirm-patterns.example": "confirm-patterns", "confirm-deny.example": "confirm-deny",
             "private-patterns.example": "private-patterns"}


def unit_dir() -> Path:
    return Path(os.environ.get("AIMOST_UNIT_DIR") or paths._xdg("XDG_CONFIG_HOME", ".config") / "systemd" / "user")


def launchd_dir() -> Path:
    return Path(os.environ.get("AIMOST_LAUNCHD_DIR") or Path(os.path.expanduser("~")) / "Library" / "LaunchAgents")


def systemctl() -> str:
    return os.environ.get("AIMOST_SYSTEMCTL", "systemctl")


def values() -> Dict[str, str]:
    claude = shutil.which(os.environ.get("AIMOST_CLAUDE_BIN", "claude"))
    path = ([os.path.dirname(claude)] if claude else []) + [
        os.path.join(os.path.expanduser("~"), ".local", "bin"), "/usr/local/bin", "/usr/bin", "/bin"]
    return {"PYTHON": sys.executable, "PYTHONPATH": str(Path(__file__).resolve().parent.parent),
            "PATH": ":".join(dict.fromkeys(path)), "LOG": str(paths.state_dir() / "log")}


def render(text: str, vals: Dict[str, str]) -> str:
    for k, v in vals.items():
        text = text.replace(f"@{k}@", v)
    return text


def write_if_changed(p: Path, text: str) -> bool:
    try:
        if p.read_text(encoding="utf-8") == text:
            return False
    except OSError:
        pass
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    paths.replace(tmp, p)
    return True


def copy_templates(out: Callable[[str], None] = print) -> List[Path]:
    """Config templates into <config>, only where the user has no file yet (0600)."""
    made = []
    for src, dst in TEMPLATES.items():
        p = paths.config_dir() / dst
        if p.exists():
            continue
        paths.private_dir(p.parent)
        shutil.copyfile(DATA / "config" / src, p)
        os.chmod(p, 0o600)
        out(f"+ {p}" + (" — add your own patterns" if dst == "private-patterns" else ""))
        made.append(p)
    if not list((paths.config_dir() / "connections").glob("*.env")):
        out(f"! no connection: cp {DATA / 'config' / 'connection.env.example'} "
            f"{paths.config_dir() / 'connections'}/<name>.env, fill it in, chmod 600")
    return made


def _services(kind: str) -> List[Tuple[str, str]]:
    ext = ".service" if kind == "systemd" else ".plist"
    own = [(f.name, f.read_text(encoding="utf-8")) for f in sorted((DATA / kind).glob("*"))]
    return own + [(n, t) for n, t in SERVICES if n.endswith(ext) or (kind == "systemd" and n.endswith(".timer"))]


def install_systemd(start: bool, out: Callable[[str], None] = print,
                    vals: Optional[Dict[str, str]] = None) -> List[str]:
    """Render the user units; reload systemd; enable and (re)start the core ones when ``start``. Returns changed names.
    ``vals`` overrides a rendered value — used by ``firstrun`` to point the units at the plugin cache code line."""
    vals, changed = vals or values(), []
    for name, text in _services("systemd"):
        if write_if_changed(unit_dir() / name, render(text, vals)):
            out(f"+ {unit_dir() / name}")
            changed.append(name)
    from . import bgdaemon               # the harness daemon's unit: written for the owner's cap, not enabled
    if bgdaemon.install_unit(out):
        changed.append(bgdaemon.UNIT)
    run = lambda *a: subprocess.run([systemctl(), "--user", *a], capture_output=True, text=True)  # noqa: E731
    run("daemon-reload")
    if start:
        run("enable", "-q", *CORE_UNITS)
        # restart only what changed or is not running: a repeated setup does not cut a working bridge
        for u in CORE_UNITS:
            if u in changed or run("is-active", "-q", u).returncode != 0:
                run("restart", u)
        for name in changed:
            if name.endswith(".timer"):
                run("enable", "--now", "-q", name)
    else:
        out("! no bots yet — units installed but not started: put a bot token into "
            f"{paths.config_dir() / 'bots'}/<connection>/<role> (or `aimost bot add`), then run `aimost setup` again")
    return changed


def _version_key(v: str) -> Tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def unit_version(p: Path) -> Optional[str]:
    """Version of the ``aimost`` package a unit runs: from its ``PYTHONPATH``. ``None`` — no unit or no such line,
    ``""`` — the directory is gone (an older plugin version removed from the cache)."""
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        return None
    m = re.search(r"^Environment=PYTHONPATH=(.+)$", text, re.M)
    if not m:
        return None
    try:
        init = (Path(m.group(1).strip()) / "aimost" / "__init__.py").read_text(encoding="utf-8")
    except OSError:
        return ""
    v = re.search(r'^__version__\s*=\s*"([^"]+)"', init, re.M)
    return v.group(1) if v else ""


def refresh_after_update(out: Callable[[str], None] = print) -> List[str]:
    """The core units run an older ai-most than this one (a plugin update) or a removed one — rewrite and restart them,
    as ``aimost setup`` would. Never a downgrade: a session still on the old plugin version leaves newer units alone.
    Nothing when the units are not installed (setup was never run) or the service manager is not systemd."""
    from . import __version__
    manager = service_manager()
    if manager == "schtasks":
        from . import winservice
        vs = [winservice.task_version(t) for t in winservice.TASKS]
        if any(v is None for v in vs) or not any(v == "" or _version_key(v) < _version_key(__version__) for v in vs):
            return []
        return winservice.install(start=has_bots(), out=out)
    if manager != "systemd":
        return []
    vs = [unit_version(unit_dir() / u) for u in CORE_UNITS]
    if any(v is None for v in vs):
        return []
    if not any(v == "" or _version_key(v) < _version_key(__version__) for v in vs):
        return []
    return install_systemd(start=has_bots(), out=out)


def install_launchd(out: Callable[[str], None] = print) -> List[str]:
    """Render the launchd agents (macOS). Loading them is left to the user — the command is printed."""
    vals, changed = values(), []
    paths.private_dir(Path(vals["LOG"]))
    for name, text in _services("launchd"):
        p = launchd_dir() / name
        if write_if_changed(p, render(text, vals)):
            out(f"+ {p}")
            changed.append(name)
    if changed:
        out("load them: " + "; ".join(f"launchctl bootstrap gui/$(id -u) {launchd_dir() / n}" for n in changed))
    return changed


def has_bots() -> bool:
    d = paths.config_dir() / "bots"
    return d.is_dir() and any(p.is_file() for p in d.glob("*/*"))


def units_check(out: Callable[[str], None] = print) -> int:
    bad = 0
    for u in CORE_UNITS:
        r = subprocess.run([systemctl(), "--user", "is-active", "-q", u], capture_output=True)
        if r.returncode == 0:
            out(f"  ✓ {u} active")
        else:
            out(f"  ✗ {u} not active ({systemctl()} --user status {u})")
            bad = 1
    return bad


def restart_command() -> str:
    """The command that restarts the link service on this machine — printed for a person, never run here."""
    manager = service_manager()
    if manager == "systemd":
        return f"{systemctl()} --user restart aimost-link.service"
    if manager == "launchd":
        return "launchctl kickstart -k gui/$(id -u)/io.github.lucard17.aimost-link"
    if manager == "schtasks":      # one /Run: the task's policy stops a running instance first
        from . import winservice
        return f"{winservice.schtasks()} /Run /TN {winservice.FOLDER}aimost-link"
    return "stop `aimost link serve` and start it again by hand"


def service_manager(no_services: bool = False) -> Optional[str]:
    """systemd | launchd | schtasks | None (asked not to, or neither is there)."""
    if no_services:
        return None
    forced = os.environ.get("AIMOST_SERVICE_MANAGER")
    if forced:
        return None if forced == "none" else forced
    if sys.platform == "darwin":
        return "launchd"
    if sys.platform.startswith("linux") and shutil.which(systemctl()):
        return "systemd"
    if os.name == "nt":
        from . import winservice
        if shutil.which(winservice.schtasks()):
            return "schtasks"
    return None
