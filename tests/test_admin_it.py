"""The admin relay over a REAL Mattermost (admin spec): the whole `/new-bot` chain with no mocks — the CLI asks,
the edge dry-runs and posts, the ✅ is pressed on the edge exactly as the chat server presses it, the edge creates the
bot (two-step) and holds the token, the CLI claims it once and self-configures; a decline creates nothing; a hold
that nobody claims expires and the token is revoked."""

from __future__ import annotations

import os
import secrets
import threading
import time
import unittest

from helpers import IsolatedTest
from itenv import IT, requires_mattermost

from aimost import cli_bot, connections, mattermost
from aimost_admin import executor, request


@requires_mattermost
@unittest.skipUnless(IT.get("AIMOST_IT_ADMIN_BOT_TOKEN"), "old it.env — re-run tests/integration/up.sh")
class AdminChain(IsolatedTest):
    def setUp(self):
        super().setUp()
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True)
        (cfg / "connections" / "itworld.env").write_text(
            f"URL={IT['AIMOST_IT_URL']}\nTEAM={IT['AIMOST_IT_TEAM']}\nOWNER=owner\n"
            f"ADMIN_BOT=itadmin\nADMIN_CHANNEL=admin-log\n")
        bots = cfg / "bots" / "itworld"
        bots.mkdir(parents=True)
        (bots / "itadmin").write_text(IT["AIMOST_IT_ADMIN_BOT_TOKEN"])
        for k, v in (("AIMOST_CONFIG_DIR", str(cfg)), ("AIMOST_NO_RESTART", "1")):
            os.environ[k] = v
            self.addCleanup(os.environ.pop, k, None)
        self.conn = connections.connections()["itworld"]

    # the channel as an operator sees it
    def log_posts(self):
        # a real Mattermost returns posts as a map id→post (the fake chat returns a list)
        posts = mattermost.api(self.conn, "GET", f"/channels/{IT['AIMOST_IT_ADMIN_CHANNEL']}/posts?per_page=100",
                               token=IT["AIMOST_IT_TOKEN_OWNER"])["posts"]
        return list(posts.values()) if isinstance(posts, dict) else list(posts)

    def confirm_post(self, bot_username, timeout=20):
        deadline = time.time() + timeout
        while time.time() < deadline:
            for p in self.log_posts():
                msg = p.get("message") or ""
                if executor.CONFIRM in (p.get("props") or {}) and f"@{bot_username}" in msg:
                    return p
            time.sleep(0.3)
        raise AssertionError("no confirmation post on the edge")

    def press(self, post, answer="yes"):
        """As a person does it in the UI: Mattermost itself delivers the press to the edge with the integration
        context it stored (the API hides that context from clients, only the action id comes back)."""
        aid = "adminyes" if answer == "yes" else "adminno"
        mattermost.api(self.conn, "POST", f"/posts/{post['id']}/actions/{aid}", {},
                       token=IT["AIMOST_IT_TOKEN_OWNER"])

    def test_wait_end_to_end(self):
        role = "probe" + secrets.token_hex(3)
        bot = f"owner-{role}"
        out = {}

        def run():
            import io
            import contextlib
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                out["rc"] = cli_bot.main(["add", role, "--desc", "chain test", "--wait", "--timeout", "60",
                                          "--via", "itworld"])
            out["print"] = buf.getvalue()
        t = threading.Thread(target=run)
        t.start()
        confirm = self.confirm_post(bot)
        names = [a["name"] for att in confirm["props"]["attachments"] for a in att.get("actions") or []]
        self.assertEqual(names, ["✅ do it", "❌ no"])
        self.press(confirm)
        t.join(90)
        self.assertEqual(out.get("rc"), 0, out.get("print", "the CLI did not finish"))

        # the bot is real, owned by the asker, and its token answers
        tokf = self.tmp / "config" / "bots" / "itworld" / role
        tok = tokf.read_text().strip()
        self.assertEqual(oct(tokf.stat().st_mode)[-3:], "600")
        me = mattermost.api(self.conn, "GET", "/users/me", token=tok)
        self.assertEqual(me["username"], bot)
        self.assertIn(role, (self.tmp / "config" / "connections" / "itworld.env").read_text(), "SESSIONS admits it")

        # the edge said so on the post, the value is in no post, and the claim was single-use
        fresh = mattermost.api(self.conn, "GET", f"/posts/{confirm['id']}", token=IT["AIMOST_IT_TOKEN_OWNER"])
        self.assertIn("✅ done", fresh["message"])
        self.assertIn("/admin claim", fresh["message"], "the held token is announced to the thread, without its value")
        self.assertNotIn(tok, "\n".join((p.get("message") or "") for p in self.log_posts()), "no post carries it")
        pid = next(p["id"] for p in self.log_posts()
                   if "**bot-create**" in (p.get("message") or "") and f"role bot {bot}" in (p.get("message") or ""))
        again = request.claim(self.conn, pid)
        self.assertIn("nothing is held", again, "once")
        mattermost.api(self.conn, "POST", f"/bots/{me['id']}/disable", token=IT["AIMOST_IT_TOKEN_OWNER"])

    def test_decline_creates_nothing(self):
        role = "gone" + secrets.token_hex(3)
        bot = f"owner-{role}"
        out = {}
        t = threading.Thread(target=lambda: out.update(
            rc=cli_bot.main(["add", role, "--desc", "declined", "--wait", "--timeout", "30", "--via", "itworld"])))
        t.start()
        self.press(self.confirm_post(bot), answer="no")
        t.join(60)
        self.assertEqual(out.get("rc"), 1, "a decline exits 1")
        with self.assertRaises(mattermost.HTTPError) as e:
            mattermost.api(self.conn, "GET", f"/users/username/{bot}", token=IT["AIMOST_IT_TOKEN_OWNER"])
        self.assertEqual(e.exception.code, 404, "the bot was never made")
        self.assertFalse((self.tmp / "config" / "bots" / "itworld" / role).exists())

    def test_unclaimed_hold_expires(self):
        role = "late" + secrets.token_hex(3)
        bot = f"owner-{role}"
        req = request.bot_request(self.conn, bot, "owner", "nobody waits", (), False)
        out, ids = request.send(self.conn, req, ids=True)
        self.press(self.confirm_post(bot))
        bot_id = mattermost.api(self.conn, "GET", f"/users/username/{bot}",
                                token=IT["AIMOST_IT_TOKEN_OWNER"])["id"]
        time.sleep(12)                       # the stand sets EDGE_ADMIN_HOLD_S=10
        late = request.claim(self.conn, ids["request"])
        self.assertIn("expired", late)
        live = [t for t in mattermost.api(self.conn, "GET", f"/users/{bot_id}/tokens", token=IT["AIMOST_IT_TOKEN_OWNER"])
                if t.get("is_active")]
        self.assertEqual(live, [], "the expired hold revoked the token")
        mattermost.api(self.conn, "POST", f"/bots/{bot_id}/disable", token=IT["AIMOST_IT_TOKEN_OWNER"])
