"""The decision log (delivery spec: "Every delivery decision leaves one record", "The decision log never costs a delivery",
"The decision log is bounded and private"): the record, the redactor, rotation, the writer's failures, concurrent writers,
the reader."""

from __future__ import annotations

import errno
import io
import json
import os
import stat
import subprocess
import sys
import time
import unittest
from contextlib import redirect_stderr
from unittest import mock

from helpers import SRC, IsolatedTest

from aimost import paths, trace


def log_path():
    return paths.trace_dir() / "decisions.jsonl"


def lines():
    return log_path().read_text(encoding="utf-8").splitlines()


def last():
    return json.loads(lines()[-1])


class Record(IsolatedTest):
    def test_fields_in_order_and_absent_keys_omitted(self):
        trace.record("routed", src="link", role="alice", conn="work", post="p" * 26, thread="p" * 26, channel="ops",
                     from_="bob", sender="person", why="bob mentioned the bot", preview="hello", data={"rule": "mention"})
        r = last()
        self.assertEqual(list(r), ["v", "at", "src", "code", "role", "conn", "post", "thread", "channel", "from", "sender",
                                   "why", "preview", "data"])
        self.assertEqual((r["v"], r["src"], r["code"], r["from"]), (1, "link", "routed", "bob"))
        self.assertRegex(r["at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d[+-]\d\d:\d\d$")

    def test_line_and_lines(self):
        trace.record("event-written", src="inbox", role="a", line=41)
        trace.record("read", src="inbox", role="a", lines=[41, 43], data={"reader": "hook"})
        self.assertEqual(json.loads(lines()[0])["line"], 41)
        self.assertEqual(last()["lines"], [41, 43])

    def test_files_are_private(self):
        trace.record("routed", src="link", role="a")
        self.assertMode(os.stat(paths.trace_dir()), 0o700)
        self.assertMode(os.stat(log_path()), 0o600)

    def test_trace_dir_follows_the_env(self):
        self.assertEqual(paths.trace_dir(), paths.state_dir() / "trace")
        os.environ["AIMOST_TRACE_DIR"] = str(self.tmp / "elsewhere")
        trace.record("routed", src="link")
        self.assertTrue((self.tmp / "elsewhere" / "decisions.jsonl").exists())

    def test_preview_is_cut_at_80_after_redaction(self):
        trace.record("routed", src="link", preview="word " * 100)
        self.assertEqual(len(last()["preview"]), 80)
        trace.record("routed", src="link", preview="a\n\n  b\t\tc")
        self.assertEqual(last()["preview"], "a b c", "whitespace collapsed")
        trace.record("routed", src="link", preview="x" * 70 + " mail me at bob@example.com now")
        self.assertNotIn("example.com", last()["preview"])
        self.assertNotIn("bob@", last()["preview"])

    def test_preview_retuned_and_off(self):
        os.environ["AIMOST_TRACE_PREVIEW"] = "10"
        trace.record("routed", src="link", preview="0123456789abcdef")
        self.assertEqual(last()["preview"], "0123456789")
        os.environ["AIMOST_TRACE_PREVIEW"] = "0"
        trace.record("routed", src="link", preview="secret talk")
        self.assertNotIn("preview", last())

    def test_no_message_body_beyond_the_preview(self):
        body = "long body " * 500
        trace.record("event-written", src="inbox", preview=body, why=body)
        raw = lines()[-1]
        self.assertLessEqual(len(last()["preview"]), 80)
        self.assertLess(len(raw.encode()), 4001)

    def test_a_record_is_at_most_4000_bytes(self):
        trace.record("wake-skipped", src="dispatch", why="я" * 5000, preview="ж" * 5000,
                     data={"reason": "busy", "note": "z" * 9000})
        raw = lines()[-1]
        self.assertLessEqual(len(raw.encode("utf-8")), 4000)
        r = json.loads(raw)
        self.assertEqual(r["code"], "wake-skipped")
        self.assertEqual(r["data"]["reason"], "busy", "small data values survive the cut")

    def test_a_record_far_over_the_cap_is_still_one_whole_line(self):
        trace.record("wake-skipped", src="dispatch", data={f"k{i}": "v" * 100 for i in range(200)})
        raw = lines()[-1]
        self.assertLessEqual(len(raw.encode("utf-8")), 4000)
        self.assertEqual(json.loads(raw)["code"], "wake-skipped")

    def test_off_is_a_no_op(self):
        os.environ["AIMOST_TRACE"] = "0"
        trace.record("routed", src="link", role="a")
        self.assertFalse(paths.trace_dir().exists())

    def test_every_string_of_data_and_why_is_redacted(self):
        trace.record("wake-skipped", src="dispatch", why="registry says token=abc123def456 bad",
                     data={"error": "Bearer abcdefghijklmnop failed", "n": 3})
        r = last()
        self.assertNotIn("abc123def456", json.dumps(r))
        self.assertNotIn("abcdefghijklmnop", json.dumps(r))
        self.assertEqual(r["data"]["n"], 3)

    def test_unserializable_values_do_not_raise(self):
        trace.record("routed", src="link", data={"x": object(), "y": {1, 2}})
        self.assertEqual(last()["code"], "routed")


class Redact(IsolatedTest):
    def test_email(self):
        self.assertEqual(trace.redact("write to bob.s+x@mail.example.org please"), "write to <email> please")

    def test_key_value_secrets(self):
        self.assertEqual(trace.redact("token=abc123 ok"), "token=<redacted> ok")
        self.assertEqual(trace.redact("API_KEY: s3cr3tvalue"), "API_KEY: <redacted>")
        self.assertEqual(trace.redact("password = hunter22"), "password = <redacted>")
        self.assertEqual(trace.redact('secret="two words"'), 'secret=<redacted>')
        self.assertNotIn("hunter22", trace.redact("db passwd=hunter22;"))

    def test_token_shapes(self):
        for tok in ("ghp_" + "a1B2c3D4e5" * 4, "glpat-" + "x1y2z3" * 4, "xoxb-12345-abcdefg", "sk-" + "q9w8e7r6" * 3,
                    "AKIA" + "ABCDEFGH23456789", "Bearer abcdef1234567890",
                    "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"):
            out = trace.redact(f"see {tok} here")
            self.assertNotIn(tok.split()[-1], out, tok)
            self.assertTrue(out.startswith("see ") and out.endswith(" here"), out)

    def test_url_credentials(self):
        out = trace.redact("clone https://bob:pa55w0rd@git.example.org/x.git now")
        self.assertNotIn("pa55w0rd", out)
        self.assertNotIn("bob:", out)
        self.assertIn("git.example.org/x.git", out)

    def test_pem_block(self):
        pem = "-----BEGIN PRIVATE KEY-----\nMIIEvQIBADANBgkqhkiG9w0BAQEFAASC\nabcd\n-----END PRIVATE KEY-----"
        out = trace.redact(f"before {pem} after")
        self.assertNotIn("MIIEvQ", out)
        self.assertTrue(out.startswith("before ") and out.endswith(" after"))

    def test_probable_key_but_not_a_post_id(self):
        pid = "7ge1w4xk9fnqijc8mzd5ro3tya"
        self.assertEqual(trace.redact(f"post {pid}"), f"post {pid}")
        key = "A1b2C3d4" * 5
        self.assertNotIn(key, trace.redact(f"key {key}"))
        self.assertEqual(trace.redact("a" * 40), "a" * 40, "no digit — a word, not a key")

    def test_authorization_basic_and_scheme_values(self):
        for text, secret in (("Authorization: Basic dXNlcjpwYXNzd29yZA==", "dXNlcjpw"),
                             ("curl -H 'Authorization: Basic dXNlcjpwYXNz' x", "dXNlcjpw"),
                             ("authorization: token ghp_" + "a" * 28, "ghp_aaaa")):
            self.assertNotIn(secret, trace.redact(text), text)

    def test_json_form_of_a_secret(self):
        out = trace.redact('{"password":"hunter2","user":"bob"}')
        self.assertNotIn("hunter2", out)
        self.assertIn('"user"', out)
        self.assertNotIn("hunter3", trace.redact("{'api_key': 'hunter3'}"))

    def test_url_credentials_with_an_at_in_the_password(self):
        out = trace.redact("https://user:pa@ss@host/x")
        self.assertEqual(out, "https://<credentials>@host/x")

    def test_a_link_with_a_post_id_is_kept(self):
        pid = "7ge1w4xk9fnqijc8mzd5ro3tya"
        for link in (f"https://chat.example.org/team/pl/{pid}", f"/team/pl/{pid}", f"/api/v4/posts/{pid}/thread"):
            self.assertIn(pid, trace.redact(f"see {link} now"), link)
        key = "A1b2C3d4" * 5
        self.assertNotIn(key, trace.redact(f"https://h/x/{key}"))

    def test_every_pattern_is_linear_on_adversarial_input(self):
        pats = [trace._PEM, trace._URL_CRED, trace._BEARER, trace._SHAPES, trace._KV, trace._EMAIL, trace._LONG]
        pieces = ["a.", "a-", "a", ".", "a@", "token", "token=", "a:", "eyJ-", "eyJ.", "Bearer ", "://", "a://", "-----BEGIN A-----",
                  "a" * 31 + ".", "ghp_", "x@", "a=b&", " ", "\n", "a/", "1a"]
        for piece in pieces:
            text = piece * (20000 // len(piece))
            for pat in pats:
                t = time.perf_counter()
                pat.sub("", text)
                dt = time.perf_counter() - t
                self.assertLess(dt, 0.25, f"{pat.pattern[:30]!r} on {piece!r}: {dt:.2f}s")
        t = time.perf_counter()
        trace.redact("a." * 10000)
        self.assertLess(time.perf_counter() - t, 0.5)

    def test_a_long_flat_text_costs_next_to_nothing_in_the_record(self):
        t = time.perf_counter()
        trace.record("routed", src="link", preview="a." * 8000, why="a." * 8000, data={"k": "a." * 8000})
        self.assertLess(time.perf_counter() - t, 0.1)
        self.assertEqual(len(last()["preview"]), 80)

    def test_a_secret_across_the_preview_cut_is_still_masked(self):
        tok = "ghp_" + "a1B2c3D4e5" * 4
        for pad in range(60, 80):
            trace.record("routed", src="link", preview="x" * pad + " " + tok)
            self.assertNotIn("ghp_a", last()["preview"])
            self.assertNotIn("a1B2c3D4", last()["preview"])

    def test_a_secret_far_past_shortened_text_does_not_leak_across_the_cut(self):
        toks = " ".join("ghp_" + "a1B2c3D4e5" * 4 for _ in range(16))
        for tail in ('password="Hunter2secret-long-value"', "Authorization: Bearer QWxhZGRpbjpvcGVuIHNlc2FtZQ", "https://alice:Sup3rSecret@host/x",
                     "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA" + "x" * 300 + "\n-----END RSA PRIVATE KEY-----"):
            for pad in range(0, 60, 7):
                text = toks + " " * (1 + pad) + tail
                trace.record("routed", src="link", why=text, data={"k": text})
                rec = last()
                for out in (rec["why"], rec["data"]["k"]):
                    for bad in ("Hunter", "QWxhZGRp", "alice:Su", "Sup3r", "BEGIN RSA", "MIIEow"):
                        self.assertNotIn(bad, out, (tail[:20], pad))

    def test_a_long_pem_is_masked_to_its_end(self):
        pem = "-----BEGIN PRIVATE KEY-----\n" + "MIIEvQIBADANBgkqhkiG9w0B\n" * 80
        self.assertEqual(trace.redact("a " + pem), "a <pem>")
        self.assertEqual(trace.redact("a " + pem + "-----END PRIVATE KEY----- z"), "a <pem> z")
        trace.record("routed", src="link", why="x" * 20 + pem)
        self.assertNotIn("MIIE", last()["why"])

    def test_long_quoted_and_bearer_values_are_masked_whole(self):
        words, flat = "hunter two words " * 60, "qwertyuiop" * 500
        for text in (f'password="{words}" end', f"password='{words}' end", f'token="{words}',
                     f"Authorization: Bearer {flat} end", f"secret={flat} end", f"api_key={flat}"):
            out = trace.redact(text)
            for bad in ("hunter", "words", "qwerty", "uiop"):
                self.assertNotIn(bad, out, text[:30])
        self.assertTrue(trace.redact(f"Bearer {flat} end").endswith(" end"))

    def test_file_paths_stay_readable(self):
        for p in ("docs/plans/message-trace-redaction-and-viewer-2026-12.md", "src/aimost/trace_story_with_a_long_name_2.py",
                  "/usr/lib/python3/dist-packages/aimost/some_module_x1/very_long_directory_name.py"):
            self.assertEqual(trace.redact(f"see {p} now"), f"see {p} now", p)
        key = "A1b2C3d4" * 5
        self.assertNotIn(key, trace.redact(f"docs/plans/{key}/x.md"))

    def test_a_path_is_readable_only_if_every_segment_is_ordinary(self):
        for p in ("src/aimost/trace.py", "/usr/lib/python3/x.py", "docs/plans/message-trace-impl-design-2026-12-04.md"):
            self.assertEqual(trace.redact(f"see {p} now"), f"see {p} now", p)
        for secret, text in (("wJalrXUtnFEMI", "aws wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY.next"),
                             ("aB3dE5gH7jK9mN1p", "k/aB3dE5gH7jK9mN1p-qR3sT5vW7xY9zA1b.txt"),
                             ("K7MDENG", "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY.next")):
            out = trace.redact(text)
            self.assertNotIn(secret, out, text)
            self.assertNotIn("bPxRfi", out, text)

    def test_the_bridges_own_secrets_wherever_they_appear(self):
        cd = self.tmp / "config"
        (cd / "bots" / "work").mkdir(parents=True)
        (cd / "bots" / "work" / "alice").write_text("tok-Alice-0001\n")
        (cd / "connections").mkdir()
        (cd / "connections" / "work.env").write_text("URL=https://chat.example\nOWNER=l\nEDGE_SECRET=edgesecret-xyz\n")
        trace.reset()
        out = trace.redact("the bot tok-Alice-0001 and edgesecret-xyz were pasted; short abc stays")
        self.assertNotIn("tok-Alice-0001", out)
        self.assertNotIn("edgesecret-xyz", out)
        self.assertIn("short abc stays", out)

    def test_a_secret_is_cleaned_in_a_record(self):
        cd = self.tmp / "config"
        (cd / "bots" / "work").mkdir(parents=True)
        (cd / "bots" / "work" / "alice").write_text("tok-Alice-0001\n")
        (cd / "connections").mkdir()
        (cd / "connections" / "work.env").write_text("URL=https://chat.example\nOWNER=l\n")
        trace.reset()
        trace.record("routed", src="link", why="used tok-Alice-0001", preview="mail bob@example.com token=zzz999")
        raw = lines()[-1]
        for bad in ("tok-Alice-0001", "bob@example.com", "zzz999"):
            self.assertNotIn(bad, raw)
        self.assertIn("<email>", raw)
        self.assertIn("token=<redacted>", raw)


class Rotation(IsolatedTest):
    def setUp(self):
        super().setUp()
        os.environ["AIMOST_TRACE_MAX_BYTES"] = "2000"

    def names(self):
        return sorted(p.name for p in paths.trace_dir().iterdir() if p.name.startswith("decisions"))

    def test_rotation_keeps_three_files_and_the_newest_records(self):
        for i in range(120):
            trace.record("routed", src="link", role="a", post=f"{i:026d}", why="w" * 40)
        self.assertEqual(self.names(), ["decisions.jsonl", "decisions.jsonl.1", "decisions.jsonl.2"])
        for n in self.names():
            self.assertLessEqual((paths.trace_dir() / n).stat().st_size, 2000 + 400, n)
        recs = trace.read_all()
        posts = [r["post"] for r in recs]
        self.assertEqual(posts[-1], f"{119:026d}", "the newest record is never dropped")
        self.assertEqual(posts, sorted(posts), "oldest first across the files")
        self.assertEqual(posts, [f"{i:026d}" for i in range(int(posts[0]), 120)], "no hole in the kept tail")
        self.assertLess(len(posts), 120, "the oldest are gone")
        self.assertMode(os.stat(paths.trace_dir() / "decisions.jsonl.1"), 0o600)

    def test_a_writer_that_cannot_take_the_lock_appends_and_goes_on(self):
        from aimost import oslock as fcntl
        os.environ["AIMOST_TRACE_MAX_BYTES"] = "1000"
        trace.record("routed", src="link", post="0" * 26, why="w" * 450)
        trace.record("routed", src="link", post="1" * 26, why="w" * 450)       # over the cap now
        with open(paths.trace_dir() / ".lock", "a") as lk:
            fcntl.flock(lk, fcntl.LOCK_EX)
            t = time.time()
            trace.record("routed", src="link", post="2" * 26)
            self.assertLess(time.time() - t, 1.0, "no waiting for the lock")
        self.assertEqual(json.loads(lines()[-1])["post"], "2" * 26)
        self.assertFalse((paths.trace_dir() / "decisions.jsonl.1").exists(), "nobody else could rotate")

    def test_a_file_that_vanishes_under_the_rotation_loses_no_record(self):
        os.environ["AIMOST_TRACE_MAX_BYTES"] = "1000"
        trace.record("routed", src="link", post="0" * 26, why="w" * 450)
        trace.record("routed", src="link", post="1" * 26, why="w" * 450)       # over the cap
        real = os.stat
        seen = []

        def racing(path, *a, **kw):
            if str(path).endswith("decisions.jsonl"):
                seen.append(1)
                if len(seen) == 2:            # the look under the lock, after _append's own look
                    os.remove(path)           # another writer rotated it between the two looks
            return real(path, *a, **kw)
        err = io.StringIO()
        with mock.patch("os.stat", racing), redirect_stderr(err):
            trace.record("routed", src="link", post="2" * 26)
        self.assertEqual(err.getvalue(), "")
        self.assertEqual(json.loads(lines()[-1])["post"], "2" * 26)

    def test_a_zero_or_negative_cap_does_not_switch_rotation_off(self):
        for bad in ("0", "-5"):
            os.environ["AIMOST_TRACE_MAX_BYTES"] = bad
            self.assertEqual(trace._cap(), trace.DEFAULT_MAX_BYTES)

    def test_writers_racing_the_rotation_lose_nothing_that_stays(self):
        env = dict(os.environ, PYTHONPATH=SRC, AIMOST_TRACE_MAX_BYTES="20000")
        procs = [subprocess.Popen([sys.executable, "-c", WRITER, tag], env=env, stderr=subprocess.PIPE) for tag in "abc"]
        for p in procs:
            self.assertEqual(p.wait(timeout=120), 0)
            self.assertEqual(p.stderr.read(), b"", "no writer named a failure")
            p.stderr.close()
        recs = trace.read_all()          # every line that stayed parses
        self.assertTrue(recs)
        self.assertGreater(len(self.names()), 1, "it rotated")
        for tag in "abc":
            mine = [r["post"] for r in recs if r.get("role") == "r" + tag]
            self.assertEqual(mine, sorted(mine), "oldest first, none doubled")
            self.assertEqual(len(mine), len(set(mine)))
        self.assertTrue(any(r["post"].endswith("%024d" % 999) for r in recs), "the newest records stay")

class WriterFailure(IsolatedTest):
    def quiet(self, fn):
        err = io.StringIO()
        with redirect_stderr(err):
            fn()
        return err.getvalue()

    def setUp(self):
        super().setUp()
        trace.reset()

    def test_failure_never_reaches_the_caller(self):
        # a directory that is a file
        paths.state_dir().mkdir(parents=True)
        (paths.state_dir() / "trace").write_text("not a directory")
        msg = self.quiet(lambda: trace.record("routed", src="link", role="a"))
        self.assertIn("aimost trace", msg)
        self.assertIn(str(paths.state_dir() / "trace"), msg)

    def test_read_only_directory(self):
        d = paths.private_dir(paths.trace_dir())
        os.chmod(d, 0o500)
        try:
            if os.access(d, os.W_OK):
                self.skipTest("the user can write into a 0500 directory (root)")
            msg = self.quiet(lambda: trace.record("routed", src="link", role="a"))
            self.assertIn("aimost trace", msg)
        finally:
            os.chmod(d, 0o700)

    def test_full_disk(self):
        with mock.patch("os.write", side_effect=OSError(errno.ENOSPC, "No space left on device")):
            msg = self.quiet(lambda: trace.record("routed", src="link", role="a"))
        self.assertIn("No space left", msg)

    def test_a_bad_field_value(self):
        class Bad:
            def __str__(self):
                raise RuntimeError("boom")
            __repr__ = __str__

        self.quiet(lambda: trace.record("routed", src="link", why=Bad(), data={"k": Bad()}))

    def test_a_raising_redactor(self):
        with mock.patch.object(trace, "redact", side_effect=ValueError("bug")):
            self.quiet(lambda: trace.record("routed", src="link", why="x"))

    def test_the_first_failure_of_an_hour_is_named_once(self):
        paths.state_dir().mkdir(parents=True)
        (paths.state_dir() / "trace").write_text("file")
        first = self.quiet(lambda: trace.record("routed", src="link"))
        second = self.quiet(lambda: trace.record("routed", src="link"))
        self.assertTrue(first)
        self.assertEqual(second, "")
        with mock.patch("time.time", return_value=time.time() + 3700):
            third = self.quiet(lambda: trace.record("routed", src="link"))
        self.assertTrue(third, "an hour later it is named again")

    @unittest.skipIf(os.name == "nt", "Windows has no FIFOs in the file system")
    def test_a_fifo_in_place_of_the_log_does_not_hang(self):
        d = paths.private_dir(paths.trace_dir())
        os.mkfifo(d / "decisions.jsonl")
        t = time.time()
        self.quiet(lambda: trace.record("routed", src="link"))
        self.assertLess(time.time() - t, 2.0)

    def test_a_symlink_is_not_followed(self):
        d = paths.private_dir(paths.trace_dir())
        target = self.tmp / "victim"
        target.write_text("keep\n")
        os.symlink(target, d / "decisions.jsonl")
        self.quiet(lambda: trace.record("routed", src="link"))
        self.assertEqual(target.read_text(), "keep\n")


WRITER = r"""
import sys
from aimost import trace
tag = sys.argv[1]
for i in range(1000):
    trace.record("routed", src="link", role="r" + tag, post="%s%024d" % (tag, i), why="x" * (i % 50))
"""


class Concurrent(IsolatedTest):
    def test_appends_do_not_splice(self):
        env = dict(os.environ, PYTHONPATH=SRC, AIMOST_TRACE_MAX_BYTES="100000000")
        procs = [subprocess.Popen([sys.executable, "-c", WRITER, tag], env=env) for tag in "abc"]
        for p in procs:
            self.assertEqual(p.wait(timeout=120), 0)
        raw = lines()
        self.assertEqual(len(raw), 3000)
        posts = {json.loads(x)["post"] for x in raw}
        self.assertEqual(len(posts), 3000, "none lost, none doubled")


class Reader(IsolatedTest):
    def put(self, name, *objs, tail=""):
        d = paths.private_dir(paths.trace_dir())
        (d / name).write_text("".join(json.dumps(o) + "\n" for o in objs) + tail, encoding="utf-8")

    @staticmethod
    def rec(code, **kw):
        return dict({"v": 1, "at": "2026-12-03T14:00:00+00:00", "src": "link", "code": code}, **kw)

    def test_reads_oldest_first_and_skips_what_does_not_parse(self):
        self.put("decisions.jsonl.2", self.rec("routed", post="a"))
        self.put("decisions.jsonl.1", self.rec("routed", post="b"), tail="{torn line without end\n")
        self.put("decisions.jsonl", self.rec("routed", post="c"), tail='[1,2]\n"str"\n{"v":1}\n{"code":"x"}\n{"v":1,"co')
        self.assertEqual([r["post"] for r in trace.read_all()], ["a", "b", "c"])

    def test_a_torn_line_does_not_stop_the_reader(self):
        self.put("decisions.jsonl", self.rec("routed", post="a"), tail="{torn\n")
        with open(paths.trace_dir() / "decisions.jsonl", "a") as f:
            f.write(json.dumps(self.rec("routed", post="z")) + "\n")
        self.assertEqual([r["post"] for r in trace.read_all()], ["a", "z"])

    def test_nothing_to_read_creates_nothing(self):
        self.assertEqual(trace.read_all(), [])
        self.assertFalse(paths.trace_dir().exists())

    def test_filters(self):
        self.put("decisions.jsonl",
                 self.rec("routed", role="a", post="p1", thread="t1", conn="w"),
                 self.rec("routed", role="b", post="p2", thread="t1", conn="x", at="2026-12-03T13:00:00+00:00"),
                 self.rec("routed", role="b", post="p3", thread="t3", data={"to": "a"}),
                 self.rec("not-routed", post="p4", thread="t4"))
        recs = trace.read_all()
        sel = lambda **kw: [r["post"] for r in trace.select(recs, **kw)]    # noqa: E731
        self.assertEqual(sel(role="a"), ["p1", "p3"], "a role is the role of the record or where a thread route sent it")
        self.assertEqual(sel(post="p2"), ["p2"])
        self.assertEqual(sel(thread="t1"), ["p1", "p2"])
        self.assertEqual(sel(conn="x"), ["p2"])
        since = trace.parse_at("2026-12-03T13:30:00+00:00")
        self.assertEqual(sel(since=since), ["p1", "p3", "p4"])


if __name__ == "__main__":
    unittest.main()
