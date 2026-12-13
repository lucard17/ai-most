"""The wake registry: the file of entries the dispatcher may wake (delivery: "The wake registry belongs to the bridge and
is written through its CLI").

A pure library, no dependencies (the bridge supports Python 3.8, which has no ``tomllib``): a reader of the TOML subset
the registry uses, a writer of exactly the layout the spec fixes, the old line format read as it always was, the
name-recovery scan, the legacy converter, and a locked, atomic read-modify-write (``update``).

    version = 1

    [[entry]]
    name = "worker"          # name, adapter, model, relaunch: basic strings
    args = ["-C", "/srv"]    # args, cmd: single-line arrays of basic strings (escapes \\" \\\\ \\n \\t)

Anything outside that subset is a parse error carrying ``path:line``. The two shapes are told apart before parsing, by a
gate over the lines (``_legacy_line``); a file that passes neither is shape ``neither`` and wakes nobody.
"""

from __future__ import annotations

from . import oslock, paths
import os
import re
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Dict, Iterator, List, Optional, Tuple, Union

from .inbox import NAME_RE

SUPPORTED_VERSION = 1
RELAUNCH = ("on", "off", "warn")
KNOWN_FIELDS = ("name", "adapter", "model", "args", "cmd", "relaunch")
_KEY_RE = re.compile(r"[A-Za-z0-9_-]+")
_VERSION_RE = re.compile(r"^version\s*=\s*(\d+)\s*(?:#.*)?$")
_NAME_VALUE_RE = re.compile(r'^\s*name\s*=\s*("(?:[^"\\]|\\.)*")')
_REPAIR = "fix that line, or retire the file and rebuild it with `aimost wake add`"

Entry = Dict[str, object]
PathLike = Union[str, "os.PathLike[str]"]


class Refuse(Exception):
    """A write or conversion the registry refuses; ``line`` names the offending line when there is one."""

    def __init__(self, message: str, line: Optional[int] = None):
        super().__init__(message)
        self.line = line


class Result:
    """What ``load`` found: ``shape`` (toml | legacy | neither | absent), ``entries`` role → entry,
    ``unknown_field_entries`` role → entry with ``unknown_fields`` (not loaded: nothing wakes for them), ``version``,
    ``error`` (visible reason text or None) and ``first_bad`` (``path:line`` of the first offending line or None)."""

    def __init__(self, shape: str, entries: Optional[Dict[str, Entry]] = None, version: int = 1,
                 error: Optional[str] = None, first_bad: Optional[str] = None,
                 unknown_field_entries: Optional[Dict[str, Entry]] = None, warnings: Optional[List[str]] = None):
        self.shape = shape
        self.warnings = warnings if warnings is not None else []   # entries read with a field dropped, one reason each
        self.entries = entries if entries is not None else {}
        self.version = version
        self.error = error
        self.first_bad = first_bad
        self.unknown_field_entries = unknown_field_entries if unknown_field_entries is not None else {}

    def __repr__(self) -> str:
        return f"Result({self.shape!r}, {sorted(self.entries)!r}, version={self.version}, error={self.error!r})"


def _lines(text: str) -> List[str]:
    """Lines split on a newline only (CRLF and a lone CR count as one): ``str.splitlines`` also splits on U+0085, U+2028
    and U+2029, which a quoted string may carry."""
    return text.replace("\r\n", "\n").replace("\r", "\n").split("\n")


def _entry(name: str, raw: Optional[Dict[str, object]] = None, defaults: Optional[Dict[str, str]] = None) -> Entry:
    """A normalized entry: the absent adapter is ``claude``, ``relaunch`` defaults to ``warn`` — or what ``defaults``
    (the installation's ``adapter`` and ``relaunch``, from the dispatcher) name; an entry's own value always wins."""
    raw = raw or {}
    defaults = defaults or {}
    return {
        "name": name,
        "adapter": raw.get("adapter") or defaults.get("adapter") or "claude",
        "model": raw.get("model") or None,
        "args": list(raw.get("args") or []),   # type: ignore[call-overload]
        "cmd": list(raw["cmd"]) if raw.get("cmd") else None,   # type: ignore[call-overload]
        "relaunch": raw.get("relaunch") or defaults.get("relaunch") or "warn",
    }


# ── the old line format ────────────────────────────────────────────────────────────────────────────────────────────────
def _legacy_line(line: str) -> Optional[Tuple[str, str, Optional[str]]]:
    """(role, kind, value) for a line the shape gate admits — kind ``bare`` | ``model`` | ``cmd`` — else None.
    Blank and comment lines are the caller's business. The gate checks nothing beyond the shape: a model is validated
    where values are written and read, and a ``cmd`` with no words is no launch at all."""
    w = line.split()
    if not w or not NAME_RE.match(w[0]):
        return None
    if len(w) == 1:
        return w[0], "bare", None
    if len(w) == 3 and w[1] == "--model":
        return w[0], "model", w[2]
    if len(w) >= 3 and w[1] == "cmd":
        return w[0], "cmd", line.split(None, 2)[2]
    return None


def _is_skipped(line: str) -> bool:
    w = line.split()
    return not w or w[0].startswith("#")


def _first_gate_failure(lines: List[str]) -> Optional[int]:
    for n, line in enumerate(lines, 1):
        if not _is_skipped(line) and _legacy_line(line) is None:
            return n
    return None


def _legacy_entries(lines: List[str], defaults: Optional[Dict[str, str]] = None) -> Dict[str, Entry]:
    """Merge the lines of one role exactly as the line parser always did: the first ``cmd`` wins, the first ``--model``
    passing ``MODEL_RE`` wins, a bare line or a model line marks the role listed (resumable, ``relaunch = "on"``)."""
    from .dispatch import MODEL_RE   # late: the dispatcher is expected to import this module

    acc: Dict[str, dict] = {}
    for line in lines:
        if _is_skipped(line):
            continue
        parsed = _legacy_line(line)
        if parsed is None:
            continue
        role, kind, value = parsed
        e = acc.setdefault(role, {"listed": False, "model": None, "cmd": None})
        if kind == "cmd":
            if e["cmd"] is None:
                e["cmd"] = value
            continue
        e["listed"] = True
        if kind == "model" and MODEL_RE.match(value or "") and not e["model"]:
            e["model"] = value
    out: Dict[str, Entry] = {}
    for role, e in acc.items():
        raw: Dict[str, object] = {"model": e["model"]}
        if e["cmd"] is not None:
            raw["cmd"] = ["sh", "-c", e["cmd"]]
        else:
            raw["relaunch"] = "on"
        out[role] = _entry(role, raw, defaults)
    return out


def convert_legacy(text: str) -> Dict[str, Entry]:
    """The legacy lines as entries (``aimost wake migrate``): ``relaunch = "on"`` on every entry but a ``cmd`` one,
    a failing ``--model`` dropped as always, lines of one role merged. A line the gate does not admit refuses the
    whole conversion."""
    lines = _lines(text)
    bad = _first_gate_failure(lines)
    if bad is not None:
        raise Refuse(f"line {bad} is not in the old line format: {lines[bad - 1].strip()!r}", bad)
    return _legacy_entries(lines)


# ── the TOML subset ────────────────────────────────────────────────────────────────────────────────────────────────────
class _Bad(Exception):
    def __init__(self, msg: str, line: int = 0):
        super().__init__(msg)
        self.line = line


_ESCAPES = {'"': '"', "\\": "\\", "n": "\n", "t": "\t"}


def _string(s: str, i: int) -> Tuple[str, int]:
    if s[i:i + 1] != '"':
        raise _Bad("expected a quoted string")
    i += 1
    out: List[str] = []
    while i < len(s):
        c = s[i]
        if c == '"':
            return "".join(out), i + 1
        if c == "\\":
            esc = _ESCAPES.get(s[i + 1:i + 2])
            if esc is None:
                raise _Bad("unsupported escape in a string")
            out.append(esc)
            i += 2
            continue
        if ord(c) < 0x20 or ord(c) == 0x7F:
            raise _Bad("control character in a string")
        out.append(c)
        i += 1
    raise _Bad("unterminated string")


def _skip_ws(s: str, i: int) -> int:
    while i < len(s) and s[i] in " \t":
        i += 1
    return i


def _value(s: str, i: int):
    i = _skip_ws(s, i)
    c = s[i:i + 1]
    if c == '"':
        return _string(s, i)
    if c == "[":
        items: List[str] = []
        i = _skip_ws(s, i + 1)
        while True:
            if s[i:i + 1] == "]":
                return items, i + 1
            v, i = _string(s, i)
            items.append(v)
            i = _skip_ws(s, i)
            if s[i:i + 1] == ",":
                i = _skip_ws(s, i + 1)
            elif s[i:i + 1] != "]":
                raise _Bad("expected ',' or ']' in an array")
    m = re.compile(r"\d+").match(s, i)
    if m:
        return int(m.group()), m.end()
    raise _Bad("unsupported value")


def _parse_toml(text: str) -> Tuple[int, List[Tuple[int, Dict[str, object]]]]:
    version: Optional[int] = None
    tables: List[Tuple[int, Dict[str, object]]] = []
    for n, raw in enumerate(_lines(text), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        try:
            if line.startswith("["):
                if line.split("#")[0].strip() != "[[entry]]":
                    raise _Bad("only [[entry]] tables are supported")
                tables.append((n, {}))
                continue
            m = _KEY_RE.match(line)
            if not m:
                raise _Bad("expected `key = value`")
            key = m.group()
            i = _skip_ws(line, m.end())
            if line[i:i + 1] != "=":
                raise _Bad("expected `key = value`")
            val, i = _value(line, i + 1)
            i = _skip_ws(line, i)
            if i < len(line) and line[i] != "#":
                raise _Bad("unexpected text after the value")
            if not tables:
                if key != "version" or not isinstance(val, int):
                    raise _Bad("only an integer `version` may come before the first [[entry]]")
                if version is not None:
                    raise _Bad("duplicate key `version`")
                version = val
                continue
            fields = tables[-1][1]
            if key in fields:
                raise _Bad(f"duplicate key `{key}`")
            if key in ("name", "adapter", "model", "relaunch") and not isinstance(val, str):
                raise _Bad(f"`{key}` is a string")
            if key in ("args", "cmd") and not isinstance(val, list):
                raise _Bad(f"`{key}` is an array of strings")
            fields[key] = val
        except _Bad as e:
            raise _Bad(str(e), n)
    return 1 if version is None else version, tables


def _tables_to_entries(tables: List[Tuple[int, Dict[str, object]]], warnings: Optional[List[str]] = None,
                       defaults: Optional[Dict[str, str]] = None
                       ) -> Tuple[Dict[str, Entry], Dict[str, Entry]]:
    from .dispatch import MODEL_RE   # late: the dispatcher is expected to import this module
    entries: Dict[str, Entry] = {}
    unknown: Dict[str, Entry] = {}
    for n, f in tables:
        name = f.get("name")
        if not isinstance(name, str):
            raise _Bad("an entry needs a `name`", n)
        if not NAME_RE.match(name):
            raise _Bad(f"name {name!r} is outside the name pattern", n)
        if name in entries or name in unknown:
            raise _Bad(f"duplicate entry {name!r}", n)
        if f.get("relaunch", "warn") not in RELAUNCH:
            raise _Bad("`relaunch` takes on, off or warn", n)
        if "cmd" in f and not f["cmd"]:
            raise _Bad("`cmd` has no command in it", n)
        if "cmd" in f and (not isinstance(f["cmd"][0], str) or not f["cmd"][0]):   # type: ignore[index]
            raise _Bad("`cmd` starts with an empty program", n)
        if f.get("model") and not MODEL_RE.match(str(f["model"])):
            if warnings is not None:
                warnings.append(f"entry {name!r}: model {f['model']!r} is outside the model pattern, dropped")
            f = dict(f, model=None)
        extra = [k for k in f if k not in KNOWN_FIELDS]
        e = _entry(name, f, defaults)
        if extra:
            e["unknown_fields"] = extra
            unknown[name] = e
        else:
            entries[name] = e
    return entries, unknown


def _read_text(path: Path) -> str:
    """The file's text. On Windows a file a writer is replacing this very moment refuses to open (access denied) for
    an instant: looked at again for up to a second."""
    end, nap = time.monotonic() + 1.0, 0.001
    while True:
        try:
            return path.read_text(encoding="utf-8")
        except PermissionError:
            if os.name != "nt" or time.monotonic() >= end:
                raise
            time.sleep(nap)
            nap = min(nap * 2, 0.05)


# ── load ───────────────────────────────────────────────────────────────────────────────────────────────────────────────
def load(path: PathLike, defaults: Optional[Dict[str, str]] = None) -> Result:
    """The registry as entries. ``defaults`` (``adapter``, ``relaunch``) is what an entry that sets none reads as — the
    dispatcher passes the installation's; a writer passes nothing, so a default never becomes an entry's own value."""
    p = str(path)
    try:
        text = _read_text(Path(path))
    except FileNotFoundError:
        return Result("absent")
    except (OSError, UnicodeDecodeError) as e:
        return Result("neither", error=f"{p} cannot be read: {e}", first_bad=p)
    lines = _lines(text)
    body = [line for line in lines if not _is_skipped(line)]
    if body and _first_gate_failure(lines) is None:
        return Result("legacy", entries=_legacy_entries(lines, defaults))
    for line in lines:   # a newer file is never read ahead, not even for its syntax
        if line.lstrip().startswith("["):
            break
        m = _VERSION_RE.match(line.strip())
        if m and int(m.group(1)) > SUPPORTED_VERSION:
            v = int(m.group(1))
            return Result("toml", version=v, error=f"the registry is version {v}, this bridge reads up to "
                          f"{SUPPORTED_VERSION} - update the bridge")
    try:
        version, tables = _parse_toml(text)
        if version < 1:
            raise _Bad("`version` starts at 1", 1)
        warnings: List[str] = []
        entries, unknown = _tables_to_entries(tables, warnings, defaults)
    except _Bad as e:
        bad, why = e.line, str(e)
        if body and _legacy_line(body[0]) is not None:   # a line file with one bad line: name that line, not the first
            gate = _first_gate_failure(lines)
            if gate is not None:
                bad, why = gate, "not a line of the old line format"
        return Result("neither", error=f"{p}:{bad}: {why}", first_bad=f"{p}:{bad}")
    if version > SUPPORTED_VERSION:
        return Result("toml", version=version, error=f"the registry is version {version}, this bridge reads up to "
                      f"{SUPPORTED_VERSION} - update the bridge")
    return Result("toml", entries=entries, version=version, unknown_field_entries=unknown,
                  warnings=warnings)


def recover_names(path: PathLike) -> List[str]:
    """Names recoverable from a file that does not load, from either shape's syntax — nothing else is interpreted."""
    try:
        lines = _lines(Path(path).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        return []
    out: List[str] = []
    for line in lines:
        if _is_skipped(line):
            continue
        m = _NAME_VALUE_RE.match(line)
        name: Optional[str] = None
        if m:
            try:
                name = _string(m.group(1), 0)[0]
            except _Bad:
                name = None
        else:
            w = line.split()
            if w[1:2] != ["="]:
                name = w[0]
        if name and NAME_RE.match(name) and name not in out:
            out.append(name)
    return out


# ── write ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _quote(s: object) -> str:
    if not isinstance(s, str):
        raise Refuse(f"{s!r} is not a string")
    for c in s:
        o = ord(c)
        if (o < 0x20 and c not in "\n\t") or 0x7F <= o <= 0x9F or o in (0x2028, 0x2029):
            raise Refuse(f"a control or line-separator character (U+{o:04X}) in {s!r} cannot be written")
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n").replace("\t", "\\t") + '"'


def _array(items: object) -> str:
    return "[" + ", ".join(_quote(x) for x in items) + "]"   # type: ignore[attr-defined]


def render(entries: Dict[str, Entry], version: int = SUPPORTED_VERSION) -> str:
    out = [f"version = {int(version)}\n"]
    for role, e in entries.items():
        name = e.get("name") or role
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise Refuse(f"name {name!r} is outside the name pattern")
        cmd = e.get("cmd")
        relaunch = e.get("relaunch") or "warn"
        if relaunch not in RELAUNCH:
            raise Refuse("`relaunch` takes on, off or warn")
        if cmd and (not isinstance(cmd[0], str) or not cmd[0]):   # type: ignore[index]
            raise Refuse("`cmd` starts with an empty program")
        lines = ["[[entry]]", f"name = {_quote(name)}"]
        adapter = e.get("adapter")
        if adapter and not (cmd and adapter == "claude"):   # a cmd takes the launch from any adapter: omit the default
            lines.append(f"adapter = {_quote(adapter)}")
        if e.get("model"):
            lines.append(f"model = {_quote(e['model'])}")
        if relaunch != "warn" and not cmd:   # a cmd entry is never asked the question; absent reads as warn
            lines.append(f"relaunch = {_quote(relaunch)}")
        if e.get("args"):
            lines.append(f"args = {_array(e['args'])}")
        if cmd:
            lines.append(f"cmd = {_array(cmd)}")
        out.append("\n".join(lines) + "\n")
    return "\n".join(out)


def write_atomic(path: PathLike, entries: Dict[str, Entry], version: int = SUPPORTED_VERSION) -> None:
    """Write beside the file, then replace: the dispatcher reads this file every pass, so never truncate-and-fill."""
    text = render(entries, version)   # refuses before anything touches the disk
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    _sweep_temp(target)
    try:
        mode = target.stat().st_mode & 0o777
    except OSError:
        mode = 0o644
    fd, tmp = tempfile.mkstemp(dir=str(target.parent), prefix=f".{target.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, mode)
        paths.replace(tmp, str(target))
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _sweep_temp(target: Path) -> None:
    """A temp file older than a minute is a dead writer's leftover."""
    for f in target.parent.glob(f".{target.name}.*.tmp"):
        try:
            if time.time() - f.stat().st_mtime > 60:
                f.unlink()
        except OSError:
            pass


@contextmanager
def lock(path: PathLike) -> Iterator[None]:
    """flock on ``<path>.lock`` beside the file: writers serialize, a reader never needs it (replace is atomic)."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(target) + ".lock", os.O_CREAT | os.O_RDWR, 0o644)
    try:
        oslock.flock(fd, oslock.LOCK_EX)
        try:
            yield
        finally:
            oslock.flock(fd, oslock.LOCK_UN)   # Windows may release a closed handle's lock only later: drop it now
    finally:
        os.close(fd)


def update(path: PathLike, fn: Callable[[Dict[str, Entry]], Optional[Dict[str, Entry]]]) -> Dict[str, Entry]:
    """Locked read-modify-write. Refuses (``Refuse``, nothing written) on a newer version, on a file of neither shape
    and on entries with fields this version does not know — writing its own view back would drop them. A legacy file
    is migrated in place by the write. ``fn`` mutates the entries dict or returns a new one."""
    with lock(path):
        r = load(path)
        if r.shape == "neither":
            raise Refuse(f"{r.error}; {_REPAIR}")
        if r.shape == "toml" and r.version > SUPPORTED_VERSION:
            raise Refuse(f"{r.error}")
        if r.unknown_field_entries:
            names = ", ".join(sorted(r.unknown_field_entries))
            raise Refuse(f"{path}: entries with fields this bridge does not know ({names}) would lose them on a "
                         "write - update the bridge")
        entries = r.entries
        res = fn(entries)
        if res is not None:
            entries = res
        write_atomic(path, entries)
        return entries
