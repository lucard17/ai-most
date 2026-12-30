"""``aimost api`` — one call to an allowed plugin's route as the role's bot (spec: extensions).

  aimost api <GET|POST|PUT|PATCH|DELETE> /plugins/<id>/<path> [--data -] [--timeout N] [--via <conn>]

The answer's body goes to standard output; a status that is not 2xx adds one line on standard error.
Exit codes: 0 2xx, 1 4xx, 2 5xx / no answer within the timeout (default 10 s) / network error, 3 refused before the
network (a path that is not under ``/plugins/<id>/``, a plugin not a line of ``<config>/api-plugins``, no role or no
admitted bot), 64 usage. ``--data -`` sends standard input, as JSON when it parses, else as text.
Role: ``AIMOST_ROLE`` or the Claude Code session's name. Connection: ``--via``, else the role's own.
A role without a bot of its own in the connection reads through the read gateway: ``GET`` only, a read rule of
``<config>/api-read``, the role of the recorded session, a signed assertion; docs/gateway.md.
"""

from __future__ import annotations

import http.client
import json
import re
import sys
from pathlib import Path
from typing import List, Optional, Tuple

from . import connections, gateway, mattermost, paths, post

METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")
DEFAULT_TIMEOUT = 10.0
PLUGIN_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*\Z")
SEGMENT = re.compile(r"[A-Za-z0-9._~!$&'()*+,;=:@%-]+\Z")
ENCODED_DANGER = re.compile(r"%(2[eEfF]|5[cC])")


Refused = gateway.Refused          # a call refused before the network (exit 3); the gateway raises the same class


def allow_file() -> Path:
    return paths.config_dir() / "api-plugins"


def allowed_plugins() -> Tuple[set, bool]:
    """(the plugin ids the owner listed in ``<config>/api-plugins`` — one per line, blank lines and ``#`` comments
    ignored —, whether the file could be read). A missing file is an empty one, so it allows nothing; one that cannot
    be read allows nothing too, and ``aimost setup --check`` says so."""
    try:
        lines = allow_file().read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return set(), True
    except (OSError, ValueError):
        return set(), False
    return {x.strip() for x in lines if x.strip() and not x.lstrip().startswith("#")}, True


def check_path(path: str) -> str:
    """The plugin id of a path that is under ``/plugins/<id>/`` and nothing else; ``Refused`` otherwise. Nothing is
    decoded or rewritten: what is checked is what is sent."""
    p, _, query = path.partition("?")
    if "#" in path or not path.startswith("/plugins/"):
        raise Refused(f"{path!r}: only /plugins/<id>/<path> is called, without a fragment")
    if not SEGMENT.match(p.replace("/", "x")) or ENCODED_DANGER.search(p):
        raise Refused(f"{path!r}: an encoded slash or dot, a space or a control character is not called")
    if any(c.isspace() or ord(c) < 32 or ord(c) > 126 for c in query):
        raise Refused(f"{path!r}: the query holds a space or a control character")
    parts = p.split("/")[1:]       # ['plugins', id, seg…]
    if len(parts) < 3 or not PLUGIN_ID.match(parts[1]):
        raise Refused(f"{path!r}: not under /plugins/<id>/<path>")
    rest = parts[2:]
    if rest[-1] == "":
        rest = rest[:-1]
    if not rest or any(s in ("", ".", "..") for s in rest):
        raise Refused(f"{path!r}: an empty, `.` or `..` segment is not called")
    return parts[1]


def _connection(role: str, via: Optional[str]):
    if via:
        conn = connections.connections().get(via)
        if not conn:
            raise Refused(f"no connection {via!r} in {paths.config_dir() / 'connections'}")
        if not connections.admitted(conn, role):
            raise Refused(f"session {role} is not admitted by connection {via}")
        return conn
    conn = connections.own_connection(role)
    if not conn:
        raise Refused(f"session {role} is not admitted by any connection")
    return conn


def call(role: Optional[str], via: Optional[str], method: str, path: str, data: Optional[str] = None,
         timeout: float = DEFAULT_TIMEOUT) -> Tuple[int, bytes]:
    """The one request, as the bot of ``role``: ``(status, body)``. A role admitted by the connection without a bot of
    its own goes through the read gateway (``gateway.call``): GET only, the owner's read rules, a signed role
    assertion. ``Refused`` before the network; ``OSError`` (a ``URLError`` included) when there is no answer. The
    bridge's own checks of a plugin call this too."""
    plugin = check_path(path)
    allowed, _ = allowed_plugins()
    if plugin not in allowed:
        raise Refused(f"plugin {plugin!r} is not listed in {allow_file()} (the owner lists one id per line)")
    if not role:
        raise Refused("no role name (not in a Claude Code session and no AIMOST_ROLE)")
    conn = _connection(role, via)
    body, ctype = None, "application/json"
    if data is not None:
        body = data.encode("utf-8")
        try:
            json.loads(data)
        except ValueError:
            ctype = "text/plain; charset=utf-8"
    token = connections.bot(conn, role)     # the role's own bot: the relay may only post to the owner's DM
    if token:
        return mattermost.raw(conn, method, path, body, ctype, token, timeout)
    return gateway.call(role, via, plugin, method, path, body, ctype, timeout)


def main(argv: List[str]) -> int:
    if any(x in ("-h", "--help") for x in argv):
        print(__doc__)
        return 0

    def die(msg: str, code: int) -> int:
        print("aimost api: " + msg, file=sys.stderr)
        return code

    pos: List[str] = []
    opts: dict = {}
    a = list(argv)
    while a:
        if a[0] in ("--data", "--timeout", "--via"):
            if len(a) < 2:
                return die(f"{a[0]} needs a value", 64)
            opts[a[0][2:]] = a[1]
            a = a[2:]
        elif a[0].startswith("--"):
            return die(f"unknown option {a[0]}", 64)
        else:
            pos.append(a.pop(0))
    if len(pos) != 2 or pos[0].upper() not in METHODS:
        return die("usage: aimost api <GET|POST|PUT|PATCH|DELETE> /plugins/<id>/<path> [--data -] [--timeout N] "
                   "[--via <conn>]", 64)
    if opts.get("data", "-") != "-":
        return die("--data takes -, the body is read from standard input", 64)
    try:
        timeout = float(opts.get("timeout", DEFAULT_TIMEOUT))
    except ValueError:
        timeout = 0.0
    if not timeout > 0 or timeout != timeout:
        return die(f"--timeout {opts['timeout']!r}: seconds, a number above zero", 64)
    data = sys.stdin.read() if "data" in opts else None
    try:
        status, body = call(post.role_name(), opts.get("via"), pos[0].upper(), pos[1], data, timeout)
    except Refused as e:
        return die("refused: " + str(e), 3)
    except (OSError, http.client.HTTPException) as e:
        why = getattr(e, "reason", e)
        word = "timeout" if "timed out" in str(why) else "network error"
        return die(f"{word}: {why}", 2)
    sys.stdout.write(body.decode("utf-8", "replace"))
    sys.stdout.flush()
    if 200 <= status < 300:
        return 0
    print(f"aimost api: HTTP {status}", file=sys.stderr)
    return 1 if 400 <= status < 500 else 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
