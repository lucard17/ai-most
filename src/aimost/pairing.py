"""PROTOTYPE (proto/bot-onboarding, no spec yet): pairing a person's machine with the edge, bots that land by themselves,
and the bot setup card. See ``openspec/changes/bot-onboarding/proposal.md``.

Pairing — once per machine:

1. ``aimost pair --edge <url>`` makes a secret S (32 random bytes) and keeps it in ``<config>/pair/<conn>.secret``
   (0600). It sends the edge only V = sha256(S) (``POST /pair/start``) and gets back a short code (6 characters, 10
   minutes), which it prints.
2. The person types ``/agent pair <code>`` in the chat. The server vouches for who typed it; the edge binds V to that
   person (``<data>/pair/bound/<user id>.json``, one machine per person: a new pairing replaces the old) and puts the
   person's button key (EDGE_KEY_ID/EDGE_SECRET) and the connection's plain values into the person's mailbox.
3. The bridge claims (``POST /pair/claim`` with S): the edge hashes S, finds the binding whose V matches, hands out the
   mailbox once and empties it. A code seen by someone else is worth nothing without S; S never leaves the machine.

After that the edge drops into the same mailbox: the token of every bot ordered with ``/bot add`` after the admins' ✅
(the bridge writes it 0600, admits the role, puts it into the wake list and sets mode chat) and what the person chose on
the bot setup card (mode, wake). The card itself — channels, mode, wake, 📨 — is the edge's own post in the person's DM
with the edge account; 📨 adds the bot to the chosen channels the person is a member of. ``/bot setup <role>`` posts it
again.

Transport: the bridge reaches the edge over HTTP at ``EDGE_PAIR_URL``. Only ``/pair/start`` and ``/pair/claim`` need to
be reachable from people's machines (a reverse-proxy path that forwards nothing else) — the rest of the edge stays
reachable from the chat server only.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Tuple

if TYPE_CHECKING:  # pragma: no cover
    from .commands import Call
    from .edge import Edge

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"     # no 0/O, 1/I/L
CODE_LEN = 6
CODE_TTL_S = int(os.environ.get("AIMOST_PAIR_CODE_TTL_S", "600"))
PENDING_MAX = 50
FAIL_MAX, FAIL_WINDOW_S = 5, 600
MODES = ("chat", "cli", "auto")
CHANNELS_MAX = 15
CARD_PATH = "/pair-card"
_FAILS: Dict[str, List[float]] = {}


def verifier(secret: str) -> str:
    return hashlib.sha256(("aimost-pair|" + secret).encode()).hexdigest()


# ══ edge side ═════════════════════════════════════════════════════════════════════════════════════════════════════════
def _dir(edge: "Edge", *parts: str) -> Path:
    d = Path(edge.data_dir) / "pair"
    for p in parts:
        d = d / p
    d.mkdir(parents=True, exist_ok=True, mode=0o700)
    return d


def _write(path: Path, obj: dict) -> None:
    tmp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)
    os.replace(tmp, path)


def _read(path: Path) -> Optional[dict]:
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def route_start(edge: "Edge", body: dict) -> Tuple[int, dict]:
    """``POST /pair/start {verifier}`` → ``{code, ttl_s}``. Nothing secret comes in or goes out."""
    v = body.get("verifier")
    if not isinstance(v, str) or len(v) != 64 or any(c not in "0123456789abcdef" for c in v):
        return 400, {"error": "verifier: sha256 hex"}
    d, now = _dir(edge, "pending"), time.time()
    live = []
    for f in d.glob("*.json"):
        rec = _read(f)
        if not rec or now > rec.get("until", 0):
            f.unlink(missing_ok=True)
        else:
            live.append(f)
    if len(live) >= PENDING_MAX:
        return 429, {"error": "too many pairings in progress — try again in a few minutes"}
    code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LEN))
    _write(d / f"{code}.json", {"verifier": v, "at": now, "until": now + CODE_TTL_S})
    edge.log(f"pair: code issued (pending {len(live) + 1})")
    return 200, {"code": code, "ttl_s": CODE_TTL_S}


def _binding_of(edge: "Edge", v: str) -> Optional[Tuple[str, dict]]:
    for f in _dir(edge, "bound").glob("*.json"):
        rec = _read(f)
        if rec and hmac.compare_digest(str(rec.get("verifier", "")), v):
            return f.stem, rec
    return None


def route_claim(edge: "Edge", body: dict) -> Tuple[int, dict]:
    """``POST /pair/claim {proof}`` — the proof is S itself: the edge hashes it and looks for the binding. → ``{state,
    login?, items}``; the items are handed out once."""
    s = body.get("proof")
    if not isinstance(s, str) or len(s) < 32:
        return 400, {"error": "proof"}
    v = verifier(s)
    hit = _binding_of(edge, v)
    if not hit:
        for f in _dir(edge, "pending").glob("*.json"):
            rec = _read(f)
            if rec and hmac.compare_digest(str(rec.get("verifier", "")), v):
                if time.time() > rec.get("until", 0):
                    f.unlink(missing_ok=True)
                    return 200, {"state": "expired"}
                return 200, {"state": "waiting", "until": rec["until"]}
        return 200, {"state": "unknown"}
    uid, rec = hit
    box = _dir(edge, "mail", uid)
    items = []
    for f in sorted(box.glob("*.json")):
        it = _read(f)
        f.unlink(missing_ok=True)            # once: the value leaves the edge with this answer and is kept nowhere
        if it:
            items.append(it)
    if items:
        edge.log(f"pair: {len(items)} item(s) handed to @{rec.get('login')}'s machine "
                 f"({', '.join(sorted({str(i.get('kind')) for i in items}))})")
    return 200, {"state": "paired", "login": rec.get("login"), "items": items}


def bound(edge: "Edge", uid: str) -> Optional[dict]:
    return _read(_dir(edge, "bound") / f"{uid}.json")


def mail(edge: "Edge", uid: str, item: dict) -> None:
    _write(_dir(edge, "mail", uid) / f"{time.time_ns()}-{secrets.token_hex(3)}.json", item)


def _issue_key(edge: "Edge", uid: str, login: str) -> Optional[Dict[str, str]]:
    """The person's button key (as ``/bot-token key`` makes it, without the need to own a bot yet): a live one gets a new
    generation, so the old value stops working."""
    if not edge.master:
        return None
    cur = edge.keys()
    if cur is None:
        return None
    d = json.loads(json.dumps(cur))
    kid = edge.my_kid(d, uid)
    if not kid:
        kid = "k" + secrets.token_hex(4)
        d[kid] = {"owner_id": uid, "owner": login, "gen": 1, "created": int(time.time())}
    else:
        d[kid]["gen"] = int(d[kid].get("gen", 1)) + 1
        d[kid]["created"] = int(time.time())
    edge.keys_save(d)
    edge.keys()
    edge.log(f"pair: button key issued, kid {kid}, generation {d[kid]['gen']}, owner {login}")
    return {"EDGE_KEY_ID": kid, "EDGE_SECRET": edge.key_for(kid, d[kid]["gen"])}


PAIR_HELP = ("`/agent pair <code>` — bind your machine to you: run `aimost pair` on the machine, type the code it "
             "prints here. The machine then gets your button key and every bot you order with `/bot add` by itself.")


def pair_command(call: "Call") -> str:
    edge, args = call.edge, call.args
    if not args or args[0] == "help":
        return PAIR_HELP
    if call.caller.get("is_bot"):
        return "A machine is paired by a person."
    uid, login = call.user_id, (call.user_name or "").lower()
    now = time.time()
    fails = [t for t in _FAILS.get(uid, []) if now - t < FAIL_WINDOW_S]
    if len(fails) >= FAIL_MAX:
        return "Too many wrong codes — wait ten minutes."
    code = args[0].strip().upper().replace("-", "")
    f = _dir(edge, "pending") / f"{code}.json"
    rec = _read(f) if len(code) == CODE_LEN and all(c in CODE_ALPHABET for c in code) else None
    if not rec or now > rec.get("until", 0):
        _FAILS[uid] = fails + [now]
        return "No such code, or it expired — run `aimost pair` on the machine again."
    f.unlink(missing_ok=True)
    try:
        team = edge.api("GET", f"/teams/{call.team_id}")["name"] if call.team_id else ""
    except Exception:
        team = ""
    replaced = bound(edge, uid) is not None
    _write(_dir(edge, "bound") / f"{uid}.json", {"verifier": rec["verifier"], "login": login, "at": int(now)})
    from .edgecmds import site_url
    values = {"URL": site_url(edge), "OWNER": login, "TEAM": team, "EDGE_ACCOUNT": edge.username(edge.me()),
              "EDGE_PUBLIC": edge.public, "PRIVATE_GUARD": "on"}
    if os.environ.get("AIMOST_ADMIN_COMMAND"):
        values["AIMOST_ADMIN_COMMAND"] = os.environ["AIMOST_ADMIN_COMMAND"]
    try:
        key = _issue_key(edge, uid, login)
    except OSError as x:
        edge.log(f"pair: key not issued ({type(x).__name__})")
        key = None
    from . import names
    mail(edge, uid, {"kind": "connection", "values": values, "secrets": key or {}, "props_prefix": names.PREFIX})
    edge.log(f"pair: @{login} paired a machine" + (" (replaces the previous one)" if replaced else ""))
    return ("✅ Paired: the machine that printed this code is yours now — it takes your button key by itself "
            "(nobody sees it)." + (" Your previous machine no longer gets anything." if replaced else "") +
            '\nNext: `/bot add <role> "<what it is for>"` — after the admins\' ✅ the bot lands on that machine '
            "and you get a card to set it up.")


# ── a bot ordered with /bot add: deliver its token, post the setup card ────────────────────────────────────────────────
def remember_order(edge: "Edge", bot_username: str, role: str) -> None:
    _write(_dir(edge, "orders") / f"{bot_username}.json", {"role": role, "at": int(time.time())})


def on_bot_created(edge: "Edge", owner_id: str, bot_username: str, team_name: str) -> bool:
    """After the admins' ✅ on a ``/bot add``: when the owner has a paired machine, a fresh token goes into its mailbox
    and the setup card into the owner's DM. False — nothing paired, the old DM (``/bot-token``) is the way."""
    b = bound(edge, owner_id)
    if not b:
        return False
    order = _read(_dir(edge, "orders") / f"{bot_username}.json") or {}
    role = order.get("role") or bot_username.split("-", 1)[-1]
    bot = edge.api("GET", f"/users/username/{urllib.parse.quote(bot_username)}")
    made = edge.api("POST", f"/users/{bot['id']}/tokens", {"description": "aimost pair: landed on the owner's machine"})
    mail(edge, owner_id, {"kind": "bot", "role": role, "bot": bot_username, "token": made["token"]})
    edge.log(f"pair: @{bot_username}'s token is in @{b.get('login')}'s mailbox")
    try:
        tid = edge.api("GET", f"/teams/name/{urllib.parse.quote(team_name)}")["id"]
    except Exception:
        tid = ""
    post_card(edge, owner_id, bot, role, tid, created=True)
    return True


# ── the setup card ─────────────────────────────────────────────────────────────────────────────────────────────────────
def _card_sig(edge: "Edge", cid: str, kind: str, value: str) -> str:
    from .edgecards import card_key
    return hmac.new(card_key(edge).encode(), f"pair|{cid}|{kind}|{value}".encode(), hashlib.sha256).hexdigest()


def _button(edge: "Edge", cid: str, kind: str, value: str, label: str, style: str = "default") -> dict:
    url = edge.action_url[:-len("/action")] + CARD_PATH
    return {"id": f"{kind}{value}"[:32].replace("-", ""), "name": label, "style": style, "type": "button",
            "integration": {"url": url, "context": {"cid": cid, "kind": kind, "value": value,
                                                    "sig": _card_sig(edge, cid, kind, value)}}}


MODE_WORDS = {"chat": "wakes on a message, asks you with buttons in the chat",
              "cli": "waits for /inbox in the terminal, asks there",
              "auto": "asks where you wrote last"}


def _draw(edge: "Edge", st: dict) -> Tuple[str, list]:
    names = {c["id"]: c["name"] for c in st["options"]}
    chosen = [names[c] for c in st["channels"] if c in names]
    head = f"🤖 **Set up @{st['bot']}** (role `{st['role']}`)"
    if st.get("applied"):
        a = st["applied"]
        joined = ", ".join(f"~{n}" for n in a["joined"]) or "none"
        msg = (f"{head} — ✅ applied\n"
               f"- channels: {joined}" + (f" (not added: {', '.join(a['skipped'])})" if a.get("skipped") else "")
               + (f" · left: {', '.join('~' + n for n in a['left'])}" if a.get("left") else "") + "\n"
               f"- inbox mode: **{st['mode']}** — {MODE_WORDS[st['mode']]}\n"
               f"- wake a closed session: **{'yes' if st['wake'] else 'no'}**\n"
               f"_Your machine takes the mode and the wake setting on its next sync. "
               f"Change later: `/bot setup {st['role']}`._")
        return msg, []
    lead = ("The bot is created and its key is already on your machine — nobody copied it.\n" if st.get("created")
            else "")
    msg = (f"{head}\n{lead}Choose below; choices change until you press 📨 Apply.\n"
           f"**1. Channels** — where the bot is (only channels you are in; ✅ — it joins or stays, none — it leaves): "
           f"{', '.join('~' + n for n in chosen) or '—'}\n"
           f"**2. Inbox mode** — **{st['mode']}**: {MODE_WORDS[st['mode']]}\n"
           f"**3. Wake a closed session** — **{'yes' if st['wake'] else 'no'}**: "
           + ("a message raises the role's closed session in the background" if st["wake"] else
              "a message to a closed session only tells you in DM") + "\n"
           f"_Then in Claude Code: `/rename {st['role']}` in the session that is this role._")
    cid = st["cid"]
    atts = []
    if st["options"]:
        atts.append({"text": "**1. Channels**", "actions": [
            _button(edge, cid, "ch", c["id"], ("✅ " if c["id"] in st["channels"] else "") + c["name"])
            for c in st["options"]]})
    atts.append({"text": "**2. Inbox mode**", "actions": [
        _button(edge, cid, "mode", m, ("✅ " if m == st["mode"] else "") + m) for m in MODES]})
    atts.append({"text": "**3. Wake a closed session**", "actions": [
        _button(edge, cid, "wake", v, ("✅ " if (v == "yes") == st["wake"] else "") + v) for v in ("yes", "no")]})
    atts.append({"actions": [_button(edge, cid, "apply", "1", "📨 Apply", "primary")]})
    return msg, atts


def _channels_of(edge: "Edge", uid: str, tid: str) -> List[dict]:
    if not tid:
        return []
    rows = edge.api("GET", f"/users/{uid}/teams/{tid}/channels") or []
    out = [{"id": c["id"], "name": c.get("name") or c["id"], "label": c.get("display_name") or c.get("name")}
           for c in rows if c.get("type") in ("O", "P") and not c.get("delete_at")
           and c.get("name") != "town-square"]        # the server's default channel: every member is in it, none leaves
    return sorted(out, key=lambda c: c["name"])[:CHANNELS_MAX]


def post_card(edge: "Edge", uid: str, bot: dict, role: str, tid: str, created: bool = False) -> str:
    cid = secrets.token_hex(8)
    options = _channels_of(edge, uid, tid)
    already = []
    for c in options:
        try:
            edge.api("GET", f"/channels/{c['id']}/members/{bot['id']}")
            already.append(c["id"])
        except Exception:
            pass
    st = {"cid": cid, "uid": uid, "bot": bot["username"], "bot_id": bot["id"], "role": role, "options": options,
          "channels": already, "mode": "chat", "wake": True, "created": created}
    msg, atts = _draw(edge, st)
    dm = edge.api("POST", "/channels/direct", [uid, edge.me()])["id"]
    post = edge.api("POST", "/posts", {"channel_id": dm, "message": msg, "props": {"attachments": atts}})
    st["post"] = post["id"]
    _write(_dir(edge, "cards") / f"{cid}.json", st)
    return post["id"]


def route_card(edge: "Edge", body: dict) -> Tuple[int, dict]:
    """A press on the setup card: only the edge's own signed button, only by the person the card is for."""
    ctx = body.get("context") or {}
    cid, kind, value = str(ctx.get("cid", "")), str(ctx.get("kind", "")), str(ctx.get("value", ""))
    if not cid.isalnum() or not hmac.compare_digest(str(ctx.get("sig", "")), _card_sig(edge, cid, kind, value)):
        return 403, {"ephemeral_text": "aimost edge: foreign request"}
    path = _dir(edge, "cards") / f"{cid}.json"
    st = _read(path)
    if not st:
        return 200, {"ephemeral_text": "This card is gone — `/bot setup <role>` posts a new one."}
    if body.get("user_id") != st["uid"]:
        return 200, {"ephemeral_text": "This card is for the bot's owner only."}
    if st.get("applied"):
        return 200, {"ephemeral_text": "Already applied — `/bot setup " + st["role"] + "` posts a new card."}
    if kind == "ch":
        if value not in {c["id"] for c in st["options"]}:
            return 200, {"ephemeral_text": "Not a channel of this card."}
        st["channels"] = [c for c in st["channels"] if c != value] if value in st["channels"] else st["channels"] + [value]
    elif kind == "mode" and value in MODES:
        st["mode"] = value
    elif kind == "wake" and value in ("yes", "no"):
        st["wake"] = value == "yes"
    elif kind == "apply":
        joined, skipped, left = [], [], []
        names = {c["id"]: c["name"] for c in st["options"]}
        for ch in [c["id"] for c in st["options"] if c["id"] not in st["channels"]]:
            try:                                  # unticked: the bot leaves it, if it is there
                edge.api("GET", f"/channels/{ch}/members/{st['bot_id']}")
            except Exception:
                continue
            try:
                edge.api("DELETE", f"/channels/{ch}/members/{st['bot_id']}")
                left.append(names.get(ch, ch))
            except Exception as x:
                edge.log(f"pair: card {cid}: bot not removed from {ch} ({type(x).__name__})")
        for ch in st["channels"]:
            try:
                edge.api("GET", f"/channels/{ch}/members/{st['uid']}")      # the person is in it — now, not at drawing
                edge.api("POST", f"/channels/{ch}/members", {"user_id": st["bot_id"]})
                joined.append(names.get(ch, ch))
            except Exception as x:
                edge.log(f"pair: card {cid}: bot not added to {ch} ({type(x).__name__})")
                skipped.append(names.get(ch, ch))
        mail(edge, st["uid"], {"kind": "setup", "role": st["role"], "mode": st["mode"], "wake": st["wake"]})
        st["applied"] = {"joined": joined, "skipped": skipped, "left": left, "at": int(time.time())}
        edge.log(f"pair: card {cid} applied for @{st['bot']}: {len(joined)} channel(s), mode {st['mode']}, "
                 f"wake {st['wake']}")
    else:
        return 200, {"ephemeral_text": "Unknown button."}
    _write(path, st)
    msg, atts = _draw(edge, st)
    return 200, {"update": {"message": msg, "props": {"attachments": atts}}}


SETUP_HELP = "`/bot setup <role>` — the setup card of your bot of that role: channels, inbox mode, wake."


def setup_command(call: "Call") -> str:
    from .commands import find_bot
    edge, args = call.edge, call.args
    if not args or args[0] == "help":
        return SETUP_HELP
    role = args[0].lstrip("@").lower()
    bot = find_bot(edge, role, call.user_id)
    if not bot or edge.bot_owner(bot["id"]) != call.user_id:
        return f"You have no bot of role `{role}`."
    if bot["username"].endswith("-" + role):
        pass
    else:
        role = bot["username"].split("-", 1)[-1]
    post_card(edge, call.user_id, bot, role, call.team_id)
    if not bound(edge, call.user_id):
        return ("The card is in your direct message with the edge. Your machine is not paired, so the mode and wake "
                "settings stay in the chat — `aimost pair` on the machine first.")
    return "The card is in your direct message with the edge."


def register() -> None:
    from . import edge as edge_mod
    from .commands import Command, register as reg
    edge_mod.POST_ROUTES["/pair/start"] = route_start
    edge_mod.POST_ROUTES["/pair/claim"] = route_claim
    edge_mod.POST_ROUTES[CARD_PATH] = route_card
    reg(Command("agent", "pair", "edge", "bind your machine to you with the code `aimost pair` prints", "<code>",
                who=("owner", "person"), handler=pair_command))
    reg(Command("bot", "setup", "edge", "the setup card of your bot: channels, inbox mode, wake", "<role>",
                who=("owner", "person"), handler=setup_command))


# ══ bridge side ═══════════════════════════════════════════════════════════════════════════════════════════════════════
def _post_json(url: str, body: dict, timeout: float = 15) -> dict:
    req = urllib.request.Request(url, method="POST", data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read() or b"{}")


def secret_path(conn_name: str) -> Path:
    from . import paths
    return paths.config_dir() / "pair" / f"{conn_name}.secret"


def conn_file(conn_name: str) -> Path:
    from . import paths
    return paths.config_dir() / "connections" / f"{conn_name}.env"


def set_values(conn_name: str, values: Dict[str, str]) -> None:
    """Merge KEY=VALUE lines into the connection file (0600); existing keys are replaced in place."""
    from . import paths
    f = conn_file(conn_name)
    paths.private_dir(f.parent)
    lines = f.read_text(encoding="utf-8").splitlines() if f.exists() else [
        "# made by `aimost pair` — the values came from the edge; secrets are never printed"]
    left = dict(values)
    for i, line in enumerate(lines):
        k = line.split("=", 1)[0].strip()
        if "=" in line and not line.lstrip().startswith("#") and k in left:
            lines[i] = f"{k}={left.pop(k)}"
    lines += [f"{k}={v}" for k, v in left.items()]
    fd = os.open(f, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")
    os.chmod(f, 0o600)


def _wake(role: str, on: bool) -> str:
    import contextlib
    import io
    from . import cli_wake, wake_registry as wr, paths
    have = role in wr.load(paths.wake_list()).entries
    if on == have:
        return "unchanged"
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        rc = cli_wake.main(["add", role] if on else ["rm", role])
    return ("added" if on else "removed") if rc == 0 else f"not changed ({buf.getvalue().strip()[:120]})"


def apply(conn_name: str, item: dict, out=print) -> None:
    """One mailbox item, applied on this machine. Values are written, never printed."""
    from . import botadmin, connections, inbox
    kind = item.get("kind")
    if kind == "connection":
        vals = {k: str(v) for k, v in (item.get("values") or {}).items() if v}
        sec = {k: str(v) for k, v in (item.get("secrets") or {}).items() if v}
        set_values(conn_name, {**vals, **sec})
        pp = str(item.get("props_prefix") or "")
        from . import paths
        if pp and pp != "aimost" and not (paths.config_dir() / "props-prefix").exists():
            (paths.config_dir() / "props-prefix").write_text(pp + "\n")      # the edge's prefix, or no press is read
        out(f"  + connection {conn_name}: {', '.join(sorted(vals))}" +
            (f"; button key {', '.join(sorted(sec))} written (not shown)" if sec else ""))
        return
    if kind == "bot":
        role = str(item["role"])
        conn = dict(connections.read_env(conn_file(conn_name)), NAME=conn_name)
        p = botadmin.token_path(conn, role)
        botadmin.write_secret(p, str(item["token"]).strip())
        os.chmod(p, 0o600)
        admitted = botadmin.admit_session(conn_file(conn_name), role)
        inbox.set_mode(role, "chat")
        w = _wake(role, True)
        botadmin.restart_bridge()
        out(f"  + bot @{item.get('bot')} landed: token {p} (0600, not shown) · role {role} "
            f"{'admitted (SESSIONS)' if admitted else 'already admitted'} · mode chat · wake list {w}")
        return
    if kind == "setup":
        role = str(item["role"])
        mode = item.get("mode") if item.get("mode") in MODES else "chat"
        inbox.set_mode(role, mode)
        w = _wake(role, bool(item.get("wake")))
        out(f"  + setup of {role} from the chat card: mode {mode} · wake list {w}")
        return
    out(f"  ! unknown item kind {kind!r} — skipped")


def claim_once(conn_name: str, edge_url: str, out=print) -> dict:
    s = secret_path(conn_name).read_text().strip()
    r = _post_json(edge_url.rstrip("/") + "/pair/claim", {"proof": s})
    for it in r.get("items") or []:
        apply(conn_name, it, out)
    return r


def _edge_url(conn_name: str, given: str) -> str:
    if given:
        return given
    from . import connections
    f = conn_file(conn_name)
    url = connections.read_env(f).get("EDGE_PAIR_URL", "") if f.exists() else ""
    if not url:
        raise SystemExit("aimost pair: where is the edge? `--edge <url>` (once; it is remembered as EDGE_PAIR_URL)")
    return url
