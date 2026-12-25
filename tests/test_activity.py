"""Activity: chat turns, progress post, reactions, bot status, waiting notice (status spec)."""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from unittest import mock

from helpers import IsolatedTest
import noticeworld
from itenv import IT, requires_mattermost

from aimost import activity, claude_store, confirm, heartbeat, hours, paths
from aimost import mattermost as mm

ENV = ("AIMOST_ACTIVITY_SYNC", "AIMOST_PROGRESS_AFTER_S", "AIMOST_PROGRESS_EVERY_S", "AIMOST_ACTIVITY_DIR")


class Offline(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.calls = []
        self._begin = activity.begin
        activity.begin = lambda role, ev: self.calls.append((role, ev))

    def tearDown(self):
        activity.begin = self._begin
        super().tearDown()

    def test_ack_picks_last_person_message_or_answer(self):
        activity.on_ack("r", [{"role": "owner", "via": "c", "post": "p1"},
                              {"role": "person", "via": "c", "kind": "answer", "post": "p2"},
                              {"role": "peer", "via": "c", "post": "p3"},
                              {"role": "owner", "kind": "cmd", "via": "c", "post": "p4"},
                              {"role": "owner", "post": "p5"}])
        self.assertEqual([ev["post"] for _, ev in self.calls], ["p2"])
        activity.on_ack("r", [{"role": "peer", "via": "c", "post": "p3"}])
        self.assertEqual(len(self.calls), 1)

    def test_role_served_by_a_service(self):
        """`<config>/services`: the bot shows the unit's state — active: idle (no status), else "not running"."""
        import os
        b = self.tmp / "fakebin"
        b.mkdir()
        sc = b / "systemctl"
        sc.write_text('#!/bin/sh\ncase "$*" in *argus-chat.service*) [ -f "$(dirname "$0")/up" ] && exit 0; exit 3;; esac\nexit 3\n')
        sc.chmod(0o755)
        os.environ["AIMOST_SYSTEMCTL"] = str(sc)
        self.addCleanup(os.environ.pop, "AIMOST_SYSTEMCTL", None)
        paths.config_dir().mkdir(parents=True, exist_ok=True)
        (paths.config_dir() / "services").write_text("argus systemd argus-chat.service\nbad line\n")
        self.assertEqual(activity._states([])[0], {"argus": "off"})
        self.assertEqual(activity.status_of("argus", "off"), ("black_circle", "not running"))
        (b / "up").write_text("")
        self.assertEqual(activity._states([{"name": "argus", "status": None}])[0], {"argus": "idle"})
        self.assertEqual(activity.status_of("argus", "idle"), ("", ""))

    def test_states_waiting_wins(self):
        state, why = activity._states([{"name": "a", "status": "busy"}, {"name": "a", "status": "waiting",
                                                                         "waiting_for": "permission"},
                                       {"name": "b", "status": None}, {"name": "c", "status": "idle"}])
        self.assertEqual(state, {"a": "waiting", "c": "idle"})
        self.assertEqual(activity.status_of("a", "waiting", why["a"]), ("raised_hand", "waiting for permission"))
        self.assertEqual(activity.status_of("b", "off"), ("black_circle", "not running"))
        self.assertEqual(activity.status_of("c", "idle"), ("", ""))
        self.assertEqual(activity.status_of("d", "busy"), ("hammer", "working"))

    def test_status_of_hours_precedence(self):
        closed = {"open": False, "next_open": int((time.time() + 3600) * 1000), "until": None}
        exc = {"open": True, "next_open": None, "until": int((time.time() + 7200) * 1000)}
        self.assertEqual(activity.status_of("a", "idle", "", closed)[0], "crescent_moon")
        self.assertTrue(activity.status_of("a", "idle", "", closed)[1].startswith("until "))
        self.assertEqual(activity.status_of("a", "off", "", closed)[0], "crescent_moon", "🌙 above ⚫")
        self.assertEqual(activity.status_of("a", "off", "", None)[0], "black_circle", "no hours — the old answer")
        self.assertEqual(activity.status_of("a", "waiting", "permission", closed)[0], "raised_hand")
        self.assertEqual(activity.status_of("a", "waiting", "permission", exc)[0], "raised_hand")
        self.assertEqual(activity.status_of("a", "busy", "", closed), ("hammer", "working"), "🔨 above both")
        e = activity.status_of("a", "idle", "", exc)
        self.assertEqual(e[0], "unlock")
        self.assertTrue(e[1].startswith("no schedule until "), "🔓 shows the exception end")
        self.assertEqual(activity.status_of("a", "idle", "", {"open": True, "next_open": None, "until": None}),
                         ("", ""), "open and no exception — as if there were no hours")

    def test_render(self):
        st = {"since": time.time() - 75, "n": 3, "steps": ["a", "b"], "show_steps": True}
        self.assertEqual(activity.render(st).splitlines(), ["⏳ running 1 min 15 s · steps 3", "· a", "· b"])
        st["show_steps"] = False
        self.assertEqual(activity.render(st), "⏳ running 1 min 15 s · steps 3")
        self.assertTrue(activity.render(st, done=True).startswith("✅ in 1 min"))

    def test_last_action_from_transcript(self):
        d = self.tmp / "claude" / "projects" / "x"
        d.mkdir(parents=True)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "claude")
        (d / "s1.jsonl").write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "rm -rf  build", "description": ""}}]}}) + "\n{bad\n")
        self.assertEqual(activity.last_action("s1"), "Bash: rm -rf build")
        self.assertEqual(activity.last_action("nope"), "")

    def test_last_action_is_read_through_the_one_reader(self):
        # group 7: the transcript is located and its tail read by claude_store, not by a glob of activity's own
        from aimost import claude_store
        d = self.tmp / "claude" / "projects" / "x"
        d.mkdir(parents=True)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "claude")
        (d / "s3.jsonl").write_text(json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"command": "ls   -l"}}]}}) + "\n")
        with mock.patch.object(claude_store, "transcript_of", wraps=claude_store.transcript_of) as where, \
                mock.patch.object(claude_store, "tail_lines", wraps=claude_store.tail_lines) as tail:
            self.assertEqual(activity.last_action("s3"), "Bash: ls -l")
        self.assertEqual((where.call_count, tail.call_count), (1, 1))

    def test_last_action_reads_only_the_tail_of_a_big_transcript(self):
        d = self.tmp / "claude" / "projects" / "x"
        d.mkdir(parents=True)
        os.environ["CLAUDE_CONFIG_DIR"] = str(self.tmp / "claude")
        filler = json.dumps({"type": "user", "message": {"content": "x" * 2000}}) + "\n"
        old = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Old", "input": {}}]}})
        new = json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": "Edit", "input": {"file_path": "/x.py"}}]}})
        with open(d / "s2.jsonl", "w", encoding="utf-8") as f:    # more than the tail read (lowered for the test)
            f.write(old + "\n")
            for _ in range(100):
                f.write(filler)
            f.write(new + "\n")
        mock.patch.object(claude_store, "TAIL_BYTES", 64 << 10).start()
        self.addCleanup(mock.patch.stopall)
        real = Path.read_text
        def guard(path, *a, **kw):
            if str(path).endswith(".jsonl"):
                raise AssertionError("a transcript read whole")
            return real(path, *a, **kw)
        with mock.patch.object(Path, "read_text", guard):
            self.assertEqual(activity.last_action("s2"), "Edit: /x.py")
        self.assertEqual(claude_store.tail_lines(d / "s2.jsonl", 4096)[-1], new, "the cut first line is dropped")
        self.assertTrue(claude_store.file_has(d / "s2.jsonl", '"name": "Old"'))
        self.assertFalse(claude_store.file_has(d / "s2.jsonl", "agentSetting"))


class SessionRows(IsolatedTest):
    """Group 6b: the bot status and the waiting reminder are computed from the neutral rows of the `claude` adapter's
    `sessions()`, never from the raw `claude agents --json` list."""

    RAW = """
def agents():
    return [{"name": "a", "status": "idle", "sessionId": "raw-1"}]
"""

    def test_the_list_is_the_rows_of_sessions_not_the_raw_agents(self):
        from aimost import dispatch
        self.shadow_claude(self.RAW + """
def sessions():
    return [{"name": "a", "status": "busy", "waiting_for": "", "cwd": "/w", "background": False,
             "role_session": False, "future_field": 1}]
""")
        rows = dispatch._session_list()
        self.assertEqual([r["status"] for r in rows], ["busy"])
        self.assertEqual(activity._states(rows)[0], {"a": "busy"})

    def test_an_adapter_without_sessions_gives_no_status_and_no_error(self):
        from aimost import dispatch
        self.shadow_claude(self.RAW)
        self.assertEqual(dispatch._session_list(), [])
        activity.status_sync([])
        activity.waiting_notify([])

    def test_a_sessions_that_raises_or_answers_wrongly_is_no_answer(self):
        from aimost import dispatch
        self.shadow_claude("def sessions():\n    raise RuntimeError('x')\n")
        self.assertIsNone(dispatch._session_list())
        self.shadow_claude("def sessions():\n    return 'not a list'\n")
        self.assertIsNone(dispatch._session_list())

    def test_rows_without_a_name_and_unknown_fields_are_ignored(self):
        from aimost import dispatch
        self.shadow_claude("def sessions():\n    return [{'status': 'busy'}, 5, {'name': 'b', 'status': 'idle', 'z': 1}]\n")
        self.assertEqual([r["name"] for r in dispatch._session_list()], ["b"])

    def test_waiting_for_is_the_rows_field(self):
        state, why = activity._states([{"name": "a", "status": "waiting", "waiting_for": "permission"}])
        self.assertEqual((state["a"], why["a"]), ("waiting", "permission"))

    def test_a_row_with_no_known_status_is_off(self):
        state, _ = activity._states([{"name": "a", "status": None}, {"name": "b", "status": "odd"}])
        self.assertNotIn("a", state)
        self.assertNotIn("b", state)


class WaitingNotice(IsolatedTest):
    """The waiting reminder is one owner notice: one post per wait, edited at the repeat, deleted with the wait or by
    its term (status spec: owner notices; waiting requirement)."""

    def setUp(self):
        super().setUp()
        self.w = noticeworld.notice_world(self)
        self.agents = [{"session_id": "sid-1", "name": "s", "status": "waiting", "waiting_for": "permission"}]

    def dms(self):
        return self.w.owner_posts(author=self.w.bot_id)

    def test_one_post_per_wait_edited_at_the_repeat_and_deleted_when_it_ends(self):
        t0 = 2_000_000_000.0
        activity.waiting_notify(self.agents, now=t0)
        activity.waiting_notify(self.agents, now=t0 + 119)
        self.assertEqual(self.dms(), [])
        activity.waiting_notify(self.agents, now=t0 + 130)
        (post,) = self.dms()
        pid = post["id"]
        self.assertIn("**s** is waiting for permission 2 min 10 s", post["message"])
        activity.waiting_notify(self.agents, now=t0 + 400)
        self.assertEqual(len(self.dms()), 1, "inside the repeat window nothing is sent")
        activity.waiting_notify(self.agents, now=t0 + 130 + 1800)
        (again,) = self.dms()
        self.assertEqual(again["id"], pid, "the repeat edits the same post")
        self.assertIn("32 min 10 s", again["message"])
        self.assertEqual(json.loads((activity.activity_dir() / "waiting.json").read_text())["sid-1"]["told"], t0 + 1930)
        activity.waiting_notify([], now=t0 + 2000)
        self.assertEqual(self.dms(), [], "the notice goes when the wait ends")
        self.assertEqual(json.loads((activity.activity_dir() / "waiting.json").read_text()), {})

    def test_the_term_ends_the_post_and_a_later_repeat_creates_a_fresh_one(self):
        os.environ["AIMOST_NOTICE_TTL_H"] = "1"
        self.addCleanup(os.environ.pop, "AIMOST_NOTICE_TTL_H", None)
        t0 = 2_000_000_000.0
        activity.waiting_notify(self.agents, now=t0)
        activity.waiting_notify(self.agents, now=t0 + 130)
        (old,) = self.dms()
        activity.waiting_notify(self.agents, now=t0 + 130 + 1800)      # inside the term
        self.assertEqual([p["id"] for p in self.dms()], [old["id"]])
        activity.waiting_notify(self.agents, now=t0 + 130 + 3601)      # the term ended; the repeat due too
        (new,) = self.dms()
        self.assertNotEqual(new["id"], old["id"])
        self.assertNotIn(old["id"], self.w.chat.posts)

    def test_wait_notify_as_posts_from_the_named_bot(self):
        w = noticeworld.notice_world(self, role="plain", role_bot=False, env="WAIT_NOTIFY_AS=relay")
        agents = [{"session_id": "p1", "name": "plain", "status": "waiting", "waiting_for": "permission"}]
        activity.waiting_notify(agents, now=2000.0)
        activity.waiting_notify(agents, now=2130.0)
        (post,) = w.owner_posts()
        self.assertEqual(post["user_id"], w.relay_id)
        self.assertNotIn("from session", post["message"])


@requires_mattermost
class Real(IsolatedTest):
    """On the disposable server with a fresh bot per test (its status and reactions are not shared)."""

    def setUp(self):
        super().setUp()
        self._env = {k: os.environ.get(k) for k in ENV}
        os.environ.update({"AIMOST_ACTIVITY_SYNC": "1", "AIMOST_PROGRESS_AFTER_S": "0", "AIMOST_PROGRESS_EVERY_S": "0"})
        self.conn = {"NAME": "it", "URL": IT["AIMOST_IT_URL"]}
        self.role = "a" + uuid.uuid4().hex[:7]
        b = self.owner("POST", "/bots", {"username": self.role, "display_name": self.role})
        self.bot_id = b["user_id"]
        self.tok = self.owner("POST", f"/users/{self.bot_id}/tokens", {"description": "it"})["token"]
        self.owner("POST", f"/teams/{IT['AIMOST_IT_TEAM_ID']}/members",
                   {"team_id": IT["AIMOST_IT_TEAM_ID"], "user_id": self.bot_id})
        cfg = self.tmp / "config"
        (cfg / "connections").mkdir(parents=True)
        (cfg / "bots" / "it").mkdir(parents=True)
        self.env_file = cfg / "connections" / "it.env"
        self.env_file.write_text(f"URL={IT['AIMOST_IT_URL']}\nTEAM={IT['AIMOST_IT_TEAM']}\nOWNER=owner\n"
                                 f"SESSIONS={self.role}\n")
        (cfg / "bots" / "it" / self.role).write_text(self.tok)
        self.dm = self.bot("POST", "/channels/direct", [self.bot_id, IT["AIMOST_IT_USER_ID_OWNER"]])["id"]

    def tearDown(self):
        for k, v in self._env.items():
            os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.owner("POST", f"/bots/{self.bot_id}/disable")
        super().tearDown()

    def owner(self, method, path, body=None):
        return mm.api(self.conn, method, path, body, token=IT["AIMOST_IT_TOKEN_OWNER"])

    def bot(self, method, path, body=None):
        return mm.api(self.conn, method, path, body, token=self.tok)

    def reactions(self, post):
        return sorted(r["emoji_name"] for r in (self.owner("GET", f"/posts/{post}/reactions") or [])
                      if r["user_id"] == self.bot_id)

    def thread(self, root):
        t = self.owner("GET", f"/posts/{root}/thread")
        return [t["posts"][i] for i in t["order"] if i != root]

    def test_turn_in_a_direct_message(self):
        p = self.owner("POST", "/posts", {"channel_id": self.dm, "message": "please deploy"})
        activity.begin(self.role, {"via": "it", "post": p["id"], "text": "please deploy", "channel": "dm",
                                   "role": "owner", "from": "owner"})
        self.assertEqual(self.reactions(p["id"]), ["hammer"])
        self.assertEqual(activity.turn(self.role)["root"], p["id"])
        activity.step(self.role, "run   the tests")
        activity.step(self.role, "")
        progress = self.thread(p["id"])
        self.assertEqual(len(progress), 1)
        self.assertTrue(progress[0]["props"].get(activity.PROGRESS_PROP))
        self.assertIn("· run the tests", progress[0]["message"])
        activity.tick()
        activity.end(self.role)
        self.assertIsNone(activity.turn(self.role))
        self.assertEqual(self.reactions(p["id"]), ["hammer", "white_check_mark"])
        final = self.thread(p["id"])
        self.assertEqual(len(final), 1)
        self.assertTrue(final[0]["message"].startswith("✅ in"), final[0]["message"])
        self.assertIn("steps 2", final[0]["message"])

    def test_no_progress_post_in_a_channel(self):
        name = "act-" + uuid.uuid4().hex[:8]
        ch = self.owner("POST", "/channels", {"team_id": IT["AIMOST_IT_TEAM_ID"], "name": name, "display_name": name,
                                              "type": "O"})
        self.owner("POST", f"/channels/{ch['id']}/members", {"user_id": self.bot_id})
        p = self.owner("POST", "/posts", {"channel_id": ch["id"], "message": "look"})
        activity.begin(self.role, {"via": "it", "post": p["id"], "text": "look", "channel": name, "role": "owner"})
        activity.step(self.role, "read code")
        activity.tick()
        activity.end(self.role)
        self.assertEqual(self.thread(p["id"]), [])
        self.assertEqual(self.reactions(p["id"]), ["hammer", "white_check_mark"])

    def test_progress_off(self):
        self.env_file.write_text(self.env_file.read_text() + "PROGRESS=off\n")
        p = self.owner("POST", "/posts", {"channel_id": self.dm, "message": "x"})
        activity.begin(self.role, {"via": "it", "post": p["id"], "channel": "dm", "role": "owner"})
        activity.step(self.role, "a step")
        activity.end(self.role)
        self.assertEqual(self.thread(p["id"]), [])

    def test_status_sync_writes_only_changes(self):
        p = self.owner("POST", "/posts", {"channel_id": self.dm, "message": "fix   the build please"})
        activity.begin(self.role, {"via": "it", "post": p["id"], "text": "fix   the build please", "channel": "dm",
                                   "role": "owner"})
        activity.status_sync([{"name": self.role, "status": "busy"}])
        cs = json.loads(self.owner("GET", f"/users/{self.bot_id}")["props"]["customStatus"])
        self.assertEqual((cs["emoji"], cs["text"]), ("hammer", "working: fix the build please"))
        activity.status_sync([{"name": self.role, "status": "waiting", "waiting_for": "permission"}])
        cs = json.loads(self.owner("GET", f"/users/{self.bot_id}")["props"]["customStatus"])
        self.assertEqual(cs["text"], "waiting for permission")
        self.assertIn("raised_hand", self.reactions(p["id"]))
        # unchanged → no write: a status set by hand stays
        self.owner("PUT", f"/users/{self.bot_id}/status/custom", {"emoji": "x", "text": "by hand"})
        activity.status_sync([{"name": self.role, "status": "waiting", "waiting_for": "permission"}])
        cs = json.loads(self.owner("GET", f"/users/{self.bot_id}")["props"]["customStatus"])
        self.assertEqual(cs["text"], "by hand")
        self.assertEqual(self.reactions(p["id"]).count("raised_hand"), 1)
        activity.status_sync([{"name": self.role, "status": "idle"}])
        cs = self.owner("GET", f"/users/{self.bot_id}")["props"].get("customStatus")
        self.assertFalse(cs and json.loads(cs).get("text"))

    def test_status_sync_hours_and_rewrite_after_offline(self):
        self.env_file.write_text(self.env_file.read_text()
                                 + f"HOURS={hours.DAYS[(time.localtime().tm_wday + 1) % 7]} 00-23\n")  # opens tomorrow
        activity.status_sync([])
        cs = json.loads(self.owner("GET", f"/users/{self.bot_id}")["props"]["customStatus"])
        self.assertEqual(cs["emoji"], "crescent_moon", "🌙 outside the hours")
        self.assertTrue(cs["text"].startswith("until "))
        hours.set_exception(paths.state_dir(), self.role, int((time.time() + 3600) * 1000), "cli")
        activity.status_sync([])
        cs = json.loads(self.owner("GET", f"/users/{self.bot_id}")["props"]["customStatus"])
        self.assertEqual(cs["emoji"], "unlock")
        self.assertTrue(cs["text"].startswith("no schedule until "))
        hours.clear_exception(paths.state_dir(), self.role)
        # the edge had set the status while the bridge was down — after start it is rewritten, whatever the cache says
        self.bot("PUT", "/users/me/status/custom", {"emoji": "crescent_moon", "text": "until 09:00"})
        activity.status_sync._started = False
        activity.status_sync([])
        cs = json.loads(self.owner("GET", f"/users/{self.bot_id}")["props"]["customStatus"])
        self.assertEqual(cs["emoji"], "crescent_moon")
        self.assertNotEqual(cs["text"], "until 09:00", "the edge's marker was overwritten")
        # a stale heartbeat is the other sign of the same thing
        self.bot("PUT", f"/users/{self.bot_id}/preferences", [{"user_id": self.bot_id, "category": heartbeat.CATEGORY,
                                                              "name": heartbeat.NAME,
                                                              "value": heartbeat.value(self.role, "idle",
                                                                                       now_ms=int(time.time() * 1000) - 400_000)}])
        self.bot("PUT", "/users/me/status/custom", {"emoji": "hammer", "text": "by hand"})
        activity.status_sync._started = False
        activity.status_sync([])
        self.assertEqual(json.loads(self.owner("GET", f"/users/{self.bot_id}")["props"]["customStatus"])["emoji"],
                         "crescent_moon", "a stale heartbeat forces the rewrite too")

    def test_a_marker_left_over_a_running_dispatcher_is_cleared_once_the_bridge_is_back(self):
        """The link or the machine was down, the dispatcher was not: its first pass is long gone (status spec)."""
        activity.status_sync([])          # the first pass: no session — ⚫ "not running"

        def beat(age_ms):
            self.bot("PUT", f"/users/{self.bot_id}/preferences", [{
                "user_id": self.bot_id, "category": heartbeat.CATEGORY, "name": heartbeat.NAME,
                "value": heartbeat.value(self.role, "idle", now_ms=int(time.time() * 1000) - age_ms)}])

        def shown():
            cs = self.owner("GET", f"/users/{self.bot_id}")["props"].get("customStatus")
            return json.loads(cs) if cs else {}

        marker = {"emoji": "black_circle", "text": "bridge offline since 14:03"}
        self.bot("PUT", "/users/me/status/custom", marker)
        beat(400_000)                     # still down: the edge's marker is the truth
        os.environ["AIMOST_STATUS_RECHECK_S"] = "0"
        self.addCleanup(os.environ.pop, "AIMOST_STATUS_RECHECK_S", None)
        activity.status_sync([])
        self.assertEqual(shown().get("text"), marker["text"], "left alone while the heartbeat is stale")
        beat(0)                           # the bridge is back
        activity.status_sync([])
        self.assertEqual(shown().get("text"), "not running", "the bridge's own status is back")
        calls = []
        real = activity.mattermost.api
        with mock.patch.object(activity.mattermost, "api", lambda *a, **k: (calls.append(a[1]), real(*a, **k))[1]):
            activity.status_sync([])
        self.assertNotIn("PUT", calls, "the bridge's own ⚫ \"not running\" is not written again every period")
        os.environ["AIMOST_STATUS_RECHECK_S"] = "3600"
        self.bot("PUT", "/users/me/status/custom", marker)
        activity.status_sync([])
        self.assertEqual(shown().get("text"), marker["text"], "looked at most once a period")

    def test_waiting_notify_once(self):
        agents = [{"session_id": "s-" + self.role, "name": self.role, "status": "waiting", "waiting_for": "permission"}]
        t0 = time.time()
        activity.waiting_notify(agents, now=t0)
        activity.waiting_notify(agents, now=t0 + 60)
        self.assertEqual(self.dm_posts(), [])
        activity.waiting_notify(agents, now=t0 + 130)
        activity.waiting_notify(agents, now=t0 + 400)
        posts = self.dm_posts()
        self.assertEqual(len(posts), 1)
        self.assertIn(f"**{self.role}** is waiting for permission 2 min 10 s", posts[0])
        activity.waiting_notify([], now=t0 + 500)
        self.assertEqual(json.loads((activity.activity_dir() / "waiting.json").read_text()), {})
        self.assertEqual(self.dm_posts(), [], "the notice goes when the wait ends")

    def transcript(self, sid, peer=""):
        """A transcript whose turn started from a peer's message, then a tool call ran (the reason the notice must not
        blame on the bridge knowing better)."""
        p = Path.home() / ".claude" / "projects" / "proj" / f"{sid}.jsonl"
        p.parent.mkdir(parents=True, exist_ok=True)
        t = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())
        start = {"type": "user", "timestamp": t, "origin": {"kind": "peer" if peer else "human"}, "message": {
            "content": f'<cross-session-message from="uds:x" from-name="{peer}">hello</cross-session-message>'
            if peer else "do the work"}}
        call = {"type": "assistant", "timestamp": t, "message": {"content": [
            {"type": "tool_use", "name": "Bash", "input": {"description": "check the schedule"}}]}}
        p.write_text(json.dumps(start) + "\n" + json.dumps(call) + "\n")

    def test_waiting_notify_names_the_bridge_reason(self):
        sid = "s-" + self.role
        agents = [{"session_id": sid, "name": self.role, "status": "waiting", "waiting_for": "permission"}]
        now = time.time()
        self.transcript(sid, peer="review-bot")
        # a confirmation the owner has not pressed is the reason, not the transcript's last command
        confirm.save(self.role, {"id": "cafe1234", "action": "merge repo!9", "details": "d", "by": "owner",
                                 "at": now, "used": False})
        activity.waiting_notify(agents, now=now)
        activity.waiting_notify(agents, now=now + 130)
        posts = self.dm_posts()
        self.assertEqual(len(posts), 1, posts)
        self.assertIn(f"**{self.role}** is waiting for your approval of `merge repo!9`", posts[0])
        self.assertNotIn("check the schedule", posts[0])
        self.assertIn("chat", posts[0].splitlines()[-1])
        # without the confirmation the turn's origin names the reason: the message of another session
        for f in (paths.marks_dir() / self.role).glob("*.json"):
            confirm.save(self.role, dict(json.loads(f.read_text()), used=True))     # used up: the request is over
        activity.waiting_notify(agents, now=now + 2000)   # past the repeat window
        posts = self.dm_posts()
        self.assertEqual(len(posts), 1, posts)            # the repeat edits the same notice
        self.assertIn("is waiting on a message from another session (@review-bot)", posts[0])
        self.assertNotIn("check the schedule", posts[0])

    def dm_posts(self):
        r = self.owner("GET", f"/channels/{self.dm}/posts")
        return [r["posts"][i]["message"] for i in r["order"] if r["posts"][i]["user_id"] == self.bot_id
                and "waiting" in r["posts"][i]["message"]]  # not the server's "add me to teams" greeting

    def test_reaction_in_background(self):
        """Without AIMOST_ACTIVITY_SYNC the reaction goes from a detached `aimost activity react` process."""
        os.environ.pop("AIMOST_ACTIVITY_SYNC")
        p = self.owner("POST", "/posts", {"channel_id": self.dm, "message": "bg"})
        activity.react("it", self.role, p["id"], "eyes")
        for _ in range(50):
            if self.reactions(p["id"]):
                break
            time.sleep(0.1)
        self.assertEqual(self.reactions(p["id"]), ["eyes"])

    def test_same_thread_continues_the_turn(self):
        root = self.owner("POST", "/posts", {"channel_id": self.dm, "message": "first"})
        activity.begin(self.role, {"via": "it", "post": root["id"], "text": "first", "channel": "dm", "role": "owner"})
        since = activity.turn(self.role)["since"]
        more = self.owner("POST", "/posts", {"channel_id": self.dm, "message": "and also", "root_id": root["id"]})
        activity.begin(self.role, {"via": "it", "post": more["id"], "thread": root["id"], "text": "and also",
                                   "channel": "dm", "role": "owner"})
        t = activity.turn(self.role)
        self.assertEqual((t["since"], t["text"], t["root"]), (since, "and also", root["id"]))
        activity.end(self.role)
        self.assertIn("white_check_mark", self.reactions(root["id"]))
        self.assertIn("white_check_mark", self.reactions(more["id"]))


class Wired(IsolatedTest):
    def test_inbox_ack_starts_a_turn(self):
        from aimost import inbox
        self.assertIn(activity.on_ack, inbox.ACK_LISTENERS)
