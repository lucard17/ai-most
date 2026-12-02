"""The first-run chain ``aimost setup`` checks and fixes (first-run-bootstrap spec): from a bare machine to a session
that answers its first wake. Each failure line names the command that fixes it; ``fix`` performs only the idempotent
half — rewriting a lagging service unit to the code line the plugin cache points at and adding missing ``wake.list``
lines — and prints the rest for the person to run. Claude Code settings are read, never written: the inbound gate is
named, not set.

Fixture hooks for tests: AIMOST_PLUGIN_INSTALLED (registry json), AIMOST_PLUGIN_CACHE, AIMOST_CLAUDE_SETTINGS,
plus the service ones from ``install`` (AIMOST_UNIT_DIR, AIMOST_SYSTEMCTL) and ``paths`` (AIMOST_WAKE_LIST)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Optional

from . import connections, install, paths

PLUGIN_KEY = "ai-most@ai-most"


def _json(path: Path) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _claude_home() -> Path:
    return Path(os.environ.get("AIMOST_CLAUDE_HOME") or Path(os.path.expanduser("~")) / ".claude")


def plugin_install_path() -> Optional[Path]:
    """Where the installed ai-most plugin lives — the code line the services must match; None when it is not installed."""
    reg = _json(_claude_home() / "plugins" / "installed_plugins.json")
    entries = (reg.get("plugins") or {}).get(PLUGIN_KEY) or []
    path = entries[-1].get("installPath") if entries else None
    return Path(path) if path else None


def _cache_versions() -> List[str]:
    root = Path(os.environ.get("AIMOST_PLUGIN_CACHE") or _claude_home() / "plugins" / "cache") / "ai-most" / "ai-most"
    try:
        return sorted((d.name for d in root.iterdir() if d.is_dir()), key=install._version_key)
    except OSError:
        return []


def machine_roles() -> List[str]:
    """Roles this machine carries a bot token for — the roles a wake must reach."""
    roles = set()
    for c in connections.connections().values():
        roles.update(connections.bots(c))
    return sorted(roles)


def check(out=print) -> int:
    """The first-run chain, one line per gap; every ✗ names its fixing command."""
    bad = 0
    plugin = plugin_install_path()
    if plugin is None:
        if not machine_roles():
            out("  ! no Claude Code plugin here — fine for a services-only machine; without it a session's first "
                "wake has no `/inbox` to run")
            return 0
        out('  ✗ roles wake on this machine but the plugin is not installed — in Claude Code: /plugin marketplace '
            'add lucard17/ai-most, then /plugin install ai-most@ai-most (the plugin ships the wake word `/inbox`)')
        return 1
    settings_path = Path(os.environ.get("AIMOST_CLAUDE_SETTINGS") or _claude_home() / "settings.json")
    settings = _json(settings_path)
    if not (settings.get("enabledPlugins") or {}).get(PLUGIN_KEY):
        out(f'  ✗ plugin installed but not enabled — set "{PLUGIN_KEY}": true '
            f"under enabledPlugins in {settings_path} (or enable it in /plugin)")
        bad = 1
    newest = _cache_versions()
    if newest and plugin.name != newest[-1]:
        out(f"  ✗ plugin runs {plugin.name}, the cache holds {newest[-1]} — /plugin update ai-most@ai-most")
        bad = 1
    if install.service_manager() == "systemd":
        for unit in install.CORE_UNITS:
            v = install.unit_version(install.unit_dir() / unit)
            if v is None:
                out(f"  ✗ {unit} not installed: aimost setup --fix")
                bad = 1
            elif v != plugin.name:
                out(f"  ✗ {unit} runs aimost {v or 'a removed version'}, the plugin cache points at "
                    f"{plugin.name}: aimost setup --fix")
                bad = 1
    for name, c in connections.connections().items():
        admitted = [x.strip() for x in (c.get("SESSIONS") or "").split(",") if x.strip()]
        for role in sorted(connections.bots(c)):
            if role not in admitted:
                out(f"  ✗ {name}: role {role} has a bot but is not in SESSIONS — "
                    f"aimost bot add {role} --admit --via {name}")
                bad = 1
    woken = set()
    try:
        for line in paths.wake_list().read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.strip().startswith("#"):
                woken.add(line.split()[0])
    except OSError:
        pass
    for role in machine_roles():
        if role not in woken:
            out(f"  ✗ role {role} is not in {paths.wake_list()} — aimost setup --fix (or add the line `{role}`)")
            bad = 1
    if settings.get("crossSessionInbound") != "accept":
        out(f'  ✗ wakes reach a session as inter-session messages and Claude Code may hold them for review — '
            f'set "crossSessionInbound": "accept" in {settings_path} (setup never writes your Claude Code settings)')
        bad = 1
    return bad


def fix(out=print) -> int:
    """The idempotent half: units to the cache code line, missing wake.list lines. Prints the manual residue."""
    plugin = plugin_install_path()
    if install.service_manager() == "systemd" and plugin is not None:
        vals = install.values()
        vals["PYTHONPATH"] = str(plugin / "src")
        changed = install.install_systemd(start=install.has_bots(), out=out, vals=vals)
        for u in changed:
            out(f"  ✓ {u} rewritten to the plugin code line")
    want = set(machine_roles())
    listed = set()
    try:
        for line in paths.wake_list().read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.strip().startswith("#"):
                listed.add(line.split()[0])
    except OSError:
        pass
    missing = sorted(want - listed)
    if missing:
        paths.wake_list().parent.mkdir(parents=True, exist_ok=True)
        with paths.wake_list().open("a", encoding="utf-8") as fh:
            for role in missing:
                fh.write(role + "\n")
        out(f"  ✓ {paths.wake_list()}: added {', '.join(missing)}")
    out("  ! by hand (setup does not): the connection file and its bot tokens "
        f"({paths.config_dir() / 'connections'}/<name>.env, {paths.config_dir() / 'bots'}/<name>/<role> — "
        "`aimost bot add <role>` orders a bot, `/bot-token <bot>` gives its key), "
        "admitting a fresh role (`aimost bot add <role> --admit --via <name>`), the slash commands on the server "
        "(`aimost commands register --team <team>`), and `crossSessionInbound` in the Claude Code settings")
    return 0
