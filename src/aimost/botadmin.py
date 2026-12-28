"""Creating and retiring role bots (status spec, "One bot per role"; "Bots for other people are created by a chat
admin"; "The owner retires a role's bot").

Works over REST with a token of a user allowed to create bots (a system admin, or a user granted bot creation):
``AIMOST_ADMIN_TOKEN`` or the file ``<config>/admin/<connection>`` (0600). Nothing runs on the chat server itself.

Bot name: a person's bot is ``<prefix>-<role>`` where the prefix is ``OWNER`` of the connection, ``--owner``'s login or
``--prefix``; a role already starting with ``<prefix>-`` is not prefixed twice; ``--shared`` — no prefix.

Own bot: the token goes to ``<config>/bots/<connection>/<role>`` (0600, never printed) and the role is added to the
connection's ``SESSIONS``. Someone else's bot (``--owner``): the bot is assigned to that person and no token is issued
here — the owner takes one with ``/bot-token <bot>`` (commands spec); the admin's own connection is untouched.
"""

from __future__ import annotations

import contextlib
from . import oslock
import io
import json
import os
import re
import stat
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from . import askstore, connections, paths
from .connections import Connection
from .mattermost import HTTPError

ROLE_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,60}$")
LOGIN_RE = re.compile(r"^[a-z0-9._-]{2,60}$")
PREFIX_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,30}$")

Api = Callable[..., object]


class Refused(Exception):
    """The bot is not created; ``code`` is the exit code (see ``cli_bot``)."""

    def __init__(self, code: int, msg: str):
        super().__init__(msg)
        self.code = code


def admin_token(conn: Connection) -> Optional[str]:
    if os.environ.get("AIMOST_ADMIN_TOKEN"):
        return os.environ["AIMOST_ADMIN_TOKEN"]
    return admin_token_file(conn)


def admin_token_file(conn: Connection) -> Optional[str]:
    """The admin token the config directory holds — what a process started with only the config's environment has."""
    try:
        return (paths.config_dir() / "admin" / conn["NAME"]).read_text().strip() or None
    except OSError:
        return None


def token_path(conn: Connection, role: str) -> Path:
    return paths.config_dir() / "bots" / conn["NAME"] / role


def bot_name(conn: Connection, role: str, shared: bool = False, owner: str = "", prefix: str = "") -> str:
    if not ROLE_RE.match(role):
        raise Refused(2, f"bad role name {role!r}")
    if shared:
        if owner:
            raise Refused(2, "--owner and --shared do not go together")
        return role
    if owner and not LOGIN_RE.match(owner):
        raise Refused(2, f"bad login {owner!r}")
    if prefix and not PREFIX_RE.match(prefix):
        raise Refused(2, f"bad prefix {prefix!r}")
    pre = prefix or owner or conn.get("OWNER", "")
    if not pre:
        raise Refused(2, f"connection {conn['NAME']} has no OWNER — nothing to build the bot name from")
    return role if role.startswith(pre + "-") else f"{pre}-{role}"


def _get(api: Api, path: str) -> Optional[dict]:
    try:
        return api("GET", path)
    except HTTPError as e:
        if e.code == 404:
            return None
        raise


def write_secret(p: Path, value: str) -> None:
    paths.private_dir(p.parent)
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix="." + p.name + ".")
    try:
        with os.fdopen(fd, "w") as f:
            f.write(value)
        paths.replace(tmp, p)
    except BaseException:
        os.unlink(tmp)
        raise


def admit_session(conn_file: Path, role: str) -> bool:
    """Add the role to SESSIONS of a connection file; False when it is already there."""
    def change(text: str) -> Optional[str]:
        cur = _sessions(connections.parse_env(text))
        return None if role in cur else connections.edit_key(text, "SESSIONS", ",".join(cur + [role]))
    return connections.rewrite(conn_file, change)


def unadmit_session(conn_file: Path, role: str) -> bool:
    """Remove the role from SESSIONS of a connection file; False when it was not there."""
    def change(text: str) -> Optional[str]:
        cur = _sessions(connections.parse_env(text))
        return connections.edit_key(text, "SESSIONS", ",".join(x for x in cur if x != role)) if role in cur else None
    return connections.rewrite(conn_file, change)


def _sessions(c: Connection) -> List[str]:
    return [x.strip() for x in c.get("SESSIONS", "").split(",") if x.strip()]


def restart_bridge() -> None:
    """The bridge rereads bots on start. A missing unit is fine (try-restart)."""
    if os.environ.get("AIMOST_NO_RESTART"):
        return
    try:
        subprocess.run([os.environ.get("AIMOST_SYSTEMCTL", "systemctl"), "--user", "try-restart", "aimost-link.service"],
                       capture_output=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        pass


def add(conn: Connection, api: Api, role: str, desc: str, shared: bool = False, owner: str = "", prefix: str = "",
        channels: List[str] = ()) -> str:
    """Create (or bring back) the role's bot; returns a one-line outcome. Raises Refused."""
    if not desc.strip():
        raise Refused(2, 'need --desc "<what the agent does, what to bring to it>" — the bot profile and the directory row')
    name = bot_name(conn, role, shared, owner, prefix)
    if not owner and token_path(conn, role).exists():
        raise Refused(1, f"{role} already has a bot ({token_path(conn, role)}) — nothing done")

    owner_id = ""
    if owner:
        u = _get(api, f"/users/username/{owner}")
        if not u:
            raise Refused(6, f"--owner {owner}: no such user in the chat")
        if u.get("is_bot"):
            raise Refused(6, f"--owner {owner} is a bot; a bot's owner is a person (else /bot-token would hand the token to an agent)")
        owner_id = u["id"]

    u = _get(api, f"/users/username/{name}")
    if u and not u.get("is_bot"):
        raise Refused(4, f"@{name} is taken by a person's account — a person's login is never turned into a bot; "
                         "choose another name (--prefix)")
    if u:
        b = api("GET", f"/bots/{u['id']}?include_deleted=true")
        if owner and b.get("owner_id") != owner_id:
            raise Refused(7, f"@{name} exists and its owner is not {owner}: ownership is not moved silently")
        api("POST", f"/bots/{u['id']}/enable")
        api("PUT", f"/bots/{u['id']}", {"username": name, "display_name": name, "description": desc})
        bot_id = u["id"]
    else:
        bot_id = api("POST", "/bots", {"username": name, "display_name": name, "description": desc})["user_id"]

    team = api("GET", f"/teams/name/{conn['TEAM']}")
    try:
        api("POST", f"/teams/{team['id']}/members", {"team_id": team["id"], "user_id": bot_id})
    except HTTPError as e:
        raise Refused(5, f"team {conn['TEAM']} did not take @{name}: {_reason(e)} "
                         "(the bot account exists; a retry after the fix is safe)")
    for c in channels:
        ch = api("GET", f"/teams/{team['id']}/channels/name/{c}")
        api("POST", f"/channels/{ch['id']}/members", {"user_id": bot_id})

    if owner:
        api("POST", f"/bots/{bot_id}/assign/{owner_id}")
        return (f"{role} → @{name}, owner {owner}; they take the token themselves: /bot-token {name} "
                "(any channel, the answer is visible only to them). Your connection is untouched")

    tok = api("POST", f"/users/{bot_id}/tokens", {"description": f"aimost {role}"}).get("token")
    if not tok:
        raise Refused(3, "no token received")
    write_secret(token_path(conn, role), tok)
    admit_session(paths.config_dir() / "connections" / f"{conn['NAME']}.env", role)
    restart_bridge()
    return f"{role} → @{name} (connection {conn['NAME']}, token {token_path(conn, role)})"


def _live_tokens(api: Api, uid: str) -> List[str]:
    """The bot's live tokens: the server does not revoke them when the bot is disabled."""
    out, page = [], 0
    while page < 20:
        chunk = api("GET", f"/users/{uid}/tokens?page={page}&per_page=200") or []
        if not chunk:
            break
        out += [t["id"] for t in chunk if t.get("is_active", True)]
        page += 1
    return out


def forget(conn: Connection, role: str):
    """Local half of retiring a bot: the token file gone, the role out of SESSIONS, the bridge restarted.
    Safe twice. Returns (the token file was removed, the role left SESSIONS)."""
    tok = token_path(conn, role)
    removed = tok.is_file()
    if removed:
        tok.unlink()
    unadmitted = unadmit_session(paths.config_dir() / "connections" / f"{conn['NAME']}.env", role)
    restart_bridge()
    return removed, unadmitted


def rm(conn: Connection, api: Api, role: str, shared: bool = False, prefix: str = "") -> str:
    """Retire the role's own bot: revoke its live tokens, disable the bot (Mattermost 12 has no delete over REST —
    disable is the server's delete; the account and its posts stay), clean the local state. Raises Refused."""
    name = bot_name(conn, role, shared, "", prefix)
    owner_login = conn.get("OWNER", "")
    if not owner_login:
        raise Refused(2, f"connection {conn['NAME']} has no OWNER — cannot tell whose bot @{name} is")
    flags = (" --shared" if shared else "") + (f" --prefix {prefix}" if prefix else "")

    u = _get(api, f"/users/username/{name}")
    if not u:
        if not shared:
            _refuse_stranded(conn, role, name)
        # the chat does not list this name — nothing to retire; the local state is still cleaned
        removed, unadmitted = forget(conn, role)
        out = (f"{role} → @{name}: the bot is not in the chat (retired or never was), " +
               ("token file removed" if removed else "no token file") + ", " +
               ("left SESSIONS" if unadmitted else "not in SESSIONS"))
        return out + _local_copies_note(role, flags, removed, unadmitted)
    if not u.get("is_bot"):
        raise Refused(4, f"@{name} is a person's account — a person is never retired here")
    me = api("GET", "/users/me") or {}
    ou = _get(api, f"/users/username/{owner_login}")
    allowed = {me.get("id")} | ({ou["id"]} if ou else set())
    b = api("GET", f"/bots/{u['id']}?include_deleted=true")
    if b.get("owner_id") not in allowed:
        raise Refused(7, f"@{name}'s owner is neither {owner_login} nor the holder of the admin token — "
                         "not retiring someone else's bot")
    retired = bool(b.get("delete_at"))
    toks = _live_tokens(api, u["id"])
    for tid in toks:
        api("POST", "/users/tokens/revoke", {"token_id": tid})
    if _live_tokens(api, u["id"]):
        raise Refused(3, "the chat did not revoke the bot's tokens — the bot is not retired")
    if not retired:
        api("POST", f"/bots/{u['id']}/disable")
        if not (api("GET", f"/bots/{u['id']}?include_deleted=true") or {}).get("delete_at"):
            raise Refused(3, "the chat did not disable the bot")
    removed, unadmitted = forget(conn, role)
    out = (f"{role} → @{name}: " + ("already retired" if retired else "retired") +
           f" ({len(toks)} token(s) revoked; the account and its posts stay), " +
           ("token file removed" if removed else "no token file") + ", " +
           ("left SESSIONS" if unadmitted else "not in SESSIONS"))
    return out + _local_copies_note(role, flags, removed, unadmitted)


def _refuse_stranded(conn: Connection, role: str, name: str) -> None:
    """The login by the prefix rule is not in the chat, but the role's own token answers another one — a bot whose prefix
    was dropped: forgetting the role here would leave it live with no local trace. A token the chat refuses (or a chat that
    cannot be asked) says nothing."""
    p = token_path(conn, role)
    tok = p.read_text().strip() if p.is_file() else ""
    if not tok:
        return
    try:
        login = _me(conn, tok)
    except (HTTPError, OSError):
        return
    if login == name:
        return
    pre = login[:-len(role) - 1] if login.endswith("-" + role) else ""
    how = (f"it is found by `aimost bot rm {role} --shared`" if login == role else
           f"it is found by `aimost bot rm {role} --prefix {pre}`" if pre and PREFIX_RE.match(pre) else
           "its login is not built by the rule of `bot add`: retire it by hand")
    raise Refused(2, f"@{name} is not in the chat, but the role's own token answers @{login} — {how}; nothing is changed")


def _local_copies_note(role: str, flags: str, removed: bool, unadmitted: bool) -> str:
    """A retire run where the owner's files are not (the chat server host, the edge container) cleaned nothing there:
    name the copies that stay behind — a revoked token file left on the owner's machine makes their bridge warn and
    skip the role (the 01.12 outage)."""
    if removed or unadmitted:
        return ""
    return (f" — nothing to clean on this machine; the owner's own copies stay on it: token file and SESSIONS line. "
            f"Remove them there: `aimost bot rm {role}{flags} --forget`")


def _reason(e: HTTPError) -> str:
    try:
        import json
        return json.loads(e.read() or b"{}").get("message") or str(e)
    except Exception:
        return str(e)


# ── rename (status spec: "The owner renames a role's bot in place") ──────────────────────────────────────────────────
RESERVED_LOGINS = ("all", "channel", "matterbot", "system")
_LOGIN_RULE = re.compile(r"^[a-z0-9._-]{1,64}$")


def rename_names(conn: Connection, old: str, new: str, shared: bool = False, prefix: str = "") -> Tuple[str, str]:
    """Both bot logins, built by the rule of ``add`` (the new one keeps the old one's prefix); Refused(2) for a name
    outside the role rule, a login outside the server's username rule (probed on Mattermost 12.1: lower case, a dot never
    leads, trails or doubles), or the same name."""
    ol = bot_name(conn, old, shared, "", prefix)
    nl = bot_name(conn, new, shared, "", prefix)
    if old == new or ol == nl:
        raise Refused(2, f"the new name is the old one ({old}) — nothing to rename")
    _check_login(nl)
    return ol, nl


def _check_login(nl: str) -> None:
    if (not _LOGIN_RULE.match(nl) or nl in RESERVED_LOGINS or nl.startswith(".") or nl.endswith(".") or ".." in nl):
        raise Refused(2, f"@{nl} is outside the chat's username rule: 1 to 64 of a-z0-9._-, no dot at an end or doubled, "
                         f"not {', '.join(RESERVED_LOGINS)}")


def drop_names(conn: Connection, role: str, prefix: str = "", shared: bool = False) -> Tuple[str, str]:
    """The two logins of a prefix drop: ``(<prefix>-<role>, <role>)``. Refused(2) for ``shared``, a role named with its
    prefix (its name changes with the prefix: the single rename with ``--shared`` does that), a bare login outside the
    server's username rule or a reserved one."""
    if shared:
        raise Refused(2, "--shared and --drop-prefix do not go together: a shared bot has no prefix to drop")
    ol = bot_name(conn, role, False, "", prefix)
    if ol == role:
        raise Refused(2, f"the role {role} is named with its prefix: it loses its name with the prefix — "
                         f"`aimost bot rename {role} <bare name> --shared`, with its session ended")
    _check_login(role)
    return ol, role


def _record_path(old: str) -> Path:
    return paths.state_dir() / "rename" / f"{old}.json"


def _record(old: str, new: str) -> Optional[dict]:
    """The unfinished rename of ``old`` → ``new`` (written by ``_write_record``), if any."""
    try:
        r = json.loads(_record_path(old).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return r if isinstance(r, dict) and r.get("new") == new else None


def _write_record(conn: Connection, old: str, new: str, bot_id: str, kind: str = "") -> None:
    """The rename record: written before the first write of a run, removed after the last (``_drop_record``). A prefix
    drop has the role on both sides and ``kind`` "drop-prefix"."""
    p = _record_path(old)
    paths.private_dir(p.parent)
    rec = {"old": old, "new": new, "connection": conn["NAME"], "id": bot_id, "at": int(time.time())}
    if kind:
        rec["kind"] = kind
    _atomic_text(p, json.dumps(rec))


DROP_KIND = "drop-prefix"


def _unfinished_drop(role: str) -> bool:
    """Is a prefix drop of the role recorded and not finished?"""
    try:
        r = json.loads(_record_path(role).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(r, dict) and r.get("kind") == DROP_KIND


def _drop_record(old: str) -> None:
    p = _record_path(old)
    try:
        p.unlink()
        p.parent.rmdir()
    except OSError:
        pass


def _atomic_text(p: Path, text: str) -> None:
    """Replace a file by a temp file beside it, the mode kept (0600 when the file is new)."""
    try:
        mode = stat.S_IMODE(p.stat().st_mode)
    except OSError:
        mode = 0o600
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix="." + p.name + ".")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(tmp, mode)
        paths.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


INBOX_EXT = ("jsonl", "cursor", "mode", "mute", "follow", "held", "released")
MARK_EXT = ("chat", "peer", "owner-words", "owner-at")
UNITS = ("aimost-link.service", "aimost-dispatch.service")


def _local_files(conn: Connection, role: str) -> List[Tuple[str, Path]]:
    """What a role keeps on this machine as whole files, in the order of the spec's local half."""
    from . import activity
    ib, mk, st = paths.inbox_dir(), paths.marks_dir(), paths.state_dir()
    out = [("token file", token_path(conn, role))]
    out += [(f"inbox .{e}" if e != "jsonl" else "inbox log", ib / f"{role}.{e}") for e in INBOX_EXT]
    out += [(f"mark .{e}", mk / f"{role}.{e}") for e in MARK_EXT]
    out += [("confirmation records", mk / role),
            ("activity", activity.activity_dir() / f"{role}.json"), ("hours", st / "hours" / f"{role}.json"),
            ("asks", askstore.asks_dir() / f"{role}.jsonl"),
            ("bridge cursor", paths.link_state_dir() / f"{conn['NAME']}.{role}.json")]
    return out


def _sessions_has(conn: Connection, role: str) -> bool:
    try:
        return role in _sessions(connections.read_env(_conn_file(conn)))
    except OSError:
        return False


# the connection file: which keys name a role, and where in an entry the role stands
#   plain — the entry is the role; head — the role stands before the first separator; tail — after it
_ENV_KEYS = {"SESSIONS": ("plain", ","), "EXCLUDE": ("plain", ","), "RELAY": ("plain", ","),
             "CO_OWNERS": ("head:", ","), "CONFIRMERS": ("head:", ","), "HOURS": ("head:", ";"),
             "CHANNEL_OWNERS": ("tail:", ","), "BOT_SHARED": ("tail:", ","), "THREAD_ROUTE": ("head=", ","),
             "BOT_SERVICE": ("login", ",")}


def _is_pattern(s: str) -> bool:
    return any(c in s for c in "*?[")


def _env_rewrite(text: str, old: str, new: str, ol: str, nl: str) -> Tuple[str, List[Tuple[str, str, bool]]]:
    """The connection file's text with every entry that names ``old`` exactly rewritten in place (the login ``ol`` →
    ``nl`` in BOT_SERVICE), and the pattern entries — ``(key, entry, matches the new name)`` — left as they were."""
    import fnmatch
    out: List[str] = []
    pats: List[Tuple[str, str, bool]] = []
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        k, eq, v = body.partition("=")
        key = k.strip()
        if not eq or key.startswith("#") or key not in _ENV_KEYS:
            out.append(line)
            continue
        kind, sep = _ENV_KEYS[key]
        want, repl = (ol, nl) if kind == "login" else (old, new)
        pieces, changed = [], False
        for piece in v.split(sep):
            m = re.match(r"^(\s*)(.*?)(\s*)$", piece, re.S)
            lead, core, trail = m.group(1), m.group(2), m.group(3)
            role, a, b = core, "", ""
            if kind in ("head:", "head="):
                i = core.find(kind[-1])
                role, a, b = (core[:i].strip(), "", core[i:]) if i > 0 else ("", "", "")
            elif kind == "tail:":
                i = core.find(":")
                role, a, b = (core[i + 1:].strip(), core[:i + 1], "") if i >= 0 else ("", "", "")
            if role and " " not in role:
                if role == want:
                    core, changed = a + repl + b, True
                elif _is_pattern(role) and kind != "login" and not (key == "HOURS" and role == "*"):
                    pats.append((key, role, fnmatch.fnmatchcase(new, role)))
            pieces.append(lead + core + trail)
        if kind == "plain" or kind == "login":      # the new name already listed: one entry, in the old one's place
            seen_new = [i for i, p in enumerate(pieces) if p.strip() == repl]
            if changed and len(seen_new) > 1:
                keep = [i for i in seen_new if v.split(sep)[i].strip() == want][0]
                pieces = [p for i, p in enumerate(pieces) if i == keep or i not in seen_new]
        out.append(k + "=" + sep.join(pieces) + line[len(body):] if changed else line)
    return "".join(out), pats


def _conn_file(conn: Connection) -> Path:
    return paths.config_dir() / "connections" / f"{conn['NAME']}.env"


def _conn_rewrite(conn: Connection, change: Callable[[str], str]) -> bool:
    """``connections.rewrite`` of the connection's file: the text ``change`` works on is read under the lock. False when
    nothing changed or there is no file."""
    try:
        return connections.rewrite(_conn_file(conn), change)
    except FileNotFoundError:
        return False


def _conn_state(conn: Connection, old: str, new: str, ol: str, nl: str):
    """``(rewritten text or None when no entry names the role, pattern entries)``; ``(None, [])`` without the file."""
    try:
        text = _conn_file(conn).read_text(encoding="utf-8")
    except OSError:
        return None, []
    out, pats = _env_rewrite(text, old, new, ol, nl)
    return (out if out != text else None), pats


def _wake_writer():
    """``aimost wake``'s entry point, the registry's only writer; None on a bridge that has none."""
    try:
        from . import cli_wake, wake_registry  # noqa: F401
    except ImportError:
        return None
    return cli_wake.main


def _wake_entry(role: str):
    """``(entry or None, error or "")`` of the role in the wake registry, read as ``aimost wake show`` reads it."""
    from . import wake_registry as wr
    r = wr.load(paths.wake_list())
    if r.error:
        return None, r.error
    if role in r.unknown_field_entries:
        return None, f"the entry {role!r} has fields this bridge does not know — `aimost wake add` would drop them"
    return r.entries.get(role), ""


def _wake_move(old: str, new: str) -> str:
    entry, err = _wake_entry(old)
    if err:
        raise Refused(3, f"the wake list {paths.wake_list()}: {err}")
    if entry is None:
        return "not there"
    writer = _wake_writer()
    if writer is None:
        return (f"not touched: this bridge has no registry writer — the wake list {paths.wake_list()} names the role "
                f"`{old}`; edit it by hand")
    argv = ["add", new, "--adapter", str(entry.get("adapter") or "claude")]
    if entry.get("model"):
        argv += ["--model", str(entry["model"])]
    argv += [f"--args={a}" for a in entry.get("args") or []]
    argv += [f"--cmd={c}" for c in entry.get("cmd") or []]
    if entry.get("relaunch") not in (None, "", "warn"):
        argv += ["--relaunch", str(entry["relaunch"])]
    for step in (argv, ["rm", old]):          # add before remove: a stop between leaves both, never none
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            rc = writer(step)
        if rc != 0:
            raise Refused(3, f"`aimost wake {step[0]} {step[1]}` refused: {buf.getvalue().strip() or rc} — the old entry "
                             "stays; fix that and run the same command again")
    return "moved"


def _move(src: Path, dst: Path, merge: bool = False) -> str:
    """Rename ``src`` to ``dst``. Both there: an event log is appended to the new one, anything else is named and left."""
    if not (src.exists() or src.is_symlink()):
        return "not there"
    if dst.exists():
        if not merge:
            return f"left: {src} stays beside {dst} — merge by hand"
        data = src.read_bytes()
        with open(dst, "ab") as f:
            if dst.stat().st_size and not _ends_with_newline(dst):
                f.write(b"\n")
            f.write(data)
        src.unlink()
        return f"appended to {dst.name}"
    os.rename(str(src), str(dst))
    return "moved"


def _ends_with_newline(p: Path) -> bool:
    with open(p, "rb") as f:
        f.seek(-1, os.SEEK_END)
        return f.read(1) == b"\n"


def _rekey(p: Path, fn: Callable[[str], Optional[str]]) -> str:
    """The keys ``fn`` renames in a shared JSON object, by atomic replace; every other key keeps its place and value."""
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "not there"
    if not isinstance(d, dict):
        return "not there"
    out: dict = {}
    changed = False
    for k, v in d.items():
        nk = fn(k)
        if nk is None or nk == k:
            out[k] = v
        else:
            changed = True
            if nk not in d:
                out[nk] = v
    if not changed:
        return "not there"
    _atomic_text(p, json.dumps(out, ensure_ascii=False))
    return "moved"


def _inbox_moves(old: str, new: str, res: Dict[str, str]) -> None:
    """The inbox files move under the old inbox's flock (the one ``inbox`` takes to hand an event out)."""
    ib = paths.inbox_dir()
    lock = ib / f"{old}.lock"
    held, had_lock = None, lock.exists()
    if had_lock or any((ib / f"{old}.{e}").exists() for e in INBOX_EXT):
        held = open(lock, "a")
        oslock.flock(held, oslock.LOCK_EX)
    try:
        for e in INBOX_EXT:
            res["inbox log" if e == "jsonl" else f"inbox .{e}"] = _move(ib / f"{old}.{e}", ib / f"{new}.{e}", e == "jsonl")
        mode = ib / ".modes" / old
        res["inbox mode cache"] = "removed" if mode.exists() else "not there"
        if mode.exists():
            mode.unlink()
    finally:
        if held:
            oslock.flock(held, oslock.LOCK_UN)
            held.close()
    res["inbox lock"] = "removed" if had_lock or lock.exists() and held else "not there"
    if lock.exists():
        lock.unlink()


def _activity_move(src: Path, dst: Path, old: str, new: str) -> str:
    if not src.exists():
        return "not there"
    if dst.exists():
        return f"left: {src} stays beside {dst} — merge by hand"
    try:
        d = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = None
    if isinstance(d, dict) and d.get("name") == old:
        d["name"] = new
        _atomic_text(src, json.dumps(d, ensure_ascii=False))      # in place first: a stop after it leaves one coherent file
    os.rename(str(src), str(dst))
    return "moved"


def _plan_items(conn: Connection, role: str, ol: str = "", nl: str = "") -> List[Tuple[str, bool]]:
    """``(item, present)`` in the order of the spec's local half."""
    from . import activity
    files = dict(_local_files(conn, role))
    ib, ad = paths.inbox_dir(), activity.activity_dir()
    cn = conn["NAME"]
    rewritten, _ = _conn_state(conn, role, role + "\0", ol or role, (ol or role) + "\0")
    wake, _err = _wake_entry(role)
    out = [("token file", files["token file"].exists()), ("connection file entries", rewritten is not None),
           ("wake registry entry", wake is not None)]
    out += [(l, files[l].exists()) for l in ("inbox log", "inbox .cursor", "inbox .mode", "inbox .mute", "inbox .follow",
                                             "inbox .held", "inbox .released")]
    out += [("inbox lock", (ib / f"{role}.lock").exists()), ("inbox mode cache", (ib / ".modes" / role).exists()),
            ("wake-failures.json keys", _rekey_present(ib / "wake-failures.json", _wf_key(role, role + "\0")))]
    out += [(l, files[l].exists()) for l in ("mark .chat", "mark .peer", "mark .owner-words", "mark .owner-at",
                                             "confirmation records", "activity")]
    out += [("activity/status.json keys", _rekey_present(ad / "status.json", _role_key(cn, role, role + "\0"))),
            ("activity/waiting.json keys", _rekey_present(ad / "waiting.json", _role_key(cn, role, role + "\0")))]
    out += [(l, files[l].exists()) for l in ("hours", "asks", "bridge cursor")]
    return out


def _wf_key(old: str, new: str) -> Callable[[str], Optional[str]]:
    from . import adapters
    kinds = ("internal", "cmd", "-p", "resume", adapters.KIND)
    return lambda k: new + k[len(old):] if any(k == old + x for x in kinds) else None


def _role_key(cn: str, old: str, new: str) -> Callable[[str], Optional[str]]:
    return lambda k: new if k == old else (f"{cn}:{new}" if k == f"{cn}:{old}" else None)


def _rekey_present(p: Path, fn: Callable[[str], Optional[str]]) -> bool:
    try:
        d = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(d, dict) and any(fn(k) not in (None, k) for k in d)


def local_state(conn: Connection, role: str) -> List[Tuple[str, bool]]:
    """(item, present) for every local item of the role — the plan and the "is anything here" test."""
    return _plan_items(conn, role, "", "")


def rename_local(conn: Connection, old: str, new: str, apply: bool = False, ol: str = "", nl: str = "") -> List[Tuple[str, str]]:
    """The local half: ``(item, state)`` in the order of the spec. Without ``apply`` the state is "will move" / "not
    there" and nothing is touched. With it every step checks presence first and reports "moved" or "not there" (a step
    that cannot finish raises; the caller keeps the rename record, so the same command resumes). The caller stops and
    starts the units (``_local_half``)."""
    ol = ol or old
    _, pats = _conn_state(conn, old, new, ol, nl or new)
    notes = [("connection file pattern", f"{k}: `{e}` {'matches' if m else 'does not match'} the new name — not rewritten")
             for k, e, m in pats]
    plan = _plan_items(conn, old, ol, nl or new)
    if not apply:
        wr_note = "" if _wake_writer() else " (no registry writer: the wake list will be named, not touched)"
        return [(label, ("will move" + (wr_note if label == "wake registry entry" else "")) if present else "not there")
                for label, present in plan] + notes
    from . import activity
    res: Dict[str, str] = {}
    files = dict(_local_files(conn, old))
    newf = dict(_local_files(conn, new))
    res["token file"] = _move(files["token file"], newf["token file"])
    rewritten = _conn_rewrite(conn, lambda text: _env_rewrite(text, old, new, ol, nl or new)[0])
    res["connection file entries"] = "moved" if rewritten else "not there"
    res["wake registry entry"] = _wake_move(old, new)
    ib, ad, cn = paths.inbox_dir(), activity.activity_dir(), conn["NAME"]
    _inbox_moves(old, new, res)
    res["wake-failures.json keys"] = _rekey(ib / "wake-failures.json", _wf_key(old, new))
    for e in MARK_EXT:
        res[f"mark .{e}"] = _move(files[f"mark .{e}"], newf[f"mark .{e}"])
    res["confirmation records"] = _move(files["confirmation records"], newf["confirmation records"])
    res["activity"] = _activity_move(files["activity"], newf["activity"], old, new)
    res["activity/status.json keys"] = _rekey(ad / "status.json", _role_key(cn, old, new))
    res["activity/waiting.json keys"] = _rekey(ad / "waiting.json", _role_key(cn, old, new))
    res["hours"] = _move(files["hours"], newf["hours"])
    res["asks"] = _move(files["asks"], newf["asks"], merge=True)
    res["bridge cursor"] = _move(files["bridge cursor"], newf["bridge cursor"])
    return [(label, res.get(label, "not there")) for label, _ in plan] + notes


def _unit_active(unit: str) -> bool:
    if os.environ.get("AIMOST_NO_RESTART"):
        return False
    from . import install
    try:
        return subprocess.run([install.systemctl(), "--user", "is-active", "-q", unit], capture_output=True,
                              timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _unit_ctl(action: str, unit: str) -> None:
    from . import install
    try:
        r = subprocess.run([install.systemctl(), "--user", action, unit], capture_output=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise OSError(f"systemctl --user {action} {unit}: {e}")
    if r.returncode != 0:
        raise OSError(f"systemctl --user {action} {unit} exited {r.returncode}")


def _local_half(conn: Connection, old: str, new: str, ol: str, nl: str) -> Tuple[List[Tuple[str, str]], List[str]]:
    """Stop the units that are active, move the state, start exactly those again — also when a step fails.
    Returns the items and the warnings (a unit that did not start)."""
    return _with_units(lambda: rename_local(conn, old, new, True, ol, nl), [])


def _with_units(work: Callable[[], object], default: object):
    """Run ``work`` with the active units stopped once and started again after it, also when it fails. → (its result,
    the warnings — a unit that did not start)."""
    active = [u for u in UNITS if _unit_active(u)]
    warn: List[str] = []
    items = default
    try:
        try:
            for u in active:
                _unit_ctl("stop", u)
            items = work()
        finally:
            for u in active:
                try:
                    _unit_ctl("start", u)
                except OSError as e:
                    warn.append(f"{u} did not start ({e}) — run `systemctl --user start {u}`")
    except Refused as e:
        raise Refused(e.code, str(e) + "".join("; " + w for w in warn))
    except OSError as e:
        raise Refused(3, f"a local step failed: {e}; the rename record stays — run the same command again to finish"
                         + "".join("; " + w for w in warn))
    return items, warn


def _live_refusal(old: str, new: str) -> None:
    """Exit 8: a live session named either way, an active ``services`` unit of the role, or a view that does not answer."""
    from . import dispatch, services
    agents = dispatch.agents_list()
    if agents is None:
        raise Refused(8, "`claude agents --json` does not answer — cannot tell whether a session of the role is live; "
                         "end it, then retry")
    for r in (old, new):
        if dispatch.live(agents, r):
            raise Refused(8, f"a session named {r} is live — end it first: its hooks would recreate files under the old name")
    for r, (mgr, unit) in services.served().items():
        if r in (old, new) and services.active(mgr, unit):
            raise Refused(8, f"the service {unit} of {r} is active — stop it first")


def _collision(conn: Connection, old: str, new: str, server_old: bool = True) -> None:
    """Refused before any write: files of the new name that no unfinished rename explains, while the server still
    answers the old login (a rename done by hand, or another bot's files) — after the server half the new files are the
    rename's own, and an old-name file beside one is a stray (``rename_local`` appends or names it)."""
    if _record(old, new) or not server_old:
        return
    held = [label for label, p in _local_files(conn, new) if p.exists()]
    if _sessions_has(conn, new):
        held.append("SESSIONS entry")
    if _wake_entry(new)[0] is not None:
        held.append("wake registry entry")
    if held:
        raise Refused(9, f"local state under the new name {new} that no unfinished rename explains: " + ", ".join(held))


def _taken_by(api: Api, login: str) -> Optional[str]:
    u = _get(api, f"/users/username/{login}")
    if not u:
        return None
    return ("a bot" if u.get("is_bot") else "a person") + (" (deactivated or disabled)" if u.get("delete_at") else "")


def _allowed_owners(conn: Connection, api: Api) -> set:
    me = api("GET", "/users/me") or {}
    owner_login = conn.get("OWNER", "")
    ou = _get(api, f"/users/username/{owner_login}") if owner_login else None
    return {me.get("id")} | ({ou["id"]} if ou else set())


def _own_token_answers(conn: Connection, old: str, new: str, login: str) -> bool:
    """Is the rename already done on the server — does the OLD role's token file on this machine answer ``login``? The
    only proof (without a record) that a live bot under the new name is this role's, not another role's. The old file
    stays until the local half moves it, and a crash after the move leaves the record. The new role's file is no proof,
    not even when nothing of the old role is left on this machine: the connection file's entries and the shared files'
    keys that name the old role would move onto a live role. So a rerun of a finished rename without its record is
    refused (10)."""
    p = token_path(conn, old)
    tok = p.read_text().strip() if p.is_file() else ""
    if not tok:
        return False
    try:
        return _me(conn, tok) == login
    except (HTTPError, OSError):
        return False


def _server_checks(conn: Connection, api: Api, old: str, new: str, ol: str, nl: str, drop: bool = False) -> dict:
    """The checks that read the server; Refused(4, 7, 10). Reads only. ``resume`` — the bot already answers the new
    login (a rename finished on the server by an earlier run or by the press): the patch is skipped. For a ``drop`` only
    the record proves it: the role's token answers the bare login also when the bot always was bare."""
    owner_login = conn.get("OWNER", "")
    foreign = (f"neither {owner_login or 'the connection OWNER'} nor the holder of the admin token — "
               "not renaming someone else's bot")
    u = _get(api, f"/users/username/{ol}")
    if not u:
        n = _get(api, f"/users/username/{nl}")
        if n and n.get("is_bot") and (_record(old, new) if drop else (_record(old, new) or _own_token_answers(conn, old, new, nl))):
            b = api("GET", f"/bots/{n['id']}?include_deleted=true") or {}
            if b.get("owner_id") not in _allowed_owners(conn, api):
                raise Refused(7, f"@{nl}'s owner is {foreign}")
            return {"id": n["id"], "bot": b, "resume": True}
        if drop and n and n.get("is_bot"):
            raise Refused(10, f"@{nl} already answers the bare login and no unfinished drop of {old} is recorded — "
                              "already bare, nothing to drop")
        raise Refused(10, f"@{ol} is not in the chat" + (f" and neither is a bot @{nl}" if _record(old, new) else "") +
                          " — no bot to rename")
    if not u.get("is_bot"):
        raise Refused(4, f"@{ol} is a person's account — a person is never renamed here")
    b = api("GET", f"/bots/{u['id']}?include_deleted=true") or {}
    if b.get("owner_id") not in _allowed_owners(conn, api):
        raise Refused(7, f"@{ol}'s owner is {foreign}")
    if b.get("delete_at"):
        raise Refused(10, f"@{ol} is disabled — enable it first (`aimost bot add <role> --enable`)")
    return {"id": u["id"], "bot": b, "resume": False}


def _open_counts(conn: Connection, role: str) -> Tuple[int, int]:
    asks = len(askstore.open_asks(role))
    conf = 0
    d = paths.marks_dir() / role
    for f in (sorted(d.glob("*.json")) if d.is_dir() else []):
        try:
            if not json.loads(f.read_text(encoding="utf-8")).get("used"):
                conf += 1
        except (OSError, ValueError):
            pass
    return asks, conf


def _word_lines(p: Path, role: str) -> List[str]:
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    rx = re.compile(r"(?<![\w-])" + re.escape(role) + r"(?![\w-])")
    return [f"{p}:{i}: {ln.strip()}" for i, ln in enumerate(lines, 1) if not ln.strip().startswith("#") and rx.search(ln)]


def rename_residue(conn: Connection, old: str, new: str, ol: str, nl: str, here: bool,
                   description: str = "", flags: str = "") -> List[str]:
    """What the CLI does not change — each with its exact command."""
    out = [f"give the role's session the new name: `/rename {new}` in the resumed session, or start it with `claude -n {new}`"
           " (a launcher that sets AIMOST_ROLE or a name — edit it)"]
    cfg = paths.config_dir()
    for p in (cfg / "connections" / f"{conn['NAME']}.routes", cfg / "services"):
        for ln in _word_lines(p, old):
            out.append(f"line naming the role, change `{old}` to `{new}`: {ln}")
    env = cfg / "connections" / f"{conn['NAME']}.env"
    pats = []
    try:
        for ln in env.read_text(encoding="utf-8").splitlines():
            k, _, v = ln.partition("=")
            if k.strip() in ("EXCLUDE", "RELAY", "CO_OWNERS", "CONFIRMERS", "HOURS", "CHANNEL_OWNERS", "BOT_SHARED",
                             "THREAD_ROUTE") and any(c in v for c in "*?["):
                pats.append(k.strip())
    except OSError:
        pass
    if pats:
        out.append("pattern entries of the connection file are not rewritten — check whether they still match: "
                   + ", ".join(pats))
    out.append("the bot's description" + (f" names the old role `{old}` — rewrite it" if old in description else
                                           f" — if it names the old role `{old}`, rewrite it"))
    out.append(f"the edge's settings that name the old login `{ol}` (EDGE_CHANNEL_OWNERS) — "
               "for the edge's admin")
    out.append("the agent directory shows the new login from its next publication (the edge republishes it after a bot action; a directory kept by hand — `aimost agents publish --channel <channel>`)")
    if not here:
        out.append(f"nothing of the role is on this machine: on the owner's machine run "
                   f"`aimost bot rename {old} {new}{flags} --local --apply`")
    return out


def _me(conn: Connection, token: str) -> str:
    from . import mattermost
    return mattermost.api(conn, "GET", "/users/me", token=token)["username"]


def _own_token(conn: Connection, old: str, new: str) -> Optional[str]:
    """The role's own token: the old file, or the new one only while the rename record says the token file was moved
    by this rename — without it the new role's token is no proof of anything about the old role (a live role's)."""
    for r in (old, new) if _record(old, new) else (old,):
        p = token_path(conn, r)
        if p.is_file() and p.read_text().strip():
            return p.read_text().strip()
    return None


def _render_items(items: List[Tuple[str, str]]) -> List[str]:
    return [f"  {label}: {state}" for label, state in items]


def _patch_login(api: Api, bot_id: str, bot: dict, ol: str, nl: str) -> bool:
    """Rename the bot in place and read again: True only when the id answers ``nl`` and ``ol`` is not found. The display
    name follows only when it equals the old login; the description is never sent."""
    body = {"username": nl}
    if (bot.get("display_name") or "") == ol:
        body["display_name"] = nl
    try:
        api("PUT", f"/bots/{bot_id}", body)
    except HTTPError:
        pass      # a 400 can have written (the server lower-cases): only the read-back decides
    return (api("GET", f"/users/{bot_id}") or {}).get("username") == nl and not _get(api, f"/users/username/{ol}")


def _refuse_unfinished_drop(*roles: str) -> None:
    for r in roles:
        if _unfinished_drop(r):
            raise Refused(9, f"a prefix drop of {r} is unfinished — finish it first: `aimost bot rename {r} "
                             "--drop-prefix --apply` (the same command)")


def rename(conn: Connection, api: Optional[Api], old: str, new: str, shared: bool = False, prefix: str = "",
           apply: bool = False, local: bool = False) -> str:
    """Plan (no ``apply``: nothing written, nothing sent) or do a rename; returns the text to print. Raises Refused.
    ``api`` is a token that may read the server (the admin's, with ``apply`` also write); with ``local`` it is not used —
    the role's own token proves the server half. The order: checks; the rename record; the server half; the units
    stopped; the local half; the units started; the record removed (``_local_half``, status spec)."""
    ol, nl = rename_names(conn, old, new, shared, prefix)
    _refuse_unfinished_drop(old, new)
    info: dict = {"id": "", "bot": {}, "resume": False}
    if api is not None and not local:
        info = _server_checks(conn, api, old, new, ol, nl)
    _live_refusal(old, new)
    server_old = api is not None and not local and not info["resume"]
    taken = _taken_by(api, nl) if server_old else None
    if taken:
        raise Refused(9, f"@{nl} is already held by {taken} — choose another name")
    _collision(conn, old, new, server_old)

    todo = any(present for _, present in local_state(conn, old))
    desc = (info["bot"] or {}).get("description") or ""
    flags = (" --shared" if shared else "") + (f" --prefix {prefix}" if prefix else "")
    resid = rename_residue(conn, old, new, ol, nl, todo, desc, flags)
    if not apply:
        asks, conf = _open_counts(conn, old)
        out = [f"plan: @{ol} → @{nl} (role {old} → {new}); nothing is written and nothing is sent",
               ("server: the bot is patched in place — same id, tokens, posts, channels, owner"
                if not local else "server: not touched (--local)")]
        if not local and api is None:
            out[-1] += " (not asked: no token to read with)"
        out += ["local items:"] + _render_items(rename_local(conn, old, new, False, ol, nl))
        out.append(f"open questions: {asks}, unconsumed confirmations: {conf}" +
                   (" — answers to them go to the old name, settle them first" if asks or conf else ""))
        out += ["residue:"] + [f"  - {r}" for r in resid]
        out.append("run it with --apply")
        return "\n".join(out)

    def finish(head: str, check: bool = False) -> str:
        if todo and _record(old, new) is None:
            _write_record(conn, old, new, info["id"])
        if todo:
            items, warn = _local_half(conn, old, new, ol, nl)
        else:
            items, warn = rename_local(conn, old, new, True, ol, nl), []     # nothing here: no unit is stopped for it
        note = ""
        tok = _own_token(conn, old, new) if check else None         # the record still stands: the file has moved
        _drop_record(old)
        if tok:
            try:
                note = f"checked: the role's token answers @{_me(conn, tok)}"
            except (HTTPError, OSError) as e:
                note = f"the role's token does not answer: {e}"
        return "\n".join([head] + _render_items(items) + ([note] if note else []) +
                          [f"WARNING: {w}" for w in warn] + ["residue:"] + [f"  - {r}" for r in resid])

    if local:
        tok = _own_token(conn, old, new)
        if tok is None:
            return (f"{old}: no token file on this machine — nothing to move here; on the owner's machine run "
                    f"`aimost bot rename {old} {new}{flags} --local --apply`")
        try:
            me = _me(conn, tok)
        except HTTPError as e:
            raise Refused(3, f"the role's own token does not answer ({e.code}) — the server half is not proven; "
                             "the local state stays")
        except OSError as e:
            raise Refused(3, f"the chat cannot be asked ({type(e).__name__}) — the local state stays")
        if me != nl:
            raise Refused(3, f"the role's own token still answers @{me}, not @{nl} — the server half is not done "
                             "(wait for the press); the local state stays")
        return finish(f"{old} → {new}: the chat answers @{nl}; local half")

    # the server half, with the admin token
    if info["resume"]:
        head = f"{old} → {new}: @{nl} already, same id; local half"
    else:
        made = _record(old, new) is None
        if made:
            _write_record(conn, old, new, info["id"])       # before the first write
        if not _patch_login(api, info["id"], info["bot"], ol, nl):
            if made:
                _drop_record(old)
            raise Refused(3, f"the chat did not rename @{ol} to @{nl} (read back: not done) — nothing local moved")
        head = f"{old} → {new}: @{ol} is now @{nl}, same id; local half"
    return finish(head, True)


# ── the prefix drop: ``aimost bot rename <role> --drop-prefix`` ─────────────────────────────────────────────────────────
def _drop_env(conn: Connection, ol: str, nl: str) -> Optional[str]:
    """The connection file's text with the bot's login ``ol`` → ``nl`` where ``BOT_SERVICE`` names it, or None when no
    entry does (or there is no file). No role name is rewritten: the role does not change."""
    try:
        text = _conn_file(conn).read_text(encoding="utf-8")
    except OSError:
        return None
    out, _ = _env_rewrite(text, "\0", "\0", ol, nl)
    return out if out != text else None


def _drop_env_write(conn: Connection, ol: str, nl: str) -> bool:
    """Write what ``_drop_env`` plans, computed again from the file as it is under the lock. False — nothing to change."""
    return _conn_rewrite(conn, lambda text: _env_rewrite(text, "\0", "\0", ol, nl)[0])


def drop_residue(conn: Connection, role: str, ol: str, nl: str, here: bool, prefix: str = "", description: str = "") -> List[str]:
    """What the CLI does not change — each with its exact command."""
    pf = f" --prefix {prefix}" if prefix else ""
    out = [f"later `aimost bot rm {role} --shared` and `aimost bot rename {role} <new name> --shared`: the rule "
           f"`<prefix>-<role>` no longer finds this bot",
           "the agent directory shows the bot as \"shared\" — it reads the owner from the prefix (the edge republishes it after a bot action; a directory kept by hand — `aimost agents publish --channel <channel>`)",
           f"the edge's settings that name the old login `{ol}` (EDGE_CHANNEL_OWNERS) — for the edge's admin",
           "the bot's description" + (f" names the prefix — rewrite it" if ol in description else
                                      f" — if it names the prefix `{ol}`, rewrite it"),
           "a bridge not run by the user units (started by hand) learns the new login only at its next start — restart it"]
    if not here:
        out.append(f"nothing of the role is on this machine: on the owner's machine run "
                   f"`aimost bot rename {role} --drop-prefix{pf} --local --apply`")
    return out


def refuse_other_record(role: str) -> None:
    """Refused(9) when a record of a rename of the role stands: a drop never overwrites or removes it."""
    if _record_path(role).exists() and not _unfinished_drop(role):
        raise Refused(9, f"a rename of {role} is unfinished — finish it first (the same command)")


def drop_prefix(conn: Connection, api: Optional[Api], role: str, prefix: str = "", apply: bool = False,
                local: bool = False) -> str:
    """Plan (no ``apply``: nothing written, nothing sent) or do a prefix drop: the role's bot ``<prefix>-<role>`` becomes
    ``<role>``, the role's name and files stay. The order: checks; the record; the server half; the units stopped; the
    connection file's login rewritten; the units started; the record removed. Raises Refused. ``api`` and ``local`` as
    in ``rename``. No live-session refusal: nothing keyed by the role's name moves."""
    ol, nl = drop_names(conn, role, prefix)
    info: dict = {"id": "", "bot": {}, "resume": False}
    if not local:
        refuse_other_record(role)
    if api is not None and not local:
        info = _server_checks(conn, api, role, role, ol, nl, drop=True)
        if not info["resume"]:
            taken = _taken_by(api, nl)
            if taken:
                raise Refused(9, f"@{nl} is already held by {taken} — it cannot be the bare login of this bot")
    here = token_path(conn, role).is_file()
    desc = (info["bot"] or {}).get("description") or ""
    resid = drop_residue(conn, role, ol, nl, here, prefix, desc)
    env_new = _drop_env(conn, ol, nl)
    if not apply:
        out = [f"plan: @{ol} → @{nl} (role {role} unchanged); nothing is written and nothing is sent",
               ("server: the bot is patched in place — same id, tokens, posts, channels, owner"
                if not local else "server: not touched (--local)")]
        if not local and api is None:
            out[-1] += " (not asked: no token to read with)"
        out += ["local:", f"  connection file BOT_SERVICE: {'will change' if env_new is not None else 'not there'}",
                "  restart: " + ", ".join(UNITS) + " (those that are active)",
                "  no file moves: the token file, SESSIONS and the files keyed by the role keep their place",
                "what a drop changes for others:",
                f"  - a mention of @{ol} reaches nobody afterwards (old posts keep the text); until the bridge restarted "
                f"it still routes @{ol} and not @{nl}",
                "  - the agent directory shows the bot as \"shared\" from its next publication; the owner stays the owner",
                f"  - when it is the owner's last live bot under a claimed prefix, the prefix is released at once"]
        out += ["residue:"] + [f"  - {r}" for r in resid] + ["run it with --apply"]
        return "\n".join(out)

    def finish(head: str, check: bool) -> str:
        def work():
            return [("connection file BOT_SERVICE", "changed" if _drop_env_write(conn, ol, nl) else "not there")]
        items, warn = _with_units(work, [])
        note = ""
        tok = _own_token(conn, role, role) if check else None
        if _unfinished_drop(role):          # a record of an unfinished rename of the role is not this run's to remove
            _drop_record(role)
        if tok:
            try:
                note = f"checked: the role's token answers @{_me(conn, tok)}"
            except (HTTPError, OSError) as e:
                note = f"the role's token does not answer: {e}"
        return "\n".join([head] + _render_items(items) + ["bridge units restarted (those that were active)"] +
                          ([note] if note else []) + [f"WARNING: {w}" for w in warn] + ["residue:"] +
                          [f"  - {r}" for r in resid])

    if local:
        tok = _own_token(conn, role, role)
        if tok is None:
            return (f"{role}: no token file on this machine — nothing to restart here; on the owner's machine run "
                    f"`aimost bot rename {role} --drop-prefix{' --prefix ' + prefix if prefix else ''} --local --apply`")
        try:
            me = _me(conn, tok)
        except HTTPError as e:
            raise Refused(3, f"the role's own token does not answer ({e.code}) — the server half is not proven; "
                             "nothing local changes")
        except OSError as e:
            raise Refused(3, f"the chat cannot be asked ({type(e).__name__}) — nothing local changes")
        if me != nl:
            raise Refused(3, f"the role's own token still answers @{me}, not @{nl} — the server half is not done "
                             "(wait for the press); nothing local changes")
        return finish(f"{role}: the chat answers @{nl}; local half", False)

    if info["resume"]:
        head = f"{role}: @{nl} already, same id; local half"
    else:
        made = not _unfinished_drop(role)
        if made:
            _write_record(conn, role, role, info["id"], DROP_KIND)       # before the first write
        if not _patch_login(api, info["id"], info["bot"], ol, nl):
            if made:
                _drop_record(role)
            raise Refused(3, f"the chat did not rename @{ol} to @{nl} (read back: not done) — nothing local changed")
        head = f"{role}: @{ol} is now @{nl}, same id; local half"
    return finish(head, True)


# ── the prefix rename: ``aimost bot rename --all <old prefix> <new prefix>`` ─────────────────────────────────────────────
def _batch_path(old: str) -> Path:
    return paths.state_dir() / "rename" / f"prefix-{old}.json"


def _batch_record(old: str, new: str) -> Optional[dict]:
    """The unfinished batch ``old`` → ``new`` (pairs with bot ids, the owner), if any."""
    try:
        r = json.loads(_batch_path(old).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return r if isinstance(r, dict) and r.get("new") == new and isinstance(r.get("pairs"), list) else None


def _write_batch_record(conn: Connection, old: str, new: str, owner: str, owner_id: str, gone: bool, pairs: List[dict]) -> None:
    p = _batch_path(old)
    paths.private_dir(p.parent)
    _atomic_text(p, json.dumps({"old": old, "new": new, "connection": conn["NAME"], "owner": owner, "owner_id": owner_id,
                                "owner_gone": gone, "pairs": pairs, "at": int(time.time())}))


def _drop_batch_record(old: str) -> None:
    try:
        _batch_path(old).unlink()
        _batch_path(old).parent.rmdir()
    except OSError:
        pass


def _login_answers(conn: Connection, token: str, login: str) -> bool:
    """Does the chat know this login? Read with the role's own token (any user may read a user by login)."""
    from . import mattermost
    try:
        mattermost.api(conn, "GET", f"/users/username/{login}", token=token)
        return True
    except HTTPError as e:
        if e.code == 404:
            return False
        raise


@contextlib.contextmanager
def _batch_lock(old: str):
    """The batch's write half runs under one lock per old prefix on this machine; a second run is refused, not queued."""
    p = _batch_path(old).with_suffix(".lock")
    paths.private_dir(p.parent)
    fd = os.open(p, os.O_CREAT | os.O_RDWR, 0o600)
    try:
        oslock.flock(fd, oslock.LOCK_EX | oslock.LOCK_NB)
    except OSError:
        os.close(fd)
        raise Refused(1, f"another run of the prefix rename `{old}` is under way on this machine — wait for it, "
                         "then run the same command again if it is not finished")
    try:
        yield
    finally:
        os.close(fd)           # the flock dies with the descriptor; the file stays — an unlink would let a waiter lock a dead inode


def _batch_owner(conn: Connection, api: Optional[Api], new: str) -> Tuple[str, str, bool]:
    """``(login, id, login changed)`` of the person whose bots move: ``OWNER`` of the connection while it answers on the
    server, else the person ``new`` names (the login changed). Without a token to read with: ``OWNER``, no id."""
    owner = conn.get("OWNER", "")
    if api is None:
        if not owner:
            raise Refused(2, f"connection {conn['NAME']} has no OWNER — cannot tell whose bots these are")
        return owner, "", False
    u = _get(api, f"/users/username/{owner}") if owner else None
    if u and not u.get("is_bot"):
        return owner, u["id"], False
    n = _get(api, f"/users/username/{new}")
    if n and not n.get("is_bot"):
        from .linkctx import remembered_owner
        known = {(api("GET", "/users/me") or {}).get("id"), remembered_owner(conn)} - {"", None}
        if n["id"] not in known:
            raise Refused(7, f"@{new} is neither the holder of the admin token nor the person this connection's bridge "
                             f"knew as @{owner or 'OWNER'} — not moving someone else's bots (`--owner-id` names the owner)")
        return new, n["id"], True
    raise Refused(2, f"neither OWNER {owner or '(unset)'} nor @{new} is a person on the server — cannot tell whose bots "
                     "these are")


def owner_by_id(conn: Connection, api: Optional[Api], owner_id: str, new: str) -> Tuple[str, str]:
    """``(login, id)`` of the person ``owner_id`` names, for ``rename --all --owner-id`` (the bridge found the owner by id
    after a login change). Refused unless the server answers that id with a person who is the connection's ``OWNER`` or
    holds the login ``new`` — never another person's bots."""
    if api is None:
        raise Refused(2, "--owner-id needs a token to check the id with — none on this machine")
    u = _get(api, f"/users/{owner_id}") if re.fullmatch(r"[A-Za-z0-9_-]{1,64}", owner_id) else None
    if u and u.get("id") != owner_id:     # `me` answers the token holder, never an id
        u = None
    if not u or u.get("is_bot") or not u.get("username"):
        raise Refused(2, f"--owner-id {owner_id}: no person with that id on the server")
    if u["username"] not in (conn.get("OWNER", ""), new):
        raise Refused(2, f"--owner-id {owner_id} is @{u['username']} — neither the connection's OWNER nor @{new}")
    return u["username"], u["id"]


def _longer_prefixes(conn: Connection, old: str, owner_login: str) -> List[str]:
    """Prefixes longer than ``old`` that the owner also holds, as far as this side knows: their login and the
    ``BOT_OWNERS`` prefixes that belong to them."""
    found = {owner_login, conn.get("OWNER", "")}
    for x in str(conn.get("BOT_OWNERS", "")).replace(" ", "").split(","):
        p, _, login = x.partition(":")
        if p and login in (owner_login, conn.get("OWNER", "")):
            found.add(p)
    return sorted(x for x in found if x and x.startswith(old + "-"))


def _read_batch(conn: Connection, api: Api, old: str, new: str, owner_id: str, owner_login: str):
    """``(pairs, stay, under_new)`` from ``GET /bots?include_deleted=true`` page by page: every bot of the owner, enabled or
    disabled, named ``<old>-…``, but not under a longer held prefix; ``stay`` — why a bot under ``<old>-`` is left;
    ``under_new`` — the bots already under ``<new>-``."""
    bots: List[dict] = []
    page = 0
    while True:
        chunk = api("GET", f"/bots?include_deleted=true&page={page}&per_page=200") or []
        bots += [b for b in chunk if isinstance(b, dict)]
        if len(chunk) < 200:
            break
        page += 1
    longer = _longer_prefixes(conn, old, owner_login)
    pairs, stay, under_new = [], [], []
    for b in sorted(bots, key=lambda b: b.get("username") or ""):
        login = b.get("username") or ""
        if login.startswith(new + "-"):
            under_new.append(b)
        if not login.startswith(old + "-"):
            continue
        if b.get("owner_id") != owner_id:
            stay.append(f"@{login} — not @{owner_login}'s")
        elif any(login.startswith(x + "-") for x in longer):
            stay.append(f"@{login} — under a longer prefix the owner also holds")
        else:
            pairs.append({"id": b.get("user_id") or "", "old": login, "new": new + login[len(old):],
                          "disabled": bool(b.get("delete_at")), "display": b.get("display_name")})
    return pairs, stay, under_new


def _local_role_pairs(conn: Connection, old: str, new: str) -> List[dict]:
    """The pairs this machine can name without listing bots: the roles whose own token answers a login under ``<old>-``
    (``GET /users/me``; a revoked token — a retired bot's — says nothing), but not under a longer held prefix."""
    from . import mattermost
    longer = _longer_prefixes(conn, old, conn.get("OWNER", ""))
    d = paths.config_dir() / "bots" / conn["NAME"]
    out = []
    for f in sorted(d.iterdir()) if d.is_dir() else []:
        tok = f.read_text().strip() if f.is_file() else ""
        if not tok:
            continue
        try:
            me = mattermost.api(conn, "GET", "/users/me", token=tok)
        except HTTPError as e:
            if e.code in (401, 403):
                continue
            raise
        login = me.get("username") or ""
        if login.startswith(old + "-") and not any(login.startswith(x + "-") for x in longer):
            out.append({"id": me.get("id") or "", "old": login, "new": new + login[len(old):], "disabled": False,
                        "display": None})
    return sorted(out, key=lambda p: p["old"])


def _role_here(conn: Connection, role: str) -> bool:
    return token_path(conn, role).exists() or _sessions_has(conn, role) or any(p for _, p in local_state(conn, role))


def _mark(p: dict) -> str:
    return " (disabled — stays disabled)" if p.get("disabled") else ""


def _prefix_env(text: str, old: str, new: str, logins: Dict[str, str], gone: bool) -> Tuple[str, List[Tuple[str, bool]]]:
    """The connection file with the batch's logins in ``BOT_SERVICE``, the ``<old>:`` entries of ``BOT_OWNERS`` (and their
    login when the owner's login changed) and ``OWNER`` (only when it no longer answers) rewritten in place."""
    out: List[str] = []
    hit = {"BOT_SERVICE": False, "BOT_OWNERS": False, "OWNER": False}
    for line in text.splitlines(keepends=True):
        body = line.rstrip("\r\n")
        k, eq, v = body.partition("=")
        key = k.strip()
        if not eq or key not in hit:
            out.append(line)
            continue
        if key == "OWNER":
            if v.strip() == old and gone:
                out.append(k + "=" + v.replace(old, new, 1) + line[len(body):])
                hit[key] = True
            else:
                out.append(line)
            continue
        pieces = []
        for piece in v.split(","):
            core = piece.strip()
            if key == "BOT_SERVICE" and core in logins:
                piece = piece.replace(core, logins[core], 1)
                hit[key] = True
            elif key == "BOT_OWNERS":
                pre, colon, login = core.partition(":")
                if colon and pre == old:
                    piece = piece.replace(core, new + ":" + (new if gone and login == old else login), 1)
                    hit[key] = True
            pieces.append(piece)
        out.append(k + "=" + ",".join(pieces) + line[len(body):])
    return "".join(out), list(hit.items())


def _batch_local(conn: Connection, old: str, new: str, pairs: List[dict], gone: bool, apply: bool):
    """The one local half of a batch (status spec): for each role named with its prefix the local half of a single rename,
    then the connection's logins, once. → ``(lines, changing roles, staying roles)``; without ``apply`` nothing is
    written. Called with the units stopped once (``_with_units``)."""
    changing = [(p["old"], p["new"]) for p in pairs if _role_here(conn, p["old"])]
    staying = [(p["old"][len(old) + 1:], p) for p in pairs
               if p["old"][len(old) + 1:] and (p["old"], p["new"]) not in changing
               and _role_here(conn, p["old"][len(old) + 1:])]
    lines: List[str] = []
    for ro, rn in changing:
        lines.append(f"role {ro} → {rn} (named with its prefix):")
        lines += ["  " + x for x in _render_items(rename_local(conn, ro, rn, apply, ro, rn))]
    for role, p in staying:
        lines.append(f"role {role} (@{p['old']} → @{p['new']}): name unchanged — nothing to restart, nothing to move")
    logins = {p["old"]: p["new"] for p in pairs}
    hit = _prefix_env("", old, new, logins, gone)[1]

    def change(text: str) -> str:
        nonlocal hit
        out, hit = _prefix_env(text, old, new, logins, gone)
        return out
    if apply:
        _conn_rewrite(conn, change)
    else:
        with contextlib.suppress(OSError):
            change(_conn_file(conn).read_text(encoding="utf-8"))
    for key, h in hit:
        lines.append(f"connection file {key}: " + (("moved" if apply else "will change") if h else "not there"))
    return lines, changing, staying


def _batch_residue(conn: Connection, changing) -> List[str]:
    out: List[str] = []
    for ro, rn in changing:
        for r in rename_residue(conn, ro, rn, ro, rn, True, "", ""):
            if r not in out and not any(w in r for w in ("directory shows", "edge's settings", "description")):
                out.append(r)
    out.append("the bots' descriptions — if one names a role by the old prefix, rewrite it")
    out.append("the edge's settings that name an old login (EDGE_CHANNEL_OWNERS) — for the edge's admin")
    out.append("the agent directory shows the new logins from its next publication (the edge republishes it after a bot action; a directory kept by hand — `aimost agents publish --channel <channel>`)")
    return out


def _local_pairs(conn: Connection, old: str, new: str, rec: Optional[dict]):
    """For ``--local``: the batch's pairs as this machine can prove them — every role's own token must answer a login under
    ``<new>-``; one that still answers ``<old>-…`` refuses. → ``(pairs, a token to read with, notes)``."""
    pairs = {p["old"]: dict(p) for p in (rec or {}).get("pairs", [])}
    d = paths.config_dir() / "bots" / conn["NAME"]
    tok_any, notes = None, []
    longer = _longer_prefixes(conn, old, conn.get("OWNER", ""))
    for f in sorted(d.iterdir()) if d.is_dir() else []:
        if not f.is_file() or not f.read_text().strip():
            continue
        tok = f.read_text().strip()
        try:
            me = _me(conn, tok)
        except HTTPError as e:
            if e.code == 401:
                notes.append(f"role {f.name}: its token is revoked (a retired bot's) — not checked")
                continue
            raise Refused(3, f"the role's own token ({f.name}) does not answer ({e.code}) — the server half is not proven; "
                             "the local state stays")
        except OSError as e:
            raise Refused(3, f"the chat cannot be asked ({type(e).__name__}) — the local state stays")
        if me.startswith(old + "-") and not any(me.startswith(x + "-") for x in longer):
            raise Refused(3, f"the role {f.name}'s own token still answers @{me}, not @{new}{me[len(old):]} — the server half "
                             "is not done (wait for the press); the local state stays")
        if me.startswith(new + "-"):
            tok_any = tok_any or tok
            o = old + me[len(new):]
            if o not in pairs:
                notes.append(f"role {f.name}: its token answers @{me} — taken as renamed by this batch; no record of the "
                             "batch proves it, check that it is")
            pairs.setdefault(o, {"id": "", "old": o, "new": me, "disabled": False})
    return [pairs[k] for k in sorted(pairs)], tok_any, notes


def local_roles(conn: Connection, old: str) -> List[str]:
    """Roles on this machine named with the prefix ``<old>-`` (a token file of that name): their names change."""
    d = paths.config_dir() / "bots" / conn["NAME"]
    return sorted(f.name for f in d.iterdir() if f.is_file() and f.name.startswith(old + "-")) if d.is_dir() else []


def _live_refusal_all(changing: List[Tuple[str, str]]) -> None:
    for ro, rn in changing:
        _live_refusal(ro, rn)


def rename_all(conn: Connection, api: Optional[Api], old: str, new: str, apply: bool = False, local: bool = False,
               owner: Optional[Tuple[str, str]] = None) -> str:
    """The prefix rename: every bot of the owner under ``<old>-`` becomes ``<new>-<rest>`` — one operation, all or nothing
    on validation, pair by pair on the server, then one local half (status spec). Without ``apply`` only the plan is
    returned. ``api`` reads (and with ``apply`` writes) with the admin token; ``local`` never touches the server — the roles'
    own tokens prove it. ``owner`` — ``(login, id)`` of the person whose bots move, when the caller knows it by id (the
    bridge, after a login change); ``OWNER`` is then stale. Raises Refused (exit codes of the single form, 7 for a ``new``
    that is someone else's)."""
    for x in (old, new):
        if not LOGIN_RE.match(x):
            raise Refused(2, f"bad prefix {x!r}")
    if old == new:
        raise Refused(2, f"the new prefix is the old one ({old}) — nothing to rename")
    if apply:
        with _batch_lock(old):      # two runs of one prefix (two connections of one owner, the button's unit and a
            return _rename_all(conn, api, old, new, apply, owner, local)   # `--local`) never run in parallel: the
    return _rename_all(conn, api, old, new, apply, owner, local)           # record and pairs are read under the lock


def _rename_all(conn: Connection, api: Optional[Api], old: str, new: str, apply: bool,
                owner: Optional[Tuple[str, str]], local: bool = False) -> str:
    rec = _batch_record(old, new)
    if local:
        return _batch_local_run(conn, old, new, rec, apply)

    if rec and api is not None:
        owner, oid, gone = rec["owner"], rec["owner_id"], bool(rec.get("owner_gone"))
    elif owner:
        owner, oid, gone = owner[0], owner[1], True
    else:
        owner, oid, gone = _batch_owner(conn, api, new)
    pairs: List[dict] = [dict(p) for p in rec["pairs"]] if rec else []
    stay: List[str] = []
    earlier: List[dict] = []
    listed = True
    if api is not None:
        if rec:
            for p in pairs:
                cur = (api("GET", f"/users/{p['id']}") or {}).get("username")
                if cur == p["new"]:
                    earlier.append(p)
                elif cur != p["old"]:
                    raise Refused(9, f"@{p['old']} answers @{cur} now, not its old or new login — renamed by hand")
        else:
            n = _get(api, f"/users/username/{new}")
            if n and not n.get("is_bot") and n["id"] != oid:
                raise Refused(7, f"@{new} is another person's login — not a prefix of @{owner}")
            try:
                pairs, stay, under_new = _read_batch(conn, api, old, new, oid, owner)
            except HTTPError as e:
                if apply or e.code not in (403, 404):
                    raise
                # a bot's token lists no bots (design Q13): the plan names this machine's roles; the edge reads the batch
                pairs, stay, under_new, listed = _local_role_pairs(conn, old, new), [], [], False
            for b in under_new:
                if b.get("owner_id") != oid and not b.get("delete_at"):
                    raise Refused(7, f"a live bot of another owner is under `{new}-`: @{b.get('username')} — "
                                     f"not a prefix of @{owner}")
            if not pairs and listed:
                if any(b.get("owner_id") == oid for b in under_new):
                    return (f"prefix {old} → {new}: the batch is finished — @{owner} has no bot under `{old}-` "
                            "and holds the bots under the new prefix; nothing to do")
                raise Refused(10, f"@{owner} owns no bot named `{old}-…` — no bot to move")
    pending = [p for p in pairs if p not in earlier]
    bad = [p["new"] for p in pending if not _LOGIN_RULE.match(p["new"]) or p["new"] in RESERVED_LOGINS
           or p["new"].endswith(".") or ".." in p["new"]]
    if bad:
        raise Refused(2, "outside the chat's username rule (1 to 64 of a-z0-9._-, no dot at an end or doubled): "
                         + ", ".join("@" + x for x in bad))
    if api is not None:
        held = [(p, _taken_by(api, p["new"])) for p in pending]
        taken = [f"@{p['new']} is already held by {h}" for p, h in held if h]
        if taken:
            raise Refused(9, "the batch is refused as a whole — " + "; ".join(taken))
    changing = [(p["old"], p["new"]) for p in pairs if _role_here(conn, p["old"])]
    if changing:
        _live_refusal_all(changing)
        if not rec:
            for ro, rn in changing:
                _collision(conn, ro, rn, True)
    if not apply:
        asks = conf = 0
        for ro, _ in changing:
            a, c = _open_counts(conn, ro)
            asks, conf = asks + a, conf + c
        out = [f"plan: prefix `{old}` → `{new}` of @{owner} — {len(pairs)} bot(s); nothing is written and nothing is sent",
               "server: every bot of the batch is patched in place — same id, tokens, posts, channels, owner"
               if api is not None else "server: not asked (no token to read with)"]
        if not listed:
            out.append("the owner's bots are listed by the edge at the press (a bot's token lists none): the pairs below "
                       "are this machine's roles — the edge moves every bot of the owner under the prefix, a disabled one "
                       "included (no token here answers for it), and leaves a bot someone else owns even when its token is "
                       "on this machine, which keeps `--local --apply` refused until that role's token file is removed here")
        out += [f"  @{p['old']} → @{p['new']}" + _mark(p) + (" — renamed earlier" if p in earlier else "") for p in pairs]
        out += [f"  stays: {x}" for x in stay]
        lines, changing, _staying = _batch_local(conn, old, new, pairs, gone, False)
        out += ["local items:"] + ["  " + x for x in lines]
        out.append(f"open questions: {asks}, unconsumed confirmations: {conf}" +
                   (" — answers to them go to the old name, settle them first" if asks or conf else ""))
        out += ["residue:"] + [f"  - {r}" for r in _batch_residue(conn, changing)]
        out.append("run it with --apply")
        return "\n".join(out)

    heads: List[str] = []
    if pending:
        if not rec:
            _write_batch_record(conn, old, new, owner, oid, gone, pairs)         # before the first write
        for i, p in enumerate(pending):
            body = {"username": p["new"]}
            if p.get("display") == p["old"]:
                body["display_name"] = p["new"]
            try:
                api("PUT", f"/bots/{p['id']}", body)
            except HTTPError:
                pass      # a 400 can have written (the server lower-cases): only the read-back decides
            if (api("GET", f"/users/{p['id']}") or {}).get("username") != p["new"] or _get(api, f"/users/username/{p['old']}"):
                if not rec and i == 0:
                    _drop_batch_record(old)
                raise Refused(3, f"the chat did not rename @{p['old']} to @{p['new']} (read back: not done) — "
                                 f"{i + len(earlier)} of {len(pairs)} done; the batch record stays — run the same command "
                                 "again for the rest")
            heads.append(f"@{p['old']} → @{p['new']}{_mark(p)}: renamed, same id")
    heads = [f"@{p['old']} → @{p['new']}{_mark(p)}: renamed earlier (same id)" for p in earlier] + heads
    return _batch_finish(conn, old, new, pairs, gone, f"prefix {old} → {new}: {len(pairs)} bot(s) of @{owner}", heads)


def _batch_finish(conn: Connection, old: str, new: str, pairs: List[dict], gone: bool, head: str, heads: List[str],
                  notes: Optional[List[str]] = None) -> str:
    """The local half once with the units stopped once, the record removed, the text to print."""
    res, warn = _with_units(lambda: _batch_local(conn, old, new, pairs, gone, True), ([], [], []))
    lines, changing, _staying = res
    _drop_batch_record(old)
    return "\n".join([head] + ["  " + h for h in heads] + lines + ["  " + n for n in notes or []] +
                     [f"WARNING: {w}" for w in warn] + ["residue:"] + [f"  - {r}" for r in _batch_residue(conn, changing)])


def _batch_local_run(conn: Connection, old: str, new: str, rec: Optional[dict], apply: bool) -> str:
    """``--local``: the local half alone, after the server half — refused while any role's own token still answers a
    login under the old prefix or the chat cannot be asked."""
    pairs, tok, notes = _local_pairs(conn, old, new, rec)
    if not pairs:
        return (f"no role of the batch is on this machine — on the owner's machine run "
                f"`aimost bot rename --all {old} {new} --local --apply`")
    gone = bool(rec.get("owner_gone")) if rec else bool(
        conn.get("OWNER") == old and tok and not _login_answers(conn, tok, old))
    changing = [(p["old"], p["new"]) for p in pairs if _role_here(conn, p["old"])]
    if changing:
        _live_refusal_all(changing)
    if not apply:
        lines, changing, _staying = _batch_local(conn, old, new, pairs, gone, False)
        return "\n".join([f"plan: prefix `{old}` → `{new}`, the local half only; nothing is written"] +
                         ["  " + x for x in lines + notes] + ["run it with --apply"])
    return _batch_finish(conn, old, new, pairs, gone,
                         f"prefix {old} → {new}: the chat answers the new logins; local half", [], notes)
