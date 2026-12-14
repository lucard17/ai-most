"""``aimost confirm --spec <action.json>`` — ask the owner to confirm a dangerous action with a button (spec: authority).

The action is described by fields (``aimost.confirm_spec``):

    {"do": "what I do — one sentence", "why": "why, and at whose request", "steps": ["what happens — a step", …],
     "keeps": "what does not change", "rollback": "how to undo it | irreversible: …",
     "mrs": ["repo!N", …], "merges": ["repo!N", …], "commands": ["command", …], "ttl": 3600}

do, why, steps, keeps, rollback are required; ``merges`` — the merge requests the action merges (only their merge is
covered by the "yes"); ``mrs`` — the ones it is about (a card each in the post); ``commands`` — the commands
the "yes" covers, shown on the card in a code block: a dangerous command that is not a merge goes through only when it
equals one of them as a whole, each once; ``ttl`` — the life of this confirmation in seconds (``--ttl`` wins over it).
A bare command in a meaning field, a missing field, an already merged or closed merge request in ``merges`` — code 4,
nothing is posted. ``--spec -`` reads the description from stdin.

An entry of ``commands`` that matches a pattern of ``<config>/confirm-deny`` is refused with code 4 before anything is
posted: such a command never runs from a chat-started turn, so a "yes" could not let it through. The refusal names the
entry, the pattern and the pattern's hint — a line ``# hint: <text>`` right above the pattern in ``confirm-deny``.

A confirmation lives from the post of its card for its life: ``--ttl <seconds>``, else the description's ``ttl``, else
AIMOST_CONFIRM_TTL_S (900 — 15 minutes); a positive number of seconds, at most a week. The card names that life. The
default wait is that life, at most 15 minutes: at the end of the life the card is closed as "⌛ expired without an
answer". A wait shorter than the life leaves the card open, a later press comes into the inbox as an event, and the
bridge closes the card at the end of the life. ``aimost post --cancel <confirmation id|post id> "<why>"`` closes the card earlier, and after ✅ withdraws the
confirmation; a waiting ``aimost confirm`` whose card was closed stops with code 2.

The first form, two free strings ``"<what I do>" "<scope>"``, is refused (code 2): such posts did not tell the owner what
would happen.
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import List

from . import confirm, confirm_spec, inbox, mattermost

SPEC_HINT = ("describe the action by fields: aimost confirm … --spec <action.json> with do, why, steps, keeps, rollback "
             "(+ mrs, merges, commands) — `aimost confirm --help`")


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(
        prog="aimost confirm", formatter_class=argparse.RawDescriptionHelpFormatter, description=__doc__,
        epilog="Exit 0 — confirmed, prints the id (then run AIMOST_CONFIRM=<id> <command>); 1 — declined; 2 — not pressed within --timeout (a shorter wait "
               "leaves the card open and a later press comes into the inbox as an event; the default wait closes it), "
               "the card closed meanwhile (aimost post --cancel), "
               "the first form, or --to outside the allowed list (no post); 3 — the session may not post; 4 — the "
               "description is not in form or a command matches confirm-deny (no post), or a chat server error.")
    p.add_argument("legacy", nargs="*", help=argparse.SUPPRESS)
    p.add_argument("--spec", default="", help="the action described by fields: a JSON file, or - for stdin")
    p.add_argument("--via", default="", help="connection (default: the session's own)")
    p.add_argument("--channel", default="", help="channel name, or dm (default)")
    p.add_argument("--thread", default="", help="thread root post id")
    p.add_argument("--to", default="", help="logins to mention, comma-separated (only allowed confirmers)")
    p.add_argument("--timeout", type=float, default=None, help="seconds to wait from the post (default: the life of the confirmation, at most 900; at the end of the life the card is closed)")
    p.add_argument("--ttl", default=None, help="the life of this confirmation in seconds (default: the description's ttl, "
                                               "else AIMOST_CONFIRM_TTL_S, 900)")
    p.add_argument("--json", action="store_true",
                   help='print the press as JSON: {"id","answer","by","user_id","record"} on a yes, '
                        '{"id","answer","by","user_id"} on a no (exit 1); who pressed comes from the edge\'s record')
    a = p.parse_args(argv)

    def fail(msg: str, code: int) -> int:
        print(f"aimost confirm: {msg}", file=sys.stderr)
        return code

    if a.legacy:
        return fail(("--spec takes no positional text: everything goes into the description" if a.spec else
                     "the two-string form «what I do» «scope» is no longer accepted — " + SPEC_HINT), 2)
    if not a.spec:
        return fail(SPEC_HINT, 2)
    life = None
    if a.ttl is not None:
        life = confirm.parse_life(a.ttl, text=True)
        if life is None:
            return fail(f"--ttl {a.ttl}: the life of a confirmation is a positive number of seconds, at most "
                        f"{confirm.LIFE_MAX_S}", 2)
    try:
        raw = json.load(sys.stdin if a.spec == "-" else open(a.spec, encoding="utf-8"))
    except (OSError, ValueError) as e:
        return fail(f"--spec {a.spec}: {e}", 4)
    spec, errs = confirm_spec.check(raw)
    if errs:
        return fail("the description is not in form — nothing posted:\n  " + "\n  ".join(errs) + "\n  " + SPEC_HINT, 4)
    role = inbox.session_name()
    if not role:
        return fail("no session name (set AIMOST_ROLE or /rename the session)", 2)
    pressed: dict = {}
    try:
        cid = confirm.request(role, spec, via=a.via, channel=a.channel, thread=a.thread,
                              to=a.to.split(",") if a.to else (), timeout=a.timeout,
                              log=lambda m: print(f"aimost confirm: {m}", file=sys.stderr), pressed=pressed, life=life)
    except confirm.ConfirmError as e:
        if a.json and e.code == 1 and e.press:
            print(json.dumps(e.press, ensure_ascii=False))
        return fail(str(e), e.code)
    except (mattermost.HTTPError, OSError) as e:
        return fail(f"chat server error: {e}", 4)
    print(json.dumps(pressed, ensure_ascii=False) if a.json else cid)
    return 0
