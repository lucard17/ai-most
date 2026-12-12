"""``aimost pair`` — PROTOTYPE: bind this machine to you through the chat, then take your bots as they are made.

  aimost pair --edge <url> [--via <name>]   make a secret (kept here, 0600), get a short code from the edge, print it;
                                            type `/agent pair <code>` in the chat; then keep taking what the edge
                                            holds for this machine (the button key, new bots, setup choices) — Ctrl-C
                                            stops, `aimost pair watch` resumes
  aimost pair watch [--via <name>]          keep taking (every 3 s)
  aimost pair sync [--via <name>]           take once
  aimost pair status [--via <name>]         paired or not, as the edge says

``--via`` names the connection (default: the `default` file, else `chat`); ``--edge`` is remembered as EDGE_PAIR_URL.
No secret is ever printed: the key and the tokens go straight into files (0600).
"""

from __future__ import annotations

import sys
import time
import urllib.error
from typing import List

from . import pairing, paths

POLL_S = 3.0


def _default_via() -> str:
    try:
        return (paths.config_dir() / "default").read_text().strip() or "chat"
    except OSError:
        return "chat"


def _opts(argv: List[str]):
    o = {"via": _default_via(), "edge": ""}
    rest = list(argv)
    while rest:
        a = rest.pop(0)
        if a in ("--via", "--edge") and rest:
            o[a[2:]] = rest.pop(0)
        else:
            raise SystemExit(f"aimost pair: unknown argument {a!r}\n{__doc__}")
    return o


def _loop(via: str, url: str, until_paired: float = 0) -> int:
    said_waiting = False
    while True:
        try:
            r = pairing.claim_once(via, url)
        except (OSError, urllib.error.URLError, ValueError) as e:
            print(f"aimost pair: the edge did not answer ({type(e).__name__}) — retrying", file=sys.stderr)
            time.sleep(POLL_S)
            continue
        st = r.get("state")
        if st in ("expired", "unknown"):
            print(f"aimost pair: the edge says {st} — run `aimost pair --edge {url}` again", file=sys.stderr)
            return 2
        if st == "waiting" and not said_waiting:
            said_waiting = True
        if st == "paired" and until_paired:
            print(f"aimost pair: ✅ paired as @{r.get('login')} — connection {via} "
                  f"({pairing.conn_file(via)}).\n  Next, in the chat: /bot add <role> \"<what it is for>\" — "
                  "after the admins' ✅ the bot lands here by itself. Waiting (Ctrl-C to stop) …", flush=True)
            until_paired = 0
        if until_paired and time.time() > until_paired:
            print("aimost pair: the code expired — run it again", file=sys.stderr)
            return 2
        time.sleep(POLL_S)


def main(argv: List[str]) -> int:
    sys.stdout.reconfigure(line_buffering=True)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0 if argv else 2
    cmd = argv[0] if argv[0] in ("watch", "sync", "status") else "start"
    o = _opts(argv[1:] if cmd != "start" else argv)
    via = o["via"]
    if cmd == "start":
        if not o["edge"]:
            raise SystemExit("aimost pair: --edge <url> — where the edge takes pairings")
        import secrets as _s
        p = pairing.secret_path(via)
        paths.private_dir(p.parent)
        s = _s.token_hex(32)
        pairing.set_values(via, {"EDGE_PAIR_URL": o["edge"]})
        r = pairing._post_json(o["edge"].rstrip("/") + "/pair/start", {"verifier": pairing.verifier(s)})
        from . import botadmin
        botadmin.write_secret(p, s)
        if not (paths.config_dir() / "default").exists():
            (paths.config_dir() / "default").write_text(via + "\n")
        code = r["code"]
        print(f"\n  Your pairing code:   {code[:3]}-{code[3:]}   (valid {r.get('ttl_s', 600) // 60} min)\n\n"
              f"  In the chat, type:   /agent pair {code}\n", flush=True)
        try:
            return _loop(via, o["edge"], until_paired=time.time() + int(r.get("ttl_s", 600)))
        except KeyboardInterrupt:
            return 130
    url = pairing._edge_url(via, o["edge"])
    if not pairing.secret_path(via).exists():
        raise SystemExit(f"aimost pair: connection {via} is not paired — `aimost pair --edge <url>`")
    if cmd == "watch":
        print(f"aimost pair: taking what the edge holds for connection {via} (Ctrl-C to stop) …", flush=True)
        try:
            return _loop(via, url)
        except KeyboardInterrupt:
            return 130
    r = pairing.claim_once(via, url)
    if cmd == "status":
        print(f"aimost pair: {via}: {r.get('state')}" + (f" as @{r['login']}" if r.get("login") else ""))
    elif not r.get("items"):
        print(f"aimost pair: {via}: {r.get('state')} — nothing new")
    return 0 if r.get("state") == "paired" else 1
