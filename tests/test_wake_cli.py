"""``aimost wake`` — the registry CLI (spec delivery: "The wake registry belongs to the bridge and is written through
its CLI", scenarios CliWriter)."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

import helpers  # noqa: F401  (puts src/ on sys.path)
from helpers import IsolatedTest, SRC

from aimost import __version__, wake_registry as wr


class WakeCliTest(IsolatedTest):
    def setUp(self) -> None:
        super().setUp()
        self.path = self.tmp / "wake.toml"
        os.environ["AIMOST_WAKE_LIST"] = str(self.path)
        os.environ["AIMOST_UNIT_DIR"] = str(self.tmp / "units")
        self.set_unit(__version__)   # a current dispatch unit unless a test says otherwise

    def set_unit(self, version):
        """The dispatch unit as install.unit_version reads it: PYTHONPATH -> <dir>/aimost/__init__.py. None = no file,
        "" = the directory is gone."""
        units = self.tmp / "units"
        units.mkdir(exist_ok=True)
        unit = units / "aimost-dispatch.service"
        if version is None:
            unit.unlink() if unit.exists() else None
            return
        root = self.tmp / "unitsrc"
        if version == "":
            shutil.rmtree(root, ignore_errors=True)
        else:
            (root / "aimost").mkdir(parents=True, exist_ok=True)
            (root / "aimost" / "__init__.py").write_text(f'__version__ = "{version}"\n')
        unit.write_text(f"[Service]\nEnvironment=PYTHONPATH={root}\n")

    def wake(self, *args, env=None):
        return self.aimost("wake", *args, env=env)

    def snapshot(self):
        return self.path.read_bytes() if self.path.exists() else None

    def refused(self, *args, needle=None):
        before = self.snapshot()
        r = self.wake(*args)
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(self.snapshot(), before, "a refusal writes nothing")
        if needle:
            self.assertIn(needle, r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, "one line")
        return r


class Refusals(WakeCliTest):
    def test_bad_name(self):
        self.refused("add", "bad/name")
        self.wake("add", "ok")
        self.refused("add", "a b")

    def test_bad_model(self):
        self.refused("add", "w", "--model", "Bad;Model")

    def test_unresolvable_adapter(self):
        self.refused("add", "w", "--adapter", "nosuch")

    def test_relaunch_on_a_cmd_entry(self):
        self.refused("add", "w", "--cmd", "true", "--relaunch", "on")

    def test_relaunch_on_codex(self):
        r = self.wake("add", "w", "--adapter", "codex", "--relaunch", "on")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(wr.load(self.path).entries["w"]["relaunch"], "on")

    def test_relaunch_on_an_adapter_without_live(self):
        d = self.tmp / "adapters"
        d.mkdir()
        (d / "plain.py").write_text("NAME = 'plain'\n")
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        try:
            self.refused("add", "w", "--adapter", "plain", "--relaunch", "off")
            self.assertEqual(self.wake("add", "w", "--adapter", "plain").returncode, 0)
        finally:
            os.environ.pop("AIMOST_ADAPTERS_DIR")

    def test_adapter_with_live_takes_relaunch_and_broken_module_is_unresolvable(self):
        d = self.tmp / "adapters"
        d.mkdir()
        (d / "liv.py").write_text("def live(name):\n    return None\n")
        (d / "broken.py").write_text("raise RuntimeError('x')\n")
        env = {"AIMOST_ADAPTERS_DIR": str(d)}
        self.assertEqual(self.wake("add", "w", "--adapter", "liv", "--relaunch", "off", env=env).returncode, 0)
        before = self.snapshot()
        self.assertEqual(self.wake("add", "v", "--adapter", "broken", env=env).returncode, 2)
        self.assertEqual(self.snapshot(), before)

    def test_relaunch_value_written_and_absent_reads_warn(self):
        self.assertEqual(self.wake("add", "a", "--relaunch", "off").returncode, 0)
        self.assertEqual(self.wake("add", "b").returncode, 0)
        r = wr.load(self.path)
        self.assertEqual(r.entries["a"]["relaunch"], "off")
        self.assertEqual(r.entries["b"]["relaunch"], "warn")
        self.assertIn("relaunch=off", self.wake("show", "a").stdout)


class ArgvElements(WakeCliTest):
    def test_args_and_cmd_arrive_as_single_elements(self):
        r = self.wake("add", "w", "--args", "-C", "--args", "/srv; rm -rf x", "--args", 'say "hi"')
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.wake("add", "c", "--cmd", "ssh", "--cmd", "host; rm", "--cmd", "it's \"q\"")
        self.assertEqual(r.returncode, 0, r.stderr)
        e = wr.load(self.path).entries
        self.assertEqual(e["w"]["args"], ["-C", "/srv; rm -rf x", 'say "hi"'])
        self.assertEqual(e["c"]["cmd"], ["ssh", "host; rm", "it's \"q\""])

    def test_adding_an_existing_name_replaces_it(self):
        self.wake("add", "w", "--model", "opus")
        self.wake("add", "x")
        self.wake("add", "w", "--model", "sonnet")
        e = wr.load(self.path).entries
        self.assertEqual(sorted(e), ["w", "x"])
        self.assertEqual(e["w"]["model"], "sonnet")

    def test_rm(self):
        self.wake("add", "w")
        self.wake("add", "x")
        self.assertEqual(self.wake("rm", "w").returncode, 0)
        self.assertEqual(sorted(wr.load(self.path).entries), ["x"])


LEGACY = "worker\nbuilder --model opus\nfetch cmd echo $AIMOST_WAKE_ROLE; true\n"


class Migration(WakeCliTest):
    def test_add_against_a_legacy_file_migrates_it_in_place(self):
        self.path.write_text(LEGACY)
        r = self.wake("add", "new")
        self.assertEqual(r.returncode, 0, r.stderr)
        text = self.path.read_text()
        self.assertTrue(text.startswith("version = 1"))
        e = wr.load(self.path).entries
        self.assertEqual(sorted(e), ["builder", "fetch", "new", "worker"])
        self.assertEqual(e["fetch"]["cmd"], ["sh", "-c", "echo $AIMOST_WAKE_ROLE; true"])
        self.assertEqual(e["builder"]["model"], "opus")
        self.assertEqual(e["worker"]["relaunch"], "on")

    def test_add_against_a_newer_version_refuses_writing_nothing(self):
        self.path.write_text('version = 2\n\n[[entry]]\nname = "a"\nfuture = "x"\n')
        r = self.refused("add", "b", needle="version")
        self.assertIn("update the bridge", r.stderr)

    def test_add_against_a_neither_shape_file_refuses_naming_line(self):
        self.path.write_text('version = 1\n\n[[entry]]\nname = "a"\nbroken line\n')
        r = self.refused("add", "b")
        self.assertIn(":5", r.stderr)

    def test_lagging_unit_blocks_the_migration(self):
        self.path.write_text(LEGACY)
        self.set_unit("0.0.1")
        self.refused("add", "new", needle="setup --fix")
        self.refused("migrate", needle="setup --fix")
        self.refused("rm", "worker", needle="setup --fix")

    def test_unknown_unit_version_blocks_the_migration(self):
        self.path.write_text(LEGACY)
        for v in (None, ""):
            self.set_unit(v)
            self.refused("add", "new", needle="setup --fix")
            self.refused("migrate", needle="setup --fix")

    def test_a_lagging_unit_does_not_block_writes_to_a_toml_file(self):
        self.assertEqual(self.wake("add", "a").returncode, 0)
        self.set_unit("0.0.1")
        self.assertEqual(self.wake("add", "b").returncode, 0)

    def test_migrate_is_idempotent(self):
        self.path.write_text(LEGACY)
        self.assertEqual(self.wake("migrate").returncode, 0)
        first = self.snapshot()
        self.assertIn(b"version = 1", first)
        r = self.wake("migrate")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.snapshot(), first)
        e = wr.load(self.path).entries
        self.assertEqual(e["fetch"]["relaunch"], "warn")   # a cmd entry is never asked: no key written, reads warn
        self.assertNotIn("relaunch", first.decode().split('name = "fetch"')[1])

    def test_migrate_refuses_a_line_it_cannot_represent(self):
        self.path.write_text("worker\nrole --bg\n")
        r = self.refused("migrate")
        self.assertIn(":2", r.stderr)

    def test_migrate_refuses_a_newer_version(self):
        self.path.write_text("version = 2\n")
        self.refused("migrate", needle="update the bridge")

    def test_migrate_drops_a_failing_model(self):
        self.path.write_text("worker --model Bad_Model\n")
        self.assertEqual(self.wake("migrate").returncode, 0)
        self.assertIsNone(wr.load(self.path).entries["worker"]["model"])


class Show(WakeCliTest):
    def test_show_lists_fields(self):
        self.wake("add", "w", "--model", "opus", "--args", "-C", "--args", "/srv")
        out = self.wake("show").stdout
        for part in ("w", "adapter=claude", "model=opus", "args=-C /srv", "cmd=-", "relaunch=warn"):
            self.assertIn(part, out)
        self.assertEqual(self.wake("show", "nosuch").returncode, 1)

    def test_show_on_a_file_of_neither_shape_prints_the_reason_with_path_and_line(self):
        self.path.write_text('version = 1\n[[entry]]\nname = "a"\nbogus line\n')
        r = self.wake("show")
        self.assertEqual(r.returncode, 1)
        self.assertIn(f"{self.path}:4", r.stdout)


class Concurrent(WakeCliTest):
    def test_two_wake_add_processes_both_survive(self):
        e = dict(os.environ, PYTHONPATH=SRC)
        ps = [subprocess.Popen([sys.executable, "-m", "aimost", "wake", "add", n, "--args", "x"], env=e)
              for n in ("p1", "p2", "p3", "p4")]
        self.assertEqual([p.wait(timeout=60) for p in ps], [0, 0, 0, 0])
        self.assertEqual(sorted(wr.load(self.path).entries), ["p1", "p2", "p3", "p4"])


if __name__ == "__main__":
    unittest.main()
