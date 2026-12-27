"""``aimost ask`` — the question registry for hooks and a local panel (questions spec, "The `aimost ask` command";
extensions: a command other tools may rely on).

  aimost ask new --role <role> (--spec <file.json> | --dialog <file.json> | "<question>" "<option>"…) [--local]
                 [--session <id> --tool <id>] [--json]
      writes the record and posts a card as the mirror rules decide (``--local``: none); prints q, post, link, mirror,
      state
  aimost ask ls [--open] [--role <role>] [--json]
      every role's questions, newest last; a question with a card takes its state from the server
  aimost ask show <q> [--json]
  aimost ask answer <q> (--option <n> | --text "<text>") [--part <n>] --where panel [--json]
      the one-answer rule: exit 0 accepted, 1 already (answered first elsewhere), 2 refused
  aimost ask cancel <q> "<why>" [--json]
  aimost ask place <role> [--transcript <path>] [--json]
      whether the owner sits in the role's session (less than AIMOST_ASK_TERMINAL_S since they last typed into it) and
      where the ask guard sends its question: role, sits, place (terminal|chat), typed_at, chat_at (0 — never), via,
      thread, window_s; without --transcript — the Claude Code session of the role's name. Reads files only

A terminal answer is recorded only by the bridge's hook after the dialog: the command takes ``--where panel`` alone, and
never the answerer's login — ``by`` is the owner of the role's connection, or the operating-system user without one. In a
role session's shell ``new`` and ``answer`` are refused by the ask guard.
"""

from __future__ import annotations

import json
import os
import sys
import time
from typing import Dict, List, Optional

from . import askstore, attest, claude_store, connections, inbox, mirror, questions

FIELDS = ("q", "role", "asked", "title", "spec", "to", "at", "ttl", "blocking", "state", "post", "link", "mirror",
          "session", "tool", "where", "answer", "by")


def _err(msg: str, code: int = 2) -> int:
    print(f"aimost ask: {msg}", file=sys.stderr)
    return code


def _take(argv: List[str], flag: str, value: bool = True):
    """Remove ``flag`` (and its value) from argv: the value, True for a bare flag, None when absent."""
    for i, a in enumerate(argv):
        if a == flag:
            if not value:
                del argv[i]
                return True
            if i + 1 >= len(argv):
                raise ValueError(f"{flag} needs a value")
            v = argv[i + 1]
            del argv[i:i + 2]
            return v
        if value and a.startswith(flag + "="):
            del argv[i]
            return a[len(flag) + 1:]
    return None


def _live_state(role: str, r: dict) -> str:
    """A question with a card: its state as the server shows it (cancelled, declined, answered by the edge's records,
    gone); the registry's when the card cannot be read or the record has an accepted answer."""
    st = r.get("state", "open")
    if not r.get("post") or r.get("where") or st != "open":
        return st
    try:
        poster = mirror.poster_of(role, r.get("via"))
        if poster is None:
            return st
        poster.deadline = time.monotonic() + mirror.timeout_s()
        post = poster.api("GET", f"/posts/{r['post']}")
        if post.get("delete_at"):
            return "gone"
        edge = poster.edge_id()
        n = len({str(x.get("part")) for x in attest.presses(poster.api, edge, r["post"])
                 if x.get("kind") == "answer" and not x.get("declined")})
        return askstore.ask_state(post, answered=n)
    except Exception:
        return st


def row(role: str, r: dict, live: bool = True) -> dict:
    out = {k: r.get(k) for k in FIELDS}
    out["role"] = role
    out["asked"] = r.get("asked") or "chat"
    out["state"] = _live_state(role, r) if live else r.get("state", "open")
    out["link"] = mirror._link(r) or None
    return out


def _line(d: dict) -> str:
    when = time.strftime("%d.%m %H:%M", time.localtime((d.get("at") or 0) / 1000))
    extra = f" · {d['where']}: {mirror.show_answer(d.get('answer') or {})}" if d.get("where") else ""
    return f"{d['q']}  {when}  {d['role']}  {d['asked']}  {d['state']}  {d.get('title') or ''}" + \
        (f"  {d['link']}" if d.get("link") else f"  (mirror: {d.get('mirror')})" if d.get("mirror") else "") + extra


def _out(obj: dict, as_json: bool, text: str) -> None:
    print(json.dumps(obj, ensure_ascii=False) if as_json else text)


def _reachable(role: str) -> bool:
    """A press on a card of this role reaches it: a connection admits it, or one gives it a bot of its own. A relay posts
    for an unadmitted role only a dialog's mirror, whose press reaches it on the registry's proof."""
    if connections.own_connection(role):
        return True
    return any(connections.bot(c, role) for c in connections.connections().values())


def cmd_new(argv: List[str], as_json: bool) -> int:
    role = _take(argv, "--role")
    spec_f, dialog_f = _take(argv, "--spec"), _take(argv, "--dialog")
    local = bool(_take(argv, "--local", False))
    session, tool = _take(argv, "--session") or "", _take(argv, "--tool") or ""
    if not role:
        return _err("new --role <role> — whose question")
    try:
        if spec_f or dialog_f:
            if argv or (spec_f and dialog_f):
                return _err("new: one of --spec <file>, --dialog <file>, \"<question>\" \"<option>\"…")
            with open(spec_f or dialog_f, encoding="utf-8") as f:
                data = json.load(f)
            spec = mirror.dialog_spec(data) if dialog_f else data
        else:
            if any(a.startswith("--") for a in argv):
                return _err(f"new: unknown option {next(a for a in argv if a.startswith('--'))}")
            spec = questions.from_args(argv)
        if not local and not tool and not _reachable(role):
            return _err(f"new: role {role} is admitted by no connection and has no bot of its own — a card's press "
                        "could not reach it; ask with --local (a panel answers it)")
        # a question of a dialog names its tool use; without one it is a local question, whose card (if any) is
        # never taken for an orphaned dialog
        rec = mirror.new(role, spec, asked="terminal" if tool else "local", session=session, tool=tool, local=local)
    except (OSError, ValueError, questions.AskError) as e:
        return _err(f"new: {e}")
    d = {"q": rec["q"], "post": rec.get("post"), "link": mirror._link(rec) or None, "mirror": rec.get("mirror"),
         "state": rec.get("state", "open")}
    _out(d, as_json, f"question {d['q']} ({role}) — " + (f"card {d['link']}" if d["link"] else
                                                          f"no card (mirror: {d['mirror']})"))
    return 0


def cmd_ls(argv: List[str], as_json: bool) -> int:
    only_open = bool(_take(argv, "--open", False))
    who = _take(argv, "--role")
    if argv:
        return _err(f"ls: unknown argument {argv[0]}")
    rows = []
    for role in askstore.ask_roles():
        if who and role != who:
            continue
        for r in askstore.asks(role).values():
            if only_open and r.get("state", "open") != "open":
                continue
            d = row(role, r)
            if only_open and d["state"] != "open":
                continue
            rows.append(d)
    rows.sort(key=lambda d: d.get("at") or 0)
    if as_json:
        print(json.dumps({"questions": rows}, ensure_ascii=False))
    else:
        for d in rows:
            print(_line(d))
        print(f"questions: {len(rows)}")
    return 0


def cmd_show(argv: List[str], as_json: bool) -> int:
    if len(argv) != 1:
        return _err("show <q>")
    role, r = mirror.find(argv[0])
    if not r:
        return _err(f"no question {argv[0]}")
    d = row(role, r)
    _out(d, as_json, _line(d))
    return 0


def cmd_answer(argv: List[str], as_json: bool) -> int:
    where = _take(argv, "--where")
    option, text, part = _take(argv, "--option"), _take(argv, "--text"), _take(argv, "--part") or "1"
    if len(argv) != 1 or argv[0].startswith("-"):
        return _err('answer <q> (--option <n> | --text "<text>") [--part <n>] --where panel')
    if where != "panel":
        return _err("answer: the command takes `--where panel` only — a terminal answer is recorded by the bridge's "
                    "hook after the dialog; nothing changed")
    if (option is None) == (text is None):
        return _err('answer: one of --option <n> or --text "<text>"')
    q = argv[0]
    role, r = mirror.find(q)
    if not r:
        return _err(f"no question {q}")
    parts = (r.get("spec") or {}).get("parts") or []
    if not str(part).isdigit() or not 1 <= int(part) <= max(1, len(parts)):
        return _err(f"answer: --part {part}: 1…{len(parts)}")
    p = parts[int(part) - 1] if parts else {}
    if option is not None:
        opts = p.get("options") or []
        if not str(option).isdigit() or not 1 <= int(option) <= len(opts):
            return _err(f"answer: --option {option}: 1…{len(opts)}")
        value = str(opts[int(option) - 1])
    else:
        value = mirror.map_multi(p, str(text))
        if not value.strip():
            return _err("answer: --text is empty")
    try:
        res = mirror.answer(role, q, {str(part): value}, "panel")
    except mirror.MirrorError as e:
        return _err(f"answer: {e}", e.code)
    code = {"accepted": 0, "already": 1}.get(res["result"], 2)
    text_out = {"accepted": f"{q}: accepted — {value}",
                "already": f"{q}: answered first in {res.get('where')}: {mirror.show_answer(res.get('answer') or {})}",
                }.get(res["result"], f"{q}: refused — {res.get('why')}")
    _out(res, as_json, text_out)
    return code


def cmd_cancel(argv: List[str], as_json: bool) -> int:
    if len(argv) != 2:
        return _err('cancel <q> "<why>"')
    role, r = mirror.find(argv[0])
    if not r:
        return _err(f"no question {argv[0]}")
    try:
        res = mirror.cancel(role, argv[0], argv[1])
    except mirror.MirrorError as e:
        return _err(f"cancel: {e}", e.code)
    _out(res, as_json, f"{argv[0]}: {res.get('state')}" + (f" ({res['why']})" if res.get("why") else ""))
    return 0


def cmd_place(argv: List[str], as_json: bool) -> int:
    transcript = _take(argv, "--transcript")
    if len(argv) != 1 or argv[0].startswith("-"):
        return _err("place <role> [--transcript <path>]")
    role = inbox.role_name(argv[0])
    if not role:
        return _err(f"place: bad role name {argv[0]!r}")
    if transcript is None:
        from .adapters import claude
        transcript = claude_store.transcript_of(claude.find(role) or "") or ""
    at, w = inbox.ask_place(role, str(transcript)), inbox.ask_window_s()
    d = {"role": role, "sits": at.sits, "place": at.place, "typed_at": at.typed_at, "chat_at": at.chat_at, "via": at.via,
         "thread": at.thread, "window_s": int(w) if w == int(w) else w}

    def when(t: int) -> str:
        return time.strftime("%d.%m %H:%M", time.localtime(t)) if t else "never"
    _out(d, as_json, f"the owner {'sits' if at.sits else 'does not sit'} in {role}: typed {when(at.typed_at)}, latest chat "
                     f"word {when(at.chat_at)}, window {w:g} s; a question goes to {'the terminal' if at.place == 'terminal' else 'chat'}")
    return 0


# Variables an agent harness sets in the shell of its session: Claude Code's ``CLAUDECODE``, the ``mcode`` command tools'
# ``__MAVIS_MCODE_TOOLS_*`` (as its adapter recognises them), and Codex's sandbox and thread variables.
HARNESS_ENV = ("CLAUDECODE", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_THREAD_ID")
HARNESS_PREFIX = "__MAVIS_MCODE_TOOLS_"


def in_session() -> str:
    """The variable that shows this process runs in an agent harness session's shell, or ""."""
    for k in HARNESS_ENV:
        if os.environ.get(k):
            return k
    return next((k for k in os.environ if k.startswith(HARNESS_PREFIX)), "")


SUBS = {"new": cmd_new, "ls": cmd_ls, "show": cmd_show, "answer": cmd_answer, "cancel": cmd_cancel,
        "place": cmd_place}


def main(argv: List[str]) -> int:
    argv = list(argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    sub = argv.pop(0)
    if sub not in SUBS:
        return _err(f"unknown subcommand {sub!r} — {'|'.join(SUBS)}")
    as_json = bool(_take(argv, "--json", False))
    if sub in ("new", "answer") and in_session():
        return _err(f"{sub} is refused inside an agent session ({in_session()} is set): the bridge's hooks and a local "
                    "panel ask and answer, not the session — ask the owner with the terminal question dialog; "
                    "`aimost ask ls`, `show`, `cancel` and `place` pass. A guard against steered text, not a boundary.")
    try:
        return SUBS[sub](argv, as_json)
    except ValueError as e:
        return _err(str(e))
