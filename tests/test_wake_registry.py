"""Wake registry library (delivery: "The wake registry belongs to the bridge and is written through its CLI").
Scenarios: ArgvSafety, Versioning, LegacyFormat; the library half of CliWriter (lock, atomic replace, migration).
Pure library tests: no dispatcher, no CLI."""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (puts src/ on sys.path)
from aimost import wake_registry as wr


class RegistryTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.path = Path(self._tmp.name) / "wake.toml"

    def put(self, text: str) -> Path:
        self.path.write_text(text)
        return self.path


class RoundTrip(RegistryTest):
    def test_every_field_survives_write_and_load(self):
        entries = {
            "worker": {"name": "worker", "adapter": "claude", "model": "opus-4.7", "args": ["--permission-mode", "acceptEdits"],
                       "cmd": None, "relaunch": "on"},
            "builder": {"name": "builder", "adapter": "codex", "model": None, "args": ["-C", "/srv/builder"],
                        "cmd": None, "relaunch": "off"},
            "fetch": {"name": "fetch", "adapter": "claude", "model": None, "args": [], "cmd": ["ssh", "host", "fetch-inbox"],
                      "relaunch": "warn"},
        }
        wr.write_atomic(self.path, entries)
        r = wr.load(self.path)
        self.assertEqual(r.shape, "toml")
        self.assertEqual(r.version, 1)
        self.assertEqual(r.entries, entries)
        self.assertIsNone(r.error)

    def test_writer_layout_is_the_spec_layout(self):
        wr.write_atomic(self.path, {
            "worker": {"name": "worker", "adapter": "claude", "relaunch": "on"},
            "builder": {"name": "builder", "adapter": "codex", "args": ["-C", "/srv/builder"]},
            "fetch": {"name": "fetch", "cmd": ["ssh", "host", "fetch-inbox"]},
        })
        self.assertEqual(self.path.read_text(), (
            'version = 1\n\n'
            '[[entry]]\nname = "worker"\nadapter = "claude"\nrelaunch = "on"\n\n'
            '[[entry]]\nname = "builder"\nadapter = "codex"\nargs = ["-C", "/srv/builder"]\n\n'
            '[[entry]]\nname = "fetch"\ncmd = ["ssh", "host", "fetch-inbox"]\n'))

    def test_bare_entry_resolves_to_the_claude_adapter(self):
        self.put('[[entry]]\nname = "worker"\n')
        r = wr.load(self.path)
        self.assertEqual(r.entries["worker"]["adapter"], "claude")
        self.assertEqual(r.entries["worker"]["relaunch"], "warn")
        self.assertEqual(r.entries["worker"]["args"], [])
        self.assertEqual(r.version, 1)     # no version key reads as version 1

    def test_comments_and_a_valid_toml_without_entries(self):
        self.put("# nobody yet\nversion = 1  # schema\n")
        r = wr.load(self.path)
        self.assertEqual((r.shape, r.entries, r.error), ("toml", {}, None))

    def test_absent_file(self):
        r = wr.load(self.path)
        self.assertEqual((r.shape, r.entries), ("absent", {}))


class ArgvSafety(RegistryTest):
    def test_shell_metacharacters_stay_one_argv_element(self):
        evil = ['echo hi; rm -rf /', 'say "hi"', "back\\slash", "tab\tand\nnewline", "'single' $(x) `y`"]
        wr.write_atomic(self.path, {
            "a": {"name": "a", "adapter": "codex", "args": list(evil)},
            "b": {"name": "b", "cmd": ["sh", "-c", evil[0]] + evil},
        })
        r = wr.load(self.path)
        self.assertEqual(r.entries["a"]["args"], evil)
        self.assertEqual(r.entries["b"]["cmd"], ["sh", "-c", evil[0]] + evil)

    def test_a_control_character_is_refused_not_written(self):
        with self.assertRaises(wr.Refuse):
            wr.write_atomic(self.path, {"a": {"name": "a", "args": ["x\ry"]}})
        self.assertFalse(self.path.exists())


class Lock(RegistryTest):
    def test_the_lock_is_dropped_before_its_descriptor_is_closed(self):
        from aimost import oslock
        seen = []
        real_flock, real_close = oslock.flock, os.close
        with mock.patch.object(oslock, "flock", side_effect=lambda fd, op: (seen.append(("flock", op)), real_flock(fd, op))), \
                mock.patch.object(wr.os, "close", side_effect=lambda fd: (seen.append(("close",)), real_close(fd))):
            with wr.lock(self.path):
                pass
        self.assertEqual(seen, [("flock", oslock.LOCK_EX), ("flock", oslock.LOCK_UN), ("close",)])


class LineSeparators(RegistryTest):
    def test_unicode_line_separators_are_refused_by_the_writer(self):
        for ch in ("\x85", "\u2028", "\u2029", "\x0b", "\x0c", "\x1c"):
            with self.assertRaises(wr.Refuse, msg=repr(ch)):
                wr.write_atomic(self.path, {"u": {"name": "u", "args": ["a" + ch + "b"]}})
            self.assertFalse(self.path.exists())

    def test_the_reader_splits_on_newline_only(self):
        self.put('version = 1\r\n[[entry]]\r\nname = "u"\r\nargs = ["a\x85b"]\r\n')
        r = wr.load(self.path)
        self.assertEqual(r.error, None)
        self.assertEqual(r.entries["u"]["args"], ["a\x85b"])

    def test_an_empty_program_is_refused_at_write_and_read(self):
        for cmd in ([""], ["", "x"]):
            with self.assertRaises(wr.Refuse):
                wr.write_atomic(self.path, {"u": {"name": "u", "cmd": cmd}})
        self.put('version = 1\n[[entry]]\nname = "u"\ncmd = [""]\n')
        self.assertEqual(wr.load(self.path).shape, "neither")

    def test_an_invalid_model_is_dropped_at_read_with_a_reason(self):
        self.put('version = 1\n[[entry]]\nname = "u"\nmodel = "bad model;x"\n')
        r = wr.load(self.path)
        self.assertIsNone(r.entries["u"]["model"])
        self.assertTrue(any("model" in w for w in r.warnings), r.warnings)

    def test_a_stale_temp_file_is_swept_on_write(self):
        old = self.path.parent / ".wake.toml.old.tmp"
        new = self.path.parent / ".wake.toml.new.tmp"
        old.write_text("x")
        new.write_text("x")
        os.utime(old, (time.time() - 3600,) * 2)
        wr.write_atomic(self.path, {"u": {"name": "u"}})
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())


class Versioning(RegistryTest):
    def test_newer_version_unloads_the_whole_file(self):
        self.put('version = 2\n\n[[entry]]\nname = "worker"\nfuture = "x"\n')
        r = wr.load(self.path)
        self.assertEqual(r.entries, {})
        self.assertEqual(r.version, 2)
        self.assertEqual(r.error, "the registry is version 2, this bridge reads up to 1 - update the bridge")

    def test_writer_refuses_a_newer_registry_and_writes_nothing(self):
        text = 'version = 2\n\n[[entry]]\nname = "worker"\n'
        self.put(text)
        with self.assertRaises(wr.Refuse) as cm:
            wr.update(self.path, lambda e: e.update(x={"name": "x"}))
        self.assertIn("version 2", str(cm.exception))
        self.assertIn("update the bridge", str(cm.exception))
        self.assertEqual(self.path.read_text(), text)

    def test_unknown_field_entry_is_listed_apart_and_not_loaded(self):
        self.put('[[entry]]\nname = "ok"\n\n[[entry]]\nname = "odd"\nsandbox = "tight"\n')
        r = wr.load(self.path)
        self.assertEqual(list(r.entries), ["ok"])
        self.assertEqual(list(r.unknown_field_entries), ["odd"])
        self.assertEqual(r.unknown_field_entries["odd"]["unknown_fields"], ["sandbox"])

    def test_update_does_not_drop_the_fields_it_does_not_know(self):
        text = '[[entry]]\nname = "odd"\nsandbox = "tight"\n'
        self.put(text)
        with self.assertRaises(wr.Refuse):
            wr.update(self.path, lambda e: e.update(x={"name": "x"}))
        self.assertEqual(self.path.read_text(), text)


class LegacyFormat(RegistryTest):
    def test_lines_read_as_today(self):
        self.put("# roles\nsteward\nsteward --model opus\nworker --model BAD!\nworker --model sonnet-4.6\n"
                 "ops cmd first.sh --a\nops cmd second.sh\nops\nonly-cmd cmd run   it  now\n")
        r = wr.load(self.path)
        self.assertEqual(r.shape, "legacy")
        e = r.entries
        self.assertEqual(e["steward"]["model"], "opus")
        self.assertEqual(e["worker"]["model"], "sonnet-4.6")        # the failing model is skipped, the first valid wins
        self.assertEqual(e["ops"]["cmd"], ["sh", "-c", "first.sh --a"])   # the first cmd wins
        self.assertEqual(e["only-cmd"]["cmd"], ["sh", "-c", "run   it  now"])   # shell text kept intact
        self.assertEqual(e["steward"]["adapter"], "claude")
        self.assertEqual(e["steward"]["relaunch"], "on")           # a listing resumes, as today

    def test_a_cmd_line_with_no_words_fails_the_gate(self):
        self.put("steward\nops cmd\n")
        r = wr.load(self.path)
        self.assertEqual(r.shape, "neither")
        self.assertEqual(r.entries, {})
        self.assertEqual(r.first_bad, f"{self.path}:2")
        with self.assertRaises(wr.Refuse) as cm:
            wr.convert_legacy("steward\nops cmd\n")
        self.assertEqual(cm.exception.line, 2)

    def test_convert_stamps_relaunch_on_except_for_cmd_entries(self):
        out = wr.convert_legacy("steward\nworker --model bad!\nworker --model opus\nfetch cmd ssh host 'x; y'\n")
        self.assertEqual(list(out), ["steward", "worker", "fetch"])
        self.assertEqual(out["steward"]["relaunch"], "on")
        self.assertEqual(out["worker"]["relaunch"], "on")
        self.assertEqual(out["worker"]["model"], "opus")
        self.assertEqual(out["fetch"]["cmd"], ["sh", "-c", "ssh host 'x; y'"])
        self.assertNotEqual(out["fetch"].get("relaunch"), "on")
        wr.write_atomic(self.path, out)
        self.assertNotIn("relaunch", self.path.read_text().split('name = "fetch"')[1])

    def test_convert_refuses_the_whole_file_naming_the_line(self):
        with self.assertRaises(wr.Refuse) as cm:
            wr.convert_legacy("steward\nrole --bg\nworker\n")
        self.assertEqual(cm.exception.line, 2)

    def test_update_migrates_a_legacy_file_in_place(self):
        self.put("steward --model opus\nfetch cmd ./fetch.sh\n")
        wr.update(self.path, lambda e: e.update(new={"name": "new", "adapter": "codex"}))
        r = wr.load(self.path)
        self.assertEqual(r.shape, "toml")
        self.assertEqual(r.entries["steward"]["model"], "opus")
        self.assertEqual(r.entries["steward"]["relaunch"], "on")
        self.assertEqual(r.entries["fetch"]["cmd"], ["sh", "-c", "./fetch.sh"])
        self.assertEqual(r.entries["new"]["adapter"], "codex")


class NeitherShape(RegistryTest):
    def test_half_written_toml_wakes_nobody_and_names_the_line(self):
        self.put('version = 1\n\n[[entry]]\nname = "worker"\nadapter = "cl')
        r = wr.load(self.path)
        self.assertEqual(r.shape, "neither")
        self.assertEqual(r.entries, {})
        self.assertEqual(r.first_bad, f"{self.path}:5")
        self.assertIn(f"{self.path}:5", r.error)

    def test_stray_tokens_in_a_line_file_stop_every_role(self):
        self.put("steward\nrole --bg\nworker\n")
        r = wr.load(self.path)
        self.assertEqual((r.shape, r.entries), ("neither", {}))
        self.assertEqual(r.first_bad, f"{self.path}:2")

    def test_an_inline_comment_behind_a_name_fails_the_gate(self):
        self.put("steward # the main one\n")
        self.assertEqual(wr.load(self.path).shape, "neither")

    def test_recover_names_scans_both_syntaxes_and_interprets_nothing_else(self):
        self.put('# c\nsteward\nrole --bg\nbad! name\nversion = 1\n[[entry]]\nname = "worker"\n'
                 'adapter = "codex"\nname = "bad name"\nname = "builder" # x\n')
        self.assertEqual(wr.recover_names(self.path), ["steward", "role", "worker", "builder"])
        self.assertEqual(wr.recover_names(Path(self._tmp.name) / "none"), [])

    def test_update_refuses_a_neither_file_and_writes_nothing(self):
        text = "steward\nrole --bg\n"
        self.put(text)
        with self.assertRaises(wr.Refuse) as cm:
            wr.update(self.path, lambda e: e.update(x={"name": "x"}))
        self.assertIn(f"{self.path}:2", str(cm.exception))
        self.assertIn("aimost wake add", str(cm.exception))
        self.assertEqual(self.path.read_text(), text)


class Writing(RegistryTest):
    def test_a_name_outside_the_name_pattern_is_refused(self):
        with self.assertRaises(wr.Refuse):
            wr.write_atomic(self.path, {"a b": {"name": "a b"}})
        self.assertFalse(self.path.exists())

    def test_write_is_a_replace_and_leaves_no_temp_file(self):
        self.put('[[entry]]\nname = "old"\n')
        ino = self.path.stat().st_ino
        wr.write_atomic(self.path, {"new": {"name": "new"}})
        self.assertNotEqual(self.path.stat().st_ino, ino)      # a new file replaced it, never a truncate-and-fill
        self.assertEqual(sorted(p.name for p in self.path.parent.iterdir()), ["wake.toml"])

    def test_update_on_an_absent_file_creates_it(self):
        wr.update(self.path, lambda e: e.update(a={"name": "a"}))
        self.assertEqual(list(wr.load(self.path).entries), ["a"])


class Concurrency(RegistryTest):
    def test_two_threads_both_entries_survive_and_readers_never_see_a_torn_file(self):
        wr.update(self.path, lambda e: e.update(seed={"name": "seed"}))
        torn: list = []
        stop = threading.Event()

        def reader():
            while not stop.is_set():
                if wr.load(self.path).shape not in ("toml",):
                    torn.append(1)

        def slow(role):
            def fn(entries):
                time.sleep(0.2)             # a lost update would show here: both read the same snapshot
                entries[role] = {"name": role}
            return fn

        rd = threading.Thread(target=reader)
        rd.start()
        ts = [threading.Thread(target=wr.update, args=(self.path, slow(r))) for r in ("one", "two")]
        for t in ts:
            t.start()
        for t in ts:
            t.join()
        stop.set()
        rd.join()
        self.assertEqual(sorted(wr.load(self.path).entries), ["one", "seed", "two"])
        self.assertEqual(torn, [])

    def test_two_processes_both_entries_survive(self):
        src = str(Path(__file__).resolve().parent.parent / "src")
        code = ("import sys, time\nfrom aimost import wake_registry as wr\n"
                "def fn(e):\n    time.sleep(0.3)\n    e[sys.argv[2]] = {'name': sys.argv[2]}\n"
                "wr.update(sys.argv[1], fn)\n")
        env = dict(os.environ, PYTHONPATH=src)
        ps = [subprocess.Popen([sys.executable, "-c", code, str(self.path), r], env=env) for r in ("p1", "p2")]
        self.assertEqual([p.wait(timeout=30) for p in ps], [0, 0])
        self.assertEqual(sorted(wr.load(self.path).entries), ["p1", "p2"])


if __name__ == "__main__":
    unittest.main()
