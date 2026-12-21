"""``aimost setup --mcode``: the bridge's hooks in MiniMax Code's user hooks file (``~/.minimax/hooks.json``) (delivery
spec: "Setup writes the ``mcode`` hooks next to the owner's own").

The hooks file of mcode is read only with the top-level ``"enabled": true``; a handler's ``timeout`` is at most 10 s;
tool names are lower case (``bash``, ``write``, ``edit``, ``run_code``). The bridge's own groups are appended after the
owner's, a backup is kept before every write, and a file that is not valid JSON is never rewritten.
The shim is mcode's own (``<config>/mcode/aimost-hook`` with its ``code-root``): the Codex one is rewritten by the
plugin's start-of-session hook to the released code, which would leave mcode's hooks on code without the adapter."""

from __future__ import annotations

import json
import os
import shlex
import shutil
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import codex_setup, paths

SHIM = """#!/bin/sh
# ai-most's hook entry for MiniMax Code, written by `aimost setup --mcode`; its content never changes. It runs the code
# named in code-root next to it and stays silent where that code is gone.
root=$(cat "$(dirname "$0")/code-root" 2>/dev/null) || exit 0
[ -x "$root/bin/aimost-hook" ] || exit 0
exec "$root/bin/aimost-hook" "$@"
"""

Out = Callable[[str], None]
EVENTS = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
TIMEOUT_S = 10
NAMES = {"inbox": "aimost: inbox", "confirm-guard": "aimost: confirmation guard", "quote-guard": "aimost: quote guard",
         "peer-guard": "aimost: peer guard"}


def mcode_home() -> Path:
    return Path(os.environ.get("AIMOST_MCODE_HOME") or Path(os.path.expanduser("~")) / ".minimax")


def hooks_file() -> Path:
    return mcode_home() / "hooks.json"


def shim_path() -> Path:
    return paths.config_dir() / "mcode" / "aimost-hook"


def code_root_file() -> Path:
    return shim_path().parent / "code-root"


def code_root() -> Path:
    """The root of the code this process runs, whose ``bin/aimost-hook`` the shim runs (a checkout's root, or the
    installed package directory of a wheel)."""
    return codex_setup.code_root()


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
    """Point the shim at ``root`` (a plugin update, ``aimost setup --fix``) — never the shim itself, never where the block
    was not set up, and never back to an older version than the one it names. True when it was rewritten."""
    f = code_root_file()
    if not shim_path().exists() or not f.exists() or not codex_setup._has_entry(root):
        return False
    try:
        cur = Path(f.read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError):
        return False
    if cur == root:
        return False
    from .install import _version_key
    old, new = codex_setup._version(cur), codex_setup._version(root)
    if old and new and _version_key(new) < _version_key(old) and codex_setup._has_entry(cur):
        return False
    _write_root(root)
    out(f"  ✓ {f} → {root} (the mcode hook commands are unchanged)")
    return True


# The bridge's skills for mcode: mcode reads a skill from ``<home>/skills/<name>/SKILL.md`` (its ``dataDir`` is
# ``~/.minimax``) and offers it to the model by its ``description``; ``/inbox`` in a wake text is the inbox skill.
SKILL_FILES = {"inbox": "mcode-skills/inbox/SKILL.md", "remind": "skills/remind/SKILL.md",
               "session-mode": "mcode-skills/session-mode/SKILL.md"}


def skills_dir() -> Path:
    return mcode_home() / "skills"


def skill_file(name: str) -> Path:
    return skills_dir() / name / "SKILL.md"


def _read_skill(path: Path) -> Optional[str]:
    """The file's text, or None when it is missing, unreadable or not UTF-8."""
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return None


def skills_state(root: Path) -> Dict[str, str]:
    """skill → ``current`` | ``missing`` | ``stale`` | ``no-source`` against the files of the code root: ``missing`` is
    no installed file, ``stale`` an installed file whose text differs (also one that cannot be read), ``no-source`` the
    bridge's own file gone from the code root."""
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
    """Copies the bridge's skills into mcode's user skills directory; returns how many files were written."""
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


def _handler(name: str) -> dict:
    return {"type": "command", "name": NAMES[name], "timeout": TIMEOUT_S,
            "command": f"{shlex.quote(str(shim_path()))} {name} --harness mcode"}


def block() -> Dict[str, List[dict]]:
    return {
        "UserPromptSubmit": [{"hooks": [_handler("inbox")]}],
        "PreToolUse": [{"matcher": "bash|run_code", "hooks": [_handler("confirm-guard"), _handler("quote-guard")]},
                       {"hooks": [_handler("peer-guard")]}],
        "PostToolUse": [{"hooks": [_handler("inbox")]}],
        "Stop": [{"hooks": [_handler("inbox")]}],
    }


def _is_bridge(h: object) -> bool:
    return isinstance(h, dict) and "--harness mcode" in str(h.get("command", "")) \
        and "aimost-hook" in str(h.get("command", ""))


def _handlers(g: object) -> list:
    hs = g.get("hooks") if isinstance(g, dict) else None
    return hs if isinstance(hs, list) else []


def _bridge_group(g: object) -> bool:
    hs = _handlers(g)
    return bool(hs) and all(_is_bridge(h) for h in hs)


def _owner_groups(doc: dict) -> bool:
    return any(not _bridge_group(g) for gs in (doc.get("hooks") or {}).values() for g in gs)


def switch_refusal(doc: dict) -> Optional[str]:
    """Why the file's switch stops the bridge, None when it may set ``"enabled": true``. mcode reads the file only with
    the switch on, so the owner's own groups are dormant while it is off or missing; turning it on would start them."""
    if doc.get("enabled") is False:
        return 'has "enabled": false'
    if doc.get("enabled") is not True and _owner_groups(doc):
        return 'holds hooks of the owner but no "enabled": true, so they are dormant now'
    return None


def merged(doc: dict) -> dict:
    """``doc`` with the bridge's groups current: per event the bridge's own groups are rewritten in their positions,
    missing ones appended after the owner's, surplus ones dropped; every other key, group and handler is kept as it is."""
    new = dict(doc)
    new["enabled"] = True
    hooks = dict(doc.get("hooks") or {})
    for ev, want in block().items():
        groups = list(hooks.get(ev) or [])
        pos = [i for i, g in enumerate(groups) if _bridge_group(g)]
        if [groups[i] for i in pos] == want:
            continue
        for k, i in enumerate(pos[:len(want)]):
            groups[i] = want[k]
        drop = set(pos[len(want):])
        groups = [g for j, g in enumerate(groups) if j not in drop] + want[len(pos):]
        hooks[ev] = groups
    new["hooks"] = hooks
    return new


def read() -> dict:
    f = hooks_file()
    if not f.exists():
        return {}
    try:
        text = f.read_text(encoding="utf-8")
        d = json.loads(text) if text.strip() else {}
    except ValueError as e:
        raise ValueError(f"{f} is not valid JSON ({e}); fix it by hand — the bridge never rewrites it") from e
    if not isinstance(d, dict):
        raise ValueError(f"{f} is not a JSON object")
    hooks = d.get("hooks")
    if hooks is not None and not (isinstance(hooks, dict) and all(
            isinstance(gs, list) and all(isinstance(g, dict) for g in gs) for gs in hooks.values())):
        raise ValueError(f"{f} has a `hooks` value that is not an object of lists of groups; fix it by hand — the bridge "
                         "never rewrites it")
    return d


def _backup() -> Optional[Path]:
    f = hooks_file()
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


def _write(doc: dict) -> Optional[Path]:
    f = hooks_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    bak = _backup()
    tmp = f.with_name(f"{f.name}.aimost-{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    paths.replace(tmp, f)
    return bak


def install(out: Out = print, root: Optional[Path] = None) -> int:
    root = root or code_root()
    if not codex_setup._has_entry(root):
        out(f"✗ {root} has no bin/aimost-hook for the hooks to run")
        return 1
    try:
        doc = read()
    except ValueError as e:
        out(f"✗ {e}")
        return 1
    why = switch_refusal(doc)
    if why:
        out(f"✗ {hooks_file()} {why} — the bridge does not turn the owner's hooks of mcode on; set \"enabled\" to true "
            "by hand, then run aimost setup --mcode again")
        return 1
    write_shim(root)
    new = merged(doc)
    f = hooks_file()
    if new == doc and f.exists():
        out(f"✓ {f}: the bridge's block is current — nothing written")
    else:
        bak = _write(new)
        out(f"+ {f}: the bridge's block" + (f" (the old file kept as {bak.name})" if bak else ""))
    out("  mcode runs a hook of its user file without a trust step")
    written = install_skills(root, out)
    st = skills_state(root)
    if not written and all(v == "current" for v in st.values()):
        out(f"✓ {skills_dir()}: the bridge's skills are current")
    if any(v != "current" for v in st.values()):
        return 1
    return 0


def _installed_root() -> Path:
    """The code the skills were installed from: the shim's ``code-root`` while it names a code root with
    ``bin/aimost-hook``, else this code."""
    try:
        root = Path(code_root_file().read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError):
        return code_root()
    return root if codex_setup._has_entry(root) else code_root()


def remove(out: Out = print) -> int:
    try:
        doc = read()
    except ValueError as e:
        out(f"✗ {e}")
        return 1
    hooks = {}
    for ev, gs in (doc.get("hooks") or {}).items():
        kept = []
        for g in gs:
            hs = _handlers(g)
            if any(_is_bridge(h) for h in hs):
                rest = [h for h in hs if not _is_bridge(h)]
                if not rest:
                    continue
                g = dict(g, hooks=rest)
            kept.append(g)
        hooks[ev] = kept
    new = dict(doc)
    if doc.get("hooks") is not None:
        new["hooks"] = {ev: gs for ev, gs in hooks.items() if gs}
    bad = 0
    if new == doc:
        out("✓ no bridge handlers in the mcode hooks file")
    else:
        bak = _write(new)
        out(f"- {hooks_file()}: the bridge's handlers removed" + (f" (the old file kept as {bak.name})" if bak else ""))
    root = _installed_root()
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
    return 1 if bad else 0


# ── `aimost setup --check` ───────────────────────────────────────────────────────────────────────────────────────────────
def mcode_present() -> bool:
    from .adapters import mcode
    return bool(shutil.which(mcode.mcode_bin())) or mcode_home().is_dir()


def state(doc: dict):
    """(``current`` | ``partly`` | ``stale`` | ``missing``, the events that differ) of the bridge's block in ``doc``."""
    hooks = doc.get("hooks") if isinstance(doc.get("hooks"), dict) else {}
    want = block()
    ours = {ev: [g for g in (hooks.get(ev) or []) if _bridge_group(g)] for ev in want}
    if not any(ours.values()):
        return "missing", list(want)
    bad = [ev for ev in want if ours[ev] != want[ev]]
    if doc.get("enabled") is not True and "enabled" not in bad:
        bad.append("enabled")
    if not bad:
        return "current", []
    return ("partly" if any(not ours[ev] for ev in want) else "stale"), bad


def _mcode_entries() -> Dict[str, dict]:
    """role → normalized wake-registry entry for each entry that runs on mcode, with the installation's adapter and
    relaunch defaults resolved as the dispatcher reads them."""
    from . import dispatch, wake_registry
    from .adapters import mcode
    defaults = {"adapter": dispatch._default_adapter(False), "relaunch": dispatch._default_relaunch(False)}
    r = wake_registry.load(paths.wake_list(), defaults)
    return {role: dict(e) for role, e in r.entries.items() if e.get("adapter") == mcode.NAME}


def _wake_add_command(role: str, entry: dict) -> str:
    """The ``aimost wake add`` command that keeps the entry (adapter, model, args, cmd) and sets ``relaunch = "on"``."""
    parts = ["aimost", "wake", "add", shlex.quote(role), "--adapter", shlex.quote(str(entry.get("adapter") or "mcode"))]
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
    """Why the mcode shim cannot run a hook right now — missing, not executable, or its ``code-root`` names no absolute
    code root with an executable ``bin/aimost-hook`` — or None when it can."""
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
            "bridge's mcode skills call it through that shell, so `aimost post` fails — link it into a directory of the "
            f"login PATH: {codex_setup._link_hint(root)}")


def check(out: Out = print) -> int:
    """The mcode lines of ``aimost setup --check`` — only where mcode is on this machine. Non-zero for a block that is
    missing, stale or partly there, a shim that is missing, not executable or names no code, skills that are stale or
    ``aimost`` out of a login shell's reach; a role entry without ``--no-ptc``, ``--relaunch on`` or ``--cwd``, or two
    entries on one directory, is a warning."""
    if not mcode_present():
        return 0
    from .adapters import mcode
    f, bad = hooks_file(), 0
    try:
        doc = read()
    except ValueError as e:
        out(f"  ✗ mcode: {e}")
        return 1
    entries = _mcode_entries()
    roles = {role: [str(a) for a in (e.get("args") or [])] for role, e in entries.items()}
    st, evs = state(doc)
    if st == "missing" and not roles and (os.environ.get("AIMOST_DEFAULT_ADAPTER") or "").strip() != "mcode":
        out("  ✓ mcode: installed, but no role of the wake list runs on it — its hooks are not needed yet "
            "(aimost setup --mcode before the first mcode role)")
        return 0
    why = switch_refusal(doc)
    if why:
        out(f"  ✗ mcode: {f} {why} — every hook of mcode, the bridge's too, stays off until the owner sets "
            '"enabled" to true by hand (the bridge does not)')
        return 1
    if st == "current":
        out(f"  ✓ mcode: the bridge's hooks in {f} are current")
    elif st == "missing":
        out(f"  ✗ mcode: no bridge hooks in {f}, so an mcode session never sees its inbox and no guard holds it — "
            "aimost setup --mcode")
        bad = 1
    else:
        what = "partly there (missing or changed: " if st == "partly" else "stale (changed: "
        out(f"  ✗ mcode: the bridge's hooks in {f} are {what}{', '.join(evs)}) — aimost setup --mcode")
        bad = 1
    if st != "missing":
        problem = _shim_problem()
        if problem:
            out(f"  ✗ mcode: {problem} — aimost setup --mcode")
            bad = 1
    try:
        text = code_root_file().read_text(encoding="utf-8").strip()
        root = Path(text) if text and Path(text).is_absolute() else None
    except (OSError, UnicodeDecodeError):
        root = None
    if root is not None and codex_setup._has_entry(root):
        sk = skills_state(root)
        if any(v != "current" for v in sk.values()):
            what = ", ".join(f"{n} {v}" for n, v in sk.items() if v != "current")
            out(f"  ✗ mcode: the bridge's skills in {skills_dir()} are not current ({what}) — aimost setup --mcode")
            bad = 1
        else:
            out(f"  ✓ mcode: the bridge's skills in {skills_dir()} are current")
    if not codex_setup.login_shell_finds_aimost():
        out(f"  ✗ mcode: {_login_line(code_root())}")
        bad = 1
    seen: Dict[str, str] = {}
    for role, args in roles.items():
        e = entries.get(role) or {}
        d = mcode.pinned_dir(args)
        if "--no-ptc" not in args:
            out(f"  ! mcode: the entry of {role} lacks --no-ptc: with programmatic tool calling on, a turn's commands "
                "reach the guards as one `run_code` call that the peer guard refuses whole")
        if not e.get("cmd") and str(e.get("relaunch") or "warn") != "on":
            out(f"  ! mcode: the entry of {role} lacks --relaunch on, so a closed role is not resumed — "
                f"`{_wake_add_command(role, e)}`")
        if not d:
            out(f"  ! mcode: the entry of {role} has no --cwd, so its hooks cannot find the role and the role is never woken")
            continue
        key = os.path.realpath(os.path.expanduser(d))
        if key in seen:
            out(f"  ! mcode: {seen[key]} and {role} share the directory {d}; hooks there answer {seen[key]}")
        seen.setdefault(key, role)
    return bad
