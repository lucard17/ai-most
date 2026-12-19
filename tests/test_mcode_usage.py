"""Token usage of ``mcode`` turns and the plan's remainder (delivery spec: "An ``mcode`` turn records the token usage of
its assistant messages", "``aimost mcode-usage`` reports the spend and reads the plan's remainder")."""

from __future__ import annotations

import base64
import io
import json
import os
import time
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from helpers import IsolatedTest

from aimost import cli_mcode_usage, mcode_usage

SID = "mvs_abcdef0123456789abcdef0123456789"


class UsageTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.home = self.tmp / "minimax"
        self.home.mkdir()
        os.environ["AIMOST_MCODE_HOME"] = str(self.home)
        self.addCleanup(os.environ.pop, "AIMOST_MCODE_HOME", None)

    def message(self, mid, turn="turn_1", model="DeepSeek-Flash", inp=100, out=10, cached=20, cw=0,
                ts=1797670344000, role="assistant", usage=True):
        msg = {"role": role, "model": model, "timestamp": ts}
        if usage:
            msg["usage"] = {"input": inp, "output": out, "cacheRead": cached, "cacheWrite": cw,
                            "totalTokens": inp + out + cached + cw, "cost": {}}
        return json.dumps({"message_id": mid, "turn_id": turn, "message": msg}) + "\n"

    def file(self, sid=SID):
        tag = base64.urlsafe_b64encode(sid.encode()).decode().rstrip("=")
        d = self.home / "v2" / "sessions" / "2026" / "12" / "19" / f"16-00-00-000-session_{tag}"
        d.mkdir(parents=True, exist_ok=True)
        return d / "messages.jsonl"

    def write(self, lines, sid=SID):
        f = self.file(sid)
        f.write_text("".join(lines), encoding="utf-8")
        return f

    def journal(self):
        p = mcode_usage.journal_path()
        return [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines()] if p.exists() else []

    def journal_write(self, rows):
        p = mcode_usage.journal_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("".join((r if isinstance(r, str) else json.dumps(r)) + "\n" for r in rows), encoding="utf-8")

    def row(self, role="ops", model="DeepSeek-Flash", turn="turn_1", mid="msg-1", at=None, fresh=10, cached=1, out=3):
        return {"at": int(time.time()) if at is None else at, "role": role, "model": model, "session": SID,
                "turn": turn, "message": mid, "fresh": fresh, "cached": cached, "cache_write": 0, "out": out}


class Record(UsageTest):
    def test_a_stop_records_the_new_message(self):
        self.write([self.message("msg-1", inp=14795, cached=5248, cw=0, out=424),
                    self.message("msg-u", role="user", usage=False)])
        self.assertEqual(mcode_usage.record("ops", SID), 1)
        rows = self.journal()
        self.assertEqual(len(rows), 1)
        r = rows[0]
        self.assertEqual((r["role"], r["model"], r["session"], r["turn"], r["message"]),
                         ("ops", "DeepSeek-Flash", SID, "turn_1", "msg-1"))
        self.assertEqual((r["fresh"], r["cached"], r["cache_write"], r["out"]), (14795, 5248, 0, 424))
        self.assertEqual(r["at"], 1797670344)

    def test_a_second_stop_reads_only_what_is_new(self):
        f = self.write([self.message("msg-1")])
        self.assertEqual(mcode_usage.record("ops", SID), 1)
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(self.message("msg-2", inp=7))
        self.assertEqual(mcode_usage.record("ops", SID), 1)
        self.assertEqual([r["message"] for r in self.journal()], ["msg-1", "msg-2"])

    def test_a_message_seen_twice_counts_once(self):
        f = self.write([self.message("msg-1"), self.message("msg-2")])
        self.assertEqual(mcode_usage.record("ops", SID), 2)
        f.write_text(self.message("msg-1"), encoding="utf-8")          # shorter than the saved offset: read from the start
        self.assertEqual(mcode_usage.record("ops", SID), 0, "a rewritten file is read again and its message is known")
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(self.message("msg-3"))
        self.assertEqual(mcode_usage.record("ops", SID), 1)
        self.assertEqual([r["message"] for r in self.journal()], ["msg-1", "msg-2", "msg-3"])

    def test_a_partial_line_waits(self):
        full, partial = self.message("msg-1"), self.message("msg-2")
        f = self.write([full, partial[:25]])
        self.assertEqual(mcode_usage.record("ops", SID), 1)
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(partial[25:])
        self.assertEqual(mcode_usage.record("ops", SID), 1)
        self.assertEqual([r["message"] for r in self.journal()], ["msg-1", "msg-2"])

    def test_no_role_records_nothing(self):
        self.write([self.message("msg-1")])
        self.assertEqual(mcode_usage.record("", SID), 0)
        self.assertEqual(self.journal(), [])

    def test_no_messages_file_records_nothing(self):
        self.assertEqual(mcode_usage.record("ops", "mvs_no_such"), 0)
        self.assertEqual(self.journal(), [])

    def test_a_broken_line_does_not_stop_the_record(self):
        f = self.file()
        f.write_bytes(self.message("msg-1").encode("utf-8") + b"\xff\xfe not json\n" + self.message("msg-2").encode("utf-8"))
        self.assertEqual(mcode_usage.record("ops", SID), 2)
        self.assertEqual([r["message"] for r in self.journal()], ["msg-1", "msg-2"])

    def test_a_moved_messages_file_is_read_from_the_start(self):
        f = self.write([self.message("msg-1")])
        self.assertEqual(mcode_usage.record("ops", SID), 1)
        other = f.parent.parent / ("17-00-00-000-session_" + f.parent.name.split("-session_", 1)[1])
        f.parent.rename(other)
        with open(other / "messages.jsonl", "a", encoding="utf-8") as fh:
            fh.write(self.message("msg-2"))
        self.assertEqual(mcode_usage.record("ops", SID), 1, "another path resets the offset; the known message is not repeated")
        self.assertEqual([r["message"] for r in self.journal()], ["msg-1", "msg-2"])

    def test_two_stops_at_once_count_each_message_once(self):
        import threading
        self.write([self.message("msg-1"), self.message("msg-2")])
        got = []
        threads = [threading.Thread(target=lambda: got.append(mcode_usage.record("ops", SID))) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(sum(got), 2)
        self.assertEqual(sorted(r["message"] for r in self.journal()), ["msg-1", "msg-2"])


class Report(UsageTest):
    def test_sums_by_role_and_model(self):
        self.journal_write([self.row("ops", fresh=10, cached=1, out=3, mid="m1"),
                            self.row("ops", fresh=20, cached=2, out=4, mid="m2"),
                            self.row("dev", fresh=5, cached=0, out=1, mid="m3")])
        got = mcode_usage.summary(mcode_usage.rows())
        self.assertEqual([(a["role"], a["turns"], a["fresh"], a["cached"], a["out"]) for a in got],
                         [("dev", 1, 5, 0, 1), ("ops", 1, 30, 3, 7)])
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli_mcode_usage.main(["report"]), 0)
        text = out.getvalue()
        self.assertIn("ops", text)
        self.assertIn("30", text)
        self.assertIn("turns", text)

    def test_two_turns_are_two(self):
        self.journal_write([self.row("ops", turn="turn_1", mid="m1"), self.row("ops", turn="turn_2", mid="m2")])
        self.assertEqual(mcode_usage.summary(mcode_usage.rows())[0]["turns"], 2)

    def test_a_broken_line_is_skipped(self):
        self.journal_write(["not json", {"at": time.time(), "role": "ops", "fresh": "x", "cached": 0, "out": 0},
                            self.row("ops", fresh=11, mid="m1")])
        rows = mcode_usage.rows()
        self.assertEqual([r["message"] for r in rows], ["m1"])
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli_mcode_usage.main(["report"]), 0)
        self.assertIn("m1" not in out.getvalue() and "11", out.getvalue())

    def test_days_leaves_old_lines_out(self):
        now = time.time()
        self.journal_write([self.row("ops", at=now - 10 * 86400, fresh=100, mid="old"),
                            self.row("ops", at=now - 86400, fresh=7, mid="new")])
        got = mcode_usage.rows(days=7)
        self.assertEqual([r["message"] for r in got], ["new"])
        self.assertEqual(mcode_usage.summary(got)[0]["fresh"], 7)
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(cli_mcode_usage.main(["report", "--days", "0"]), 2)
        self.assertIn("--days", err.getvalue())

    def test_a_broken_byte_line_is_skipped(self):
        p = mcode_usage.journal_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes((json.dumps(self.row("ops", fresh=11, mid="m1")) + "\n").encode("utf-8") + b"\xff\xfe broken\n")
        self.assertEqual([r["message"] for r in mcode_usage.rows()], ["m1"])

    def test_no_file_is_an_empty_report(self):
        self.assertEqual(mcode_usage.rows(), [])
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli_mcode_usage.main(["report"]), 0)
        self.assertTrue(out.getvalue().startswith("role"))
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli_mcode_usage.main(["report", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), [])

    def test_role_filter_and_json(self):
        self.journal_write([self.row("ops", fresh=10, mid="m1"), self.row("dev", fresh=5, mid="m2")])
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli_mcode_usage.main(["report", "--role", "ops", "--json"]), 0)
        got = json.loads(out.getvalue())
        self.assertEqual(len(got), 1)
        self.assertEqual((got[0]["role"], got[0]["fresh"]), ("ops", 10))


class Quota(UsageTest):
    ANSWER = {"model_remains": [{"model_name": "general", "current_interval_remaining_percent": 72,
                                 "remains_time": 3600000, "current_weekly_remaining_percent": 95,
                                 "weekly_remains_time": int(2.5 * 86400000)}]}

    def key(self, text="MINIMAX_SUB_KEY=sk-cp-SECRET\n"):
        p = self.tmp / "key.env"
        p.write_text(text, encoding="utf-8")
        os.environ["AIMOST_MINIMAX_KEY_FILE"] = str(p)
        self.addCleanup(os.environ.pop, "AIMOST_MINIMAX_KEY_FILE", None)
        return p

    def test_reads_the_remainder(self):
        self.key()
        with mock.patch.object(mcode_usage, "_fetch", return_value=self.ANSWER) as fetch:
            models = mcode_usage.fetch_quota()
        self.assertEqual(fetch.call_args[0][0], mcode_usage.DEFAULT_QUOTA_URL)
        self.assertEqual(fetch.call_args[0][1], "sk-cp-SECRET")
        self.assertEqual(mcode_usage.quota_lines(models),
                         ["general: 5h left 72% (resets in 60 min), week left 95% (resets in 2.5 d)"])
        out = io.StringIO()
        with mock.patch.object(mcode_usage, "_fetch", return_value=self.ANSWER), redirect_stdout(out):
            self.assertEqual(cli_mcode_usage.main(["quota"]), 0)
        self.assertIn("5h left 72%", out.getvalue())
        out = io.StringIO()
        with mock.patch.object(mcode_usage, "_fetch", return_value=self.ANSWER), redirect_stdout(out):
            self.assertEqual(cli_mcode_usage.main(["quota", "--json"]), 0)
        self.assertEqual(json.loads(out.getvalue()), self.ANSWER["model_remains"])

    def test_the_key_never_appears(self):
        self.key()
        with mock.patch.object(mcode_usage, "_fetch", side_effect=RuntimeError("boom sk-cp-SECRET")):
            with self.assertRaises(mcode_usage.QuotaError) as cm:
                mcode_usage.fetch_quota()
        self.assertNotIn("sk-cp-SECRET", str(cm.exception))
        err = io.StringIO()
        with mock.patch.object(mcode_usage, "_fetch", side_effect=RuntimeError("boom sk-cp-SECRET")), redirect_stderr(err):
            self.assertEqual(cli_mcode_usage.main(["quota"]), 1)
        self.assertNotIn("sk-cp-SECRET", err.getvalue())
        self.assertIn("***", err.getvalue())

    def test_a_long_error_with_the_key_never_leaks_it(self):
        self.key()
        for msg in ("x" * 300 + " sk-cp-SECRET", "y" * 195 + "sk-cp-SECRET" + "z" * 50):
            with mock.patch.object(mcode_usage, "_fetch", side_effect=RuntimeError(msg)):
                with self.assertRaises(mcode_usage.QuotaError) as cm:
                    mcode_usage.fetch_quota()
            self.assertNotIn("sk-cp-SECRET", str(cm.exception))
            self.assertNotIn("sk-cp", str(cm.exception))

    def test_a_mad_number_does_not_break_the_line(self):
        lines = mcode_usage.quota_lines([{"model_name": "general", "current_interval_remaining_percent": 1,
                                          "remains_time": float("nan"), "current_weekly_remaining_percent": 2,
                                          "weekly_remains_time": float("inf")}, "junk"])
        self.assertEqual(len(lines), 1)
        self.assertIn("general", lines[0])

    def test_no_key_says_so(self):
        self.key("OTHER=1\n")
        with self.assertRaises(mcode_usage.QuotaError) as cm:
            mcode_usage.fetch_quota()
        self.assertIn("MINIMAX_SUB_KEY", str(cm.exception))
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(cli_mcode_usage.main(["quota"]), 1)
        self.assertIn("MINIMAX_SUB_KEY", err.getvalue())

    def test_a_missing_file_says_which(self):
        missing = self.tmp / "no-key.env"
        os.environ["AIMOST_MINIMAX_KEY_FILE"] = str(missing)
        self.addCleanup(os.environ.pop, "AIMOST_MINIMAX_KEY_FILE", None)
        with self.assertRaises(mcode_usage.QuotaError) as cm:
            mcode_usage.fetch_quota()
        self.assertIn(str(missing), str(cm.exception))
        self.assertIn("MINIMAX_SUB_KEY", str(cm.exception))

    def test_an_answer_without_models(self):
        self.key()
        with mock.patch.object(mcode_usage, "_fetch", return_value={"base_resp": {"status_code": 0}}):
            with self.assertRaises(mcode_usage.QuotaError):
                mcode_usage.fetch_quota()
