"""The index of session titles: a lookup by title reads a transcript only for what was appended since it was last read,
so a dispatcher pass over many roles never scans the transcript tree once per role (a 13 GB tree took 32 s a lookup
and pinned the dispatcher at its memory cap: wakes stopped)."""

from __future__ import annotations

import builtins
import contextlib
import json
import os
import subprocess
import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest import mock

from fakes import SessionTest

from aimost import claude_store, connections, dispatch, inbox, paths
from aimost.adapters import claude as claude_adapter


def rec(title: str) -> str:
    return json.dumps({"type": "custom-title", "customTitle": title}, separators=(",", ":")) + "\n"


class Reads:
    """Counts how often each transcript's content is read: an ``open`` of it, a ``grep`` of it, and a recursive ``grep``
    of the projects directory (a read of every transcript in it)."""

    def __init__(self, base: Path):
        self.base, self.n = base, Counter()

    def _file(self, p) -> None:
        try:
            p = Path(p)
        except TypeError:
            return
        if p.suffix == ".jsonl" and self.base in p.parents:
            self.n[p.name] += 1

    def _argv(self, argv) -> None:
        argv = [str(a) for a in argv] if isinstance(argv, (list, tuple)) else [str(argv)]
        for a in argv:
            if Path(a) == self.base or self.base in Path(a).parents and Path(a).is_dir():
                for t in self.base.glob("*/*.jsonl"):
                    self.n[t.name] += 1
            else:
                self._file(a)

    @contextlib.contextmanager
    def watch(self):
        real_open, real_run, real_popen = builtins.open, subprocess.run, subprocess.Popen

        def o(file, *a, **kw):
            if sys._getframe(1).f_code.co_name != "first_cwd":   # the first lines for the directory: not a scan
                self._file(file)
            return real_open(file, *a, **kw)

        def r(argv, *a, **kw):
            self._argv(argv)
            return real_run(argv, *a, **kw)

        def p(argv, *a, **kw):
            self._argv(argv)
            return real_popen(argv, *a, **kw)
        with mock.patch.object(builtins, "open", o), mock.patch.object(subprocess, "run", r), \
                mock.patch.object(subprocess, "Popen", p):
            yield self


class Indexed(SessionTest):
    def setUp(self):
        super().setUp()
        claude_store.forget()
        self.addCleanup(claude_store.forget)
        self.base = self.projects.parent
        for i in range(5):
            self.session(f"r{i}", cwd=f"/w/r{i}", sid=f"S{i}")


class TitleIndex(Indexed):
    def test_lookups_of_many_roles_read_each_transcript_at_most_once(self):
        with Reads(self.base).watch() as reads:
            for i in range(5):
                self.assertEqual(claude_adapter.find(f"r{i}"), f"S{i}")
            self.assertIsNone(claude_adapter.find("nobody"))
        self.assertTrue(reads.n, "the first lookup reads the transcripts")
        self.assertLessEqual(max(reads.n.values()), 1, f"a transcript read more than once: {dict(reads.n)}")

    def test_a_second_lookup_reads_no_unchanged_transcript(self):
        claude_store.newest_titled("r0")
        with Reads(self.base).watch() as reads:
            self.assertEqual(claude_store.newest_titled("r3"), self.transcript("S3"))
        self.assertEqual(dict(reads.n), {})

    def test_an_appended_rename_is_read_from_where_the_last_read_stopped(self):
        claude_store.newest_titled("r0")
        size = self.transcript("S2").stat().st_size
        with open(self.transcript("S2"), "a") as f:
            f.write(rec("renamed"))
        seen = []
        real = claude_store.title_since

        def spy(path, off):
            seen.append((Path(path).name, off))
            return real(path, off)
        with mock.patch.object(claude_store, "title_since", spy):
            self.assertIsNone(claude_store.newest_titled("r2"), "renamed away: not the role any more")
            self.assertEqual(claude_store.newest_titled("renamed"), self.transcript("S2"))
        self.assertEqual(seen, [("S2.jsonl", size)], "only the appended bytes of the one changed transcript")

    def test_a_line_being_written_is_read_once_it_is_whole(self):
        claude_store.newest_titled("r0")
        with open(self.transcript("S1"), "a") as f:
            f.write(rec("next")[:-5])
        self.assertEqual(claude_store.newest_titled("r1"), self.transcript("S1"))
        with open(self.transcript("S1"), "a") as f:
            f.write(rec("next")[-5:])
        self.assertEqual(claude_store.newest_titled("next"), self.transcript("S1"))

    def test_a_rewritten_shorter_transcript_is_read_again_and_a_removed_one_is_forgotten(self):
        claude_store.newest_titled("r0")
        self.transcript("S1").write_text(rec("x"))
        self.transcript("S4").unlink()
        self.assertEqual(claude_store.newest_titled("x"), self.transcript("S1"))
        self.assertIsNone(claude_store.newest_titled("r1"))
        self.assertIsNone(claude_store.newest_titled("r4"))

    def test_the_index_is_kept_for_the_next_process(self):
        claude_store.newest_titled("r0")
        claude_store.forget()                    # a fresh process: nothing in memory
        with Reads(self.base).watch() as reads:
            self.assertEqual(claude_store.newest_titled("r4"), self.transcript("S4"))
        self.assertEqual(dict(reads.n), {})

    def test_a_broken_index_file_is_rebuilt(self):
        claude_store.newest_titled("r0")
        claude_store.forget()
        claude_store.index_file().write_text("{not json")
        self.assertEqual(claude_store.newest_titled("r4"), self.transcript("S4"))


class Robust(Indexed):
    """What the index must survive: a strange line, a strange index file, another Claude Code root, a replaced file."""

    def test_a_json_line_that_is_not_an_object_does_not_break_lookups(self):
        with open(self.transcript("S2"), "a") as f:
            f.write('["custom-title"]\n' + rec("after"))
        self.assertEqual(claude_store.newest_titled("r1"), self.transcript("S1"))
        self.assertEqual(claude_store.newest_titled("after"), self.transcript("S2"))
        self.assertEqual(claude_store.newest_titled("r3"), self.transcript("S3"), "a second lookup too")

    def test_a_file_that_cannot_be_read_is_skipped_not_the_lookup(self):
        real = claude_store.title_since

        def boom(path, off):
            if path.endswith("S2.jsonl"):
                raise RuntimeError("unreadable")
            return real(path, off)
        with mock.patch.object(claude_store, "title_since", boom):
            self.assertEqual(claude_store.newest_titled("r1"), self.transcript("S1"))
        self.assertEqual(claude_store.newest_titled("r2"), self.transcript("S2"), "read once it can be")

    def test_an_index_entry_of_wrong_types_is_dropped(self):
        claude_store.newest_titled("r0")
        claude_store.forget()
        f = claude_store.index_file()
        d = json.loads(f.read_text())
        k = str(self.transcript("S1"))
        d["files"][k] = [d["files"][k][0], d["files"][k][1], 1.0] + d["files"][k][3:]
        k3 = str(self.transcript("S3"))
        d["files"][k3] = [True] + d["files"][k3][1:]
        f.write_text(json.dumps(d))
        self.assertEqual(claude_store.newest_titled("r1"), self.transcript("S1"))
        self.assertEqual(claude_store.newest_titled("r3"), self.transcript("S3"))

    def test_each_claude_root_keeps_its_own_index(self):
        claude_store.newest_titled("r0")
        other = self.tmp / "other-claude"
        (other / "projects" / "q").mkdir(parents=True)
        (other / "projects" / "q" / "O1.jsonl").write_text(rec("o"))
        os.environ["CLAUDE_CONFIG_DIR"] = str(other)
        self.assertEqual(claude_store.newest_titled("o"), other / "projects" / "q" / "O1.jsonl")
        del os.environ["CLAUDE_CONFIG_DIR"]
        claude_store.forget()
        with Reads(self.base).watch() as reads:
            self.assertEqual(claude_store.newest_titled("r4"), self.transcript("S4"))
        self.assertEqual(dict(reads.n), {}, "the other root's lookup did not wipe this root's index")

    def test_a_replaced_transcript_is_read_from_its_start(self):
        claude_store.newest_titled("r0")
        p = self.transcript("S1")
        tmp = p.with_name("new.tmp")
        tmp.write_text(rec("fresh") + rec("x" * 400))      # longer than the old file: the size alone cannot tell
        os.replace(tmp, p)
        self.assertEqual(claude_store.newest_titled("x" * 400), p)
        self.assertIsNone(claude_store.newest_titled("r1"))

    def test_a_stale_temporary_index_file_is_removed(self):
        claude_store.newest_titled("r0")
        stale = claude_store.index_file().with_name(claude_store.index_file().name + ".999999.tmp")
        stale.write_text("{}")
        os.utime(stale, (1, 1))
        self.session("r9", sid="S9")                       # a new transcript: the index is saved
        claude_store.newest_titled("r9")
        self.assertFalse(stale.exists())


class DispatcherPass(SessionTest):
    """The defect of 10.12: every inbox's role not named in a connection's SESSIONS is admitted by SESSIONS_CWD, which
    looked the role's closed session up — a full scan of the transcript tree per role, in the one serial pass."""

    def setUp(self):
        super().setUp()
        claude_store.forget()
        self.addCleanup(claude_store.forget)
        connections._cwd_mem.clear()
        self.fake_claude()
        d = paths.config_dir() / "connections"
        d.mkdir(parents=True)
        (d / "work.env").write_text("SESSIONS=listed\nSESSIONS_CWD=/w\n")
        for i in range(5):
            self.session(f"r{i}", cwd=f"/w/r{i}", sid=f"S{i}")
            box = inbox.Inbox(f"r{i}")
            box.put("x", sender="peer")
            box.unread(ack=True)
        connections._cwd_mem.clear()             # the inbox writes above looked the roles up: a cold start again
        connections._cwd_cache_file().unlink(missing_ok=True)
        claude_store.forget()
        claude_store.index_file().unlink(missing_ok=True)

    def test_a_pass_reads_each_transcript_at_most_once(self):
        with Reads(self.projects.parent).watch() as reads:
            dispatch.pass_once()
        self.assertLessEqual(max(reads.n.values() or [0]), 1, f"a transcript read more than once: {dict(reads.n)}")
        self.assertEqual(connections.session_cwd("r3"), "/w/r3")


if __name__ == "__main__":
    unittest.main()
