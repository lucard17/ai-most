"""``aimost mcode-acp`` — the worker of a woken ``mcode`` turn over the agent-client protocol (delivery spec: "A closed
``mcode`` role is woken over the agent-client protocol").

  run <role> --unread N [--model M]   resume the role's session with ``mcode acp``; its permission requests become
                                      chat cards and the pressed option is answered back
"""

from __future__ import annotations

import argparse
import sys
from typing import List

from . import inbox, mcode_acp


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="aimost mcode-acp", allow_abbrev=False,
                                description="The worker of a woken mcode turn over the agent-client protocol.")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", allow_abbrev=False, help="resume the role's session and run one wake turn")
    r.add_argument("role", help="the role's name")
    r.add_argument("--unread", type=int, default=0, help="the number of unread events the wake names")
    r.add_argument("--model", default="", help="the model to set on the ACP process (else the entry's --model)")
    a = p.parse_args(argv)
    try:
        return mcode_acp.run(a.role, a.unread, model=a.model)
    except inbox.InboxError as e:
        print(f"aimost mcode-acp: {e}", file=sys.stderr)
        return 2
