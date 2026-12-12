"""``aimost inbox triage …`` — the owner's rules of the triage plugin (``rules``).

    aimost inbox triage rules                        the switches and every rule, with what leaves the machine
    aimost inbox triage on|off                       the global switch
    aimost inbox triage on|off <role>                one role
    aimost inbox triage rule <key> <action>          a channel's rule (key: channel name, dm, local, kind:<kind>, *)
    aimost inbox triage rule <key> --remove          drop a rule (the key falls to *)
"""

from __future__ import annotations

import argparse
import sys
from typing import List

from . import rules


def show(d=None) -> str:
    d = d if d is not None else rules.load()
    on = [r for r, v in sorted(d["roles"].items()) if v]
    lines = [f"triage: {'on' if d['enabled'] else 'off'} globally; roles on: {', '.join(on) or 'none'}",
             "  dm (owner)            wake                (fixed: always wakes, never sent out)",
             "  reminder              wake                (fixed: always wakes, never sent out)"]
    ch = d["channels"]
    for k in sorted(ch, key=lambda k: (k == "*", k)):
        out = "  — the text goes to Jev (TypeSafe AI)" if ch[k] in rules.SENDS_TEXT else ""
        lines.append(f"  {k:<21} {ch[k]:<20}{out}")
    if "*" not in ch:
        lines.append(f"  {'*':<21} {'off':<20}(default: normal behaviour)")
    return "\n".join(lines)


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="aimost inbox triage")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("rules")
    for n in ("on", "off"):
        s = sub.add_parser(n)
        s.add_argument("role", nargs="?")
    r = sub.add_parser("rule")
    r.add_argument("key")
    r.add_argument("action", nargs="?", choices=rules.ACTIONS)
    r.add_argument("--remove", action="store_true")
    a = p.parse_args(argv)
    d = rules.load()
    if a.cmd in ("on", "off"):
        if a.role:
            d["roles"][a.role] = a.cmd == "on"
        else:
            d["enabled"] = a.cmd == "on"
    elif a.cmd == "rule":
        if a.key == "dm":
            print("aimost inbox triage: the owner's direct message always wakes; dm takes no rule", file=sys.stderr)
            return 2
        if a.remove:
            d["channels"].pop(a.key, None)
        elif a.action:
            d["channels"][a.key] = a.action
        else:
            print(f"{a.key}: {d['channels'].get(a.key) or '(none — falls to *)'}")
            return 0
    if a.cmd != "rules":
        rules.save(d)
    print(show(d))
    return 0
