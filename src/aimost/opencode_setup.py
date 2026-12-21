"""``aimost setup --opencode``: the bridge's plugin for OpenCode V2, its hook entry and its skills (delivery spec:
"Setup writes the ``opencode`` plugin and skills next to the owner's own").

  aimost setup --opencode            write the hook shim ``<config>/opencode/aimost-hook`` (with ``code-root``), the
                                     plugin file ``<config>/opencode/plugin/index.js`` and add the plugin directory to
                                     ``"plugins"`` of OpenCode's config (``~/.config/opencode/opencode.json(c)``, or
                                     ``$XDG_CONFIG_HOME``/``$AIMOST_OPENCODE_HOME``); copy the bridge's skills (inbox,
                                     remind, session-mode) into ``<opencode home>/skills``
  aimost setup --opencode --remove   remove only the bridge's plugin entry, plugin file, shim and the skill files
                                     that match the shipped ones

OpenCode reads a local plugin only when its path is in the config's ``plugins`` array, and it applies the change on a
reload (``opencode2 reload``). A config that is not valid JSON (comments — JSONC) is never rewritten: the command
refuses and prints the entry to add by hand. Every write is preceded by a ``<file>.aimost-<UTC time>.bak`` copy and
done by atomic replace. ``check`` is the opencode part of ``aimost setup --check``.
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import time
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

from . import codex_setup, paths

SHIM = """#!/bin/sh
# ai-most's hook entry for OpenCode, written by `aimost setup --opencode`; its content never changes. It runs the code
# named in code-root next to it and stays silent where that code is gone.
root=$(cat "$(dirname "$0")/code-root" 2>/dev/null) || exit 0
[ -x "$root/bin/aimost-hook" ] || exit 0
exec "$root/bin/aimost-hook" "$@"
"""

Out = Callable[[str], None]
PLUGIN_TEMPLATE = "opencode-plugin/index.js"
PLUGIN_PLACEHOLDERS = ("__AIMOST_HOOK__", "__AIMOST_CONFIG_DIR__", "__AIMOST_STATE_DIR__")


def opencode_home() -> Path:
    """OpenCode's configuration directory: ``$AIMOST_OPENCODE_HOME``, else ``$XDG_CONFIG_HOME/opencode``, else
    ``~/.config/opencode`` (the place the V2 service reads ``opencode.json(c)``, ``skills/`` and plugins from)."""
    e = os.environ.get("AIMOST_OPENCODE_HOME")
    if e:
        return Path(e)
    base = os.environ.get("XDG_CONFIG_HOME") or str(Path(os.path.expanduser("~")) / ".config")
    return Path(base) / "opencode"


def config_file() -> Path:
    """The config file the bridge edits: ``opencode.json`` when present, else ``opencode.jsonc`` when present, else a
    new ``opencode.json``."""
    home = opencode_home()
    if (home / "opencode.json").exists() or not (home / "opencode.jsonc").exists():
        return home / "opencode.json"
    return home / "opencode.jsonc"


def plugin_dir() -> Path:
    return paths.config_dir() / "opencode" / "plugin"


def plugin_file() -> Path:
    return plugin_dir() / "index.js"


def shim_path() -> Path:
    return paths.config_dir() / "opencode" / "aimost-hook"


def code_root_file() -> Path:
    return shim_path().parent / "code-root"


def code_root() -> Path:
    """The root of the code this process runs, whose ``bin/aimost-hook`` the shim runs and whose template the plugin is
    rendered from (a checkout's root, or the installed package directory of a wheel)."""
    return codex_setup.code_root()


# ── the shim and the code root ────────────────────────────────────────────────────────────────────────────────────────────
def _write_root(root: Path) -> None:
    f = code_root_file()
    want = str(root) + "\n"
    try:
        if f.read_text(encoding="utf-8") == want:
            return
    except (OSError, UnicodeDecodeError):
        pass
    tmp = f.with_name(f"code-root.{os.getpid()}.tmp")
    tmp.write_text(want, encoding="utf-8")
    paths.replace(tmp, f)


def write_shim(root: Path) -> None:
    paths.private_dir(shim_path().parent)
    s = shim_path()
    if not s.exists() or s.read_text(encoding="utf-8") != SHIM:
        s.write_text(SHIM, encoding="utf-8")
    if s.stat().st_mode & 0o777 != 0o755:
        s.chmod(0o755)
    _write_root(root)


def refresh_code_root(root: Path, out: Out = lambda s: None) -> bool:
    """Point the shim at ``root`` (a plugin update, ``aimost setup --fix``) and re-render the plugin from that code's
    template — never the shim itself, never where the plugin was not set up, and the code root never back to an older
    version than the one it names. True when something was rewritten."""
    f = code_root_file()
    if not shim_path().exists() or not f.exists() or not codex_setup._has_entry(root):
        return False
    try:
        cur = Path(f.read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError):
        return False
    changed = False
    if cur != root:
        from .install import _version_key
        old, new = codex_setup._version(cur), codex_setup._version(root)
        if old and new and _version_key(new) < _version_key(old) and codex_setup._has_entry(cur):
            return False
        _write_root(root)
        out(f"  ✓ {f} → {root} (the opencode plugin entry is unchanged)")
        changed = True
    if plugin_file().exists() and write_plugin(root):
        out(f"  ✓ {plugin_file()} re-rendered from {root}")
        changed = True
    return changed


# ── the plugin file ───────────────────────────────────────────────────────────────────────────────────────────────────────
def render_plugin(root: Path) -> Optional[str]:
    """The plugin template of the code root with the shim and the bridge's directories filled in; None when the template
    is missing or cannot be read."""
    try:
        text = (root / PLUGIN_TEMPLATE).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    subs = {
        "__AIMOST_HOOK__": str(shim_path()),
        "__AIMOST_CONFIG_DIR__": str(paths.config_dir()),
        "__AIMOST_STATE_DIR__": str(paths.state_dir()),
    }
    for k, v in subs.items():
        text = text.replace(f'"{k}"', json.dumps(v))
    return text


def _read_small(path: Path) -> Optional[str]:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def plugin_state(root: Path) -> str:
    """``current`` | ``stale`` | ``missing`` | ``no-source`` of the installed plugin file against the code root's
    template."""
    want = render_plugin(root)
    if want is None:
        return "no-source"
    have = _read_small(plugin_file())
    if have is None:
        return "stale" if plugin_file().exists() else "missing"
    return "current" if have == want else "stale"


def write_plugin(root: Path, out: Optional[Out] = None) -> bool:
    """Render and write the plugin file when its text differs; True when it was written."""
    want = render_plugin(root)
    if want is None:
        if out:
            out(f"✗ {root / PLUGIN_TEMPLATE} is missing or unreadable — the opencode plugin was not written")
        return False
    if _read_small(plugin_file()) == want:
        return False
    dst = plugin_file()
    tmp = dst.with_name(dst.name + f".aimost-{os.getpid()}.tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(want, encoding="utf-8")
    paths.replace(tmp, dst)
    if out:
        out(f"+ {dst}: the bridge's opencode plugin")
    return True


# ── the skills ────────────────────────────────────────────────────────────────────────────────────────────────────────────
# OpenCode reads a skill from ``<config>/opencode/skills/<name>/SKILL.md`` (and from ``~/.claude/skills``); the inbox and
# session-mode texts name the role as an opencode session finds it (``AIMOST_ROLE`` set in its shell by the plugin).
SKILL_FILES = {"inbox": "opencode-skills/inbox/SKILL.md", "remind": "skills/remind/SKILL.md",
               "session-mode": "opencode-skills/session-mode/SKILL.md"}


def skills_dir() -> Path:
    return opencode_home() / "skills"


def skill_file(name: str) -> Path:
    return skills_dir() / name / "SKILL.md"


def _read_skill(path: Path) -> Optional[str]:
    return _read_small(path)


def skills_state(root: Path) -> Dict[str, str]:
    out: Dict[str, str] = {}
    for name, rel in SKILL_FILES.items():
        want = _read_skill(root / rel)
        if want is None:
            out[name] = "no-source"
            continue
        have = _read_skill(skill_file(name))
        if have is None:
            out[name] = "stale" if skill_file(name).exists() else "missing"
            continue
        out[name] = "current" if have == want else "stale"
    return out


def install_skills(root: Path, out: Out = print) -> int:
    written = 0
    for name, rel in SKILL_FILES.items():
        want = _read_skill(root / rel)
        if want is None:
            out(f"✗ {root / rel} is missing or unreadable — the skill {name} was not installed")
            continue
        dst = skill_file(name)
        if _read_skill(dst) == want:
            continue
        tmp = dst.with_name(dst.name + f".aimost-{os.getpid()}.tmp")
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(want, encoding="utf-8")
            paths.replace(tmp, dst)
        except OSError as e:
            try:
                tmp.unlink()
            except OSError:
                pass
            out(f"✗ {dst}: {e.strerror or e} — the skill {name} was not installed")
            continue
        out(f"+ {dst}: the skill {name}")
        written += 1
    return written


# ── the OpenCode config's "plugins" array ─────────────────────────────────────────────────────────────────────────────────
def entry() -> str:
    """The plugin directory as it stands in the config's ``plugins`` array (an absolute path, as OpenCode wants it)."""
    return str(plugin_dir().resolve())


def _plugins_line() -> str:
    return '"plugins": ' + json.dumps([entry()])


def read() -> Tuple[dict, Path]:
    """(the config as a document, its file). ValueError when the file is not plain JSON (comments — JSONC — or another
    shape): the bridge never rewrites such a file."""
    f = config_file()
    if not f.exists():
        return {}, f
    try:
        text = f.read_text(encoding="utf-8")
    except OSError as e:
        raise ValueError(f"{f} cannot be read ({e})")
    try:
        doc = json.loads(text) if text.strip() else {}
    except ValueError as e:
        raise ValueError(f"{f} is not plain JSON ({e}) — likely JSONC with comments; the bridge never rewrites it. Add "
                         f"the plugin to its \"plugins\" array by hand: {_plugins_line()}")
    if not isinstance(doc, dict):
        raise ValueError(f"{f} is not a JSON object; the bridge never rewrites it")
    plugins = doc.get("plugins")
    if plugins is not None and not isinstance(plugins, list):
        raise ValueError(f"{f} has a `plugins` value that is not a list; fix it by hand — the bridge never rewrites it")
    return doc, f


def merged(doc: dict) -> dict:
    """``doc`` with the bridge's plugin directory in ``plugins``; every other key and entry is kept as it is."""
    new = dict(doc)
    plugins = list(doc.get("plugins") or [])
    if entry() not in plugins:
        plugins.append(entry())
    new["plugins"] = plugins
    return new


def removed(doc: dict) -> dict:
    """``doc`` without the bridge's plugin directory; the ``plugins`` key goes when nothing is left in it."""
    new = dict(doc)
    if "plugins" in doc:
        plugins = [p for p in (doc.get("plugins") or []) if p != entry()]
        if plugins:
            new["plugins"] = plugins
        else:
            new.pop("plugins", None)
    return new


def _backup(f: Path) -> Optional[Path]:
    if not f.exists():
        return None
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    b = f.with_name(f"{f.name}.aimost-{stamp}.bak")
    n = 1
    while b.exists():
        n += 1
        b = f.with_name(f"{f.name}.aimost-{stamp}-{n}.bak")
    shutil.copy2(f, b)
    return b


def _write(f: Path, doc: dict) -> Optional[Path]:
    f.parent.mkdir(parents=True, exist_ok=True)
    try:
        mode = f.stat().st_mode & 0o777
    except OSError:
        mode = 0o600
    bak = _backup(f)
    tmp = f.with_name(f"{f.name}.aimost-{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(tmp, mode)
    paths.replace(tmp, f)
    return bak


def config_state(doc: dict) -> str:
    """``current`` — the bridge's plugin directory is in ``plugins``; else ``missing``."""
    return "current" if entry() in (doc.get("plugins") or []) else "missing"


# ── the commands ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def install(out: Out = print, root: Optional[Path] = None) -> int:
    root = root or code_root()
    if not codex_setup._has_entry(root):
        out(f"✗ {root} has no bin/aimost-hook for the hooks to run")
        return 1
    try:
        doc, f = read()
    except ValueError as e:
        out(f"✗ {e}")
        return 1
    if render_plugin(root) is None:
        out(f"✗ {root / PLUGIN_TEMPLATE} is missing or unreadable — the opencode plugin was not written")
        return 1
    write_shim(root)
    new = merged(doc)
    if new == doc and f.exists():
        out(f"✓ {f}: the bridge's plugin entry is current — nothing written")
    else:
        bak = _write(f, new)
        out(f"+ {f}: the bridge's plugin in \"plugins\"" + (f" (the old file kept as {bak.name})" if bak else ""))
    write_plugin(root, out)
    out("  OpenCode applies the config on reload: run `opencode2 reload` (or restart its service)")
    written = install_skills(root, out)
    st = skills_state(root)
    if not written and all(v == "current" for v in st.values()):
        out(f"✓ {skills_dir()}: the bridge's skills are current")
    if any(v != "current" for v in st.values()):
        return 1
    return 0


def _installed_root() -> Path:
    """The code the plugin and the skills were installed from: the shim's ``code-root`` while it names a code root with
    ``bin/aimost-hook``, else this code."""
    try:
        root = Path(code_root_file().read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError):
        return code_root()
    return root if codex_setup._has_entry(root) else code_root()


def remove(out: Out = print) -> int:
    try:
        doc, f = read()
    except ValueError as e:
        out(f"✗ {e}")
        return 1
    bad = 0
    new = removed(doc)
    if new == doc:
        out(f"✓ {f}: no bridge plugin entry")
    else:
        bak = _write(f, new)
        out(f"- {f}: the bridge's plugin entry removed" + (f" (the old file kept as {bak.name})" if bak else ""))
    root = _installed_root()
    for p in (plugin_file(), shim_path(), code_root_file()):
        try:
            p.unlink()
        except OSError:
            pass
    try:
        plugin_dir().rmdir()
    except OSError:
        pass
    for name, rel in SKILL_FILES.items():
        dst = skill_file(name)
        if not dst.exists():
            continue
        want = _read_skill(root / rel)
        if want is None:
            out(f"  ! {dst}: the skill {name} is left as it is — {root / rel} is missing or unreadable")
            bad = 1
            continue
        if _read_skill(dst) == want:
            try:
                dst.unlink()
                try:
                    dst.parent.rmdir()
                except OSError:
                    pass
            except OSError as e:
                out(f"  ! {dst}: {e.strerror or e} — the skill {name} is left as it is")
                bad = 1
                continue
            out(f"- {dst}: the skill {name} removed")
        else:
            out(f"  ! {dst}: the skill {name} differs from the shipped one — left as it is")
            bad = 1
    out("  OpenCode drops the plugin on reload: run `opencode2 reload`")
    return 1 if bad else 0


# ── `aimost setup --check` ───────────────────────────────────────────────────────────────────────────────────────────────
def opencode_present() -> bool:
    from .adapters import opencode
    return bool(shutil.which(opencode.opencode_bin())) or opencode_home().is_dir()


def _opencode_entries() -> Dict[str, dict]:
    """role → normalized wake-registry entry for each entry that runs on opencode, with the installation's adapter and
    relaunch defaults resolved as the dispatcher reads them."""
    from . import dispatch, wake_registry
    from .adapters import opencode
    defaults = {"adapter": dispatch._default_adapter(False), "relaunch": dispatch._default_relaunch(False)}
    r = wake_registry.load(paths.wake_list(), defaults)
    return {role: dict(e) for role, e in r.entries.items() if e.get("adapter") == opencode.NAME}


def _wake_add_command(role: str, entry: dict) -> str:
    parts = ["aimost", "wake", "add", shlex.quote(role), "--adapter", shlex.quote(str(entry.get("adapter") or "opencode"))]
    if entry.get("model"):
        parts += ["--model", shlex.quote(str(entry["model"]))]
    for a in entry.get("args") or []:
        parts += ["--args", shlex.quote(str(a))]
    for c in entry.get("cmd") or []:
        parts += ["--cmd", shlex.quote(str(c))]
    if not entry.get("cmd"):
        parts += ["--relaunch", "on"]
    return " ".join(parts)


def _shim_problem() -> Optional[str]:
    s = shim_path()
    if not s.exists():
        return f"the shim {s} is missing"
    if not os.access(s, os.X_OK):
        return f"the shim {s} is not executable"
    try:
        text = code_root_file().read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        text = ""
    if not text or not Path(text).is_absolute() or not codex_setup._has_entry(Path(text)):
        return f"the shim {s} runs no code ({text or 'no code-root'})"
    return None


def _login_line(root: Path) -> str:
    sh = codex_setup.login_shell()
    name = os.path.basename(sh.rstrip("/\\")) or sh
    return (f"`aimost` does not resolve in a login shell (`{name} -lc 'command -v aimost'` prints nothing), and the "
            "bridge's opencode skills call it through that shell, so `aimost post` fails — link it into a directory of "
            f"the login PATH: {codex_setup._link_hint(root)}")


def check(out: Out = print) -> int:
    """The opencode lines of ``aimost setup --check`` — only where OpenCode is on this machine. Non-zero for a config
    without the bridge's plugin entry, a plugin file or starter missing or stale, a shim that is missing, not executable
    or names no code, skills that are stale, or ``aimost`` out of a login shell's reach; a role entry without ``--cwd``
    or ``--relaunch on`` is a warning."""
    if not opencode_present():
        return 0
    from .adapters import opencode
    f, bad = config_file(), 0
    try:
        doc, f = read()
    except ValueError as e:
        out(f"  ✗ opencode: {e}")
        return 1
    entries = _opencode_entries()
    roles = {role: [str(a) for a in (e.get("args") or [])] for role, e in entries.items()}
    st = config_state(doc)
    if st == "missing" and not roles and (os.environ.get("AIMOST_DEFAULT_ADAPTER") or "").strip() != "opencode":
        out("  ✓ opencode: installed, but no role of the wake list runs on it — its plugin is not needed yet "
            "(aimost setup --opencode before the first opencode role)")
        return 0
    if st == "current":
        out(f"  ✓ opencode: the bridge's plugin entry in {f} is current")
    else:
        out(f"  ✗ opencode: no bridge plugin entry in {f}, so an opencode session never sees its inbox and no guard "
            "holds it — aimost setup --opencode")
        bad = 1
    try:
        text = code_root_file().read_text(encoding="utf-8").strip()
        root = Path(text) if text and Path(text).is_absolute() else None
    except (OSError, UnicodeDecodeError):
        root = None
    if root is not None and codex_setup._has_entry(root):
        pst = plugin_state(root)
        if pst == "current":
            out(f"  ✓ opencode: the bridge's plugin in {plugin_file()} is current")
        elif pst == "missing":
            out(f"  ✗ opencode: the bridge's plugin file {plugin_file()} is missing — aimost setup --opencode")
            bad = 1
        elif pst == "no-source":
            out(f"  ✗ opencode: {root / PLUGIN_TEMPLATE} is missing — the plugin cannot be rendered from this code")
            bad = 1
        else:
            out(f"  ✗ opencode: the bridge's plugin {plugin_file()} is stale against this code — aimost setup --opencode")
            bad = 1
        sk = skills_state(root)
        if any(v != "current" for v in sk.values()):
            what = ", ".join(f"{n} {v}" for n, v in sk.items() if v != "current")
            out(f"  ✗ opencode: the bridge's skills in {skills_dir()} are not current ({what}) — aimost setup --opencode")
            bad = 1
        else:
            out(f"  ✓ opencode: the bridge's skills in {skills_dir()} are current")
    if st != "missing":
        problem = _shim_problem()
        if problem:
            out(f"  ✗ opencode: {problem} — aimost setup --opencode")
            bad = 1
    if not codex_setup.login_shell_finds_aimost():
        out(f"  ✗ opencode: {_login_line(code_root())}")
        bad = 1
    for role, args in roles.items():
        e = entries.get(role) or {}
        d = opencode.pinned_dir(args)
        if not e.get("cmd") and str(e.get("relaunch") or "warn") != "on":
            out(f"  ! opencode: the entry of {role} lacks --relaunch on, so a closed role is not resumed — "
                f"`{_wake_add_command(role, e)}`")
        if not d:
            out(f"  ! opencode: the entry of {role} has no --cwd, so the adapter cannot resume it")
    return bad
