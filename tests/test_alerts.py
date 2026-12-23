"""``alerts`` — the optional built-in edge plugin (alerts spec): the webhook route, the Bearer check, the thread of a
topic, the role bot's post with its props, dedupe by alert key, resolved once, the state file and the plugin switch."""

from __future__ import annotations

import json
import os
import threading
import time
import unittest
import urllib.error
import urllib.request
from unittest import mock

from fakemm import FakeMM
from helpers import IsolatedTest

from aimost import edge as edgemod, plugins
from aimost.names import P
from aimost_alerts import webhook

ROLE = "mp-alert-triage"
BOT_TOKEN = "bot-token"
SECRET = "sekrit"


def alert(name="DiskFull", instance="db1", severity="critical", topic="db-state", summary="disk 95% used",
          starts="2026-12-23T10:00:00Z", status="firing", **extra_labels) -> dict:
    labels = {"alertname": name, "instance": instance, "severity": severity, "ntfy_topic": topic, **extra_labels}
    return {"status": status, "labels": labels, "annotations": {"summary": summary}, "startsAt": starts,
            "endsAt": "0001-01-01T00:00:00Z"}


class World(IsolatedTest):
    def setUp(self):
        super().setUp()
        mm = FakeMM()
        self.mm = mm
        mm.me = "MB"
        mm.user("MB", "l17-mp-alert-triage", bot=True, owner="U1")
        mm.user("U1", "l17")
        mm.teams["MB"] = [{"id": "T1", "name": "team"}]
        mm.channels_of["MB"] = [{"id": "C1", "name": "alerts", "type": "O"}, {"id": "C2", "name": "town", "type": "O"}]
        mm.kinds["C1"], mm.names["C1"] = "O", "alerts"
        self.threads = self.tmp / "alerts-threads.json"
        self.write_threads({"db-state": "RDB", "network-alerts": "RNet"})
        self.state = self.tmp / "alerts-state.json"
        self.logs = []
        self.tokens = []
        self.edge = self.make_edge()

    def make_edge(self, **env) -> edgemod.Edge:
        base = {"EDGE_MM_URL": "http://mm.test", "EDGE_SECRET": "s", "EDGE_SLASH_SECRET": "s3", "EDGE_BOT_TOKEN": "t",
                "EDGE_MASTER": "m4ster", "EDGE_ALERTS_SECRET": SECRET, "EDGE_ALERTS_BOT_TOKEN": BOT_TOKEN, "EDGE_ALERTS_ROLE": ROLE,
                "EDGE_ALERTS_FILE": str(self.threads), "EDGE_ALERTS_STATE": str(self.state)}
        base.update(env)
        return edgemod.Edge(env={k: v for k, v in base.items() if v is not None}, log=self.logs.append)

    def write_threads(self, threads: dict, channel="alerts"):
        self.threads.write_text(json.dumps({"channel": channel, "threads": threads}))

    def api(self, conn, method, path, body=None, token=None, timeout=None):
        self.tokens.append(conn.get("BOT_TOKEN"))
        return self.mm.call(method, path, body)

    def post(self, body: dict, headers=None, edge=None):
        edge = edge or self.edge
        edge.headers = {"authorization": "Bearer " + SECRET, **(headers or {})}
        with mock.patch("aimost.mattermost.api", side_effect=self.api):
            return webhook.incoming(edge, body)

    def posted(self, **kw):
        return [p for p in self.mm.posts.values() if p.get("user_id") == "MB" and p.get("root_id")]


class Route(World):
    def test_a_firing_alert_goes_to_the_thread_of_its_topic_once(self):
        body = {"status": "firing", "alerts": [alert(topic="network-alerts")]}
        self.assertEqual(self.post(body), (200, {"posted": 1, "skipped": 0}))
        posts = self.posted()
        self.assertEqual(len(posts), 1)
        p = posts[0]
        self.assertEqual((p["channel_id"], p["root_id"], p["message"]),
                         ("C1", "RNet", "DiskFull · db1 · critical — disk 95% used"))
        now = int(time.time() * 1000)
        self.assertEqual(p["props"][P("post_kind")], "report")
        self.assertTrue(now + 3 * 86_400_000 - 5000 <= p["props"][P("expires_at")] <= now + 3 * 86_400_000 + 5000)
        self.assertEqual(p["props"]["agent"], ROLE)
        self.assertEqual(self.tokens[-1], BOT_TOKEN, "posted by the role's bot, not the edge account")
        self.assertEqual(self.post(body), (200, {"posted": 0, "skipped": 1}), "repeat firing is not posted again")
        self.assertEqual(len(self.posted()), 1)
        state = json.loads(self.state.read_text())
        self.assertEqual(list(state["seen"]), ["DiskFull|db1|2026-12-23T10:00:00Z"])
        self.assertEqual(state["seen"]["DiskFull|db1|2026-12-23T10:00:00Z"]["s"], "firing")

    def test_an_unknown_or_empty_topic_falls_to_the_default_topic(self):
        body = {"status": "firing", "alerts": [alert(topic=""), alert(topic="something", starts="2026-12-23T11:00:00Z")]}
        self.assertEqual(self.post(body), (200, {"posted": 2, "skipped": 0}))
        self.assertEqual([(p["root_id"], p["message"]) for p in self.posted()],
                         [("RDB", "DiskFull · db1 · critical — disk 95% used")] * 2)

    def test_resolved_is_posted_once_as_a_short_line(self):
        self.post({"status": "firing", "alerts": [alert()]})
        resolved = {"status": "resolved", "alerts": [alert(status="resolved")]}
        self.assertEqual(self.post(resolved), (200, {"posted": 1, "skipped": 0}))
        self.assertEqual(self.posted()[-1]["message"], "✅ resolved — DiskFull · db1 · critical — disk 95% used")
        self.assertEqual(self.post(resolved), (200, {"posted": 0, "skipped": 1}))

    def test_a_missing_thread_is_skipped_and_not_remembered(self):
        self.write_threads({"network-alerts": "RNet"})            # the default topic db-state has no root now
        body = {"status": "firing", "alerts": [alert()]}
        self.assertEqual(self.post(body), (200, {"posted": 0, "skipped": 1}))
        self.assertEqual(self.posted(), [])
        self.assertTrue(any("no thread for topic 'db-state'" in m for m in self.logs), self.logs)
        self.write_threads({"db-state": "RDB"})
        self.assertEqual(self.post(body), (200, {"posted": 1, "skipped": 0}), "not remembered: posted once the thread is")
        self.assertEqual(self.posted()[0]["root_id"], "RDB")

    def test_a_missing_threads_file_skips_everything(self):
        os_remove = self.threads.unlink
        os_remove()
        self.assertEqual(self.post({"status": "firing", "alerts": [alert()]}), (200, {"posted": 0, "skipped": 1}))
        self.assertEqual(self.posted(), [])

    def test_a_channel_the_bot_is_not_in_posts_nothing(self):
        self.write_threads({"db-state": "RDB"}, channel="no-such-channel")
        self.assertEqual(self.post({"status": "firing", "alerts": [alert()]}), (200, {"posted": 0, "skipped": 1}))
        self.assertEqual(self.posted(), [])
        self.assertTrue(any("no channel 'no-such-channel'" in m for m in self.logs), self.logs)

    def test_the_line_is_collapsed_and_shortened(self):
        body = {"status": "firing", "alerts": [alert(summary="many   spaces\nand a newline " + "x" * 250)]}
        self.post(body)
        line = self.posted()[0]["message"]
        self.assertNotIn("\n", line)
        self.assertNotIn("  ", line)
        self.assertTrue(line.endswith("…"))
        self.assertLessEqual(len(line), webhook.LINE_MAX)

    def test_a_failed_post_answers_502_and_is_retried(self):
        self.mm.fail["^/posts$"] = 500
        body = {"status": "firing", "alerts": [alert()]}
        self.assertEqual(self.post(body), (502, {"posted": 0, "skipped": 0}))
        self.assertEqual(self.posted(), [])
        self.assertFalse(self.state.exists(), "nothing is remembered when nothing was posted")
        del self.mm.fail["^/posts$"]
        self.assertEqual(self.post(body), (200, {"posted": 1, "skipped": 0}))
        self.assertEqual(len(self.posted()), 1)

    def test_the_state_keeps_the_next_process_from_posting_again(self):
        body = {"status": "firing", "alerts": [alert()]}
        self.assertEqual(self.post(body), (200, {"posted": 1, "skipped": 0}))
        other = self.make_edge()
        self.assertEqual(self.post(body, edge=other), (200, {"posted": 0, "skipped": 1}))

    def test_without_the_role_no_agent_prop(self):
        other = self.make_edge(EDGE_ALERTS_ROLE=None)
        self.post({"status": "firing", "alerts": [alert()]}, edge=other)
        self.assertNotIn("agent", self.posted()[0]["props"])

    def test_the_ttl_is_a_setting(self):
        other = self.make_edge(EDGE_ALERTS_TTL_D="1")
        self.post({"status": "firing", "alerts": [alert()]}, edge=other)
        now = int(time.time() * 1000)
        self.assertTrue(now + 86_400_000 - 5000 <= self.posted()[0]["props"][P("expires_at")]
                        <= now + 86_400_000 + 5000)

    def test_a_partial_batch_failure_is_retried_without_duplicates(self):
        calls = {"n": 0}

        def api(conn, method, path, body=None, token=None, timeout=None):
            if method == "POST" and path == "/posts":
                calls["n"] += 1
                if calls["n"] == 2:
                    raise OSError("down")
            return self.api(conn, method, path, body)
        body = {"status": "firing", "alerts": [alert(name="A"), alert(name="B", starts="2026-12-23T11:00:00Z")]}
        with mock.patch("aimost.mattermost.api", side_effect=api):
            self.edge.headers = {"authorization": "Bearer " + SECRET}
            self.assertEqual(webhook.incoming(self.edge, body), (502, {"posted": 1, "skipped": 0}))
        self.assertEqual([p["message"] for p in self.posted()], ["A · db1 · critical — disk 95% used"])
        self.assertEqual(self.post(body), (200, {"posted": 1, "skipped": 1}))
        self.assertEqual([p["message"] for p in self.posted()],
                         ["A · db1 · critical — disk 95% used", "B · db1 · critical — disk 95% used"])

    def test_old_state_records_are_dropped(self):
        old = {"seen": {"Old|db1|t0": {"s": "firing", "at": int(time.time() * 1000) - 40 * 86_400_000}}}
        self.state.write_text(json.dumps(old))
        self.post({"status": "firing", "alerts": [alert()]})
        seen = json.loads(self.state.read_text())["seen"]
        self.assertNotIn("Old|db1|t0", seen)
        self.assertIn("DiskFull|db1|2026-12-23T10:00:00Z", seen)

    def test_status_falls_back_to_the_group_status(self):
        a = alert()
        del a["status"]
        self.assertEqual(self.post({"status": "firing", "alerts": [a]}), (200, {"posted": 1, "skipped": 0}))

    def test_a_broken_threads_file_is_skipped(self):
        self.threads.write_text("not json")
        self.assertEqual(self.post({"status": "firing", "alerts": [alert()]}), (200, {"posted": 0, "skipped": 1}))

    def test_the_default_topic_is_a_setting(self):
        self.write_threads({"x": "RX"})
        other = self.make_edge(EDGE_ALERTS_DEFAULT_TOPIC="x")
        self.post({"status": "firing", "alerts": [alert(topic="")]}, edge=other)
        self.assertEqual(self.posted()[0]["root_id"], "RX")

    def test_a_channel_lookup_failure_answers_502_and_is_retried(self):
        def broken(conn, method, path, body=None, token=None, timeout=None):
            if path == "/users/me":
                raise OSError("down")
            return self.api(conn, method, path, body)
        with mock.patch("aimost.mattermost.api", side_effect=broken):
            self.edge.headers = {"authorization": "Bearer " + SECRET}
            self.assertEqual(webhook.incoming(self.edge, {"status": "firing", "alerts": [alert()]}),
                             (502, {"posted": 0, "skipped": 0}))
        self.assertEqual(self.posted(), [])
        self.assertEqual(self.post({"status": "firing", "alerts": [alert()]}), (200, {"posted": 1, "skipped": 0}),
                         "not remembered: the retry posts it")

    def test_the_logs_carry_no_secret_or_token(self):
        self.post({"status": "firing", "alerts": [alert(topic="nope")]})
        self.post({"status": "firing", "alerts": [alert()]})
        joined = "\n".join(self.logs)
        self.assertNotIn(SECRET, joined)
        self.assertNotIn(BOT_TOKEN, joined)


class AuthAndSwitch(World):
    def test_wrong_or_missing_bearer_is_refused(self):
        body = {"status": "firing", "alerts": [alert()]}
        self.assertEqual(self.post(body, headers={"authorization": "Bearer nope"}), (401, {}))
        self.assertEqual(self.post(body, headers={"authorization": "Basic " + SECRET}), (401, {}))
        self.edge.headers = {}
        with mock.patch("aimost.mattermost.api", side_effect=self.api):
            self.assertEqual(webhook.incoming(self.edge, body), (401, {}))
        self.assertEqual(self.posted(), [])

    def test_no_secret_means_off(self):
        other = self.make_edge(EDGE_ALERTS_SECRET=None)
        self.assertEqual(self.post({"status": "firing", "alerts": [alert()]}, edge=other), (404, {}))
        self.assertIsNone(webhook.check(other))

    def test_half_configured_plugin_stops_the_edge(self):
        saved = list(edgemod.STARTUP_CHECKS)
        self.addCleanup(lambda: (edgemod.STARTUP_CHECKS.clear(), edgemod.STARTUP_CHECKS.extend(saved)))
        edgemod.STARTUP_CHECKS.append(webhook.check)
        other = self.make_edge(EDGE_ALERTS_FILE=None)
        self.assertIn("EDGE_ALERTS_FILE", webhook.check(other))
        self.assertIn("EDGE_ALERTS_FILE", other.check() or "", "the edge startup check stops the edge")
        self.assertEqual(self.post({"status": "firing", "alerts": [alert()]}, edge=other), (503, {}))
        for env, name in ((dict(EDGE_ALERTS_TTL_D="zero"), "EDGE_ALERTS_TTL_D"),
                          (dict(EDGE_ALERTS_TTL_D="inf"), "EDGE_ALERTS_TTL_D"),
                          (dict(EDGE_ALERTS_KEEP_D="0"), "EDGE_ALERTS_KEEP_D"),
                          (dict(EDGE_ALERTS_BOT_TOKEN=None, EDGE_ALERTS_BOT_TOKEN_FILE=str(self.tmp / "nope")),
                           "EDGE_ALERTS_BOT_TOKEN"),
                          (dict(EDGE_ALERTS_STATE=str(self.tmp / "no-such-dir" / "alerts-state.json")),
                           "EDGE_ALERTS_STATE")):
            self.assertIn(name, webhook.check(self.make_edge(**env)), env)
        self.assertIsNone(webhook.check(self.edge))
        self.assertIsNone(self.edge.check(), "the configured plugin lets the edge start")

    def test_the_token_can_come_from_a_file(self):
        tok = self.tmp / "bot-token"
        tok.write_text("file-token\n")
        other = self.make_edge(EDGE_ALERTS_BOT_TOKEN=None, EDGE_ALERTS_BOT_TOKEN_FILE=str(tok))
        self.post({"status": "firing", "alerts": [alert()]}, edge=other)
        self.assertEqual(self.tokens[-1], "file-token")

    def test_a_bad_body_is_400_and_an_empty_list_is_200(self):
        self.assertEqual(self.post({"status": "firing"}), (400, {}))
        self.assertEqual(self.post({"status": "firing", "alerts": []}), (200, {"posted": 0, "skipped": 0}))
        self.assertEqual(self.post({"alerts": ["not an object"]}), (200, {"posted": 0, "skipped": 1}))

    def test_the_route_gets_the_request_headers(self):
        saved = dict(edgemod.POST_ROUTES)
        self.addCleanup(lambda: (edgemod.POST_ROUTES.clear(), edgemod.POST_ROUTES.update(saved)))
        edgemod.POST_ROUTES[webhook.ROUTE] = webhook.incoming
        got = []
        raw = json.dumps({"status": "firing", "alerts": [alert()]}).encode()
        with mock.patch("aimost.mattermost.api", side_effect=self.api):
            self.edge.serve_post(webhook.ROUTE, raw, lambda code, obj: got.append((code, obj)),
                                 headers={"Authorization": "Bearer " + SECRET})
        self.assertEqual(got, [(200, {"posted": 1, "skipped": 0})])
        got.clear()
        with mock.patch("aimost.mattermost.api", side_effect=self.api):
            self.edge.serve_post(webhook.ROUTE, raw, lambda code, obj: got.append((code, obj)))
        self.assertEqual(got, [(401, {})])

    def test_a_direct_handle_does_not_see_the_last_requests_headers(self):
        saved = dict(edgemod.POST_ROUTES)
        self.addCleanup(lambda: (edgemod.POST_ROUTES.clear(), edgemod.POST_ROUTES.update(saved)))
        edgemod.POST_ROUTES[webhook.ROUTE] = webhook.incoming
        raw = json.dumps({"status": "firing", "alerts": []}).encode()
        with mock.patch("aimost.mattermost.api", side_effect=self.api):
            self.edge.serve_post(webhook.ROUTE, raw, lambda code, obj: None,
                                 headers={"Authorization": "Bearer " + SECRET})
            self.assertEqual(self.edge.handle(webhook.ROUTE, raw), (401, {}),
                             "a direct handle without headers sees none of the previous request's")

    def test_the_http_layer_passes_the_bearer_header(self):
        saved = dict(edgemod.POST_ROUTES)
        self.addCleanup(lambda: (edgemod.POST_ROUTES.clear(), edgemod.POST_ROUTES.update(saved)))
        edgemod.POST_ROUTES[webhook.ROUTE] = webhook.incoming
        e = self.make_edge(EDGE_LISTEN="127.0.0.1:0")
        srv = edgemod.make_server(e, reload_s=0)
        port = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        raw = json.dumps({"status": "firing", "alerts": [alert()]}).encode()
        with mock.patch("aimost.mattermost.api", side_effect=self.api):
            req = urllib.request.Request(f"http://127.0.0.1:{port}/alerts", data=raw,
                                         headers={"Authorization": "Bearer " + SECRET,
                                                  "Content-Type": "application/json"})
            with urllib.request.urlopen(req) as r:
                self.assertEqual((r.status, json.loads(r.read())), (200, {"posted": 1, "skipped": 0}))
            req = urllib.request.Request(f"http://127.0.0.1:{port}/alerts", data=raw,
                                         headers={"Content-Type": "application/json"})
            try:
                urllib.request.urlopen(req)
                self.fail("a request without the Bearer must be refused")
            except urllib.error.HTTPError as x:
                self.assertEqual(x.code, 401)
                x.close()
        self.assertEqual(len(self.posted()), 1)

    def test_the_plugin_ships_optional_and_off_until_listed(self):
        r = self.aimost("plugins")
        self.assertIn("alerts", r.stdout)
        self.assertRegex(r.stdout, r"alerts .*built-in \(optional\)")
        plugins._plugins["alerts"] = plugins.Plugin("alerts", "built-in (optional)", True, optional=True)
        self.addCleanup(plugins._plugins.pop, "alerts", None)
        self.assertFalse(plugins.enabled("alerts", None))
        self.assertTrue(plugins.enabled("alerts", {"PLUGINS": "alerts"}))
        plugins._plugins.pop("alerts")
        os.environ["AIMOST_PLUGINS"] = "alerts"
        try:
            self.assertTrue(plugins.enabled("alerts", None))
            self.assertTrue(plugins.enabled_anywhere("alerts"))
        finally:
            os.environ.pop("AIMOST_PLUGINS", None)


if __name__ == "__main__":
    unittest.main()
