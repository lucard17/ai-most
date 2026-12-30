"""Confirmation of a dangerous action by a button of the owner in chat (spec: authority).

A post of the owner in chat is the owner's word, but before a deploy, a merge, an apply or a restart the intent must be
visible *before* the action. ``aimost confirm --spec <action.json>`` posts the action described by fields
(``confirm_spec``: what, why, steps, what stays, rollback, merge requests) with ✅/❌ from the role's bot and waits; an
accepted press writes a record, and the guard lets one command through with the prefix ``AIMOST_CONFIRM=<id>``. A merge
is covered only for the merge requests the description names in ``merges``, any other dangerous command only when it
is one of the description's ``commands`` (each once; ``ran`` lists those that have run).

    <marks>/<role>/<id>.json           {id, action, details, by, at (unix s), used, used_at, mrs, merges, commands, ran,
                                        withdrawn}
    <marks>/<role>/pending/<id>.json   the session's record of the confirmation, written at the post of its card:
                                        {id, post, via, posted, wait_end, allowed, edge, seen, …, outcome} — the outcome
                                        is the answer with who pressed, or the close; kept a week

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

import math
from . import oslock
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
from .confirm_spec import LIFE_MAX_S, parse_life
from .names import P

TTL_S = 900                      # the default life of a confirmation; the setting is AIMOST_CONFIRM_TTL_S (``ttl_s``)
WAIT_MAX_S = 900                 # the default wait of ``aimost confirm``: the life, but no longer than this
MERGE_KIND = "merge-command"     # the ``kind`` of a mark the bridge writes for a ``/merge`` command post
MERGE_REF = re.compile(r"[A-Za-z0-9._-]+[!#][0-9]+")
PENDING_KEEP_S = 7 * 24 * 3600   # the session's record of a confirmation is kept a week (a late press is told "too old")
CLOSED = P("closed")             # props of a confirmation card the edge closed: {outcome, why, by, at} (spec: edge)
ID_RE = re.compile(r"^[0-9a-f]{8}$")
# the command prefix that spends a confirmation: AIMOST_CONFIRM=<id>; on a server with another props prefix (D17) also
# <PREFIX>_CONFIRM=<id> — the spelling the earlier version taught its roles
_VARS = ["AIMOST"] + ([names.PREFIX.upper()] if names.PREFIX != "aimost" else [])
PREFIX_RE = re.compile(r"(?:" + "|".join(_VARS) + r")_CONFIRM=([0-9a-f]{8})")
LEADING_RE = re.compile(r"^(?:" + "|".join(_VARS) + r")_CONFIRM=([0-9a-f]{8})\b")

# The parts of the `aimost connection` patterns. _GAP is what may stand between two words: white space, quotes, a line
# continuation, a comma of a list, up to eight redirections. Every part ends where the next one cannot start, and the
# repeats that could overlap are counted, so a match takes time linear in the command.
_GAP = r"""[\s"'\\$,]*(?:\d*&?[<>]+[&|]?\s*[^\s;&|<>]+(?=\s)[\s"'\\$,]*){0,8}"""
_AIMOST = r"\baimost(?:\.\w+)?\b"
_SET = r"\b(?:un)?set(?![\w.:/-])"
_WORD = r"""[^\s;&|<>"'\\$,]+(?![^\s;&|<>"'\\$,])"""       # a whole word: giving back its tail cannot help
_OPTS = r"(?:--(?:from(?:=|" + _GAP + r")" + _WORD + r"|[\w-]*(?![\w-]))" + _GAP + r"){0,3}"
_KEY = r"""(?<![^\s"'\\$,])(?-i:ASK_RELAY_ROLE_|(?=[0-9_]*[A-Z])[A-Z0-9_]{2,}(?!\w))"""   # capitals: "connection set up by" is prose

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
    # `aimost connection set|unset` changes whose word counts (authority spec); the second line finds it when the program
    # has another name ($A, a path to __main__.py) by the words that follow
    _AIMOST + _GAP + r"\bconnection" + _GAP + _SET,
    r"\bconnection" + _GAP + _SET + _GAP + _OPTS + _WORD + _GAP + _OPTS + _KEY,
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


def one_line(text: object, limit: int = 300) -> str:
    """A plugin's reason as one printable line: control and format characters (escapes, bidi marks) removed, white
    space folded, at most ``limit`` characters."""
    import unicodedata
    t = "".join(c if not unicodedata.category(c).startswith("C") else " " for c in str(text or ""))
    return " ".join(t.split())[:limit]


class NoGrant:
    """A grant's answer "I do not let it through, and here is why": false, so a check ``if fn(...)`` never passes it;
    the confirmation guard and the peer guard print ``plugin <source>: <why>`` in their refusal. ``source`` is set by
    the plugin registry."""

    def __init__(self, why: str, source: str = ""):
        self.why, self.source = one_line(why), source

    def __bool__(self) -> bool:
        return False

    def __repr__(self) -> str:
        return f"NoGrant({self.why!r}, source={self.source!r})"


# Why a plugin refused: fn(role, command, hook input) -> a reason (one line) or None. Asked only when no grant let the
# command through; the reasons go into the guard's refusal, never let anything pass.
GRANT_REFUSALS: List[Callable[[str, str, dict], Optional[str]]] = []


def refusal_lines(role: str, cmd: str, inp: dict, got: List[NoGrant]) -> str:
    """The plugins' reasons for not granting: ``NoGrant`` answers of the grants and the ``GRANT_REFUSALS``, one line each
    (``plugin <name>: <why>``, at most 300 characters); "" when none gave one."""
    lines = [one_line(f"plugin {g.source or 'grant'}: {g.why}") for g in got if g.why]
    for fn in GRANT_REFUSALS:
        try:
            why = fn(role, cmd, inp)
            if isinstance(why, NoGrant):
                why = why.why
            why = one_line(why)
        except Exception:
            continue
        if why:
            lines.append(one_line(f"plugin {getattr(fn, 'aimost_source', '') or 'grant'}: {why}"))
    return "".join("\n" + x for x in dict.fromkeys(lines))


# ── patterns ───────────────────────────────────────────────────────────────────────────────────────────────────────────
HINT_MARK = "# hint:"
HINT_MAX = 300


def _file_entries(path: Path, hints: bool = False) -> List[Tuple[str, str]]:
    """(pattern, hint) of each pattern line. With ``hints`` a line ``# hint: <text>`` gives its text to the first pattern
    line after it when no blank line stands between them (other comment lines may); every other comment is free text."""
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out, hint = [], ""
    for x in lines:
        s = x.strip()
        if not s:
            hint = ""
        elif s.startswith("#"):
            if hints and s.startswith(HINT_MARK):
                hint = " ".join(s[len(HINT_MARK):].split())[:HINT_MAX]
        else:
            out.append((s, hint))
            hint = ""
    return out


def _file_patterns(path: Path) -> List[str]:
    return [p for p, _ in _file_entries(path)]


def patterns(kind: str) -> List[str]:
    """``kind`` is ``patterns`` or ``deny``: the user's file, then the built-in defaults."""
    defaults = DEFAULT_DENY if kind == "deny" else DEFAULT_CONFIRM
    user = _file_patterns(paths.config_dir() / f"confirm-{kind}")
    return user + [p for p in defaults if p not in user]


def deny_hints() -> Dict[str, str]:
    """pattern → hint of the user's ``confirm-deny`` (only the patterns that have one; ``confirm-patterns`` takes none).
    A user line equal to a built-in pattern gives it the user's hint."""
    out: Dict[str, str] = {}
    for p, h in _file_entries(paths.config_dir() / "confirm-deny", hints=True):
        if h and p not in out:
            out[p] = h
    return out


def denied_commands(commands: Sequence[str]) -> List[Tuple[int, str, str, str]]:
    """(1-based index, command, pattern, hint) of each entry of ``commands`` a ``confirm-deny`` pattern matches: a
    confirmation cannot let such a command through, so it is not asked for (authority spec). Steps are words and are
    never matched."""
    pats, hints = patterns("deny"), deny_hints()
    out = []
    for i, c in enumerate(commands or [], 1):
        hit = match(str(c), pats)
        if hit:
            out.append((i, str(c), hit, hints.get(hit, "")))
    return out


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
    paths.replace(tmp, p)
    return p


def save_new(role: str, rec: dict) -> bool:
    """Write the mark only when the role has none of that id — in one step, so a mark written meanwhile (a tombstone of
    a withdrawal, a mark the other reader wrote) is never replaced. → written."""
    d = paths.private_dir(paths.marks_dir() / inbox.valid_name(role))
    paths.private_dir(paths.marks_dir())
    tmp = d / f".{rec['id']}.{os.getpid()}.{secrets.token_hex(4)}.tmp"
    tmp.write_text(json.dumps(rec, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    try:
        os.link(tmp, d / f"{rec['id']}.json")       # fails when the mark exists: no check-then-write window
        return True
    except FileExistsError:
        return False
    finally:
        tmp.unlink(missing_ok=True)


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


def ttl_s() -> float:
    """The default life of a confirmation, from the post of its card: ``AIMOST_CONFIRM_TTL_S``, 900 seconds when unset or
    not a positive finite number of seconds up to a week (nan would pass every age check)."""
    return parse_life(os.environ.get("AIMOST_CONFIRM_TTL_S") or TTL_S, text=True) or float(TTL_S)


def life_of(rec: Optional[dict]) -> float:
    """The life of one confirmation, as its record or mark carries it (``life``); a record of an older release, which
    carries none, lives the 15 minutes its card showed (``TTL_S``), whatever the setting says now."""
    return parse_life((rec or {}).get("life")) or float(TTL_S)


def expired(life: float) -> str:
    """The refusal of a confirmation used up or past its life."""
    return f"used or older than {ttl_words(life)}"


def merge_ttl_s() -> float:
    """How old a ``/merge`` command post may be when the bridge takes it and when the guard spends its mark:
    ``AIMOST_MERGE_TTL_S``, by default the life of a confirmation (``ttl_s``), never longer."""
    cap = ttl_s()
    try:
        v = float(os.environ.get("AIMOST_MERGE_TTL_S") or cap)
    except ValueError:
        v = cap
    if not math.isfinite(v):
        v = cap                          # nan would pass every age check, inf would be clamped anyway
    return min(max(v, 0.0), cap)


def ttl_words(seconds: float) -> str:
    """A life in words: "7 days", "1 hour", "15 minutes", "90 s"."""
    s = float(seconds)
    if s >= 86400 and s % 86400 == 0:
        d = int(s // 86400)
        return f"{d} day{'' if d == 1 else 's'}"
    if s >= 3600 and s % 3600 == 0:
        h = int(s // 3600)
        return f"{h} hour{'' if h == 1 else 's'}"
    if s >= 60 and s % 60 == 0:
        mins = int(s // 60)
        return f"{mins} minute{'' if mins == 1 else 's'}"
    return f"{s:g} s"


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


def _withdrawn_key(cid: str) -> str:
    return "\0withdrawn:" + cid


def withdrawn(role: str, cid: str) -> bool:
    """Confirmation ``cid`` of the role was withdrawn (``aimost post --cancel``): its mark says so, or the ledger does —
    a marks file set back from a copy does not undo a withdrawal."""
    return bool((peek(role, cid) or {}).get("withdrawn")) or _withdrawn_key(cid) in ledger_read(role)


def ledger_update(role: str, change: Callable[[Dict[str, List[str]]], None]) -> None:
    """Read, change and write the ledger under one lock shared by every writer, so a run written by ``spend`` and a
    withdrawal written by ``withdraw`` at the same moment both stay."""
    p = ledger_path(role)
    paths.private_dir(p.parent)
    with open(p.with_name("." + p.name + ".lock"), "a") as lock:
        oslock.flock(lock, oslock.LOCK_EX)
        d = ledger_read(role)
        change(d)
        ledger_write(role, d)


def ledger_write(role: str, d: Dict[str, List[str]]) -> None:
    """Only under ``ledger_update``'s lock."""
    p = ledger_path(role)
    paths.private_dir(p.parent)
    d = dict(list(d.items())[-500:])
    tmp = p.with_name("." + p.name + ".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    paths.replace(tmp, p)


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
    if isinstance((post.get("props") or {}).get(CLOSED), dict):
        return "withdrawn"                  # the card is closed: the confirmation was withdrawn after its ✅
    # the life is the mark's, and the rule line the presser saw must name that very life: a mark file given a longer
    # life than its card showed does not check
    life = life_of(mark)
    if now * 1000 - float(rec.get("record_at") or 0) > life * 1000:
        return expired(life)
    if rec.get("hash") != attest.text_hash(strip_outcome(post.get("message") or "")):
        return "not attested"
    if list(rec.get("block") or []) != listed_commands(mark.get("commands") or []) \
            or rec.get("rule") != rule_line(mark.get("merges") or [], life):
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
        return expired(merge_ttl_s())
    return None


def spend(role: str, cid: str, now: Optional[float] = None, command: Optional[str] = None,
          merge: Optional[str] = None) -> Optional[str]:
    """Use confirmation ``cid`` of the role. None — spent now (the command may run); otherwise why not: ``missing``,
    ``withdrawn`` (``aimost post --cancel`` withdrew it, here or on its card), ``used or older than <its life>`` (``expired``), ``not attested`` (the mark has no press record on the chat server that checks, or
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
        oslock.flock(f, oslock.LOCK_EX)
        try:
            rec = json.loads(f.read() or "{}")
        except ValueError:
            return "missing"
        if not isinstance(rec, dict):
            return "missing"
        if rec.get("withdrawn") or _withdrawn_key(cid) in ledger_read(role):
            return "withdrawn"
        if rec.get("used") is not False or now - float(rec.get("at") or 0) > life_of(rec):
            return expired(life_of(rec))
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
            return expired(life_of(rec)) if cmd is None else "already run"
        why = verify(role, rec, cid, now)
        if why:
            return why
        rk = str(rec["record"])
        ledger_update(role, lambda d: d.__setitem__(rk, [k for k in d.get(rk) or [] if isinstance(k, str)] + [key]))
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


def withdraw(role: str, cid: str, why: str, now: Optional[float] = None) -> Tuple[str, List[str]]:
    """Withdraw the session's mark of confirmation ``cid`` (``aimost post --cancel`` after ✅), under the lock ``spend``
    takes. → (``missing`` | ``spent`` | ``withdrawn``, what has run under it): a spent mark — every listed command or
    merge has run — is left as it is; otherwise the mark stops passing for what has not run. What has run is read from
    the mark and from the ledger, so a marks file set back does not hide a run. With no mark yet (a ✅ that a waiting
    ``aimost confirm`` or the bridge has not written down) a tombstone is written, which no writer of a mark replaces.
    The withdrawal is also journaled in the ledger, so a marks file restored from a copy does not bring the mark back."""
    if not ID_RE.match(cid or ""):
        return "missing", []
    now = time.time() if now is None else now
    p = record_path(role, cid)
    paths.private_dir(paths.marks_dir())
    paths.private_dir(p.parent)
    if save_new(role, {"id": cid, "at": now, "used": False, "withdrawn": {"why": why, "at": now}}):
        _journal_withdrawal(role, cid, why)
        return "withdrawn", []
    with open(p, "r+", encoding="utf-8") as f:
        oslock.flock(f, oslock.LOCK_EX)
        try:
            rec = json.loads(f.read() or "{}")
        except ValueError:
            rec = None
        if not isinstance(rec, dict):
            return "missing", []
        done = set(k for k in ledger_read(role).get(str(rec.get("record")), []) if isinstance(k, str))
        ran_cmds = {normalize_command(c) for c in rec.get("ran") or [] if isinstance(c, str)}
        merged = {ref_key(x) for x in rec.get("merged") or []}
        cmds = [str(c) for c in rec.get("commands") or [] if str(c).strip()]
        merges = [str(x) for x in rec.get("merges") or []]
        ran = [c for c in cmds if normalize_command(c) in ran_cmds or normalize_command(c) in done]
        ran += [x for x in merges if ref_key(x) in merged or MERGE_KEY + ref_key(x) in done]
        if rec.get("used") is True or (bool(cmds or merges) and len(ran) == len(cmds) + len(merges)):
            return "spent", ran
        if not rec.get("withdrawn"):
            rec["withdrawn"] = {"why": why, "at": now}
            f.seek(0)
            f.truncate()
            f.write(json.dumps(rec, ensure_ascii=False))
        _journal_withdrawal(role, cid, why)
        return "withdrawn", ran


def _journal_withdrawal(role: str, cid: str, why: str) -> None:
    ledger_update(role, lambda d: d.setdefault(_withdrawn_key(cid), [why]))


# ── the post ───────────────────────────────────────────────────────────────────────────────────────────────────────────
def render_confirm(cid: str, action: str, details: str, agent: Optional[str], url: str, auth: Dict[str, str],
                   done: Optional[dict] = None, to: Optional[List[str]] = None, life: float = TTL_S) -> Tuple[str, list]:
    """Message and attachments of a confirmation post: ✅/❌ buttons, or the outcome once pressed. Shared with the edge,
    which re-renders the post on a press."""
    head = f"🛡 **Confirm?** {action}" + (f"\n{details}" if details else "")
    if done:
        verdict = "✅ confirmed" if done.get("answer") == "yes" else "❌ declined"
        return f"{head}\n\n{verdict} — @{done.get('by')}", []
    ctx = {"kind": "confirm", "id": cid, "action": action, "details": details, "agent": agent, **auth}
    if to:
        ctx["to"] = list(to)
    return head + f"\n_{rule([], life)}_", [{"actions": [
        {"id": "yes", "name": "✅ Confirm", "type": "button", "style": "good",
         "integration": {"url": url, "context": dict(ctx, answer="yes")}},
        {"id": "no", "name": "❌ Cancel", "type": "button", "style": "danger",
         "integration": {"url": url, "context": dict(ctx, answer="no")}}]}]


TEMPLATE = ("🛡 **Confirm: {do}**\n{why}\n{cards}\n**What happens:**\n{steps}\n\n{commands}**Stays the same:** {keeps}\n"
            "**Rollback:** {rollback}\n_{rule}_")
CARD = "- **MR:** [{ref}]({url}) «{title}» · {state} · CI on `{sha}` — {ci}"
CARD_UNKNOWN = "- **MR:** {ref} — not checked (no answer about it)"
RULE = "One “yes” — one action, 15 minutes."   # the rule line of a confirmation of the default life, no merges
DONE = {"yes": "✅ confirmed", "no": "❌ declined"}


def rule(merges: Sequence[str], life: float = TTL_S) -> str:
    """The line under the buttons: a merge is promised only for the merge requests in ``merges`` — not for numbers found
    in the text — and the confirmation's life is named."""
    if merges:
        return f"Merge of {', '.join(merges)} — once each; anything else — one “yes”, one action; {ttl_words(life)}."
    return f"One “yes” — one action, {ttl_words(life)}."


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
                        auth: Dict[str, str], to: Optional[List[str]] = None, life: float = TTL_S) -> Tuple[str, list]:
    """A confirmation post from a described action: the text by ``TEMPLATE`` and ✅/❌. On a press the edge keeps the
    text the presser saw and adds the outcome (``confirm_done``) — it does not rebuild the post from fields."""
    lines = [card_line(c) for c in cards]
    msg = TEMPLATE.format(do=spec["do"], why=spec["why"], cards=("\n" + "\n".join(lines) + "\n") if lines else "",
                          steps="\n".join(f"{i}. {x}" for i, x in enumerate(spec["steps"], 1)), keeps=spec["keeps"],
                          commands=commands_block(spec.get("commands") or []), rollback=spec["rollback"], rule=rule(spec.get("merges") or [], life))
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


def rule_line(merges: Sequence[str], life: float = TTL_S) -> str:
    """The last line of a confirmation post for these ``merges`` and this life, as the template draws it."""
    return f"_{rule(merges, life)}_"


def drawn_life(message: str, merges: Sequence[str], asked: float) -> float:
    """The life a confirmation card shows in its rule line: the one asked for, or the default an edge older than the
    life setting draws whatever is asked; a line naming neither — the one asked for (such a card never attests)."""
    line = split_rule(message)[1]
    for life in (asked, float(TTL_S)):
        if line == rule_line(merges, life):
            return life
    return asked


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


def deny_refusal(hits: Sequence[Tuple[int, str, str, str]]) -> str:
    """The refusal of ``aimost confirm`` for denied entries of ``commands``: each entry, its pattern and the hint."""
    out = []
    for i, c, pat, hint in hits:
        out.append(f"commands[{i}] «{c}» matches «{pat}» (confirm-deny): it never runs from a chat-started turn, and a "
                   "confirmation cannot let it through" + (f". Hint: {hint}" if hint else ""))
    return "nothing posted — " + "; ".join(out)


def request(role: str, spec: dict, via: str = "", channel: str = "", thread: str = "",
            to: Sequence[str] = (), timeout: Optional[float] = None, log: Callable[[str], None] = lambda m: None,
            pressed: Optional[dict] = None, life: Optional[float] = None) -> str:
    """Post a confirmation of a described action (``confirm_spec.check`` passed) and wait for an allowed press. Returns
    the confirmation id on ✅; raises ConfirmError with code 1 on ❌, 2 on timeout, on a card closed meanwhile or ``to``
    outside the allowed list (no post), 3 when the role may not post, 4 when a merge request in ``merges`` is already
    merged or closed or an entry of ``commands`` matches ``confirm-deny`` (no post).

    The session's record of the confirmation (``pending/<id>.json``) is written when the card is posted and settled with
    the outcome. The confirmation's life is ``life``, else the description's ``ttl``, else ``AIMOST_CONFIRM_TTL_S`` (900
    s); the card names it, and the record and the mark keep it. The default wait is that life, at most ``WAIT_MAX_S``.
    A wait that reaches the end of the life (from the post) closes the card as expired; a shorter one leaves it open, a
    later press comes as an event, and the bridge closes the card at the end of the life."""
    asked = parse_life(spec.get("ttl") if life is None else life)
    if asked is None and (life is not None or spec.get("ttl") is not None):
        raise ConfirmError(f"the life of a confirmation is a positive number of seconds, at most {LIFE_MAX_S}", 2)
    asked = asked or ttl_s()
    hits = denied_commands(spec.get("commands") or [])
    if hits:
        raise ConfirmError(deny_refusal(hits), 4)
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
    # the life goes beside the description, not in it: an edge older than the setting refuses a field it does not know
    # in the description, and ignores one beside it (it then draws its own 15 minutes — ``drawn_life``)
    payload = {"kind": "confirm", "id": cid, "spec": {k: v for k, v in spec.items() if k != "ttl"}, "cards": cards,
               "to": names, "mention": tag, "ask_button": cardreq.ask_button(conn), "life_s": asked}
    try:
        card = cardreq.ask(api, conn, edge, me, channel_id, payload, thread, props={"agent": role})
    except cardreq.EdgeDown as e:
        raise ConfirmError(str(e), 3)
    pid, msg = card["id"], card.get("message") or ""
    link = conn.get("URL", "").rstrip("/") + "/" + conn.get("TEAM", "") + "/pl/" + pid
    every = float(os.environ.get("AIMOST_CONFIRM_EVERY_S", "3"))
    shown = drawn_life(msg, spec.get("merges") or [], asked)
    if shown != asked:
        log(f"the edge drew the card with a life of {ttl_words(shown)}, not the {ttl_words(asked)} asked (an edge older "
            f"than this bridge draws its own) — the confirmation lives {ttl_words(shown)}, as the card says")
    timeout = min(shown, float(WAIT_MAX_S)) if timeout is None else timeout
    posted = time.time()
    deadline = posted + timeout
    buttons = [[a["id"], a["name"]] for att in (card.get("props") or {}).get("attachments") or []
               for a in att.get("actions") or [] if a.get("id") in ("yes", "no")]
    seen = (attest.text_hash(without_rule(msg)), listed_commands(spec.get("commands") or []),
            rule_line(spec.get("merges") or [], shown), buttons)
    want = {"id": cid, "role": role, "owners": sorted(ids[n] for n in connections.owners(conn, role) if n in ids), "action": action, "details": details, "mrs": spec.get("mrs") or [],
            "merges": spec.get("merges") or [], "commands": spec.get("commands") or [], "post": pid,
            "via": conn["NAME"], "allowed": sorted(allowed), "edge": edge, "me": me, "seen": list(seen),
            "posted": posted, "wait_end": deadline, "life": shown}
    # the record from the post on: ``aimost post --cancel <id>`` finds the card through it, and the bridge reads a press
    # on it once the wait has ended
    save_pending(role, want)
    log(f"waiting for ✅ (id {cid}, post {pid}) {link} — hand the link to whoever presses")

    def settled(got: Tuple[str, dict]) -> str:
        """What a press or a close seen on the card means for this command: the id on ✅, else ConfirmError."""
        verdict, done = got
        if verdict == "closed":
            settle(role, cid, {"closed": done.get("outcome"), "why": done.get("why") or "", "at": time.time()})
            raise ConfirmError(closed_text(done), 2)
        if verdict == "no":
            settle(role, cid, press_outcome(done, "no"))
            raise ConfirmError("❌ declined", 1, {"id": cid, "answer": "no", "by": done.get("by"),
                                                 "user_id": done.get("user_id")})
        if verdict == "changed":
            settle(role, cid, {"changed": True, "at": time.time()})
            raise ConfirmError("the post was not what this confirmation sent when it was pressed — not counted", 2)
        # the mark only where none is: a tombstone of a withdrawal written meanwhile stays
        if withdrawn(role, cid) or (not save_new(role, mark_of(want, done)) and withdrawn(role, cid)):
            raise ConfirmError("⏹ withdrawn — the confirmation was withdrawn after its ✅ (aimost post --cancel); ask "
                               "again if the action is needed", 2)
        settle(role, cid, press_outcome(done, "yes"))
        if pressed is not None:
            pressed.update({"id": cid, "answer": "yes", "by": done.get("by"), "user_id": done.get("user_id"),
                            "record": done["record"]})
        return cid

    while time.time() < deadline:
        got = look(api, want)
        if got:
            return settled(got)
        time.sleep(every)
    # a press between the last read and the end of the wait: the bridge reads none until the wait has ended
    got = look(api, want)
    if got:
        return settled(got)
    words = ttl_words(shown)
    if timeout < shown:
        # the card stays open for the life of a confirmation: a later press reaches the session as an event, and the
        # bridge writes the mark from the edge's record (authority spec); at the end of the life the bridge closes it
        raise ConfirmError(f"⌛ not pressed within the wait — the card stays open for {words} from its post; a press on "
                           "it comes into the inbox as an event, and after ✅ the command with "
                           f"AIMOST_CONFIRM={cid} passes; at the end of the {words} the bridge closes the card", 2)
    try:
        cardreq.change(api, conn, card, {"kind": "close", "outcome": "expired", "why": ""}, props={"agent": role})
    except cardreq.EdgeDown as e:
        if e.refused:
            raise ConfirmError(f"⌛ not pressed within the life of the confirmation ({words}) — {e}", 2)
        raise ConfirmError(f"⌛ not pressed within the life of the confirmation ({words}) — the edge did not answer the "
                           "close, so the bridge closes the card later; ask again if the action is still needed", 2)
    got = look(api, want)                    # a press just before the close: the edge kept the card as pressed
    if got and got[0] != "closed":
        return settled(got)
    settle(role, cid, {"closed": "expired", "why": "", "at": time.time()})
    raise ConfirmError("⌛ expired without an answer — the card is closed; ask again if the action is still needed", 2)


def look(call: Callable[..., object], want: dict) -> Optional[Tuple[str, dict]]:
    """What the card of ``want`` shows now, read from its thread: (``yes`` | ``no`` | ``changed``, the edge's record) for
    the first press that counts, (``closed``, the card's ``aimost_closed``) for a card the edge closed, None — nothing
    yet. A failed read raises."""
    pid = want["post"]
    posts = attest.thread_of(call, pid)
    card = next((x for x in posts if x.get("id") == pid), None)
    mark = card_closed(card, want["edge"]) if card else None
    if mark:                            # a closed card — also a ✅ withdrawn since — counts for nothing any more
        return "closed", mark
    for done in attest.records(posts, want["edge"], pid):
        verdict = judge(want, done)
        if verdict is not None:
            return verdict, done
    return None


def card_closed(post: dict, edge: str) -> Optional[dict]:
    """The edge's ``aimost_closed`` of a confirmation card it wrote, else None."""
    if not attest.card_of(post, edge):
        return None
    m = (post.get("props") or {}).get(CLOSED)
    return m if isinstance(m, dict) else None


def closed_text(mark: dict) -> str:
    """The outcome line of a closed confirmation: ⌛ expired, ⏹ cancelled or ⏹ withdrawn, with the reason."""
    o, why = mark.get("outcome") or mark.get("closed"), mark.get("why") or ""
    if o == "expired":
        return "⌛ expired without an answer"
    if o == "withdrawn":
        return f"⏹ withdrawn: {why}"
    if o == "gone":
        return "the card is gone"
    return f"⏹ cancelled: {why}"


def outcome_text(out: dict) -> str:
    """The outcome a record holds, in the words the card shows."""
    if out.get("closed"):
        return closed_text(out)
    if out.get("changed"):
        return "the card was not what the confirmation sent when it was pressed — not counted"
    return f"{DONE.get(out.get('answer'), DONE['no'])} by @{out.get('by') or '?'}"


def press_outcome(done: dict, answer: str) -> dict:
    return {"answer": answer, "by": done.get("by"), "user_id": done.get("user_id"), "record": done.get("record"),
            "at": time.time()}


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
            "via": want["via"], **({"life": want["life"]} if want.get("life") is not None else {})}


# ── the session's record of a confirmation ───────────────────────────────────────────────────────────────────────────
def _pending_dir(role: str) -> Path:
    return paths.marks_dir() / inbox.valid_name(role) / "pending"


def _lock(role: str):
    """An exclusive lock on the role's records: a settle reads and writes under it, so one outcome wins."""
    f = open(paths.private_dir(_pending_dir(role)) / ".lock", "a")
    oslock.flock(f, oslock.LOCK_EX)
    return f


def _write_record(role: str, rec: dict) -> None:
    d = paths.private_dir(_pending_dir(role))
    tmp = d / f".{rec['id']}.tmp"
    tmp.write_text(json.dumps(rec, ensure_ascii=False))
    os.chmod(tmp, 0o600)
    paths.replace(tmp, d / f"{rec['id']}.json")


def _age(f: Path, rec: Optional[dict] = None) -> float:
    try:
        at = float((rec or {}).get("posted") or 0) or f.stat().st_mtime
    except (OSError, TypeError, ValueError):
        return 0.0
    return time.time() - at


def save_pending(role: str, want: dict) -> None:
    """The session's record of a confirmation, written when its card is posted (authority spec): the card's post, the
    connection, the time of the post, the end of the wait, and later the outcome. Records older than a week go."""
    d = paths.private_dir(_pending_dir(role))
    for old in d.glob("*.json"):
        try:
            rec = json.loads(old.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            rec = None
        if _age(old, rec if isinstance(rec, dict) else None) > PENDING_KEEP_S:
            old.unlink(missing_ok=True)
    _write_record(role, want)


def pending_record(role: str, cid: str) -> Optional[dict]:
    """The session's record of confirmation ``cid`` (None — none such)."""
    if not ID_RE.match(cid or ""):
        return None
    try:
        rec = json.loads((_pending_dir(role) / f"{cid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) else None


def settle(role: str, cid: str, outcome: dict, force: bool = False) -> bool:
    """Write the outcome into the record (a press told, or the close of the card). Without ``force`` only a record that
    has none: whoever saw the press first settles it, and the others leave it. → written."""
    with _lock(role):
        rec = pending_record(role, cid)
        if rec is None or (rec.get("outcome") and not force):
            return False
        rec["outcome"] = outcome
        _write_record(role, rec)
        return True


def _records(role: str) -> List[dict]:
    try:
        files = sorted(_pending_dir(role).glob("*.json"))
    except OSError:
        return []
    out = []
    for f in files:
        try:
            rec = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(rec, dict) and all(k in rec for k in ("id", "post", "edge", "allowed", "seen", "action")):
            out.append(rec)
    return out


def _waited(want: dict, now: float) -> bool:
    """The wait of ``aimost confirm`` has ended (a record of an older release has no end of the wait: it has)."""
    try:
        return now >= float(want.get("wait_end") or 0)
    except (TypeError, ValueError):
        return True


def _tell(conn: dict, role: str, call: Callable[..., object], want: dict, put: Callable[..., None]) -> Optional[str]:
    """Tell the session a press on the card of ``want`` (one ``answer`` event) and settle the record; on ✅ within the
    life of the confirmation the session's mark too, unless the session already has one. → the id when a press counted
    (or was found not to count), else None."""
    got = look(call, want)
    if not got:
        return None
    verdict, done = got
    cid, pid = want["id"], want["post"]
    if verdict == "closed":
        settle(role, cid, {"closed": done.get("outcome"), "why": done.get("why") or "", "at": time.time()})
        return cid
    if verdict == "changed":
        settle(role, cid, {"changed": True, "at": time.time()})    # a press that does not count puts no event
        return cid
    by = done.get("by") or "?"
    what = f"confirmation {cid} «{want['action']}»"
    if verdict == "no":
        text = f"{what}: ❌ declined by @{by} — do not run it"
    elif withdrawn(role, cid):
        settle(role, cid, {"closed": "withdrawn", "why": "", "at": time.time()})
        return cid                       # the session withdrew it itself: no mark, no event
    elif time.time() - float(want.get("posted") or 0) > life_of(want):
        text = f"{what}: ✅ by @{by}, but later than {ttl_words(life_of(want))} after the card — too old; ask again"
    else:
        # a mark the session already has (spent, or the tombstone of a withdrawal) stays as it is
        if not save_new(role, mark_of(want, done)) and withdrawn(role, cid):
            settle(role, cid, {"closed": "withdrawn", "why": "", "at": time.time()})
            return cid
        text = f"{what}: ✅ confirmed by @{by} — repeat the command with AIMOST_CONFIRM={cid}"
    owner_ids = set(want.get("owners") or [])
    put(role, text, sender=by, kind="answer", via=want["via"], thread=pid, post=pid,
        role="owner" if not owner_ids or done.get("user_id") in owner_ids else "person")
    settle(role, cid, press_outcome(done, verdict))
    return cid


def late_presses(conn: dict, role: str, call: Callable[..., object], post_id: str,
                 put: Callable[..., None]) -> List[str]:
    """The bridge's reader of a press on a confirmation card nobody waits for any more (authority spec): one ``answer``
    event per record of that card with no outcome whose wait has ended, and on ✅ within the life of a confirmation the
    session's mark, written from the edge's record unless the session already has one. → the ids handled."""
    now, handled = time.time(), []
    for want in _records(role):
        if want.get("post") != post_id or want.get("via") != conn.get("NAME") or want.get("outcome") \
                or not _waited(want, now):
            continue
        cid = _tell(conn, role, call, want, put)
        if cid:
            handled.append(cid)
    return handled


def expire_pending(conn: dict, role: str, call: Callable[..., object], put: Callable[..., None],
                   now: Optional[float] = None, log: Optional[Callable[[str], None]] = None) -> List[str]:
    """The bridge's pass over the role's confirmations of this connection past their life (each its own, from the post)
    with no outcome, within the record's week (authority spec): a press on the card is read first and told as before;
    otherwise the card is closed as expired and the close written into the record. With the edge not answering the
    record keeps no outcome, and the next pass tries again. → the ids settled."""
    now = time.time() if now is None else now
    out = []
    for want in _records(role):
        posted = float(want.get("posted") or 0)
        if want.get("via") != conn.get("NAME") or want.get("outcome") or now < posted + life_of(want) \
                or now - posted > PENDING_KEEP_S:
            continue
        cid = want["id"]
        try:
            if _tell(conn, role, call, want, put):
                out.append(cid)
                continue
            card = call("GET", f"/posts/{want['post']}") or {}
        except urllib.error.HTTPError as e:
            if e.code == 404:               # gone; a 403 may pass (a channel the bot left and rejoins): tried again
                settle(role, cid, {"closed": "gone", "why": "", "at": time.time()})
                out.append(cid)
            continue
        if card.get("delete_at"):
            settle(role, cid, {"closed": "gone", "why": "", "at": time.time()})
            out.append(cid)
            continue
        try:
            cardreq.change(call, conn, card, {"kind": "close", "outcome": "expired", "why": ""}, props={"agent": role})
        except cardreq.EdgeDown as e:
            if e.refused and log:            # a refusal does not pass by itself: said each pass, so it is seen
                log(f"confirmation {cid}: the card is not closed — {e}")
            continue                         # the next pass tries again
        got = look(call, want)
        if got and got[0] != "closed":      # pressed just before the close: told as a press
            _tell(conn, role, call, want, put)
        else:
            settle(role, cid, {"closed": "expired", "why": "", "at": time.time()})
        out.append(cid)
    return out
