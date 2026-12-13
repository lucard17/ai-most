"""``aimost web`` (status spec): a read-only viewer on the loopback address. Real sockets on port 0; a fake ``claude`` answers
the liveness query; the log and the inbox are written by hand, as in the trace command's tests."""

from __future__ import annotations

import http.client
import json
import os
import re
import stat
import threading
import time
import unittest
from unittest import mock

from test_trace_cli import BODY, POST, World

from aimost import cli_web, dispatch, install, paths, trace, web


def snapshot(root):
    out = {}
    for p in sorted(root.rglob("*")):
        st = p.stat()
        out[str(p)] = (st.st_mtime_ns, st.st_size, stat.S_ISDIR(st.st_mode))
    return out


class Served(World):
    """A viewer on a free loopback port, in a thread, against the test's directories."""

    def setUp(self):
        super().setUp()
        d = self.tmp / "fakebin"
        d.mkdir()
        exe = d / "claude"
        exe.write_text('#!/bin/sh\nif [ "$1" = agents ]; then cat "$(dirname "$0")/agents.json"; fi\n')
        exe.chmod(0o755)
        (d / "agents.json").write_text("[]")
        self.fake = d
        os.environ["AIMOST_CLAUDE_BIN"] = str(exe)
        self.addCleanup(os.environ.pop, "AIMOST_CLAUDE_BIN", None)
        self.cli_story()
        self.server = None
        web.live_cache_clear()

    def start(self, bind="127.0.0.1", token=None):
        self.server = web.make_server(bind, 0, token=token)
        self.port = self.server.server_address[1]
        t = threading.Thread(target=self.server.serve_forever, daemon=True)
        t.start()
        self.addCleanup(self.stop)
        return self.server

    def stop(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    def get(self, path, method="GET", host="default", headers=None, body=None):
        c = http.client.HTTPConnection("127.0.0.1" if ":" not in self.server.server_address[0] else "::1", self.port,
                                       timeout=10)
        h = dict(headers or {})
        if host != "default":
            h["Host"] = host
        try:
            c.request(method, path, body=body, headers=h)
            r = c.getresponse()
            return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read().decode("utf-8")
        finally:
            c.close()


class Bind(Served):
    def test_default_is_loopback(self):
        s = self.start()
        self.assertEqual(s.server_address[0], "127.0.0.1")

    def test_ipv6_loopback(self):
        try:
            self.start("::1")
        except OSError:
            self.skipTest("no ipv6 loopback")
        self.assertEqual(self.get("/", host=f"[::1]:{self.port}")[0], 200)

    def test_another_address_is_refused(self):
        for bad in ("0.0.0.0", "192.168.1.5", "::", "example.com", ""):
            with self.assertRaises(ValueError, msg=bad):
                web.make_server(bad, 0)

    def test_cli_refuses_with_exit_2_and_serves_nothing(self):
        r = self.aimost("web", "--bind", "0.0.0.0", "--port", "0")
        self.assertEqual(r.returncode, 2)
        self.assertIn("loopback", r.stderr)
        self.assertEqual(cli_web.main(["--bind", "10.0.0.1"]), 2)
        self.assertEqual(cli_web.main(["--port", "99999"]), 2)

    def test_the_command_is_registered(self):
        self.assertIn("usage", self.aimost("web", "--help").stdout.lower())


class Host(Served):
    def test_foreign_host_is_403_without_a_page(self):
        self.start()
        for h in ("evil.example", f"evil.example:{self.port}", "127.0.0.1", "127.0.0.1:1", "", f"localhost.evil:{self.port}"):
            st, _, body = self.get("/", host=h)
            self.assertEqual(st, 403, h)
            self.assertNotIn("alice", body)

    def test_the_bound_names_are_accepted(self):
        self.start()
        for h in (f"127.0.0.1:{self.port}", f"localhost:{self.port}"):
            self.assertEqual(self.get("/", host=h)[0], 200, h)


class Methods(Served):
    def test_write_verbs_are_405_and_nothing_changes(self):
        self.start()
        before = snapshot(self.tmp / "state")
        for m in ("POST", "PUT", "DELETE", "PATCH", "OPTIONS"):
            st, h, _ = self.get("/", method=m, body="x=1" if m != "OPTIONS" else None)
            self.assertEqual(st, 405, m)
            self.assertEqual(h.get("allow"), "GET, HEAD")
        self.assertEqual(snapshot(self.tmp / "state"), before)

    def test_head_has_the_headers_and_no_body(self):
        self.start()
        st, h, body = self.get("/", method="HEAD")
        self.assertEqual((st, body), (200, ""))
        self.assertGreater(int(h["content-length"]), 100)

    def test_headers_on_every_answer(self):
        self.start()
        for path, kw in (("/", {}), ("/nope", {}), ("/", {"method": "POST"}), ("/", {"host": "evil.example"})):
            _, h, _ = self.get(path, **kw)
            self.assertEqual(h["cache-control"], "no-store")
            self.assertEqual(h["x-content-type-options"], "nosniff")
            self.assertEqual(h["x-frame-options"], "DENY")
            self.assertEqual(h["content-security-policy"], "default-src 'none'; style-src 'unsafe-inline'")
            self.assertFalse([k for k in h if k.startswith("access-control-")], path)

    def test_an_unknown_page_is_404(self):
        self.start()
        self.assertEqual(self.get("/etc/passwd")[0], 404)
        self.assertEqual(self.get("/story/../../x")[0], 404)


class Pages(Served):
    def test_no_script_and_no_remote_resource(self):
        self.start()
        for path in ("/", "/events", f"/story/{POST}", "/logs"):
            st, h, body = self.get(path)
            self.assertEqual(st, 200, path)
            self.assertTrue(h["content-type"].startswith("text/html"))
            low = body.lower()
            self.assertNotIn("<script", low)
            self.assertNotRegex(low, r"(src|href)=\"https?://")
            self.assertNotIn("<link", low)


class Roles(Served):
    def test_a_cli_role_with_three_unread(self):
        self.event("alice", post="a" * 26, ago=300)
        self.event("alice", post="b" * 26, ago=200)
        self.cursor("alice", 0)
        self.start()
        (self.fake / "agents.json").write_text(json.dumps([{"name": "alice", "sessionId": "S", "status": "idle"}]))
        st, _, body = self.get("/")
        row = re.search(r"<tr><td>alice</td>.*?</tr>", body, re.S).group(0)
        self.assertIn("cli", row)
        self.assertIn(self.label_text(), row)
        self.assertRegex(row, r"<td class=\"n\">3</td>")
        self.assertIn("yes", row)


    def test_live_is_unknown_when_the_query_does_not_answer(self):
        self.start()
        (self.fake / "claude").write_text("#!/bin/sh\nexit 1\n")
        web.live_cache_clear()
        self.assertRegex(self.get("/")[2], r"<tr><td>alice</td>.*unknown.*</tr>")

    def test_live_is_cached_for_fifteen_seconds(self):
        self.start()
        web.live_cache_clear()
        with mock.patch.object(dispatch, "agents_list", return_value=[]) as q:
            self.get("/")
            self.get("/")
        self.assertEqual(q.call_count, 1)
        with mock.patch.object(dispatch, "agents_list", return_value=[]) as q, \
                mock.patch.object(web.time, "time", return_value=time.time() + 16):
            self.get("/")
        self.assertEqual(q.call_count, 1, "after the 15 s it asks again")

    def test_last_wake_and_its_end(self):
        self.rec("wake-sent", 500, src="dispatch", role="alice", lines=[1, 1],
                 data={"kind": "message", "adapter": "claude", "result": "ok"})
        self.rec("wake-verdict", 200, src="dispatch", role="alice", data={"result": "not-read", "seconds": 300, "kind": "message"})
        self.start()
        row = re.search(r"<tr><td>alice</td>.*?</tr>", self.get("/")[2], re.S).group(0)
        self.assertIn("not-read", row)


class Events(Served):
    def test_timeline_newest_first_with_filters(self):
        self.rec("not-routed", 100, role="bob", post="z" * 26, thread="y" * 26, data={"rule": "muted"}, why="the thread is muted by bob")
        self.start()
        body = self.get("/events")[2]
        self.assertLess(body.index("not-routed"), body.index("wake-skipped"), "newest first")
        body = self.get("/events?code=wake-skipped")[2]
        self.assertIn("wake-skipped", body)
        self.assertNotIn("not-routed", body)
        self.assertIn("alice", self.get("/events?role=alice")[2])
        self.assertNotIn("not-routed", self.get("/events?role=alice")[2])
        self.assertIn("not-routed", self.get("/events?post=" + "z" * 26)[2])
        self.assertIn("not-routed", self.get("/events?thread=" + "y" * 26)[2])
        self.assertIn("not-routed", self.get("/events?q=muted")[2])
        self.assertNotIn("wake-skipped", self.get("/events?q=muted")[2])
        self.assertIn("not-routed", self.get("/events?since=2m")[2])
        self.assertNotIn("not-routed", self.get("/events?since=1m")[2], "100 s old")
        self.assertEqual(self.get("/events?since=garbage")[0], 400)

    def test_at_most_200_rows(self):
        for i in range(230):
            self.rec("routed", 3000 - i, role="carol", post=f"{i:026d}", data={"rule": "mention"})
        self.start()
        self.assertEqual(self.get("/events?role=carol")[2].count("<tr class=\"r\">"), 200)

    def test_it_agrees_with_the_command(self):
        self.start()
        _, out, _ = self.run_trace(POST)
        page = self.get(f"/story/{POST}")[2]
        import html
        flat = html.unescape(re.sub(r"<[^>]+>", "", page))
        for line in out.strip().splitlines():
            if "(no change)" in line:     # the trace's own row carries the clock of the moment it is asked
                self.assertIn("(no change)", flat)
                continue
            self.assertIn(line.strip(), flat, "the page shows what the command prints")
        last = out.strip().splitlines()[-1]
        self.assertTrue(last.startswith("=> not woken:"))
        self.assertIn(last, flat)

    def test_story_of_nothing_is_404(self):
        self.start()
        self.assertEqual(self.get("/story/" + "q" * 26)[0], 404)

    def test_story_of_a_role(self):
        self.start()
        self.assertIn("=&gt; not woken", self.get("/story/alice")[2])


class Escaping(Served):
    def test_a_hostile_preview_is_text_and_the_address_is_redacted(self):
        self.rec("routed", 50, role="bob", post="h" * 26,
                 preview="<script>alert(1)</script> write to eve@example.com <img src=x onerror=1>", data={"rule": "mention"})
        self.start()
        for path in ("/events", "/story/" + "h" * 26):
            body = self.get(path)[2]
            self.assertNotIn("<script>alert", body)
            self.assertNotIn("<img", body)
            self.assertIn("&lt;script&gt;", body)
            self.assertNotIn("eve@example.com", body)

    def test_a_secret_in_a_stored_record_is_redacted_again(self):
        tok = "tok" + "9" * 30
        d = paths.config_dir() / "bots" / "work"
        d.mkdir(parents=True)
        (d / "alice").write_text(tok + "\n")
        (paths.config_dir() / "connections").mkdir()
        (paths.config_dir() / "connections" / "work.env").write_text("URL=http://127.0.0.1:1\nTEAM=t\nOWNER=o\nSESSIONS=alice\n")
        self.rec("routed", 50, role="bob", post="s" * 26, why=f"leaked {tok} and password=hunter2hunter2", data={"rule": "mention"})
        self.start()
        body = self.get("/events")[2]
        self.assertNotIn(tok, body)
        self.assertNotIn("hunter2hunter2", body)

    def test_a_role_name_in_a_query_is_escaped(self):
        self.start()
        body = self.get("/events?role=%22%3E%3Cscript%3E1%3C/script%3E")[2]
        self.assertNotIn("<script>1", body)


class Logs(Served):
    def put_log(self, text):
        d = paths.inbox_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "dispatch.log").write_text(text)

    def test_fixed_units_and_the_file(self):
        self.put_log("2026-12-04 10:00:00 wake alice — mode cli\n" + "2026-12-04 10:00:01 mail eve@example.com\n")
        self.start()
        seen = []

        def fake(argv, **kw):
            seen.append((argv, kw))
            return mock.Mock(returncode=0, stdout=f"{argv[3]} line 1\ntoken=abcdef1234567890abcdef\n", stderr="")
        with mock.patch.object(web.subprocess, "run", fake):
            st, _, body = self.get("/logs?unit=evil.service&u=x&-n=9")
        self.assertEqual(st, 200)
        self.assertEqual([a[3] for a, _ in seen], list(install.CORE_UNITS))
        for a, kw in seen:
            self.assertEqual(a[:3] + a[4:], ["journalctl", "--user", "-u", "-n", "200", "--no-pager", "-o", "short-iso"])
            self.assertEqual(kw["timeout"], web.JOURNAL_S)
            self.assertNotIn("evil", " ".join(a))
        self.assertIn("aimost-link.service line 1", body)
        self.assertIn("wake alice", body)
        self.assertNotIn("eve@example.com", body)
        self.assertNotIn("abcdef1234567890abcdef", body)

    def test_without_a_journal_the_file_alone(self):
        self.put_log("2026-12-04 10:00:00 wake alice — mode cli\n")
        self.start()
        with mock.patch.object(web.subprocess, "run", side_effect=FileNotFoundError("journalctl")):
            st, _, body = self.get("/logs")
        self.assertEqual(st, 200)
        self.assertIn("journal is not available", body)
        self.assertIn("wake alice", body)

    def test_a_slow_journal_is_bounded(self):
        self.start()
        with mock.patch.object(web.subprocess, "run", side_effect=web.subprocess.TimeoutExpired("journalctl", 5)):
            self.assertIn("did not answer", self.get("/logs")[2])

    @unittest.skipIf(os.name == "nt", "the journal is systemd's: a Windows machine has no journalctl to be slow")
    def test_a_slow_journalctl_is_answered_not_cut_by_the_request_deadline(self):
        stub = self.fake / "journalctl"
        stub.write_text("#!/bin/sh\nsleep 5\n")
        stub.chmod(0o755)
        self.put_log("2026-12-04 10:00:00 wake alice\n")
        self.start()
        with mock.patch.dict(os.environ, {"PATH": f"{self.fake}:{os.environ['PATH']}"}), \
                mock.patch.object(web, "REQUEST_S", 2.0), mock.patch.object(web, "JOURNAL_S", 1):
            st, _, body = self.get("/logs")
        self.assertEqual(st, 200)
        self.assertEqual(body.count("the journal did not answer"), len(install.CORE_UNITS))
        self.assertIn("wake alice", body)

    def test_the_request_deadline_still_cuts_a_stalled_client(self):
        import socket
        self.start()
        with mock.patch.object(web, "REQUEST_S", 0.5):
            c = socket.create_connection(("127.0.0.1", self.port), timeout=5)
            c.sendall(b"GET / HTTP/1.1\r\nHost: x")          # never finished
            t = time.time()
            self.assertEqual(c.recv(10), b"")
            self.assertLess(time.time() - t, 3)
            c.close()

    def test_the_file_tail_is_64_kib(self):
        self.put_log("OLDEST-LINE\n" + "x" * 100 + "\n" + ("filler line\n" * 8000) + "NEWEST-LINE\n")
        self.start()
        with mock.patch.object(web.subprocess, "run", side_effect=FileNotFoundError):
            body = self.get("/logs")[2]
        self.assertIn("NEWEST-LINE", body)
        self.assertNotIn("OLDEST-LINE", body)


class NoWrites(Served):
    def test_every_page_view_leaves_the_state_untouched(self):
        self.event("alice", post="a" * 26)
        self.rec("wake-sent", 500, src="dispatch", role="alice", lines=[1, 1], data={"kind": "message", "adapter": "claude", "result": "ok"})
        paths.inbox_dir().mkdir(parents=True, exist_ok=True)
        (paths.inbox_dir() / "dispatch.log").write_text("a line\n")
        os.makedirs(paths.config_dir(), exist_ok=True)
        before = (snapshot(self.tmp / "state"), snapshot(self.tmp / "config"))
        self.start()
        web.live_cache_clear()
        with mock.patch.object(web.subprocess, "run", side_effect=FileNotFoundError):
            for path in ("/", "/events", "/events?role=alice&q=x", f"/story/{POST}", "/story/alice", "/logs", "/nope"):
                self.get(path)
        self.assertEqual((snapshot(self.tmp / "state"), snapshot(self.tmp / "config")), before)

    def test_a_viewer_on_an_empty_machine_creates_nothing(self):
        import shutil
        shutil.rmtree(self.tmp / "state")
        self.start()
        web.live_cache_clear()
        with mock.patch.object(web.subprocess, "run", side_effect=FileNotFoundError):
            for path in ("/", "/events", "/logs"):
                self.assertEqual(self.get(path)[0], 200)
        self.assertFalse((self.tmp / "state").exists())

    def test_the_log_off_is_said(self):
        import shutil
        shutil.rmtree(paths.trace_dir())
        os.environ["AIMOST_TRACE"] = "0"
        self.addCleanup(os.environ.pop, "AIMOST_TRACE", None)
        self.start()
        self.assertIn("AIMOST_TRACE=0", self.get("/events")[2])


class Token(Served):
    def test_without_a_token_nothing_is_asked(self):
        self.start()
        self.assertEqual(self.get("/")[0], 200)

    def test_a_token_is_required_and_then_kept_in_a_cookie(self):
        self.start(token="s3cr3t-token-value")
        self.assertEqual(self.get("/")[0], 401)
        self.assertEqual(self.get("/?token=wrong")[0], 401)
        st, h, body = self.get("/?token=s3cr3t-token-value")
        self.assertEqual(st, 200)
        self.assertIn("httponly", h["set-cookie"].lower())
        self.assertIn("samesite=strict", h["set-cookie"].lower())
        cookie = h["set-cookie"].split(";")[0]
        self.assertEqual(self.get("/events", headers={"Cookie": cookie})[0], 200)
        self.assertNotIn("s3cr3t-token-value", body)

    def test_the_token_does_not_unlock_a_foreign_host(self):
        self.start(token="s3cr3t-token-value")
        self.assertEqual(self.get("/?token=s3cr3t-token-value", host="evil.example")[0], 403)


class Limits(Served):
    def test_a_long_search_is_refused_and_a_short_one_is_cheap(self):
        self.start()
        t = time.time()
        st, _, body = self.get("/events?q=" + "a." * 10000)
        self.assertEqual(st, 400)
        self.assertIn("200", body)
        self.assertEqual(self.get("/events?q=" + "a" * 200)[0], 200)
        self.assertEqual(self.get("/events?q=" + "a" * 201)[0], 400)
        self.assertLess(time.time() - t, 3)

    def test_a_stalled_or_dribbling_client_is_cut_off(self):
        import socket
        with mock.patch.object(web, "REQUEST_S", 0.5):
            self.start()
            s = socket.create_connection(("127.0.0.1", self.port), timeout=5)
            self.addCleanup(s.close)
            s.sendall(b"GET / HTTP/1.1\r\nHost: x")      # never finished
            t = time.time()
            self.assertEqual(s.recv(100), b"", "closed by the server")
            self.assertLess(time.time() - t, 3)

    def test_connections_over_the_cap_are_closed_unanswered(self):
        import socket
        with mock.patch.object(web, "MAX_CONNECTIONS", 3), mock.patch.object(web, "REQUEST_S", 3):
            self.start()
            socks = [socket.create_connection(("127.0.0.1", self.port), timeout=5) for _ in range(12)]
            for s in socks:
                self.addCleanup(s.close)
            time.sleep(0.5)
            closed = 0
            for s in socks:
                s.settimeout(0.3)
                try:
                    if s.recv(10) == b"":
                        closed += 1
                except socket.timeout:
                    pass
            self.assertEqual(closed, 9, "three held, the rest refused at once")
            self.assertLessEqual(threading.active_count(), 12)


if __name__ == "__main__":
    unittest.main()
