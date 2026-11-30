"""``aimost hours`` — working hours of a role (spec: bot-hours)."""

from __future__ import annotations

import argparse
import sys
from typing import List

from . import connections, hours, paths


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="aimost hours",
                                description="Working hours of a role: report, `off [6h|90m|until HH:MM]` to lift the "
                                            "schedule, `on` to restore it.")
    p.add_argument("role")
    p.add_argument("action", nargs="?", choices=["on", "off"])
    p.add_argument("term", nargs="*", help="6h, 90m, until HH:MM — none means until 23:59 today")
    a = p.parse_args(argv)
    c = connections.own_connection(a.role)
    if c is None:
        print(f"no connection admits role {a.role!r}", file=sys.stderr)
        return 1
    st = paths.state_dir()
    if not a.action:
        print(hours.status_line(c.get("HOURS", ""), a.role, st))
        return 0
    if a.action == "off":
        until = hours.parse_term(list(a.term))
        if until is None:
            print("a term? 6h, 90m, until HH:MM — or none, meaning until 23:59 today", file=sys.stderr)
            return 2
        hours.set_exception(st, a.role, until, "cli")
        print(f"{a.role}: no schedule until {hours.fmt_when(until)}")
        return 0
    print(f"{a.role}: schedule restored" if hours.clear_exception(st, a.role)
          else f"{a.role}: no exception was in force")
    return 0
