"""The "Waiting for you" panel plugin on the disposable server (panel spec): the bundle from ``mattermost-plugin/dist`` is
uploaded, its route ``/plugins/ai-most/api/waiting`` is read as a person, cards come from the real edge.

The bundle is built by ``mattermost-plugin/build.sh``; without it, or on a stand whose server has plugin uploads off (one
started before the compose file turned them on), the class is skipped — unless ``AIMOST_IT_PANEL=required`` (CI), where
both are failures."""

from __future__ import annotations

import json
import os
import time
import unittest
import uuid
from pathlib import Path

from itenv import IT, requires_mattermost

from aimost import attest, cardreq
from aimost import mattermost as mm

BUNDLE = Path(__file__).resolve().parent.parent / "mattermost-plugin" / "dist" / "ai-most.tar.gz"
PLUGIN = "ai-most"
WAIT_S = 15.0
SPEC = {"do": "restart api", "why": "a test", "steps": ["api restarts"], "keeps": "the data",
        "rollback": "nothing to undo", "mrs": [], "merges": [], "commands": []}


def _unavailable(why: str):
    if os.environ.get("AIMOST_IT_PANEL") == "required":
        raise AssertionError(why)
    raise unittest.SkipTest(why)


@requires_mattermost
class Panel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.conn = {"NAME": "it", "URL": IT["AIMOST_IT_URL"], "TEAM": IT["AIMOST_IT_TEAM"]}
        cls.owner = IT["AIMOST_IT_TOKEN_OWNER"]
        cls.colleague = IT["AIMOST_IT_TOKEN_COLLEAGUE"]
        cls.bot = IT["AIMOST_IT_BOT_DEPLOYER"]
        cls.bot_id = IT["AIMOST_IT_BOT_ID_DEPLOYER"]
        cls.edge_id = IT["AIMOST_IT_EDGE_BOT_ID"]
        if not BUNDLE.is_file():
            _unavailable(f"no plugin bundle ({BUNDLE}): run mattermost-plugin/build.sh")
        ps = (mm.api(cls.conn, "GET", "/config", token=cls.owner) or {}).get("PluginSettings") or {}
        if not (ps.get("Enable") and ps.get("EnableUploads")):
            _unavailable("the stand has plugin uploads off: recreate it (tests/integration/down.sh, up.sh)")
        cls.upload()
        mm.api(cls.conn, "PUT", "/config/patch", {"PluginSettings": {"Plugins": {PLUGIN: {
            "edgeaccount": IT.get("AIMOST_IT_EDGE_LOGIN", "edge"), "propsprefix": "aimost", "backfilldays": 14}}}},
            token=cls.owner)
        cls.enable()
        cls.dm = mm.api(cls.conn, "POST", "/channels/direct", [cls.bot_id, IT["AIMOST_IT_USER_ID_OWNER"]],
                        token=cls.owner)["id"]
        cls.channel = mm.api(cls.conn, "POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"],
                                                             "name": "panel-" + uuid.uuid4().hex[:10],
                                                             "display_name": "panel", "type": "O"},
                             token=cls.owner)["id"]
        for uid in (IT["AIMOST_IT_USER_ID_COLLEAGUE"], cls.bot_id):
            mm.api(cls.conn, "POST", f"/channels/{cls.channel}/members", {"user_id": uid}, token=cls.owner)

    @classmethod
    def tearDownClass(cls):
        try:
            mm.api(cls.conn, "DELETE", f"/plugins/{PLUGIN}", token=cls.owner)   # the stand is shared: leave it as found
        except Exception:
            pass

    @classmethod
    def upload(cls):
        b = uuid.uuid4().hex
        body = (f"--{b}\r\nContent-Disposition: form-data; name=\"force\"\r\n\r\ntrue\r\n"
                f"--{b}\r\nContent-Disposition: form-data; name=\"plugin\"; filename=\"{BUNDLE.name}\"\r\n"
                f"Content-Type: application/gzip\r\n\r\n").encode() + BUNDLE.read_bytes() + f"\r\n--{b}--\r\n".encode()
        code, out = mm.raw(cls.conn, "POST", "/api/v4/plugins", body, f"multipart/form-data; boundary={b}", cls.owner, 60)
        if code not in (200, 201):
            _unavailable(f"the server refused the bundle: {code} {out[:300]!r}")

    @classmethod
    def enable(cls):
        mm.api(cls.conn, "POST", f"/plugins/{PLUGIN}/enable", token=cls.owner)
        deadline = time.time() + 30
        while time.time() < deadline:
            code, _ = mm.raw(cls.conn, "GET", f"/plugins/{PLUGIN}/api/waiting", None, "", cls.owner, 5)
            if code == 200:
                return
            time.sleep(0.5)
        raise AssertionError("the plugin's route never answered")

    @classmethod
    def disable(cls):
        mm.api(cls.conn, "POST", f"/plugins/{PLUGIN}/disable", token=cls.owner)

    # ── helpers ──────────────────────────────────────────────────────────────────────────────────────────────────────
    def call(self, method, path, body=None, token=None):
        return mm.api(self.conn, method, path, body, token=token or self.bot)

    def waiting(self, token):
        code, out = mm.raw(self.conn, "GET", f"/plugins/{PLUGIN}/api/waiting", None, "", token, 10)
        self.assertEqual(code, 200, out[:300])
        return json.loads(out)

    def ids(self, token):
        return [e["post_id"] for e in self.waiting(token)]

    def until(self, token, cond, what):
        deadline, got = time.time() + WAIT_S, None
        while time.time() < deadline:
            got = self.waiting(token)
            if cond([e["post_id"] for e in got]):
                return got
            time.sleep(0.3)
        self.fail(f"{what}: the list stayed {[e['post_id'] for e in got or []]}")

    def ask(self, channel, to=("owner",), parts=None):
        spec = {"context": "deploy?", "to": list(to),
                "parts": parts or [{"title": "now?", "text": "restart the api", "options": ["yes", "no"]}]}
        payload = {"kind": "ask", "q": "ask-" + uuid.uuid4().hex[:8], "spec": spec, "to": list(to), "mention": [],
                   "ask_button": False}
        card = cardreq.ask(lambda m, p, b=None: self.call(m, p, b), self.conn, self.edge_id, self.bot_id, channel,
                           payload, props={"agent": "deployer"})
        return card["id"]

    def press(self, card_id, action_id, token):
        return self.call("POST", f"/posts/{card_id}/actions/{action_id}", {}, token=token)

    # ── panel spec ───────────────────────────────────────────────────────────────────────────────────────────────────
    def test_an_open_question_is_listed(self):
        card = self.ask(self.dm)
        got = self.until(self.owner, lambda ids: card in ids, "the question to owner is listed")
        (e,) = [x for x in got if x["post_id"] == card]
        self.assertEqual((e["agent"], e["kind"], e["channel_id"]), ("deployer", "ask", self.dm))
        buttons = [b["name"] for att in e["attachments"] for b in att["buttons"]]
        self.assertIn("yes", buttons)
        self.assertNotIn("csig", json.dumps(got), "the buttons' hidden context stays on the server")

    def test_only_own_cards(self):
        mine = self.ask(self.channel, to=("owner",))
        theirs = self.ask(self.channel, to=("colleague",))
        self.until(self.colleague, lambda ids: theirs in ids and mine not in ids, "colleague sees only theirs")
        self.until(self.owner, lambda ids: mine in ids and theirs not in ids, "owner sees only theirs")

    def test_an_answer_removes_the_card(self):
        card = self.ask(self.channel)
        self.until(self.owner, lambda ids: card in ids, "listed")
        self.press(card, "p1o1", self.owner)                   # the button in the thread
        self.until(self.owner, lambda ids: card not in ids, "an answered question leaves the panel")

    def test_a_press_from_the_panel_is_recorded(self):
        card = self.ask(self.dm)
        got = self.until(self.owner, lambda ids: card in ids, "listed")
        (e,) = [x for x in got if x["post_id"] == card]
        first = e["attachments"][0]["buttons"][0]
        self.press(card, first["id"], self.owner)               # what the panel sends: the button's own id
        post = self.call("GET", f"/posts/{card}")
        ans = post["props"]["aimost_answers"]["1"]
        self.assertEqual((ans["option"], ans["by"]), (1, "owner"))
        th = self.call("GET", f"/posts/{card}/thread")
        self.assertTrue([x for x in th["posts"].values() if (x.get("props") or {}).get(attest.PRESS)],
                        "the edge recorded the press")
        self.until(self.owner, lambda ids: card not in ids, "the answered question leaves the panel")

    def test_choices_keep_the_card(self):
        card = self.ask(self.dm, parts=[{"title": "now?", "text": "", "options": ["yes", "no"]},
                                        {"title": "notify?", "text": "", "options": ["yes", "no"]}])
        self.until(self.owner, lambda ids: card in ids, "listed")
        self.press(card, "p1o1", self.owner)
        self.press(card, "p2o2", self.owner)
        deadline = time.time() + WAIT_S
        while time.time() < deadline:
            (e,) = [x for x in self.waiting(self.owner) if x["post_id"] == card]
            if "send" in [b["id"] for att in e["attachments"] for b in att["buttons"]]:
                break
            time.sleep(0.3)
        else:
            self.fail("the entry never showed the send button of the redrawn card")
        self.press(card, "send", self.owner)
        self.until(self.owner, lambda ids: card not in ids, "sent answers close the question")

    def test_a_confirmation_is_listed_for_its_addressee(self):
        """A confirmation's addressees live in its buttons' context, which the server strips from what a post hook gets:
        the card drawn through the real edge is listed for owner, not for colleague, and leaves on ❌."""
        cid = uuid.uuid4().hex[:8]
        body = {"kind": "confirm", "id": cid, "spec": dict(SPEC, do="restart api " + cid), "cards": [], "to": ["owner"],
                "mention": [], "ask_button": False}
        card = cardreq.ask(lambda m, p, b=None: self.call(m, p, b), self.conn, self.edge_id, self.bot_id, self.channel,
                           body, props={"agent": "deployer"})["id"]
        got = self.until(self.owner, lambda ids: card in ids, "the confirmation is listed for owner")
        (e,) = [x for x in got if x["post_id"] == card]
        self.assertEqual(e["kind"], "confirm")
        self.assertNotIn(card, self.ids(self.colleague))
        self.press(card, "no", self.owner)
        self.until(self.owner, lambda ids: card not in ids, "an answered confirmation leaves the panel")

    def test_a_bot_post_is_not_a_card(self):
        fake = self.call("POST", "/posts", {"channel_id": self.dm, "message": "❓ restart?", "props": {
            attest.CARD: {"kind": "ask", "q": "ask-1", "requester": self.bot_id, "agent": "deployer"},
            "aimost_ask": {"to": ["owner"], "parts": [{"title": "x", "options": ["a"]}]}}})["id"]
        real = self.ask(self.dm)                               # after the imitation: once it is listed, the fake had its turn
        got = self.until(self.owner, lambda ids: real in ids, "the real card is listed")
        self.assertNotIn(fake, [e["post_id"] for e in got])

    def test_an_older_card_is_backfilled(self):
        self.disable()
        try:
            card = self.ask(self.dm)                           # no hook sees it
        finally:
            self.enable()
        self.until(self.owner, lambda ids: card in ids, "a card from before the activation is listed")


if __name__ == "__main__":
    unittest.main()
