"""Confirmation of a dangerous action by a button of the owner in chat (spec: authority).

A post of the owner in chat is the owner's word, but before a deploy, a merge, an apply or a restart the intent must be
visible *before* the action. ``aimost confirm --spec <action.json>`` posts the action described by fields
(``confirm_spec``: what, why, steps, what stays, rollback, merge requests) with ✅/❌ from the role's bot and waits; an
accepted press writes a record, and the guard lets one command through with the prefix ``AIMOST_CONFIRM=<id>``. A merge
is covered only for the merge requests the description names in ``merges``, any other dangerous command only when it
is one of the description's ``commands`` (each once; ``ran`` lists those that have run).

    <marks>/<role>/<id>.json   {id, action, details, by, at (unix s), used, used_at, mrs, merges, commands, ran}

Merge request cards in the post (title, state, CI) come from plugins (``CARDS``: fn(ref, conn) -> card or None); without
one the card says "not checked".

Patterns (extended regular expressions, case-insensitive, one per line, ``#`` — comment), user file **plus** built-in
defaults — a user file adds patterns, it cannot drop a default:

    <config>/confirm-patterns   in a chat-started turn only with a fresh unused confirmation
    <config>/confirm-deny       in a chat-started turn never (only by the owner's word in the session itself)

The card is the edge account's, not the bot's: ``request`` posts a card request as the role's bot and the edge draws the card
(``cardreq``, spec: edge) — a bot that drew its own buttons could give "❌ Cancel" the context of "yes". A press counts only
on a card of the edge account whose ``requester`` is this role's bot.

Who may press: the owner, the role's co-owners and confirmers (``connections.confirmers``). Buttons are handled by the
edge: a press posts a *press record* as the edge account in the post's thread (``attest``) and writes
``props.aimost_confirm`` = {id, answer yes|no, by, user_id, at} into the post for display; this module polls the thread
for the record (outbound connections only) and never reads the properties as proof. The mark it saves carries the record's
id; ``spend`` reads the record from the server again (author, pressing user, id, age, role, the commands the owner saw)
and keeps a per-command ledger of what has run — a hand-written mark has no record and is refused.
"""

from __future__ import annotations

import fcntl
import math
import json
import urllib.error
import os
import re
import secrets
import time
from pathlib import Path
from typing import Callable, Dict, List, Optional, Sequence, Tuple

from . import attest, cardreq, connections, inbox, mattermost, paths, questions
from . import names
from .names import P

TTL_S = 900
MERGE_KIND = "merge-command"     # the ``kind`` of a mark the bridge writes for a ``/merge`` command post
MERGE_REF = re.compile(r"[A-Za-z0-9._-]+[!#][0-9]+")
PENDING_KEEP_S = 7 * 24 * 3600   # a late press on an old card is still told "too old, ask again" for a week
ID_RE = re.compile(r"^[0-9a-f]{8}$")
# the command prefix that spends a confirmation: AIMOST_CONFIRM=<id>; on a server with another props prefix (D17) also
# <PREFIX>_CONFIRM=<id> — the spelling the earlier version taught its roles
_VARS = ["AIMOST"] + ([names.PREFIX.upper()] if names.PREFIX != "aimost" else [])
PREFIX_RE = re.compile(r"(?:" + "|".join(_VARS) + r")_CONFIRM=([0-9a-f]{8})")
LEADING_RE = re.compile(r"^(?:" + "|".join(_VARS) + r")_CONFIRM=([0-9a-f]{8})\b")

DEFAULT_CONFIRM = [
    r"\bterraform\s+apply\b",
    r"\btofu\s+apply\b",
    r"\bansible-playbook\b",
    r"\bkubectl\s+(apply|create|delete|replace|patch|scale|rollout|drain|cordon)\b",
    r"\bhelm\s+(install|upgrade|uninstall|rollback|delete)\b",
    r"\bglab\s+mr\s+merge\b",
    r"\bgh\s+pr\s+merge\b",
    r"\bssh\b.*\b(systemctl|service)\s+(restart|stop|start|reload)\b",
    r"\bssh\b.*\bdocker(\s+compose)?\s+(restart|stop|start|up|down|rm|kill)\b",
    r"/api/v2/silences|amtool\s+silence\s+(add|expire|update)",
]
DEFAULT_DENY = [
    r"\b(psql|mysql|mariadb|clickhouse-client|mongosh)\b.*\b(insert|update|delete|alter|drop|truncate|create|grant|revoke)\b",
]

# Merge request cards: fn(ref "repo!N", conn) -> {ref, url, title, state: open|draft|merged|closed, sha, ci} or None
# (not this plugin's reference). The first card wins; an exception counts as "not checked".
CARDS: List[Callable[[str, dict], Optional[dict]]] = []
MERGE_CMD = re.compile(r"\bglab\s+mr\s+merge\b|\bgh\s+pr\s+merge\b", re.I)

# Other ways an action counts as confirmed (plugins: e.g. a "merge?" question answered by the owner). fn(role, command,
# hook input) -> a reason string to let the command through, or None to abstain. Checked after deny, before the prefix.
# A grant that reads a press must read the edge's records (``attest.presses``), never the properties of a post: a bot may
# write those (spec: authority).
GRANTS: List[Callable[[str, str, dict], Optional[str]]] = []


# ── patterns ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def _file_patterns(path: Path) -> List[str]:
    try:
        return [x.strip() for x in path.read_text(encoding="utf-8").splitlines() if x.strip() and not x.lstrip().startswith("#")]
    except OSError:
        return []


def patterns(kind: str) -> List[str]:
    """``kind`` is ``patterns`` or ``deny``: the user's file, then the built-in defaults."""
    defaults = DEFAULT_DENY if kind == "deny" else DEFAULT_CONFIRM
    user = _file_patterns(paths.config_dir() / f"confirm-{kind}")
    return user + [p for p in defaults if p not in user]


def match(command: str, pats: Sequence[str]) -> Optional[str]:
    """The first pattern the command matches. A broken user pattern is skipped, not fatal."""
    for p in pats:
        try:
            if re.search(p, command, re.I):
                return p
        except re.error:
            continue
    return None


# ── records ────────────────────────────────────────────────────────────────────────────────────────────────────────────
def record_path(role: str, cid: str) -> Path:
    return paths.marks_dir() / inbox.valid_name(role) / f"{cid}.json"


def save(role: str, rec: dict) -> Path:
    d = paths.private_dir(paths.marks_dir() / inbox.valid_name(role))
    paths.private_dir(paths.marks_dir())
    p = d / f"{rec['id']}.json"
    tmp = d / f".{rec['id']}.tmp"
    tmp.write_text(json.dumps(rec, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)
    return p


def peek(role: str, cid: str) -> Optional[dict]:
    """The record of a confirmation, unchanged (None — none such)."""
    if not ID_RE.match(cid or ""):
        return None
    try:
        return json.loads(record_path(role, cid).read_text(encoding="utf-8") or "{}")
    except (OSError, ValueError):
        return None


def merge_ref(command: str, cwd: str = "") -> Optional[str]:
    """Which merge request a merge command merges: ``repo!N`` for ``glab mr merge N``, ``repo#N`` for ``gh pr merge N``;
    the repository from ``-R/--repo``, else from the ``origin`` of the directory it runs in (``cd <dir> && …`` or the
    hook's cwd). None — cannot tell (no number, several, unknown repository)."""
    import shlex
    import subprocess
    seg = next((x for x in re.split(r"&&|;|\|\|", command) if MERGE_CMD.search(x)), "")
    if not seg:
        return None
    try:
        w = shlex.split(seg)
    except ValueError:
        w = seg.split()
    gl = MERGE_CMD.search(seg).group(0).lower().startswith("glab")
    noun = "mr" if gl else "pr"
    i = next((k for k in range(len(w) - 1) if w[k] == noun and w[k + 1] == "merge"), None)
    nums = [t for t in w[i + 2:] if re.fullmatch(r"\d+", t)] if i is not None else []
    repo = next((w[k + 1] for k, t in enumerate(w[:-1]) if t in ("--repo", "-R")), None) \
        or next((t.split("=", 1)[1] for t in w if t.startswith("--repo=")), None)
    if not repo:
        m = re.search(r"\bcd\s+(\S+)", command)
        d = os.path.expanduser(m.group(1)) if m else (cwd or ".")
        if not os.path.isabs(d):
            d = os.path.join(cwd or ".", d)
        try:
            url = subprocess.run(["git", "-C", d, "remote", "get-url", "origin"], capture_output=True, text=True,
                                 timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            url = ""
        m = re.search(r"[:/]([\w.-]+/[\w.-]+?)(?:\.git)?\s*$", url)
        repo = m.group(1) if m else None
    if not repo or len(nums) != 1:
        return None
    return f"{repo.rstrip('/').rsplit('/', 1)[-1]}{'!' if gl else '#'}{nums[0]}"


def merge_ttl_s() -> float:
    """How old a ``/merge`` command post may be when the bridge takes it and when the guard spends its mark:
    ``AIMOST_MERGE_TTL_S``, by default the life of a confirmation (15 minutes), never longer."""
    try:
        v = float(os.environ.get("AIMOST_MERGE_TTL_S") or TTL_S)
    except ValueError:
        v = TTL_S
    if not math.isfinite(v):
        v = TTL_S                        # nan would pass every age check, inf would be clamped anyway
    return min(max(v, 0.0), float(TTL_S))


def ttl_words(seconds: float) -> str:
    mins = int(seconds // 60)
    return f"{mins} minute{'' if mins == 1 else 's'}" if seconds >= 60 and seconds % 60 == 0 else f"{int(seconds)} s"


def merge_state(ref: str, conn: dict) -> Optional[str]:
    """The state of a merge request as the first merge request card of a plugin says (open, draft, merged, closed);
    None — no plugin answers for it."""
    for fn in CARDS:
        try:
            card = fn(ref, conn)
        except Exception:
            card = None
        if card:
            return card.get("state") or None
    return None


def ref_key(ref: str) -> str:
    """One merge request however it is written: ``repo!N`` (GitLab's mark, the one the cards show) and ``repo#N``
    (GitHub's) name the same one, case aside."""
    return re.sub(r"[!#](?=\d+$)", "!", str(ref or "").strip()).lower()


def names_merge(merges: Sequence[str], ref: Optional[str]) -> bool:
    """``ref`` is one of ``merges``, written with ``!`` or ``#``."""
    return bool(ref) and ref_key(ref) in {ref_key(x) for x in merges or []}


_SEPARATORS = re.compile(r"&&|\|\||[;|&\n]")
_UNSAFE_IN_MERGE = re.compile(r"[`$(){}<>]")


def sole_merge(command: str, cid: str) -> bool:
    """True when the command is exactly one merge under confirmation ``cid``: split on shell separators, the segments are
    an optional leading ``cd <dir>`` and one that starts with the prefix and then a merge command, with no substitution
    or redirection in it. A merge string anywhere else — after another command, in a comment — does not make a command
    a merge."""
    segs = [x.strip() for x in _SEPARATORS.split(command)]
    segs = [x for x in segs if x]
    if segs and re.fullmatch(r"cd\s+[^\s$`(){}<>]+", segs[0]):
        segs = segs[1:]
    if len(segs) != 1:
        return False
    m = LEADING_RE.match(segs[0])
    if not m or m.group(1) != cid or _UNSAFE_IN_MERGE.search(segs[0]):
        return False
    hit = MERGE_CMD.match(segs[0][m.end():].lstrip())
    return bool(hit)


def normalize_command(text: str) -> str:
    """A command as compared: runs of blanks and tabs collapsed, the ends stripped. A line break stays — it ends a command
    in the shell, so two lines are never the same as one."""
    return re.sub(r"[ \t]+", " ", text or "").strip()


# ── the ledger of what has run ───────────────────────────────────────────────────────────────────────────────────────
MERGE_KEY = "\0merge"
UNREACHABLE = attest.UNREACHABLE


def ledger_path(role: str) -> Path:
    return paths.state_dir() / "confirm-ledger" / f"{inbox.valid_name(role)}.json"


def ledger_read(role: str) -> Dict[str, List[str]]:
    try:
        d = json.loads(ledger_path(role).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def ledger_write(role: str, d: Dict[str, List[str]]) -> None:
    p = ledger_path(role)
    paths.private_dir(p.parent)
    d = dict(list(d.items())[-500:])
    tmp = p.with_name("." + p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)


# ── checking a mark against the chat server ──────────────────────────────────────────────────────────────────────────
class Unreachable(Exception):
    """The chat server did not answer in time (or at all): "I could not check" is a refusal."""


def _allowed_ids(conn: dict, role: str, call) -> set:
    return {call("GET", f"/users/username/{n}")["id"] for n in connections.confirmers(conn, role)}


def verify(role: str, mark: dict, cid: str, now: float, budget_s: float = attest.TIMEOUT_S) -> Optional[str]:
    """Check the mark's press record on the chat server. None — it stands; otherwise why not: ``not attested`` (no record,
    or one that does not check) or ``chat unreachable, retry later``. What is read: the thread of the pressed post, the
    record in it (authored by the edge account, naming that post), the pressing user, the confirmation id, the answer, the
    record's age (the server's own time), the pressed post — a card of the edge account whose requester is the role's bot —
    the text it had when pressed, and the command block and merges line the owner saw against the mark's ``commands`` and
    ``merges``. A record on a card a bot drew does not count, whatever it says."""
    rid, pid, via = mark.get("record"), mark.get("post"), mark.get("via")
    if not (isinstance(rid, str) and isinstance(pid, str) and isinstance(via, str) and rid and pid):
        return "not attested"
    conn = connections.connections().get(via)
    if not conn:
        return "not attested"
    token = connections.bot(conn, role)
    if not token:
        return "not attested"
    deadline = time.time() + budget_s

    def call(method: str, path: str, body: object = None):
        left = deadline - time.time()
        if left <= 0:
            raise Unreachable()
        return mattermost.api(conn, method, path, body, token=token, timeout=left)
    try:
        posts = attest.thread_of(call, pid)
        me_user = call("GET", "/users/me")
        me = me_user["id"]
        allowed = _allowed_ids(conn, role, call)
        edge = attest.resolve_edge(conn, call)
    except urllib.error.HTTPError as e:
        return UNREACHABLE if e.code >= 500 else "not attested"
    except (Unreachable, OSError, ValueError, KeyError, TypeError):
        return UNREACHABLE
    if not edge:
        return "not attested"
    if mark.get("kind") == MERGE_KIND:
        return _verify_merge_command(conn, role, mark, now, posts, me_user, allowed, edge)
    rec = next((r for r in attest.records(posts, edge, pid) if r["record"] == rid), None)
    post = next((x for x in posts if x.get("id") == pid), None)
    if not rec or not post or rec.get("kind") != "confirm" or rec.get("id") != cid or rec.get("answer") != "yes":
        return "not attested"
    if rec.get("user_id") not in allowed or not attest.is_card(post, edge, me, "confirm") \
            or rec.get("author") != edge or rec.get("requester") != me:
        return "not attested"
    if now * 1000 - float(rec.get("record_at") or 0) > TTL_S * 1000:
        return "used or older than 15 minutes"
    if rec.get("hash") != attest.text_hash(strip_outcome(post.get("message") or "")):
        return "not attested"
    if list(rec.get("block") or []) != listed_commands(mark.get("commands") or []) \
            or rec.get("rule") != rule_line(mark.get("merges") or []):
        return "not attested"
    allrecs = attest.records(posts, edge, pid)
    if any(r.get("kind") == "confirm" and r.get("id") == cid and r.get("answer") == "no" and r.get("user_id") in allowed
           and r["record_at"] <= rec["record_at"]
           for r in allrecs):
        return "not attested"               # a "no" came first: this confirmation was declined, whatever pressed after
    return None


def _verify_merge_command(conn: dict, role: str, mark: dict, now: float, posts: List[dict], me_user: dict,
                          allowed: set, edge: str) -> Optional[str]:
    """A mark the bridge wrote for a ``/merge`` command post (authority: "A /merge command post confirms that one
    merge"): the post is its record — written by the edge account, signed with the owner's key, addressed to the role's
    bot (and, when it names a role, this one), by a caller allowed to confirm, young enough by the server's time and by its
    own, and naming the one merge request of the mark, which names no commands."""
    from . import commands
    me = me_user.get("id")
    post = next((x for x in posts if x.get("id") == mark.get("record")), None)
    if mark.get("post") != mark.get("record") or not post or post.get("user_id") != edge or post.get("root_id"):
        return "not attested"
    payload = (post.get("props") or {}).get(P("command"))
    if not isinstance(payload, dict) or payload.get("name") != "merge" or payload.get("sub") != "":
        return "not attested"
    key = commands.owner_secret(conn, payload)
    if not key or not commands.verify(payload, key) or payload.get("bot") != me:
        return "not attested"
    if (payload.get("caller") or {}).get("id") not in allowed:
        return "not attested"
    args = payload.get("args") or []
    merges, cmds = mark.get("merges") or [], mark.get("commands") or []
    if not isinstance(args, list) or not args or not MERGE_REF.fullmatch(str(args[0])) or len(merges) != 1 or cmds \
            or ref_key(merges[0]) != ref_key(str(args[0])) or len(args) > 2:
        return "not attested"
    if len(args) == 2:
        named = str(args[1]).lstrip("@").lower()
        own_login = str(me_user.get("username") or "").lower() if role in connections.bots(conn) else ""
        if named != role.lower() and not (own_login and named == own_login):
            return "not attested"           # a shared bot's login or another role's name is not this role
    ttl_ms = merge_ttl_s() * 1000
    if now * 1000 - float(post.get("create_at") or 0) > ttl_ms or now * 1000 - float(payload.get("at") or 0) > ttl_ms:
        return "used or older than 15 minutes"
    return None


def spend(role: str, cid: str, now: Optional[float] = None, command: Optional[str] = None,
          merge: Optional[str] = None) -> Optional[str]:
    """Use confirmation ``cid`` of the role. None — spent now (the command may run); otherwise why not: ``missing``,
    ``used or older than 15 minutes``, ``not attested`` (the mark has no press record on the chat server that checks, or
    the file's commands are not what the owner saw), ``chat unreachable, retry later``, and with ``command`` also
    ``not covered`` (it is not one of the record's ``commands`` — the record is left as it was) and ``already run`` (it ran
    under this confirmation).

    Without ``command`` (a merge, which ``merges`` covers) the first use spends the record. With ``command`` the
    record lets each of its ``commands`` through once and is used when every one has run; ``ran`` lists those that have
    (a record written before it existed reads as none). What has run is also kept in the ledger of the bridge's state,
    keyed by the press record and the command and written here before the command runs, so a marks file set back to
    ``used: false`` does not give the command a second run. The whole check and write is under one lock."""
    if not ID_RE.match(cid or ""):
        return "missing"
    p = record_path(role, cid)
    now = time.time() if now is None else now
    try:
        f = open(p, "r+", encoding="utf-8")
    except OSError:
        return "missing"
    with f:
        fcntl.flock(f, fcntl.LOCK_EX)
        try:
            rec = json.loads(f.read() or "{}")
        except ValueError:
            return "missing"
        if not isinstance(rec, dict):
            return "missing"
        if rec.get("used") is not False or now - float(rec.get("at") or 0) > TTL_S:
            return "used or older than 15 minutes"
        cmd = None if command is None else normalize_command(command)
        if command is not None:
            listed = [normalize_command(c) for c in rec.get("commands") or [] if isinstance(c, str)]
            if not cmd or cmd not in listed:
                return "not covered"
        # a merge of the confirmation's ``merges`` goes through once each, as its card promises
        key = (MERGE_KEY + (ref_key(merge) if merge else "")) if cmd is None else cmd
        ledger = ledger_read(role)
        done = [k for k in ledger.get(str(rec.get("record")), []) if isinstance(k, str)]
        if key in done:
            return "used or older than 15 minutes" if cmd is None else "already run"
        why = verify(role, rec, cid, now)
        if why:
            return why
        ledger[str(rec["record"])] = done + [key]
        ledger_write(role, ledger)
        if cmd is None:
            merged = [ref_key(x) for x in rec.get("merged") or []] + ([ref_key(merge)] if merge else [])
            rec["merged"] = merged
            if not merge or all(ref_key(x) in merged for x in rec.get("merges") or []):
                rec["used"], rec["used_at"] = True, now
        else:
            ran = [normalize_command(c) for c in rec.get("ran") or []]
            rec["ran"] = ran + [cmd]
            if all(c in rec["ran"] for c in listed):
                rec["used"], rec["used_at"] = True, now
        f.seek(0)
        f.truncate()
        f.write(json.dumps(rec, ensure_ascii=False))
    return None


# ── the post ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def render_confirm(cid: str, action: str, details: str, agent: Optional[str], url: str, auth: Dict[str, str],
                   done: Optional[dict] = None, to: Optional[List[str]] = None) -> Tuple[str, list]:
    """Message and attachments of a confirmation post: ✅/❌ buttons, or the outcome once pressed. Shared with the edge,
    which re-renders the post on a press."""
    head = f"🛡 **Confirm?** {action}" + (f"\n{details}" if details else "")
    if done:
        verdict = "✅ confirmed" if done.get("answer") == "yes" else "❌ declined"
        return f"{head}\n\n{verdict} — @{done.get('by')}", []
    ctx = {"kind": "confirm", "id": cid, "action": action, "details": details, "agent": agent, **auth}
    if to:
        ctx["to"] = list(to)
    return head + "\n_One “yes” — one action, 15 minutes._", [{"actions": [
        {"id": "yes", "name": "✅ Confirm", "type": "button", "style": "good",
         "integration": {"url": url, "context": dict(ctx, answer="yes")}},
        {"id": "no", "name": "❌ Cancel", "type": "button", "style": "danger",
         "integration": {"url": url, "context": dict(ctx, answer="no")}}]}]


TEMPLATE = ("🛡 **Confirm: {do}**\n{why}\n{cards}\n**What happens:**\n{steps}\n\n{commands}**Stays the same:** {keeps}\n"
            "**Rollback:** {rollback}\n_{rule}_")
CARD = "- **MR:** [{ref}]({url}) «{title}» · {state} · CI on `{sha}` — {ci}"
CARD_UNKNOWN = "- **MR:** {ref} — not checked (no answer about it)"
RULE = "One “yes” — one action, 15 minutes."
DONE = {"yes": "✅ confirmed", "no": "❌ declined"}


def rule(merges: Sequence[str]) -> str:
    """The line under the buttons: a merge is promised only for the merge requests in ``merges`` — not for numbers found
    in the text."""
    return f"Merge of {', '.join(merges)} — once each; anything else — one “yes”, one action; 15 minutes." if merges else RULE


def commands_block(commands: Sequence[str]) -> str:
    """The commands the confirmation covers, each in a code block of its own — what the owner presses on is what will run,
    and where one command ends and the next begins is plain (a command of two lines is one block, two commands are two).
    A fence is longer than any run of back-ticks inside its command, so a command cannot close its block early."""
    cmds = [str(c) for c in commands if str(c).strip()]
    if not cmds:
        return ""
    out = "**Commands:**\n"
    for c in cmds:
        fence = "`" * max(3, max((len(m) for m in re.findall(r"`+", c)), default=0) + 1)
        out += fence + "\n" + c + "\n" + fence + "\n"
    return out + "\n"


def card_line(c: dict) -> str:
    if c.get("title") is None:
        return CARD_UNKNOWN.format(ref=c["ref"])
    return CARD.format(ref=c["ref"], url=c.get("url") or "", title=c["title"], state=c.get("state") or "?",
                       sha=c.get("sha") or "?", ci=c.get("ci") or "no pipeline")


def render_confirm_spec(cid: str, spec: dict, cards: Sequence[dict], agent: Optional[str], url: str,
                        auth: Dict[str, str], to: Optional[List[str]] = None) -> Tuple[str, list]:
    """A confirmation post from a described action: the text by ``TEMPLATE`` and ✅/❌. On a press the edge keeps the
    text the presser saw and adds the outcome (``confirm_done``) — it does not rebuild the post from fields."""
    lines = [card_line(c) for c in cards]
    msg = TEMPLATE.format(do=spec["do"], why=spec["why"], cards=("\n" + "\n".join(lines) + "\n") if lines else "",
                          steps="\n".join(f"{i}. {x}" for i, x in enumerate(spec["steps"], 1)), keeps=spec["keeps"],
                          commands=commands_block(spec.get("commands") or []), rollback=spec["rollback"], rule=rule(spec.get("merges") or []))
    ctx = {"kind": "confirm", "v": 2, "id": cid, "agent": agent, **auth}
    if to:
        ctx["to"] = list(to)
    return msg, [{"actions": [
        {"id": "yes", "name": "✅ Confirm", "type": "button", "style": "good",
         "integration": {"url": url, "context": dict(ctx, answer="yes")}},
        {"id": "no", "name": "❌ Cancel", "type": "button", "style": "danger",
         "integration": {"url": url, "context": dict(ctx, answer="no")}}]}]


def split_rule(message: str) -> Tuple[str, str]:
    """(the post's text without its last line, that line verbatim) when the last line is the italic rule line; else
    (the text, "")."""
    lines = (message or "").rstrip().split("\n")
    if len(lines) > 1 and lines[-1].startswith("_") and lines[-1].endswith("_"):
        return "\n".join(lines[:-1]).rstrip(), lines[-1]
    return "\n".join(lines).rstrip(), ""


def without_rule(message: str) -> str:
    """The post's text without its last line when that is the italic rule line."""
    return split_rule(message)[0]


_OUTCOME_RE = re.compile(r"\n\n(?:" + "|".join(re.escape(v) for v in ("✅ confirmed", "❌ declined")) + r") — @\S+\Z")
_FENCED_RE = re.compile(r"(`{3,})\n(.*?)\n\1\n", re.S)


def commands_list(message: str) -> List[str]:
    """The commands under **Commands:** exactly as the post shows them, one per code block ([] — the post lists none):
    what the presser saw is copied, not parsed out of a joined text."""
    i = (message or "").find("**Commands:**\n")
    if i < 0:
        return []
    out, pos, text = [], i + len("**Commands:**\n"), message
    while True:
        m = _FENCED_RE.match(text, pos)
        if not m:
            return out
        out.append(m.group(2))
        pos = m.end()


def listed_commands(commands: Sequence[str]) -> List[str]:
    """What ``commands_block`` shows for these commands, as a list."""
    return [str(c) for c in commands if str(c).strip()]


def rule_line(merges: Sequence[str]) -> str:
    """The last line of a confirmation post for these ``merges``, as the template draws it."""
    return f"_{rule(merges)}_"


def strip_outcome(message: str) -> str:
    """A pressed confirmation post's text as it was before the outcome line was added."""
    return _OUTCOME_RE.sub("", (message or "").rstrip())


def confirm_done(message: str, done: dict) -> str:
    """The post after a press: the text the presser saw, without the rule line, plus the outcome."""
    return without_rule(message) + f"\n\n{DONE.get(done.get('answer'), DONE['no'])} — @{done.get('by')}"


def cards_for(spec: dict, conn: dict) -> List[dict]:
    """Cards of the description's merge requests; a merge request in ``merges`` that is already merged or closed — a
    ConfirmError (code 4): there is nothing to merge."""
    out = []
    for ref in spec.get("mrs") or []:
        card = None
        for fn in CARDS:
            try:
                card = fn(ref, conn)
            except Exception:
                card = None
            if card:
                break
        card = dict(card or {"title": None}, ref=ref)
        if ref in (spec.get("merges") or []) and card.get("state") in ("merged", "closed"):
            raise ConfirmError(f"{ref} is already {card['state']} — nothing to merge (merges)", 4)
        out.append(card)
    return out


class ConfirmError(Exception):
    def __init__(self, message: str, code: int, press: Optional[dict] = None):
        super().__init__(message)
        self.code = code
        self.press = press      # a "no": who pressed it, from the edge's record (spec: authority)


def request(role: str, spec: dict, via: str = "", channel: str = "", thread: str = "",
            to: Sequence[str] = (), timeout: float = TTL_S, log: Callable[[str], None] = lambda m: None,
            pressed: Optional[dict] = None) -> str:
    """Post a confirmation of a described action (``confirm_spec.check`` passed) and wait for an allowed press. Returns
    the confirmation id on ✅; raises ConfirmError with code 1 on ❌, 2 on timeout or ``to`` outside the allowed list (no
    post), 3 when the role may not post, 4 when a merge request in ``merges`` is already merged or closed (no post)."""
    action, details = spec["do"], "; ".join(spec["steps"])
    conns = connections.connections()
    conn = conns.get(via) if via else connections.own_connection(role)
    if not conn or not connections.admitted(conn, role):
        raise ConfirmError(f"session {role} is not admitted by a connection — cannot confirm in chat", 3)
    token = connections.bot(conn, role)
    if not token:
        raise ConfirmError(f"{role} has no bot in {conn['NAME']}", 3)

    def api(method: str, path: str, body: object = None):
        return mattermost.api(conn, method, path, body, token=token)

    names = connections.confirmers(conn, role)
    to = [x.strip().lstrip("@") for x in to if x.strip()]
    bad = [x for x in to if x not in names]
    if bad:
        raise ConfirmError(f"--to {', '.join('@' + x for x in bad)}: a confirmation of {role} is pressed only by "
                           + ", ".join("@" + n for n in names) + " (OWNER, CO_OWNERS, CONFIRMERS) — another press would not count", 2)
    me = api("GET", "/users/me")["id"]
    ids = {n: api("GET", f"/users/username/{n}")["id"] for n in names}
    allowed = set(ids.values())
    owner = conn["OWNER"]
    if thread and not channel:
        channel_id = api("GET", f"/posts/{thread}")["channel_id"]
    elif (channel or "dm") == "dm":
        channel_id = api("POST", "/channels/direct", [me, ids[owner]])["id"]
    else:
        channel_id = api("GET", f"/teams/name/{conn['TEAM']}/channels/name/{channel}")["id"]
    edge = attest.resolve_edge(conn, api)
    if not edge:
        raise ConfirmError(f"connection {conn['NAME']} has no EDGE_ACCOUNT the server knows — a confirmation counts only "
                           "through the edge's record of a press; set EDGE_ACCOUNT=<login> and run `aimost setup`", 3)
    cards = cards_for(spec, conn)
    cid = secrets.token_hex(4)
    # Outside a DM the first line mentions who can press: the owner and the allowed people who wrote in the thread
    # (or --to instead) — otherwise nobody sees the confirmation and it expires.
    tag: List[str] = []
    if (api("GET", f"/channels/{channel_id}") or {}).get("type") != "D":
        tag = [owner] + [x for x in to if x != owner]
        if not to and thread:
            wrote = {p.get("user_id") for p in (api("GET", f"/posts/{thread}/thread").get("posts") or {}).values()}
            tag += [n for n in names[1:] if ids[n] in wrote]
    payload = {"kind": "confirm", "id": cid, "spec": spec, "cards": cards, "to": names, "mention": tag,
               "ask_button": cardreq.ask_button(conn)}
    try:
        card = cardreq.ask(api, conn, edge, me, channel_id, payload, thread, props={"agent": role})
    except cardreq.EdgeDown as e:
        raise ConfirmError(str(e), 3)
    pid, msg = card["id"], card.get("message") or ""
    link = conn.get("URL", "").rstrip("/") + "/" + conn.get("TEAM", "") + "/pl/" + pid
    log(f"waiting for ✅ (id {cid}, post {pid}) {link} — hand the link to whoever presses")
    every = float(os.environ.get("AIMOST_CONFIRM_EVERY_S", "3"))
    deadline = time.time() + timeout
    buttons = [[a["id"], a["name"]] for att in (card.get("props") or {}).get("attachments") or []
               for a in att.get("actions") or [] if a.get("id") in ("yes", "no")]
    seen = (attest.text_hash(without_rule(msg)), listed_commands(spec.get("commands") or []),
            rule_line(spec.get("merges") or []), buttons)
    want = {"id": cid, "role": role, "owners": sorted(ids[n] for n in connections.owners(conn, role) if n in ids), "action": action, "details": details, "mrs": spec.get("mrs") or [],
            "merges": spec.get("merges") or [], "commands": spec.get("commands") or [], "post": pid,
            "via": conn["NAME"], "allowed": sorted(allowed), "edge": edge, "me": me, "seen": list(seen),
            "posted": time.time()}
    while time.time() < deadline:
        for done in attest.presses(api, edge, pid):
            verdict = judge(want, done)
            if verdict is None:
                continue
            if verdict == "no":
                raise ConfirmError("❌ declined", 1, {"id": cid, "answer": "no", "by": done.get("by"),
                                                     "user_id": done.get("user_id")})
            if verdict == "changed":
                raise ConfirmError("the post was not what this confirmation sent when it was pressed — not counted", 2)
            save(role, mark_of(want, done))
            if pressed is not None:
                pressed.update({"id": cid, "answer": "yes", "by": done.get("by"), "user_id": done.get("user_id"),
                                "record": done["record"]})
            return cid
        time.sleep(every)
    # the card stays open for the life of a confirmation: a later press reaches the session as an event, and the
    # bridge writes the mark from the edge's record (authority spec)
    save_pending(role, want)
    # a press between the last read and the pending file: the bridge found no file for it, so read once more here
    for done in attest.presses(api, edge, pid):
        verdict = judge(want, done)
        if verdict is None:
            continue
        (_pending_dir(role) / f"{cid}.json").unlink(missing_ok=True)
        if verdict == "no":
            raise ConfirmError("❌ declined", 1, {"id": cid, "answer": "no", "by": done.get("by"),
                                                 "user_id": done.get("user_id")})
        if verdict == "changed":
            raise ConfirmError("the post was not what this confirmation sent when it was pressed — not counted", 2)
        if peek(role, cid) is None:
            save(role, mark_of(want, done))
        if pressed is not None:
            pressed.update({"id": cid, "answer": "yes", "by": done.get("by"), "user_id": done.get("user_id"),
                            "record": done["record"]})
        return cid
    raise ConfirmError("⌛ not pressed within the wait — the card stays open for 15 minutes from its post; a press on "
                       "it comes into the inbox as an event, and after ✅ the command with "
                       f"AIMOST_CONFIRM={cid} passes", 2)


def judge(want: dict, done: dict) -> Optional[str]:
    """What a press record says for the confirmation ``want``: None — not its press (another card or id, a presser not
    allowed); ``no`` — declined; ``changed`` — the post was not what the confirmation sent; ``yes``. Only the edge's
    record counts — the post's own properties, a typed "yes" and a reaction never do."""
    if done.get("kind") != "confirm" or done.get("id") != want["id"] or done.get("user_id") not in want["allowed"]:
        return None
    if done.get("answer") != "yes":
        return "no"
    seen = tuple(want["seen"])
    if done.get("author") != want["edge"] or done.get("requester") != want["me"] \
            or (done.get("hash"), list(done.get("block") or []), done.get("rule"), done.get("buttons")) != \
            (seen[0], list(seen[1] or []), seen[2], seen[3]):
        # ``block`` null and [] both say "no commands" (a record without commands read back as null, 09.12)
        return "changed"
    return "yes"


def mark_of(want: dict, done: dict) -> dict:
    """The session's local mark of a confirmation pressed ✅, from the edge's record ``done``."""
    return {"id": want["id"], "action": want["action"], "details": want["details"], "by": done.get("by"),
            "at": time.time(), "used": False, "mrs": want["mrs"], "merges": want["merges"],
            "commands": want["commands"], "record": done["record"], "post": want["post"], "card": want["post"],
            "via": want["via"]}


def _pending_dir(role: str) -> Path:
    return paths.marks_dir() / inbox.valid_name(role) / "pending"


def save_pending(role: str, want: dict) -> None:
    """What a confirmation waits for after ``aimost confirm`` stopped waiting, for the bridge to read a later press."""
    d = paths.private_dir(_pending_dir(role))
    for old in d.glob("*.json"):           # a confirmation nobody pressed in its life: nothing more to wait for
        try:
            if time.time() - old.stat().st_mtime > PENDING_KEEP_S:
                old.unlink()
        except OSError:
            pass
    tmp = d / f".{want['id']}.tmp"
    tmp.write_text(json.dumps(want, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    os.replace(tmp, d / f"{want['id']}.json")


def late_presses(conn: dict, role: str, call: Callable[..., object], post_id: str,
                 put: Callable[..., None]) -> List[str]:
    """The bridge's reader of a press on a confirmation card nobody waits for any more (authority spec): one ``answer``
    event per pending confirmation of that card, and on ✅ within the life of a confirmation the session's mark, written
    from the edge's record unless the session already has one. → the ids handled."""
    d = _pending_dir(role)
    try:
        files = sorted(d.glob("*.json"))
    except OSError:
        return []
    handled = []
    for f in files:
        try:
            want = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(want, dict) or want.get("post") != post_id or want.get("via") != conn.get("NAME") \
                or not all(k in want for k in ("id", "edge", "allowed", "seen", "action")):
            continue
        for done in attest.presses(call, want["edge"], post_id):
            verdict = judge(want, done)
            if verdict is None:
                continue
            cid, by = want["id"], done.get("by") or "?"
            what = f"confirmation {cid} «{want['action']}»"
            if verdict == "no":
                text = f"{what}: ❌ declined by @{by} — do not run it"
            elif verdict == "changed":
                f.unlink(missing_ok=True)      # a press that does not count puts no event (authority spec)
                handled.append(cid)
                break
            elif time.time() - float(want.get("posted") or 0) > TTL_S:
                text = f"{what}: ✅ by @{by}, but later than 15 minutes after the card — too old; ask again"
            else:
                if peek(role, cid) is None:    # a mark the session already has (and maybe spent) stays as it is
                    save(role, mark_of(want, done))
                text = f"{what}: ✅ confirmed by @{by} — repeat the command with AIMOST_CONFIRM={cid}"
            owner_ids = set(want.get("owners") or [])
            put(role, text, sender=by, kind="answer", via=want["via"], thread=post_id, post=post_id,
                role="owner" if not owner_ids or done.get("user_id") in owner_ids else "person")
            f.unlink(missing_ok=True)
            handled.append(cid)
            break
    return handled
