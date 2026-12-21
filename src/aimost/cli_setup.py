"""``aimost setup`` — prepare this machine and check the connections.

  aimost setup                 config and state directories (0700), config templates (never over yours), background
                              services (systemd user units on Linux, launchd agents on macOS) — started once a bot
                              token exists; then the check
  aimost setup --check         per connection: URL and OWNER set, HOURS parses, at least one bot, every bot token
                              answers (/users/me), OWNER exists on the server, EDGE_ACCOUNT is set and exists (a
                              warning when the chat server is on this machine and this user can reach the container
                              runtime: the edge's token is then within a session's reach), no bot holds the right to edit
                              or delete other people's posts (it could change a card of the edge); the services are active; and the
                              first-run chain: the plugin installed, enabled and at its newest cache version, the
                              services running that cache's code, every role admitted and woken, the session
                              settings accepting wakes (`crossSessionInbound`). Exit 0 — all fine, 1 — something to
                              fix (each ✗ names the command); it also lists the mode files set to chat, changing none
  aimost setup --fix           the idempotent half of what --check found: rewrite a lagging service unit to the
                              plugin cache's code line and restart, add missing wake.list lines; Claude Code
                              settings are never written — their residue prints as exact commands
  --no-services               neither install nor check services (run `aimost link serve` and `aimost dispatch serve`
                              yourself)
  aimost setup --codex         the bridge's hooks in Codex's user hooks file ($CODEX_HOME/hooks.json): appended after
                              your own groups, never moving them, with a backup before every write; a second run that
                              finds them current writes nothing. Then trust them in Codex: `/hooks` in the CLI,
                              Settings → Hooks → Trust all in the desktop app (an untrusted hook is skipped silently)
  aimost setup --codex --remove
                              only the bridge's Codex hooks go; your groups that followed them are named, since
                              Codex asks to trust them again
  aimost setup --mcode         the bridge's hooks in MiniMax Code's user hooks file (~/.minimax/hooks.json), with its
                              switch on: appended after your own groups, with a backup before every write; a second
                              run that finds them current writes nothing. Also copies the bridge's skills (inbox,
                              remind, session-mode) into ~/.minimax/skills. mcode asks for no trust step
  aimost setup --mcode --remove
                              only the bridge's mcode hooks and skill files that match the shipped ones go; a
                              file that differs from them or has no shipped file is left and named, and the run
                              exits non-zero
  aimost setup --opencode      the bridge's plugin for OpenCode V2: the plugin file and its hook shim under the bridge's
                              config directory, the plugin directory added to ``"plugins"`` of OpenCode's config
                              (~/.config/opencode/opencode.json(c)), and the bridge's skills (inbox, remind,
                              session-mode) copied into OpenCode's skills directory; a backup before every write;
                              run `opencode2 reload` for the service to apply it
  aimost setup --opencode --remove
                              only the bridge's plugin entry, plugin file, shim and skill files that match the shipped
                              ones go; a file that differs from them is left and named, and the run exits non-zero

``aimost setup`` also resolves each connection's ``EDGE_ACCOUNT=<login>`` (the account that relays button presses and
writes command posts) to its id once and remembers it next to the owner's; the bridge accepts a press or a command only
from that id.

Connections and bot tokens are written by hand (``<config>/connections/<name>.env``, ``<config>/bots/<name>/<role>``)
or by ``aimost bot add``; values come from the chat admin and never go into git. The Claude Code plugin registers the
hooks for Claude Code, ``--codex`` and ``--mcode`` write them for Codex and MiniMax Code; this command installs everything else. Service manager override: ``AIMOST_SERVICE_MANAGER=systemd|launchd|none``.
"""

from __future__ import annotations

import os
import re
import socket
import sys
import time
import urllib.parse
from typing import List

from . import attest, connections, firstrun, hours, inbox, install, mattermost, paths


CONTAINER_SOCKETS = ("/var/run/docker.sock", "/run/docker.sock", "/var/run/podman/podman.sock")


def container_access() -> str:
    """How this operating-system user can run containers ("" — it cannot): a writable container-runtime socket, or the
    ``docker`` group. Whoever can run a container can read a running container's environment — the edge's token."""
    socks = list(CONTAINER_SOCKETS)
    if os.environ.get("XDG_RUNTIME_DIR"):
        socks += [os.path.join(os.environ["XDG_RUNTIME_DIR"], "podman", "podman.sock"),
                  os.path.join(os.environ["XDG_RUNTIME_DIR"], "docker.sock")]
    for sock in socks:
        if os.path.exists(sock) and os.access(sock, os.R_OK | os.W_OK):
            return f"the container runtime's socket {sock} is open to it"
    try:
        import grp
        if grp.getgrnam("docker").gr_gid in os.getgroups():
            return "it is in the `docker` group"
    except (ImportError, KeyError):
        pass
    return ""


def local_server(url: str) -> bool:
    """The chat server runs on this machine: a loopback address, or the machine's own host name or address."""
    host = urllib.parse.urlsplit(url or "").hostname or ""
    if not host:
        return False
    if host in ("localhost", "::1") or host.startswith("127."):
        return True
    try:
        mine = {"127.0.0.1", socket.gethostbyname(socket.gethostname()), socket.gethostname()}
        return host in mine or socket.gethostbyname(host) in mine
    except OSError:
        return False


def edge_reach(conn: dict) -> str:
    """Why the edge account's token is within reach of a session of this user ("" — nothing known): the chat server
    is on this machine and the user can run containers (the usual place of the edge is a container beside the server)."""
    how = container_access()
    return how if how and local_server(conn.get("URL", "")) else ""


def edge_answers(conn: dict) -> str:
    """The edge's address when it answers ``GET /version`` from this machine ("" — it does not): a session on this machine
    could then post to it directly."""
    import json
    import urllib.request
    from . import questions
    base = questions.action_url(conn)[:-len("/action")]
    try:
        with urllib.request.urlopen(base + "/version", timeout=3) as r:
            return base.split("://", 1)[-1] if "props_prefix" in json.loads(r.read() or b"{}") else ""
    except (OSError, ValueError):
        return ""


def check_edge(name: str, c: dict, token: str, out=print) -> int:
    """EDGE_ACCOUNT set and known to the server (resolved once, remembered), and the reach warning."""
    login = (c.get("EDGE_ACCOUNT") or "").strip().lstrip("@")
    if not login:
        out(f"  ✗ {name}: EDGE_ACCOUNT is not set — no button press and no command post is accepted without the edge "
            "account's id (EDGE_ACCOUNT=<login of the account the edge runs as>, then `aimost setup`)")
        return 1
    try:
        uid = attest.resolve_edge(c, lambda m, p: mattermost.api(c, m, p, token=token))
    except Exception as e:
        out(f"  ✗ {name}: EDGE_ACCOUNT @{login} not read ({e})")
        return 1
    if not uid:
        out(f"  ✗ {name}: EDGE_ACCOUNT @{login} not found on the server")
        return 1
    for role, tok in connections.bots(c).items():
        try:
            mine = mattermost.api(c, "GET", "/users/me", token=tok).get("id")
        except Exception:
            continue
        if mine == uid:
            out(f"  ✗ {name}: EDGE_ACCOUNT @{login} is the bot of role {role} — the edge's account must not be a role's bot")
            return 1
    out(f"  ✓ {name}: EDGE_ACCOUNT @{login} → {uid}")
    bad = check_prefix(name, c, token, uid, out)
    base = edge_answers(c)
    if base:
        out(f"  ! {name}: the edge answers at {base} from this machine — a press is trusted by the button key and the "
            "callback's user id, so a session of this user that reaches the edge can post a press itself; keep the edge "
            "reachable from the chat server only (docs/authority.md §7)")
    why = edge_reach(c)
    if why:
        out(f"  ! {name}: the chat server is on this machine and {why} — a session of this user can reach the edge's "
            "token, so the owner's word is protected against injected text only, not against a session that sets out "
            "to forge it; run agents in a sandbox or a container (docs/authority.md §7)")
    return bad


def check_prefix(name: str, c: dict, token: str, edge: str, out=print) -> int:
    """The edge's props prefix, read with ``/agent edge`` by the bot of ``token`` through the chat server, against the
    prefix of this process (edge spec, "The setup check compares the props prefixes"). An edge that does not say is a
    warning: older than this bridge, or not answering."""
    from . import cardreq, names
    api = lambda m, p, b=None: mattermost.api(c, m, p, b, token=token)
    why = ""
    try:
        text = cardreq.edge_info(api, c, api("GET", "/users/me")["id"], edge)
    except Exception as e:
        text, why = "", f"{type(e).__name__}: {e}"[:120]
    m = re.fullmatch(r"edge \S+ prefix ([a-z][a-z0-9]{0,15})", text)
    if not m:
        if text:
            why = "the edge answered: " + text.splitlines()[0][:120]
        out(f"  ! {name}: the edge's props prefix not read ({why or 'no answer'}) — an edge older than this bridge, or "
            "not answering")
        return 0
    theirs = m.group(1)
    if theirs == names.PREFIX:
        out(f"  ✓ {name}: props prefix {theirs} — the edge's and this machine's agree")
        return 0
    out(f"  ✗ {name}: props prefix — this machine writes {names.PREFIX}_*, the edge reads {theirs}_*: set "
        f"AIMOST_PROPS_PREFIX={theirs} where the bridge runs (or {theirs} in {paths.config_dir() / 'props-prefix'}), "
        "then restart the bridge services")
    return 1


CARD_PERMS = ("edit_others_posts", "delete_others_posts")


def _roles_of(c: dict, tok: str):
    """The roles a bot holds, by where they apply: [(scope, role name)] — its system roles, its roles in each team, and the
    roles of its channel memberships (a channel administrator through a permission scheme counts under the scheme's role)."""
    def call(method: str, path: str, body: object = None):
        return mattermost.api(c, method, path, body, token=tok)
    me = call("GET", "/users/me")
    uid = me["id"]
    rows = [("system", r) for r in (me.get("roles") or "").split()]
    for tm in call("GET", f"/users/{uid}/teams/members") or []:
        rows += [(f"team {tm.get('team_id')}", r) for r in (tm.get("roles") or "").split()]
        for cm in call("GET", f"/users/{uid}/teams/{tm.get('team_id')}/channels/members") or []:
            rows += [(f"channel {cm.get('channel_id')}", r) for r in (cm.get("roles") or "").split()]
            if cm.get("scheme_admin"):
                try:
                    scheme = (call("GET", f"/channels/{cm.get('channel_id')}") or {}).get("scheme_id")
                    admin = (call("GET", f"/schemes/{scheme}") or {}).get("default_channel_admin_role") if scheme else ""
                except Exception:
                    admin = ""
                if admin:
                    rows.append((f"channel {cm.get('channel_id')}", admin))
    return me, rows, call


def check_card_rights(name: str, c: dict, out=print) -> int:
    """No role's bot may edit or delete another account's post — with that right it could change a card of the edge and give
    a button another meaning (spec: edge, "No role's bot can change a card"). Read, not tried: each bot's system, team and
    channel roles, resolved to permissions by the server."""
    bad = 0
    for role, tok in connections.bots(c).items():
        try:
            me, rows, call = _roles_of(c, tok)
            names = sorted({r for _, r in rows})
            perms = {r["name"]: set(r.get("permissions") or []) for r in (call("POST", "/roles/names", names) or [])} if names else {}
        except Exception as e:
            out(f"  ✗ {name}: the roles of {role} not read ({type(e).__name__}) — whether its bot may edit a card is not known")
            bad = 1
            continue
        hit = [(scope, r) for scope, r in rows if any(p in perms.get(r, ()) for p in CARD_PERMS)]
        if hit:
            scope, r = hit[0]
            held = " and ".join(p for p in CARD_PERMS if p in perms[r])
            more = f" (and {len(hit) - 1} more role)" if len(hit) > 1 else ""
            out(f"  ✗ {name}: @{me.get('username')} (role {role}) holds {held} through its {scope.split()[0]} role {r}{more} "
                "— it could change a card of the edge; take the right away (the role, or the permission scheme)")
            bad = 1
    if not bad:
        out(f"  ✓ {name}: no bot holds {' or '.join(CARD_PERMS)}")
    return bad


def check(out=print) -> int:
    bad = 0
    conns = connections.connections()
    if not conns:
        out(f"  ✗ no connections: {paths.config_dir() / 'connections'}/<name>.env")
        return 1
    for name, c in conns.items():
        for err in hours.parse_spec(c.get("HOURS", ""))[1]:
            out(f"  ✗ {name}: HOURS {err} (the schedule is ignored until fixed)")
            bad = 1
        if not c.get("URL") or not c.get("OWNER"):
            out(f"  ✗ {name}: URL or OWNER missing")
            bad = 1
            continue
        bots = connections.bots(c)
        if not bots:
            out(f"  ✗ {name}: no bots ({paths.config_dir() / 'bots' / name}/<role>)")
            bad = 1
            continue
        good = ""
        for who, tok in bots.items():
            try:
                me = mattermost.api(c, "GET", "/users/me", token=tok)["username"]
                out(f"  ✓ {name}: {who} → @{me}")
                good = good or tok
            except Exception as e:
                out(f"  ✗ {name}: {who} — token does not answer ({e})")
                bad = 1
        if not good:
            continue
        try:
            mattermost.api(c, "GET", f"/users/username/{c['OWNER']}", token=good)
            out(f"  ✓ {name}: OWNER @{c['OWNER']} exists")
        except Exception as e:
            out(f"  ✗ {name}: OWNER @{c['OWNER']} not found ({e})")
            bad = 1
        bad |= check_edge(name, c, good, out)
        bad |= check_card_rights(name, c, out)
    return bad


def resolve_edges(out=print) -> None:
    """``EDGE_ACCOUNT`` of every connection that names one, resolved to its id and remembered (once: a remembered id is
    kept while the login is the same). A connection with no bot token, or a server that does not answer, is said so."""
    for name, c in connections.connections().items():
        login = (c.get("EDGE_ACCOUNT") or "").strip().lstrip("@")
        if not login:
            continue
        tok = next(iter(connections.bots(c).values()), "")
        if not tok:
            out(f"! {name}: EDGE_ACCOUNT @{login} not resolved — no bot token yet (`aimost bot add`), run `aimost setup` again")
            continue
        try:
            uid = attest.resolve_edge(c, lambda m, p: mattermost.api(c, m, p, token=tok))
        except Exception as e:
            out(f"! {name}: EDGE_ACCOUNT @{login} not resolved ({e}) — run `aimost setup` again")
            continue
        out(f"+ {name}: EDGE_ACCOUNT @{login} → {uid}" if uid else f"! {name}: EDGE_ACCOUNT @{login} is not on the server")


def check_mode_files(out=print) -> None:
    """Every ``chat`` mode file with its time and the command that returns the role to ``auto``. An earlier version wrote
    ``chat`` by itself and that cannot be told from the owner's own choice, so nothing is changed here (design D3)."""
    rows = []
    try:
        files = sorted(paths.inbox_dir().glob("*.mode"))
    except OSError:
        return
    for f in files:
        role = f.name[:-len(".mode")]
        value, at = inbox.mode_value(role)
        if value == "chat":
            since = time.strftime("%d.%m %H:%M", time.localtime(at)) if at else "?"
            rows.append(f"  - {role}: chat since {since} \u2014 `aimost inbox mode {role} auto` returns it to auto")
    if rows:
        out("mode files set to chat (an earlier version could write them by itself; nothing is changed):")
        for r in rows:
            out(r)


def main(argv: List[str]) -> int:
    if any(a in ("-h", "--help") for a in argv):
        print(__doc__)
        return 0
    if "--codex" in argv:
        from . import codex_setup
        if any(a not in ("--codex", "--remove") for a in argv):
            print(__doc__)
            return 2
        return codex_setup.remove() if "--remove" in argv else codex_setup.install()
    if "--mcode" in argv:
        from . import mcode_setup
        if any(a not in ("--mcode", "--remove") for a in argv):
            print(__doc__)
            return 2
        return mcode_setup.remove() if "--remove" in argv else mcode_setup.install()
    if "--opencode" in argv:
        from . import opencode_setup
        if any(a not in ("--opencode", "--remove") for a in argv):
            print(__doc__)
            return 2
        return opencode_setup.remove() if "--remove" in argv else opencode_setup.install()
    if any(a not in ("--check", "--fix", "--no-services") for a in argv):
        print(__doc__)
        return 2
    manager = install.service_manager("--no-services" in argv)
    if "--check" not in argv:
        if sys.version_info < (3, 8):
            print("aimost setup: needs python3 >= 3.8", file=sys.stderr)
            return 2
        for d in (paths.config_dir(), paths.config_dir() / "connections", paths.config_dir() / "bots",
                  paths.state_dir(), paths.inbox_dir()):
            paths.private_dir(d)
        print(f"+ {paths.config_dir()} and {paths.state_dir()} (0700)")
        install.copy_templates()
        resolve_edges()
        if manager == "systemd":
            install.install_systemd(start=install.has_bots())
        elif manager == "launchd":
            install.install_launchd()
        elif manager == "schtasks":
            from . import winservice
            winservice.install(start=install.has_bots())
        else:
            print("! no services installed: run `aimost link serve` and `aimost dispatch serve` yourself")
    if "--fix" in argv:
        print("fix:")
        firstrun.fix()
    print("check:")
    bad = check()
    if manager == "systemd":
        bad |= install.units_check()
        from . import bgdaemon
        bad |= bgdaemon.check()
    elif manager == "schtasks":
        from . import winservice
        bad |= winservice.check()
    check_mode_files()
    print("first run:")
    bad |= firstrun.check()
    return bad

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
