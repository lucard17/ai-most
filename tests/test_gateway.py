"""The read gateway for a role without a bot (spec: extensions, authority; change role-without-bot)."""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import io
import json
import os
import sys
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer

from fakes import SessionTest
from helpers import IsolatedTest

from aimost import claude_store, cli_api, cli_thread, dialogs, gateway, paths

TOKEN_OPS = "tok-ops-SECRET"
TOKEN_GW = "tok-gw-SECRET"
KEY = "gateway-key-SECRET"
SID = "11111111-2222-3333-4444-555555555555"
SID_NOBOT = "22222222-3333-4444-5555-666666666666"
SID_NORULE = "33333333-4444-5555-6666-777777777777"


class Fake:
    """A server that records every request (headers included) and answers by a table of ``path → (status, body)``."""

    def __init__(self):
        self.requests = []
        self.answers = {}
        outer = self

        class H(BaseHTTPRequestHandler):
            def handle_any(self):
                n = int(self.headers.get("Content-Length") or 0)
                outer.requests.append({"method": self.command, "path": self.path,
                                       "auth": self.headers.get("Authorization"),
                                       "ctype": self.headers.get("Content-Type"),
                                       "headers": {k: v for k, v in self.headers.items()},
                                       "body": self.rfile.read(n)})
                status, body = outer.answers.get(self.path, (200, b"{}"))
                try:
                    self.send_response(status)
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                except OSError:
                    pass

            do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

            def log_message(self, *a):
                pass

        self.srv = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_port}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()


class GatewayBase(SessionTest):
    def setUp(self):
        super().setUp()
        self.fake = Fake()
        self.addCleanup(self.fake.close)
        c = paths.config_dir()
        (c / "connections").mkdir(parents=True)
        (c / "connections" / "t.env").write_text(
            f"URL={self.fake.url}\nOWNER=owner\nTEAM=t\nSESSIONS=ops,nobot,review,norule\n"
            f"API_GATEWAY=gw\nAPI_GATEWAY_KEY={KEY}\n")
        (c / "bots" / "t").mkdir(parents=True)
        (c / "bots" / "t" / "gw").write_text(TOKEN_GW + "\n")
        (c / "api-plugins").write_text("ai-playbooks\n")
        (c / "api-read").write_text("ops ai-playbooks /api/v1/runs/\nnobot ai-playbooks /api/v1/runs/\n"
                                    "review ai-playbooks /api/v1/runs/\n")
        self.sid = self.session("ops", sid=SID)
        self.assertTrue(claude_store.note_role("ops", self.sid))
        os.environ["CLAUDE_CODE_SESSION_ID"] = self.sid

    def connection(self, text: str) -> None:
        (paths.config_dir() / "connections" / "t.env").write_text(text)

    def run_api(self, *args, stdin=""):
        out, err = io.StringIO(), io.StringIO()
        old = sys.stdin
        sys.stdin = io.StringIO(stdin)
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = cli_api.main(list(args))
        finally:
            sys.stdin = old
        text = out.getvalue() + err.getvalue()
        self.assertNotIn(KEY, text)
        self.assertNotIn(TOKEN_GW, text)
        self.assertNotIn(TOKEN_OPS, text)
        return rc, out.getvalue(), err.getvalue()

    def audit_lines(self):
        p = gateway.audit_file()
        if not p.exists():
            return []
        return [json.loads(x) for x in p.read_text().splitlines() if x.strip()]


class Gateway(GatewayBase):
    def test_a_read_rule_allows_a_get(self):
        self.fake.answers["/plugins/ai-playbooks/api/v1/runs/run-1a2b3c4d5e6f"] = (200, b'{"run":"ok"}')
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1a2b3c4d5e6f")
        self.assertEqual((rc, out), (0, '{"run":"ok"}'), err)
        (r,) = self.fake.requests
        self.assertEqual((r["method"], r["auth"], r["body"]), ("GET", "Bearer " + TOKEN_GW, b""))
        self.assertEqual(r["headers"].get("X-Aimost-Role"), "ops")
        self.assertTrue(r["headers"].get("X-Aimost-Ts"))
        self.assertTrue(r["headers"].get("X-Aimost-Sig"))

    def test_refused_before_network(self):
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/other")
        self.assertEqual((rc, out), (3, ""), err)
        self.assertIn("no read rule", err)
        (paths.config_dir() / "api-plugins").write_text("ai-playbooks\nai-plan\n")
        rc, out, err = self.run_api("GET", "/plugins/ai-plan/api/v1/x")
        self.assertEqual((rc, out), (3, ""), err)
        sid = self.session("norule", sid=SID_NORULE)
        self.assertTrue(claude_store.note_role("norule", sid))
        os.environ["CLAUDE_CODE_SESSION_ID"] = sid
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/x")
        self.assertEqual((rc, out), (3, ""), err)
        self.assertIn("no read rule", err)
        self.assertEqual(self.fake.requests, [])

    def test_only_get(self):
        rc, out, err = self.run_api("POST", "/plugins/ai-playbooks/api/v1/runs/run-1/marks", "--data", "-",
                                    stdin='{"a":1}')
        self.assertEqual((rc, out), (3, ""), err)
        self.assertIn("GET", err)
        self.assertEqual(self.fake.requests, [])

    def test_a_role_with_a_bot_has_no_gateway(self):
        (paths.config_dir() / "bots" / "t" / "ops").write_text(TOKEN_OPS + "\n")
        (paths.config_dir() / "api-read").write_text("ops ai-playbooks /api/v1/runs/\n")
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual(rc, 0, err)
        (r,) = self.fake.requests
        self.assertEqual(r["auth"], "Bearer " + TOKEN_OPS)
        self.assertNotIn("X-Aimost-Role", r["headers"])
        self.assertNotIn("X-Aimost-Ts", r["headers"])
        self.assertNotIn("X-Aimost-Sig", r["headers"])
        self.assertEqual(self.audit_lines(), [])

    def test_a_divergent_claimed_role_audits_the_ordinary_call(self):
        (paths.config_dir() / "bots" / "t" / "ops").write_text(TOKEN_OPS + "\n")
        os.environ["AIMOST_ROLE"] = "nobot"     # claimed without a bot; the recorded session is ops, which has one
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual(rc, 0, err)
        (r,) = self.fake.requests
        self.assertEqual(r["auth"], "Bearer " + TOKEN_OPS)
        self.assertNotIn("X-Aimost-Role", r["headers"])
        lines = self.audit_lines()
        self.assertEqual(len(lines), 1)
        self.assertEqual((lines[0]["claimed"], lines[0]["role"], lines[0]["status"]), ("nobot", "ops", 200))

    def test_missing_gateway_settings(self):
        base = f"URL={self.fake.url}\nOWNER=owner\nTEAM=t\nSESSIONS=ops,nobot,review\n"
        for what, text in (("no gateway bot", base),
                           ("no key", base + "API_GATEWAY=gw\n"),
                           ("no token", base + "API_GATEWAY=ghost\nAPI_GATEWAY_KEY=some-key\n")):
            with self.subTest(what):
                self.connection(text)
                rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
                self.assertEqual((rc, out), (3, ""), err)
                self.assertTrue(err.strip())
                self.assertIn("gateway", err.lower())
        self.assertEqual(self.fake.requests, [])
        self.assertEqual(len(self.audit_lines()), 3)


class ReadRules(IsolatedTest):
    def setUp(self):
        super().setUp()
        os.environ["AIMOST_CLAUDE_HOME"] = str(self.tmp / "absent")
        os.environ["AIMOST_WAKE_LIST"] = str(self.tmp / "wake.list")
        cfg = paths.config_dir()
        cfg.mkdir(parents=True, exist_ok=True)
        self.file = cfg / "api-read"

    def allows(self, path: str, role: str = "ops", plugin: str = "ai-playbooks") -> bool:
        try:
            return gateway.allowed(role, plugin, gateway.subpath(plugin, path))
        except gateway.Refused:
            return False

    def test_matching(self):
        self.file.write_text("# read rules\n\nops ai-playbooks /api/v1/runs/\nops ai-playbooks /api/v1/runs\n")
        rules, problems, ok = gateway.read()
        self.assertEqual(problems, [])
        self.assertTrue(ok)
        self.assertEqual(len(rules), 2)
        self.assertTrue(self.allows("/plugins/ai-playbooks/api/v1/runs/run-1"))
        self.assertTrue(self.allows("/plugins/ai-playbooks/api/v1/runs"))
        self.assertFalse(self.allows("/plugins/ai-playbooks/api/v1/runsX"))
        self.assertTrue(self.allows("/plugins/ai-playbooks/api/v1/runs?x=1"))
        self.assertFalse(self.allows("/plugins/ai-playbooks/api/v1/runs/run-1", role="nobot"))

    def test_broken_file(self):
        from aimost import firstrun
        self.file.write_text("ops ai-playbooks\n")
        rules, problems, ok = gateway.read()
        self.assertEqual((rules, ok), ([], True))
        self.assertTrue(problems and "line 1" in problems[0], problems)
        self.assertFalse(self.allows("/plugins/ai-playbooks/api/v1/runs"))
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("api-read" in x and "line 1" in x for x in out), out)
        self.file.unlink()
        self.file.mkdir()
        rules, problems, ok = gateway.read()
        self.assertEqual((rules, ok), ([], False))
        self.assertFalse(self.allows("/plugins/ai-playbooks/api/v1/runs"))
        bad, out = self.lines()
        self.assertEqual(bad, 1, out)
        self.assertTrue(any("api-read" in x and "cannot be read" in x for x in out), out)

    def lines(self):
        from aimost import firstrun
        out = []
        bad = firstrun.check(out=out.append)
        return bad, out


class Assertion(GatewayBase):
    def test_signed_string(self):
        path = "/plugins/ai-playbooks/api/v1/runs/run-1?x=1"
        self.fake.answers[path] = (200, b"{}")
        rc, _, err = self.run_api("GET", path)
        self.assertEqual(rc, 0, err)
        (r,) = self.fake.requests
        ts = r["headers"]["X-Aimost-Ts"]
        want = hmac.new(KEY.encode(), "\n".join(["GET", path, "ops", ts, hashlib.sha256(b"").hexdigest()]).encode(),
                        hashlib.sha256).hexdigest()
        self.assertEqual(r["headers"]["X-Aimost-Role"], "ops")
        self.assertEqual(r["headers"]["X-Aimost-Sig"], want)
        self.assertEqual(r["headers"]["X-Aimost-Sig"], r["headers"]["X-Aimost-Sig"].lower())
        self.assertAlmostEqual(int(ts), time.time(), delta=5)
        rc, _, err = self.run_api("GET", path, "--data", "-", stdin='{"b":2}')
        self.assertEqual(rc, 0, err)
        r = self.fake.requests[-1]
        body = b'{"b":2}'
        ts = r["headers"]["X-Aimost-Ts"]
        want = hmac.new(KEY.encode(), "\n".join(["GET", path, "ops", ts, hashlib.sha256(body).hexdigest()]).encode(),
                        hashlib.sha256).hexdigest()
        self.assertEqual(r["headers"]["X-Aimost-Sig"], want)

    def test_key_never_printed(self):
        # a refusal, an allowed call and a network error: none prints the key or a token
        rc, _, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/other")
        self.assertEqual(rc, 3, err)
        rc, _, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual(rc, 0, err)
        self.fake.close()
        rc, _, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual(rc, 2, err)
        self.fake.srv = type("S", (), {"shutdown": lambda s: None, "server_close": lambda s: None})()


class Audit(GatewayBase):
    def test_one_line_per_call(self):
        self.fake.answers["/plugins/ai-playbooks/api/v1/runs/run-1"] = (200, b'{"ok":1}')
        self.assertEqual(self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")[0], 0)
        rc, _, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/nope")
        self.assertEqual(rc, 3, err)
        lines = self.audit_lines()
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines[0].get("status"), 200)
        self.assertTrue(lines[1].get("reason"))
        self.assertNotIn("status", lines[1])
        for line in lines:
            self.assertEqual((line["role"], line["conn"], line["method"]), ("ops", "t", "GET"))
            self.assertEqual(line["sid"], self.sid)
        self.assertEqual(gateway.audit_file().stat().st_mode & 0o777, 0o600)

    def test_no_secrets(self):
        self.fake.answers["/plugins/ai-playbooks/api/v1/runs/run-1"] = (200, b'{"ok":1}')
        self.assertEqual(self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")[0], 0)
        body = "BODY-SECRET-0123456789"
        rc, _, err = self.run_api("POST", "/plugins/ai-playbooks/api/v1/runs/run-1/marks", "--data", "-", stdin=body)
        self.assertEqual(rc, 3, err)
        text = gateway.audit_file().read_text()
        for s in (KEY, TOKEN_GW, TOKEN_OPS, body):
            self.assertNotIn(s, text)
        self.assertEqual(len(self.audit_lines()), 2)

    def test_http_error_and_network_error_are_audited(self):
        self.fake.answers["/plugins/ai-playbooks/api/v1/runs/run-1"] = (404, b'{"error":"gone"}')
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual((rc, out), (1, '{"error":"gone"}'), err)
        self.assertEqual(self.audit_lines()[-1].get("status"), 404)
        self.fake.close()
        rc, _, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual(rc, 2, err)
        self.assertIn("network error", self.audit_lines()[-1].get("reason", ""))
        self.fake.srv = type("S", (), {"shutdown": lambda s: None, "server_close": lambda s: None})()


class Identity(GatewayBase):
    def test_env_alone_names_no_role(self):
        os.environ.pop("CLAUDE_CODE_SESSION_ID")
        os.environ["AIMOST_ROLE"] = "ops"
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual((rc, out), (3, ""), err)
        self.assertEqual(self.fake.requests, [])
        lines = self.audit_lines()
        self.assertEqual(len(lines), 1)
        self.assertEqual(lines[0].get("claimed"), "ops")
        self.assertTrue(lines[0].get("reason"))

    def test_another_session_or_a_stale_entry(self):
        # the transcript of the recorded session id is titled another role: a read rule allows that role, yet the
        # session map has no such session for it — refused by the identity check, not by the read rules
        self.append(self.sid, {"type": "custom-title", "customTitle": "review", "sessionId": self.sid})
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual((rc, out), (3, ""), err)
        self.assertIn("recorded session", err)
        self.assertEqual(self.fake.requests, [])
        # the session map's entry for another role holds another session id — refused by the identity check too
        sid = self.session("nobot", sid=SID_NOBOT)
        m = claude_store.session_map()
        m["nobot"] = {"sid": "another-session-id", "cwd": None, "at": time.time()}
        f = claude_store.session_map_file(str(claude_store.root() / "projects"))
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(m))
        os.environ["CLAUDE_CODE_SESSION_ID"] = sid
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual((rc, out), (3, ""), err)
        self.assertIn("recorded session", err)
        self.assertEqual(self.fake.requests, [])
        lines = self.audit_lines()
        self.assertEqual(len(lines), 2)
        self.assertTrue(all("recorded session" in x.get("reason", "") for x in lines))
        # with the map entry naming this session the very same call passes (the checks above are what refused it)
        self.assertTrue(claude_store.note_role("nobot", sid))
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual(rc, 0, err)
        self.assertEqual(len(self.fake.requests), 1)
        self.assertEqual(self.fake.requests[0]["headers"]["X-Aimost-Role"], "nobot")

    def test_a_recorded_session_passes(self):
        rc, out, err = self.run_api("GET", "/plugins/ai-playbooks/api/v1/runs/run-1")
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.fake.requests[0]["headers"]["X-Aimost-Role"], "ops")


class Thread(GatewayBase):
    def run_thread(self, thread: str):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = cli_thread.main([thread])
        text = out.getvalue() + err.getvalue()
        self.assertNotIn(KEY, text)
        self.assertNotIn(TOKEN_GW, text)
        return rc, out.getvalue(), err.getvalue()

    def test_own_dialog_and_a_foreign_thread(self):
        own, foreign = "a" * 26, "b" * 26
        self.assertTrue(dialogs.record_out("ops", "t", own, "post-1", "hello", why="asked by the owner"))
        self.fake.answers[f"/api/v4/posts/{own}/thread"] = (
            200, json.dumps({"posts": {"post-1": {"id": "post-1", "user_id": "u1", "create_at": 1000,
                                                 "message": "hello"}}}).encode())
        self.fake.answers["/api/v4/users/u1"] = (200, json.dumps({"username": "ops"}).encode())
        rc, out, err = self.run_thread(own)
        self.assertEqual(rc, 0, err)
        self.assertIn("@ops: hello", out)
        first = self.fake.requests[0]
        self.assertEqual((first["path"], first["auth"]), (f"/api/v4/posts/{own}/thread", "Bearer " + TOKEN_GW))
        self.fake.requests.clear()
        rc, out, err = self.run_thread(foreign)
        self.assertEqual((rc, out), (3, ""), err)
        self.assertIn("not a dialog", err)
        self.assertEqual(self.fake.requests, [])

    def test_gateway_not_set_up_and_dialogs_off_refuse(self):
        own = "c" * 26
        self.assertTrue(dialogs.record_out("ops", "t", own, "post-1", "hello", why="asked"))
        base = "URL=%s\nOWNER=owner\nTEAM=t\nSESSIONS=ops,nobot,review,norule\n" % self.fake.url
        self.connection(base)
        rc, out, err = self.run_thread(own)
        self.assertEqual((rc, out), (3, ""), err)
        self.assertIn("gateway", err.lower())
        self.assertEqual(self.fake.requests, [])
        self.connection(base + f"API_GATEWAY=gw\nAPI_GATEWAY_KEY={KEY}\n")
        os.environ["AIMOST_DIALOGS"] = "0"
        rc, out, err = self.run_thread(own)
        self.assertEqual((rc, out), (3, ""), err)
        self.assertIn("dialog database", err)
        self.assertEqual(self.fake.requests, [])

    def test_role_with_own_bot_reads_with_own_token(self):
        own = "d" * 26
        (paths.config_dir() / "bots" / "t" / "ops").write_text(TOKEN_OPS + "\n")
        self.assertTrue(dialogs.record_out("ops", "t", own, "post-1", "hello", why="asked"))
        self.fake.answers[f"/api/v4/posts/{own}/thread"] = (
            200, json.dumps({"posts": {"post-1": {"id": "post-1", "user_id": "u1", "create_at": 1000,
                                                 "message": "hello"}}}).encode())
        self.fake.answers["/api/v4/users/u1"] = (200, json.dumps({"username": "ops"}).encode())
        rc, out, err = self.run_thread(own)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.fake.requests[0]["auth"], "Bearer " + TOKEN_OPS)
        self.assertEqual(self.audit_lines(), [])

    def test_a_divergent_claimed_role_audits_the_ordinary_read(self):
        own = "e" * 26
        (paths.config_dir() / "bots" / "t" / "ops").write_text(TOKEN_OPS + "\n")
        self.assertTrue(dialogs.record_out("ops", "t", own, "post-1", "hello", why="asked"))
        self.fake.answers[f"/api/v4/posts/{own}/thread"] = (
            200, json.dumps({"posts": {"post-1": {"id": "post-1", "user_id": "u1", "create_at": 1000,
                                                 "message": "hello"}}}).encode())
        self.fake.answers["/api/v4/users/u1"] = (200, json.dumps({"username": "ops"}).encode())
        os.environ["AIMOST_ROLE"] = "nobot"     # claimed without a bot; the recorded session is ops, which has one
        rc, out, err = self.run_thread(own)
        self.assertEqual(rc, 0, err)
        self.assertEqual(self.fake.requests[0]["auth"], "Bearer " + TOKEN_OPS)
        lines = self.audit_lines()
        self.assertTrue(lines)
        self.assertEqual((lines[0]["claimed"], lines[0]["role"], lines[0]["status"]), ("nobot", "ops", 200))


if __name__ == "__main__":
    unittest.main()
