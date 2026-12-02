"""The admin relay over a REAL Mattermost (admin spec): the whole `/new-bot` chain with no mocks — the CLI asks,
the edge dry-runs and posts, the ✅ is pressed on the edge exactly as the chat server presses it, the edge creates the
bot (two-step) and holds the token, the CLI claims it once and self-configures; a decline creates nothing; a hold
that nobody claims expires and the token is revoked. The `/bot add` chain runs with no bridge process at all: the
edge is up, every answer to the person is posted by code."""

from __future__ import annotations

import os
import re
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


@requires_mattermost
@unittest.skipUnless(IT.get("AIMOST_IT_EDGE_BOT_ID"), "no edge on the stand — re-run tests/integration/edge-up.sh")
class BotAddChat(IsolatedTest):
    """`/bot add` over a REAL Mattermost (commands spec): the `colleague` account has no bridge, no connection file
    and no bot — a chat login is all it has. Nothing here starts a bridge: recording, confirmation, creation, the
    owner DM and `/bot-token` all complete on code."""

    def api(self, token, method, path, body=None):
        return mattermost.api({"URL": IT["AIMOST_IT_URL"]}, method, path, body, token=token)

    def cmd(self, token, command):
        return self.api(token, "POST", "/commands/execute",
                        {"channel_id": IT["AIMOST_IT_CHANNEL_AGENTS"], "command": command}) or {}

    def log_posts(self):
        posts = self.api(IT["AIMOST_IT_TOKEN_OWNER"], "GET",
                         f"/channels/{IT['AIMOST_IT_ADMIN_CHANNEL']}/posts?per_page=100")["posts"]
        return list(posts.values())

    def confirm_post(self, bot, timeout=25):
        deadline = time.time() + timeout
        while time.time() < deadline:
            for p in self.log_posts():
                if executor.CONFIRM in (p.get("props") or {}) and f"@{bot}" in (p.get("message") or ""):
                    return p
            time.sleep(0.3)
        raise AssertionError("no confirmation post for " + bot)

    def test_colleague_orders_and_the_path_finishes_on_code(self):
        col = IT["AIMOST_IT_TOKEN_COLLEAGUE"]
        role = "chat" + secrets.token_hex(3)
        bot = "colleague-" + role
        out = self.cmd(col, f'/bot add {role} "real e2e order"').get("text") or ""
        self.assertIn(f"Ordered `@{bot}`", out, "the recording answer is the command response — ephemeral")
        card = self.confirm_post(bot)
        asks = [p for p in self.log_posts() if (p.get("props") or {}).get(executor.REQ)
                and p["id"] == card["props"][executor.CONFIRM]["post"]]
        self.assertEqual(len(asks), 1)
        self.assertIn("(asks `colleague`", asks[0]["message"], "the name came from the callback")
        self.assertEqual(asks[0]["user_id"], IT["AIMOST_IT_EDGE_BOT_ID"], "posted by the edge's own bot")
        self.api(IT["AIMOST_IT_TOKEN_OWNER"], "POST", f"/posts/{card['id']}/actions/adminyes", {})
        deadline = time.time() + 60
        while time.time() < deadline:
            fresh = self.api(IT["AIMOST_IT_TOKEN_OWNER"], "GET", f"/posts/{card['id']}")
            if "✅ done" in (fresh.get("message") or ""):
                break
            time.sleep(0.3)
        self.assertIn("✅ done", fresh["message"])
        self.assertNotIn("/admin claim", fresh["message"], "no hold: a chat person has no bot to claim with")

        uid = self.api(IT["AIMOST_IT_TOKEN_OWNER"], "GET", f"/users/username/{bot}")["id"]
        self.assertEqual(self.api(IT["AIMOST_IT_TOKEN_OWNER"], "GET", f"/bots/{uid}")["owner_id"],
                         IT["AIMOST_IT_USER_ID_COLLEAGUE"], "the server made the colleague the owner")

        dm = self.api(col, "POST", "/channels/direct",
                      [IT["AIMOST_IT_USER_ID_COLLEAGUE"], IT["AIMOST_IT_EDGE_BOT_ID"]])["id"]
        want = f"/bot-token {bot}"          # by name: an earlier order may have DM'd the same pair before
        msg = ""
        deadline = time.time() + 20
        while time.time() < deadline and want not in msg:
            posts = self.api(col, "GET", f"/channels/{dm}/posts?per_page=20")["posts"]
            msg = next((p["message"] for p in posts.values()
                        if p["user_id"] == IT["AIMOST_IT_EDGE_BOT_ID"] and want in p["message"]), "")
            time.sleep(0.3)
        self.assertIn(want, msg, "the owner DM arrived from the edge's code")
        for frag in (f"/bot-token {bot}", "you are its owner", "joined no channel"):
            self.assertIn(frag, msg)

        tok_text = self.cmd(col, f"/bot-token {bot}").get("text") or ""
        m = re.search(r"```\n([^`\n]+)\n```", tok_text)
        self.assertTrue(m, "the person gets a real token from the command")
        tok = m.group(1).strip()
        self.assertEqual(self.api(tok, "GET", "/users/me")["username"], bot, "the token answers as the bot")

        # leave the stand as it was: the token revoked, the bot retired (the bot's tokens are listed by an admin only)
        adm = IT["AIMOST_IT_TOKEN_OWNER"]
        for t in self.api(adm, "GET", f"/users/{uid}/tokens"):
            if t.get("is_active"):
                self.api(adm, "POST", "/users/tokens/revoke", {"token_id": t["id"]})
        self.api(adm, "POST", f"/bots/{uid}/disable")


@unittest.skipUnless(IT.get("AIMOST_IT_EDGE_BOT_ID"), "no edge on the stand — re-run tests/integration/edge-up.sh")
class PrefixRaceChat(BotAddChat):
    """Two people and one prefix over a REAL Mattermost (commands spec): the held prefix refuses a foreign claim
    before any card, names future bots of its holder, and frees for the other when the carrying bot is retired."""

    def claim_cards(self, tok, person):
        return [p for p in self.log_posts() if (p.get("props") or {}).get(executor.REQ)
                and (p["props"][executor.REQ] or {}).get("action") == "bot-prefix-claim"
                and (p["props"][executor.REQ] or {}).get("target", {}).get("token") == tok
                and (p["props"][executor.REQ] or {}).get("origin") == person]

    def order_cards(self, bot):
        return [p for p in self.log_posts() if (p.get("props") or {}).get(executor.REQ)
                and (p["props"][executor.REQ] or {}).get("action") == "bot-create"
                and (p["props"][executor.REQ] or {}).get("target", {}).get("username") == bot]

    def confirm_for(self, req):
        deadline = time.time() + 25
        while time.time() < deadline:
            for p in self.log_posts():
                c = (p.get("props") or {}).get(executor.CONFIRM) or {}
                if c.get("post") == req["id"]:
                    return p
            time.sleep(0.3)
        raise AssertionError("no confirmation post for claim " + req["id"])

    def press_and_wait(self, card):
        self.api(IT["AIMOST_IT_TOKEN_OWNER"], "POST", f"/posts/{card['id']}/actions/adminyes", {})
        deadline = time.time() + 60
        fresh = card
        while time.time() < deadline:
            fresh = self.api(IT["AIMOST_IT_TOKEN_OWNER"], "GET", f"/posts/{card['id']}")
            if "✅ done" in (fresh.get("message") or ""):
                return
            time.sleep(0.3)
        self.fail("claim not done: " + fresh["message"])

    def test_one_prefix_two_people_and_a_free(self):
        col, out = IT["AIMOST_IT_TOKEN_COLLEAGUE"], IT["AIMOST_IT_TOKEN_OUTSIDER"]
        tok, role, role2 = "rp" + secrets.token_hex(3), "rev" + secrets.token_hex(2), "doc" + secrets.token_hex(2)
        bot, bot2, carried = f"{tok}-{role}", f"{tok}-{role2}", []
        try:
            # outsider claims first and gets a bot under the prefix
            text = self.cmd(out, f"/bot prefix {tok}").get("text") or ""
            self.assertIn(f"Claim of `{tok}` recorded", text)
            cards = self.claim_cards(tok, "outsider")
            self.assertEqual(len(cards), 1, "the claim card names the person the server saw")
            self.press_and_wait(self.confirm_for(cards[0]))
            text = self.cmd(out, f'/bot add {role} "prefix race"').get("text") or ""
            self.assertIn(f"Ordered `@{bot}`", text, "the claimed prefix names the future bot")
            self.press_and_wait(self.confirm_for(self.order_cards(bot)[0]))
            uid = self.api(IT["AIMOST_IT_TOKEN_OWNER"], "GET", f"/users/username/{bot}")["id"]
            carried.append(uid)                       # whatever happens next, the stand must not keep it

            # colleague now claims the same prefix — held by outsider's live bot, refused before any card
            text = self.cmd(col, f"/bot prefix {tok}").get("text") or ""
            self.assertIn(f"`{tok}` is held by @outsider", text)
            self.assertEqual(self.claim_cards(tok, "colleague"), [], "a foreign claim made no card")

            # retire the carrying bot — the prefix is free, and colleague takes it and orders under it
            self.api(IT["AIMOST_IT_TOKEN_OWNER"], "POST", f"/bots/{uid}/disable")
            self.assertIn(f"Claim of `{tok}` recorded", self.cmd(col, f"/bot prefix {tok}").get("text") or "")
            self.press_and_wait(self.confirm_for(self.claim_cards(tok, "colleague")[-1]))
            text = self.cmd(col, f'/bot add {role2} "prefix race two"').get("text") or ""
            self.assertIn(f"Ordered `@{tok}-{role2}`", text)
            self.press_and_wait(self.confirm_for(self.order_cards(f"{tok}-{role2}")[0]))
            uid2 = self.api(IT["AIMOST_IT_TOKEN_OWNER"], "GET", f"/users/username/{tok}-{role2}")["id"]
            carried.append(uid2)
            self.assertEqual(self.api(IT["AIMOST_IT_TOKEN_OWNER"], "GET", f"/bots/{uid2}")["owner_id"],
                             IT["AIMOST_IT_USER_ID_COLLEAGUE"], "the second person owns the bot of the free prefix")
        finally:
            for uid in carried:                        # ids, not names: a leftover colleague bot poisons later suites
                try:
                    self.api(IT["AIMOST_IT_TOKEN_OWNER"], "POST", f"/bots/{uid}/disable")
                except Exception:
                    pass
            # hand the claim over too: naming follows the LAST confirmed claim even after its bots are gone, and only
            # a later claim by another person displaces it (the rebranding rule) — leave it held by colleague and the
            # next suite's orders get named by this token, not by the login
            try:
                known = {r["id"] for r in self.claim_cards(tok, "outsider")}
                if "recorded" in (self.cmd(out, f"/bot prefix {tok}").get("text") or ""):
                    fresh = [r for r in self.claim_cards(tok, "outsider") if r["id"] not in known]
                    self.press_and_wait(self.confirm_for(fresh[0]))
            except Exception:
                pass
