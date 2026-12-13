"""The admin relay over a REAL Mattermost (admin spec): the whole `/new-bot` chain with no mocks — the CLI asks as the
session's own bot (`deployer`, owned by `owner`) through `/agent admin` in its direct message with the edge account, the
edge dry-runs and posts the request card into the log channel and a status line into the bot's direct message with its
owner, the ✅ is pressed on the edge exactly as the chat server presses it, the edge creates the bot (two-step) and holds
the token, the CLI reads the status line, claims the token once and self-configures; a decline creates nothing; a hold
that nobody claims expires and the token is revoked. No admin bot exists on the stand. The `/bot add` chain runs with no bridge process at all: the
edge is up, every answer to the person is posted by code."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import secrets
import threading
import time
import unittest
import urllib.error
import urllib.parse
import urllib.request

from helpers import IsolatedTest
from itenv import IT, requires_mattermost

from aimost import agents, cli_bot, connections, edge as edgemod, mattermost
from aimost_admin import executor, request


@requires_mattermost
@unittest.skipUnless(IT.get("AIMOST_IT_EDGE_BOT_ID"), "no edge on the stand — re-run tests/integration/edge-up.sh")
class Chain(IsolatedTest):
    """The connection, the asking role's bot (`deployer`), the log channel and the press as a person makes them — the
    base of the chain tests."""

    def setUp(self):
        super().setUp()
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True)
        (cfg / "connections" / "itworld.env").write_text(
            f"URL={IT['AIMOST_IT_URL']}\nTEAM={IT['AIMOST_IT_TEAM']}\nOWNER=owner\nSESSIONS=deployer\n"
            f"EDGE_ACCOUNT={IT.get('AIMOST_IT_EDGE_LOGIN', 'edge')}\n")
        bots = cfg / "bots" / "itworld"
        bots.mkdir(parents=True)
        (bots / "deployer").write_text(IT["AIMOST_IT_BOT_DEPLOYER"])
        for k, v in (("AIMOST_CONFIG_DIR", str(cfg)), ("AIMOST_NO_RESTART", "1"), ("AIMOST_ROLE", "deployer")):
            os.environ[k] = v
            self.addCleanup(os.environ.pop, k, None)
        self.conn = connections.connections()["itworld"]

    def agent_admin(self, words):
        """``/agent admin <words>`` as the asking bot, in its direct message with the edge account."""
        me = IT["AIMOST_IT_BOT_ID_DEPLOYER"]
        dm = mattermost.api(self.conn, "POST", "/channels/direct", [me, IT["AIMOST_IT_EDGE_BOT_ID"]],
                            token=IT["AIMOST_IT_BOT_DEPLOYER"])["id"]
        return mattermost.api(self.conn, "POST", "/commands/execute", {
            "channel_id": dm, "team_id": IT["AIMOST_IT_TEAM_ID"], "command": f"/agent admin {words}"},
            token=IT["AIMOST_IT_BOT_DEPLOYER"]).get("text") or ""

    def status_lines(self):
        """The edge's status lines in the asking bot's direct message with its owner, newest first."""
        dm = mattermost.api(self.conn, "POST", "/channels/direct",
                            [IT["AIMOST_IT_BOT_ID_DEPLOYER"], IT["AIMOST_IT_USER_ID_OWNER"]],
                            token=IT["AIMOST_IT_BOT_DEPLOYER"])["id"]
        posts = mattermost.api(self.conn, "GET", f"/channels/{dm}/posts?per_page=50",
                               token=IT["AIMOST_IT_BOT_DEPLOYER"])["posts"]
        rows = [p for p in posts.values() if executor.STATUS in (p.get("props") or {})]
        return sorted(rows, key=lambda p: -p["create_at"])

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


class AdminChain(Chain):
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
        self.assertIn(f"/agent admin claim {confirm['id']}", fresh["message"],
                      "the held token is announced to the thread, without its value")
        self.assertNotIn(tok, "\n".join((p.get("message") or "") for p in self.log_posts()), "no post carries it")
        line = next(p for p in self.status_lines() if p["props"][executor.STATUS]["card"] == confirm["id"])
        self.assertEqual((line["user_id"], line["props"][executor.STATUS]["result"]), (IT["AIMOST_IT_EDGE_BOT_ID"], "done"),
                         "the edge's status line in the bot's direct message with its owner says done")
        self.assertIn("Asks: `owner` · bot @deployer", confirm["message"], "the origin is the bot owner of the asking bot")
        again = request.claim(self.conn, confirm["id"])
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
        late = request.claim(self.conn, ids["card"])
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
        self.assertNotIn("admin claim", fresh["message"], "no hold: a chat person has no bot to claim with")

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


class RenameChain(Chain):
    """A rename ordered through the edge of the stand, pressed as the person in the UI, read back from the server: the
    bots are the owner's (`owner`, a system admin, makes them over REST), each with a token of its own, a channel
    membership and a preference; the stand's edge runs this checkout's src."""

    def setUp(self):
        super().setUp()
        self.sfx = secrets.token_hex(3)
        self.team, self.ch = IT["AIMOST_IT_TEAM_ID"], IT["AIMOST_IT_CHANNEL_AGENTS"]
        self.made, self.toks = [], []
        self.addCleanup(self.retire)

    def as_owner(self, method, path, body=None):
        return mattermost.api(self.conn, method, path, body, token=IT["AIMOST_IT_TOKEN_OWNER"])

    def bot(self, login, disabled=False):
        """A bot of the owner with a live token, joined to the channel, a preference written with its own token."""
        b = self.as_owner("POST", "/bots", {"username": login, "display_name": login, "description": "it " + login})
        uid = b["user_id"]
        self.made.append(uid)
        self.as_owner("POST", f"/teams/{self.team}/members", {"team_id": self.team, "user_id": uid})
        self.as_owner("POST", f"/channels/{self.ch}/members", {"user_id": uid})
        tok = self.as_owner("POST", f"/users/{uid}/tokens", {"description": "it"})["token"]
        mattermost.api(self.conn, "PUT", f"/users/{uid}/preferences", [{"user_id": uid, "category": "aimost", "name": "hb",
                                                                         "value": "alive"}], token=tok)
        if disabled:
            self.as_owner("POST", f"/bots/{uid}/disable")
        return {"id": uid, "tok": tok, "old": login}

    def retire(self):
        for uid in self.made:
            try:
                self.as_owner("POST", f"/bots/{uid}/disable")
            except mattermost.HTTPError:
                pass

    def answers(self, b):
        """What the bot's own token says it is now."""
        return mattermost.api(self.conn, "GET", "/users/me", token=b["tok"])

    def pressed(self, who, timeout=25):
        card = self.confirm_post(who)
        self.press(card)
        deadline = time.time() + timeout
        while time.time() < deadline:
            msg = self.as_owner("GET", f"/posts/{card['id']}")["message"]
            if "✅ done" in msg or "❌" in msg:
                return msg
            time.sleep(0.3)
        raise AssertionError("the card never reported")

    def cards_now(self):
        return {p["id"] for p in self.log_posts() if executor.CONFIRM in (p.get("props") or {})}

    def press_new(self, seen, timeout=25):
        """Press the confirmation post that appeared after ``seen`` and wait for its result line."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            fresh = [p for p in self.log_posts() if executor.CONFIRM in (p.get("props") or {}) and p["id"] not in seen]
            if fresh:
                break
            time.sleep(0.3)
        else:
            raise AssertionError("no new confirmation post")
        self.press(fresh[0])
        while time.time() < deadline:
            msg = self.as_owner("GET", f"/posts/{fresh[0]['id']}")["message"]
            if "✅ done" in msg or "❌" in msg:
                return msg
            time.sleep(0.3)
        raise AssertionError("the card never reported")

    def whole(self, b, new):
        """The rename kept everything the bot had: the same id on the new login, the token, the membership, the
        preference, the owner, the description."""
        u = self.as_owner("GET", f"/users/{b['id']}")
        self.assertEqual(u["username"], new)
        self.assertEqual(self.as_owner("GET", f"/bots/{b['id']}?include_deleted=true")["description"], "it " + b["old"])
        self.assertEqual(self.as_owner("GET", f"/channels/{self.ch}/members/{b['id']}")["user_id"], b["id"], "membership kept")
        self.assertEqual(mattermost.api(self.conn, "GET", f"/users/{b['id']}/preferences/aimost/name/hb", token=b["tok"])["value"],
                         "alive", "the preference stays")
        with self.assertRaises(mattermost.HTTPError) as e:
            self.as_owner("GET", f"/users/username/{b['old']}")
        self.assertEqual(e.exception.code, 404, "the old login is free at once")


class BotRename(RenameChain):
    def test_rename_on_a_real_server(self):
        a = self.bot(f"owner-a{self.sfx}")
        new = f"owner-b{self.sfx}"
        self.assertEqual(self.answers(a)["username"], a["old"])
        mention = self.as_owner("POST", "/posts", {"channel_id": self.ch, "message": f"hello @{a['old']} please"})
        out = {}

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out["rc"] = cli_bot.main(["rename", f"a{self.sfx}", f"b{self.sfx}", "--apply", "--via", "itworld"])
        out["print"] = buf.getvalue()
        self.assertEqual(out["rc"], 0, out["print"])
        msg = self.pressed(a["old"])
        self.assertIn("✅ done 1 of 1", msg)
        me = self.answers(a)
        self.assertEqual((me["id"], me["username"]), (a["id"], new), "the old token answers the new login")
        self.whole(a, new)
        self.assertEqual(self.as_owner("GET", f"/posts/{mention['id']}")["message"], f"hello @{a['old']} please",
                         "the old mention keeps its text")
        self.assertEqual(self.as_owner("GET", f"/bots/{a['id']}")["display_name"], new, "the display name followed")
        self.assertEqual(self.as_owner("GET", f"/users/username/{new}")["id"], a["id"])

        # a taken target is refused by the dry run and nothing moves; the same pair again is a refusal, not a patch
        b2 = self.bot(f"owner-c{self.sfx}")
        buf, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(err):
            rc = cli_bot.main(["rename", f"c{self.sfx}", f"b{self.sfx}", "--apply", "--via", "itworld"])
        self.assertEqual(rc, 9, buf.getvalue() + err.getvalue())
        self.assertIn("the edge did not take the request — the name @" + new + " is taken", err.getvalue())
        self.assertNotIn("--local", buf.getvalue() + err.getvalue(), "no local step is advised after a refusal")
        self.assertEqual(self.as_owner("GET", f"/users/{b2['id']}")["username"], b2["old"])
        self.assertIn(f"`/bot rename {new} {a['old']}`", msg, "the result names the reverse request")
        done = self.confirm_post(a["old"])  # the first request's card, done
        self.assertIn("no rollback: ask for the reverse action", self.agent_admin(f"rollback {done['id']}"))
        seen = self.cards_now()                            # the reverse rename goes like the first (admin spec)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_bot.main(["rename", f"b{self.sfx}", f"a{self.sfx}", "--apply", "--via", "itworld"])
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("✅ done 1 of 1", self.press_new(seen))
        self.assertEqual(self.answers(a)["username"], a["old"], "the token answers the old login again")
        self.assertEqual(self.as_owner("GET", f"/bots/{a['id']}")["display_name"], a["old"])

    def test_drop_prefix_on_a_real_server(self):
        """A bot with a live token and a channel membership drops its prefix through the edge: the same token answers the
        bare login, the membership stays (admin spec, "a drop on a real server")."""
        a = self.bot(f"owner-d{self.sfx}")
        bare = f"d{self.sfx}"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cli_bot.main(["rename", bare, "--drop-prefix", "--apply", "--via", "itworld"])
        self.assertEqual(rc, 0, buf.getvalue())
        self.assertIn("--drop-prefix --local --apply", buf.getvalue())
        self.assertIn("✅ done 1 of 1", self.pressed(a["old"]))
        me = self.answers(a)
        self.assertEqual((me["id"], me["username"]), (a["id"], bare), "the same token answers the bare login")
        self.whole(a, bare)
        self.assertEqual(self.as_owner("GET", f"/users/username/{bare}")["id"], a["id"])


    def test_a_person_moves_their_bots(self):
        """Commands spec, "a person moves their bots to their claimed prefix": `colleague` has no bridge and no session;
        `/bot rename --all colleague <claimed>` is answered by the edge, a confirmer's ✅ renames both bots in place, and
        the result arrives in the person's direct message with the edge account — all on code."""
        col, adm = IT["AIMOST_IT_TOKEN_COLLEAGUE"], IT["AIMOST_IT_TOKEN_OWNER"]
        cid, edge_id = IT["AIMOST_IT_USER_ID_COLLEAGUE"], IT["AIMOST_IT_EDGE_BOT_ID"]
        tok = "rn" + self.sfx
        api = lambda token, method, path, body=None: mattermost.api({"URL": IT["AIMOST_IT_URL"]}, method, path, body,
                                                                    token=token)
        say = lambda token, text: (api(token, "POST", "/commands/execute",
                                       {"channel_id": self.ch, "command": text}) or {}).get("text") or ""
        mine = []
        try:
            seen = self.cards_now()
            self.assertIn(f"Claim of `{tok}` recorded", say(col, f"/bot prefix {tok}"))
            self.assertIn("✅ done", self.press_new(seen))
            for role in ("review", "deploy"):
                b = self.as_owner("POST", "/bots", {"username": f"colleague-{role[0]}{self.sfx}", "display_name": "x"})
                self.made.append(b["user_id"])
                self.as_owner("POST", f"/bots/{b['user_id']}/assign/{cid}")
                t = self.as_owner("POST", f"/users/{b['user_id']}/tokens", {"description": "it"})["token"]
                mine.append({"id": b["user_id"], "tok": t, "old": b["username"], "new": f"{tok}-{role[0]}{self.sfx}"})
            seen = self.cards_now()
            out = say(col, f"/bot rename --all colleague {tok}")
            self.assertIn("Recorded — request", out, "the answer is the command's own, from the edge")
            for b in mine:
                self.assertIn(f"@{b['old']} → @{b['new']}", out)
            self.assertNotIn("is not @colleague's", out, "a claimed prefix needs no note")
            msg = self.press_new(seen)
            self.assertRegex(msg, r"✅ done (\d+) of \1")
            for b in mine:
                me = self.answers(b)
                self.assertEqual((me["id"], me["username"]), (b["id"], b["new"]), "the same account, the new login")
            dm = api(col, "POST", "/channels/direct", [cid, edge_id])["id"]
            text, deadline = "", time.time() + 20
            while time.time() < deadline and not text:
                posts = api(col, "GET", f"/channels/{dm}/posts?per_page=20")["posts"]
                text = next((p["message"] for p in posts.values() if p["user_id"] == edge_id
                             and f"@{mine[0]['new']}" in p["message"] and "Your bot rename" in p["message"]), "")
                time.sleep(0.3)
            self.assertRegex(text, r"done (\d+) of \1", "the result reached the person from the edge's code")
            self.assertIn(f"`aimost bot rename --all colleague {tok} --local --apply`", text)
            self.assertIn(f"`/bot rename --all {tok} colleague`", text)
            self.assertIn(f"`colleague-` → `{tok}-` — done", say(col, "/bot rename status"), "the state, from the journal")
        finally:
            # leave the stand as it was: the bots retired, the claim handed to another person (naming follows the last
            # confirmed claim, and the next run's `/bot add` of colleague must be named by the login)
            self.retire()
            try:
                seen = self.cards_now()
                if "recorded" in say(IT["AIMOST_IT_TOKEN_OUTSIDER"], f"/bot prefix {tok}"):
                    self.press_new(seen)
            except Exception:
                pass

class BotPrefixRename(RenameChain):
    def test_batch_on_a_real_server(self):
        old = f"zz{self.sfx}"
        rev, dep = self.bot(f"{old}-rev{self.sfx}"), self.bot(f"{old}-dep{self.sfx}")   # the targets stay taken for good: unique
        off = self.bot(f"{old}-off{self.sfx}", disabled=True)
        # another owner's bot under the same words stays where it is
        other = self.as_owner("POST", "/bots", {"username": f"{old}-x", "display_name": "x"})
        self.made.append(other["user_id"])
        self.as_owner("POST", f"/bots/{other['user_id']}/assign/{IT['AIMOST_IT_USER_ID_COLLEAGUE']}")
        out = {}
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            out["rc"] = cli_bot.main(["rename", "--all", old, "owner", "--apply", "--via", "itworld"])
        self.assertEqual(out["rc"], 0, buf.getvalue())
        msg = self.pressed(f"{old}-rev{self.sfx}")
        self.assertIn("✅ done 3 of 3", msg)
        for b, role in ((rev, "rev"), (dep, "dep")):
            new = f"owner-{role}{self.sfx}"
            self.assertEqual(self.answers(b)["username"], new, "the token answers the new login")
            self.assertEqual(self.answers(b)["id"], b["id"])
            self.whole(b, new)
        off_user = self.as_owner("GET", f"/users/{off['id']}")
        self.assertEqual(off_user["username"], f"owner-off{self.sfx}", "the disabled bot is renamed")
        self.assertGreater(off_user["delete_at"], 0, "and left disabled")
        self.assertEqual(self.as_owner("GET", f"/channels/{self.ch}/members/{off['id']}")["user_id"], off["id"])
        self.assertEqual(self.as_owner("GET", f"/users/{other['user_id']}")["username"], f"{old}-x", "a foreign bot stays")
        # the owner already had bots under `owner-` on this server: the way back is named pair by pair, not as --all
        self.assertIn(f"`/bot rename owner-rev{self.sfx} {old}-rev{self.sfx}`", msg, "the result names the reverse request")
        card = self.confirm_post(f"{old}-rev{self.sfx}")
        self.assertIn("no rollback: ask for the reverse action", self.agent_admin(f"rollback {card['id']}"))


@requires_mattermost
@unittest.skipUnless(IT.get("AIMOST_IT_EDGE_BOT_ID"), "no edge on the stand — re-run tests/integration/edge-up.sh")
class BotRenameProbe(IsolatedTest):
    """What the server does when a bot's login changes (bot-rename design Q1–Q4, Q11). A probe, not a spec test: each
    step asserts the answer the server gave when the design recorded it, and prints it, so a different server version
    shows up as a failure with the new answer next to it. Run from `tests/`: the stand's Mattermost 12.1.0."""

    def setUp(self):
        super().setUp()
        self.admin = IT["AIMOST_IT_TOKEN_OWNER"]
        self.col, self.col_id = IT["AIMOST_IT_TOKEN_COLLEAGUE"], IT["AIMOST_IT_USER_ID_COLLEAGUE"]
        self.team, self.ch = IT["AIMOST_IT_TEAM_ID"], IT["AIMOST_IT_CHANNEL_AGENTS"]
        self.sfx = secrets.token_hex(3)
        self.made_bots, self.made_tokens = [], []
        self.addCleanup(self.cleanup)
        # the edge's own account is a human system_admin; a token of it is what the executor patches with
        self.edge = self.mint(IT["AIMOST_IT_EDGE_BOT_ID"])
        self.grant_manage_bots()

    # the answer as a client sees it: (status, parsed body), a refusal included
    def call(self, token, method, path, body=None):
        try:
            return 200, mattermost.api({"URL": IT["AIMOST_IT_URL"]}, method, path, body, token=token)
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw

    def note(self, what, code, body=None):
        text = json.dumps(body, ensure_ascii=False)[:150] if body is not None else ""
        print(f"[probe] {what}: {code} {text}")

    def cleanup(self):
        for uid in self.made_bots:
            self.call(self.admin, "POST", f"/bots/{uid}/disable")
        for uid in self.made_tokens:
            _, toks = self.call(self.admin, "GET", f"/users/{uid}/tokens")
            for t in toks if isinstance(toks, list) else []:
                if t.get("is_active") and t.get("description") == "probe":
                    self.call(self.admin, "POST", "/users/tokens/revoke", {"token_id": t["id"]})

    def grant_manage_bots(self):
        """A non-admin owner of bots: the stand's `system_user` role gets `manage_bots` (and `create_bot`, which making
        a bot needs on top of it) for the run, restored after."""
        _, role = self.call(self.admin, "GET", "/roles/name/system_user")
        had = list(role["permissions"])
        want = had + [p for p in ("manage_bots", "create_bot") if p not in had]
        if want != had:
            self.addCleanup(self.call, self.admin, "PUT", f"/roles/{role['id']}/patch", {"permissions": had})
            self.assertEqual(self.call(self.admin, "PUT", f"/roles/{role['id']}/patch", {"permissions": want})[0], 200)

    def mint(self, uid):
        code, t = self.call(self.admin, "POST", f"/users/{uid}/tokens", {"description": "probe"})
        self.assertEqual(code, 200, t)
        self.made_tokens.append(uid)
        return t["token"]

    def make_bot(self, token, name, **extra):
        code, bot = self.call(token, "POST", "/bots", {"username": name, "display_name": name, **extra})
        self.assertEqual(code, 200, bot)
        self.made_bots.append(bot["user_id"])
        return bot

    def join(self, uid):
        self.call(self.admin, "POST", f"/teams/{self.team}/members", {"team_id": self.team, "user_id": uid})
        self.assertIn(self.call(self.admin, "POST", f"/channels/{self.ch}/members", {"user_id": uid})[0], (200, 201))

    def mentions(self, uid):
        return self.call(self.admin, "GET", f"/channels/{self.ch}/members/{uid}")[1]["mention_count"]

    def post(self, text):
        return self.call(self.admin, "POST", "/posts", {"channel_id": self.ch, "message": text})[1]

    def test_rename_keeps_what_the_bot_has(self):
        """Q2, Q3: the patch passes, the id, token, preference, membership and sidebar stay, nothing is posted."""
        old, new = f"pr{self.sfx}-old", f"pr{self.sfx}-new"
        uid = self.make_bot(self.col, old, description="probe desc")["user_id"]
        tok = self.mint(uid)
        self.join(uid)
        self.assertEqual(self.call(tok, "PUT", f"/users/{uid}/preferences",
                                   [{"user_id": uid, "category": "aimost", "name": "hb", "value": "alive"}])[0], 200)
        mention = self.post(f"hello @{old} please")
        cats = f"/users/{uid}/teams/{self.team}/channels/categories"
        cats_before = self.call(tok, "GET", cats)[1]
        ids_before = set(self.call(self.admin, "GET", f"/channels/{self.ch}/posts?per_page=200")[1]["posts"])
        mentions_before = self.mentions(uid)

        code, body = self.call(self.edge, "PUT", f"/bots/{uid}", {"username": new, "display_name": new})
        self.note("rename by the edge", code, body)
        self.assertEqual(code, 200)
        self.assertEqual((body["user_id"], body["username"], body["display_name"], body["description"],
                          body["owner_id"]), (uid, new, new, "probe desc", self.col_id),
                         "the answer is the bot record: same id and owner, description untouched")

        posts = self.call(self.admin, "GET", f"/channels/{self.ch}/posts?per_page=200")[1]["posts"]
        fresh = [p["type"] for i, p in posts.items() if i not in ids_before]
        self.note("posts that appeared in the channel with the rename", len(fresh), fresh)
        self.assertEqual(fresh, [], "no system post, no 'changed username' line")
        self.assertEqual(self.call(self.admin, "GET", f"/posts/{mention['id']}")[1]["message"], f"hello @{old} please",
                         "the old mention keeps its text")
        self.assertEqual(self.mentions(uid), mentions_before, "the rename itself notified nobody")

        code, me = self.call(tok, "GET", "/users/me")
        self.note("the old token after the rename", code, me["username"])
        self.assertEqual((code, me["id"], me["username"]), (200, uid, new), "the token answers as the new login")
        self.assertEqual(self.call(self.admin, "GET", f"/users/username/{old}")[0], 404, "the old login is free at once")
        self.assertEqual(self.call(self.admin, "GET", f"/users/username/{new}")[1]["id"], uid)
        self.assertEqual(self.call(tok, "GET", f"/users/{uid}/preferences/aimost/name/hb")[1]["value"], "alive",
                         "the preference stays")
        self.assertEqual(self.call(self.admin, "GET", f"/channels/{self.ch}/members/{uid}")[0], 200,
                         "the channel membership stays")
        self.assertEqual(self.call(tok, "GET", cats)[1], cats_before, "the sidebar stays")
        live = [t for t in self.call(self.admin, "GET", f"/users/{uid}/tokens")[1] if t["is_active"]]
        self.assertEqual(len(live), 1, "no token was revoked or added")

        before = self.mentions(uid)
        self.post(f"@{old} after the rename")
        self.assertEqual(self.mentions(uid), before, "a new @<old> reaches nobody")
        self.post(f"@{new} after the rename")
        self.assertEqual(self.mentions(uid), before + 1, "a new @<new> reaches the bot")
        self.note("mentions: @old after / @new after", self.mentions(uid) - before, "only @new counted")

        # the same patch again is accepted and changes nothing; the bot's own session cannot make it
        self.assertEqual(self.call(self.edge, "PUT", f"/bots/{uid}", {"username": new})[0], 200)
        code, body = self.call(tok, "PUT", f"/bots/{uid}", {"username": new + "x"})
        self.note("the bot patches itself", code, body)
        self.assertEqual(code, 404)
        self.assertEqual(self.call(tok, "GET", "/users/me")[1]["username"], new)

    def test_taken_names_and_the_name_rule(self):
        """Q1: a taken name answers 400 `username_exists`, the deleted ones count too; and what else the server
        refuses (or half-applies)."""
        a = self.make_bot(self.col, f"pt{self.sfx}-a")["user_id"]
        _, gone = self.call(self.admin, "POST", "/users", {"username": f"pt{self.sfx}-gone", "password": "Passw0rd-it-gone",
                                                          "email": f"gone{self.sfx}@example.test"})
        self.assertEqual(self.call(self.admin, "PUT", f"/users/{gone['id']}/active", {"active": False})[0], 200)
        dead = self.make_bot(self.col, f"pt{self.sfx}-dead")["user_id"]
        self.call(self.admin, "POST", f"/bots/{dead}/disable")
        live = self.make_bot(self.col, f"pt{self.sfx}-live")["username"]

        def now():
            return self.call(self.admin, "GET", f"/bots/{a}")[1]["username"]

        start = now()
        for what, name in (("a person", "outsider"), ("a live bot", live), ("a deactivated person", gone["username"]),
                           ("a disabled bot", f"pt{self.sfx}-dead")):
            code, body = self.call(self.edge, "PUT", f"/bots/{a}", {"username": name})
            self.note("rename onto " + what, code, body)
            self.assertEqual((code, body["id"]), (400, "app.user.save.username_exists.app_error"), what)
            self.assertEqual(now(), start, "a taken name changed nothing")
            code, held = self.call(self.edge, "GET", f"/users/username/{name}")
            self.note("   the plan's lookup GET /users/username/<name>", code, held.get("delete_at") if code == 200 else "")
            self.assertEqual(code, 200, "the lookup the dry run makes finds it, deactivated or not: 404 means free")

        # the rule: 1 to 64 of a-z0-9._-, but a bot's address is `<login>@…`, so a dot may not lead, trail or double
        sfx = self.sfx
        for name in ((sfx + "a" * 58), "1" + sfx, "-" + sfx, sfx + "-", sfx + "_", f"{sfx}.b_c-d"):
            code, body = self.call(self.edge, "PUT", f"/bots/{a}", {"username": name})
            self.assertEqual(code, 200, (name, body))
            self.assertEqual(now(), name)
        for one in "abcdefghijklmnopqrstuvwxyz0123456789":       # names stay taken on the stand: take the first free one
            if self.call(self.edge, "PUT", f"/bots/{a}", {"username": one})[0] == 200:
                break
        self.assertEqual(len(now()), 1, "a one-character login")
        self.note("accepted shapes", 200, "1 and 64 chars, leading digit or dash, `.` `_` `-` inside")
        for what, name in (("trailing dot", "abc."), ("leading dot", ".abc"), ("dot only", "a."), ("double dot", "a..b"), ("65 chars", "a" * 65),
                           ("empty", ""), ("reserved all", "all"), ("reserved channel", "channel"),
                           ("reserved system", "system"), ("reserved matterbot", "matterbot")):
            before = now()
            code, body = self.call(self.edge, "PUT", f"/bots/{a}", {"username": name})
            self.note("rename to " + what, code, body["id"] if isinstance(body, dict) else body)
            self.assertEqual(code, 400, what)
            self.assertEqual(now(), before, what + " changed nothing")
        # an upper-case name is answered 400 and STILL applied, in lower case: the patch is not atomic
        code, body = self.call(self.edge, "PUT", f"/bots/{a}", {"username": f"PT-{sfx}Up"})
        self.note("rename to upper case", code, body["id"])
        self.assertEqual((code, body["id"]), (400, "model.bot.is_valid.username.app_error"))
        self.assertEqual(now(), f"pt-{sfx}up", "a refused patch left the lower-cased login behind")

    def test_foreign_bot_and_disabled_bot(self):
        """Q4: a non-admin with manage_bots on a bot it does not own; Q11: a disabled bot, listed and renamed."""
        base = f"pq{self.sfx}"
        mine = self.make_bot(self.col, f"{base}-mine")["user_id"]
        foreign = self.make_bot(IT["AIMOST_IT_TOKEN_OUTSIDER"], f"{base}-foreign")["user_id"]
        code, body = self.call(self.col, "PUT", f"/bots/{foreign}", {"username": f"{base}-fx"})
        self.note("manage_bots patches a bot of another person", code, body)
        self.assertEqual((code, body["id"]), (404, "store.sql_bot.get.missing.app_error"), "refused as if it did not exist")
        self.assertEqual(self.call(self.col, "GET", f"/bots/{foreign}")[0], 404)
        self.assertEqual(self.call(self.admin, "GET", f"/bots/{foreign}")[1]["username"], f"{base}-foreign",
                         "the foreign bot is untouched")
        code, body = self.call(self.col, "PUT", f"/bots/{mine}", {"username": f"{base}-m2"})
        self.note("manage_bots patches its own bot", code, body)
        self.assertEqual((code, body["username"], body["display_name"]), (200, f"{base}-m2", f"{base}-mine"),
                         "own bot: renamed, the display name stays when not sent")

        self.call(self.admin, "POST", f"/bots/{mine}/disable")
        listed = {}
        for who, tok in (("edge", self.edge), ("non-admin owner", self.col)):
            for q in ("", "?include_deleted=true"):
                found, page, code = False, 0, 200
                while True:                                     # the stand holds many bots: page like the edge will
                    code, lst = self.call(tok, "GET", f"/bots{q}{'&' if q else '?'}page={page}&per_page=200")
                    if code != 200 or not lst:
                        break
                    found, page = found or any(b["user_id"] == mine for b in lst), page + 1
                listed[(who, q)] = (code, found)
                self.note(f"GET /bots{q} paged as {who}: lists the disabled bot", *listed[(who, q)])
        self.assertEqual(listed[("edge", "")], (200, False), "disabled bots are left out by default")
        self.assertEqual(listed[("edge", "?include_deleted=true")], (200, True), "include_deleted lists them")
        for q in ("", "?include_deleted=true"):
            self.assertEqual(listed[("non-admin owner", q)], (403, False), "a non-admin cannot list bots at all")

        code, body = self.call(self.edge, "PUT", f"/bots/{mine}", {"username": f"{base}-e2"})
        self.note("the edge patches the disabled bot", code, body)
        self.assertEqual((code, body["username"]), (200, f"{base}-e2"))
        code, body = self.call(self.col, "PUT", f"/bots/{mine}", {"username": f"{base}-c2"})
        self.note("the non-admin owner patches the disabled bot", code, body)
        self.assertEqual((code, body["username"]), (200, f"{base}-c2"))
        user = self.call(self.admin, "GET", f"/users/{mine}")[1]
        self.note("the disabled bot afterwards", user["username"], {"delete_at": user["delete_at"]})
        self.assertEqual(user["username"], f"{base}-c2")
        self.assertGreater(user["delete_at"], 0, "the rename did not enable it")
        self.assertGreater(self.call(self.edge, "GET", f"/bots/{mine}?include_deleted=true")[1]["delete_at"], 0)


@requires_mattermost
@unittest.skipUnless(IT.get("AIMOST_IT_EDGE_BOT_ID"), "no edge on the stand — re-run tests/integration/edge-up.sh")
class UserInvite(IsolatedTest):
    """What the server says about an account the edge makes (user-invite design D4, D12; probed 04.12 on the stand's
    Mattermost 12.1.0 with sign-up, mail and email verification off, no licence — the chat host's settings). A probe,
    not a spec test: each step asserts the answer the server gave when the design recorded it and prints it, so a
    different server version shows up as a failure with the new answer next to it."""

    PW_MIN, PW_MAX = 8, 72

    def setUp(self):
        super().setUp()
        self.admin = IT["AIMOST_IT_TOKEN_OWNER"]
        self.team = IT["AIMOST_IT_TEAM_ID"]
        self.sfx = secrets.token_hex(3)
        self.made = []
        self.addCleanup(self.cleanup)
        _, t = self.call(self.admin, "POST", f"/users/{IT['AIMOST_IT_EDGE_BOT_ID']}/tokens", {"description": "probe"})
        self.edge = t["token"]                      # what the executor sends: the edge's own system-admin token
        self.addCleanup(self.revoke, IT["AIMOST_IT_EDGE_BOT_ID"])

    def call(self, token, method, path, body=None):
        """The answer as a client sees it: (status, parsed body), a refusal included; a success is 200 (the client
        helper does not keep 201)."""
        try:
            return 200, mattermost.api({"URL": IT["AIMOST_IT_URL"]}, method, path, body, token=token)
        except urllib.error.HTTPError as e:
            raw = e.read().decode(errors="replace")
            try:
                return e.code, json.loads(raw)
            except ValueError:
                return e.code, raw
            finally:
                e.close()

    def sign_in(self, login, password):
        """→ (status, session token or None, the signed-in user's own record)."""
        req = urllib.request.Request(
            IT["AIMOST_IT_URL"] + "/api/v4/users/login", method="POST",
            data=json.dumps({"login_id": login, "password": password}).encode(),
            headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.status, r.headers.get("Token"), json.loads(r.read())
        except urllib.error.HTTPError as e:
            try:
                return e.code, None, json.loads(e.read() or b"null")
            finally:
                e.close()

    def note(self, what, code, body=None):
        text = json.dumps(body, ensure_ascii=False)[:150] if body is not None else ""
        print(f"[probe] {what}: {code} {text}")

    def revoke(self, uid):
        _, toks = self.call(self.admin, "GET", f"/users/{uid}/tokens")
        for t in toks if isinstance(toks, list) else []:
            if t.get("is_active") and t.get("description") == "probe":
                self.call(self.admin, "POST", "/users/tokens/revoke", {"token_id": t["id"]})

    def cleanup(self):
        for uid in self.made:
            self.call(self.admin, "DELETE", f"/users/{uid}")

    def make(self, name=None, email=None, password=None):
        name = name or f"inv{self.sfx}{len(self.made)}"
        email = email or f"{name}@example.test"
        password = password or secrets.token_urlsafe(18)
        code, u = self.call(self.edge, "POST", "/users", {"username": name, "email": email, "password": password,
                                                          "disable_welcome_email": True})
        if code == 200:
            self.made.append(u["id"])
        return code, u, name, email, password

    def test_probe(self):
        # D4/D12: an account the edge made signs in with the password it was made with — before and after the team
        code, u, name, email, pw = self.make()
        self.note("POST /users by the edge", code, {"roles": u["roles"], "email_verified": u.get("email_verified")})
        self.assertEqual((code, u["roles"]), (200, "system_user"))
        uid = u["id"]
        code, _, me = self.sign_in(name, pw)
        self.note("sign in before any team", code)
        self.assertEqual((code, me["id"]), (200, uid), "an admin-created account signs in with its password")
        self.assertEqual(self.sign_in(email, pw)[0], 200, "the address works as the login too")
        self.assertEqual(self.sign_in(name, pw + "x")[0], 401, "a wrong password does not")
        code, body = self.call(self.edge, "POST", f"/teams/{self.team}/members", {"team_id": self.team, "user_id": uid})
        self.assertEqual((code, body["roles"]), (200, "team_user"))
        code, _ = self.call(self.edge, "POST", f"/channels/{IT['AIMOST_IT_CHANNEL_AGENTS']}/members", {"user_id": uid})
        self.assertEqual(code, 200)
        self.assertEqual(self.sign_in(name, pw)[0], 200)

        # a taken address and a taken login, active or deactivated: 400 and a fixed text, the address is not echoed
        for what, kw, want in (("address", {"email": email}, "app.user.save.email_exists.app_error"),
                               ("address, other case", {"email": email.upper()}, "app.user.save.email_exists.app_error"),
                               ("login", {"name": name}, "app.user.save.username_exists.app_error"),
                               ("login, other case", {"name": name.upper()}, "app.user.save.username_exists.app_error")):
            code, body, *_ = self.make(**kw)
            self.note(f"POST /users, taken {what}", code, body)
            self.assertEqual((code, body["id"]), (400, want))
            self.assertNotIn(email, json.dumps(body), "the server's text does not carry the address")
        code, body, *_ = self.make(name=name, email=email)
        self.assertEqual(body["id"], "app.user.save.username_exists.app_error", "both taken: the login is named first")
        for path in (f"/users/email/{email}", f"/users/email/{email.upper()}", f"/users/username/{name}"):
            code, body = self.call(self.edge, "GET", path)
            self.assertEqual((code, body["id"]), (200, uid), path)
        code, body = self.call(self.edge, "GET", f"/users/email/nobody{self.sfx}@example.test")
        self.note("GET by an address nobody has", code, body)
        self.assertEqual((code, body["id"]), (404, "app.user.missing_account.const"))
        code, body = self.call(self.edge, "GET", f"/users/username/nobody{self.sfx}")
        self.assertEqual((code, body["id"]), (404, "app.user.get_by_username.app_error"))

        # the password rule: 8..72 characters, no other rule on the stand; the url-safe alphabet is accepted
        code, cfg = self.call(self.edge, "GET", "/config")
        rule = cfg["PasswordSettings"]
        self.assertEqual((code, rule["MinimumLength"], rule["Lowercase"], rule["Uppercase"], rule["Number"],
                          rule["Symbol"]), (200, self.PW_MIN, False, False, False, False))
        for n, ok in ((self.PW_MIN - 1, False), (self.PW_MIN, True), (self.PW_MAX, True), (self.PW_MAX + 1, False)):
            code, body, *_ = self.make(password="aB3-" * (n // 4) + "a" * (n % 4))
            self.note(f"password of {n} characters", code, None if code == 200 else body["id"])
            self.assertEqual(code == 200, ok, n)
        code, body, *_ = self.make(password=secrets.token_urlsafe(18))
        self.assertEqual(code, 200, "a 24-character url-safe password satisfies the rule")

        # the person changes the password: the other sessions end, the changing one stays; the admin cannot read
        # `last_password_update` of another person at all, `update_at` moves with other things, and the person's
        # audit record holds the change
        _, tok_a, own = self.sign_in(name, pw)
        _, tok_b, _ = self.sign_in(name, pw)
        first = own["last_password_update"]
        self.assertEqual(first, u["create_at"], "the person's own record: created with this password")
        for who, token in (("admin", self.admin), ("edge", self.edge)):
            _, rec = self.call(token, "GET", f"/users/{uid}")
            self.note(f"GET /users/{{id}} as {who} shows last_password_update", "last_password_update" in rec)
            self.assertNotIn("last_password_update", rec, "the server hides it from anyone but the person")
        _, before = self.call(self.edge, "GET", f"/users/{uid}")
        time.sleep(1.1)
        new_pw = pw + "A"
        code, body = self.call(tok_a, "PUT", f"/users/{uid}/password", {"current_password": pw, "new_password": new_pw})
        self.note("the person changes the password", code, body)
        self.assertEqual(code, 200)
        self.assertEqual(self.call(tok_a, "GET", "/users/me")[0], 200, "the session that changed it stays")
        code, body = self.call(tok_b, "GET", "/users/me")
        self.note("another session of the person after the change", code, body["id"])
        self.assertEqual((code, body["id"]), (401, "api.context.session_expired.app_error"))
        self.assertEqual(self.sign_in(name, pw)[0], 401, "the old password no longer signs in")
        _, tok_a2, own2 = self.sign_in(name, new_pw)
        self.assertGreater(own2["last_password_update"], first, "the person's own record: moved by the change")
        _, after = self.call(self.edge, "GET", f"/users/{uid}")
        self.assertGreater(after["update_at"], before["update_at"], "update_at moves on a change, and on more than that")
        _, audits = self.call(self.edge, "GET", f"/users/{uid}/audits")
        changes = [a["extra_info"] for a in audits if a["action"] == f"/api/v4/users/{uid}/password"]
        self.note("the person's audit record, password lines", 200, changes)
        self.assertEqual(sorted(changes), ["attempted", "completed"], "an admin can see that the person changed it")
        stamps = {a["extra_info"]: a["create_at"] for a in audits if a["action"] == f"/api/v4/users/{uid}/password"}
        self.assertTrue(all(type(v) is int and v > u["create_at"] for v in stamps.values()), "dated, after the account's creation")
        _, page = self.call(self.edge, "GET", f"/users/{uid}/audits?page=0&per_page=200")
        self.assertGreaterEqual(len(page), 2, "the record is paged by page and per_page")

        # the edge replaces the password (the burn): all the person's sessions end, the old password is dead,
        # `PUT /users/{id}/password` needs no current password from an admin, and it leaves no line in the
        # person's audit record (it is the admin's own action)
        random_pw = secrets.token_urlsafe(24)
        time.sleep(1.1)
        code, body = self.call(self.edge, "PUT", f"/users/{uid}/password", {"new_password": random_pw})
        self.note("the edge sets a password", code, body)
        self.assertEqual(code, 200)
        for what, token in (("the session that changed it", tok_a), ("the later session", tok_a2)):
            code, body = self.call(token, "GET", "/users/me")
            self.note(f"{what} after the edge's replacement", code, body["id"])
            self.assertEqual((code, body["id"]), (401, "api.context.session_expired.app_error"), what)
        self.assertEqual(self.sign_in(name, new_pw)[0], 401, "the replaced password is dead")
        self.assertEqual(self.sign_in(name, random_pw)[0], 200, "the replacing one signs in (nobody knows it)")
        _, audits = self.call(self.edge, "GET", f"/users/{uid}/audits")
        self.assertEqual(sum(1 for a in audits if a["action"] == f"/api/v4/users/{uid}/password"), 2,
                         "the edge's own set is not in the person's record")

        # a deactivated account still holds its address and login
        self.assertEqual(self.call(self.edge, "DELETE", f"/users/{uid}")[0], 200)
        _, gone = self.call(self.edge, "GET", f"/users/email/{email}")
        self.assertGreater(gone["delete_at"], 0, "a read by address finds a deactivated account")
        code, body, *_ = self.make(email=email)
        self.assertEqual((code, body["id"]), (400, "app.user.save.email_exists.app_error"))
        code, body, *_ = self.make(name=name)
        self.assertEqual((code, body["id"]), (400, "app.user.save.username_exists.app_error"))

    def test_probe_a_change_through_users_me(self):
        """What the person's audit record holds when the change is made through ``PUT /users/me/password`` (review of
        #109, M6): the path as the client sent it, ``me``, not the id — the watch must recognise both forms."""
        code, u, name, email, pw = self.make()
        uid = u["id"]
        _, tok, _ = self.sign_in(name, pw)
        time.sleep(1.1)
        code, body = self.call(tok, "PUT", "/users/me/password", {"current_password": pw, "new_password": pw + "A"})
        self.note("the person changes the password through /users/me/password", code, body)
        self.assertEqual(code, 200)
        _, audits = self.call(self.edge, "GET", f"/users/{uid}/audits")
        lines = sorted((a["action"].replace(uid, "<id>"), a["extra_info"]) for a in audits if "password" in a["action"])
        self.note("the person's audit record, password lines", 200, lines)
        self.assertEqual(lines, [("/api/v4/users/me/password", "attempted"), ("/api/v4/users/me/password", "completed")])
        self.assertEqual(self.sign_in(name, pw + "A")[0], 200)

    def test_probe_a_plus_address(self):
        """A taken address with a ``+`` is found by the path the executor builds (``%2B``, review of #109, M9) and the
        server compares it case-insensitively; a fake that does not decode it checked nothing."""
        email = f"plus+{self.sfx}@example.test"
        code, u, *_ = self.make(email=email.upper())
        self.assertEqual(code, 200)
        path = "/users/email/" + urllib.parse.quote(email, safe="@")
        self.assertIn("%2B", path)
        code, body = self.call(self.edge, "GET", path)
        self.note("GET by an address with a plus", code, body.get("id"))
        self.assertEqual((code, body["id"]), (200, u["id"]))
        code, body = self.call(self.edge, "GET", "/users/email/" + urllib.parse.quote(f"plus+x{self.sfx}@example.test", safe="@"))
        self.assertEqual((code, body["id"]), (404, "app.user.missing_account.const"))

    def test_probe_the_login_rule(self):
        """The login rule of the server against the invitation's (review of #109, M8): 1 to 64 of a-z0-9._- with no
        rule on a leading digit or on dots and dashes; ``GET /users/username/<login>`` answers 404 for every login
        the rule lets through and 400 only for a reserved word or an invalid one."""
        from aimost_admin.executor import NAME, RESERVED_LOGINS
        for login in ("1abc", "9", "a.b", "a..b", "ab.", "ab-", "a_b", "x" * 58, "status", "claim", "help"):
            self.assertTrue(NAME.fullmatch(login), login)
            fresh = self.sfx + login                         # a login of the same shape nobody has (the stand is reused)
            code, body = self.call(self.edge, "GET", f"/users/username/{fresh}")
            self.assertEqual((code, body["id"]), (404, "app.user.get_by_username.app_error"), fresh)
            code, body, *_ = self.make(name=fresh, email=f"m{self.sfx}{len(self.made)}@example.test")
            self.assertEqual(code, 200, f"the server accepts {fresh}: {body}")
        for login in RESERVED_LOGINS:
            code, body = self.call(self.edge, "GET", f"/users/username/{login}")
            self.assertEqual((code, body["id"]), (400, "api.context.invalid_body_param.app_error"), login)
            self.assertEqual(self.make(name=login)[0], 400, login)
        self.assertEqual(len(self.sfx + "x" * 58), 64)
        self.assertEqual(self.make(name="x" * 65)[0], 400, "65 characters are refused by the server and by NAME")
        self.assertFalse(NAME.fullmatch("x" * 65))

    def test_the_watch_on_a_real_server(self):
        """The sweep over the real server: a person who changed the password is recorded as `changed` and never burned;
        a person who did not is `burned` after the term (the clock is injected) and the old password stops signing in."""
        lines = []
        env = {"EDGE_MM_URL": IT["AIMOST_IT_URL"], "EDGE_BOT_TOKEN": self.edge, "EDGE_ADMIN_STATE": str(self.tmp / "state"),
               "EDGE_ADMIN_LOG_CHANNEL": IT["AIMOST_IT_ADMIN_CHANNEL"], "EDGE_OWNER": "owner"}
        e = edgemod.Edge(env=env, log=lines.append)
        who = {}
        for tag in ("changes", "viame", "idle"):
            adm = executor.Admin(e)
            name = f"w{tag[:2]}{self.sfx}"
            target = {"team": IT["AIMOST_IT_TEAM"], "login": name, "email": f"{name}@example.test", "role": "member",
                      "channels": ["agents"]}
            plan = adm.plan("user-invite", target, "owner")
            plan["target"], plan["name"] = target, None
            adm.request = secrets.token_hex(13)
            self.assertEqual(adm.execute("user-invite", plan, {}), (2, 2))
            who[tag] = (adm.created["user_id"], name, adm.fresh_password)
            self.made.append(adm.created["user_id"])
            code, _, me = self.sign_in(name, adm.fresh_password)
            self.assertEqual((code, me["id"]), (200, adm.created["user_id"]), "the delivered password signs in")
        uid, name, pw = who["changes"]
        _, tok, _ = self.sign_in(name, pw)
        time.sleep(1.1)
        code, _ = self.call(tok, "PUT", f"/users/{uid}/password", {"current_password": pw, "new_password": pw + "A"})
        self.assertEqual(code, 200)
        muid, mname, mpw = who["viame"]                          # the same through `me`: the audit line holds `me`
        _, mtok, _ = self.sign_in(mname, mpw)
        code, _ = self.call(mtok, "PUT", "/users/me/password", {"current_password": mpw, "new_password": mpw + "A"})
        self.assertEqual(code, 200)
        out = executor.sweep(e)
        self.assertEqual((out["changed"], out["burned"], out["errors"]), (2, 0, 0), lines)
        late = time.time() + 25 * 3600
        out = executor.sweep(e, clock=lambda: late)
        self.assertEqual((out["changed"], out["burned"], out["errors"]), (0, 1, 0), lines)
        self.assertEqual(self.sign_in(name, pw + "A")[0], 200, "a changed password is the person's own and stands")
        iuid, iname, ipw = who["idle"]
        self.assertEqual(self.sign_in(iname, ipw)[0], 401, "an unchanged password stops working after the term")
        self.assertEqual(self.call(self.edge, "GET", f"/users/{iuid}")[1]["username"], iname, "the account stays")
        journal = [json.loads(x) for x in (self.tmp / "state" / "journal.jsonl").read_text().splitlines()]
        self.assertEqual(sorted((j["result"], j["login"]) for j in journal if j.get("result") in ("changed", "burned")),
                         sorted([("changed", name), ("changed", mname), ("burned", iname)]))
        self.assertEqual(self.sign_in(mname, mpw + "A")[0], 200, "a change through `me` stands as well")
        every = json.dumps(journal) + "\n".join(lines)
        for secret in (pw, mpw, ipw, f"{iname}@example.test", f"{name}@example.test", f"{mname}@example.test"):
            self.assertNotIn(secret, every)

    def test_creation_on_a_real_server(self):
        """The whole chain over the stand with no bridge process: `colleague` types the command, the edge forms the request
        and the card, `owner` (the confirmer) presses as the chat server does and claims the one-time password, the
        person signs in with it and is in the team and the channel; of two accounts the one that changed its password
        stands and the unchanged one is burned after the term (the stand's edge runs with a term of 36 seconds)."""
        col, owner = IT["AIMOST_IT_TOKEN_COLLEAGUE"], self.admin
        agents = IT["AIMOST_IT_CHANNEL_AGENTS"]

        def cmd(token, text):
            return (self.call(token, "POST", "/commands/execute", {"channel_id": agents, "command": text})[1] or {}).get("text", "")

        def log_posts():
            posts = self.call(owner, "GET", f"/channels/{IT['AIMOST_IT_ADMIN_CHANNEL']}/posts?per_page=200")[1]["posts"]
            return list(posts.values())

        def wait(what, ok, timeout=25):
            deadline, got = time.time() + timeout, None
            while time.time() < deadline:
                got = ok()
                if got:
                    return got
                time.sleep(0.4)
            raise AssertionError("never happened: " + what)

        def ask(login):
            out = cmd(col, f"/user invite {login} --email {login}@example.test --role member --channel agents")
            m = re.search(r"request `([a-z0-9]{26})`", out)
            self.assertTrue(m, out)
            self.assertNotIn("@example.test", out, "the address is not echoed to the asker")
            return m.group(1), out

        def press(rid):
            card = wait("the card of " + rid, lambda: next(
                (p for p in log_posts() if (p.get("props") or {}).get(executor.CONFIRM, {}).get("post") == rid), None))
            self.assertEqual(self.call(owner, "POST", f"/posts/{card['id']}/actions/adminyes", {})[0], 200)
            return wait("the card of " + rid + " done", lambda: (
                lambda m: m if "✅ done" in m else None)(self.call(owner, "GET", f"/posts/{card['id']}")[1]["message"]))

        a, b = f"inva{self.sfx}", f"invb{self.sfx}"
        rids, passwords = {}, {}
        for login in (a, b):
            rids[login], out = ask(login)
            self.assertIn("15 minutes", out)
            self.assertEqual(self.call(owner, "GET", f"/users/username/{login}")[0], 404, "nothing is created before the press")
            req = next(p for p in log_posts() if p["id"] == rids[login])
            self.assertEqual(req["user_id"], IT["AIMOST_IT_EDGE_BOT_ID"], "the request is the edge's own post")
            self.assertIn("(asks `colleague`", req["message"], "the asker came from the callback")
            self.assertNotIn(f"{login}@", req["message"], "the address is in the request's props only (admin spec), not its text")
        # a person who is not named cannot ask; a colleague cannot claim; the confirmer is not blocked by the origins list
        self.assertIn("not open to you", cmd(IT["AIMOST_IT_TOKEN_OUTSIDER"], f"/user invite x{self.sfx} --email x@example.test --role member"))
        self.assertIn("guest accounts", cmd(col, f"/user invite g{self.sfx} --email g@example.test --role guest"))
        self.assertIn("Usage:", cmd(col, f"/user invite g{self.sfx} --role member"))
        for login in (a, b):
            done = press(rids[login])
            self.assertIn("the one-time password went to @owner only", done, "the card says who has it, not what it is")
            self.assertIn("nothing is held", cmd(col, f"/user invite claim {rids[login]}"), "the asker cannot claim")
            text = cmd(owner, f"/user invite claim {rids[login]}")
            m = re.search(r"```\n([^`\n]+)\n```", text)
            self.assertTrue(m, "the confirmer gets the password as the answer to the claim")
            passwords[login] = m.group(1).strip()
            self.assertIn("nothing is held", cmd(owner, f"/user invite claim {rids[login]}"), "once")
            code, _, me = self.sign_in(login, passwords[login])
            self.assertEqual(code, 200, "the delivered password signs in")
            self.made.append(me["id"])
            self.assertEqual(self.call(owner, "GET", f"/teams/{self.team}/members/{me['id']}")[0], 200, "in the team")
            self.assertEqual(self.call(owner, "GET", f"/channels/{agents}/members/{me['id']}")[0], 200, "in the channel")
            self.assertEqual(me["roles"], "system_user", "a member, no admin role")
        status = cmd(col, "/user invite status")
        self.assertIn("created", status)
        self.assertIn(f"{a[0]}***@example.test", status, "the address is masked")
        self.assertNotIn(f"{a}@example.test", status)
        self.assertEqual(cmd(IT["AIMOST_IT_TOKEN_OUTSIDER"], "/user invite status").count("created"), 0, "only the asker's own")
        # no password anywhere in the admin log channel
        every = json.dumps(log_posts())
        for pw in passwords.values():
            self.assertNotIn(pw, every)
        # the person of a changes the password; b does not: after the term b's old password is dead
        _, tok, me = self.sign_in(a, passwords[a])
        time.sleep(1.1)
        new = passwords[a] + "A"
        self.assertEqual(self.call(tok, "PUT", f"/users/{me['id']}/password",
                                   {"current_password": passwords[a], "new_password": new})[0], 200)
        burned = cmd(col, "/user invite status").count("password burned")    # a stand is reused: earlier runs leave lines
        wait("the burn of the unchanged password", lambda: cmd(col, "/user invite status").count("password burned") > burned,
             timeout=90)
        self.assertEqual(self.sign_in(b, passwords[b])[0], 401, "an unchanged password stops working after the term")
        self.assertEqual(self.sign_in(a, new)[0], 200, "a changed password stands")
        status = cmd(col, "/user invite status")
        self.assertIn("password changed", status)
        self.assertEqual(self.call(owner, "GET", f"/users/username/{b}")[1]["username"], b, "the burned account stays")
        notes = [p["message"] for p in log_posts() if "was not changed" in (p.get("message") or "")]
        self.assertTrue(any(f"@{b}" in n for n in notes) and not any(f"@{a}" in n for n in notes), notes)
        for pw in list(passwords.values()) + [new]:
            self.assertNotIn(pw, json.dumps(log_posts()))


@unittest.skipUnless(IT.get("AIMOST_IT_EDGE_BOT_ID"), "no edge on the stand — re-run tests/integration/edge-up.sh")
class PostDelete(IsolatedTest):
    """``/post delete`` over the stand with no bridge process (commands spec): a named person asks, the edge forms the
    request and the card, the confirmer presses as the chat server does, and the posts are gone; a post of a channel the
    asker is not in is refused with the words a missing post gets."""

    call, cleanup, revoke = UserInvite.call, UserInvite.cleanup, UserInvite.revoke

    def setUp(self):
        super().setUp()
        self.admin = IT["AIMOST_IT_TOKEN_OWNER"]
        self.team = IT["AIMOST_IT_TEAM_ID"]
        self.sfx = secrets.token_hex(3)
        self.made = []
        self.addCleanup(self.cleanup)

    def test_deletion_on_a_real_server(self):
        col, owner = IT["AIMOST_IT_TOKEN_COLLEAGUE"], self.admin
        agents = IT["AIMOST_IT_CHANNEL_AGENTS"]

        def cmd(token, text):
            return (self.call(token, "POST", "/commands/execute", {"channel_id": agents, "command": text})[1] or {}).get("text", "")

        def log_posts():
            return list(self.call(owner, "GET", f"/channels/{IT['AIMOST_IT_ADMIN_CHANNEL']}/posts?per_page=200")[1]["posts"].values())

        def wait(what, ok, timeout=25):
            deadline = time.time() + timeout
            while time.time() < deadline:
                got = ok()
                if got:
                    return got
                time.sleep(0.4)
            raise AssertionError("never happened: " + what)

        # the stand's server keeps API post deletion off; the executor refuses a permanent delete then — turn it on here
        was = ((self.call(owner, "GET", "/config")[1] or {}).get("ServiceSettings") or {}).get("EnableAPIPostDeletion")
        self.assertEqual(self.call(owner, "PUT", "/config/patch", {"ServiceSettings": {"EnableAPIPostDeletion": True}})[0], 200)
        self.addCleanup(self.call, owner, "PUT", "/config/patch", {"ServiceSettings": {"EnableAPIPostDeletion": bool(was)}})
        a = self.call(owner, "POST", "/posts", {"channel_id": agents, "message": f"oops {self.sfx} a"})[1]["id"]
        b = self.call(owner, "POST", "/posts", {"channel_id": agents, "message": f"oops {self.sfx} b"})[1]["id"]
        _, hidden = self.call(owner, "POST", "/channels", {"team_id": self.team, "name": f"hid{self.sfx}",
                                                           "display_name": f"hid{self.sfx}", "type": "P"})
        self.addCleanup(self.call, owner, "DELETE", f"/channels/{hidden['id']}")
        h = self.call(owner, "POST", "/posts", {"channel_id": hidden["id"], "message": "hidden words"})[1]["id"]
        site = (self.call(owner, "GET", "/config/client?format=old")[1] or {}).get("SiteURL", "").rstrip("/")
        self.assertIn("not open to you", cmd(IT["AIMOST_IT_TOKEN_OUTSIDER"], f'/post delete {a} "spam"'))
        self.assertEqual(cmd(col, f'/post delete {h} "spam"'), cmd(col, f'/post delete {"z" * 26} "spam"'),
                         "a hidden post and a missing one get the same words")
        first = f"{site}/{IT['AIMOST_IT_TEAM']}/pl/{a}" if site else a
        out = cmd(col, f'/post delete {first} {b} "pasted by mistake"')
        m = re.search(r"request `([a-z0-9]{26})`", out)
        self.assertTrue(m, out)
        rid = m.group(1)
        self.assertEqual(self.call(owner, "GET", f"/posts/{a}")[0], 200, "nothing is deleted before the press")
        card = wait("the card", lambda: next(
            (p for p in log_posts() if (p.get("props") or {}).get(executor.CONFIRM, {}).get("post") == rid), None))
        self.assertIn("colleague", card["message"])
        self.assertEqual(self.call(owner, "POST", f"/posts/{card['id']}/actions/adminyes", {})[0], 200)
        wait("the posts gone", lambda: all(self.call(owner, "GET", f"/posts/{x}")[0] == 404 for x in (a, b)))

    def test_edge_residue_on_a_real_server(self):
        """tool-posts-hygiene: a finished status line of the edge goes with `/post delete`, a waiting one is refused with
        its kind, and a request post the asking bot's bridge left in its direct message with the edge goes when its
        bot owner asks — no member of that direct message is a person."""
        col, owner, dep = IT["AIMOST_IT_TOKEN_COLLEAGUE"], self.admin, IT["AIMOST_IT_BOT_DEPLOYER"]
        agents = IT["AIMOST_IT_CHANNEL_AGENTS"]
        if not IT.get("AIMOST_IT_EDGE_BOT_ID"):
            self.skipTest("no edge on the stand — re-run tests/integration/edge-up.sh")
        was = ((self.call(owner, "GET", "/config")[1] or {}).get("ServiceSettings") or {}).get("EnableAPIPostDeletion")
        self.call(owner, "PUT", "/config/patch", {"ServiceSettings": {"EnableAPIPostDeletion": True}})
        self.addCleanup(self.call, owner, "PUT", "/config/patch", {"ServiceSettings": {"EnableAPIPostDeletion": bool(was)}})

        def cmd(token, text):
            return (self.call(token, "POST", "/commands/execute", {"channel_id": agents, "command": text})[1] or {}).get("text", "")

        def wait(what, ok, timeout=25):
            deadline = time.time() + timeout
            while time.time() < deadline:
                got = ok()
                if got:
                    return got
                time.sleep(0.4)
            raise AssertionError("never happened: " + what)

        def relayed(target):
            """deployer (owner's bot) asks the edge to delete ``target``; the status line goes into ~agents."""
            dm = self.call(dep, "POST", "/channels/direct", [IT["AIMOST_IT_BOT_ID_DEPLOYER"], IT["AIMOST_IT_EDGE_BOT_ID"]])[1]["id"]
            req = {"action": "posts-delete", "target": {"post_ids": [target]}, "why": f"residue {self.sfx}",
                   "place": {"channel_id": agents}}
            rid = self.call(dep, "POST", "/posts", {"channel_id": dm, "message": "request", "props": {executor.REQ: req}})[1]["id"]
            code, body = self.call(dep, "POST", "/commands/execute", {"channel_id": dm, "team_id": self.team,
                                                                       "command": f"/agent admin {rid}"})
            out = (body or {}).get("text", "") if isinstance(body, dict) else str(body)
            out = out or f"{code} {body}"
            m = re.search(r"request card ([a-z0-9]{26}) waits for a press; status line ([a-z0-9]{26})", out)
            self.assertTrue(m, out)
            return rid, m.group(1), m.group(2)

        x = self.call(owner, "POST", "/posts", {"channel_id": agents, "message": f"oops {self.sfx}"})[1]["id"]
        rid, card, line = relayed(x)
        self.assertIn("is a status line a session may still read", cmd(col, f'/post delete {line} "tidy"'))
        self.assertEqual(self.call(owner, "POST", f"/posts/{card}/actions/adminyes", {})[0], 200)
        wait("the line done", lambda: "done 1 of 1" in (self.call(owner, "GET", f"/posts/{line}")[1] or {}).get("message", ""))

        out = cmd(col, f'/post delete {line} "the outcome is on the request card"')
        m = re.search(r"request `([a-z0-9]{26})`", out)
        self.assertTrue(m, out)
        log = IT["AIMOST_IT_ADMIN_CHANNEL"]
        conf = wait("the card", lambda: next(
            (p for p in self.call(owner, "GET", f"/channels/{log}/posts?per_page=100")[1]["posts"].values()
             if (p.get("props") or {}).get(executor.CONFIRM, {}).get("post") == m.group(1)), None))
        self.call(owner, "POST", f"/posts/{conf['id']}/actions/adminyes", {})
        wait("the status line gone", lambda: self.call(owner, "GET", f"/posts/{line}")[0] == 404)

        # the request post the bridge never deleted (no bridge runs here): owner is deployer's bot owner
        self.assertEqual(self.call(owner, "GET", f"/channels/{self.call(owner, 'GET', f'/posts/{rid}')[1]['channel_id']}"
                                                 f"/members/{IT['AIMOST_IT_USER_ID_OWNER']}")[0], 404,
                         "owner is no member of the bot's direct message with the edge")
        self.assertIn("not found or not visible", cmd(col, f'/post delete {rid} "residue"'), "not colleague's bot")
        out = cmd(owner, f'/post delete {rid} "left by a failed delete"')
        m = re.search(r"request `([a-z0-9]{26})`", out)
        self.assertTrue(m, out)
        conf = wait("the card", lambda: next(
            (p for p in self.call(owner, "GET", f"/channels/{log}/posts?per_page=100")[1]["posts"].values()
             if (p.get("props") or {}).get(executor.CONFIRM, {}).get("post") == m.group(1)), None))
        self.call(owner, "POST", f"/posts/{conf['id']}/actions/adminyes", {})
        wait("the request post gone", lambda: self.call(owner, "GET", f"/posts/{rid}")[0] == 404)


@requires_mattermost
@unittest.skipUnless(IT.get("AIMOST_IT_CHANNEL_DIRECTORY"), "no directory channel — re-run tests/integration/edge-up.sh")
class Directory(BotAddChat):
    """The edge keeps the agent directory in EDGE_AGENTS_CHANNEL (status spec): one pinned post, edited in place after a
    bot action; "Whose" is the bot owner the server records."""

    def directories(self):
        ch = IT["AIMOST_IT_CHANNEL_DIRECTORY"]
        posts = (self.api(IT["AIMOST_IT_TOKEN_OWNER"], "GET", f"/channels/{ch}/pinned") or {}).get("posts") or {}
        return [p for p in posts.values() if (p.get("props") or {}).get(agents.MARK)]

    def test_the_edge_keeps_the_directory(self):
        deadline = time.time() + 30
        while time.time() < deadline and not self.directories():
            time.sleep(0.5)                               # the sweep's first pass publishes it
        before = self.directories()
        self.assertEqual(len(before), 1, "one pinned directory")
        self.assertEqual(before[0]["user_id"], IT["AIMOST_IT_EDGE_BOT_ID"])
        col, adm = IT["AIMOST_IT_TOKEN_COLLEAGUE"], IT["AIMOST_IT_TOKEN_OWNER"]
        role = "dir" + secrets.token_hex(3)
        bot = "colleague-" + role
        self.assertIn(f"Ordered `@{bot}`", self.cmd(col, f'/bot add {role} "directory e2e"').get("text") or "")
        card = self.confirm_post(bot)
        self.api(adm, "POST", f"/posts/{card['id']}/actions/adminyes", {})
        deadline, now = time.time() + 30, []
        while time.time() < deadline:
            now = self.directories()
            if now and f"@{bot}" in now[0]["message"]:
                break
            time.sleep(0.5)
        self.assertEqual([p["id"] for p in now], [before[0]["id"]], "edited in place, no second post")
        self.assertRegex(now[0]["message"], rf"\| @{bot} \| @colleague \|", "Whose from the server's owner_id")
        uid = self.api(adm, "GET", f"/users/username/{bot}")["id"]
        self.api(adm, "POST", f"/bots/{uid}/disable")


@requires_mattermost
@unittest.skipUnless(IT.get("AIMOST_IT_EDGE_BOT_ID"), "no edge on the stand — re-run tests/integration/edge-up.sh")
class PostExpiry(IsolatedTest):
    """bot-post-ttl over the stand (admin spec "Bot posts expire", "An admin purges the posts marked 🗑️"): the pass on
    demand deletes a bot post past its term and puts ⏳ and the days left on another, with the edge's rights, through
    the server's own reactions; `/post purge` lists the posts marked 🗑️, the asker's ✅ deletes them and the card."""

    call = UserInvite.call

    def setUp(self):
        super().setUp()
        self.owner, self.dep = IT["AIMOST_IT_TOKEN_OWNER"], IT["AIMOST_IT_BOT_DEPLOYER"]
        self.sfx = secrets.token_hex(3)
        _, ch = self.call(self.owner, "POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"], "name": f"ttl{self.sfx}",
                                                            "display_name": f"ttl{self.sfx}", "type": "O"})
        self.ch = ch["id"]
        self.addCleanup(self.call, self.owner, "DELETE", f"/channels/{self.ch}")
        # the countdown needs the edge account in the channel, and so in its team (the stand's edge is in no team)
        team = IT["AIMOST_IT_TEAM_ID"]
        self.call(self.owner, "POST", f"/teams/{team}/members", {"team_id": team, "user_id": IT["AIMOST_IT_EDGE_BOT_ID"]})
        for uid in (IT["AIMOST_IT_BOT_ID_DEPLOYER"], IT["AIMOST_IT_EDGE_BOT_ID"], IT["AIMOST_IT_USER_ID_COLLEAGUE"]):
            self.assertEqual(self.call(self.owner, "POST", f"/channels/{self.ch}/members", {"user_id": uid})[0], 200, uid)

    def cmd(self, token, text):
        return (self.call(token, "POST", "/commands/execute", {"channel_id": self.ch, "command": text})[1] or {}).get("text", "")

    def edge_marks(self, pid):
        rs = self.call(self.owner, "GET", f"/posts/{pid}/reactions")[1] or []
        return {r["emoji_name"] for r in rs if r["user_id"] == IT["AIMOST_IT_EDGE_BOT_ID"]}

    def wait(self, what, ok, timeout=30):
        deadline = time.time() + timeout
        while time.time() < deadline:
            got = ok()
            if got:
                return got
            time.sleep(0.4)
        raise AssertionError("never happened: " + what)

    def reports(self):
        """The pass's reports in the owner's direct message with the edge account, newest first."""
        dm = self.call(self.owner, "POST", "/channels/direct", [IT["AIMOST_IT_USER_ID_OWNER"], IT["AIMOST_IT_EDGE_BOT_ID"]])[1]
        posts = (self.call(self.owner, "GET", f"/channels/{dm['id']}/posts?per_page=30")[1] or {}).get("posts") or {}
        return [p["message"] for p in sorted(posts.values(), key=lambda p: -p["create_at"])
                if p["user_id"] == IT["AIMOST_IT_EDGE_BOT_ID"] and p["message"].startswith("**Post expiry")]

    def now_pass(self):
        """`/post expire --now` answers at once; the report comes to the caller's direct message with the edge."""
        before = len(self.reports())
        self.assertIn("Started", self.cmd(self.owner, "/post expire --now"))
        return self.wait("the pass's report", lambda: (self.reports() if len(self.reports()) > before else None))[0]

    def test_the_pass_on_a_real_server(self):
        now = int(time.time() * 1000)
        gone = self.call(self.dep, "POST", "/posts", {"channel_id": self.ch, "message": f"old status {self.sfx}",
                                                     "props": {"aimost_expires_at": now - 60_000}})[1]["id"]
        later = self.call(self.dep, "POST", "/posts", {"channel_id": self.ch, "message": f"mr {self.sfx}",
                                                      "props": {"aimost_post_kind": "mr"}})[1]["id"]
        person = self.call(self.owner, "POST", "/posts", {"channel_id": self.ch, "message": "a person's"})[1]["id"]
        self.call(self.owner, "POST", "/reactions", {"user_id": IT["AIMOST_IT_USER_ID_OWNER"], "post_id": person,
                                                    "emoji_name": "wastebasket"})
        self.assertIn("Rule set", self.cmd(self.owner, "/post expire rule mr 3d"))
        out = self.now_pass()
        self.assertNotIn(f"not a member of ttl{self.sfx}", out)
        self.assertEqual(self.call(self.owner, "GET", f"/posts/{gone}")[0], 200, "the first pass only marks it")
        self.assertEqual(self.edge_marks(gone), {"hourglass_flowing_sand", "zero"})
        self.assertEqual(self.edge_marks(later), {"hourglass_flowing_sand", "two"})
        self.now_pass()
        self.assertEqual(self.call(self.owner, "GET", f"/posts/{gone}")[0], 404)
        self.assertEqual(self.call(self.owner, "GET", f"/posts/{person}")[0], 200, "a person's post never goes")
        self.call(self.owner, "POST", "/reactions", {"user_id": IT["AIMOST_IT_USER_ID_OWNER"], "post_id": later,
                                                    "emoji_name": "infinity"})
        self.now_pass()
        self.assertEqual(self.edge_marks(later), set(), "♾️ by the bot's owner: the countdown is taken off")
        self.assertIn("edge owner and the admin confirmers", self.cmd(IT["AIMOST_IT_TOKEN_COLLEAGUE"], "/post expire --now"))

    def test_purge_on_a_real_server(self):
        col = IT["AIMOST_IT_TOKEN_COLLEAGUE"]
        a = self.call(col, "POST", "/posts", {"channel_id": self.ch, "message": f"a person's {self.sfx}"})[1]["id"]
        b = self.call(self.dep, "POST", "/posts", {"channel_id": self.ch, "message": f"a bot's {self.sfx}"})[1]["id"]
        keep = self.call(col, "POST", "/posts", {"channel_id": self.ch, "message": f"unmarked {self.sfx}"})[1]["id"]
        for pid in (a, b):
            self.call(col, "POST", "/reactions", {"user_id": IT["AIMOST_IT_USER_ID_COLLEAGUE"], "post_id": pid,
                                                 "emoji_name": "wastebasket"})
        self.assertIn("system admin and the edge owner", self.cmd(col, "/post purge"))
        self.assertIn("2 post(s)", self.cmd(self.owner, "/post purge"))
        posts = self.call(self.owner, "GET", f"/channels/{self.ch}/posts?per_page=50")[1]["posts"].values()
        card = next(p for p in posts if (p.get("props") or {}).get("aimost_purge"))
        self.assertIn("🗑️ by @colleague", card["message"])
        self.assertEqual(self.call(self.owner, "POST", f"/posts/{card['id']}/actions/purgeyes", {})[0], 200)
        for pid in (a, b, card["id"]):
            self.assertEqual(self.call(self.owner, "GET", f"/posts/{pid}")[0], 404, pid)
        self.assertEqual(self.call(self.owner, "GET", f"/posts/{keep}")[0], 200)
        log = self.call(self.owner, "GET", f"/channels/{IT['AIMOST_IT_ADMIN_CHANNEL']}/posts?per_page=50")[1]["posts"]
        self.assertTrue(any(f"purged 2 post(s) in ~ttl{self.sfx}" in p["message"] for p in log.values()))
