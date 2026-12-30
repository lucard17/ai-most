"""The first-run chain ``aimost setup`` checks and fixes (first-run-bootstrap spec): from a bare machine to a session
that answers its first wake. Each failure line names the command that fixes it; ``fix`` performs only the idempotent
half — rewriting a lagging service unit to the code line the plugin cache points at, pointing the Codex hooks' shim at
that code (``codex_setup.refresh_code_root``) and adding missing wake-registry entries (through the registry writer) —
and prints the rest for the person to run. Claude Code settings are read, never written: the inbound gate is
named, not set.

Fixture hooks for tests: AIMOST_PLUGIN_INSTALLED (registry json), AIMOST_PLUGIN_CACHE, AIMOST_CLAUDE_SETTINGS,
plus the service ones from ``install`` (AIMOST_UNIT_DIR, AIMOST_SYSTEMCTL) and ``paths`` (AIMOST_WAKE_LIST)."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import List, Optional

from . import connections, install, paths, wake_registry

PLUGIN_KEY = "ai-most@ai-most"
# the first release whose dispatcher reads a TOML registry (the one that ships `aimost wake`); fixed here, not derived
# from the running version: a unit below it parses a migrated registry into garbage roles
TOML_REGISTRY_FIRST_RELEASE = "0.1.25"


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


def _admin_leftovers(c) -> List[str]:
    """Token files of the retired admin relay bot: ``admin``, and the bot an ``ADMIN_BOT`` line names. Admin requests come
    from the asking role's own bot now (admin spec); these are read by nothing and named by ``--check`` as unused."""
    names = {"admin", (c.get("ADMIN_BOT") or "").strip()} - {""}
    return sorted(r for r in connections.bots(c) if r in names)


def _role_bots(c) -> List[str]:
    """The bots of a connection that are roles: every bot but a leftover of the retired admin relay (``--check`` names
    that one as unused instead of asking to admit or wake it)."""
    gone = set(_admin_leftovers(c))
    return sorted(r for r in connections.bots(c) if r not in gone)


def _leftover_lines(out) -> None:
    """``!`` lines for what the admin relay left: its token file and the ``ADMIN_BOT`` line, each with its removal."""
    for name, c in connections.connections().items():
        for role in _admin_leftovers(c):
            out(f"  ! {name}: {paths.config_dir() / 'bots' / name / role} is the token of the retired admin relay bot — "
                f"unused: admin requests go through the asking role's own bot; remove it: "
                f"aimost bot rm {role} --forget --via {name}")
        if (c.get("ADMIN_BOT") or "").strip():
            env = paths.config_dir() / "connections" / f"{name}.env"
            out(f"  ! {name}: ADMIN_BOT={c['ADMIN_BOT'].strip()} in {env} is unused — admin requests go through the "
                f"asking role's own bot; remove the line: aimost connection unset {name} ADMIN_BOT")


def machine_roles() -> List[str]:
    """Roles this machine carries a bot token for — the roles a wake must reach."""
    roles = set()
    for c in connections.connections().values():
        roles.update(_role_bots(c))
    return sorted(roles)


def _toml_reader_line(out) -> int:
    """The registry is TOML: can the running dispatcher read that? Compared by ``install.unit_version`` of the dispatch
    unit against the fixed floor; where the version is unknown (no unit, launchd, a hand-run dispatcher) say so."""
    where = paths.wake_list()
    manager = install.service_manager()
    if manager == "schtasks":
        from . import winservice
        v = winservice.task_version("aimost-dispatch")
    else:
        v = install.unit_version(install.unit_dir() / "aimost-dispatch.service") if manager == "systemd" else None
    if v is None:
        out(f"  ! {where} is written as TOML; cannot tell whether the running dispatcher reads it (its version is "
            f"unknown: no unit file, launchd or a hand-run dispatcher) - it must be {TOML_REGISTRY_FIRST_RELEASE} or newer")
        return 0
    if v == "" or install._version_key(v) < install._version_key(TOML_REGISTRY_FIRST_RELEASE):
        out(f"  ✗ {where} is written as TOML, but the running dispatcher ({'a removed version' if v == '' else v}) "
            f"cannot read it - below {TOML_REGISTRY_FIRST_RELEASE}: aimost setup --fix")
        return 1
    return 0


def check(out=print) -> int:
    """The first-run chain, one line per gap; every ✗ names its fixing command. Then the guards' harness facts, what
    the retired admin relay left behind, and the bridge's Codex and mcode hooks where those are on this machine."""
    from . import codex_setup, mcode_setup, opencode_setup
    bad = _chain(out) | _guard_facts(out)
    _leftover_lines(out)
    return bad | codex_setup.check(out) | mcode_setup.check(out) | opencode_setup.check(out)


# What the guards read from an adapter, and what each missing one leaves open: (name, is a gap that leaves the harness
# unguarded, plain words). A hook reads them from the bundled module of the harness, so a bundled name is checked there.
GUARD_FACTS = (
    ("WRITE_TOOLS", True, "the peer guard is not enforced for {h} sessions: its adapter names no WRITE_TOOLS, so a peer's "
                          "chat post can make such a session write files and run commands"),
    ("role_of", True, "no guard applies to {h} sessions: its adapter names no role_of, so no session of it is found to be "
                      "a role"),
    ("READ_TOOLS", False, "{h}: its adapter names no READ_TOOLS, so in a peer turn every tool but the writing ones is "
                          "refused until the owner lists it in {peer_tools}"),
    ("turn_origin", False, "{h}: its adapter names no turn_origin, so the guards decide on the marks alone, and a mark "
                           "set by a peer's post survives the owner's typing"),
    ("refuse", False, "{h}: its adapter names no refuse, so a refusal has the Claude Code form, which a harness that does "
                      "not read it ignores"),
)


def _adapters_checked() -> List[str]:
    """The bundled adapters and every adapter the wake registry names (an entry that names none reads as the default)."""
    from . import adapters, dispatch
    names = list(adapters.BUNDLED)
    default = dispatch._default_adapter(False)
    reg = wake_registry.load(paths.wake_list(), {"adapter": default})
    for e in list(reg.entries.values()) + list(reg.unknown_field_entries.values()):
        a = str(e.get("adapter") or default)
        if a not in names:
            names.append(a)
    return names


def _guard_facts(out) -> int:
    """One line per fact an adapter does not name and per fact-file that cannot be read; non-zero for a harness left
    unguarded (no ``WRITE_TOOLS`` or no ``role_of``). A bundled name is read from the bundled module, as a hook reads it."""
    import importlib
    from . import adapters, hooks
    bad = 0
    peer_tools_file = paths.config_dir() / "peer-tools"
    for h in _adapters_checked():
        non_bundled = h not in adapters.BUNDLED
        if non_bundled:
            mod = None   # hooks read the guards' facts from bundled modules only: a third-party adapter's are never read
        else:
            try:
                mod = importlib.import_module(f"{adapters.__name__}.{h}")
            except (Exception, SystemExit):
                continue   # an adapter that does not load is the wake-failure alerts' business
        for fact, unguarded, words in GUARD_FACTS:
            if mod is None or getattr(mod, fact, None) is None:
                line = ("  ✗ " if unguarded else "  ! ") + words.format(h=h, peer_tools=peer_tools_file)
                if non_bundled:
                    line += f" (hooks read the guards' facts from bundled adapters only; {h} is not bundled; docs/adapters.md)"
                else:
                    line += f" (name {fact} in the adapter; docs/adapters.md)"
                out(line)
                bad |= unguarded
    if not hooks.peer_tools()[1]:
        out(f"  ✗ {peer_tools_file} cannot be read, so the tools the owner listed there are not trusted and a peer turn "
            "keeps only the adapters' lists — make it a readable file with one tool name per line, or remove it")
        bad = 1
    peer_state_file = paths.config_dir() / "peer-state"
    if not hooks.peer_state_templates()[1]:
        out(f"  ✗ {peer_state_file} cannot be read, so no state command (self-compact, a step mark, a reminder) passes "
            "in a peer turn — make it a readable file with one command template per line, or remove it")
        bad = 1
    from . import cli_api
    if not cli_api.allowed_plugins()[1]:
        out(f"  ✗ {cli_api.allow_file()} cannot be read, so `aimost api` calls no plugin — make it a readable file with "
            "one plugin id per line, or remove it")
        bad = 1
    from . import gateway
    _rules, problems, ok = gateway.read()
    if not ok:
        out(f"  ✗ {gateway.read_file()} cannot be read, so no gateway read rule applies — make it a readable file with "
            "one <role> <plugin> <path> rule per line, or remove it")
        bad = 1
    for problem in problems:
        out(f"  ✗ {gateway.read_file()}: {problem} — the line allows nothing; fix or remove it")
        bad = 1
    for name, c in connections.connections().items():
        gw = (c.get("API_GATEWAY") or "").strip()
        if gw and not (c.get("API_GATEWAY_KEY") or "").strip():
            out(f"  ✗ {name}: API_GATEWAY is set but API_GATEWAY_KEY is not — the gateway is not set up; "
                f"aimost connection set {name} API_GATEWAY_KEY --from <file>")
            bad = 1
        if gw and not connections.bot(c, gw):
            out(f"  ✗ {name}: API_GATEWAY {gw} has no bot token ({paths.config_dir() / 'bots' / name / gw})")
            bad = 1
    return bad


def _claude_roles() -> List[str]:
    """The roles this machine would wake through the bundled ``claude`` adapter: its machine roles and the wake-registry
    entries whose adapter resolves to ``claude`` (an entry that names none follows the installation's default adapter)."""
    from . import dispatch
    default = dispatch._default_adapter(False)
    reg = wake_registry.load(paths.wake_list(), {"adapter": default})
    roles = set(machine_roles())
    if reg.error:
        return sorted(roles) if default == "claude" else []
    roles.update(reg.entries)
    roles.update(reg.unknown_field_entries)
    out = []
    for role in sorted(roles):
        e = reg.entries.get(role) or reg.unknown_field_entries.get(role) or {}
        if str(e.get("adapter") or default) == "claude":
            out.append(role)
    return out


def _chain(out) -> int:
    bad = 0
    plugin = plugin_install_path()
    claude_roles = _claude_roles()
    settings_path = Path(os.environ.get("AIMOST_CLAUDE_SETTINGS") or _claude_home() / "settings.json")
    settings = _json(settings_path)
    if not claude_roles:
        if plugin is None and not machine_roles():
            out("  ! no Claude Code plugin here — fine for a services-only machine; without it a session's first "
                "wake has no `/ai-most:inbox` to run")
            return 0
    elif plugin is None:
        out('  ✗ roles wake on this machine but the plugin is not installed — in Claude Code: /plugin marketplace '
            'add lucard17/ai-most, then /plugin install ai-most@ai-most (the plugin ships the wake words `/inbox` and `/ai-most:inbox`)')
        return 1
    else:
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
        for role in _role_bots(c):
            if role not in admitted:
                out(f"  ✗ {name}: role {role} has a bot but is not in SESSIONS — "
                    f"aimost bot add {role} --admit --via {name}")
                bad = 1
    reg = wake_registry.load(paths.wake_list())
    woken = set(reg.entries) | set(reg.unknown_field_entries)
    if reg.error:
        woken |= set(wake_registry.recover_names(paths.wake_list()))
        out(f"  ✗ the wake registry does not load, so nobody is woken from it: {reg.error}")
        bad = 1
    if reg.shape == "toml":
        bad |= _toml_reader_line(out)
    for role in machine_roles():
        if role not in woken:
            alt = f"aimost wake add {role}"
            if reg.shape == "legacy":
                alt += f", or add the line `{role}`"
            out(f"  ✗ role {role} is not in {paths.wake_list()} — aimost setup --fix ({alt})")
            bad = 1
    if claude_roles and settings.get("crossSessionInbound") != "accept":
        out(f'  ✗ wakes reach a session as inter-session messages and Claude Code may hold them for review — '
            f'set "crossSessionInbound": "accept" in {settings_path} (setup never writes your Claude Code settings)')
        bad = 1
    bad |= _ambiguous_roles(out)
    return bad


def _ambiguous_roles(out) -> int:
    """A role that two live sessions carry is woken by none (the dispatcher cannot tell which a message would reach): a
    failure naming the sessions. Read from the default adapter's ``sessions()``; one that has none, or does not answer,
    says nothing."""
    from . import dispatch
    rows = dispatch._session_list() or []
    bad = 0
    for role in machine_roles():
        mine = [r for r in rows if r.get("name") == role]
        if len(mine) > 1:
            names = ", ".join(f"{r.get('session_id') or 'no id'} ({'background' if r.get('background') else 'terminal'}"
                              f"{', ' + str(r['cwd']) if r.get('cwd') else ''})" for r in mine)
            out(f"  ✗ role {role} has {len(mine)} live sessions: {names} — nothing is woken for it until one is "
                f"stopped; keep the one active last")
            bad = 1
    return bad


def _migration_refusal() -> Optional[str]:
    from . import cli_wake
    return cli_wake.lag_refusal()


def fix(out=print) -> int:
    """The idempotent half: units to the cache code line, missing wake.list lines. Prints the manual residue."""
    plugin = plugin_install_path()
    if plugin is not None:   # the Codex, mcode and opencode hooks run the plugin's code through their shims: point them there
        from . import codex_setup, mcode_setup, opencode_setup
        codex_setup.refresh_code_root(plugin, out)
        mcode_setup.refresh_code_root(plugin, out)
        opencode_setup.refresh_code_root(plugin, out)
    if install.service_manager() == "systemd" and plugin is not None:
        vals = install.values()
        vals["PYTHONPATH"] = str(plugin / "src")
        changed = install.install_systemd(start=install.has_bots(), out=out, vals=vals)
        for u in changed:
            out(f"  ✓ {u} rewritten to the plugin code line")
    elif install.service_manager() == "schtasks" and plugin is not None:
        from . import winservice
        vals = install.values()
        vals["PYTHONPATH"] = str(plugin / "src")
        for t in winservice.install(start=install.has_bots(), out=out, vals=vals):
            out(f"  ✓ task {t} rewritten to the plugin code line")
    want = set(machine_roles())
    reg = wake_registry.load(paths.wake_list())
    listed = set(reg.entries) | set(reg.unknown_field_entries)
    if reg.error:
        listed |= set(wake_registry.recover_names(paths.wake_list()))
    missing = sorted(want - listed)
    if missing and reg.error:
        out(f"  ✗ {paths.wake_list()} does not load ({reg.error}); nothing written - fix it, then run `aimost setup --fix` "
            f"again (or `aimost wake add {missing[0]}`)")
    elif missing and reg.shape == "legacy" and _migration_refusal():
        out(f"  ✗ {paths.wake_list()}: nothing written - {_migration_refusal()}")
    elif missing:
        def add(entries):
            for role in missing:
                entries.setdefault(role, {"name": role, "relaunch": "on"})   # listed = resumable, as a line always meant
        try:
            wake_registry.update(paths.wake_list(), add)
            out(f"  ✓ {paths.wake_list()}: added {', '.join(missing)}")
        except wake_registry.Refuse as e:
            out(f"  ✗ {paths.wake_list()}: nothing written - {e}")
    out("  ! by hand (setup does not): the connection file and its bot tokens "
        f"({paths.config_dir() / 'connections'}/<name>.env, {paths.config_dir() / 'bots'}/<name>/<role> — "
        "`aimost bot add <role>` orders a bot, `/bot-token <bot>` gives its key), "
        "admitting a fresh role (`aimost bot add <role> --admit --via <name>`), the slash commands on the server "
        "(`aimost commands register --team <team>`), and `crossSessionInbound` in the Claude Code settings")
    return 0
