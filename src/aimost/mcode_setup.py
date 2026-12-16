"""PROTOTYPE ``aimost setup --mcode``: the bridge's hooks in MiniMax Code's user hooks file (``~/.minimax/hooks.json``).

The hooks file of mcode (0.8.8) is read only with the top-level ``"enabled": true``; a handler's ``timeout`` is at most
10 s; tool names are lower case (``bash``, ``write``, ``edit``, ``run_code``). The bridge's own groups are appended
after the owner's, a backup is kept before every write, and a file that is not valid JSON is never rewritten.
The shim is the mcode's own (``<config>/mcode/aimost-hook`` with its ``code-root``): the Codex one is rewritten by the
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
    if not s.exists() or s.read_text(encoding="utf-8") != codex_setup.SHIM:
        s.write_text(codex_setup.SHIM, encoding="utf-8")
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
    write_shim(root)
    new = merged(doc)
    f = hooks_file()
    if new == doc and f.exists():
        out(f"✓ {f}: the bridge's block is current — nothing written")
    else:
        bak = _write(new)
        out(f"+ {f}: the bridge's block" + (f" (the old file kept as {bak.name})" if bak else ""))
    out("  a project hook needs its switch in Settings → Hooks → Project; this user file needs none")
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
