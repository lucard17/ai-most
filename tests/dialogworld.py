"""A chat world for the dialog database (spec: dialogs): the in-memory chat of ``attested.ChatWorld`` with the role
``deployer``, the owner ``ann``, a person ``bob``, an open channel ``team`` and a group message ``grp``; ``aimost post``
and ``aimost dialog`` run in this process."""

from __future__ import annotations

import contextlib
import io
import json
import os
import sqlite3

from attested import ChatWorld

from aimost import cli_dialog, cli_post, dialogs, paths

HARNESS_ENV = ("CLAUDECODE", "CODEX_SANDBOX", "CODEX_SANDBOX_NETWORK_DISABLED", "CODEX_THREAD_ID")


class DialogWorld(ChatWorld):
    """Mixin for an ``IsolatedTest``."""

    def dialog_world(self, env: str = "EDGE_ACCOUNT=edge\n") -> None:
        saved = {k: os.environ.pop(k) for k in list(os.environ) if k in HARNESS_ENV or k.startswith("__MAVIS_MCODE_TOOLS_")}
        self.addCleanup(os.environ.update, saved)
        self.chat_world("deployer", env=env)
        self.bob = self.chat.user("bob")
        self.team_ch = self.chat.channel(self.team, "team", "O", {self.ann, self.bob, self.bot})
        self.grp = self.chat.channel(self.team, "grp", "G", {self.ann, self.bob, self.bot})
        os.environ["AIMOST_ROLE"] = "deployer"

    # ── commands ──────────────────────────────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _run(main, args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = main(list(args))
        return code, out.getvalue(), err.getvalue()

    def run_post(self, *args):
        return self._run(cli_post.main, args)

    def posted(self, *args) -> str:
        """``aimost post`` that must pass → the id of its first post."""
        rc, out, err = self.run_post(*args)
        self.assertEqual(rc, 0, out + err)
        return out.split("post ", 1)[1].split(",")[0].split(")")[0]

    def refused_post(self, *args) -> str:
        before = len(self.chat.posts)
        rc, out, err = self.run_post(*args)
        self.assertEqual(rc, 2, out + err)
        self.assertEqual(len(self.chat.posts), before, "nothing is posted")
        return err

    def run_dialog(self, *args):
        return self._run(cli_dialog.main, args)

    def dialog_json(self, *args) -> list:
        rc, out, err = self.run_dialog(*args, "--json")
        self.assertEqual(rc, 0, out + err)
        return [json.loads(x) for x in out.splitlines() if x.strip()]

    # ── the world ─────────────────────────────────────────────────────────────────────────────────────────────────
    def person_thread(self, text: str = "can you check the deploy?", who: str = "") -> str:
        """A person's root post in channel ``team`` → its id."""
        return self.chat.post(self.team_ch, who or self.bob, text)

    def chat_event(self, thread: str, post: str = "", text: str = "can you check the deploy?", kind: str = "message",
                   sender: str = "bob", role: str = "person", channel: str = "team") -> None:
        """What the bridge's own chat path puts for the role (marked ``src: chat``)."""
        from aimost import waiting
        kw = dict(sender=sender, kind=kind, via="t", role=role, channel=channel, thread=thread)
        if post:
            kw["post"] = post
        err = io.StringIO()
        with contextlib.redirect_stderr(err):          # a broken database names itself here; tests read it
            waiting.put_event("deployer", text, **kw)
        self.event_err = getattr(self, "event_err", "") + err.getvalue()

    def turn(self, root: str, **kw) -> None:
        d = paths.state_dir() / "activity"
        d.mkdir(parents=True, exist_ok=True)
        (d / "deployer.json").write_text(json.dumps({"via": "t", "root": root, **kw}))

    def break_database(self) -> None:
        """A database that cannot be opened: a directory where the file goes."""
        paths.state_dir().mkdir(parents=True, exist_ok=True)
        dialogs.path().mkdir()

    def db(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(dialogs.path()))
        c.row_factory = sqlite3.Row
        self.addCleanup(c.close)
        return c

    def rows(self, sql: str, *args) -> list:
        if not dialogs.path().is_file():
            return []
        return [dict(r) for r in self.db().execute(sql, args)]

    def part(self, thread: str, role: str = "deployer") -> dict:
        got = self.rows("SELECT rd.* FROM role_dialogs rd JOIN dialogs d ON d.id = rd.dialog_id "
                        "WHERE d.thread = ? AND rd.role = ?", thread, role)
        return got[0] if got else {}

    def msgs(self, thread: str = "", role: str = "deployer") -> list:
        return self.rows("SELECT m.* FROM messages m JOIN dialogs d ON d.id = m.dialog_id WHERE m.role = ?"
                         + (" AND d.thread = ?" if thread else "") + " ORDER BY m.id", role, *([thread] if thread else []))
