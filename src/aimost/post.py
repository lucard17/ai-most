"""Posting as a role's bot (specs: text, questions; delivery → relay bot).

A role posts with its own bot (``connections.bot``): the author of the post is real, so mentions and threads work. An
admitted role without a bot may post through the connection's relay bot — only into the owner's direct message and its
own threads there, every post signed "from session <role> · via relay <bot>" in the first line.

Where a post goes:
- ``channel="dm"`` (default) — the direct message with the owner; ``dm:<login>`` — with that person; any other value —
  a channel of the connection's team by name;
- with ``thread`` and no explicit channel — the thread's own channel;
- no ``thread`` during a chat-started turn (activity state of the role) — into that turn's thread, unless ``new_thread``.

Every outgoing text goes through ``textcheck.run`` first; a refusal is ``PostError`` with the check's exit code.
For ``aimost post`` (``keep_dialogs``) the reason rule is decided on the resolved target before anything is posted, and
the post that went out is written into the dialog database (spec: dialogs).
Exit codes: 2 usage, 3 not admitted / no bot / someone else's post, 4–7 text checks, 8 the bot is not in the channel,
20–39 plugin text checks.
"""

from __future__ import annotations

import hashlib
import inspect
import os
import re
import subprocess
import sys
import time
import urllib.error
from pathlib import Path
from typing import Callable, Dict, List, Optional

from . import askstore, attest, cardreq, confirm, connections, dialogs, edgecards, inbox, mattermost, paths, plugins, \
    questions, textcheck
from .names import P



def permalink(conn: dict, post_id: str) -> str:
    """The post's link a person opens (``<URL>/<TEAM>/pl/<id>``) — printed so a session can hand it on."""
    return conn.get("URL", "").rstrip("/") + "/" + conn.get("TEAM", "") + "/pl/" + str(post_id)

class PostError(Exception):
    def __init__(self, message: str, code: int = 2):
        super().__init__(message)
        self.code = code
        self.edge_down = False          # the edge gave no card (``cardreq.EdgeDown``)


def role_name() -> Optional[str]:
    return inbox.session_name()


def turn_state(role: str) -> Optional[dict]:
    """The role's running chat turn (``aimost activity``): via, root, from, role…"""
    from . import activity
    return activity.turn(role)


def _mermaid_dir() -> Path:
    return Path(os.environ.get("AIMOST_MERMAID_DIR") or Path(os.path.expanduser("~")) / ".cache" / "aimost" / "mermaid")


MERMAID = re.compile(r"^```mermaid[^\n]*\n(.*?)^```[ \t]*$", re.S | re.M)


def document(files: List[str]) -> bool:
    """One `.md` file: without text it is the post's text, not an attachment (``aimost post --file report.md``)."""
    return len(files) == 1 and files[0].endswith(".md")


def mermaid_images(text: str, warn: Callable[[str], None] = lambda m: None) -> List[str]:
    """PNG files of the ```mermaid blocks of text. Desktop clients draw them with a server plugin, phones show the code —
    so the images go into the thread as well. Renderer: ``AIMOST_MERMAID_BIN <in.mmd> <out.png>``, else mermaid-cli in
    Docker. A diagram that fails to render is skipped with a warning."""
    pngs = []
    for n, m in enumerate(MERMAID.finditer(text or ""), 1):
        src = m.group(1)
        d = _mermaid_dir()
        d.mkdir(parents=True, exist_ok=True)
        os.chmod(d, 0o700)
        h = hashlib.sha256(src.encode()).hexdigest()[:16]
        mmd, png = d / f"{h}.mmd", d / f"{h}.png"
        if not png.exists():
            mmd.write_text(src, encoding="utf-8")
            cmd = [os.environ["AIMOST_MERMAID_BIN"], str(mmd), str(png)] if os.environ.get("AIMOST_MERMAID_BIN") else \
                ["docker", "run", "--rm", "--memory", "1g", "-u", f"{os.getuid()}:{os.getgid()}", "-v", f"{d}:/data",
                 "minlag/mermaid-cli", "-i", f"/data/{h}.mmd", "-o", f"/data/{h}.png", "-b", "white", "-s", "2"]
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
                err = (r.stderr or r.stdout).strip()[-200:] if r.returncode else ""
            except (OSError, subprocess.TimeoutExpired) as x:
                err = str(x)[:200]
            if err or not png.exists():
                warn(f"diagram {n} not rendered — left as code: {err}")
                continue
        pngs.append(str(png))
    return pngs


class Poster:
    """A role's handle on one connection: its bot (or the relay), API calls, channel resolution, text checks."""

    def __init__(self, role: str, via: Optional[str] = None, warn: Callable[[str], None] = None):
        self.role = role
        self.warn = warn or (lambda m: print(f"aimost post: {m}", file=sys.stderr))
        if via:
            conn = connections.connections().get(via)
            if not conn:
                raise PostError(f"no connection {via!r} in {paths.config_dir() / 'connections'}")
            if not connections.admitted(conn, role):
                raise PostError(f"session {role} is not admitted by connection {via} — nothing posted", 3)
        else:
            conn = connections.own_connection(role)
            if not conn:
                raise PostError(f"session {role} is not admitted by any connection — nothing posted", 3)
        self.conn = conn
        self.relay: Optional[str] = None
        self.token = connections.bot(conn, role)
        if not self.token:
            self.token = connections.relay(conn, role)
            if self.token:
                self.relay = conn["RELAY"].strip()
        if not self.token:
            raise PostError(f"{role} has no bot in connection {conn['NAME']} (and no relay) — nothing posted", 3)
        self._me: Optional[dict] = None
        self.deadline: Optional[float] = None
        self.keep_dialogs = False               # `aimost post`: the reason rule and the dialog database (spec: dialogs)
        self.why = ""
        self._where_ch: dict = {}
        self._card: Optional[dict] = None       # the question card ``ask_at`` posted last

    @classmethod
    def with_token(cls, role: str, conn: dict, token: str, relay: Optional[str] = None,
                   warn: Callable[[str], None] = None) -> "Poster":
        """A handle with a token the caller chose — the mirror of a terminal question (``mirror``): the role's own bot,
        or the relay of ``ASK_MIRROR_VIA`` for a role that connection does not admit (questions spec)."""
        self = cls.__new__(cls)
        self.role, self.conn, self.token, self.relay = role, conn, token, relay
        self.warn = warn or (lambda m: print(f"aimost post: {m}", file=sys.stderr))
        self._me, self.deadline = None, None
        self.keep_dialogs, self.why, self._where_ch, self._card = False, "", {}, None
        return self

    # ── basics ─────────────────────────────────────────────────────────────────────────────────────────────────────
    def api(self, method: str, path: str, body: object = None):
        if self.deadline is None:
            return mattermost.api(self.conn, method, path, body, token=self.token)
        left = self.deadline - time.monotonic()      # a hook's bounded call: every request shares one budget
        if left <= 0:
            raise TimeoutError("the time for the card is spent")
        return mattermost.api(self.conn, method, path, body, token=self.token, timeout=left)

    @property
    def me(self) -> dict:
        if self._me is None:
            self._me = self.api("GET", "/users/me")
        return self._me

    @property
    def sig(self) -> str:
        return f"from session {self.role} · via relay {self.me.get('username', self.relay)}" if self.relay else ""

    def sign(self, t: str) -> str:
        """The relay's signature as the first line (already there — not repeated)."""
        if not self.sig or (t or "").startswith(self.sig):
            return t
        return self.sig + ("\n" + t if t else "")

    def _not_member(self, where: str):
        raise PostError(f"bot @{self.me.get('username', self.role)} is not in {where} — add it to the channel (--invite "
                        "does not help: it adds addressees and mentioned people) or post where it is", 8)

    def _as_member(self, where, f):
        try:
            return f()
        except urllib.error.HTTPError as x:
            if x.code != 403:
                raise
            self._not_member(where() if callable(where) else where)

    def channel_name(self, cid: str) -> str:
        try:
            return self.api("GET", f"/channels/{cid}").get("name") or cid
        except Exception:
            return cid

    def dm_with(self, login: str) -> str:
        try:
            uid = self.api("GET", f"/users/username/{login}")["id"]
        except urllib.error.HTTPError as x:
            if x.code != 404:
                raise
            raise PostError(f"no user @{login} in this chat — `aimost who <name>`", 6)
        return self.api("POST", "/channels/direct", [self.me["id"], uid])["id"]

    def check(self, draft: textcheck.Draft) -> textcheck.Draft:
        draft.conn, draft.call, draft.me = self.conn, self.api, self.me["id"]
        try:
            textcheck.run(draft)
        except textcheck.Refused as r:
            raise PostError(r.hint, r.code)
        finally:
            for n in draft.notes:
                self.warn(n)
            draft.notes = []
        return draft

    # ── where ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def resolve(self, channel: str = "dm", thread: str = "", new_thread: bool = False) -> Dict[str, object]:
        """→ {channel_id, thread, auto_thread}. Applies the turn thread and the relay rules."""
        channel = channel or "dm"
        auto = False
        if not thread and not new_thread and channel == "dm":
            turn = turn_state(self.role)
            if turn and not turn.get("ended") and turn.get("via") == self.conn["NAME"] and turn.get("root"):
                thread, auto = turn["root"], True
            if auto and self.relay:          # the turn's thread may belong to another bot: the relay then starts anew
                try:
                    self.api("GET", f"/posts/{thread}")
                except Exception:
                    thread, auto = "", False
        if self.relay and channel != "dm":
            raise PostError(f"relay {self.relay} posts only into the direct message of "
                            f"{self.conn.get('OWNER', 'the owner')} (`--channel dm`, no --pin): channels and other people "
                            f"— with the session's own bot (`aimost bot add {self.role}` on the owner's word) — nothing "
                            "posted", 3)
        if thread and channel == "dm":
            # a thread knows its channel; `dm` from an event is the DM with the event's author, not with the owner
            cid = self._as_member(f"the channel of thread {thread} (closed to the bot)",
                                  lambda: self.api("GET", f"/posts/{thread}"))["channel_id"]
        elif channel == "dm" or channel.startswith("dm:"):
            peer = channel[3:].lstrip("@") if channel.startswith("dm:") else self.conn.get("OWNER", "")
            if not peer:
                raise PostError(f"connection {self.conn['NAME']} has no OWNER — say where: --channel <name>|dm:<login>")
            cid = self.dm_with(peer)
        else:
            try:
                cid = self._as_member(channel, lambda: self.api(
                    "GET", f"/teams/name/{self.conn.get('TEAM', '')}/channels/name/{channel}"))["id"]
            except urllib.error.HTTPError as x:
                if x.code != 404:
                    raise
                raise PostError(f"no channel {channel!r} in team {self.conn.get('TEAM', '')}")
        if self.relay:
            dm = self.dm_with(self.conn["OWNER"])
            if thread:
                r = self.api("GET", f"/posts/{thread}")
                r = self.api("GET", f"/posts/{r['root_id']}") if r.get("root_id") else r
                if r.get("channel_id") != dm or r.get("user_id") != self.me["id"] or \
                        (r.get("props") or {}).get("agent") != self.role:
                    if not auto:
                        raise PostError(f"thread {thread} is not a thread of session {self.role} in the DM of relay "
                                        f"{self.relay}: the relay posts only into its own threads of the owner's DM — "
                                        "nothing posted", 3)
                    thread, auto = "", False
                else:
                    thread = r["id"]
            cid = dm
        return {"channel_id": cid, "thread": thread, "auto_thread": auto}

    def _props(self) -> dict:
        return {"agent": self.role, **({"relay": self.relay} if self.relay else {})}

    # ── the dialog database (spec: dialogs) ────────────────────────────────────────────────────────────────────────
    def reason_rule(self, where: Dict[str, object]) -> None:
        """Decided on the resolved target, before anything is posted: a post into an open or private channel needs
        ``--why`` when it starts a thread or goes into a thread the role has no dialog in — never in the running turn's
        thread. With the database off or unreadable only the new thread needs it. Raises ``PostError`` (2)."""
        if not self.keep_dialogs:
            return
        cid = str(where["channel_id"])
        ch = self._as_member(lambda: cid, lambda: self.api("GET", f"/channels/{cid}")) or {}
        self._where_ch = {"channel": cid, "channel_type": ch.get("type") or "", "channel_name": ch.get("name") or ""}
        if ch.get("type") not in ("O", "P") or self.why:
            return
        thread = str(where.get("thread") or "")
        name = ch.get("name") or cid
        if not thread:
            raise PostError(f"a new thread in channel {name} needs its reason: --why \"<one line: why this thread is "
                            "opened>\" (the reason is kept with the dialog, not added to the post) — nothing posted")
        turn = turn_state(self.role) or {}
        if not turn.get("ended") and turn.get("via") == self.conn["NAME"] and turn.get("root") == thread:
            return
        if dialogs.has_dialog(self.role, self.conn["NAME"], thread) is False:
            raise PostError(f"session {self.role} has no dialog in thread {thread} of channel {name}: a first post there "
                            "needs its reason — --why \"<one line: why you write into this thread>\" — nothing posted")

    def record(self, posted: dict, text: str, kind: str = "post") -> None:
        """The post that went out, into the dialog database: its first post id and full text. Never raises."""
        if not self.keep_dialogs or not posted.get("id"):
            return
        ch = self._where_ch if self._where_ch.get("channel") == posted.get("channel_id") else \
            {"channel": posted.get("channel_id") or ""}
        dialogs.record_out(self.role, self.conn["NAME"], posted.get("root_id") or posted["id"], posted["id"], text,
                           why=self.why, kind=kind, **ch)

    def _own(self, post: dict) -> bool:
        return post.get("user_id") == self.me["id"] and (not self.relay or (post.get("props") or {}).get("agent") == self.role)

    def _turn_author(self, post: dict) -> Optional[str]:
        """The author of the message that started the chat turn, when this reply goes into that turn's thread in a channel:
        people get thread notifications only when mentioned. Not for peers, an author already mentioned, DMs."""
        t = turn_state(self.role) or {}
        u = (t.get("from") or "").lstrip("@")
        if t.get("ended") or t.get("via") != self.conn["NAME"] or not u or t.get("role") not in ("owner", "person") \
                or post.get("root_id") != t.get("root") or u.lower() == (self.me.get("username") or "").lower():
            return None
        if textcheck.mentioned(post.get("message") or "", u):
            return None
        try:
            if self.api("GET", f"/channels/{post['channel_id']}").get("type") in ("D", "G"):
                return None
        except Exception:
            return None
        return u

    def _phone_copy(self, channel_id: str, root: str, text: str) -> None:
        pngs = mermaid_images(text, self.warn)
        if pngs:
            self.api("POST", "/posts", {"channel_id": channel_id, "root_id": root, "props": self._props(),
                                        "message": self.sign("🖼 diagrams as images — for phones (desktop draws them in "
                                                             "the post)"),
                                        "file_ids": [mattermost.upload(self.conn, channel_id, f, self.token)
                                                     for f in pngs[:10]]})

    # ── a post ─────────────────────────────────────────────────────────────────────────────────────────────────────
    def send(self, text: str = "", *, files: List[str] = (), channel: str = "dm", thread: str = "",
             new_thread: bool = False, attach: bool = False, invite: bool = False, plain: bool = False,
             pin: str = "", expire_ms: Optional[int] = None, kind: str = "") -> List[str]:
        """A text post (and/or files). ``.md`` without text — the post's text, in parts into the thread when long. → lines
        of output."""
        files = list(files)
        for f in files:
            if not os.path.isfile(f):
                raise PostError(f"no file {f}")
        if not text and not files:
            raise PostError("nothing to post: text or --file")
        if pin and thread:
            raise PostError("--pin — a top-level post with text, no --thread and no buttons")
        where = self.resolve(channel, "" if pin else thread, new_thread or bool(pin))
        if not pin:
            self.reason_rule(where)
        cid = where["channel_id"]
        md_text = not text and document(files)
        chunks = [text]
        if md_text:
            with open(files[0], encoding="utf-8", errors="replace") as f:
                chunks = textcheck.md_chunks(f.read())
        d = self.check(textcheck.Draft(chunks[0], chunks=chunks[1:], files=files, plain=plain, channel_id=cid,
                                       invite=invite, layout=not md_text and not pin))
        chunks = [d.message] + d.chunks
        if pin and len(chunks) > 1:
            raise PostError("--pin: the text is longer than one post — shorten it (a pin is one post)")
        props = self._props()
        if expire_ms:                       # the edge's pass deletes it after this (admin spec)
            props[P("expires_at")] = int(time.time() * 1000) + expire_ms
        if kind:                            # the channel's rule for this kind applies (admin spec)
            props[P("post_kind")] = kind
        post = {"channel_id": cid, "props": props,
                "message": chunks[0] + (f"\n\n_(part 1 of {len(chunks)}, the rest — in the thread)_"
                                        if len(chunks) > 1 else "")}
        if where["thread"]:
            post["root_id"] = where["thread"]
        post["message"] = self.sign(post["message"])
        if post.get("root_id") and post["message"] and not pin:
            au = self._turn_author(post)
            if au:
                post["message"] = f"@{au} " + post["message"]
        if files and not pin and (not md_text or attach):
            post["file_ids"] = [mattermost.upload(self.conn, cid, f, self.token) for f in files]
        if pin:
            return self._pin(post, pin)
        p = self._as_member(lambda: self.channel_name(cid), lambda: self.api("POST", "/posts", post))
        root = post.get("root_id") or p["id"]
        self._phone_copy(cid, root, chunks[0])
        for i, ch in enumerate(chunks[1:], 2):
            self.api("POST", "/posts", {"channel_id": cid, "root_id": root, "props": props,
                                        "message": self.sign(ch) + f"\n\n_(part {i} of {len(chunks)})_"})
            self._phone_copy(cid, root, ch)
        self.record(dict(p, root_id=post.get("root_id") or ""), "\n\n".join(c for c in chunks if c) or
                    "\n".join(os.path.basename(f) for f in files))
        out = [f"posted ({self.conn['NAME']}, post {p['id']}" + (f", {len(chunks)} parts" if len(chunks) > 1 else "") + ") "
               + permalink(self.conn, p["id"])]
        if where["auto_thread"] and post.get("root_id"):
            self.warn(f"into the turn's thread {post['root_id']} (a new post — --new-thread)")
        return out

    def _pin(self, post: dict, key: str) -> List[str]:
        """One pinned post per key and channel, edited in place."""
        post.pop("root_id", None)
        post["props"][P("pin")] = key
        cid = post["channel_id"]
        pinned = self.api("GET", f"/channels/{cid}/pinned") or {}
        mine = [x for x in (pinned.get("posts") or {}).values()
                if x.get("user_id") == self.me["id"] and (x.get("props") or {}).get(P("pin")) == key]
        if mine:
            old = max(mine, key=lambda x: x["create_at"])
            if old.get("message") == post.get("message"):
                return [f"pin {key!r} unchanged (post {old['id']})"]
            self.api("PUT", f"/posts/{old['id']}/patch", {"message": post["message"]})
            return [f"pin {key!r} updated (post {old['id']})"]
        p = self._as_member(lambda: self.channel_name(cid), lambda: self.api("POST", "/posts", post))
        self.api("POST", f"/posts/{p['id']}/pin")
        return [f"pin {key!r} created (post {p['id']})"]

    # ── a question ─────────────────────────────────────────────────────────────────────────────────────────────────
    def ask(self, spec: dict, *, to: str = "", channel: str = "dm", thread: str = "", new_thread: bool = False,
            invite: bool = False, ttl: Optional[float] = None, blocking: bool = False,
            sink: str = "", ref: str = "") -> List[str]:
        """A question with buttons; its answer comes as an ``answer`` event (or to the answer sink ``sink``, with ``ref`` —
        the question's id on the sink's side). The card is the edge account's: the bot posts a card request and the edge
        draws the buttons (``cardreq``); with the edge not answering nothing is posted (exit code 3)."""
        spec = questions.check(questions.norm_rec(spec))
        if ref and (not sink or len(ref) > 200 or any(c.isspace() for c in ref)):
            raise PostError(f"--ref {ref!r}: one word, with --sink")
        if ttl is not None and not ttl > 0:
            raise PostError(f"--ttl {ttl!r}: hours, a number above zero")
        where = self.resolve(channel, thread, new_thread)
        self.reason_rule(where)
        self._card = None
        out = self.ask_at(spec, where, to=to, channel=channel, invite=invite, ttl=ttl, blocking=blocking, sink=sink,
                          ref=ref)
        if self.keep_dialogs and self._card:
            try:                            # the card went out: recording it must not turn that into a failure
                self.record(self._card, questions.preview(spec), kind="question")
            except Exception:
                pass
        return out

    def ask_at(self, spec: dict, where: Dict[str, object], *, to: str = "", channel: str = "dm", invite: bool = False,
               ttl: Optional[float] = None, blocking: bool = False, sink: str = "", ref: str = "", q: str = "",
               record: Optional[dict] = None) -> List[str]:
        """``ask`` at a place already resolved (``{channel_id, thread, auto_thread}``). ``q`` — the ask id when the caller
        wrote the record first; ``record`` — fields the registry keeps beside the card's (a mirror's ``asked``,
        ``mirror``…). The registry keeps the question as asked (``asked: chat`` and ``spec`` by default)."""
        cid = where["channel_id"]
        ctype = self._where_ch["channel_type"] if self._where_ch.get("channel") == cid else \
            self.api("GET", f"/channels/{cid}").get("type")        # the reason rule read it already
        if not to and ctype != "D":
            raise PostError("--ask in a channel: to whom? `--to <login>[,<login>…]` — buttons are accepted only from them "
                            f"(the owner — `--to {self.conn.get('OWNER', '<owner>')}`). Without --to — only in a DM.")
        default = channel[3:].lstrip("@") if channel.startswith("dm:") else self.conn.get("OWNER", "")
        spec["to"] = [x.strip().lstrip("@") for x in (to or default).split(",") if x.strip()]
        if to:
            spec["mention"] = list(spec["to"])
        spec["discuss"] = ctype not in ("D", "G")
        if sink:
            spec["sink"] = sink
        if ref:
            spec["ref"] = ref
        d = self.check(textcheck.Draft("", ask=spec, to=spec["to"], channel_id=cid, invite=invite, layout=True))
        spec = d.ask
        own = getattr(plugins.sink(self.conn, sink), "buttons", None) if sink else None
        if own:
            # the sink's own buttons (its plugin takes the press) — kept in the spec: the edge redraws the post from it
            for n, part in enumerate(spec["parts"], 1):
                part.pop("actions", None)
                got = own(spec, n, **({"conn": self.conn} if _takes_conn(own) else {}))
                if got:
                    part["actions"] = questions.sink_actions(got, n)
        if self.sig:
            spec["context"] = self.sign(spec.get("context") or "")   # in the spec: the edge redraws the post from it
        asked = asked_spec(spec)
        qid = q or questions.new_id()
        edge = self.edge_id()
        # the meanings also folded into each part's text: an edge older than them still shows them (``questions.wire``)
        payload = {"kind": "ask", "q": qid, "spec": questions.wire(spec), "to": spec["to"], "mention": spec.get("mention") or [],
                   "ask_button": cardreq.ask_button(self.conn)}
        try:
            p = self._as_member(lambda: self.channel_name(cid), lambda: cardreq.ask(
                self.api, self.conn, edge, self.me["id"], cid, payload, where["thread"], props=self._props()))
        except cardreq.EdgeDown as e:
            err = PostError(str(e), 3)
            err.edge_down = not e.refused
            raise err
        root = p.get("root_id") or p["id"]
        self._card = {"id": p["id"], "channel_id": cid, "root_id": root if root != p["id"] else ""}
        rec = {"q": qid, "post": p["id"], "via": self.conn["NAME"], "thread": root, "at": int(time.time() * 1000),
               "title": questions.title(spec), "ttl": ttl, "to": spec["to"], "blocking": blocking, "state": "open",
               "hash": attest.text_hash(p.get("message") or ""), "asked": "chat", "spec": asked,
               **({"sink": sink} if sink else {}), **({"ref": ref} if ref else {})}
        rec.update(record or {})
        askstore.ask_record(self.role, rec)
        if where["auto_thread"] and where["thread"]:
            self.warn(f"into the turn's thread {where['thread']} (a new post — --new-thread)")
        return [f"posted ({self.conn['NAME']}, post {p['id']}) {permalink(self.conn, p['id'])}",
                f"question {qid} — the answer comes into the inbox as an answer event" +
                (f"; deadline {ttl:g} h — unanswered by then, the bridge cancels it" if ttl else
                 f"; lost its point — `aimost post --cancel {qid} \"<why>\"`"),
                "the card as the person sees it:\n" + questions.preview(
                    spec, [edgecards.DECLINE] + ([edgecards.ASK_ABOUT] if cardreq.ask_button(self.conn) else []))]

    def edge_id(self) -> str:
        """The edge account's id as the server says it; a card is asked for only from that account."""
        edge = attest.resolve_edge(self.conn, self.api)
        if not edge:
            raise PostError(f"connection {self.conn['NAME']} has no EDGE_ACCOUNT the server knows — a question is a card "
                            "the edge draws; set EDGE_ACCOUNT=<login> and run `aimost setup`", 3)
        return edge

    def cancel(self, target: str, why: str) -> List[str]:
        """Cancel the role's own question in place, by ask id or post id, or close its own confirmation card, by
        confirmation id or post id: the edge closes its card on the bot's request."""
        why = " ".join(why.split())
        if not why:
            raise PostError('--cancel <ask-id|confirmation id|post_id> "<why>" — the reason is required')
        if confirm.ID_RE.match(target):
            return self.cancel_confirmation(target, why)
        rec = askstore.asks(self.role).get(target) if target.startswith("ask-") else None
        if target.startswith("ask-") and not rec:
            raise PostError(f"{target} is not among the questions of session {self.role} — give the question's post_id")
        pid = rec["post"] if rec else target
        try:
            old = self.api("GET", f"/posts/{pid}")
        except urllib.error.HTTPError as x:
            if x.code not in (403, 404):
                raise
            raise PostError(f"post {pid} not found or closed to bot {self.role}")
        meta = attest.card_of(old, self.edge_id())
        if meta and meta.get("kind") == "confirm" and not target.startswith("ask-"):
            return self.cancel_confirmation(str(meta.get("id") or ""), why, old, meta)
        legacy = not meta and self._own(old)      # a question the bot drew itself before the edge published cards
        if not ((legacy or (meta and meta["requester"] == self.me["id"]))
                and (not self.relay or (old.get("props") or {}).get("agent") == self.role)):
            raise PostError(f"post {pid} was not asked for by bot {self.role}" +
                            (f" (relay {self.relay} posts for many sessions — only this one's question)" if self.relay
                             else "") + " — only your own question can be cancelled", 3)
        q = (old.get("props") or {}).get(P("question")) or ""
        if not q.startswith("ask-") or (rec and q != target):
            raise PostError(f"post {pid} is not an `aimost post --ask` question")
        st = askstore.ask_state(old)
        if st == "cancelled":
            why = (old["props"][P("cancelled")] or {}).get("why", "")
            return [f"question {q} already cancelled ({why})"]
        if st == "answered":
            askstore.ask_record(self.role, {"q": q, "state": "answered"})
            raise PostError(f"question {q} is already fully answered — nothing to cancel")
        why = self.check(textcheck.Draft(why, plain=True)).message
        if legacy:                                 # its presses count no more; closing it is the bot's own edit
            patch = questions.cancelled_patch(old, why, by=self.role)
            self.api("PUT", f"/posts/{pid}/patch", patch)
            askstore.ask_record(self.role, {"q": q, "post": pid, "state": "cancelled",
                                            "cancelled_at": patch["props"][P("cancelled")]["at"], "why": why})
            return [f"question {q} cancelled ({self.conn['NAME']}, post {pid}): {why}"]
        try:
            cardreq.change(self.api, self.conn, old, {"kind": "close", "outcome": "cancelled", "why": why},
                           props=self._props())
        except cardreq.EdgeDown as e:
            raise PostError(str(e), 3)
        at = ((self.api("GET", f"/posts/{pid}").get("props") or {}).get(P("cancelled")) or {}).get("at")
        askstore.ask_record(self.role, {"q": q, "post": pid, "state": "cancelled", "cancelled_at": at, "why": why})
        return [f"question {q} cancelled ({self.conn['NAME']}, post {pid}): {why}"]

    def cancel_confirmation(self, cid: str, why: str, card: Optional[dict] = None,
                            meta: Optional[dict] = None) -> List[str]:
        """Close the role's own confirmation card (authority: "A session closes its confirmation card"): by its id through
        the session's record, or by the card's post. Not pressed — the card gets "⏹ cancelled: <why>"; after ✅ the
        confirmation is withdrawn — the mark first, so the guard refuses at once, then the card ("⏹ withdrawn: <why>");
        an action that ran is not withdrawn. Refused, changing nothing: another role's card (3), a spent, declined,
        closed or unknown confirmation (2)."""
        rec = confirm.pending_record(self.role, cid)
        edge = self.edge_id()
        if card is None:
            if not rec:
                raise PostError(f"session {self.role} has no record of confirmation {cid} — give the card's post id", 2)
            try:
                card = self.api("GET", f"/posts/{rec['post']}")
            except urllib.error.HTTPError as x:
                if x.code not in (403, 404):
                    raise
                raise PostError(f"the card of confirmation {cid} (post {rec['post']}) is gone", 2)
            meta = attest.card_of(card, edge)
        pid = card["id"]
        if not meta or meta.get("kind") != "confirm" or meta.get("requester") != self.me["id"] \
                or meta.get("id") != cid:
            raise PostError(f"post {pid} is not a confirmation bot {self.role} asked for — only your own confirmation "
                            "can be closed", 3)
        out = (rec or {}).get("outcome") or {}
        closed = confirm.card_closed(card, edge)
        if closed:
            if rec and not out.get("closed"):
                confirm.settle(self.role, cid, {"closed": closed.get("outcome"), "why": closed.get("why") or "",
                                                "at": time.time()}, force=True)
            raise PostError(f"confirmation {cid} is closed already: {confirm.closed_text(closed)}", 2)
        if out.get("closed"):
            raise PostError(f"confirmation {cid} is closed already: {confirm.outcome_text(out)}", 2)
        answer = out.get("answer")
        if not out and rec:                  # a press the record does not know yet is read before anything is decided
            got = confirm.look(self.api, rec)
            if got and got[0] in ("yes", "no"):
                confirm.settle(self.role, cid, confirm.press_outcome(got[1], got[0]))
                out = confirm.pending_record(self.role, cid).get("outcome") or {}
                answer = out.get("answer")
        if not rec:                          # a card without the session's record: what it shows decides
            shown = (card.get("props") or {}).get(P("confirm"))
            if isinstance(shown, dict):
                answer, out = shown.get("answer"), {"answer": shown.get("answer"), "by": shown.get("by")}
        if answer == "no":
            raise PostError(f"confirmation {cid}: {confirm.outcome_text(out)} — nothing to cancel", 2)
        why = self.check(textcheck.Draft(why, plain=True)).message
        mark = confirm.peek(self.role, cid)
        withdraw = answer == "yes" or mark is not None
        ran: List[str] = []
        if withdraw:                         # with no mark yet: a tombstone, so a mark written later does not pass
            state, ran = confirm.withdraw(self.role, cid, why)
            if state == "spent":
                raise PostError(f"confirmation {cid}: the action already ran ({', '.join(ran) or 'used'}) — nothing "
                                "to withdraw", 2)
        try:
            cardreq.change(self.api, self.conn, card, {"kind": "close", "outcome": "cancelled", "why": why},
                           props=self._props())
        except cardreq.EdgeDown as e:
            if withdraw:
                raise PostError(f"confirmation {cid} is withdrawn here — AIMOST_CONFIRM={cid} no longer passes; the card "
                                f"was not changed: {e}", 3)
            raise PostError(str(e), 3)
        try:
            closed = confirm.card_closed(self.api("GET", f"/posts/{pid}"), edge) or {}
        except Exception:
            if withdraw:
                raise PostError(f"confirmation {cid} is withdrawn here — AIMOST_CONFIRM={cid} no longer passes; the "
                                "edge was asked to close the card, but the card could not be read back; the withdrawal "
                                "holds", 3)
            closed = {}
        if withdraw and closed.get("outcome") != "withdrawn":
            # an edge older than the withdrawal answers and leaves a pressed card as it was
            raise PostError(f"confirmation {cid} is withdrawn here — AIMOST_CONFIRM={cid} no longer passes; the card was "
                            "not changed: the edge left the pressed card as it was (an edge older than the withdrawal)", 3)
        outcome = closed.get("outcome") or ("withdrawn" if withdraw else "cancelled")
        if outcome == "withdrawn" and not withdraw:
            confirm.withdraw(self.role, cid, why)            # pressed ✅ just before the close: the edge withdrew it
        if rec:
            confirm.settle(self.role, cid, {"closed": outcome, "why": why, "at": time.time()}, force=True)
        if outcome == "withdrawn":
            return [f"confirmation {cid} withdrawn ({self.conn['NAME']}, post {pid}): {why} — AIMOST_CONFIRM={cid} no "
                    "longer passes"] + ([f"already ran, not withdrawn: {', '.join(ran)}"] if ran else [])
        return [f"confirmation {cid} cancelled ({self.conn['NAME']}, post {pid}): {why}"]

    def edit(self, post_id: str, text: str, plain: bool = False) -> List[str]:
        """Replace the text of the role's own post; buttons and files stay."""
        if not text.strip():
            raise PostError('--edit <post_id> "<new text>" — text only')
        old = self.api("GET", f"/posts/{post_id}")
        if not self._own(old):
            raise PostError(f"post {post_id} was not written by bot {self.role}" +
                            (f" (relay {self.relay} posts for many sessions — only this one's post)" if self.relay
                             else "") + " — only your own post can be edited", 3)
        d = self.check(textcheck.Draft(text, plain=plain, channel_id=old.get("channel_id", ""), layout=True))
        self.api("PUT", f"/posts/{post_id}/patch", {"message": self.sign(d.message)})
        if self.keep_dialogs:
            dialogs.update_text(self.role, self.conn["NAME"], post_id, d.message)
        return [f"edited ({self.conn['NAME']}, post {post_id})"]

    def conclude(self, dm_root: str, text: str) -> List[str]:
        """Outcome of a question's discussion in a DM: one line into the original thread, a mark into the DM thread."""
        d = askstore.discussions(self.conn["NAME"]).get(dm_root)
        if not d or d.get("asker") != self.role:
            raise PostError(f"thread {dm_root} is not a discussion of a question of session {self.role} (it is opened by "
                            f"the {questions.DISCUSS!r} button)", 3)
        text = self.check(textcheck.Draft(" ".join(text.split()), channel_id=d["channel"])).message
        src = self.api("POST", "/posts", {"channel_id": d["channel"], "root_id": d["thread"], "props": self._props(),
                                          "message": f"💬 Outcome of the discussion with @{d['user']}: {text}"})
        self.api("POST", "/posts", {"channel_id": d["dm_channel"], "root_id": dm_root, "props": self._props(),
                                    "message": f"✅ outcome sent to the original thread — [post]({permalink(self.conn, src['id'])})"})
        self.record(dict(src, root_id=src.get("root_id") or d["thread"]), src.get("message") or text)
        return [f"discussion outcome posted ({self.conn['NAME']}, post {src['id']})"]


def open_asks(role: str) -> List[str]:
    """The role's open questions, checked against the server: answered, cancelled or deleted ones leave the list for
    good (recorded in the registry)."""
    conns = connections.connections()
    out = []
    for q, r in askstore.asks(role).items():
        if r.get("state", "open") != "open":
            continue
        c = conns.get(r.get("via") or "") if r.get("post") else None   # a question without a card: nothing to check
        tok = (connections.bot(c, role) or connections.relay(c, role)) if c else None
        note = ""
        if c and tok:
            try:
                live = mattermost.api(c, "GET", f"/posts/{r['post']}", token=tok)
                st = "gone" if live.get("delete_at") else askstore.ask_state(live)
            except urllib.error.HTTPError as x:
                st = "gone" if x.code in (403, 404) else "open"
                note = "" if st == "gone" else " (not checked)"
            except Exception:
                st, note = "open", " (not checked)"
            if st != "open":
                askstore.ask_record(role, {"q": q, "state": st})
                continue
        when = time.strftime("%d.%m %H:%M", time.localtime((r.get("at") or 0) / 1000))
        due = f" · deadline {r['ttl']:g} h" if r.get("ttl") else ""
        out.append(f"{q}  {when}  {r.get('via')}  thread {r.get('thread')}  {r.get('title', '')}{due}{note}")
    out.append(f"open questions: {len(out)}" +
               (' — cancel what is stale: aimost post --cancel <ask-id> "<why>"' if out else ""))
    return out


def asked_spec(spec: dict) -> dict:
    """The question as the registry keeps it (``spec``): per part its title, text, options, meanings, the recommended
    option and ``multi`` — what a panel needs to draw it without the card."""
    keep = ("title", "text", "options", "explain", "rec", "multi")
    return {"context": spec.get("context") or "",
            "parts": [{k: p[k] for k in keep if p.get(k) not in (None, "", [])} for p in spec.get("parts") or []]}


def _takes_conn(fn) -> bool:
    """Whether a sink's ``buttons`` takes the connection (``conn=``, as ``answer`` and ``rows`` get it): sinks written
    for ``buttons(spec, part)`` keep working."""
    try:
        ps = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return any(x.name == "conn" or x.kind is x.VAR_KEYWORD for x in ps)
