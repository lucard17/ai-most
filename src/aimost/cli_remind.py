"""``aimost remind`` — reminders kept by the bridge (spec: reminders): ``add``, ``list``, ``rm``. Without ``--role`` the
role is the calling session's own (``AIMOST_ROLE`` or the session's name)."""

from __future__ import annotations

import argparse
import sys
from typing import List

from . import inbox, reminders


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="aimost remind", allow_abbrev=False,
                                description="Reminders kept by the bridge: at the time the "
                                f"dispatcher puts an event into the role's inbox and wakes it. Times: {reminders.FORMS}.")
    sub = p.add_subparsers(dest="cmd", required=True)
    add = sub.add_parser("add", allow_abbrev=False, help="set a reminder; prints its id and the next time")
    add.add_argument("--role", default="", help="another role's (default: this session's own)")
    add.add_argument("--via", default="", help="a connection: the event carries it, with --thread")
    add.add_argument("--thread", default="", help="a thread root: the session answers there")
    add.add_argument("words", nargs="+", metavar="<when> <text>")
    ls = sub.add_parser("list", allow_abbrev=False, help="the role's reminders")
    ls.add_argument("role", nargs="?", default="")
    rm = sub.add_parser("rm", allow_abbrev=False, help="remove one")
    rm.add_argument("--role", default="")
    rm.add_argument("id")
    a = p.parse_args(argv)
    own = inbox.role_name(inbox.session_name())
    role = getattr(a, "role", "") or own
    try:
        if a.cmd == "list":
            for r in (role,) if role else reminders.roles():
                for x in reminders.items(r):
                    print((f"{r}  " if not a.role and not own else "") + reminders.line_of(x))
            return 0
        if not role:
            print("aimost remind: this session has no role (AIMOST_ROLE or a session name) — give --role", file=sys.stderr)
            return 2
        if a.cmd == "rm":
            if reminders.remove(role, a.id):
                print(f"{a.id} removed")
                return 0
            print(f"{role} has no reminder {a.id}", file=sys.stderr)
            return 1
        when, text = reminders.split_when(a.words)
        r = reminders.add(role, when, text, own or "cli", via=a.via, thread=a.thread)
        print(f"{r['id']} next {reminders.fmt(r['next'])}" + (f" ({role})" if role != own else ""))
        return 0
    except (reminders.RemindError, inbox.InboxError) as e:
        print(f"aimost remind: {e}", file=sys.stderr)
        return 2
