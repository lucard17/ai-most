"""``aimost bot add``/``rm``/``rename`` — create, retire or rename a role's bot and keep the connection in step.

  aimost bot add <role> --desc "<what it does>" [--shared | --owner <login>] [--prefix <p>] [--channel <c>]… [--via C]
  aimost bot add <role> --enable [--prefix <p>] [--shared] [--via C]   the role's bot is disabled — enable it
  aimost bot add <role> --admit [--via C]      the token is in <config>/bots/<conn>/<role> (0600): admit the session
  aimost bot add <role> --desc "…" --wait [--timeout <s>] [--shared] [--channel <c>]… [--via C]
      ask and wait in one breath: the request card goes to the admins, the edge's status line in the asking session's
      thread says how it ends, and on their ✅ the edge holds the new bot's token once for the bot that asked — this
      command claims it as that bot, writes the token file (0600, the value never printed) and admits the role itself.
      Without a press within the window: exit 2, nothing written, ``/bot-token`` still works.
  aimost bot rm <role> [--shared] [--prefix <p>] [--via C]   retire the bot: revoke its tokens and disable it
  aimost bot rm <role> --forget [--shared] [--prefix <p>] [--via C]   local cleanup only: token file gone, out of SESSIONS
  aimost bot rename --all <old prefix> <new prefix> [--apply] [--local] [--owner-id <id>] [--via C]
      the prefix rename: every bot of the owner under ``<old>-`` — enabled or disabled — becomes ``<new>-<rest>`` by one
      operation (all or nothing on validation, pair by pair on the server, one local half for the roles named with their
      prefix and the connection's logins). The owner is ``OWNER``, or the person ``<new>`` names when ``OWNER`` no longer
      answers; ``--owner-id <id>`` (what the bridge's card passes after a login change) names the owner by their chat id —
      checked on the server: a person who is ``OWNER`` or holds ``<new>``, else refused with 2. Not with ``--shared`` or ``--prefix``; the single form never changes a prefix. Without an admin token one
      ``bot-prefix-rename`` request goes to the edge, and after the press
      ``aimost bot rename --all <old> <new> --local --apply`` moves the local state.
  aimost bot rename <old> <new> [--apply] [--local] [--shared] [--prefix <p>] [--via C]
      rename the role's bot in place (same account, tokens, posts, owner) and move the role's local state. Without
      ``--apply`` only the plan is printed: nothing is written, nothing is sent. With ``--apply`` and an admin token the
      bot is patched, read back, and the local state moves; without one a ``bot-rename`` request goes to the edge and
      after the press ``--local --apply`` moves the local state — refused until the role's own token answers the new
      login. ``--local`` never touches the server. Both logins are built as in ``add`` (same ``--shared``/``--prefix``).
  aimost bot rename <role> --drop-prefix [--prefix <p>] [--apply] [--local] [--via C]
      rename the role's own bot from ``<prefix>-<role>`` to ``<role>`` — the same account, tokens, posts and owner; the
      role's name, token file and ``SESSIONS`` entry stay, so no file moves: the connection file's ``BOT_SERVICE`` login
      is rewritten and the bridge's units restart (a running bridge learns a login only at its start). A live session of
      the role is no reason to refuse. Same ways as the rename: the plan, the admin token directly, otherwise one
      ``bot-rename`` request with ``drop_prefix`` and after the press ``--local --apply``. One name; not with
      ``--shared``, ``--all`` or ``--owner-id``. After it ``rm`` and ``rename`` of the role need ``--shared``.

With an admin token (``AIMOST_ADMIN_TOKEN`` or ``<config>/admin/<connection>``) the bot is created, retired and cleaned
here. Without one the bot is ASKED for: a ``bot-create`` / ``bot-enable`` / ``bot-delete`` request of the ``admin`` plugin
(``aimost admin``), sent by the asking session's role's own bot (``AIMOST_ROLE`` or the session's name; the edge takes who
asks from that bot's owner) and executed by the edge after the confirmer's press; without a bot of the asking role the
command exits 2 and names ``/bot add`` in the chat, the way to a machine's first bot. The owner then takes the token with
``/bot-token <bot>``, puts it into the token file and runs ``--admit`` — or after a retire runs ``rm --forget``.
``--enable`` enables only a bot of the edge owner. A retry is safe. A retired bot is disabled — the server's delete
(Mattermost 12 has no delete over REST): the account and its posts stay. A retired role keeps its inbox and its threads.
Without ``--via`` the connection is the one where the asking role has its own bot, else the machine's default.
Exit codes: 1 the role already has a bot, 2 usage, 3 no token received / the chat refused the write,
4 the name is a person's account, 5 the team refused the bot, 6 ``--owner`` is not a person,
7 the name is a bot owned by someone else. ``rm`` also exits 2 for a role whose bot lost its prefix (use ``--shared``). With ``--wait``: 1 the admins declined or the edge did not finish,
2 the window passed (nothing written — the person's ``/bot-token`` still works).
``rename``: 2 usage or a name outside the rules / the same name, 3 the chat refused, did not rename, or the role's token
does not answer the new login yet, 4 the old login is a person's account, 7 the bot is someone else's, 8 a live session
or service of the role (or the live view does not answer), 9 the new login is taken or local state sits under the new
name, 10 no bot to rename (not in the chat, or disabled). ``rename --drop-prefix`` has the same codes (2: also a role named
with its prefix; 9: also a rename of the role unfinished; 10: also "already bare"; no 8). ``rename --all`` has the same codes (10: nothing under the old
prefix; 7: ``<new>`` is another person's login or a prefix of a live bot of another owner).
"""

from __future__ import annotations

import os
import re
import sys
import time
from typing import List

from . import botadmin, confirm, connections, inbox, mattermost

POLL_S = 3       # how often --wait looks at the status line


def _default_via() -> str:
    """Without ``--via``: the connection where this session's role has its own bot (the one that asks), else the default."""
    return connections.asking_name(inbox.session_name()) or ""


def _err(msg: str, code: int) -> int:
    print("aimost bot: " + msg, file=sys.stderr)
    return code


def main(argv: List[str]) -> int:
    if argv and argv[0] == "rm":
        return _rm(argv)
    if argv and argv[0] == "rename":
        return _rename(argv)
    if len(argv) < 2 or argv[0] != "add" or any(a in ("-h", "--help") for a in argv):
        print(__doc__)
        return 2
    role, rest = argv[1], argv[2:]
    o = {"desc": "", "owner": "", "prefix": "", "via": _default_via(), "timeout": ""}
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
    if os.name != "nt" and tok.stat().st_mode & 0o077:   # Windows has no mode bits: its ACLs guard the profile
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
    o = {"prefix": "", "via": _default_via()}
    shared, forget_only = False, False
    while rest:
        a = rest[0]
        if a == "--shared":
            shared, rest = True, rest[1:]
        elif a == "--forget":
            forget_only, rest = True, rest[1:]
        elif a in ("--prefix", "--via", "--owner-id") and len(rest) >= 2:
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


def _asking_token(conn):
    """The asking role's own bot's token, or None — a token to read the plan with."""
    from aimost_admin import request
    try:
        return request.asking_bot(conn)[1]
    except request.RequestError:
        return None


def _wait(conn, role: str, name: str, ids: dict, timeout: int) -> int:
    """--wait: watch the edge's status line until it says how the request ended, claim the held token once as the bot
    that asked, configure this side. The value goes straight into the token file (0600) — never to the output. The
    request card itself lies in the private log channel, which the asking bot cannot read."""
    from aimost_admin import request
    if not ids.get("card") or not ids.get("status"):
        return _err("the edge named no request card or status line — nothing to wait for", 3)
    deadline = time.monotonic() + timeout
    while True:
        try:
            st = request.status(conn, ids["status"])
        except request.RequestError as e:
            return _err(str(e), e.code)
        except mattermost.HTTPError as e:
            return _err(f"the chat answered {e.code} — the request stands", 3)
        except OSError as e:
            return _err(f"the chat is unreachable ({type(e).__name__}) — the request stands", 3)
        res = st.get("result")
        if res == "done":
            break
        if res == "declined":
            return _err("the admins declined the request — nothing was created", 1)
        if res in ("partial", "error"):
            return _err(f"the edge did not finish ({res}) — nothing is claimed", 1)
        if res == "expired" or (isinstance(st.get("until"), int) and time.time() * 1000 > st["until"]):
            return _err("the confirmation window passed — ask again", 2)
        if time.monotonic() >= deadline:
            return _err(f"nothing was pressed within {timeout} s — the request stands; after a press the owner "
                        f"takes the token with /bot-token {name}", 2)
        time.sleep(POLL_S)
    try:
        text = request.claim(conn, ids["card"])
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


def _rename(argv: List[str]) -> int:
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__)
        return 2
    o = {"prefix": "", "via": _default_via(), "owner-id": ""}
    shared = apply = local = every = drop = False
    rest, vals = argv[1:], []
    while rest:
        a = rest[0]
        if a == "--shared":
            shared, rest = True, rest[1:]
        elif a == "--apply":
            apply, rest = True, rest[1:]
        elif a == "--local":
            local, rest = True, rest[1:]
        elif a == "--all":
            every, rest = True, rest[1:]
        elif a == "--drop-prefix":
            drop, rest = True, rest[1:]
        elif a in ("--prefix", "--via", "--owner-id") and len(rest) >= 2:
            o[a[2:]] = rest[1]
            rest = rest[2:]
        elif a.startswith("--"):
            return _err(f"unknown argument {a!r}", 2)
        else:
            vals.append(a)
            rest = rest[1:]
    if drop and (shared or every or o["owner-id"]):
        return _err("--drop-prefix renames one bot to the bare role name: it does not go with --shared, --all or --owner-id", 2)
    if len(vals) != (1 if drop else 2):
        print(__doc__)
        return 2
    if every and (shared or o["prefix"]):
        return _err("--all moves a prefix: it does not go with --shared or --prefix", 2)
    if o["owner-id"] and not every:
        return _err("--owner-id goes with --all only", 2)
    conn = connections.connections().get(o["via"])
    if not conn:
        return _err(f"no connection {o['via']!r}", 2)
    admin = botadmin.admin_token(conn)
    flags = {"shared": shared, "prefix": o["prefix"]}
    if drop:
        return _drop_prefix(conn, vals[0], o["prefix"], apply, local, admin)
    old, new = vals

    def api_with(token: str):
        def api(method: str, path: str, body: object = None) -> object:
            return mattermost.api(conn, method, path, body, token=token)
        return api

    try:
        if every:
            return _rename_all(conn, old, new, apply, local, admin, api_with, o["owner-id"])
        if local:
            print("aimost bot: " + botadmin.rename(conn, None, old, new, apply=apply, local=True, **flags))
            return 0
        if admin:
            print("aimost bot: " + botadmin.rename(conn, api_with(admin), old, new, apply=apply, **flags))
            return 0
        return _ask_rename(conn, old, new, apply, flags)
    except botadmin.Refused as e:
        return _err(str(e), e.code)
    except mattermost.HTTPError as e:
        return _err(f"chat refused: {e}", 3)
    except OSError as e:
        return _err(f"the chat is unreachable ({type(e).__name__})", 3)


def _drop_prefix(conn, role: str, prefix: str, apply: bool, local: bool, admin) -> int:
    """``rename <role> --drop-prefix``: with an admin token the bot is renamed and the local half done here; without one
    the plan reads with a token this machine has and ``--apply`` sends one ``bot-rename`` request with ``drop_prefix``."""
    def api_with(token: str):
        return lambda method, path, body=None: mattermost.api(conn, method, path, body, token=token)
    try:
        if local:
            print("aimost bot: " + botadmin.drop_prefix(conn, None, role, prefix, apply=apply, local=True))
            return 0
        if admin:
            print("aimost bot: " + botadmin.drop_prefix(conn, api_with(admin), role, prefix, apply=apply))
            return 0
        ol, nl = botadmin.drop_names(conn, role, prefix)
        tok = botadmin._own_token(conn, role, role) or _asking_token(conn)
        api = api_with(tok) if tok else None
        if not apply:
            try:
                out = botadmin.drop_prefix(conn, api, role, prefix)
            except mattermost.HTTPError:      # the token this machine has may not read bots: plan without the server's answers
                out = botadmin.drop_prefix(conn, None, role, prefix)
            print("aimost bot: " + out)
            return 0
        botadmin.refuse_other_record(role)
        try:
            from aimost_admin import request
        except ImportError:
            return _err("no admin token and no admin plugin", 2)
        owner = conn.get("OWNER", "")
        if not owner:
            return _err(f"no OWNER in connection {conn['NAME']} — cannot tell whose bot this is", 2)
        req = request.bot_request(conn, ol, owner, "", (), False, rename=nl, drop_prefix=True)
        try:
            out = request.send(conn, req)
        except request.RequestError as e:
            return _err(str(e), e.code)
        no = request.refusal(out)
        if no:
            return _err(f"the edge did not take the request — {no[1]} (nothing is renamed)", no[0])
        pf = f" --prefix {prefix}" if prefix else ""
        resid = botadmin.drop_residue(conn, role, ol, nl, botadmin.token_path(conn, role).is_file(), prefix)
        print(f"aimost bot: asked — {out}\nafter the press: `aimost bot rename {role} --drop-prefix{pf} --local --apply` "
              "rewrites the connection file's login and restarts the bridge (refused until the role's token answers "
              f"@{nl}); until then the running bridge does not route a mention of @{nl}\nresidue:\n" +
              "\n".join("  - " + r for r in resid))
        return 0
    except botadmin.Refused as e:
        return _err(str(e), e.code)
    except mattermost.HTTPError as e:
        return _err(f"chat refused: {e}", 3)
    except OSError as e:
        return _err(f"the chat is unreachable ({type(e).__name__})", 3)


def _ask_rename(conn, old: str, new: str, apply: bool, flags: dict) -> int:
    """No admin token: the plan reads with a token this machine has (the role's own, else the asking role's bot); with
    ``--apply`` the local checks run first, then the ``bot-rename`` request goes to the edge."""
    ol, nl = botadmin.rename_names(conn, old, new, **flags)
    tok = botadmin._own_token(conn, old, new) or _asking_token(conn)
    api = (lambda m, p, b=None: mattermost.api(conn, m, p, b, token=tok)) if tok else None
    if not apply:
        try:
            out = botadmin.rename(conn, api, old, new, apply=False, **flags)
        except mattermost.HTTPError:      # the token this machine has may not read bots: plan without the server's answers
            out = botadmin.rename(conn, None, old, new, apply=False, **flags)
        print("aimost bot: " + out)
        return 0
    botadmin._live_refusal(old, new)
    botadmin._collision(conn, old, new)
    try:
        from aimost_admin import request
    except ImportError:
        return _err("no admin token and no admin plugin", 2)
    owner = conn.get("OWNER", "")
    if not owner:
        return _err(f"no OWNER in connection {conn['NAME']} — cannot tell whose bot this is", 2)
    req = request.bot_request(conn, ol, owner, "", (), False, rename=nl)
    try:
        out = request.send(conn, req)
    except request.RequestError as e:
        return _err(str(e), e.code)
    no = request.refusal(out)
    if no:
        return _err(f"the edge did not take the request — {no[1]} (nothing is renamed)", no[0])
    fl = (" --shared" if flags["shared"] else "") + (f" --prefix {flags['prefix']}" if flags["prefix"] else "")
    here = any(p for _, p in botadmin.local_state(conn, old))
    resid = botadmin.rename_residue(conn, old, new, ol, nl, here, "", fl)
    print(f"aimost bot: asked — {out}\nafter the press: `aimost bot rename {old} {new}{fl} --local --apply` moves the "
          "local state (refused until the role's token answers the new login)\nresidue:\n" +
          "\n".join("  - " + r for r in resid))
    return 0


def _rename_all(conn, old: str, new: str, apply: bool, local: bool, admin, api_with, owner_id: str = "") -> int:
    """``rename --all``: with an admin token the batch is renamed here; without one the plan reads with a token this
    machine has and ``--apply`` sends the one ``bot-prefix-rename`` request."""
    if local:
        print("aimost bot: " + botadmin.rename_all(conn, None, old, new, apply=apply, local=True))
        return 0
    if admin:
        api = api_with(admin)
        by_id = botadmin.owner_by_id(conn, api, owner_id, new) if owner_id else None
        print("aimost bot: " + botadmin.rename_all(conn, api, old, new, apply=apply, owner=by_id))
        return 0
    for x in (old, new):
        if not botadmin.LOGIN_RE.match(x):
            return _err(f"bad prefix {x!r}", 2)
    if old == new:
        return _err(f"the new prefix is the old one ({old}) — nothing to rename", 2)
    # the asking role's bot, else any bot of this machine: `GET /users/{id}` answers every bot token (design Q13)
    tok = _asking_token(conn) or next(iter(connections.bots(conn).values()), None)
    api = (lambda m, p, b=None: mattermost.api(conn, m, p, b, token=tok)) if tok else None
    by_id = botadmin.owner_by_id(conn, api, owner_id, new) if owner_id else None
    if not apply:
        try:
            out = botadmin.rename_all(conn, api, old, new, apply=False, owner=by_id)
        except mattermost.HTTPError:      # a bot's token may not list bots (403): plan without the server's answers
            out = botadmin.rename_all(conn, None, old, new, apply=False)
        print("aimost bot: " + out)
        return 0
    try:
        from aimost_admin import request
    except ImportError:
        return _err("no admin token and no admin plugin", 2)
    owner = by_id[0] if by_id else botadmin._batch_owner(conn, api, new)[0]
    for r in botadmin.local_roles(conn, old):
        botadmin._live_refusal(r, new + r[len(old):])
    req = request.bot_request(conn, "", owner, "", (), False, origin=owner, prefix_rename=(old, new))
    try:
        out = request.send(conn, req)
    except request.RequestError as e:
        return _err(str(e), e.code)
    no = request.refusal(out)
    if no:
        return _err(f"the edge did not take the request — {no[1]} (nothing is renamed)", no[0])
    print(f"aimost bot: asked — {out}\nafter the press: `aimost bot rename --all {old} {new} --local --apply` moves the local "
          "state (refused until every role's token answers its new login)")
    return 0
