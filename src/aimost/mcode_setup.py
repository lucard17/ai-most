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


def write_shim(root: Path) -> None:
    paths.private_dir(shim_path().parent)
    s = shim_path()
    if not s.exists() or s.read_text(encoding="utf-8") != SHIM:
        s.write_text(SHIM, encoding="utf-8")
    s.chmod(0o755)
    f = s.parent / "code-root"
    tmp = f.with_name(f"code-root.{os.getpid()}.tmp")
    tmp.write_text(str(root) + "\n", encoding="utf-8")
    paths.replace(tmp, f)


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


def _is_bridge(group: object) -> bool:
    hs = group.get("hooks") if isinstance(group, dict) else None
    return isinstance(hs, list) and any(isinstance(h, dict) and "--harness mcode" in str(h.get("command", ""))
                                        and "aimost-hook" in str(h.get("command", "")) for h in hs)


def _owner_groups(doc: dict) -> bool:
    return any(not _is_bridge(g) for gs in (doc.get("hooks") or {}).values() for g in gs)


def switch_refusal(doc: dict) -> Optional[str]:
    """Why the file's switch stops the bridge, None when it may set ``"enabled": true``. mcode reads the file only with
    the switch on, so the owner's own groups are dormant while it is off or missing; turning it on would start them."""
    if doc.get("enabled") is False:
        return 'has "enabled": false'
    if doc.get("enabled") is not True and _owner_groups(doc):
        return 'holds hooks of the owner but no "enabled": true, so they are dormant now'
    return None


def merged(doc: dict) -> dict:
    new = dict(doc)
    new["enabled"] = True
    hooks = dict(doc.get("hooks") or {})
    for ev, want in block().items():
        groups = [g for g in (hooks.get(ev) or []) if not _is_bridge(g)]
        hooks[ev] = groups + want
    new["hooks"] = hooks
    return new


def read() -> dict:
    f = hooks_file()
    if not f.exists():
        return {}
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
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


def _write(doc: dict) -> Optional[Path]:
    f = hooks_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    bak = None
    if f.exists():
        bak = f.with_name(f"{f.name}.aimost-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.bak")
        shutil.copy2(f, bak)
    tmp = f.with_name(f"{f.name}.aimost-{os.getpid()}.tmp")
    tmp.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    paths.replace(tmp, f)
    return bak


def install(out: Out = print, root: Optional[Path] = None) -> int:
    root = root or codex_setup.code_root()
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
    return 0


def remove(out: Out = print) -> int:
    try:
        doc = read()
    except ValueError as e:
        out(f"✗ {e}")
        return 1
    hooks = {ev: [g for g in gs if not _is_bridge(g)] for ev, gs in (doc.get("hooks") or {}).items()}
    new = dict(doc)
    new["hooks"] = {ev: gs for ev, gs in hooks.items() if gs}
    if new == doc:
        out("✓ no bridge handlers in the mcode hooks file")
        return 0
    bak = _write(new)
    out(f"- {hooks_file()}: the bridge's handlers removed" + (f" (the old file kept as {bak.name})" if bak else ""))
    return 0


# ── `aimost setup --check` ───────────────────────────────────────────────────────────────────────────────────────────────
def mcode_present() -> bool:
    from .adapters import mcode
    return bool(shutil.which(mcode.mcode_bin())) or mcode_home().is_dir()


def state(doc: dict):
    """(``current`` | ``partly`` | ``stale`` | ``missing``, the events that differ) of the bridge's block in ``doc``."""
    hooks = doc.get("hooks") if isinstance(doc.get("hooks"), dict) else {}
    want = block()
    ours = {ev: [g for g in (hooks.get(ev) or []) if _is_bridge(g)] for ev in want}
    if not any(ours.values()):
        return "missing", list(want)
    bad = [ev for ev in want if ours[ev] != want[ev]]
    if doc.get("enabled") is not True and "enabled" not in bad:
        bad.append("enabled")
    if not bad:
        return "current", []
    return ("partly" if any(not ours[ev] for ev in want) else "stale"), bad


def _roles() -> Dict[str, List[str]]:
    from .adapters import mcode
    return mcode.registry_roles()


def check(out: Out = print) -> int:
    """The mcode lines of ``aimost setup --check`` — only where mcode is on this machine. Non-zero for a block that is
    missing, stale or partly there, or a shim whose code is gone; a role entry without ``--no-ptc`` or two entries on one
    directory is a warning."""
    if not mcode_present():
        return 0
    from .adapters import mcode
    f, bad = hooks_file(), 0
    try:
        doc = read()
    except ValueError as e:
        out(f"  ✗ mcode: {e}")
        return 1
    roles = _roles()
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
        try:
            root = Path((shim_path().parent / "code-root").read_text(encoding="utf-8").strip())
        except OSError:
            root = None
        if root is None or not codex_setup._has_entry(root):
            out(f"  ✗ mcode: the shim {shim_path()} runs no code ({root or 'no code-root'}) — aimost setup --mcode")
            bad = 1
    seen: Dict[str, str] = {}
    for role, args in roles.items():
        d = mcode._pinned_dir(args)
        if "--no-ptc" not in args:
            out(f"  ! mcode: the entry of {role} lacks --no-ptc: with programmatic tool calling on, a turn's commands "
                "reach the guards as one `run_code` call that the peer guard refuses whole")
        if not d:
            out(f"  ! mcode: the entry of {role} has no --cwd, so its hooks cannot find the role and the role is never woken")
            continue
        key = os.path.realpath(os.path.expanduser(d))
        if key in seen:
            out(f"  ! mcode: {seen[key]} and {role} share the directory {d}; hooks there answer {seen[key]}")
        seen.setdefault(key, role)
    return bad
