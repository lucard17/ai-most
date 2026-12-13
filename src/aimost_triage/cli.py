"""``aimost inbox triage …`` — the owner's switches, rules and settings of the triage plugin (``rules``). Every change
prints the resulting state in one line and takes effect on the next dispatcher pass.

    aimost inbox triage on|off <role>                 one role (the usual step)
    aimost inbox triage on|off                        the global switch (off: nothing is triaged anywhere)
    aimost inbox triage rule <key> <action>           a channel's rule (key: channel name, local, kind:<kind>, *)
    aimost inbox triage rule <key> --remove           drop a rule (the key falls to *)
    aimost inbox triage set <name> <value> [--role R | --channel C]    a setting, global or an override
    aimost inbox triage unset <name> [--role R | --channel C]
    aimost inbox triage show [--role R] [--channel C] the effective settings and where each comes from
    aimost inbox triage rules                         switches and rules, with what leaves the machine
    aimost inbox triage questions                     the default questions to Jev, as JSON for questions_file
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List

from . import classify, rules, state_line


def show_rules(d=None) -> str:
    d = d if d is not None else rules.load()
    lines = [state_line("", d),
             f"  {'dm (owner)':<21} {'wake':<10} (fixed: always wakes, never sent out)",
             f"  {'reminder':<21} {'wake':<10} (fixed: always wakes, never sent out)"]
    st = rules.effective(d)
    for what in ("person_dm", "mention", "question", "talk"):
        v = st[what]
        lines.append(f"  {'(' + what + ')':<21} {v:<10}" + ("  — the text goes to Jev" if v == "classify" else ""))
    ch = d["channels"]
    for k in sorted(ch, key=lambda k: (k == "*", k)):
        out = "  — the text goes to Jev (TypeSafe AI)" if ch[k] in rules.SENDS_TEXT else ""
        lines.append(f"  {k:<21} {ch[k]:<10}{out}")
    if "*" not in ch:
        lines.append(f"  {'*':<21} {'off':<10} (default: normal behaviour)")
    return "\n".join(lines)


def show_settings(d, role: str = "", key: str = "") -> str:
    eff = rules.effective(d, role, key)
    rows = []
    for n, (dflt, kind, what) in rules.DEFAULTS.items():
        src = ("channel " + key if key and n in d["channel_settings"].get(key, {}) else
               "role " + role if role and n in d["role_settings"].get(role, {}) else
               "global" if n in d["settings"] else "default")
        rows.append(f"  {n:<16} {str(eff[n]):<12} {src:<16} {what}")
    return "\n".join(rows)


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="aimost inbox triage")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("rules")
    sub.add_parser("questions")
    for n in ("on", "off"):
        sub.add_parser(n).add_argument("role", nargs="?")
    r = sub.add_parser("rule")
    r.add_argument("key")
    r.add_argument("action", nargs="?", choices=rules.ACTIONS)
    r.add_argument("--remove", action="store_true")
    for n in ("set", "unset", "show"):
        s = sub.add_parser(n)
        if n != "show":
            s.add_argument("name")
        if n == "set":
            s.add_argument("value")
        s.add_argument("--role", default="")
        s.add_argument("--channel", default="")
    a = p.parse_args(argv)
    d = rules.load()
    if a.cmd == "questions":
        print(json.dumps(classify.QUESTIONS, indent=1))
        return 0
    if a.cmd == "show":
        print(state_line(a.role, d))
        print(show_settings(d, a.role, a.channel))
        return 0
    if a.cmd == "rules":
        print(show_rules(d))
        return 0
    if a.cmd in ("on", "off"):
        if a.role:
            d["roles"][a.role] = a.cmd == "on"
            if a.cmd == "on" and not d["enabled"]:
                print("aimost inbox triage: the global switch is off — `aimost inbox triage on` too", file=sys.stderr)
        else:
            d["enabled"] = a.cmd == "on"
        rules.save(d)
        print(state_line(a.role or "", d))
        return 0
    if a.cmd == "rule":
        if a.key == "dm":
            print("aimost inbox triage: a direct message takes no channel rule — the owner's always wakes, a person's "
                  "follows `set person_dm`", file=sys.stderr)
            return 2
        if a.remove:
            d["channels"].pop(a.key, None)
        elif a.action:
            d["channels"][a.key] = a.action
        else:
            print(f"{a.key}: {d['channels'].get(a.key) or '(none — falls to *)'}")
            return 0
        rules.save(d)
        print(f"{a.key}: {d['channels'].get(a.key) or '(none — falls to *)'}; from the next pass")
        return 0
    if a.role and a.channel:
        print("aimost inbox triage: --role or --channel, not both", file=sys.stderr)
        return 2
    where = d["role_settings"].setdefault(a.role, {}) if a.role else \
        d["channel_settings"].setdefault(a.channel, {}) if a.channel else d["settings"]
    if a.cmd == "set":
        try:
            where[a.name] = rules.parse(a.name, a.value)
        except ValueError as x:
            print(f"aimost inbox triage: {x}", file=sys.stderr)
            return 2
    else:
        where.pop(a.name, None)
    rules.save(d)
    eff = rules.effective(d, a.role, a.channel)
    print(f"{a.name} = {eff.get(a.name)}" + (f" for role {a.role}" if a.role else f" in {a.channel}" if a.channel else "")
          + "; from the next pass")
    return 0
