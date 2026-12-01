"""The offline watcher (status + bot-hours specs): a dead bridge shows on its bots, and a person who writes to one
of them is told, in the thread, when the answer will come.

Where. In the edge, every ``EDGE_OFFLINE_EVERY_S`` (60 s; 0 — off, and off without ``EDGE_BOT_TOKEN``). The edge sees
every heartbeat (status spec), so it is the one who can say "offline" when the owner's machine cannot. A bot whose
heartbeat is fresh belongs to its bridge again — the watcher stops touching it and never clears a status it did not set
(the bridge rewrites its own once it is back).

What it does for a stale bot (heartbeat older than 3 minutes, but present — an absent heartbeat is nobody's verdict):
the bot's status — 🌙 "until <opening>" when the last heartbeat said the hours are closed and will open, else
⚫ "bridge offline since <seen>" (both in the owner's time, from the heartbeat's ``tz``) — and one ephemeral post to
the author of every post that addressed the bot since then: direct, mention, or a reply in a thread the bot started.
Who was answered lives in ``<EDGE_DATA>/offline-replied.json``, trimmed to 7 days. The posts themselves are untouched:
the bridge picks them up when it is back.
"""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Dict, Optional, Tuple

from . import commands, heartbeat, hours
from .looparb import MENTION_RE

KEEP_S = 7 * 86400


def offline_status(hb: dict, now: Optional[float] = None) -> Tuple[str, str, str]:
    """(emoji, status text, owner's time) for a stale heartbeat: 🌙 while the hours explain the silence, ⚫ otherwise.
    The heartbeat carries the owner's UTC offset; the edge renders the owner's clock, not its own."""
    now = time.time() if now is None else now
    tz = hb.get("tz")
    shift = (tz - hours.tz_minutes()) * 60 if isinstance(tz, int) else 0
    h = hb.get("hours") or {}
    nxt = h.get("next_open")
    if not h.get("open", True) and nxt and nxt / 1000 + shift > now:
        when = hours.fmt_when(nxt + shift * 1000, now=now + shift)
        return "crescent_moon", "until " + when, when
    when = hours.fmt_when(hb["seen"] + shift * 1000, now=now + shift)
    return "black_circle", "bridge offline since " + when, when


class Watcher:
    def __init__(self, edge, every_s: float = 60.0):
        self.edge = edge
        self.every = every_s
        self.path = Path(edge.env.get("EDGE_DATA", "/edge-data")) / "offline-replied.json"
        self._stop = threading.Event()
        self._users: Dict[str, dict] = {}

    def start(self) -> None:
        threading.Thread(target=self._loop, name="edge-offline", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.wait(self.every):
            try:
                self.run()
            except Exception as x:
                self.edge.log(f"offline: {type(x).__name__}: {x}")

    # ── one round
    def run(self, now: Optional[float] = None) -> None:
        now = time.time() if now is None else now
        replied = self._load(now)
        changed = False
        for b in commands._bots(self.edge):
            uid = b["user_id"]
            try:
                hb = heartbeat.fetch(self.edge.api, uid)
            except Exception as x:
                self.edge.log(f"offline: heartbeat of {uid}: {type(x).__name__}")
                continue
            if not hb or not heartbeat.offline(hb, now):
                continue                       # never written, or alive again — the bridge owns the status
            bot = self._user(uid)
            if not bot or bot.get("delete_at"):
                continue
            emoji, text, when = offline_status(hb, now)
            self._set_status(bot, emoji, text)
            changed |= self._notify(bot, hb, when, emoji == "black_circle", replied, now)
        if changed:
            self._save(replied)

    # ── the status
    def _set_status(self, bot: dict, emoji: str, text: str) -> None:
        try:
            cur = json.loads((bot.get("props") or {}).get("customStatus") or "null")
        except ValueError:
            cur = None
        if cur and cur.get("emoji") == emoji and cur.get("text") == text:
            return
        self.edge.api("PUT", f"/users/{bot['id']}/status/custom", {"emoji": emoji, "text": text})
        bot.setdefault("props", {})["customStatus"] = json.dumps({"emoji": emoji, "text": text})

    # ── the ephemeral lines
    def _notify(self, bot: dict, hb: dict, when: str, since: bool, replied: dict, now: float) -> bool:
        uid, name = bot["id"], bot.get("username") or ""
        owner = self._user(self.edge.bot_owner(uid) or "") or {}
        changed = False
        for ch in self._channels(uid):
            try:
                r = self.edge.api("GET", f"/channels/{ch['id']}/posts?per_page=50") or {}
            except Exception:
                continue
            posts = r.get("posts") or {}
            for pid in r.get("order") or []:                # newest first
                p = posts.get(pid) or {}
                if p.get("create_at", 0) < hb["seen"]:
                    break
                if p.get("user_id") == uid or pid in replied or p.get("type") or not p.get("create_at"):
                    continue                               # system messages address nobody
                author = self._user(p.get("user_id") or "")
                if not author or author.get("is_bot"):
                    continue                                 # bots and bridges are not people to answer
                root = p.get("root_id") or ""
                ok = ch.get("type") in ("D", "G")            # a direct or group message to the bot
                if not ok and name in {m.lower() for m in MENTION_RE.findall(p.get("message") or "")}:
                    ok = True                                # mentioned by login
                if not ok and root:
                    try:                                     # a reply in a thread the bot started
                        ok = (self.edge.api("GET", f"/posts/{root}") or {}).get("user_id") == uid
                    except Exception:
                        pass
                if not ok:
                    continue
                replied[pid] = now
                changed = True
                line = (f"@{owner.get('username', '')}'s bridge is offline since {when} — the post will arrive when the "
                        f"machine is back" if since else f"outside working hours — the role answers from {when}")
                try:
                    self.edge.api("POST", "/posts/ephemeral",
                                  {"user_id": author["id"], "post": {"channel_id": ch["id"], "root_id": root,
                                                                     "message": line}})
                except Exception as x:
                    self.edge.log(f"offline: ephemeral to {author['id']}: {type(x).__name__}")
        return changed

    def _channels(self, uid: str) -> list:
        out = []
        try:
            for t in self.edge.api("GET", f"/users/{uid}/teams") or []:
                out += self.edge.api("GET", f"/users/{uid}/teams/{t['id']}/channels") or []
        except Exception as x:
            self.edge.log(f"offline: channels of {uid}: {type(x).__name__}")
        return out

    def _user(self, uid: str) -> Optional[dict]:
        if uid not in self._users:
            try:
                self._users[uid] = self.edge.api("GET", f"/users/{uid}")
            except Exception:
                self._users[uid] = None
        return self._users[uid]

    # ── who was answered already
    def _load(self, now: float) -> dict:
        try:
            d = json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in d.items() if now - v < KEEP_S}

    def _save(self, d: dict) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(json.dumps(d))
            tmp.replace(self.path)
        except OSError as x:
            self.edge.log(f"offline: replied file: {x}")


def start(edge, every_s: float) -> Watcher:
    w = Watcher(edge, every_s)
    w.start()
    return w
