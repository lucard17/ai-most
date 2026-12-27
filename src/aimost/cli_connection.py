"""``aimost connection`` — read and change a connection without seeing its secrets (spec: connections).

  aimost connection ls [--json]                         the connections of this machine, the default one marked
  aimost connection show <name> [--json]                every key; the value only of a key known to be harmless
  aimost connection set <name> <KEY> <value>            one shown key
  aimost connection set <name> <KEY> --from <file>      one hidden key, from a private file (0600); ``-`` — standard input
  aimost connection unset <name> <KEY>                  remove a key

The action is the first word. ``--new`` with ``set`` allows a key neither the bridge nor the file knows (a plugin's); a
value that starts with ``-`` goes after ``--``. Nothing is restarted: the answer prints the command. Exit codes: 0 done,
1 no such connection or the file cannot be read or written, 2 refused.

No message repeats an argument (but a known connection name and a well-formed key): a secret typed in the wrong place is
still a secret. The arguments are therefore read by hand (``argparse`` quotes them), and an error is named by its type.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from . import connections, inbox, install, paths

USAGE = ("usage: aimost connection ls [--json] | show <name> [--json] | set <name> <KEY> <value> | "
         "set <name> <KEY> --from <file> | unset <name> <KEY>")
KEY_RE = re.compile(r"[A-Z0-9_]+")
ROLE_KEY = "ASK_RELAY_ROLE_"                 # + a role's name: the one key that is not only capitals, digits and _
COMMENT_RE = re.compile(r"(?:^|\s)\s*#")
ADDRESS_KEYS = ("URL", "EDGE_PUBLIC")
LOCK_WAIT_S = 10
REQUIRED_KEYS = ("URL", "OWNER")
SETUP_KEYS = ("OWNER", "EDGE_ACCOUNT")       # `aimost setup` resolves or checks them on the server
_HOST = r"(?:[\w.-]+|\[[0-9a-f:.]+\])(?::\d{1,5})?"
# an address and its credentials; an "@" anywhere else means a password this pattern does not understand — no match
ADDRESS_RE = re.compile(r"(?:(?P<scheme>https?://)(?:[^/?#]*@)?(?P<host>" + _HOST + r")(?P<path>/(?:[\w.~!$&'()*+,;=:/-]|%(?!40))*)?"
                        r"|(?:[^/?#]*@)?(?P<bare>" + _HOST + r"))(?:[?#][^@]*)?", re.I | re.A)


class Refused(Exception):
    """Nothing is changed; ``code`` is the exit code. The text never holds an argument."""

    def __init__(self, msg: str, code: int = 2):
        super().__init__(msg)
        self.code = code


def _role_key(key: str) -> bool:
    """``ASK_RELAY_ROLE_<role>``. ``fullmatch``: with ``match`` the ``$`` of the pattern would let a final newline through."""
    return key.startswith(ROLE_KEY) and inbox.NAME_RE.fullmatch(key[len(ROLE_KEY):]) is not None


def _well_formed(key: str) -> bool:
    return KEY_RE.fullmatch(key) is not None or _role_key(key)


def _is_shown(key: str) -> bool:
    return key in connections.SHOWN_KEYS or _role_key(key)


# ── rendering ──────────────────────────────────────────────────────────────────────────────────────────────────────────
def render(key: str, raw: str) -> Dict[str, object]:
    """One setting as it may be printed — the only way a value gets into an output. ``raw`` is the text after ``=``.
    ``value`` is there only for a shown key whose value can be cleaned; ``note`` says what was left out."""
    row: Dict[str, object] = {"key": key, "hidden": not _is_shown(key), "set": bool(raw.strip())}
    if row["hidden"]:
        return row
    cut = COMMENT_RE.search(raw)
    value: Optional[str] = (raw[:cut.start()] if cut else raw).strip()
    if cut:
        row["note"] = "cut at the #: the bridge reads the rest of the line as part of the value"
    if key in ADDRESS_KEYS and value:
        # an "@" after the cut: what stands before it may be the start of a password
        m = None if cut and "@" in raw[cut.start():] else ADDRESS_RE.fullmatch(value)
        value = (m.group("bare") or m.group("scheme") + m.group("host") + (m.group("path") or "")) if m else None
    if value is not None:
        # a control or format character could redraw the terminal or turn the text around
        row["value"] = "".join(c.encode("unicode_escape").decode() if unicodedata.category(c) in ("Cc", "Cf") else c
                               for c in value)
    return row


def _value_text(row: Dict[str, object]) -> str:
    out = str(row["value"]) if "value" in row else ("set" if row["set"] else "empty")
    return out + (f"  ({row['note']})" if "note" in row else "")


def _row_text(row: Dict[str, object]) -> str:
    return f"{row['key']}{'=' if 'value' in row else ': '}{_value_text(row)}"


# ── files ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
def _files() -> Dict[str, Path]:
    return {p.name[:-4]: p for p in sorted((paths.config_dir() / "connections").glob("*.env"))}


def _file(name: str) -> Path:
    files = _files()
    if name not in files:
        raise Refused(f"no connection of that name (known: {', '.join(files) or 'none'})", 1)
    return files[name]


def _settings(text: str) -> Tuple[List[Tuple[str, str, int]], List[int]]:
    """([(key, value as it stands, on how many lines)] in the file's order, the numbers of the lines that are no setting)."""
    raw: Dict[str, str] = {}
    count: Dict[str, int] = {}
    bad: List[int] = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.strip().startswith("#"):
            continue
        kv = connections.setting(line)
        # only "=" signs after the first one: the tail of a base32 or base64 text, not a key
        if kv is None or not _well_formed(kv[0]) or (kv[1].strip() and not kv[1].strip("= ")):
            bad.append(n)
            continue
        raw[kv[0]] = kv[1]
        count[kv[0]] = count.get(kv[0], 0) + 1
    return [(k, v, count[k]) for k, v in raw.items()], bad


def _raw(text: str, key: str) -> Optional[str]:
    """The value of the key as it stands on the line the bridge uses, None — no such key."""
    return dict(filter(None, map(connections.setting, text.splitlines()))).get(key)


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


# ── ls, show ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _ls(as_json: bool) -> int:
    d = connections.default_name()
    if as_json:
        print(json.dumps([{"name": n, "default": n == d} for n in _files()]))
        return 0
    for n in _files():
        print(n + (" (default)" if n == d else ""))
    return 0


def _show(name: str, as_json: bool) -> int:
    settings, bad = _settings(_read(_file(name)))
    rows = []
    for key, raw, lines in settings:
        row = render(key, raw)
        if lines > 1:
            row["repeated"] = lines
            row["note"] = "; ".join([f"on {lines} lines, the bridge uses the last"] + ([str(row["note"])] if "note" in row else []))
        rows.append(row)
    default = connections.default_name() == name
    bots = [r for r in connections.bots({"NAME": name}) if not r.startswith(".")]     # a dot file: a token being written
    if as_json:
        print(json.dumps({"name": name, "default": default, "settings": rows, "not_settings": bad, "bots": bots}))
        return 0
    print(name + (" (default)" if default else ""))
    for row in rows:
        print(_row_text(row))
    for n in bad:
        print(f"line {n}: not a setting")
    print("bots: " + (", ".join(bots) or "none"))
    return 0


# ── set, unset ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def _private_value(source: str) -> str:
    """The text of the file (``-`` — standard input) with one line break at its end dropped. Checked and read through
    one descriptor, so the file that was checked is the file that is read."""
    if source == "-":
        try:
            data = sys.stdin.buffer.read()
        except (AttributeError, OSError, ValueError):        # closed: Python has no stdin object then
            raise Refused("standard input is closed or cannot be read")
    else:
        flags = os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0) | getattr(os, "O_BINARY", 0)
        try:
            fd = os.open(source, flags)        # O_NONBLOCK: a pipe nobody writes to does not hang the open
            try:
                st = os.fstat(fd)
                if not stat.S_ISREG(st.st_mode):
                    raise Refused("--from takes a regular file, or - for standard input")
                if os.name != "nt" and st.st_uid != os.getuid():       # Windows: the profile protects the file
                    raise Refused("the file given with --from belongs to another user")
                if os.name != "nt" and st.st_mode & 0o077:
                    raise Refused("the file given with --from is open to group or others: chmod 600 it and retry")
                with os.fdopen(fd, "rb", closefd=False) as f:
                    data = f.read()
            finally:
                os.close(fd)
        except OSError as e:
            raise Refused(f"the file given with --from cannot be read ({e.strerror or type(e).__name__})")
    try:
        text = data.decode("utf-8-sig")        # an editor may put one byte order mark in front
    except UnicodeDecodeError:
        raise Refused("the value given with --from is not UTF-8 text")
    for end in ("\r\n", "\n", "\r"):
        if text.endswith(end):
            return text[:-len(end)]
    return text


def _check_key(key: str) -> None:
    if not _well_formed(key) or key == "NAME":       # NAME is the connection's own name, set by the bridge
        raise Refused("that is not a key of a connection file (capital letters, digits and _, or "
                      "ASK_RELAY_ROLE_<role>; not NAME); "
                      "the value is a separate word")


def _nearest(key: str, known: List[str]) -> str:
    return difflib.get_close_matches(key, known, 1, 0.0)[0]


def _check_value(key: str, value: str) -> str:
    """The value as the bridge will read it, or a refusal."""
    if not value.strip():
        raise Refused(f"the value of {key} is empty (to remove the key: aimost connection unset)")
    if re.match(re.escape(key) + r"\s*=", value.strip()):
        raise Refused(f"the value starts with the key itself: give it without {key}=")
    if value.splitlines() != [value] or any(unicodedata.category(c) in ("Cc", "Cs") for c in value):
        raise Refused(f"the value of {key} has a line break or a control character: it must stay one line")
    if re.search(r"\s#", value):
        raise Refused(f"the value of {key} has white space followed by #: the bridge would read it as part of the value")
    if key in ADDRESS_KEYS and re.search(r"[@?#]", value):
        raise Refused(f"the address in {key} has a user name, a password, a query or a fragment: give it without them")
    if key in ADDRESS_KEYS and "value" not in render(key, value):
        raise Refused(f"the value of {key} is not plainly an address: http(s)://host[:port][/path] or host[:port]")
    return value.strip()


def _answer(name: str, key: str, old: Optional[str], new: Optional[str]) -> None:
    """What changed (``None`` — the key is not in the file), then when it acts."""
    if _is_shown(key):
        print(f"{name}: {key}")
        for what, raw in (("old", old), ("new", new)):
            print(f"  {what}: " + ("not in the file" if raw is None else _value_text(render(key, raw))))
    else:
        print(f"{name}: {key} is " + ("removed" if new is None else "set"))
    print("Commands and hooks use the change at once; the running link service after a restart, which you do:")
    print(f"  {install.restart_command()}")
    if key in SETUP_KEYS:
        print("Then run `aimost setup`: it checks the account on the server.")


def _set(name: str, key: str, value: Optional[str], source: Optional[str], new: bool) -> int:
    path = _file(name)
    _check_key(key)
    known = [*connections.SHOWN_KEYS, *connections.HIDDEN_KEYS]
    known += [k for k, _, _ in _settings(_read(path))[0] if k not in known]
    if key not in known and not _role_key(key) and not new:
        raise Refused(f"neither the bridge nor the file knows that key; the nearest known one is {_nearest(key, known)} "
                      "(a plugin's new key: add --new)")
    if _is_shown(key):
        if value is None or source is not None:
            raise Refused(f"{key} is a shown key: give its value as an argument, without --from — {USAGE}")
    elif value is not None or source is None:
        raise Refused(f"{key} is hidden: give its value with --from <private file> or --from - (standard input), never "
                      "as an argument — a secret typed there is in the transcript now, take a new one")
    # the source is read before the lock is taken: standard input may wait for a person
    value = _check_value(key, _private_value(source) if source is not None else str(value))
    old: Optional[str] = None

    def change(text: str) -> str:
        nonlocal old
        old = _raw(text, key)
        return connections.edit_key(text, key, value)
    connections.rewrite(path, change, LOCK_WAIT_S)
    _answer(name, key, old, value)
    return 0


def _unset(name: str, key: str) -> int:
    path = _file(name)
    _check_key(key)
    if key in REQUIRED_KEYS:
        raise Refused(f"the connection does not work without {key}: change it with aimost connection set")
    old: Optional[str] = None

    def change(text: str) -> str:
        nonlocal old
        old = _raw(text, key)
        return connections.edit_key(text, key, None)
    connections.rewrite(path, change, LOCK_WAIT_S)
    if old is None:
        known = [*connections.SHOWN_KEYS, *connections.HIDDEN_KEYS]
        print(f"{name}: " + (f"{key} is not there" if key in known or _role_key(key) else
                             f"that key is not there (the nearest known one is {_nearest(key, known)})")
              + " — nothing changed")
        return 0
    _answer(name, key, old, None)
    return 0


# ── the command line ───────────────────────────────────────────────────────────────────────────────────────────────────
def _parse(args: List[str], flags: Tuple[str, ...], valued: Tuple[str, ...] = ()) -> Tuple[List[str], Dict[str, str]]:
    """(positional words, options); ``--`` ends the options."""
    words: List[str] = []
    opts: Dict[str, str] = {}
    rest = list(args)
    while rest:
        a = rest.pop(0)
        head, eq, tail = a.partition("=")
        if a == "--":
            return words + rest, opts
        if a in flags:
            opts[a] = "1"
        elif head in valued and head not in opts and (eq or rest):
            opts[head] = tail if eq else rest.pop(0)
        elif head in valued:
            raise Refused(USAGE)
        elif a.startswith("-"):
            raise Refused(f"unknown option (a value that starts with - goes after --) — {USAGE}")
        else:
            words.append(a)
    return words, opts


def _run(argv: List[str]) -> int:
    act, rest = (argv[0], argv[1:]) if argv else ("", [])
    if act in ("ls", "show"):
        words, opts = _parse(rest, ("--json",))
        if act == "ls" and not words:
            return _ls("--json" in opts)
        if act == "show" and len(words) == 1:
            return _show(words[0], "--json" in opts)
    elif act == "set":
        words, opts = _parse(rest, ("--new",), ("--from",))
        if len(words) in (2, 3):
            return _set(words[0], words[1], words[2] if len(words) == 3 else None, opts.get("--from"), "--new" in opts)
    elif act == "unset":
        words, _ = _parse(rest, ())
        if len(words) == 2:
            return _unset(*words)
    raise Refused(USAGE)


def main(argv: List[str]) -> int:
    if argv and argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    if hasattr(sys.stdout, "reconfigure"):       # a character the console lacks must not fail an answer after the write
        sys.stdout.reconfigure(errors="backslashreplace")
    try:
        return _run(argv)
    except Refused as e:
        msg, code = str(e), e.code
    except UnicodeDecodeError:            # its text quotes the byte
        msg, code = "a file of the connection is not UTF-8 text", 1
    except connections.Busy:
        msg, code = f"another command holds the lock of this connection for {LOCK_WAIT_S} s: nothing changed, try again", 1
    except OSError as e:                  # its text quotes the path
        msg, code = f"the connection cannot be read or written ({e.strerror or type(e).__name__})", 1
    except Exception as e:                # no traceback: the text of an exception may hold a value
        msg, code = f"failed ({type(e).__name__})", 1
    print(f"aimost connection: {msg}", file=sys.stderr)
    return code
