"""``aimost bot add``/``rm`` — create or retire a role's bot and keep the connection in step.

  aimost bot add <role> --desc "<what it does>" [--shared | --owner <login>] [--prefix <p>] [--channel <c>]… [--via C]
  aimost bot add <role> --enable [--prefix <p>] [--shared] [--via C]   the role's bot is disabled — enable it
  aimost bot add <role> --admit [--via C]      the token is in <config>/bots/<conn>/<role> (0600): admit the session
  aimost bot add <role> --desc "…" --wait [--timeout <s>] [--shared] [--channel <c>]… [--via C]
      ask and wait in one breath: the request card goes to the admins, and on their ✅ the edge holds the new bot's
      token for this machine once — this command claims it, writes the token file (0600, the value never printed) and
      admits the role itself. Without a press within the window: exit 2, nothing written, ``/bot-token`` still works.
  aimost bot rm <role> [--shared] [--prefix <p>] [--via C]   retire the bot: revoke its tokens and disable it
  aimost bot rm <role> --forget [--shared] [--prefix <p>] [--via C]   local cleanup only: token file gone, out of SESSIONS

With an admin token (``AIMOST_ADMIN_TOKEN`` or ``<config>/admin/<connection>``) the bot is created, retired and cleaned
here. Without one the bot is ASKED for: a ``bot-create`` / ``bot-enable`` / ``bot-delete`` request of the ``admin`` plugin
(``aimost admin``), executed by the edge after the confirmer's press; the owner then takes the token with
``/bot-token <bot>``, puts it into the token file and runs ``--admit`` — or after a retire runs ``rm --forget``.
``--enable`` enables only a bot of the edge owner. A retry is safe. A retired bot is disabled — the server's delete
(Mattermost 12 has no delete over REST): the account and its posts stay. A retired role keeps its inbox and its threads.
Exit codes: 1 the role already has a bot, 2 usage, 3 no token received / the chat refused the write,
4 the name is a person's account, 5 the team refused the bot, 6 ``--owner`` is not a person,
7 the name is a bot owned by someone else. With ``--wait``: 1 the admins declined or the edge did not finish,
2 the window passed (nothing written — the person's ``/bot-token`` still works).
"""

from __future__ import annotations

import re
import sys
import time
from typing import List

from . import botadmin, confirm, connections, mattermost

POLL_S = 3       # how often --wait looks at the confirmation post


def _err(msg: str, code: int) -> int:
    print("aimost bot: " + msg, file=sys.stderr)
    return code


def main(argv: List[str]) -> int:
    if argv and argv[0] == "rm":
        return _rm(argv)
    if len(argv) < 2 or argv[0] != "add" or any(a in ("-h", "--help") for a in argv):
        print(__doc__)
        return 2
    role, rest = argv[1], argv[2:]
    o = {"desc": "", "owner": "", "prefix": "", "via": connections.default_name() or "", "timeout": ""}
    shared, chans, enable, admit, wait = False, [], False, False, False
    while rest:
        a = rest[0]
        if a == "--shared":
            shared, rest = True, rest[1:]
        elif a == "--enable":
            enable, rest = True, rest[1:]
        elif a == "--admit":
            admit, rest = True, rest[1:]
        elif a == "--wait":
            wait, rest = True, rest[1:]
        elif a == "--timeout" and len(rest) >= 2:
            o["timeout"] = rest[1]
            rest = rest[2:]
        elif a == "--channel" and len(rest) >= 2:
            chans.append(rest[1])
            rest = rest[2:]
        elif a in ("--desc", "--owner", "--prefix", "--via") and len(rest) >= 2:
            o[a[2:]] = rest[1]
            rest = rest[2:]
        else:
            return _err(f"unknown argument {a!r}", 2)
    conn = connections.connections().get(o["via"])
    if not conn:
        return _err(f"no connection {o['via']!r}", 2)
    timeout = 0
    if o["timeout"]:
        if not wait:
            return _err("--timeout needs --wait", 2)
        try:
            timeout = int(o["timeout"])
        except ValueError:
            return _err("--timeout — seconds, a whole number", 2)
        if timeout <= 0:
            return _err("--timeout — more than 0", 2)
    if wait and (enable or o["owner"]):
        return _err("--wait is for a bot of your own: not used with --enable or --owner", 2)
    if admit:
        return _admit(conn, role)
    if enable and o["owner"]:
        return _err("--enable --owner: only bots of the edge owner are enabled", 2)
    admin = botadmin.admin_token(conn)
    if not admin or enable:
        # --wait only matters when this side asks; with an admin token the token file is written on the spot anyway
        return _ask(conn, role, o, shared, chans, enable, wait, timeout)

    def api(method: str, path: str, body: object = None) -> object:
        return mattermost.api(conn, method, path, body, token=admin)

    try:
        out = botadmin.add(conn, api, role, o["desc"], shared, o["owner"], o["prefix"], chans)
    except botadmin.Refused as e:
        return _err(str(e), e.code)
    except mattermost.HTTPError as e:
        return _err(f"chat refused: {e}", 3)
    if not o["owner"]:
        tok = botadmin.token_path(conn, role).read_text().strip()
        try:
            me = mattermost.api(conn, "GET", "/users/me", token=tok)["username"]
        except mattermost.HTTPError as e:
            return _err(f"token written but does not answer: {e}", 3)
        out += f" — checked: @{me}"
    print("aimost bot: " + out)
    return 0


def _admit(conn, role: str) -> int:
    from . import paths
    tok = botadmin.token_path(conn, role)
    if not tok.is_file() or not tok.read_text().strip():
        return _err(f"no token in {tok} — first /bot-token <bot> and put it there (0600)", 3)
    if tok.stat().st_mode & 0o077:
        return _err(f"{tok} is readable by others — chmod 600 and retry", 3)
    botadmin.admit_session(paths.config_dir() / "connections" / f"{conn['NAME']}.env", role)
    botadmin.restart_bridge()
    try:
        me = mattermost.api(conn, "GET", "/users/me", token=tok.read_text().strip())["username"]
    except mattermost.HTTPError as e:
        return _err(f"admitted, but the token does not answer: {e}", 3)
    print(f"aimost bot: {role} → @{me} (connection {conn['NAME']}, token {tok})")
    return 0


def _rm(argv: List[str]) -> int:
    if len(argv) < 2 or any(a in ("-h", "--help") for a in argv):
        print(__doc__)
        return 2
    role, rest = argv[1], argv[2:]
    o = {"prefix": "", "via": connections.default_name() or ""}
    shared, forget_only = False, False
    while rest:
        a = rest[0]
        if a == "--shared":
            shared, rest = True, rest[1:]
        elif a == "--forget":
            forget_only, rest = True, rest[1:]
        elif a in ("--prefix", "--via") and len(rest) >= 2:
            o[a[2:]] = rest[1]
            rest = rest[2:]
        else:
            return _err(f"unknown argument {a!r}", 2)
    conn = connections.connections().get(o["via"])
    if not conn:
        return _err(f"no connection {o['via']!r}", 2)
    if forget_only:
        removed, unadmitted = botadmin.forget(conn, role)
        print(f"aimost bot: {role} — " + ("token file removed" if removed else "no token file") + ", " +
              ("left SESSIONS" if unadmitted else "not in SESSIONS"))
        return 0
    admin = botadmin.admin_token(conn)
    if not admin:
        return _ask_rm(conn, role, shared, o["prefix"])

    def api(method: str, path: str, body: object = None) -> object:
        return mattermost.api(conn, method, path, body, token=admin)

    try:
        out = botadmin.rm(conn, api, role, shared, o["prefix"])
    except botadmin.Refused as e:
        return _err(str(e), e.code)
    except mattermost.HTTPError as e:
        return _err(f"chat refused: {e}", 3)
    print("aimost bot: " + out)
    return 0


def _ask_rm(conn, role: str, shared: bool, prefix: str) -> int:
    """No admin token: ask the edge to retire the bot; the local cleanup — ``--forget`` after the press."""
    try:
        from aimost_admin import request
    except ImportError:
        return _err("no admin token and no admin plugin", 2)
    owner = conn.get("OWNER", "")
    if not owner:
        return _err(f"no OWNER in connection {conn['NAME']} — cannot tell whose bot this is", 2)
    try:
        name = botadmin.bot_name(conn, role, shared, "", prefix)
    except botadmin.Refused as e:
        return _err(str(e), e.code)
    req = request.bot_request(conn, name, owner, "", (), False, delete=True)
    try:
        out = request.send(conn, req)
    except request.RequestError as e:
        return _err(str(e), e.code)
    then = f"`aimost bot rm {role}" + (" --shared" if shared else "") + (f" --prefix {prefix}" if prefix else "")
    print(f"aimost bot: asked — {out}\nafter the press: {then} --forget` — the token file gone, the role out of SESSIONS")
    return 0


def _ask(conn, role: str, o: dict, shared: bool, chans, enable: bool, wait: bool = False, timeout: int = 0) -> int:
    """No admin token: ask the edge (the admin plugin's request). With ``wait`` — also take what the press leaves."""
    try:
        from aimost_admin import request
    except ImportError:
        return _err("no admin token and no admin plugin", 2)
    if not enable and not o["desc"].strip():
        return _err('need --desc "<what the agent does, what to bring to it>"', 2)
    owner = o["owner"] or conn.get("OWNER", "")
    if not owner:
        return _err(f"no OWNER in connection {conn['NAME']} — nobody to own the bot", 2)
    name = botadmin.bot_name(conn, role, shared, o["owner"], o["prefix"])
    req = request.bot_request(conn, name, owner, o["desc"], chans, enable)
    if not wait:
        try:
            out = request.send(conn, req)
        except request.RequestError as e:
            return _err(str(e), e.code)
        tok = botadmin.token_path(conn, role)
        then = (f"after the press the owner takes the token: /bot-token {name}" if o["owner"] else
                f"after the press: /bot-token {name}, the token into {tok} (chmod 600), "
                f"then `aimost bot add {role} --admit`")
        print(f"aimost bot: asked — {out}\n{then}")
        return 0
    try:
        out, ids = request.send(conn, req, ids=True)
    except request.RequestError as e:
        return _err(str(e), e.code)
    print(f"aimost bot: asked — {out}", flush=True)
    return _wait(conn, role, name, ids, timeout or confirm.TTL_S)


def _wait(conn, role: str, name: str, ids: dict, timeout: int) -> int:
    """--wait: watch the confirmation post until the edge answers, claim the held token once, configure this side.
    The value goes straight into the token file (0600) — never to the output."""
    from aimost_admin import executor, request
    if not ids.get("confirm"):
        return _err("the edge did not name a confirmation post — see the request thread", 3)
    tok = connections.bot(conn, conn.get("ADMIN_BOT") or "admin")
    if not tok:
        return _err(f"no bot of the admin role on connection {conn['NAME']}", 3)
    deadline = time.monotonic() + timeout
    while True:
        try:
            post = mattermost.api(conn, "GET", f"/posts/{ids['confirm']}", token=tok)
        except mattermost.HTTPError as e:
            return _err(f"the chat answered {e.code} — the request stands", 3)
        except OSError as e:
            return _err(f"the chat is unreachable ({type(e).__name__}) — the request stands", 3)
        res = (post.get("props") or {}).get(executor.RESULT)
        msg = post.get("message") or ""
        if isinstance(res, dict):
            if res.get("result") == "done":
                break
            return _err(f"the edge did not finish ({res.get('result')}) — nothing is claimed", 1)
        if "declined" in msg:
            return _err("the admins declined the request — nothing was created", 1)
        if "deadline has passed" in msg:
            return _err("the confirmation window passed — ask again", 2)
        if time.monotonic() >= deadline:
            return _err(f"nothing was pressed within {timeout} s — the request stands; after a press the owner "
                        f"takes the token with /bot-token {name}", 2)
        time.sleep(POLL_S)
    try:
        text = request.claim(conn, ids["request"])
    except request.RequestError as e:
        return _err(str(e), e.code)
    m = re.search(r"```\n([^`\n]+)\n```", text)
    if not m:
        if "expired" in text:
            return _err(f"the hold expired — the owner takes the token with /bot-token {name}", 2)
        return _err(f"no token from the edge — {text.strip()[:120] or 'the edge did not answer'}", 3)
    path = botadmin.token_path(conn, role)
    botadmin.write_secret(path, m.group(1).strip())
    print(f"aimost bot: {name} — token claimed, the file is {path} (0600)")
    return _admit(conn, role)
