"""The bridge suggests the prefix rename after the owner's login changed (status spec, "The bridge suggests the prefix
rename after the owner's login changed").

``tick`` (a bridge tick hook) checks at the bridge's start and then once an hour per connection whether the login of the
person who owns the connection's bots is still ``OWNER``. When it is not, one card goes to the owner alone, in the direct
messages with the service bot: the dry run of ``aimost bot rename --all <old> <new>`` and the buttons "✅ Rename" and
"❌ Not now". Nothing is renamed until the owner presses; the press starts ``aimost bot rename --all <old> <new> --apply``
in a transient user unit (the run stops the bridge's own unit, so it cannot run inside it) and the unit posts the result
under the card.

State: ``<state>/prefix-suggest/<connection>.json`` — ``old``, ``new``, ``pairs`` (with bot ids), ``fp`` (their
fingerprint), ``q`` and ``post`` (the card), ``answer`` (``""`` | ``rename`` | ``not-now``). One card per ``old → new``.

``python -m aimost.prefixsuggest --via C --role R --channel CH --root POST -- <command…>`` is the unit's body: it runs
the command as the role ``R`` (``AIMOST_ROLE``: without an admin token the rename's request is sent by that role's own
bot) and posts its outcome in the card's thread with the role's token read before the run (the run may rename it).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
from pathlib import Path
from typing import List, Optional, Tuple

from . import botadmin, cardreq, connections, mattermost, paths, questions
from .names import P

SINK = "aimost:prefix-rename"
CHECK_S = float(os.environ.get("AIMOST_PREFIX_SUGGEST_S", "3600"))
RENAME, NOT_NOW = "✅ Rename", "❌ Not now"
QUESTION = "Rename these bots to the new prefix?"
TEXT_MAX = 12000


def log(m: str) -> None:
    sys.stderr.write("aimost link: " + m + "\n")
    sys.stderr.flush()


# ── the seam: the one place a unit is started ────────────────────────────────────────────────────────────────────────
def launch(unit: str, argv: List[str]) -> None:
    """Start ``argv`` in the transient user unit ``unit`` (it outlives the bridge's own unit). Tests replace this."""
    env = [f"--setenv={k}={v}" for k, v in os.environ.items()
           if (k.startswith("AIMOST_") or k in ("HOME", "XDG_CONFIG_HOME", "XDG_STATE_HOME"))
           and not any(w in k for w in ("TOKEN", "SECRET", "KEY"))]
    src = str(Path(__file__).resolve().parent.parent)
    cmd = ["systemd-run", "--user", "--collect", "--quiet", "--unit", unit, f"--setenv=PYTHONPATH={src}", *env, "--", *argv]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise OSError(f"systemd-run: {e}")
    if r.returncode != 0:
        raise OSError(f"systemd-run exited {r.returncode}: {(r.stderr or '').strip()[:200]}")


# ── the mark ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def mark_path(conn_name: str) -> Path:
    return paths.state_dir() / "prefix-suggest" / f"{conn_name}.json"


def _load(conn_name: str) -> Optional[dict]:
    try:
        m = json.loads(mark_path(conn_name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return m if isinstance(m, dict) else None


def _save(conn_name: str, m: dict) -> None:
    p = mark_path(conn_name)
    paths.private_dir(p.parent)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    paths.replace(tmp, p)


def _drop(conn_name: str) -> None:
    try:
        mark_path(conn_name).unlink()
        mark_path(conn_name).parent.rmdir()
    except OSError:
        pass


def fingerprint(old: str, new: str, pairs: List[dict]) -> str:
    rows = sorted((p["id"], p["old"], p["new"], bool(p.get("disabled"))) for p in pairs)
    return hashlib.sha256(json.dumps([old, new, rows]).encode()).hexdigest()[:16]


# ── the dry run ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _poster_role(link, pairs: List[dict]) -> Optional[str]:
    """The bot that posts the card: the connection's ``BOT_SERVICE`` bot, else the first bot of the batch by login, else
    any bot this bridge holds."""
    by_login = {h: r for r, h in link.handle.items()}
    service = [x.strip() for x in str(link.c.get("BOT_SERVICE", "")).split(",") if x.strip()]
    for login in service + sorted(p["old"] for p in pairs):
        if login in by_login:
            return by_login[login]
    return next(iter(link.bots), None)


def dry_run(link, old: str, new: str) -> Tuple[str, List[dict], str]:
    """``(the dry run text, the pairs, the refusal)`` of ``aimost bot rename --all old new`` for the owner found by id;
    reading with the admin token when this machine has one, else with a bot's — which lists no bots, so the pairs are
    this machine's roles and the edge reads the batch at the press."""
    conn, login = link.c, link.ctx.owner_login
    tok = botadmin.admin_token_file(conn)      # the unit's way: its environment carries no AIMOST_ADMIN_TOKEN (``launch``)
    role = _poster_role(link, [])
    if not tok and not role:
        # the press's command sends the one request as the card's bot (the unit runs it with that role): a machine with
        # no bot at all has no card to press either
        return "", [], (f"this machine holds neither an admin token nor a bot — run "
                        f"`aimost bot rename --all {old} {new} --apply` where the admin token is")

    def api(method: str, path: str, body: object = None):
        return mattermost.api(conn, method, path, body, token=tok or link.bots[role])
    try:
        text = botadmin.rename_all(conn, api, old, new, apply=False, owner=(login, link.owner))
        try:
            pairs = botadmin._read_batch(conn, api, old, new, link.owner, login)[0]
        except urllib.error.HTTPError as e:         # a bot's token lists no bots (design Q13): this machine's roles stand in
            if e.code not in (403, 404):
                raise
            pairs = botadmin._local_role_pairs(conn, old, new)
    except botadmin.Refused as e:
        return "", [], str(e)
    except (urllib.error.URLError, OSError) as e:
        return "", [], f"the chat did not answer ({type(e).__name__})"
    return text, pairs, ""


def card_text(old: str, new: str, text: str, refusal: str) -> str:
    out = [f"Your login changed: `{old}` → `{new}`", ""]
    if refusal:
        out += [f"The bots cannot be renamed now: {refusal}", "",
                "Nothing is renamed. Fix that and the next hourly check offers the rename again."]
    else:
        lines = [x for x in text.splitlines() if not x.startswith("plan:") and x != "run it with --apply"]
        out += ["The dry run of the rename of your bots to the new prefix:", ""] + lines
        out += ["", "What stays: every bot's id, tokens, posts, threads and channels.",
                f"It stands for `aimost bot rename --all {old} {new} --apply`; nothing is renamed until you press."]
    return "\n".join(out)[:TEXT_MAX]


# ── the card ─────────────────────────────────────────────────────────────────────────────────────────────────────────
def post_card(link, old: str, new: str, dry: Optional[Tuple[str, List[dict], str]] = None) -> None:
    text, pairs, refusal = dry or dry_run(link, old, new)
    role = _poster_role(link, pairs)
    if not role:
        return
    ctx = link.ctx
    service_id = link.ids[role]
    cid = link.api("POST", "/channels/direct", [service_id, link.owner], who=role)["id"]
    body = card_text(old, new, text, refusal)
    props = {"agent": role}
    qid = ""
    if refusal:
        post = link.api("POST", "/posts", {"channel_id": cid, "message": body, "props": props}, who=role)
    else:
        # the card with the buttons is the edge's, not the bot's: the bot asks for it (spec: edge, "The edge publishes a
        # card on its bot's request"); with the edge not answering nothing is offered now — the next check asks again
        spec = questions.check({"context": body, "parts": [{"title": QUESTION, "text": "", "options": [RENAME, NOT_NOW]}],
                                "to": [ctx.owner_login], "sink": SINK, "discuss": False})
        qid = questions.new_id()
        payload = {"kind": "ask", "q": qid, "spec": spec, "to": spec["to"], "mention": [],
                   "ask_button": cardreq.ask_button(link.c)}
        try:
            post = cardreq.ask(lambda m, path, b=None: link.api(m, path, b, who=role), link.c, ctx.edge_id(),
                               service_id, cid, payload, props=props)
        except cardreq.EdgeDown as e:
            log(f"[{link.name}] the prefix rename ({old} → {new}) not offered: {e}")
            return
    _save(link.name, {"old": old, "new": new, "pairs": pairs, "fp": fingerprint(old, new, pairs), "q": qid,
                      "post": post["id"], "channel": cid, "role": role, "answer": "", "refusal": refusal,
                      "at": int(time.time())})
    log(f"[{link.name}] the owner's login changed ({old} → {new}): the prefix rename is suggested, "
        f"{'no button — ' + refusal if refusal else str(len(pairs)) + ' bot(s)'}")


def check(link) -> None:
    """Has the owner's login changed? One card per change; the mark goes when the change is gone."""
    if not link.owner:
        return
    u = link.api("GET", f"/users/{link.owner}")
    link.ctx.users[link.owner] = u
    link.ctx.owner_login = new = u.get("username") or ""
    old = link.c.get("OWNER", "")
    if not new or not old:
        return
    if new == old:
        _drop(link.name)               # the batch finished (OWNER follows the login), or the owner is back
        return
    if botadmin._batch_path(old).exists():
        return                         # a batch of this prefix is under way: the run is the answer
    m = _load(link.name)
    if m and m.get("old") == old and m.get("new") == new and m.get("post"):
        if m.get("q") or m.get("answer"):
            return                     # once per change — also after "Not now"
        dry = dry_run(link, old, new)  # a refusal card has no button: offer the rename once the cause is gone
        if dry[2]:
            return
        _supersede(link, m, "the cause of the refusal is gone")
        post_card(link, old, new, dry)
        return
    post_card(link, old, new)


def tick(link, now: Optional[float] = None) -> None:
    """The bridge's tick hook: the check at the first tick and then once an hour."""
    now = time.time() if now is None else now
    last = getattr(link, "suggest_at", None)
    if last is not None and now - last < CHECK_S:
        return
    link.suggest_at = now
    check(link)


# ── the press ────────────────────────────────────────────────────────────────────────────────────────────────────────
def unit_name(conn_name: str, old: str) -> str:
    """One unit per old prefix on this machine — the batch record is machine-wide too, so a second connection of the same
    owner cannot start a parallel run (systemd refuses the same unit name). Only unit-safe characters: the prefix is a
    login, but a name is never trusted to be."""
    return "aimost-prefix-rename-" + re.sub(r"[^A-Za-z0-9_.-]", "_", old)[:64]


def rename_command(conn_name: str, old: str, new: str, owner_id: str = "") -> List[str]:
    """The batch command; ``--owner-id`` carries the owner the card found by id (``OWNER`` may be stale by then)."""
    return [sys.executable, "-m", "aimost", "bot", "rename", "--all", old, new, "--apply", "--via", conn_name] + \
        (["--owner-id", owner_id] if owner_id else [])


def _say(link, m: dict, text: str) -> None:
    try:
        link.api("POST", "/posts", {"channel_id": m["channel"], "root_id": m["post"], "message": text,
                                    "props": {"agent": m["role"]}}, who=m["role"])
    except Exception as e:
        log(f"[{link.name}] the prefix rename card: not answered ({e})")


def on_answer(link, p: dict, who: str) -> None:
    """A press on the card: only the owner's id counts — not a co-owner's, not a confirmer's."""
    props = p.get("props") or {}
    m = _load(link.name)
    if not m or not m.get("q") or props.get(P("question")) != m["q"] or m.get("answer") or m.get("post") != p["id"]:
        return
    for a in link.ctx.presses(p["id"], who):         # the edge's record of the press — the props are no proof
        if a.get("kind") != "answer" or a.get("user_id") != link.owner:
            continue
        if a.get("option") == 2:
            m["answer"] = "not-now"
            _save(link.name, m)
            log(f"[{link.name}] the prefix rename ({m['old']} → {m['new']}): not now — not offered again")
            return
        if a.get("option") == 1:
            press(link, m)
            return


def press(link, m: dict) -> None:
    old, new = m["old"], m["new"]
    text, pairs, refusal = dry_run(link, old, new)
    if refusal or fingerprint(old, new, pairs) != m["fp"]:
        _supersede(link, m, refusal or "the bots changed since the card")
        post_card(link, old, new)         # the fresh dry run replaces it; the mark is the new card's
        return
    m["answer"] = "rename"
    _save(link.name, m)
    inner = rename_command(link.name, old, new, link.owner)
    argv = [sys.executable, "-m", "aimost.prefixsuggest", "--via", link.name, "--role", m["role"],
            "--channel", m["channel"], "--root", m["post"], "--"] + inner
    try:
        launch(unit_name(link.name, old), argv)
    except OSError as e:
        m["answer"] = ""
        _save(link.name, m)
        _say(link, m, f"⚠️ The rename did not start: {e}. Nothing was renamed — press again, or run "
                      f"`aimost bot rename --all {old} {new} --apply` yourself.")
        return
    _say(link, m, f"Started `aimost bot rename --all {old} {new} --apply` in the unit `{unit_name(link.name, old)}`; "
                  "its result follows here.")
    log(f"[{link.name}] the owner pressed the prefix rename {old} → {new}: started in {unit_name(link.name, old)}")


def _supersede(link, m: dict, why: str) -> None:
    try:
        link.api("PUT", f"/posts/{m['post']}/patch",
                 {"message": f"⏹ Replaced by a newer card: {why}.", "props": {"agent": m["role"], "attachments": []}},
                 who=m["role"])
    except Exception as e:
        log(f"[{link.name}] the prefix rename card: not replaced in place ({e})")


# ── the unit's body ──────────────────────────────────────────────────────────────────────────────────────────────────
def report_text(code: int, out: str, old: str, new: str) -> str:
    tail = out.strip()[-2500:]
    head = (f"✅ `aimost bot rename --all {old} {new} --apply` finished." if code == 0 else
            f"⚠️ `aimost bot rename --all {old} {new} --apply` exited {code} — run the same command again to finish.")
    return head + (f"\n```\n{tail}\n```" if tail else "")


def main(argv: List[str]) -> int:
    if "--" not in argv:
        print("usage: python -m aimost.prefixsuggest --via C --role R --channel CH --root POST -- <command…>",
              file=sys.stderr)
        return 2
    i = argv.index("--")
    opts, cmd = argv[:i], argv[i + 1:]
    o = dict(zip(opts[::2], opts[1::2]))
    conn = connections.connections().get(o.get("--via", ""))
    tok = connections.bot(conn, o.get("--role", "")) if conn else None
    if not (conn and tok and cmd and o.get("--channel") and o.get("--root")):
        print("aimost.prefixsuggest: the connection, the role's token, the channel and the command are all required",
              file=sys.stderr)
        return 2
    # the request goes as the card's bot: the role is the asking session's for `aimost bot rename --all … --apply`
    r = subprocess.run(cmd, capture_output=True, text=True, env=dict(os.environ, AIMOST_ROLE=o["--role"]))
    old, new = cmd[cmd.index("--all") + 1:cmd.index("--all") + 3]
    try:
        mattermost.api(conn, "POST", "/posts", {"channel_id": o["--channel"], "root_id": o["--root"],
                                                "message": report_text(r.returncode, (r.stdout or "") + (r.stderr or ""), old, new),
                                                "props": {"agent": o["--role"]}}, token=tok)
    except Exception as e:
        print(f"aimost.prefixsuggest: the result was not posted: {e}", file=sys.stderr)
    return r.returncode


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
