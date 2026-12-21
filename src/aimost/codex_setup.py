"""``aimost setup --codex``: the bridge's hooks in Codex's user hooks file ``$CODEX_HOME/hooks.json`` (delivery spec:
"Setup writes the Codex hooks next to the owner's own").

  aimost setup --codex            append the bridge's groups after the owner's own, per event: ``inbox`` for
                                  ``UserPromptSubmit``, ``PostToolUse`` and ``Stop``; ``confirm-guard`` and ``quote-guard``
                                  for ``PreToolUse`` of ``Bash``, ``peer-guard`` for ``PreToolUse`` of every tool — each
                                  with ``--harness codex``, each calling the stable shim ``<config>/codex/aimost-hook``
  aimost setup --codex --remove   remove only the bridge's handlers (and the groups that leaves empty)

Codex keys a hook's trust by its position in the file, so the owner's groups are never moved or changed; a second run
that finds the block current writes nothing; every write is preceded by a ``hooks.json.aimost-<UTC time>.bak`` copy and
done by atomic replace. The bridge never writes hook trust: ``/hooks`` in the Codex CLI, Settings → Hooks → Trust all in
the desktop app. ``check`` is the Codex part of ``aimost setup --check``.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import paths

EVENTS = ("UserPromptSubmit", "PreToolUse", "PostToolUse", "Stop")
STATUS = {"inbox": "aimost: inbox", "confirm-guard": "aimost: confirmation guard", "quote-guard": "aimost: quote guard",
          "peer-guard": "aimost: peer guard"}
TIMEOUT_S = 30
TRUST_STEP = ("trust it in Codex: `/hooks` in the CLI, Settings → Hooks → Trust all in the desktop app — an untrusted "
              "hook is skipped without a word, and any edit of a handler needs trusting again")

# The shim's content never changes: the hook commands, and so Codex's trust in them, survive every update of the bridge.
# It runs the code named in ``code-root`` next to it, and stays silent where that code is gone.
SHIM = """#!/bin/sh
# ai-most's hook entry for Codex, written by `aimost setup --codex`; its content never changes. It runs the code named in
# code-root next to it (rewritten by `aimost setup --fix` after an update) and stays silent where that code is gone.
root=$(cat "$(dirname "$0")/code-root" 2>/dev/null) || exit 0
[ -x "$root/bin/aimost-hook" ] || exit 0
exec "$root/bin/aimost-hook" "$@"
"""

Out = Callable[[str], None]


class Refused(Exception):
    """The hooks file cannot be rewritten safely; the message says why."""


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path(os.path.expanduser("~")) / ".codex")


def hooks_file() -> Path:
    return codex_home() / "hooks.json"


def shim_path() -> Path:
    return paths.config_dir() / "codex" / "aimost-hook"


def code_root_file() -> Path:
    return shim_path().parent / "code-root"


def code_root() -> Path:
    """The root of the code this process runs, whose ``bin/aimost-hook`` the shim runs: the repository root of a
    checkout (``<root>/src/aimost``), else the installed package directory of a wheel (which carries ``bin/aimost-hook``
    and the skills beside the modules)."""
    here = Path(__file__).resolve()
    checkout = here.parents[2]
    if _has_entry(checkout):
        return checkout
    installed = here.parent
    if _has_entry(installed):
        return installed
    if here.parent == checkout / "src" / "aimost" and (checkout / "src" / "aimost").is_dir():
        return checkout
    return installed


def codex_present() -> bool:
    from .adapters import codex
    return bool(shutil.which(codex.codex_bin())) or codex_home().is_dir()


def codex_roles() -> Optional[List[str]]:
    """The roles of the wake list that run on Codex (their own ``adapter``, or ``AIMOST_DEFAULT_ADAPTER``); None — the
    list does not read, so the caller cannot tell."""
    from . import paths, wake_registry
    default = (os.environ.get("AIMOST_DEFAULT_ADAPTER") or "").strip() or "claude"
    r = wake_registry.load(paths.wake_list(), {"adapter": default, "relaunch": "warn"})
    if r.error:
        return None
    return sorted(n for n, e in r.entries.items() if e.get("adapter") == "codex")


# ── the block ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def _handler(name: str, **extra: object) -> dict:
    h = {"type": "command", "command": f"{shlex.quote(str(shim_path()))} {name} --harness codex", "timeout": TIMEOUT_S,
         "statusMessage": STATUS[name]}
    h.update(extra)
    return h


def block() -> Dict[str, List[dict]]:
    """The bridge's groups per event, as they are written."""
    return {
        "UserPromptSubmit": [{"hooks": [_handler("inbox")]}],
        "PreToolUse": [{"matcher": "^Bash$", "hooks": [_handler("confirm-guard"), _handler("quote-guard")]},
                       {"matcher": ".*", "hooks": [_handler("peer-guard")]}],
        # the whole batch: an event cut off at the default context limit would be lost
        "PostToolUse": [{"matcher": ".*", "hooks": [_handler("inbox", additionalContextLimit=0)]}],
        "Stop": [{"hooks": [_handler("inbox")]}],
    }


def _words(h: object) -> List[str]:
    cmd = h.get("command") if isinstance(h, dict) else None
    if not isinstance(cmd, str):
        return []
    try:
        return shlex.split(cmd)
    except ValueError:
        return cmd.split()


def is_bridge(h: object) -> bool:
    """The bridge's own handler: its command runs the shim."""
    w = _words(h)
    return bool(w) and w[0] == str(shim_path())


def is_hand_copied(h: object) -> bool:
    """A bridge hook copied by hand (the README block before this command): runs ``aimost-hook`` but not through the shim."""
    w = _words(h)
    return bool(w) and not is_bridge(h) and any(os.path.basename(x) == "aimost-hook" for x in w)


def _handlers(g: object) -> list:
    hs = g.get("hooks") if isinstance(g, dict) else None
    return hs if isinstance(hs, list) else []


def _bridge_group(g: object) -> bool:
    hs = _handlers(g)
    return bool(hs) and all(is_bridge(h) for h in hs)


def bridge_positions(doc: dict) -> List[Tuple[str, int, int, dict]]:
    """(event, group index, handler index, handler) of every bridge handler in the file."""
    got = []
    for ev, gs in (doc.get("hooks") or {}).items():
        for gi, g in enumerate(gs if isinstance(gs, list) else []):
            for hi, h in enumerate(_handlers(g)):
                if is_bridge(h):
                    got.append((ev, gi, hi, h))
    return got


def hand_copied(doc: dict) -> List[str]:
    """Where the hand-copied handlers sit, in the words of ``/hooks`` (groups and handlers counted from 1)."""
    got = []
    for ev, gs in (doc.get("hooks") or {}).items():
        for gi, g in enumerate(gs if isinstance(gs, list) else []):
            for hi, h in enumerate(_handlers(g)):
                if is_hand_copied(h):
                    got.append(f"{ev} group {gi + 1} handler {hi + 1} (`{h.get('command')}`)")
    return got


def snake(event: str) -> str:
    """The event as Codex names it in a trust key: ``PreToolUse`` → ``pre_tool_use``."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower()


# ── reading and writing the file ───────────────────────────────────────────────────────────────────────────────────────
def read() -> dict:
    """The hooks file as a document ({} when there is none); Refused when it is not JSON or its ``hooks`` is no object of
    lists."""
    f = hooks_file()
    try:
        text = f.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}
    except OSError as e:
        raise Refused(f"{f} cannot be read ({e})")
    try:
        doc = json.loads(text) if text.strip() else {}
    except ValueError as e:
        raise Refused(f"{f} is not valid JSON ({e}); fix or move it, then run `aimost setup --codex` again")
    if not isinstance(doc, dict) or not isinstance(doc.get("hooks", {}), dict) or \
            not all(isinstance(v, list) for v in (doc.get("hooks") or {}).values()):
        raise Refused(f"{f} is not a hooks file (an object whose `hooks` maps events to lists of groups); nothing written")
    return doc


def tomllib():
    """The TOML reader of this Python (3.11 and later), or None."""
    try:
        import tomllib as t   # type: ignore[import-not-found]
        return t
    except ImportError:
        return None


def _config_toml() -> Tuple[str, Optional[dict]]:
    """(the text of the user's ``config.toml``, its parsed table — None where this Python reads no TOML or it does not
    parse)."""
    try:
        text = (codex_home() / "config.toml").read_text(encoding="utf-8")
    except OSError:
        return "", {}
    t = tomllib()
    if t is None:
        return text, None
    try:
        return text, t.loads(text)
    except Exception:
        return text, None


INLINE_RE = re.compile(r"^\s*\[\[?\s*\"?hooks\"?\s*(?:\.\s*\"?([A-Za-z_]+)\"?)?\s*[\].]", re.M)


def _inline_text(text: str) -> bool:
    """A ``[hooks]`` or ``[[hooks.<Event>]]`` table in the text; the ``[hooks.state…]`` table is not hooks."""
    return any(m.group(1) != "state" for m in INLINE_RE.finditer(text))


def inline_hooks() -> bool:
    """The user's ``config.toml`` declares hooks inline (``[hooks]`` or ``[[hooks.<Event>]]``): Codex warns on a layer
    with both forms. The trust state Codex itself writes there (``[hooks.state…]``) is not hooks."""
    text, data = _config_toml()
    if data is not None:
        hooks = data.get("hooks")
        if isinstance(hooks, dict):
            return any(k != "state" for k in hooks) or _inline_text(text)
        return False
    return _inline_text(text)


def _toml_value(v: object) -> str:
    return json.dumps(v, ensure_ascii=False) if not isinstance(v, bool) else str(v).lower()


def as_toml() -> str:
    """The block as the ``[[hooks.<Event>]]`` tables of ``config.toml``."""
    lines = []
    for ev, groups in block().items():
        for g in groups:
            lines.append(f"[[hooks.{ev}]]")
            if "matcher" in g:
                lines.append(f"matcher = {_toml_value(g['matcher'])}")
            for h in g["hooks"]:
                lines.append(f"[[hooks.{ev}.hooks]]")
                lines += [f"{k} = {_toml_value(v)}" for k, v in h.items()]
            lines.append("")
    return "\n".join(lines)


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
    paths.replace(tmp, f)
    return bak


def merged(doc: dict) -> dict:
    """``doc`` with the bridge's groups current: per event the bridge's own groups are rewritten in their positions,
    missing ones appended after the owner's, surplus ones dropped; every other key, group and handler is kept as it is."""
    new = dict(doc)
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


def state(doc: dict) -> Tuple[str, List[str]]:
    """(``current`` | ``stale`` | ``partly`` | ``missing``, the events that are not current)."""
    hooks = doc.get("hooks") or {}
    absent, differs = [], []
    for ev, want in block().items():
        gs = hooks.get(ev) if isinstance(hooks.get(ev), list) else []
        have = [g for g in gs if _bridge_group(g)]
        if not have:
            absent.append(ev)
        elif have != want:
            differs.append(ev)
    if not absent and not differs:
        return "current", []
    if len(absent) == len(EVENTS):
        return "missing", absent
    if absent:
        return "partly", absent + differs
    return "stale", differs


# ── the shim ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _has_entry(root: Path) -> bool:
    p = root / "bin" / "aimost-hook"
    return p.is_file() and os.access(p, os.X_OK)   # the shim runs it only with `[ -x ]`


def write_shim(root: Path) -> None:
    paths.private_dir(shim_path().parent)
    s = shim_path()
    if not s.exists() or s.read_text(encoding="utf-8") != SHIM:
        s.write_text(SHIM, encoding="utf-8")
    s.chmod(0o755)
    _write_root(root)


def _write_root(root: Path) -> None:
    f = code_root_file()
    tmp = f.with_name(f"code-root.{os.getpid()}.tmp")
    tmp.write_text(str(root) + "\n", encoding="utf-8")
    paths.replace(tmp, f)


def _version(root: Path) -> Optional[str]:
    for p in (root / "src" / "aimost" / "__init__.py", root / "__init__.py"):
        try:
            m = re.search(r'^__version__\s*=\s*"([^"]+)"', p.read_text(), re.M)
        except (OSError, UnicodeDecodeError):
            continue
        if m:
            return m.group(1)
    return None


def refresh_code_root(root: Path, out: Out = lambda s: None) -> bool:
    """Point the shim at ``root`` (a plugin update, ``aimost setup --fix``) — never the shim itself, never where the block
    was not set up, and never back to an older version than the one it names. True when it was rewritten."""
    f = code_root_file()
    if not shim_path().exists() or not f.exists() or not _has_entry(root):
        return False
    try:
        cur = Path(f.read_text(encoding="utf-8").strip())
    except (OSError, UnicodeDecodeError):
        return False
    if cur == root:
        return False
    from .install import _version_key
    old, new = _version(cur), _version(root)
    if old and new and _version_key(new) < _version_key(old) and _has_entry(cur):
        return False
    _write_root(root)
    out(f"  ✓ {f} → {root} (the Codex hook commands are unchanged)")
    return True


# ── the commands ───────────────────────────────────────────────────────────────────────────────────────────────────────
# the shells whose ``-lc 'command -v aimost'`` is the check's own syntax; any other (csh, nologin, a vanished path) is
# replaced by bash — what the check probed before it learned the user's shell
_POSIX_SHELLS = ("sh", "bash", "zsh", "dash", "ash", "ksh", "mksh")


def login_shell() -> str:
    """The shell the check probes: the user's own login shell — ``AIMOST_LOGIN_SHELL`` overrides it; on POSIX
    ``$SHELL``, else the account's shell; ``bash`` where that is not a POSIX shell one can run, and on Windows
    (Git Bash's)."""
    sh = os.environ.get("AIMOST_LOGIN_SHELL")
    if sh:
        return sh
    if os.name == "nt":
        return "bash"
    sh = os.environ.get("SHELL")
    if not sh:
        try:
            import pwd
            sh = pwd.getpwuid(os.getuid()).pw_shell
        except Exception:
            sh = ""
    if not sh:
        return "bash"
    name = os.path.basename(sh.rstrip("/\\"))
    if name not in _POSIX_SHELLS:
        return "bash"
    if (os.sep in sh or (os.altsep and os.altsep in sh)) and not (os.path.isfile(sh) and os.access(sh, os.X_OK)):
        return "bash"
    return sh


def login_shell_finds_aimost() -> bool:
    """``aimost`` resolves in a login shell — the shell Codex runs a session's commands through."""
    sh = login_shell()
    try:
        r = subprocess.run([sh, "-lc", "command -v aimost"], capture_output=True, text=True, timeout=15,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0 and bool(r.stdout.strip())


def _login_line(root: Path) -> str:
    sh = login_shell()
    name = os.path.basename(sh.rstrip("/\\")) or sh
    return (f"`aimost` does not resolve in a login shell (`{name} -lc 'command -v aimost'` prints nothing), and Codex runs "
            "a session's commands through one, so its `aimost post` fails — link it into a directory of the login PATH: "
            f"{_link_hint(root)}")


def _launcher_path(root: Path) -> Optional[str]:
    """A working ``aimost`` launcher for the code at ``root``: the checkout/plugin ``bin/aimost``, or the console script
    of the installed environment (an installed package directory carries ``codex_setup.py`` itself)."""
    p = root / "bin" / "aimost"
    if os.path.exists(str(p)):
        return str(p)
    if not os.path.exists(str(root / "codex_setup.py")):
        return None
    found = shutil.which("aimost")
    if found:
        return found
    candidates = []
    if sys.executable:
        exe = Path(sys.executable)
        candidates += [exe.parent / "aimost", exe.parent / "aimost.exe"]
    try:
        import site
        base = site.getuserbase()
        if base:
            candidates += [Path(base) / "bin" / "aimost", Path(base) / "bin" / "aimost.exe"]
    except Exception:
        pass
    for c in candidates:
        if os.path.exists(str(c)):
            return str(c)
    return None


def _sh_path(p: object) -> str:
    """The shell path of Git Bash: forward slashes and a lower-case drive letter as ``/c/…``."""
    s = p.as_posix() if hasattr(p, "as_posix") else str(p)
    s = s.replace("\\", "/")
    if len(s) > 1 and s[1] == ":":
        s = "/" + s[0].lower() + s[2:]
    return s


def _link_hint(root: Path) -> str:
    """How to put ``aimost`` on the login PATH: link or wrap a working launcher (the checkout's ``bin/aimost`` or the
    console script of an installed package). On Windows the login shell is Git Bash: its ``ln -s`` copies the file (the
    copy then misses its plugin next to it), and its own profile puts ``~/bin``, not ``~/.local/bin``, on the PATH — so a
    two-line wrapper goes there."""
    launcher = _launcher_path(root)
    installed = os.path.exists(str(root / "codex_setup.py"))
    if launcher is None and installed:
        py = sys.executable or "python3"
        if os.name == "nt":
            p = _sh_path(py).replace("'", "'\\''")
            return (f"`mkdir -p ~/bin && printf '#!/bin/sh\\nexec \"%s\" -m aimost \"$@\"\\n' '{p}' > ~/bin/aimost`, "
                    "then open a new Git Bash")
        return (f"`mkdir -p ~/.local/bin && printf '#!/bin/sh\\nexec \"%s\" -m aimost \"$@\"\\n' {shlex.quote(py)} > "
                "~/.local/bin/aimost && chmod +x ~/.local/bin/aimost`")
    if launcher is None:
        launcher = str(root / "bin" / "aimost")
    if os.name == "nt":
        p = _sh_path(launcher).replace("'", "'\\''")
        return (f"`mkdir -p ~/bin && printf '#!/bin/sh\\nexec \"%s\" \"$@\"\\n' '{p}' > ~/bin/aimost`, "
                "then open a new Git Bash")
    return f"`ln -s {shlex.quote(launcher)} ~/.local/bin/aimost`"


def install(out: Out = print, root: Optional[Path] = None) -> int:
    """``aimost setup --codex``. 0 — the block is current (written or already there), 1 — refused, nothing written."""
    root = root or code_root()
    f = hooks_file()
    if not _has_entry(root):
        out(f"✗ {root} has no bin/aimost-hook for the hooks to run — run `aimost setup --codex` from the plugin or a "
            "checkout of ai-most")
        return 1
    if inline_hooks():
        out(f"✗ {codex_home() / 'config.toml'} declares hooks inline ([hooks]) and Codex warns on a layer that has both "
            f"forms, so {f} is not written. Add the bridge's block there yourself:\n\n{as_toml()}")
        return 1
    try:
        doc = read()
    except Refused as e:
        out(f"✗ {e}")
        return 1
    write_shim(root)
    new = merged(doc)
    if new == doc and f.exists():
        out(f"✓ {f}: the bridge's block is current — nothing written")
    else:
        bak = _write(new)
        out(f"+ {f}: the bridge's block" + (f" (the old file kept as {bak.name})" if bak else ""))
    out(f"  {TRUST_STEP}")
    if not login_shell_finds_aimost():
        out(f"! {_login_line(root)}")
    return 0


def remove(out: Out = print) -> int:
    """``aimost setup --codex --remove``: only the bridge's handlers go; the owner's groups whose position shifted are
    named, since Codex asks to trust them again."""
    f = hooks_file()
    try:
        doc = read()
    except Refused as e:
        out(f"✗ {e}")
        return 1
    hooks = dict(doc.get("hooks") or {})
    shifted = []
    changed = False
    for ev, gs in list(hooks.items()):
        kept = []
        for gi, g in enumerate(gs):
            hs = _handlers(g)
            if hs and any(is_bridge(h) for h in hs):
                changed = True
                rest = [h for h in hs if not is_bridge(h)]
                if not rest:
                    continue
                g = dict(g, hooks=rest)
            if gi != len(kept):
                shifted.append(f"{ev} group {gi + 1} (now {len(kept) + 1})")
            kept.append(g)
        if kept:
            hooks[ev] = kept
        else:
            del hooks[ev]
    for p in (shim_path(), code_root_file()):
        try:
            p.unlink()
        except OSError:
            pass
    if not changed:
        out(f"✓ {f}: no bridge handler — nothing written")
        return 0
    bak = _write(dict(doc, hooks=hooks))
    out(f"- {f}: the bridge's block removed" + (f" (the old file kept as {bak.name})" if bak else ""))
    if shifted:
        out(f"! your groups that followed the bridge's moved up: {', '.join(shifted)} — Codex keys trust by position, so "
            f"`/hooks` asks to trust them again")
    return 0


def _trust(doc: dict) -> Tuple[Optional[int], int]:
    """(how many of the block's handlers have a ``trusted_hash`` under ``hooks.state`` — None where this Python cannot
    read it, how many handlers). Codex's hash is not recomputed: an entry is read as trusted once."""
    pos = bridge_positions(doc)
    _, data = _config_toml()
    if data is None:
        return None, len(pos)
    st = ((data.get("hooks") or {}).get("state") or {}) if isinstance(data.get("hooks"), dict) else {}
    files = {str(hooks_file()), str(hooks_file().resolve())}
    n = 0
    for ev, gi, hi, _ in pos:
        keys = [f"{pre}{f}:{snake(ev)}:{gi}:{hi}" for f in files for pre in ("", "file:")]
        entry = next((st[k] for k in keys if isinstance(st.get(k), dict)), None)
        if entry and entry.get("trusted_hash"):
            n += 1
    return n, len(pos)


def _hooks_feature() -> Optional[bool]:
    """``hooks`` of ``codex features list``: True on, False off, None not read."""
    from .adapters import codex
    exe = shutil.which(codex.codex_bin())
    if not exe:
        return None
    try:
        r = subprocess.run([exe, "features", "list"], capture_output=True, text=True, timeout=20,
                           stdin=subprocess.DEVNULL)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode != 0:
        return None   # a failing query is no answer: cannot tell, never "features turned off"
    for line in r.stdout.splitlines():
        w = line.split()
        if w and w[0] == "hooks":
            return w[-1] == "true"
    return None


def _shim_problem() -> Optional[str]:
    """Why the shim cannot run a hook right now — missing, not executable, or its ``code-root`` names no code with
    ``bin/aimost-hook`` — or None when it can."""
    s = shim_path()
    if not s.exists():
        return f"the shim {s} is missing"
    if not os.access(s, os.X_OK):
        return f"the shim {s} is not executable"
    try:
        text = code_root_file().read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        text = ""
    if not text or not Path(text).is_absolute() or not _has_entry(Path(text)):
        return f"the shim {s} runs no code ({text or 'no code-root'})"
    return None


def check(out: Out = print) -> int:
    """The Codex lines of ``aimost setup --check`` — only where Codex is on this machine. Non-zero for a block that is
    missing, stale or partly there, a *shim* that is missing, not executable or names no code, not trusted, hooks
    turned off, or ``aimost`` out of a login shell's reach."""
    if not codex_present():
        return 0
    f = hooks_file()
    bad = 0
    if inline_hooks():
        out(f"  ✗ Codex: {codex_home() / 'config.toml'} declares hooks inline, so `aimost setup --codex` does not write "
            f"{f}; it prints the block as TOML for you to add there")
        bad = 1
    try:
        doc = read()
    except Refused as e:
        out(f"  ✗ Codex: {e}")
        return 1
    st, evs = state(doc)
    if st == "missing" and not inline_hooks() and codex_roles() == [] \
            and (os.environ.get("AIMOST_DEFAULT_ADAPTER") or "").strip() != "codex":
        out("  ✓ Codex: installed, but no role of the wake list runs on it — its hooks are not needed yet "
            "(aimost setup --codex before the first Codex role)")
        return 0
    problem = _shim_problem() if st != "missing" else None
    if st == "current":
        if problem:
            out(f"  ✗ Codex: the bridge's hooks in {f} are current, but {problem} — aimost setup --codex")
            bad = 1
        else:
            out(f"  ✓ Codex: the bridge's hooks in {f} are current")
    elif st == "missing":
        out(f"  ✗ Codex: no bridge hooks in {f}, so a Codex session never sees its inbox and no guard holds it — "
            "aimost setup --codex")
        bad = 1
    else:
        what = "partly there (missing or changed: " if st == "partly" else "stale (changed: "
        out(f"  ✗ Codex: the bridge's hooks in {f} are {what}{', '.join(evs)}) — aimost setup --codex")
        bad = 1
        if problem:
            out(f"  ✗ Codex: {problem} — aimost setup --codex")
    copied = hand_copied(doc)
    if copied:
        both = "both blocks call the inbox (an event is still handed once) — " if st != "missing" else ""
        out(f"  ! Codex: a hand-copied bridge block is in {f}: {both}remove the hand-copied one: {'; '.join(copied)}")
    if st != "missing":
        n, total = _trust(doc)
        if n is None:
            out(f"  ! Codex: whether the block is trusted cannot tell on this Python (it reads TOML from 3.11) — {TRUST_STEP}")
        elif n < total:
            out(f"  ✗ Codex: {total - n} of {total} of the bridge's handlers are not trusted — {TRUST_STEP}")
            bad = 1
        else:
            out(f"  ✓ Codex: the block was trusted ({TRUST_STEP})")
    else:
        out(f"  ! Codex: after `aimost setup --codex`, {TRUST_STEP}")
    if _hooks_feature() is False:
        out("  ✗ Codex: features.hooks is off, so no hook runs — codex features enable hooks")
        bad = 1
    if not login_shell_finds_aimost():
        out(f"  ✗ Codex: {_login_line(code_root())}")
        bad = 1
    return bad
