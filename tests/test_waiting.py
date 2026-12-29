"""Question upkeep on the bridge side (questions spec): answers from the edge's marks, "Waiting for you", reminders,
snoozes, "not relevant", discussions, deadlines, backfill, answer sinks.

Real presses go through the disposable Mattermost and the test world's edge (`tests/integration/edge-up.sh`); marks the
edge cannot be made to write (a free-text dialog, a forged author) are written straight into props.
"""

from __future__ import annotations

import json
import os
import time
import unittest
import uuid
from unittest import mock

from attested import ChatWorld
from helpers import IsolatedTest
import itedge
from itenv import IT, requires_mattermost

from aimost import askstore, attest, cli_api, confirm, inbox, plugins, questions, trace, waiting
from aimost import mattermost as mm
from aimost import post as postmod

def _edge_up() -> bool:
    import urllib.request
    try:
        with urllib.request.urlopen(IT["AIMOST_IT_EDGE_URL"] + "/version", timeout=2):
            return True
    except Exception:
        return False


requires_edge = unittest.skipUnless(IT.get("AIMOST_IT_EDGE_URL") and _edge_up(), "the test world's edge is not running")


class Offline(IsolatedTest):
    def test_age(self):
        self.assertEqual(waiting.age(0, 59 * 60000), "59 min")
        self.assertEqual(waiting.age(0, 3 * 3600000), "3 h")
        self.assertEqual(waiting.age(0, 72 * 3600000), "3 d")

    def test_pin_sections_and_unique_action_ids(self):
        class C:
            c = {"OWNER": "boss", "EDGE_PUBLIC": "edge:1", "EDGE_SECRET": "s"}
        now = 10 * 3600000
        rows = [{"blocking": True, "at": 0, "who": "a", "title": "deploy?", "link": "L1", "q": "ask-1", "asker": "a",
                 "key": "ask-1", "section": waiting.CHAT_SECTION},
                {"blocking": False, "at": 0, "who": "tracker", "title": "T-1 done?", "link": "", "key": "tracker:T-1",
                 "section": "tracker"},
                {"blocking": False, "at": 1, "who": "b", "title": "merge?", "link": "L2", "q": "ask-2", "asker": "b",
                 "key": "ask-2", "section": waiting.CHAT_SECTION}]
        later = [{"who": "c", "title": "old", "key": "ask-9"}]
        msg, atts = waiting.render_pin(C, rows, later, now)
        self.assertTrue(msg.startswith("📋 Waiting for you — 3\n**Chat questions — 2**\n- 🔴 a · deploy? · waiting 10 h"))
        self.assertIn("**tracker — 1**\n- tracker · T-1 done?", msg)
        self.assertIn("💤 snoozed: 1", msg)
        ids = [a["id"] for att in atts for a in att["actions"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual([a["name"] for a in atts[1]["actions"]], ["snooze…"], "a sink line has no 'not relevant'")
        back = atts[-1]["actions"][0]
        self.assertEqual(back["options"][0]["value"], "back:ask-9")
        ctx = atts[0]["actions"][0]["integration"]["context"]
        self.assertEqual((ctx["kind"], ctx["q"], ctx["to"], ctx["secret"]), ("waiting-drop", "ask-1", ["boss"], "s"))
        self.assertEqual(waiting.render_pin(C, [], [], now)[0].splitlines()[0], "📋 Waiting for you — nothing ✅")


class Sink:
    def __init__(self, refuse=False):
        self.calls, self.refuse = [], refuse

    def answer(self, conn, q, part, a, title, ref=None):
        self.calls.append((q, part, a.get("option"), title) + ((ref,) if ref is not None else ()))
        if self.refuse:
            raise waiting.SinkRefused("item is closed")
        return "recorded"

    def rows(self, conn):
        return [{"key": "T-7", "title": "close T-7?", "at": 1}]


@requires_mattermost
class Real(IsolatedTest):
    def setUp(self):
        super().setUp()
        os.environ["AIMOST_WAITING_EVERY_S"] = "0"
        self.addCleanup(os.environ.pop, "AIMOST_WAITING_EVERY_S", None)
        self.addCleanup(waiting._ctx.clear)
        saved = dict(plugins.ANSWER_SINKS)       # tests register under the built-in's name, which is on everywhere
        self.addCleanup(lambda: (plugins.ANSWER_SINKS.clear(), plugins.ANSWER_SINKS.update(saved)))
        self.conn0 = {"NAME": "it", "URL": IT["AIMOST_IT_URL"]}
        u = uuid.uuid4().hex[:6]
        self.asker, self.pinner = "wa" + u, "wp" + u
        self.bot_ids, self.toks = {}, {}
        cfg = self.tmp / "config"
        (cfg / "bots" / "it").mkdir(parents=True)
        (cfg / "connections").mkdir(parents=True)
        for role in (self.asker, self.pinner):
            b = self.owner("POST", "/bots", {"username": role, "display_name": role})
            self.bot_ids[role] = b["user_id"]
            self.toks[role] = self.owner("POST", f"/users/{b['user_id']}/tokens", {"description": "it"})["token"]
            self.owner("POST", f"/teams/{IT['AIMOST_IT_TEAM_ID']}/members",
                       {"team_id": IT["AIMOST_IT_TEAM_ID"], "user_id": b["user_id"]})
            (cfg / "bots" / "it" / role).write_text(self.toks[role])
        self.env_file = cfg / "connections" / "it.env"
        self.write_env()

    def tearDown(self):
        for bid in self.bot_ids.values():
            try:
                self.owner("POST", f"/bots/{bid}/disable")
            except mm.HTTPError:
                pass
        super().tearDown()

    def write_env(self, extra="", pin=True, digest=""):
        self.env_file.write_text(
            f"URL={IT['AIMOST_IT_URL']}\nTEAM={IT['AIMOST_IT_TEAM']}\nOWNER=owner\nSESSIONS={self.asker},{self.pinner}\n"
            + (f"WAITING_POST={self.pinner}\n" if pin else "") + f"WAITING_DIGEST_AT={digest}\nEDGE_PUBLIC={IT.get('AIMOST_IT_EDGE_PUBLIC', 'edge:1')}\n"
            f"EDGE_SECRET={IT.get('AIMOST_IT_EDGE_SECRET', 's')}\nEDGE_ACCOUNT={IT.get('AIMOST_IT_EDGE_LOGIN', 'edge')}\n" + extra)
        waiting._ctx.clear()

    @property
    def conn(self):
        from aimost import connections
        return connections.connections()["it"]

    def owner(self, method, path, body=None):
        return mm.api(self.conn0, method, path, body, token=IT["AIMOST_IT_TOKEN_OWNER"])

    def as_bot(self, method, path, body=None, role=None):
        return mm.api(self.conn0, method, path, body, token=self.toks[role or self.asker])

    def ask(self, title="deploy now?", channel="dm", to="", blocking=False, ttl=None, sink="", ref=""):
        out = postmod.Poster(self.asker, via="it", warn=lambda m: None).ask(
            {"context": "", "parts": [{"title": title, "text": "", "options": ["yes", "no"]}]},
            channel=channel, to=to, blocking=blocking, ttl=ttl, sink=sink, ref=ref)
        pid = out[0].split("post ")[1].split(")")[0]
        q = out[1].split()[1]
        return q, pid

    def post(self, pid):
        return self.owner("GET", f"/posts/{pid}")

    def mark(self, pid, key, value):
        """Write a mark the way the edge would — the post's author (the asking bot) patches its props — and, as the edge
        account, the record of the press behind it in the post's thread (only that counts)."""
        p = self.post(pid)
        props = dict(p["props"])
        props[key] = value
        itedge.records_for_mark(self.conn0, pid, key, value)
        self.owner("PUT", f"/posts/{pid}/patch", {"props": props})      # the edge's write; a bot may not patch a card
        return self.post(pid)

    def claim(self, pid, key, value):
        """The same mark with no record behind it: what a session does to its own post."""
        p = self.post(pid)
        self.owner("PUT", f"/posts/{pid}/patch", {"props": dict(p["props"], **{key: value})})   # no record behind it
        return self.post(pid)

    def dm_id(self):
        return self.as_bot("POST", "/channels/direct", [self.bot_ids[self.asker], IT["AIMOST_IT_USER_ID_OWNER"]])["id"]

    def events(self, role=None):
        return [e for _, e in inbox.Inbox(role or self.asker).unread(ack=True)]

    def pin(self):
        st = json.loads((self.tmp / "state" / "link" / "it.waiting.json").read_text())
        return self.post(st["post"])

    # ── answers ───────────────────────────────────────────────────────────────────────────────────────────────────
    @requires_edge
    def test_button_answer_reaches_the_session_once(self):
        q, pid = self.ask()
        self.owner("POST", f"/posts/{pid}/actions/p1o1", {})
        p = self.post(pid)
        waiting.on_post(self.conn, p)
        waiting.on_post(self.conn, p)
        ev = self.events()
        self.assertEqual(len(ev), 1)
        self.assertEqual((ev[0]["kind"], ev[0]["role"], ev[0]["from"], ev[0]["via"]), ("answer", "owner", "owner", "it"))
        self.assertEqual(ev[0]["text"], f"answer to {q} item 1 «deploy now?»: yes")
        self.assertEqual(askstore.asks(self.asker)[q]["state"], "answered")

    def test_free_text_answer_carries_the_retell_demand(self):
        q, pid = self.ask()
        p = self.mark(pid, "aimost_answers", {"1": {"text": "only after 18:00", "by": "owner",
                                                   "user_id": IT["AIMOST_IT_USER_ID_OWNER"], "at": int(time.time() * 1000)}})
        waiting.on_post(self.conn, p)
        ev = self.events()
        self.assertIn("only after 18:00", ev[0]["text"])
        self.assertIn(inbox.FREE_TEXT_MARK, ev[0]["text"])

    def test_who_may_answer(self):
        q, pid = self.ask()
        at = int(time.time() * 1000)
        p = self.mark(pid, "aimost_answers", {"1": {"option": 1, "by": "colleague",
                                                   "user_id": IT["AIMOST_IT_USER_ID_COLLEAGUE"], "at": at}})
        waiting.on_post(self.conn, p)
        self.assertEqual(self.events(), [], "not an addressee")
        # the same marks on someone else's post (a forged author) are ignored
        forged = self.owner("POST", "/posts", {"channel_id": p["channel_id"], "message": "x", "props": {
            "aimost_question": q, "agent": self.asker, "aimost_ask": p["props"]["aimost_ask"],
            "aimost_answers": {"1": {"option": 1, "by": "owner", "user_id": IT["AIMOST_IT_USER_ID_OWNER"], "at": at}}}})
        waiting.on_post(self.conn, forged)
        self.assertEqual(self.events(), [])
        # a co-owner of the role counts
        self.write_env(f"CO_OWNERS={self.asker}:colleague\n")
        waiting.on_post(self.conn, self.post(pid))
        self.assertEqual([e["role"] for e in self.events()], ["owner"])

    def test_answer_after_cancel_does_not_count(self):
        q, pid = self.ask()
        postmod.Poster(self.asker, via="it", warn=lambda m: None).cancel(q, "moot")
        p = self.mark(pid, "aimost_answers", {"1": {"option": 1, "by": "owner", "user_id": IT["AIMOST_IT_USER_ID_OWNER"],
                                                   "at": int(time.time() * 1000) + 1000}})
        waiting.on_post(self.conn, p)
        self.assertEqual(self.events(), [])

    # ── the pin ───────────────────────────────────────────────────────────────────────────────────────────────────
    @requires_edge
    def test_pin_drop_and_snooze(self):
        q1, p1 = self.ask("merge?")
        q2, p2 = self.ask("deploy?", blocking=True)
        now = time.time()
        waiting.tick(self.conn, now)
        pin = self.pin()
        self.assertTrue(pin.get("is_pinned"))
        lines = pin["message"].splitlines()
        self.assertEqual(lines[0], "📋 Waiting for you — 2")
        self.assertEqual(lines[1], "**Chat questions — 2**")
        self.assertTrue(lines[2].startswith(f"- 🔴 {self.asker} · deploy?"), lines)
        # "not relevant" on the 🔴 line (row 0), pressed by the owner through the edge
        self.owner("POST", f"/posts/{pin['id']}/actions/drop0", {})
        waiting.on_post(self.conn, self.post(pin["id"]))     # the bridge sees the pin's edit
        waiting.tick(self.conn, now + 1)
        self.assertTrue(self.post(p2)["message"].startswith("⏹ Question cancelled: dropped by @owner from Waiting for you"))
        self.assertEqual(askstore.asks(self.asker)[q2]["state"], "cancelled")
        ev = self.events()
        self.assertEqual([e["kind"] for e in ev], ["cancelled"])
        pin = self.pin()
        self.assertTrue(pin["message"].startswith("📋 Waiting for you — 1"))
        self.assertNotIn("aimost_waiting_drop", pin["props"], "the redraw cleared the processed mark")
        # snooze the remaining line for a day
        self.owner("POST", f"/posts/{pin['id']}/actions/snooze0", {"selected_option": "1d"})
        waiting.on_post(self.conn, self.post(pin["id"]))
        waiting.tick(self.conn, now + 2)
        pin = self.pin()
        self.assertTrue(pin["message"].startswith("📋 Waiting for you — nothing ✅"), pin["message"])
        self.assertIn("💤 snoozed: 1", pin["message"])
        self.assertEqual([e["kind"] for e in self.events()], ["snoozed"])
        self.assertIn(q1, askstore.snoozes("it"))
        # a day later the line is back
        waiting.tick(self.conn, now + 86400 + 60)
        self.assertTrue(self.pin()["message"].startswith("📋 Waiting for you — 1"))

    def test_snooze_by_someone_else_and_back(self):
        q, pid = self.ask()
        waiting.tick(self.conn)
        pin = self.pin()
        ctx = waiting.context(self.conn)
        at = int(time.time() * 1000)
        def press(user, value, name, when):
            m = {name: {"value": value, "asker": self.asker, "user_id": user, "at": when}}
            itedge.records_for_mark(self.conn0, pin["id"], "aimost_waiting_snooze", m)
            return m
        pin["props"]["aimost_waiting_snooze"] = press(IT["AIMOST_IT_USER_ID_COLLEAGUE"], "forever", q, at)
        waiting.on_waiting_snooze(ctx, pin, self.pinner)
        self.assertEqual(askstore.snoozes("it"), {}, "only the owner snoozes")
        pin["props"]["aimost_waiting_snooze"] = press(IT["AIMOST_IT_USER_ID_OWNER"], "forever", q, at + 1)
        waiting.on_waiting_snooze(ctx, pin, self.pinner)
        waiting.on_waiting_snooze(ctx, pin, self.pinner)
        self.assertIsNone(askstore.snoozes("it", now_ms=at + 40 * 86400000)[q]["until"])
        self.assertEqual(len(self.events()), 1, "a mark is applied once")
        pin["props"]["aimost_waiting_snooze"] = press(IT["AIMOST_IT_USER_ID_OWNER"], "back:" + q, "", at + 5)
        waiting.on_waiting_snooze(ctx, pin, self.pinner)
        self.assertEqual(askstore.snoozes("it"), {})

    def test_redraw_does_not_lose_a_mark(self):
        """A press the bridge has not handled yet is applied before the redraw: a patch replaces props whole."""
        q1, _ = self.ask("first?")
        now = time.time()
        waiting.tick(self.conn, now)
        pin = self.pin()
        props = dict(pin["props"], aimost_waiting_snooze={q1: {"value": "7d", "asker": self.asker,
                                                              "user_id": IT["AIMOST_IT_USER_ID_OWNER"],
                                                              "at": int(now * 1000)}})
        itedge.records_for_mark(self.conn0, pin["id"], "aimost_waiting_snooze", props["aimost_waiting_snooze"])
        self.as_bot("PUT", f"/posts/{pin['id']}/patch", {"props": props}, role=self.pinner)
        self.ask("second?")                                  # the contents change — a redraw is due
        waiting.tick(self.conn, now + 1)
        msg = self.pin()["message"]
        self.assertIn("second?", msg)
        self.assertNotIn("first?", msg)
        self.assertIn("💤 snoozed: 1", msg)

    def test_pin_marks_only_on_the_pin(self):
        q, pid = self.ask()
        p = self.mark(pid, "aimost_waiting_drop", {q: {"asker": self.asker, "user_id": IT["AIMOST_IT_USER_ID_OWNER"],
                                                      "at": 1}})
        waiting.on_post(self.conn, p)
        self.assertEqual(askstore.asks(self.asker)[q]["state"], "open")

    def test_off_without_waiting_post(self):
        self.write_env(pin=False)
        self.ask()
        waiting.tick(self.conn)
        self.assertFalse((self.tmp / "state" / "link" / "it.waiting.json").exists())

    def test_rows_blocking_on_top_then_oldest(self):
        self.ask("first?")
        self.ask("second?")
        self.ask("urgent?", blocking=True)
        self.ask("to someone else?", channel="dm:colleague")
        rows = waiting.waiting_rows(waiting.context(self.conn))
        self.assertEqual([r["title"] for r in rows], ["urgent?", "first?", "second?"])

    # ── reminders ─────────────────────────────────────────────────────────────────────────────────────────────────
    def reminders(self):
        dm = self.as_bot("POST", "/channels/direct", [self.bot_ids[self.pinner], IT["AIMOST_IT_USER_ID_OWNER"]],
                         role=self.pinner)["id"]
        r = self.owner("GET", f"/channels/{dm}/posts")
        return [r["posts"][i] for i in r["order"]
                if (r["posts"][i].get("props") or {}).get("aimost_remind") or r["posts"][i]["props"].get("aimost_digest")]

    def test_blocking_question_reminders(self):
        q, _ = self.ask("deploy?", blocking=True)
        self.ask("lunch?")
        t0 = time.time()
        waiting.waiting_remind(waiting.context(self.conn), t0 + 30 * 60)
        self.assertEqual(self.reminders(), [], "before an hour — nothing")
        waiting.waiting_remind(waiting.context(self.conn), t0 + 65 * 60)
        waiting.waiting_remind(waiting.context(self.conn), t0 + 120 * 60)
        rem = self.reminders()
        self.assertEqual(len(rem), 1)
        self.assertIn("⏰ Waiting for an answer, work stops without it: 🔴", rem[0]["message"])
        self.assertEqual(rem[0]["props"]["aimost_remind"], q)
        waiting.waiting_remind(waiting.context(self.conn), t0 + 190 * 60)
        self.assertEqual(len(self.reminders()), 2)

    def test_digest_once_per_slot_and_none_when_empty(self):
        # the slot is “now − 1 min” taken by the same injected time and never earlier than today's midnight:
        # by the real clock “now − 1 min” lands on yesterday right after midnight UTC, and “yesterday 23:59”
        # is not a window of today — both main and #55 tripped on that on 02.12
        now = time.time() + 30
        mid = time.mktime(time.localtime(now)[:3] + (0, 0, 0, 0, 0, -1))
        slot = time.strftime("%H:%M", time.localtime(max(mid, now - 60)))
        self.write_env(digest=slot)
        waiting.waiting_remind(waiting.context(self.conn), now)
        self.assertEqual(self.reminders(), [], "nothing waiting — no digest")
        (self.tmp / "state" / "link" / "it.remind.json").unlink()
        self.ask("a?")
        self.ask("b?", blocking=True)
        waiting.waiting_remind(waiting.context(self.conn), now)
        waiting.waiting_remind(waiting.context(self.conn), now)
        rem = self.reminders()
        self.assertEqual(len(rem), 1)
        self.assertTrue(rem[0]["message"].startswith("📋 Digest: 2 waiting, 1 of them 🔴"), rem[0]["message"])

    # ── deadlines and backfill ────────────────────────────────────────────────────────────────────────────────────
    def test_ttl_cancels_at_the_deadline(self):
        q, pid = self.ask(ttl=1)
        ctx = waiting.context(self.conn)
        waiting.expire_asks(ctx, time.time() * 1000 + 30 * 60000)
        self.assertEqual(askstore.asks(self.asker)[q]["state"], "open")
        waiting.expire_asks(ctx, time.time() * 1000 + 61 * 60000)
        self.assertTrue(self.post(pid)["message"].startswith("⏹ Question cancelled: deadline 1 h passed"))
        self.assertEqual(askstore.asks(self.asker)[q]["state"], "cancelled")

    def test_backfill(self):
        q, pid = self.ask("asked long ago?")
        (askstore.asks_dir() / f"{self.asker}.jsonl").unlink()
        self.assertEqual(waiting.backfill(self.conn, days=1), 1)
        rec = askstore.asks(self.asker)[q]
        self.assertEqual((rec["post"], rec["to"], rec["state"], rec["title"]), (pid, ["owner"], "open", "asked long ago?"))
        self.assertEqual(waiting.backfill(self.conn, days=1), 0)
        self.assertEqual(askstore.snoozes("it"), {})
        (askstore.asks_dir() / f"{self.asker}.jsonl").unlink()
        self.write_env("BACKFILL_SNOOZE_DAYS=0\n")
        time.sleep(0.01)
        self.assertEqual(waiting.backfill(self.conn, days=1), 1)
        self.assertIn(q, askstore.snoozes("it"), "older than the threshold — snoozed until I say")

    # ── discussions ───────────────────────────────────────────────────────────────────────────────────────────────
    def test_discussion_in_a_dm(self):
        name = "wd-" + uuid.uuid4().hex[:8]
        ch = self.owner("POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"], "name": name, "display_name": name,
                                              "type": "O"})
        for uid in (self.bot_ids[self.asker], IT["AIMOST_IT_USER_ID_COLLEAGUE"], IT["AIMOST_IT_USER_ID_OUTSIDER"]):
            self.owner("POST", f"/channels/{ch['id']}/members", {"user_id": uid})
        q, pid = self.ask("which region?", channel=name, to="colleague")
        # the marks the edge writes on a press (the press itself — tests/test_edge*.py)
        p = self.mark(pid, "aimost_discuss", {IT["AIMOST_IT_USER_ID_COLLEAGUE"]: {"at": 1, "by": "colleague"},
                                             IT["AIMOST_IT_USER_ID_OUTSIDER"]: {"at": 1, "by": "outsider"}})
        waiting.on_post(self.conn, p)
        waiting.on_post(self.conn, p)
        d = askstore.discussions("it")
        self.assertEqual([v["user"] for v in d.values()], ["colleague"], "one thread, not for a non-addressee")
        root = next(iter(d))
        self.assertTrue(self.post(root)["message"].startswith("💬 Discussion: which region? — [original post]("))
        th = self.owner("GET", f"/posts/{pid}/thread")
        self.assertIn("💬 discussion moved to DM with @colleague", [x["message"] for x in th["posts"].values()])
        ev = self.events()
        self.assertEqual((ev[0]["kind"], ev[0]["thread"], ev[0]["role"]), ("discuss", root, "person"))
        self.assertIn(f"--conclude {root}", ev[0]["text"])
        self.assertTrue(any(a.get("actions") and a["actions"][0]["id"] == "p1o1" for a in self.post(pid)["props"]["attachments"]),
                        "answer buttons stay live")

    # ── answer sinks ──────────────────────────────────────────────────────────────────────────────────────────────
    def test_sink_gets_only_the_owners_answer(self):
        sink = Sink()
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", sink)
        self.write_env(f"CO_OWNERS={self.asker}:colleague\n")
        q, pid = self.ask("close T-1?", sink="tracker")
        at = int(time.time() * 1000)
        p = self.mark(pid, "aimost_answers", {"1": {"option": 1, "by": "colleague",
                                                   "user_id": IT["AIMOST_IT_USER_ID_COLLEAGUE"], "at": at}})
        waiting.on_post(self.conn, p)
        self.assertEqual((sink.calls, self.events()), ([], []), "a co-owner's answer does not reach a sink")
        p = self.mark(pid, "aimost_answers", {"1": {"option": 2, "by": "owner",
                                                   "user_id": IT["AIMOST_IT_USER_ID_OWNER"], "at": at + 1}})
        waiting.on_post(self.conn, p)
        self.assertEqual(sink.calls, [(q, 1, 2, "close T-1?")])
        self.assertEqual(self.events()[0]["text"], f"answer to {q} item 1 «close T-1?» → tracker: recorded")
        # the sink's own open questions get their own section
        rows = waiting.waiting_rows(waiting.context(self.conn))
        self.assertIn(("tracker", "tracker:T-7"), [(r["section"], r["key"]) for r in rows])

    def test_sink_gets_its_own_question_id(self):
        sink = Sink()
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", sink)
        q, pid = self.ask("close T-3?", sink="tracker", ref="T-3")
        p = self.mark(pid, "aimost_answers", {"1": {"option": 1, "by": "owner", "user_id": IT["AIMOST_IT_USER_ID_OWNER"],
                                                   "at": int(time.time() * 1000)}})
        waiting.on_post(self.conn, p)
        self.assertEqual(sink.calls, [(q, 1, 1, "close T-3?", "T-3")])
        with self.assertRaises(postmod.PostError):
            self.ask("x?", sink="tracker", ref="two words")

    def test_a_question_an_earlier_version_posted_is_not_answered_any_more(self):
        """No role recorded it: the post's own properties name the sink and the asker, and a bot may write them."""
        sink = Sink()
        sink.claims = lambda q: q.startswith("T-")
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", sink)
        spec = {"context": "", "parts": [{"title": "close T-4?", "text": "", "options": ["yes", "no"]}]}
        p = self.as_bot("POST", "/posts", {"channel_id": self.dm_id(), "message": "close T-4?",
                                           "props": {"aimost_question": "T-4", "aimost_spec": spec, "agent": self.asker}})
        p = self.mark(p["id"], "aimost_answers", {"1": {"option": 2, "by": "owner", "user_id": IT["AIMOST_IT_USER_ID_OWNER"],
                                                       "at": int(time.time() * 1000)}})
        waiting.on_post(self.conn, p)
        self.assertEqual((sink.calls, self.events()), ([], []))

    def test_sink_supplies_its_buttons_and_its_plugin_marks_the_answer_done(self):
        sink = Sink()
        url = "/plugins/tracker/actions/answer"
        seen = []
        sink.buttons = lambda spec, n, conn=None: seen.append(conn["NAME"]) or [{"name": o, "integration": {"url": url, "context": {
            "v": 1, "q": spec["ref"], "part": n, "option": m}}} for m, o in enumerate(spec["parts"][n - 1]["options"], 1)]
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", sink)
        q, pid = self.ask("close T-9?", sink="tracker", ref="T-9")
        props = self.post(pid)["props"]
        self.assertEqual([(a["id"], a["name"]) for a in props["attachments"][0]["actions"]], [("p1s1", "yes"), ("p1s2", "no")],
                         "the sink's buttons only — no edge buttons, no own-answer button")
        self.assertEqual(seen, ["it"], "the sink gets the connection")
        acts = props["aimost_ask"]["parts"][0]["actions"]    # the server hides integration from readers; the spec keeps it
        self.assertEqual([(a["id"], a["name"], a["integration"]["url"], a["integration"]["context"]) for a in acts],
                         [("p1s1", "yes", url, {"v": 1, "q": "T-9", "part": 1, "option": 1}),
                          ("p1s2", "no", url, {"v": 1, "q": "T-9", "part": 1, "option": 2})],
                         "the sink's buttons only — no edge buttons, no own-answer button")
        # the sink's plugin took the press (its side checks rights) and merged the mark into the props
        p = self.mark(pid, "aimost_answers", {"1": {"option": 2, "by": "owner", "done": "tracker",
                                                   "user_id": IT["AIMOST_IT_USER_ID_OWNER"],
                                                   "at": int(time.time() * 1000)}})
        said = (200, json.dumps({"recorded": True, "user_id": IT["AIMOST_IT_USER_ID_OWNER"]}).encode())
        with mock.patch.object(cli_api, "call", lambda *a, **k: said):      # the plugin confirms over the server
            waiting.on_post(self.conn, p)
        self.assertEqual(sink.calls, [], "a done mark is not passed to the sink again")
        self.assertEqual([e["text"] for e in self.events()],
                         [f"answer to {q} item 1 «close T-9?» → tracker: no, recorded by tracker"])
        p = self.post(pid)
        self.assertTrue(p["message"].split("\n")[1].startswith("✅"), p["message"])
        self.assertNotIn("actions", p["props"]["attachments"][0], "drawn again: the answer instead of the buttons")
        self.assertEqual((p["props"]["aimost_question"], p["props"]["agent"]), (q, self.asker), "props kept")
        waiting.on_post(self.conn, p)
        self.assertEqual(self.events(), [], "once")
        self.assertEqual(askstore.asks(self.asker)[q]["state"], "answered")

    def test_a_sink_with_broken_buttons_refuses_the_question(self):
        sink = Sink()
        sink.buttons = lambda spec, n: [{"name": "yes"}]
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", sink)
        with self.assertRaises(questions.AskError):
            self.ask("close T-10?", sink="tracker", ref="T-10")

    def test_sink_refusal_is_posted(self):
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", Sink(refuse=True))
        q, pid = self.ask("close T-2?", sink="tracker")
        p = self.mark(pid, "aimost_answers", {"1": {"option": 1, "by": "owner", "user_id": IT["AIMOST_IT_USER_ID_OWNER"],
                                                   "at": int(time.time() * 1000)}})
        waiting.on_post(self.conn, p)
        self.assertEqual(self.events(), [])
        th = self.owner("GET", f"/posts/{pid}/thread")
        self.assertIn("⚠️ tracker refused: item is closed", [x["message"] for x in th["posts"].values()])


class Attested(ChatWorld, IsolatedTest):
    """(authority, delivery) an answer, a drop, a snooze or a discussion counts through the edge's record of the press, never
    through the properties of the post — those are the asking bot's to write."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer")
        self.start_edge()                      # a card is closed by the edge, on the bot's request
        saved = dict(plugins.ANSWER_SINKS)
        self.addCleanup(lambda: (plugins.ANSWER_SINKS.clear(), plugins.ANSWER_SINKS.update(saved)))

    def events(self):
        return [e for _, e in inbox.Inbox(self.role).unread(ack=True)]

    def claim_answer(self, pid, uid=None, option=1, **extra):
        uid = uid or self.ann
        return self.claim(pid, "aimost_answers", {"1": dict({"option": option, "by": self.chat.users[uid]["username"],
                                                             "user_id": uid, "at": int(time.time() * 1000)}, **extra)})

    def unattested(self):
        return [r for r in trace.read_all() if r["code"] == "not-routed"]

    # ── answers
    def test_a_bot_patched_answer_does_not_reach_the_inbox(self):
        pid = self.question()
        waiting.on_post(self.conn(), self.claim_answer(pid))
        self.assertEqual(self.events(), [])
        (r,) = self.unattested()
        self.assertEqual((r["data"]["rule"], r["post"], r["role"]), ("press-not-attested", pid, "deployer"))

    def test_the_edges_record_does(self):
        pid = self.question()
        self.press_record(pid, "answer", part="1", option=1)
        p = self.claim_answer(pid)
        waiting.on_post(self.conn(), p)
        waiting.on_post(self.conn(), p)
        (e,) = self.events()
        self.assertEqual((e["kind"], e["role"], e["from"], e["text"]), ("answer", "owner", "ann",
                                                                         f"answer to ask-1 item 1 «p1»: yes"))
        self.assertEqual(self.unattested(), [], "attested: nothing to report")

    def test_a_record_is_the_edges_to_write(self):
        pid = self.question()
        self.press_record(pid, "answer", author=self.rogue, part="1", option=1)      # another bot's post of the same shape
        self.press_record(pid, "answer", author=self.bot, part="1", option=1)        # the asking bot's own
        waiting.on_post(self.conn(), self.claim_answer(pid))
        self.assertEqual(self.events(), [])
        self.assertEqual(len(self.unattested()), 1)

    def test_a_record_names_the_user_not_the_claim(self):
        pid = self.question()
        self.press_record(pid, "answer", uid=self.eve, part="1", option=1)           # a stranger pressed; props say the owner
        waiting.on_post(self.conn(), self.claim_answer(pid, uid=self.ann))
        self.assertEqual(self.events(), [], "not an addressee")

    def test_one_report_per_post(self):
        pid = self.question()
        p = self.claim_answer(pid)
        for _ in range(3):
            waiting.on_post(self.conn(), p)
        self.assertEqual(len(self.unattested()), 1)

    def test_a_bot_adds_a_part_the_edge_has_no_record_of(self):
        pid = self.question(parts=2)
        self.press_record(pid, "answer", part="1", option=1)
        p = self.claim(pid, "aimost_answers", {"1": {"option": 1, "user_id": self.ann, "by": "ann", "at": 1},
                                               "2": {"option": 1, "user_id": self.ann, "by": "ann", "at": 2}})
        waiting.on_post(self.conn(), p)
        self.assertEqual([e["text"] for e in self.events()], ["answer to ask-1 item 1 «p1»: yes"])
        self.assertEqual(len(self.unattested()), 1, "item 2 has no record")

    # ── a plugin that took the press itself
    class Tracker:
        def answer(self, conn, q, part, a, title, ref=None):
            raise AssertionError("a done answer is not passed to the sink again")

    def sink_question(self):
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", self.Tracker())
        spec = {"sink": "tracker", "ref": "T-9", "parts": [{"title": "close?", "text": "", "options": ["yes", "no"]}]}
        return self.question(props={"aimost_ask": spec})

    def plugin_says(self, answer):
        calls = []

        def fake(role, via, method, path, data=None, timeout=10.0):
            calls.append((role, via, method, path))
            if isinstance(answer, Exception):
                raise answer
            return answer
        p = mock.patch.object(cli_api, "call", fake)
        p.start()
        self.addCleanup(p.stop)
        return calls

    def done_claim(self, pid):
        return self.claim(pid, "aimost_answers", {"1": {"option": 1, "by": "ann", "done": "tracker", "user_id": self.ann,
                                                        "at": int(time.time() * 1000)}})

    def test_a_done_mark_counts_when_the_plugin_confirms(self):
        pid = self.sink_question()
        calls = self.plugin_says((200, json.dumps({"recorded": True, "user_id": self.ann}).encode()))
        waiting.on_post(self.conn(), self.done_claim(pid))
        self.assertEqual([e["text"] for e in self.events()],
                         ["answer to ask-1 item 1 «close?» → tracker: yes, recorded by tracker"])
        self.assertEqual(calls, [("deployer", "t", "GET", f"/plugins/tracker/answer?post={pid}&part=1")])

    def test_a_done_mark_the_plugin_does_not_know_does_not_count(self):
        for answer in ((200, b'{"recorded": false}'), (404, b""), (500, b"boom"), (200, b"not json"),
                       (200, json.dumps({"recorded": True, "user_id": self.eve}).encode()),   # not an allowed user
                       OSError("timed out"), cli_api.Refused("plugin not listed")):
            with self.subTest(answer=str(answer)):
                pid = self.sink_question()
                self.plugin_says(answer)
                waiting.on_post(self.conn(), self.done_claim(pid))
                self.assertEqual(self.events(), [])

    def test_a_plugin_that_cannot_be_asked_is_told_apart_in_the_log(self):
        import contextlib
        import io
        for answer, needle in ((cli_api.Refused("plugin 'tracker' is not listed"), "the call is refused"),
                               (OSError("timed out"), "the call failed"),
                               (ValueError("Port could not be cast to integer value as 'abc'"), "the call failed"),
                               ((500, b"boom"), "HTTP 500"),
                               ((200, b"not json"), "not JSON")):
            with self.subTest(answer=str(answer)):
                pid = self.sink_question()
                self.plugin_says(answer)
                err = io.StringIO()
                with contextlib.redirect_stderr(err):
                    waiting.on_post(self.conn(), self.done_claim(pid))
                self.assertEqual(self.events(), [])
                self.assertIn(f"post {pid[:6]} part 1 cannot be checked", err.getvalue())
                self.assertIn(needle, err.getvalue())

    def test_a_hostile_plugin_name_stays_on_one_bounded_line(self):
        import contextlib
        import io
        pid = self.sink_question()
        self.plugin_says(cli_api.Refused("plugin 'evil' is not listed"))
        bad = "evil\nFAKE LOG LINE " + "x" * 5000
        p = self.claim(pid, "aimost_answers", {"1": {"option": 1, "by": "ann", "done": bad, "user_id": self.ann,
                                                     "at": int(time.time() * 1000)}})
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            waiting.on_post(self.conn(), p)
        lines = err.getvalue().splitlines()
        self.assertEqual(len(lines), 1, "one line, no second line a newline in the name would make")
        self.assertTrue(lines[0].startswith("aimost link: "))
        self.assertLess(len(lines[0]), 400, "the name and the reason are bounded")
        self.assertIn("cannot be checked", lines[0])

    def test_a_plugin_that_recorded_nothing_logs_nothing(self):
        import contextlib
        import io
        pid = self.sink_question()
        self.plugin_says((200, b'{"recorded": false}'))
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            waiting.on_post(self.conn(), self.done_claim(pid))
        self.assertEqual(self.events(), [])
        self.assertEqual(err.getvalue(), "", "the plugin answered; nothing failed to be checked")

    # ── the question's metadata is what the role itself asked, not what the post's properties say
    def test_the_asker_is_the_role_that_asked_not_the_props_agent(self):
        pid = self.question(props={"agent": "rogue"})
        self.press_record(pid, "answer", part="1", option=1)
        waiting.on_post(self.conn(), self.claim_answer(pid))
        self.assertEqual([e["kind"] for e in self.events()], ["answer"])
        self.assertEqual(inbox.Inbox("rogue").unread(), [], "the properties named another session")

    def test_a_post_nobody_asked_is_not_answered(self):
        pid = self.question(registry=False)
        self.press_record(pid, "answer", part="1", option=1)
        waiting.on_post(self.conn(), self.claim_answer(pid))
        self.assertEqual(self.events(), [])

    def test_a_question_id_of_another_post_is_not_answered(self):
        real = self.question()
        fake = self.chat.post(self.dm, self.rogue, "look", props={"agent": self.role, "aimost_question": "ask-1",
                                                                  "aimost_ask": {"parts": [{"title": "t", "options": ["a"]}]}})
        self.press_record(fake, "answer", part="1", option=1)
        waiting.on_post(self.conn(), self.claim(fake, "aimost_answers", {"1": {"option": 1, "user_id": self.ann, "by": "ann",
                                                                                "at": 1}}))
        self.assertEqual(self.events(), [], "ask-1 was asked in %s, not here" % real)

    def test_the_press_is_on_the_text_the_role_posted(self):
        pid = self.question()
        self.chat.posts[pid]["message"] = "deploy everything now?"          # replaced before the press, hash read after
        self.press_record(pid, "answer", part="1", option=1)
        waiting.on_post(self.conn(), self.claim_answer(pid))
        self.assertEqual(self.events(), [], "the edge read another text than the one the role recorded")

    def test_a_many_part_question_is_not_held_to_one_text(self):
        pid = self.question(parts=2)                                           # redrawn after each part: no single text
        self.chat.posts[pid]["message"] = "deploy? (1 of 2 answered)"
        self.press_record(pid, "answer", part="2", option=1)
        waiting.on_post(self.conn(), self.claim(pid, "aimost_answers", {"2": {"option": 1, "user_id": self.ann, "by": "ann", "at": 1}}))
        self.assertEqual(len(self.events()), 1)

    def test_a_sink_in_the_props_is_not_the_questions_sink(self):
        class Tracker:
            def answer(self, *a, **k):
                raise AssertionError("the question has no sink: nothing goes to one")
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", Tracker())
        spec = {"sink": "tracker", "ref": "T-1", "parts": [{"title": "close?", "text": "", "options": ["yes", "no"]}]}
        pid = self.question(props={"aimost_ask": spec, "_no_sink": True})
        self.chat.posts[pid]["props"].pop("_no_sink")
        self.press_record(pid, "answer", part="1", option=1)
        waiting.on_post(self.conn(), self.claim_answer(pid))
        self.assertEqual([e["text"] for e in self.events()], ["answer to ask-1 item 1 «close?»: yes"])

    # ── the pin and the discussion
    def pin(self):
        return self.chat.post(self.dm, self.rogue, "pin", props={"agent": "rogue", "aimost_waiting": 1})

    def ask_record(self, pid):
        askstore.ask_record(self.role, {"q": "ask-1", "post": pid, "via": "t", "thread": pid, "at": 1, "title": "p1",
                                        "to": ["ann"], "blocking": False, "state": "open"})

    def test_drop_snooze_and_discuss_written_by_a_bot_do_nothing(self):
        qp = self.question()
        self.ask_record(qp)
        pin = self.pin()
        now = int(time.time() * 1000)
        self.claim(pin, "aimost_waiting_drop", {"ask-1": {"asker": self.role, "user_id": self.ann, "at": now}})
        p = self.claim(pin, "aimost_waiting_snooze", {"ask-1": {"value": "forever", "asker": self.role,
                                                                "user_id": self.ann, "at": now}})
        waiting.on_post(self.conn(), dict(p, user_id=self.rogue))
        q = self.claim(qp, "aimost_discuss", {self.ann: {"at": now, "by": "ann"}})
        waiting.on_post(self.conn(), q)
        self.assertEqual(askstore.asks(self.role)["ask-1"]["state"], "open", "not dropped")
        self.assertEqual(askstore.snoozes("t"), {}, "not snoozed")
        self.assertEqual(self.events(), [], "no event of any kind")
        self.assertEqual([r["data"]["rule"] for r in self.unattested()], ["press-not-attested"] * 2)
        self.assertEqual(len([w for w in self.chat.writes if w[1] == "/channels/direct"]), 0, "no discussion thread")

    def test_the_edges_records_drop_snooze_and_discuss(self):
        qp = self.question()
        self.ask_record(qp)
        pin = self.pin()
        now = int(time.time() * 1000)
        self.press_record(pin, "waiting-drop", q="ask-1", asker=self.role)
        p = self.claim(pin, "aimost_waiting_drop", {"ask-1": {"asker": self.role, "user_id": self.ann, "at": now}})
        waiting.on_post(self.conn(), dict(p, user_id=self.rogue))
        self.assertEqual(askstore.asks(self.role)["ask-1"]["state"], "cancelled")
        self.assertEqual([e["kind"] for e in self.events()], ["cancelled"])
        qp2 = self.question()
        self.chat.posts[qp2]["props"]["aimost_question"] = "ask-2"
        askstore.ask_record(self.role, {"q": "ask-2", "post": qp2, "via": "t", "thread": qp2, "at": 1, "title": "p2",
                                        "to": ["ann"], "blocking": False, "state": "open"})
        pin2 = self.pin()
        self.press_record(pin2, "waiting-snooze", key="ask-2", value="forever", asker=self.role)
        p = self.claim(pin2, "aimost_waiting_snooze", {"ask-2": {"value": "forever", "asker": self.role,
                                                                 "user_id": self.ann, "at": now}})
        waiting.on_post(self.conn(), dict(p, user_id=self.rogue))
        self.assertIn("ask-2", askstore.snoozes("t"))
        self.assertEqual([e["kind"] for e in self.events()], ["snoozed"])
        self.press_record(qp2, "discuss")
        q = self.claim(qp2, "aimost_discuss", {self.ann: {"at": now, "by": "ann"}})
        waiting.on_post(self.conn(), q)
        self.assertEqual([e["kind"] for e in self.events()], ["discuss"])


class EdgeCard(ChatWorld, IsolatedTest):
    """(questions: "A question card is published by the edge") an answer counts only on the edge's card whose requester is the
    asking bot; the edge redraws and closes its own card on the bridge's request."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")
        saved = dict(plugins.ANSWER_SINKS)
        self.addCleanup(lambda: (plugins.ANSWER_SINKS.clear(), plugins.ANSWER_SINKS.update(saved)))

    def events(self):
        return [e for _, e in inbox.Inbox(self.role).unread(ack=True)]

    def seen(self, pid, mark=None):
        """The bridge sees a new version of the card: the edge's marks are in its props next to its records."""
        if mark:
            self.claim(pid, *mark)
        waiting.on_post(self.conn(), json.loads(json.dumps(self.chat.posts[pid])))

    ANSWER = ("aimost_answers", {"1": {"option": 1, "by": "ann", "user_id": "x", "at": 1}})

    def test_a_bot_drawn_question_is_not_answered(self):
        pid = self.question()                                    # the role's bot drew it itself
        self.press_record(pid, "answer", part="1", option=1)
        self.seen(pid)
        self.assertEqual(self.events(), [], "a press on a card a bot drew never reaches the inbox")

    def test_an_edge_card_is_answered(self):
        pid = self.question(card=True)
        self.press_record(pid, "answer", part="1", option=1)
        self.seen(pid, self.ANSWER)
        (e,) = self.events()
        self.assertEqual((e["kind"], e["from"], e["text"]), ("answer", "ann", "answer to ask-1 item 1 «p1»: yes"))

    def test_a_card_of_another_requester_is_not_the_roles(self):
        pid = self.question(card=True)
        self.chat.posts[pid]["props"]["aimost_card"]["requester"] = self.rogue
        self.press_record(pid, "answer", part="1", option=1)
        self.seen(pid)
        self.assertEqual(self.events(), [])

    def test_two_parts_on_the_edge_card(self):
        pid = self.question(parts=2, card=True)
        self.press_record(pid, "answer", part="1", option=1)
        self.press_record(pid, "answer", part="2", text="after 18:00")
        self.seen(pid, ("aimost_answers", {"1": {"option": 1, "by": "ann", "user_id": "x", "at": 1},
                                           "2": {"text": "after 18:00", "by": "ann", "user_id": "x", "at": 2}}))
        first, second = self.events()
        self.assertEqual(first["text"], "answer to ask-1 item 1 «p1»: yes")
        self.assertEqual(second["text"], "answer to ask-1 item 2 «p2»: after 18:00" + waiting.READBACK,
                         "the typed answer carries the demand to retell it")
        self.assertEqual(askstore.asks(self.role)["ask-1"]["state"], "answered")

    BOTH = ("aimost_answers", {"1": {"option": 1, "by": "ann", "user_id": "x", "at": 1},
                               "2": {"text": "after 18:00", "by": "ann", "user_id": "x", "at": 2}})

    def test_sent_answers_reach_the_session_as_one_event(self):
        pid = self.question(parts=2, card=True)
        self.press_record(pid, "answer", part="1", option=1, batch="b1", batch_parts=["1", "2"])
        self.press_record(pid, "answer", part="2", text="after 18:00", batch="b1", batch_parts=["1", "2"])
        self.seen(pid, self.BOTH)
        (e,) = self.events()
        self.assertEqual((e["kind"], e["from"]), ("answer", "ann"))
        self.assertEqual(e["text"], "answers to ask-1, sent together:\nitem 1 «p1»: yes\nitem 2 «p2»: after 18:00"
                         + waiting.READBACK, "a typed answer among them carries the demand to retell it")
        self.assertEqual(askstore.asks(self.role)["ask-1"]["state"], "answered")
        self.seen(pid, self.BOTH)
        self.assertEqual(self.events(), [], "once")

    def test_an_unfinished_send_waits_for_its_last_record(self):
        pid = self.question(parts=2, card=True)
        self.press_record(pid, "answer", part="1", option=1, batch="b1", batch_parts=["1", "2"])
        self.seen(pid, self.BOTH)
        self.assertEqual(self.events(), [], "part 2's record is not there yet")
        ctx = waiting.context(self.conn())
        self.assertEqual(waiting.ask_state(ctx, self.chat.posts[pid]), "open", "and the question is not half answered")
        self.press_record(pid, "answer", part="2", option=2, batch="b1", batch_parts=["1", "2"])
        self.seen(pid)
        (e,) = self.events()
        self.assertEqual(e["text"], "answers to ask-1, sent together:\nitem 1 «p1»: yes\nitem 2 «p2»: no")

    def test_a_send_by_someone_not_allowed_does_not_count(self):
        pid = self.question(parts=2, card=True, to=["ann"])
        for part in ("1", "2"):
            self.press_record(pid, "answer", uid=self.eve, part=part, option=1, batch="b1", batch_parts=["1", "2"])
        self.seen(pid, self.BOTH)
        self.assertEqual(self.events(), [])

    def test_a_decline_closes_the_question(self):
        pid = self.question(parts=2, card=True)
        self.press_record(pid, "answer", part="1", option=1)
        self.press_record(pid, "answer", declined=True, created=int(time.time() * 1000) + 5)
        self.seen(pid, ("aimost_declined", {"by": "ann", "user_id": "x", "at": 1}))
        first, declined = self.events()
        self.assertEqual((first["kind"], declined["kind"], declined.get("declined")), ("answer", "answer", True))
        self.assertNotIn("option", declined)
        self.assertEqual(askstore.asks(self.role)["ask-1"]["state"], "declined", "closed in the registry")
        ctx = waiting.context(self.conn())
        self.assertEqual(waiting.waiting_rows(ctx), [], "out of the pin and of the reminders")
        self.press_record(pid, "answer", part="2", option=2, created=int(time.time() * 1000) + 50)
        self.seen(pid, ("aimost_answers", {"2": {"option": 2, "by": "ann", "user_id": "x", "at": 2}}))
        self.assertEqual(self.events(), [], "a later press does not reach the inbox")

    def test_a_non_addressee_decline_does_not_close(self):
        pid = self.question(card=True, to=["ann"])
        self.press_record(pid, "answer", uid=self.eve, declined=True)
        self.seen(pid)
        self.assertEqual(self.events(), [])
        self.assertEqual(askstore.asks(self.role)["ask-1"]["state"], "open")

    def test_a_confirmer_answers_the_roles_question(self):
        pid = self.question(card=True, to=["ann"])
        self.press_record(pid, "answer", uid=self.cathy, part="1", option=1)
        self.seen(pid, ("aimost_answers", {"1": {"option": 1, "by": "cathy", "user_id": self.cathy, "at": 1}}))
        (e,) = self.events()
        self.assertEqual((e["kind"], e["from"], e["role"]), ("answer", "cathy", "person"))
        self.assertEqual(askstore.asks(self.role)["ask-1"]["state"], "answered")

    def test_a_confirmer_declines_the_roles_question(self):
        pid = self.question(parts=2, card=True, to=["ann"])
        self.press_record(pid, "answer", uid=self.cathy, declined=True)
        self.seen(pid, ("aimost_declined", {"by": "cathy", "user_id": self.cathy, "at": 1}))
        (e,) = self.events()
        self.assertEqual((e["kind"], e["declined"]), ("answer", True))
        self.assertEqual(askstore.asks(self.role)["ask-1"]["state"], "declined")

    def test_a_confirmer_opens_a_discussion(self):
        pid = self.question(card=True, to=["ann"])
        self.press_record(pid, "discuss", uid=self.cathy)
        self.seen(pid, ("aimost_discuss", {self.cathy: {"at": 1, "by": "cathy"}}))
        (e,) = self.events()
        self.assertEqual((e["kind"], e["role"]), ("discuss", "person"))
        self.assertEqual([v["user"] for v in askstore.discussions("t").values()], ["cathy"])

    def test_the_deadline_goes_through_the_edge(self):
        self.start_edge()
        out = postmod.Poster("deployer", via="t", warn=lambda m: None).ask(
            {"context": "", "parts": [{"title": "deploy now?", "text": "", "options": ["yes", "no"]}]}, ttl=1.0)
        q = out[1].split()[1]
        (card,) = self.cards()
        waiting.expire_asks(waiting.context(self.conn()), now_ms=time.time() * 1000 + 2 * 3600 * 1000)
        got = self.chat.posts[card["id"]]
        self.assertTrue(got["message"].startswith("⏹ Question cancelled: deadline 1 h passed"), got["message"])
        self.assertEqual(askstore.asks("deployer")[q]["state"], "cancelled")
        self.assertEqual(self.requests(), [])

    def test_a_sink_answer_is_redrawn_by_the_edge(self):
        self.start_edge()
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", Sink())
        poster = postmod.Poster("deployer", via="t", warn=lambda m: None)
        poster.ask({"context": "", "parts": [{"title": "close?", "text": "", "options": ["yes", "no"]}]},
                   sink="tracker", ref="T-9")
        (card,) = self.cards()
        self.chat.posts[card["id"]]["props"]["aimost_answers"] = {"1": {"option": 1, "by": "ann", "done": "tracker",
                                                                         "user_id": self.ann, "at": int(time.time() * 1000)}}
        with mock.patch.object(cli_api, "call", lambda *a, **k: (200, json.dumps(
                {"recorded": True, "user_id": self.ann, "option": 1, "q": "T-9"}).encode())):
            self.seen(card["id"])
        got = self.chat.posts[card["id"]]
        self.assertEqual(self.buttons(got), {}, "the edge redrew its card: the chosen answer instead of the buttons")
        self.assertIn("yes", got["message"] + str(got["props"]["attachments"]))
        self.assertEqual(self.chat.posts[card["id"]]["props"]["aimost_card"]["requester"], self.bot)
        self.assertEqual([c["command"].split()[1] for c in self.commands_seen][-1], "card")

    # ── a plugin that took the press itself: its reply names the question it recorded
    def sink_card(self, ref="T-9"):
        plugins.ANSWER_SINKS["tracker"] = ("gitlab", Sink())
        spec = {"sink": "tracker", "ref": ref, "parts": [{"title": "close?", "text": "", "options": ["yes", "no"]}]}
        pid = self.question(props={"aimost_ask": spec}, card=True, ref=ref)
        return self.claim(pid, "aimost_answers", {"1": {"option": 1, "by": "ann", "done": "tracker", "user_id": self.ann,
                                                        "at": int(time.time() * 1000)}})

    def test_a_plugin_reply_for_another_question_does_not_count(self):
        for reply in ({"recorded": True, "user_id": self.ann, "option": 1, "q": "T-8"},       # another question's ref
                      {"recorded": True, "user_id": self.ann, "option": 1, "q": ""}):
            with self.subTest(reply=reply):
                p = self.sink_card()
                with mock.patch.object(cli_api, "call", lambda *a, **k: (200, json.dumps(reply).encode())):
                    waiting.on_post(self.conn(), p)
                self.assertEqual(self.events(), [])

    def test_a_plugin_reply_for_this_question_counts(self):
        p = self.sink_card()
        reply = {"recorded": True, "user_id": self.ann, "option": 1, "q": "T-9"}
        with mock.patch.object(cli_api, "call", lambda *a, **k: (200, json.dumps(reply).encode())):
            waiting.on_post(self.conn(), p)
        self.assertEqual([e["text"] for e in self.events()],
                         ["answer to ask-1 item 1 «close?» → tracker: yes, recorded by tracker"])

    def test_a_plugin_reply_without_q_still_counts(self):
        p = self.sink_card()
        reply = {"recorded": True, "user_id": self.ann}
        with mock.patch.object(cli_api, "call", lambda *a, **k: (200, json.dumps(reply).encode())):
            waiting.on_post(self.conn(), p)
        self.assertEqual(len(self.events()), 1, "a plugin that does not name the question is taken as before")


class QuestionButton(ChatWorld, IsolatedTest):
    """(edge: "The ❓ button asks about a card") a question text is a ``question`` event, never an answer."""

    def setUp(self):
        super().setUp()
        self.chat_world("deployer", env="EDGE_ACCOUNT=edge\nEDGE_PUBLIC=edge:1\n")

    def events(self):
        return [e for _, e in inbox.Inbox(self.role).unread(ack=True)]

    def test_a_question_is_not_an_answer(self):
        pid = self.question(parts=2, card=True)
        self.press_record(pid, "question", text="which hosts?")
        waiting.on_post(self.conn(), json.loads(json.dumps(self.chat.posts[pid])), force=True)
        (e,) = self.events()
        self.assertEqual((e["kind"], e["from"], e["text"], e["role"], e["post"]), ("question", "ann", "which hosts?",
                                                                                     "owner", pid))
        self.assertEqual(askstore.asks(self.role)["ask-1"]["state"], "open", "the card stays open")
        waiting.on_post(self.conn(), json.loads(json.dumps(self.chat.posts[pid])), force=True)
        self.assertEqual(self.events(), [], "once")

    def test_a_question_kept_in_the_card_reaches_the_session_without_force(self):
        pid = self.question(card=True)
        rec = {"post": pid, "kind": "question", "text": "which hosts?", "user_id": self.ann, "by": "ann", "at": 5}
        self.chat.posts[pid]["props"]["aimost_presses"] = [rec]            # EDGE_PRESS_POSTS=off: the card changed
        waiting.on_post(self.conn(), json.loads(json.dumps(self.chat.posts[pid])))
        (e,) = self.events()
        self.assertEqual((e["kind"], e["text"]), ("question", "which hosts?"))

    def test_a_stranger_may_not_ask(self):
        pid = self.question(card=True)
        self.press_record(pid, "question", uid=self.eve, text="which hosts?")
        waiting.on_post(self.conn(), json.loads(json.dumps(self.chat.posts[pid])), force=True)
        self.assertEqual(self.events(), [])

    def test_a_confirmer_asks_about_the_card(self):
        pid = self.question(card=True, to=["ann"])
        self.press_record(pid, "question", uid=self.cathy, text="which hosts?")
        waiting.on_post(self.conn(), json.loads(json.dumps(self.chat.posts[pid])), force=True)
        (e,) = self.events()
        self.assertEqual((e["kind"], e["from"], e["text"], e["role"]), ("question", "cathy", "which hosts?", "person"))

    def test_a_question_on_a_confirmation_card_reaches_the_session(self):
        c = self.confirmed("a1b2c3d4", commands=["x"], card=True, save=False)
        self.press_record(c["post"], "question", text="which hosts?")
        waiting.on_post(self.conn(), json.loads(json.dumps(self.chat.posts[c["post"]])), force=True)
        (e,) = self.events()
        self.assertEqual((e["kind"], e["text"]), ("question", "which hosts?"))


class NotifyOffer(IsolatedTest):
    """(extensions spec) every bridge pass offers the open questions to each enabled notify channel; one channel's
    failure never reaches the others or the in-chat story, and no payload is logged."""

    class Ctx:
        def __init__(self, plugins_list):
            self.c = {"NAME": "c", "PLUGINS": plugins_list}
            self.name = "c"

    def setUp(self):
        super().setUp()
        self._notify = dict(plugins.NOTIFY)
        plugins.NOTIFY.clear()

    def tearDown(self):
        super().tearDown()
        plugins.NOTIFY.clear()
        plugins.NOTIFY.update(self._notify)

    def test_offered_to_each_enabled_channel_once_per_pass(self):
        import io
        import contextlib
        good, bad = [], []

        class Good:
            def notify(self, conn, rows, now=None):
                good.append(list(rows))

        class Bad:
            def notify(self, conn, rows, now=None):
                raise RuntimeError("secret body of the question")

        plugins.NOTIFY["good"] = Good()
        plugins.NOTIFY["bad"] = Bad()
        rows = [{"blocking": True, "at": 1, "who": "a", "title": "t", "link": "", "key": "ask-1"}]
        old = waiting.waiting_rows
        waiting.waiting_rows = lambda ctx, snoozed=False, now_ms=None: rows
        err = io.StringIO()
        try:
            with contextlib.redirect_stderr(err):
                waiting.waiting_notify(self.Ctx("good,bad"), now=10.0)
        finally:
            waiting.waiting_rows = old
        self.assertEqual(good, [rows])
        self.assertIn("notify bad", err.getvalue())
        self.assertNotIn("secret body", err.getvalue(), "the log names the channel, not its payload")

    def test_disabled_channel_is_not_offered_and_empty_is_free(self):
        hits = []

        class Ch:
            def notify(self, conn, rows, now=None):
                hits.append(1)

        plugins.NOTIFY["telegram"] = Ch()
        waiting.waiting_notify(self.Ctx("other"), now=10.0)              # not listed in PLUGINS
        self.assertEqual(hits, [])
