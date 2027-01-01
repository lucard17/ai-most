"""``aimost inbox`` — session inbox commands (spec: delivery)."""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from typing import List

from . import forward, inbox


def main(argv: List[str]) -> int:
    p = argparse.ArgumentParser(prog="aimost inbox", description="Session inbox: events for a role by its name.")
    sub = p.add_subparsers(dest="cmd", required=True)

    put = sub.add_parser("put", help="append an event")
    put.add_argument("role")
    put.add_argument("text")
    put.add_argument("--from", dest="sender", default="")
    put.add_argument("--kind", default="message")
    put.add_argument("--via", default="", help="chat connection the event came from; the reply goes there")
    put.add_argument("--role", dest="sender_role", default="", choices=["", "owner", "peer", "person"])
    put.add_argument("--channel", default="")
    put.add_argument("--thread", default="")
    put.add_argument("--post", default="", help="chat post id; on --ack the role's bot marks it 👀")

    pj = sub.add_parser("put-json", help="the far side of a forward: take one event as JSON on stdin into this machine's inbox")
    pj.add_argument("role")

    un = sub.add_parser("unread", help="unread events")
    un.add_argument("role")
    un.add_argument("--ack", action="store_true", help="move the cursor past them")
    un.add_argument("--before-peer", action="store_true", help="only events before the first peer post")

    for name, helptext in (("count", "number of unread events"), ("urgent", "exit 0 if an urgent event is unread"),
                           ("peer-pending", "unread peer posts: '<N> <senders>'; none — exit 1")):
        sub.add_parser(name, help=helptext).add_argument("role")

    show = sub.add_parser("show", help="one event in full (number from unread)")
    show.add_argument("role")
    show.add_argument("number", type=int)

    for name in ("mute", "unmute", "follow", "unfollow"):
        s = sub.add_parser(name, help="thread subscription")
        s.add_argument("role")
        s.add_argument("thread")

    nm = sub.add_parser("name", help="role name of a session id")
    nm.add_argument("session_id", nargs="?", default="")

    md = sub.add_parser("mode", help="session mode: chat|cli")
    md.add_argument("role")
    md.add_argument("value", nargs="?", choices=["chat", "cli", "auto"])
    md.add_argument("--if-unset", action="store_true")

    gm = sub.add_parser("global-mode", help="global session mode over every role: off|cli|auto|chat")
    gm.add_argument("value", nargs="?", choices=["off", "cli", "auto", "chat"])
    gm.add_argument("--json", action="store_true", help="one object: value and the time it was set")

    kn = sub.add_parser("known", help="whether the bridge knows each role and would wake it closed (reads only)")
    kn.add_argument("roles", nargs="+", metavar="role")
    kn.add_argument("--json", action="store_true", help="one object per role, in the order given")

    a = p.parse_args(argv)
    try:
        if a.cmd == "known":
            return _known(a.roles, a.json)
        if a.cmd == "name":
            n = inbox.session_name(a.session_id)
            if not n:
                return 1
            print(n)
            return 0
        if a.cmd == "global-mode":
            if a.value:
                inbox.set_global_mode(a.value)
            if a.json:
                value, at = inbox.global_mode_value()
                print(json.dumps({"value": value, "at": at}))
            else:
                print(inbox.global_mode_line())
            return 0
        if a.cmd == "mode":
            if a.value == "cli":
                from . import dispatch
                reason = dispatch.cli_refusal(a.role)
                if reason:
                    print(reason, file=sys.stderr)
                    return 3
            if a.value:
                inbox.set_mode(a.role, a.value, if_unset=a.if_unset)
            from . import dispatch
            print(inbox.mode_line(a.role, background=dispatch.is_background(a.role)))
            return 0
        box = inbox.Inbox(a.role)
        if a.cmd == "put-json":
            return _put_json(box)
        if a.cmd == "put":
            # without --from — the sending session's own name (AIMOST_ROLE or its title), not an anonymous «?»
            box.put(a.text, sender=a.sender or inbox.session_name() or "", kind=a.kind, via=a.via, role=a.sender_role, channel=a.channel,
                    thread=a.thread, post=a.post, extra={"src": "peer"})     # not chat: the dialog database skips it
            from . import dispatch
            if inbox.mode_of(a.role, background=dispatch.is_background(a.role))[0] == "cli":
                print(f"aimost inbox: {a.role} is in CLI mode — it is woken if idle and live, otherwise it answers when its owner runs /inbox (event stored)",
                      file=sys.stderr)
            return 0
        if a.cmd == "unread":
            events = box.unread(ack=a.ack, before_peer=a.before_peer, reader="cli")
            known = inbox.handles() if events else {}
            limit = int(os.environ.get("AIMOST_EVENT_MAX", inbox.DEFAULT_EVENT_MAX))
            for i, e in events:
                print(inbox.format_event(i, e, a.role, known, limit))
            return 0
        if a.cmd == "count":
            print(box.count())
            return 0
        if a.cmd == "urgent":
            return 0 if box.urgent() else 1
        if a.cmd == "peer-pending":
            r = box.peer_pending()
            if not r:
                return 1
            print(f"{r[0]} {', '.join(r[1])}")
            return 0
        if a.cmd == "show":
            e = box.show(a.number)
            if e is None:
                return 1
            print(json.dumps(e, ensure_ascii=False, indent=2))
            return 0
        box.subscribe(a.cmd, a.thread)
        print(f"{a.role}: {a.cmd} {a.thread}")
        return 0
    except inbox.InboxError as err:
        print(f"aimost inbox: {err}", file=sys.stderr)
        return err.code


def _put_json(box: "inbox.Inbox") -> int:
    """Take a forwarded event (JSON on stdin) into the local inbox; never forwards on, so two machines cannot loop. Only
    the fields ``put`` itself writes are taken, their types checked; a repeated ``id`` is accepted and not stored."""
    limit = forward.MAX_BYTES_CAP + 4096          # what a config may let through, plus the JSON frame
    raw = sys.stdin.buffer.read(limit + 1)
    try:
        if len(raw) > limit:
            raise ValueError("too large")
        d = json.loads(raw.decode("utf-8"))
        if not isinstance(d, dict) or not isinstance(d.get("text"), str) or not d["text"]:
            raise ValueError("no text")
        e = {"at": str(d.get("at") or inbox.now_iso())}
        for k in ("from", "kind", "text", "thread", "channel", "via", "role", "post", "id", "reminder", "fire", "peers"):
            v = d.get(k)
            if v is None:
                continue
            if not isinstance(v, str):
                raise ValueError(f"{k} is not a string")
            e[k] = v
        for k in ("held", "declined", "trusted_bot"):
            if d.get(k) is True:
                e[k] = True
        e.setdefault("kind", "message")
        if e.get("role", "") not in ("", "owner", "peer", "person"):
            raise ValueError("bad role")
        if e.get("id") and not re.fullmatch(r"[A-Za-z0-9]{8,64}", e["id"]):
            raise ValueError("bad id")
    except (ValueError, UnicodeDecodeError) as err:
        print(f"aimost inbox: put-json: bad event ({err})", file=sys.stderr)
        return 2
    box.append(e)
    return 0


def _why(k: dict) -> List[str]:
    """For a role that would not be woken closed: the reasons, each with the owner's command that changes it."""
    role, out = k["role"], []
    if not k["in_registry"]:
        out.append(f"{role} is not in the wake registry, so a closed session of it is not resumed — "
                   f"the owner can run: aimost wake add {role} --relaunch on")
    elif k["relaunch"] != "on":
        out.append(f"{role} has relaunch {k['relaunch']}, so a closed session of it is not resumed — "
                   f"the owner can run: aimost wake add {role} --relaunch on")
    if k["has_resume_session"] is None:
        out.append(f"the {k['adapter']} adapter cannot say whether {role} has a session to resume")
    elif not k["has_resume_session"]:
        if not k["inbox"] and not k["in_registry"]:
            out.append(f"{role} has never been started; start it once so it has a session: {k['hint']}")
        else:
            out.append(f"the {k['adapter']} adapter finds no session of {role} to resume; start it once: {k['hint']}")
    return out


def _known(roles: List[str], as_json: bool) -> int:
    from . import dispatch
    rows = [dispatch.known(r) for r in roles]
    if as_json:
        print(json.dumps([{k: v for k, v in r.items() if k != "hint"} for r in rows], ensure_ascii=False, indent=1))
    else:
        for r in rows:
            who = r["role"] + (f" (live: {r['live']})" if r["live"] else "")
            if r["wakes_closed"]:
                print(f"{who}: a closed session would be resumed ({r['adapter']}, relaunch on)")
                continue
            print(f"{who}: would NOT be woken closed")
            for line in _why(r):
                print(f"  - {line}")
    return 0 if all(r["wakes_closed"] for r in rows) else 1
