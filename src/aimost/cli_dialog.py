"""``aimost dialog`` — the role's dialogs from the dialog database (spec: dialogs).

  aimost dialog ls [--state open|closed|all] [--since <30m|36h|7d|ISO date>] [--conn C] [--json]
      the role's dialogs, the latest activity first; open ones by default
  aimost dialog show <thread> [--conn C] [--last N] [--json]
      one dialog: its reason, state, close note, members and messages — from the database only (the live thread:
      `aimost thread`)
  aimost dialog search <words> [--limit N] [--json]
      messages of the role's dialogs holding every word, newest first
  aimost dialog log --since-id N [--limit N] --json
      messages with an id above N, in id order — a loader keeps N (ids are never reused)
  aimost dialog close <thread> [--conn C] [--note "<text>"]
      closes the dialog for this role only; a new incoming message opens it again, `show` keeps the note
  aimost dialog backfill
      writes the chat events of the role's inbox file as incoming messages (``opened_by`` ``backfill``, no reason);
      running it again adds nothing

A thread is the root post's id or any recorded message's post id; an id two connections share needs ``--conn``.
``--json`` prints JSON lines, one object per dialog or message (``"type": "dialog"|"message"``).

Whose: the own role — ``AIMOST_ROLE``, else the session's name. ``--role <role>`` and ``--all-roles`` are for the
owner's plain shell: refused (exit 2) where an own role resolves or in an agent harness session's shell.
The database: ``<state>/dialogs.sqlite``; ``AIMOST_DIALOGS=0`` turns it off.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import cli_ask, dialogs, inbox, paths


def _err(msg: str, code: int = 2) -> int:
    print(f"aimost dialog: {msg}", file=sys.stderr)
    return code


class _Parser(argparse.ArgumentParser):
    def error(self, message):       # usage errors exit 2 with the command's own prefix
        raise SystemExit(_err(message))


def parser() -> argparse.ArgumentParser:
    ap = _Parser(prog="aimost dialog", description="The role's dialogs from the dialog database.", add_help=False)
    sub = ap.add_subparsers(dest="cmd", parser_class=_Parser)

    def cmd(name: str) -> argparse.ArgumentParser:
        p = sub.add_parser(name, add_help=False)
        p.add_argument("--role", default="")
        p.add_argument("--all-roles", action="store_true")
        p.add_argument("--json", action="store_true")
        return p

    p = cmd("ls")
    p.add_argument("--state", choices=("open", "closed", "all"), default="open")
    p.add_argument("--since", default="")
    p.add_argument("--conn", default="")
    p = cmd("show")
    p.add_argument("thread")
    p.add_argument("--conn", default="")
    p.add_argument("--last", type=int, default=0)
    p = cmd("search")
    p.add_argument("words", nargs="+")
    p.add_argument("--limit", type=int, default=20)
    p = cmd("log")
    p.add_argument("--since-id", type=int, required=True)
    p.add_argument("--limit", type=int, default=0)
    p = cmd("close")
    p.add_argument("thread")
    p.add_argument("--conn", default="")
    p.add_argument("--note", default="")
    cmd("backfill")
    return ap


def whose(a) -> Optional[List[str]]:
    """The roles a command acts on (None — every role). Raises ``SystemExit(2)`` on a refusal."""
    own = inbox.session_name()
    if a.role or a.all_roles:
        if own or cli_ask.in_session():
            where = f"role {own}" if own else f"an agent harness session's shell ({cli_ask.in_session()})"
            raise SystemExit(_err(f"--role / --all-roles are for the owner's own shell — this is {where}; a role reads "
                                  "only its own dialogs"))
        if a.role and a.all_roles:
            raise SystemExit(_err("--role or --all-roles, not both"))
        return None if a.all_roles else [inbox.valid_name(a.role)]
    if not own:
        raise SystemExit(_err("no role name (not in a session and no AIMOST_ROLE) — from the owner's shell: "
                              "--role <role> or --all-roles"))
    return [own]


def _print(objs: List[dict], as_json: bool, text) -> None:
    for o in objs:
        print(json.dumps(o, ensure_ascii=False) if as_json else text(o))


def _dialog_line(d: dict) -> str:
    who = f"{d['role']}  " if d.get("role") else ""
    head = f"{who}{d['conn']} {d['thread']}  {d['state']}  {d['last_at']}  {d['messages']} msg  " \
           f"{d.get('channel_name') or ('dm' if d.get('channel_type') == 'D' else d.get('channel') or '')}"
    lines = [head, f"  title: {d['title'] or '—'}", f"  why: {d['why'] or '—'} ({d['opened_by']})",
             f"  members: {', '.join(d['members']) or '—'}"]
    if d.get("note"):
        lines.append(f"  close note: {d['note']}")
    return "\n".join(lines)


def _msg_line(m: dict) -> str:
    arrow = "→" if m["dir"] == "out" else "←"
    text = (m.get("text") or "").replace("\n", " ")
    return f"#{m['id']} {m['at']} {m['role']} {arrow} {m.get('who') or ''} [{m.get('kind') or ''}] " \
           f"{m['conn']} {m['thread']}: {text[:300]}"


def _thread(db, roles, ident: str, conn: str) -> List[dict]:
    try:
        found = dialogs.find_dialog(db, roles, ident, conn) if db is not None else []
    except dialogs.Ambiguous as e:
        raise SystemExit(_err(str(e)))
    if not found:
        raise SystemExit(_err(f"no dialog with thread {ident}" + (f" on {conn}" if conn else "") +
                              (" of role " + ", ".join(roles) if roles else "")))
    return found


def backfill(roles: Optional[List[str]]) -> int:
    box_dir = paths.inbox_dir()
    names = roles if roles is not None else sorted(f.stem for f in box_dir.glob("*.jsonl") if inbox.NAME_RE.match(f.stem))
    added = 0
    for name in names:
        box = inbox.Inbox(name)
        for _, e in box._events(0, len(box._lines())):
            if dialogs.record_in(name, e, opened_by="backfill"):
                added += 1
    return added


def main(argv: List[str]) -> int:
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    try:
        a = parser().parse_args(argv)
        if not a.cmd:
            return _err("a subcommand: ls, show, search, log, close, backfill")
        roles = whose(a)
        if a.cmd == "backfill":
            if not dialogs.enabled():
                return _err("the dialog database is off (AIMOST_DIALOGS=0)")
            before = dialogs.failures
            n = backfill(roles)
            print(f"backfill: {n} message(s) added to {dialogs.path()}")
            if dialogs.failures > before:
                return _err(f"{dialogs.failures - before} event(s) not written — see the error above", 1)
            return 0
        if a.cmd == "close":
            db = dialogs.reader()
            try:
                found = _thread(db, roles, a.thread, a.conn)
            finally:
                if db is not None:
                    db.close()
            for d in found:
                dialogs.close(d["role"], d["conn"], d["thread"], a.note)
                print(f"closed for {d['role']}: {d['conn']} {d['thread']}" + (f" — {a.note}" if a.note else ""))
            return 0
        db = dialogs.reader()
        if db is None and a.cmd == "show":
            _thread(None, roles, a.thread, a.conn)          # no database yet: no dialog, as for an unknown thread
        if db is None:
            return 0                     # no database yet: nothing recorded
        try:
            if a.cmd == "ls":
                since = None
                if a.since:
                    since = dialogs.since_ts(a.since)
                    if since is None:
                        return _err(f"--since {a.since!r}: like 30m, 36h, 7d or an ISO date")
                _print(dialogs.list_dialogs(db, roles, a.state, since, a.conn), a.json, _dialog_line)
            elif a.cmd == "show":
                for d in _thread(db, roles, a.thread, a.conn):
                    msgs = dialogs.messages(db, d["role"], d["conn"], d["thread"], a.last)
                    _print([d], a.json, _dialog_line)
                    _print(msgs, a.json, _msg_line)
            elif a.cmd == "search":
                _print(dialogs.search(db, roles, " ".join(a.words), a.limit), a.json, _msg_line)
            elif a.cmd == "log":
                _print(dialogs.log(db, roles, a.since_id, a.limit), a.json, _msg_line)
        finally:
            db.close()
        return 0
    except SystemExit as e:
        return int(e.code or 0)
    except dialogs.Unavailable as e:
        return _err(f"the dialog database is {e}")
    except inbox.InboxError as e:
        return _err(str(e), e.code)
    except Exception as e:
        return _err(f"the dialog database cannot be read: {type(e).__name__}: {e} ({dialogs.path()})", 1)
