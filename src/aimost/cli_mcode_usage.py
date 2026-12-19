"""``aimost mcode-usage`` — spend of the roles on MiniMax Code and the remainder of the MiniMax plan (delivery spec:
"``aimost mcode-usage`` reports the spend and reads the plan's remainder").

  report [--role R] [--days N] [--json]   totals per role and model from <state>/mcode-usage.jsonl
  quota [--json]                          remaining percent of the 5-hour and weekly windows (the subscription's key
                                          file: AIMOST_MINIMAX_KEY_FILE, default ~/.config/minimax/key.env)
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List

from . import mcode_usage


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="aimost mcode-usage", allow_abbrev=False,
                                description="Spend of the roles on MiniMax Code and the remainder of the MiniMax plan.")
    sub = p.add_subparsers(dest="cmd", required=True)
    rep = sub.add_parser("report", allow_abbrev=False, help="totals per role and model from the usage file")
    rep.add_argument("--role", default="", help="only this role")
    rep.add_argument("--days", type=int, default=None, help="only lines no older than N days")
    rep.add_argument("--json", action="store_true", help="as JSON")
    q = sub.add_parser("quota", allow_abbrev=False, help="the plan's remaining percent (needs the subscription key)")
    q.add_argument("--json", action="store_true", help="the provider's model_remains array as JSON")
    a = p.parse_args(argv)
    if a.cmd == "report":
        if a.days is not None and a.days < 1:
            print("aimost mcode-usage: --days must be a positive number of days", file=sys.stderr)
            return 2
        lines = mcode_usage.rows(role=a.role, days=a.days)
        if a.json:
            print(json.dumps(mcode_usage.summary(lines), ensure_ascii=False))
        else:
            print("\n".join(mcode_usage.report_lines(lines)))
        return 0
    try:
        models = mcode_usage.fetch_quota()
    except mcode_usage.QuotaError as e:
        print(f"aimost mcode-usage: {e}", file=sys.stderr)
        return 1
    if a.json:
        print(json.dumps(models, ensure_ascii=False))
    else:
        print("\n".join(mcode_usage.quota_lines(models)))
    return 0
