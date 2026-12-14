"""The bridge's loop guard asks the owner what next (delivery spec, "Agent loop guard").

After ``AIMOST_LINK_LOOP_LIMIT`` (6) agent posts in a row in a thread without a person the bridge stops delivering the
thread. Instead of a bare line it asks the edge for a card in the thread, addressed to the connection's owner, with three
buttons:

    ▶️ N more posts           the count starts again from the press — the press is a person's word
    ♾️ no limit in this thread  the guard is off for this thread only, kept across restarts
    ⏹ stop the thread          the thread stays paused until a person writes in it

The edge adds its own "✍️ own answer" (taken as "N more": the owner's word) and "🚫 Decline" (taken as "stop").

The edge down — the old line "⏸ waiting for a person" with what to do in words (write in the thread).

Settings: ``AIMOST_LINK_LOOP_LIMIT`` (6), ``AIMOST_LINK_LOOP_HELD_MAX`` (20) stopped posts kept per thread.

State: ``<link state>/<connection>.loop-guard.json`` — per thread root: ``paused`` (the card or the line is out),
``reset_at`` (ms of the last "N more" press: posts up to it are not counted), ``free`` (no limit), ``q``/``post`` (the
card), ``role`` (whose bot asked for it), ``held`` (the posts it stopped — handed over on "N more" and "no limit"). The
card itself shows the choice; nothing more is posted in the thread.
"""

from __future__ import annotations

import os
import sys
import time
from typing import Optional

from . import cardreq, questions
from .names import P

SINK = "aimost:loop-guard"
MORE, FREE, STOP = 1, 2, 3


def limit() -> int:
    return int(os.environ.get("AIMOST_LINK_LOOP_LIMIT", "6"))


def held_max() -> int:
    return int(os.environ.get("AIMOST_LINK_LOOP_HELD_MAX", "20"))


KEEP_S = 7 * 86400     # a thread's record without a pause, a limit off or held posts is dropped after this


def log(m: str) -> None:
    sys.stderr.write("aimost link: " + m + "\n")
    sys.stderr.flush()


def _path(link):
    return link.loop_state_path


def load(link) -> dict:
    from .link import jload
    return jload(_path(link), {})


def save(link, st: dict) -> None:
    from .link import jsave
    old = time.time() - KEEP_S
    for r in [r for r, t in st.items() if not (t.get("paused") or t.get("free") or t.get("held"))
              and (t.get("at") or 0) < old and (t.get("reset_at") or 0) / 1000 < old]:
        del st[r]
    jsave(_path(link), st)


def options(n: int):
    return [f"▶️ {n} more posts", "♾️ no limit in this thread", "⏹ stop the thread"]


def card_text(n: int, owner: str) -> str:
    return (f"⏸ Agents wrote {n} posts in a row in this thread without a person, so the bridge stopped handing the "
            f"next ones to the agents.\n\n"
            f"@{owner}, what next? Writing in the thread works too: a person's post lets them go on.")


def warning(owner: str) -> str:
    """Added to the event of the last post the guard lets through: the addressee's next post stops the thread."""
    return (f"\n\n⚠️ aimost: this thread is one agent post from the loop guard — your next post here stops it. If the "
            f"work needs more, mention @{owner} in that post and ask for a word to go on.")


def trip(link, p: dict, who: str, root: str) -> None:
    """The guard stopped ``p``: once per pause, the card (or the line when the edge does not answer)."""
    st = load(link)
    t = st.setdefault(root, {})
    if t.get("paused"):
        return
    n, owner = limit(), getattr(link.ctx, "owner_login", "") or link.c.get("OWNER", "")
    t.update(paused=True, role=who, channel=p["channel_id"], at=int(time.time()))
    spec = questions.check({"context": card_text(n, owner),
                            "parts": [{"title": "Let the agents go on?", "text": "", "options": options(n)}],
                            "to": [owner], "sink": SINK, "discuss": False})
    qid = questions.new_id()
    payload = {"kind": "ask", "q": qid, "spec": spec, "to": spec["to"], "mention": [owner],
               "ask_button": cardreq.ask_button(link.c)}
    try:
        post = cardreq.ask(lambda m, path, b=None: link.api(m, path, b, who=who), link.c, link.ctx.edge_id(),
                           link.ids[who], p["channel_id"], payload, root_id=root, props={"agent": who})
        t.update(q=qid, post=post["id"])
    except Exception as e:      # the edge down or refusing: the line, with what to do in words
        log(f"[{link.name}] thread {root[:6]}: loop guard card not drawn ({e}) — the line instead")
        link.api("POST", "/posts", {"channel_id": p["channel_id"], "root_id": root,
                                    "message": f"⏸ waiting for a person — {n} agent posts in a row without one. "
                                               f"@{owner}, write in the thread to let them go on."}, who=who)
    save(link, st)
    log(f"[{link.name}] thread {root[:6]}: loop guard")


def on_answer(link, p: dict, who: str) -> None:
    """A press on the card: only the owner's, as the edge recorded it — the props are no proof."""
    props = p.get("props") or {}
    q = props.get(P("question"))
    st = load(link)
    root = next((r for r, t in st.items() if t.get("q") and t.get("q") == q and t.get("post") == p["id"]), None)
    if not root:
        return
    t = st[root]
    for a in link.ctx.presses(p["id"], who):
        if a.get("kind") != "answer" or a.get("user_id") != link.owner or (a.get("at") or 0) <= t.get("answered", 0):
            continue
        opt = a.get("option")
        if a.get("declined"):
            opt = STOP          # the edge's "🚫 Decline": no word to go on
        elif not opt and a.get("text"):
            opt = MORE          # the owner's own answer is a person's word
        if opt not in (MORE, FREE, STOP):
            continue
        t["answered"] = a.get("at") or int(time.time() * 1000)
        if opt == MORE:
            t.update(paused=False, reset_at=t["answered"])
        elif opt == FREE:
            t.update(paused=False, free=True)
        t.pop("q", None)
        held = t.pop("held", []) if opt in (MORE, FREE) else []
        save(link, st)
        log(f"[{link.name}] thread {root[:6]}: loop guard — the owner chose {('more', 'no limit', 'stop')[opt - 1]}"
            + (f", {len(held)} stopped post(s) handed over" if held else ""))
        for h in held:          # the posts the guard stopped go where they were going: the card shows the choice itself
            try:
                link.release_held(h)
            except Exception as e:
                log(f"[{link.name}] thread {root[:6]}: stopped post {str(h.get('post'))[:6]} not handed over ({e})")
        return


def hold(link, root: str, post: str, who: str, role: str, channel: str) -> None:
    """Remember a post the guard stopped: "N more" and "no limit" hand it over."""
    st = load(link)
    t = st.setdefault(root, {})
    held = [h for h in t.get("held", []) if (h.get("post"), h.get("who")) != (post, who)]   # one post, several of our bots
    t["held"] = (held + [{"post": post, "who": who, "role": role, "channel": channel}])[-held_max():]
    save(link, st)


def is_free(link, root: str) -> bool:
    return bool(load(link).get(root, {}).get("free"))


def reset_at(link, root: str) -> int:
    return int(load(link).get(root, {}).get("reset_at") or 0)


def lift(link, root: str) -> None:
    """The chain is broken — a person wrote in the thread, whether or not the post reached a bot: the pause is over (the
    next trip asks again)."""
    st = load(link)
    t = st.get(root)
    if t and (t.get("paused") or t.get("held")):
        t["paused"] = False
        t.pop("q", None)
        t.pop("held", None)      # the person's post is what the agents answer now
        save(link, st)
