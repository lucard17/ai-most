"""``aimost connection`` — a connection read and changed without its secrets (connections spec)."""

from __future__ import annotations

import contextlib
import io
import json
import os
import re
import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from helpers import SRC, IsolatedTest
from aimost import botadmin, connections, oslock

ROOT = Path(__file__).resolve().parent.parent
FILE = ("# my work server\n"
        "URL=https://chat.example.org\n"
        "TEAM=t\n"
        "OWNER=ann\n"
        "\n"
        "HOURS=mon-fri 10-18\n"
        "SESSIONS=a,b\n"
        "# the button key\n"
        "EDGE_SECRET=0ld-s3cr3t\n"
        "SOME_PLUGIN_KEY=abc\n")


class World(IsolatedTest):
    def setUp(self):
        super().setUp()
        os.environ["AIMOST_SERVICE_MANAGER"] = "systemd"
        self.dir = self.tmp / "config" / "connections"
        self.dir.mkdir(parents=True)
        self.file = self.dir / "work.env"
        self.write(FILE)

    def write(self, text: str) -> None:
        self.file.write_bytes(text.encode("utf-8"))
        self.file.chmod(0o600)

    def text(self) -> str:
        return self.file.read_bytes().decode("utf-8")

    def secret(self, value: str, mode: int = 0o600) -> str:
        p = self.tmp / "value"
        p.write_bytes(value.encode("utf-8"))
        p.chmod(mode)
        return str(p)

    def run_(self, *args: str, rc: int = 0, input: str = None) -> str:
        """The command's whole output, stdout and stderr; its exit code is ``rc``."""
        r = self.aimost("connection", *args, input=input)
        out = r.stdout + r.stderr
        self.assertEqual(r.returncode, rc, out)
        self.assertNotIn("Traceback", out)
        return out

    def inside(self, *args: str, rc: int = 0) -> str:
        """The same in this process, where a test can patch what the command calls."""
        from aimost import cli_connection
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            got = cli_connection.main(list(args))
        self.assertEqual(got, rc, out.getvalue())
        return out.getvalue()

    def refused(self, *args: str, says: str, rc: int = 2, input: str = None) -> str:
        before = self.file.read_bytes()
        out = self.run_(*args, rc=rc, input=input)
        self.assertIn(says, out)
        self.assertEqual(self.file.read_bytes(), before, "a refusal changes nothing")
        return out


class Show(World):
    def test_ls_names_the_connections_and_the_default(self):
        (self.dir / "home.env").write_text("URL=u\n")
        (self.tmp / "config" / "default").write_text("work\n")
        self.assertEqual(self.run_("ls").splitlines(), ["home", "work (default)"])
        self.assertEqual(json.loads(self.run_("ls", "--json")),
                         [{"name": "home", "default": False}, {"name": "work", "default": True}])

    def test_hidden_values_never_print(self):
        self.write("OWNER=ann\nEDGE_SECRET=s3cr3t\nSOME_PLUGIN_KEY=abc\nTELEGRAM_TOKEN=\n")
        bots = self.tmp / "config" / "bots" / "work"
        bots.mkdir(parents=True)
        (bots / "deployer").write_text("b0t-t0ken")
        out = self.run_("show", "work")
        js = self.run_("show", "work", "--json")
        for x in (out, js):
            for secret in ("s3cr3t", "abc", "b0t-t0ken"):
                self.assertNotIn(secret, x)
        self.assertEqual(out.splitlines()[1:5],
                         ["OWNER=ann", "EDGE_SECRET: set", "SOME_PLUGIN_KEY: set", "TELEGRAM_TOKEN: empty"])
        self.assertIn("deployer", out)
        d = json.loads(js)
        self.assertEqual(d["settings"], [{"key": "OWNER", "hidden": False, "set": True, "value": "ann"},
                                         {"key": "EDGE_SECRET", "hidden": True, "set": True},
                                         {"key": "SOME_PLUGIN_KEY", "hidden": True, "set": True},
                                         {"key": "TELEGRAM_TOKEN", "hidden": True, "set": False}])
        self.assertEqual(d["bots"], ["deployer"])

    def test_an_unknown_connection(self):
        out = self.run_("show", "s3cr3t", rc=1)
        self.assertIn("work", out)
        self.assertNotIn("s3cr3t", out)
        self.assertNotIn("s3cr3t", self.run_("show", "../connections/s3cr3t", rc=1))

    def test_an_address_loses_its_credentials(self):
        self.write("URL=https://ann:pw@chat.example.org/x?t=1\nEDGE_PUBLIC=ann:pw@edge:8080\n")
        out = self.run_("show", "work")
        self.assertIn("URL=https://chat.example.org/x\n", out)
        self.assertIn("EDGE_PUBLIC=edge:8080\n", out)
        for url in ("https://ann:p/w@chat.example.org", "https://ann:12/w@chat.example.org",
                    "https://ann:12?w@chat.example.org", "https://ann:12#w@chat.example.org", "ann:12/w@edge:8080",
                    "https://ann:12 w@chat.example.org", "https://ann:12\\w@chat.example.org/x@y", "//ann:12@h/w"):
            self.write(f"URL={url}\n")
            for flag in ((), ("--json",)):
                out = self.run_("show", "work", *flag)
                self.assertNotIn("ann", out, url)
                self.assertNotIn("12", out, url)
        self.write("URL=https://ann:p/w@chat.example.org\n")
        self.assertIn("URL: set\n", self.run_("show", "work"))
        self.assertEqual(json.loads(self.run_("show", "work", "--json"))["settings"],
                         [{"key": "URL", "hidden": False, "set": True}])

    def test_comments_and_broken_lines_stay_hidden(self):
        self.write("OWNER=ann   # hunter2\nZm9vYmFy==\nplainsecret\n# hunter3\nTEAM= # hunter4\nHOURS=#hunter5\n"
                   "URL=https://chat.example.org # hunter6\n")
        for flag in ((), ("--json",)):
            out = self.run_("show", "work", *flag)
            for x in ("hunter", "Zm9vYmFy", "plainsecret"):
                self.assertNotIn(x, out)
        out = self.run_("show", "work")
        self.assertRegex(out, r"(?m)^OWNER=ann  \(.*the bridge reads the rest .* as part of the value")
        self.assertIn("line 2: not a setting\nline 3: not a setting\n", out)
        self.assertIn("URL=https://chat.example.org  (", out)
        self.assertEqual(json.loads(self.run_("show", "work", "--json"))["not_settings"], [2, 3])

    def test_an_at_sign_after_a_cut_comment(self):
        self.write("URL=https://ann:12 #w@chat.example.org\n")
        out = self.run_("show", "work")
        self.assertIn("URL: set", out)
        self.assertNotIn("ann", out)

    def test_a_base32_tail_is_not_a_setting(self):
        self.write("OWNER=ann\nMFRGGZDF==\nONSWG4TF====  \nHOURS=\n")
        for flag in ((), ("--json",)):
            out = self.run_("show", "work", *flag)
            for x in ("MFRGGZDF", "ONSWG4TF"):
                self.assertNotIn(x, out)
        self.assertIn("line 2: not a setting\nline 3: not a setting\n", self.run_("show", "work"))

    def test_control_characters_are_escaped(self):
        self.write("TEAM=t\x1b[31m\tx\u202ey\x9b\n")
        self.assertIn("TEAM=t\\x1b[31m\\tx\\u202ey\\x9b\n", self.run_("show", "work"))
        self.assertEqual(json.loads(self.run_("show", "work", "--json"))["settings"][0]["value"],
                         "t\\x1b[31m\\tx\\u202ey\\x9b")
        self.assertIn("old: t\\x1b[31m", self.run_("set", "work", "TEAM", "u"))

    def test_a_token_being_written_is_no_bot(self):
        bots = self.tmp / "config" / "bots" / "work"
        bots.mkdir(parents=True)
        for n in ("review", ".review.ab12cd34"):
            (bots / n).write_text("tok")
        self.assertIn("bots: review\n", self.run_("show", "work"))

    def test_an_unexpected_error_says_only_its_type(self):
        with mock.patch.object(connections, "bots", side_effect=ValueError("s3cr3t")):
            out = self.inside("show", "work", rc=1)
        self.assertIn("ValueError", out)
        self.assertNotIn("s3cr3t", out)

    def test_a_repeated_key_is_printed_once(self):
        self.write("OWNER=ann\nTEAM=t\nOWNER = bob\n")
        out = self.run_("show", "work")
        self.assertRegex(out, r"(?m)^OWNER=bob  \(on 2 lines")
        self.assertNotIn("ann", out)

    def test_a_file_that_is_not_utf8(self):
        self.file.write_bytes(b"OWNER=ann\nEDGE_SECRET=s3\xffcr3t\n")
        for args in (("show", "work"), ("set", "work", "TEAM", "x"), ("unset", "work", "TEAM")):
            out = self.run_(*args, rc=1)
            for x in ("s3", "cr3t", "0xff"):
                self.assertNotIn(x, out)

    def test_a_broken_plugin_says_nothing_here(self):
        """A plugin that fails to load may name its own key in the exception; this command loads no plugin."""
        d = self.tmp / "config" / "plugins"
        d.mkdir()
        (d / "p.py").write_text("raise ValueError('bad key s3cr3t')\n")
        self.assertNotIn("s3cr3t", self.run_("show", "work"))

    def test_the_list_is_the_documented_one(self):
        doc = (ROOT / "docs" / "connections.md").read_text(encoding="utf-8")

        def keys(title):
            part = doc.split(f"\n## {title}\n", 1)[1].split("\n## ", 1)[0]
            return re.findall(r"`([A-Z][A-Z0-9_]+(?:<role>)?)`", "\n".join(x for x in part.splitlines() if x.startswith("- ")))
        shown, hidden = keys("Shown keys"), keys("Known hidden keys")
        self.assertEqual(sorted(shown), sorted(connections.SHOWN_KEYS))
        self.assertEqual(sorted(hidden), sorted(connections.HIDDEN_KEYS))
        self.assertFalse(set(connections.SHOWN_KEYS) & set(connections.HIDDEN_KEYS))
        self.assertIn("THREAD_ROUTE", connections.HIDDEN_KEYS)
        self.assertIn("ASK_RELAY_ROLE_<role>", shown)

    def test_gateway_keys(self):
        self.write("API_GATEWAY=gw\nAPI_GATEWAY_KEY=gw-secret\n")
        out = self.run_("show", "work")
        self.assertIn("API_GATEWAY=gw", out)
        self.assertNotIn("gw-secret", out)
        d = json.loads(self.run_("show", "work", "--json"))
        self.assertIn({"key": "API_GATEWAY", "hidden": False, "set": True, "value": "gw"}, d["settings"])
        self.assertIn({"key": "API_GATEWAY_KEY", "hidden": True, "set": True}, d["settings"])
        self.refused("set", "work", "API_GATEWAY_KEY", "gw-secret", says="hidden")
        out = self.run_("set", "work", "API_GATEWAY_KEY", "--from", self.secret("gw-secret\n"))
        self.assertNotIn("gw-secret", out)
        self.assertEqual(connections.read_env(self.file)["API_GATEWAY_KEY"], "gw-secret")


class Set(World):
    def test_only_one_line_changes(self):
        out = self.run_("set", "work", "HOURS", "mon-fri 10-19")
        self.assertEqual(self.text(), FILE.replace("10-18", "10-19"))
        self.assertMode(self.file.stat(), 0o600)
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["work.env", "work.env.lock"])
        self.assertIn("mon-fri 10-18", out)
        self.assertIn("mon-fri 10-19", out)
        self.assertIn("systemctl --user restart aimost-link.service", out)
        self.assertNotIn("s3cr3t", out)
        self.assertNotIn("aimost setup", out)
        self.assertIn("aimost setup", self.run_("set", "work", "EDGE_ACCOUNT", "edge"))
        self.assertIn("aimost setup", self.run_("set", "work", "OWNER", "bob"))

    def test_the_restart_command_of_each_manager(self):
        for mgr, says in (("launchd", "launchctl kickstart"), ("schtasks", "/Run"), ("none", "by hand")):
            os.environ["AIMOST_SERVICE_MANAGER"] = mgr
            self.assertIn(says, self.run_("set", "work", "HOURS", "mon-fri 10-19"), mgr)

    @unittest.skipIf(os.name == "nt", "POSIX modes and links")
    def test_mode_line_endings_and_a_link_stay(self):
        real = self.tmp / "elsewhere" / "w.env"
        real.parent.mkdir()
        real.write_bytes(b"# c\r\nTEAM=t\r\nHOURS=x\r\nOWNER=ann")
        real.chmod(0o640)
        self.file.unlink()
        self.file.symlink_to(real)
        self.run_("set", "work", "HOURS", "mon-fri 10-19")
        self.run_("set", "work", "EXCLUDE", "scratch")
        self.assertTrue(self.file.is_symlink())
        self.assertEqual(real.read_bytes(), b"# c\r\nTEAM=t\r\nHOURS=mon-fri 10-19\r\nOWNER=ann\r\nEXCLUDE=scratch\r\n")
        self.assertMode(real.stat(), 0o640)
        self.assertEqual(sorted(p.name for p in real.parent.iterdir()), ["w.env", "w.env.lock"])

    def test_no_refusal_repeats_an_argument(self):
        for says, args in (("hidden", ("EDGE_SECRET", "s3cr3t")), ("not a key", ("EDGE_SECRET=s3cr3t",)),
                           ("cannot be read", ("EDGE_SECRET", "--from", "s3cr3t")), ("usage", ("OWNER", "ann", "s3cr3t")),
                           ("unknown option", ("OWNER", "--s3cr3t")), ("not a key", ("s3cr3t", "x")),
                           ("nearest", ("S3CR3T", "x")), ("not a key", ("NAME", "s3cr3t")),
                           ("empty", ("OWNER", " ")), ("usage", ("OWNER",)), ("usage", ("OWNER", "--from"))):
            out = self.refused("set", "work", *args, says=says)
            self.assertNotIn("s3cr3t", out.lower(), args)
        self.assertNotIn("s3cr3t", self.refused("unset", "work", "s3cr3t", says="not a key"))
        self.assertNotIn("s3cr3t", self.refused("unset", "work", "OWNER", "s3cr3t", says="usage"))
        self.assertNotIn("s3cr3t", self.refused("set", "s3cr3t", "OWNER", "ann", says="work", rc=1))
        self.assertNotIn("s3cr3t", self.refused("s3cr3t", says="usage"))
        self.assertIn("usage", self.refused(says="usage"))
        self.refused("--json", "set", "work", "OWNER", "bob", says="usage")
        self.refused("set", "--json", "work", "OWNER", "bob", says="unknown option")

    def test_a_hidden_value_comes_from_a_private_file(self):
        out = self.run_("set", "work", "EDGE_SECRET", "--from", self.secret("n3w-s3cr3t\n"))
        self.assertEqual(self.text(), FILE.replace("0ld-s3cr3t", "n3w-s3cr3t"))
        self.assertNotIn("s3cr3t", out)
        self.assertIn("EDGE_SECRET", out)
        self.assertIn("systemctl --user restart", out)
        out = self.run_("set", "work", "EDGE_SECRET", "--from", "-", input="p1ped\n")
        self.assertNotIn("p1ped", out)
        self.assertIn("\nEDGE_SECRET=p1ped\n", self.text())
        if os.name != "nt":
            out = self.refused("set", "work", "EDGE_SECRET", "--from", self.secret("0pen", 0o644), says="chmod 600")
            self.assertNotIn("0pen", out)
            fifo = self.tmp / "fifo"
            os.mkfifo(str(fifo), 0o600)
            self.refused("set", "work", "EDGE_SECRET", "--from", str(fifo), says="regular file")
        self.refused("set", "work", "EDGE_SECRET", "--from", str(self.tmp), says="regular file")
        for bad, says in (("", "empty"), ("\n", "empty"), ("s3a\ns3b\n", "line"), ("s3a # s3b", "#")):
            out = self.refused("set", "work", "EDGE_SECRET", "--from", self.secret(bad), says=says)
            self.assertNotIn("s3a", out)
            self.assertNotIn("s3b", out)
        p = self.tmp / "binary"
        p.write_bytes(b"s3\xffa")
        p.chmod(0o600)
        self.assertNotIn("0xff", self.refused("set", "work", "EDGE_SECRET", "--from", str(p), says="UTF-8"))

    def test_a_value_with_its_own_key_in_front(self):
        for v in ("EDGE_SECRET=s3cr3t\n", "  EDGE_SECRET = s3cr3t\n", "\ufeffEDGE_SECRET=s3cr3t\n"):
            out = self.refused("set", "work", "EDGE_SECRET", "--from", self.secret(v), says="without EDGE_SECRET=")
            self.assertNotIn("s3cr3t", out)
        self.refused("set", "work", "HOURS", "HOURS=mon-fri 10-19", says="without HOURS=")

    def test_one_byte_order_mark_is_dropped(self):
        self.run_("set", "work", "EDGE_SECRET", "--from", self.secret("\ufeffn3w\r\n"))
        self.assertIn("\nEDGE_SECRET=n3w\n", self.text())

    @unittest.skipIf(os.name == "nt", "POSIX owners")
    def test_a_file_of_another_user_is_refused(self):
        src, uid = self.secret("k"), os.getuid()
        with mock.patch.object(os, "getuid", lambda: uid + 1):
            self.assertIn("another user", self.inside("set", "work", "EDGE_SECRET", "--from", src, rc=2))
        self.assertEqual(self.text(), FILE)

    @unittest.skipIf(os.name == "nt", "a POSIX shell closes the descriptor")
    def test_a_closed_standard_input(self):
        r = subprocess.run(["sh", "-c", 'exec "$0" -m aimost connection set work EDGE_SECRET --from - <&-', sys.executable],
                           capture_output=True, text=True, env=dict(os.environ, PYTHONPATH=SRC, PYTHONUTF8="1"))
        self.assertEqual(r.returncode, 2, r.stderr)
        self.assertIn("standard input", r.stderr)
        self.assertEqual(self.text(), FILE)

    def test_a_held_lock_is_not_waited_for_without_end(self):
        from aimost import cli_connection
        self.assertEqual(cli_connection.LOCK_WAIT_S, 10)
        fd = os.open(str(self.file) + ".lock", os.O_CREAT | os.O_RDWR, 0o600)
        self.addCleanup(os.close, fd)
        oslock.flock(fd, oslock.LOCK_EX)
        with mock.patch.object(cli_connection, "LOCK_WAIT_S", 0.2):
            t = time.monotonic()
            for args in (("set", "work", "HOURS", "x"), ("unset", "work", "HOURS")):
                self.assertIn("another command", self.inside(*args, rc=1))
            self.assertLess(time.monotonic() - t, 5)
        self.assertEqual(self.text(), FILE)

    def test_a_failed_write_leaves_no_copy(self):
        with mock.patch.object(connections.paths, "replace", side_effect=PermissionError(13, "no", "s3cr3t")):
            self.assertNotIn("s3cr3t", self.inside("set", "work", "HOURS", "x", rc=1))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["work.env", "work.env.lock"])
        self.assertEqual(self.text(), FILE)

    def test_a_killed_writers_copy_is_removed(self):
        """Also when the change itself changes nothing; only a name the writer makes for this file goes."""
        tmp = ".work.env.aimost-tmp-"
        stay = [".work.env.original", ".work.env.a1b2c3d4", tmp + "original.bak", tmp + "a1b2c3", tmp[:-1], "work.env.x.env",
                ".work.env.x.env.aimost-tmp-ab12cd3_", ".home.env.aimost-tmp-ab12cd3_", ".workxenv.aimost-tmp-ab12cd3_"]
        for n in stay + [tmp + "ab12cd3_", tmp + "zzzzzzzz"]:
            (self.dir / n).write_text("EDGE_SECRET=0ld")
        (self.dir / (tmp + "dirdirdi")).mkdir()
        stay.append(tmp + "dirdirdi")
        if os.name != "nt":
            (self.dir / (tmp + "linklink")).symlink_to(self.file)
            stay.append(tmp + "linklink")
        self.assertFalse(botadmin.admit_session(self.file, "a"))
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), sorted(stay + ["work.env", "work.env.lock"]))
        (self.dir / (tmp + "ab12cd3_")).write_text("x")
        if os.name != "nt":
            uid = os.getuid()
            with mock.patch.object(os, "getuid", lambda: uid + 1):
                botadmin.admit_session(self.file, "c")
            self.assertTrue((self.dir / (tmp + "ab12cd3_")).exists(), "another user's file")
        self.run_("set", "work", "HOURS", "x")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), sorted(stay + ["work.env", "work.env.lock"]))

    def test_the_writer_makes_the_name_it_removes(self):
        """A writer killed between the write and the rename: its real temp file goes with the next change."""
        with mock.patch.object(connections.paths, "replace", side_effect=KeyboardInterrupt), \
                mock.patch.object(os, "unlink", side_effect=OSError), self.assertRaises(KeyboardInterrupt):
            botadmin.admit_session(self.file, "c")
        self.assertEqual(len(list(self.dir.iterdir())), 3, "the copy is left")
        botadmin.admit_session(self.file, "c")
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), ["work.env", "work.env.lock"])

    @unittest.skipIf(os.name == "nt", "POSIX owners")
    def test_owner_and_group_stay(self):
        gids = [g for g in ([12345] if os.getuid() == 0 else os.getgroups()) if g != os.getgid()]
        if not gids:
            self.skipTest("this user has one group")
        os.chown(str(self.file), -1, gids[0])
        self.file.chmod(0o640)
        self.run_("set", "work", "HOURS", "x")
        self.assertEqual(self.file.stat().st_gid, gids[0])
        self.assertMode(self.file.stat(), 0o640)
        with mock.patch.object(os, "fchown", side_effect=PermissionError):
            self.inside("set", "work", "HOURS", "y")
        self.assertIn("HOURS=y\n", self.text(), "a failure is no failure of the change")
        self.assertMode(self.file.stat(), 0o600, "the group is another one now: it gets nothing")

    def test_a_shown_key_takes_no_file(self):
        out = self.refused("set", "work", "TEAM", "--from", self.secret("t0ken"), says="argument")
        self.assertNotIn("t0ken", out)
        self.refused("set", "work", "TEAM", "x", "--from", self.secret("t0ken"), says="argument")

    def test_an_unknown_key_needs_new(self):
        self.write("URL=u\nOWNER=ann\n")
        self.refused("set", "work", "HOUR", "mon-fri 10-19", says="HOURS")
        self.run_("set", "work", "EDGE_SECRET", "--from", self.secret("k"))
        self.assertEqual(self.text(), "URL=u\nOWNER=ann\nEDGE_SECRET=k\n")
        self.refused("set", "work", "MY_PLUGIN_KEY", "v4lue", "--new", says="hidden")
        self.run_("set", "work", "MY_PLUGIN_KEY", "--new", "--from", self.secret("v4lue"))
        self.run_("set", "work", "MY_PLUGIN_KEY", "--from", self.secret("v5lue"))
        self.assertTrue(self.text().endswith("\nMY_PLUGIN_KEY=v5lue\n"))

    def test_a_mediator_key_names_a_role(self):
        """The one key with another form: its end is a role's name as the inbox accepts it."""
        key = "ASK_RELAY_ROLE_ops-1"
        out = self.run_("set", "work", key, "ops")
        self.assertIn("old: not in the file\n  new: ops\n", out)
        self.assertEqual(self.text(), FILE + key + "=ops\n")
        self.assertIn(f"\n{key}=ops\n", self.run_("show", "work"))
        self.assertIn({"key": key, "hidden": False, "set": True, "value": "ops"},
                      json.loads(self.run_("show", "work", "--json"))["settings"])
        self.assertIn("argument", self.refused("set", "work", key, "--from", self.secret("t0ken"), says=key))
        for bad in ("../x", "x/y", "a b", "ops\n", "ops\nOWNER", "a" * 81, "ops=s3cr3t", "\u043e", "<role>"):
            out = self.refused("set", "work", "ASK_RELAY_ROLE_" + bad, "ops", says="not a key")
            self.assertNotIn("s3cr3t", out)
        self.refused("set", "work", "ASK_RELAY_role_ops-1", "ops", says="not a key")
        self.refused("set", "work", "ASK_MIRROR_ops-1", "ops", says="not a key")
        self.assertIn("old: ops", self.run_("unset", "work", key))
        self.assertEqual(self.text(), FILE)
        self.assertIn(f"{key} is not there", self.run_("unset", "work", key))
        self.refused("set", "work", "ASK_RELAY_ROLE", "ops", says="ASK_RELAY_ROLE_<role>")
        self.refused("set", "work", "ASK_RELAY_ROLE_", "ops", says="ASK_RELAY_ROLE_<role>")
        self.write("OWNER=ann\nASK_RELAY_ROLE_../x=hunter2\nASK_RELAY_ROLE_a.b=c # hunter3\n")
        out = self.run_("show", "work")
        self.assertIn("ASK_RELAY_ROLE_a.b=c  (", out)
        self.assertIn("line 2: not a setting", out)
        self.assertNotIn("hunter", out)

    def test_a_value_stays_one_line(self):
        for sep in ("\u0085", "\n", "\r", "\x0b", "\x0c", "\x1c", "\u2028", "\u2029", "\t", "\x1b"):
            self.refused("set", "work", "HOURS", f"mon-fri 10-19{sep}CONFIRMERS=ops:eve", says="line")
        self.refused("set", "work", "HOURS", "mon-fri 10-19 # CONFIRMERS", says="#")
        self.refused("set", "work", "HOURS", "#a #b", says="#")

    def test_an_address_with_credentials_is_refused(self):
        for key, v in (("URL", "https://ann:pw@chat.example.org"), ("URL", "https://chat.example.org/?t=pw"),
                       ("URL", "https://chat.example.org/#pw"), ("EDGE_PUBLIC", "ann:pw@edge:8080")):
            self.assertNotIn("pw", self.refused("set", "work", key, v, says="address"))
        for v in ("https://chat example.org", "ftp://chat.example.org", "ann:pw", "https://ann:12%40chat.example.org",
                  "https://chat.example.org/a%40b", "edge:8080/x"):
            self.refused("set", "work", "URL", v, says="address")
        self.run_("set", "work", "EDGE_PUBLIC", "edge:8080")
        self.assertIn("new: https://chat.example.org/a%20b\n", self.run_("set", "work", "URL", "https://chat.example.org/a%20b"))

    def test_unset(self):
        self.write("URL=u\nOWNER=ann\nHOURS=a\n# c\nHOURS = b\nEDGE_SECRET=s3cr3t\n")
        out = self.run_("unset", "work", "HOURS")
        self.assertEqual(self.text(), "URL=u\nOWNER=ann\n# c\nEDGE_SECRET=s3cr3t\n")
        self.assertRegex(out, r"old: b\n")
        self.assertNotIn("s3cr3t", self.run_("unset", "work", "EDGE_SECRET"))
        self.assertEqual(self.text(), "URL=u\nOWNER=ann\n# c\n")
        self.assertIn("not there", self.run_("unset", "work", "HOURS"))
        out = self.run_("unset", "work", "S3CR3T")
        self.assertIn("not there", out)
        self.assertNotIn("S3CR3T", out)
        self.write("URL=u\nOWNER=ann\nHOURS===\n")
        self.assertIn("old: ==", self.run_("unset", "work", "HOURS"))
        self.assertEqual(self.text(), "URL=u\nOWNER=ann\n")
        self.refused("unset", "work", "URL", says="does not work without")
        self.refused("unset", "work", "OWNER", says="does not work without")

    def test_a_repeated_key_stands_on_one_line(self):
        self.write("HOURS=a\nTEAM=t\n  HOURS = b  \nOWNER=ann\n")
        self.assertIn("old: b", self.run_("set", "work", "HOURS", "c"))
        self.assertEqual(self.text(), "TEAM=t\nHOURS=c\nOWNER=ann\n")

    def test_the_old_value_is_cleaned_as_in_show(self):
        self.write("URL=https://ann:pw@chat.example.org # hunter2\nTEAM=t # hunter3\n")
        out = self.run_("set", "work", "URL", "https://chat.example.org") + self.run_("set", "work", "TEAM", "u")
        for x in ("pw", "hunter"):
            self.assertNotIn(x, out)

    def test_admission_edits_the_line_the_reader_uses(self):
        self.write("SESSIONS=old\nOWNER=ann\nSESSIONS = a,b\n")
        self.assertTrue(botadmin.admit_session(self.file, "c"))
        self.assertEqual(connections.read_env(self.file)["SESSIONS"], "a,b,c")
        self.assertFalse(botadmin.admit_session(self.file, "a"))
        self.assertTrue(botadmin.unadmit_session(self.file, "b"))
        self.assertEqual(connections.read_env(self.file)["SESSIONS"], "a,c")
        self.assertFalse(botadmin.unadmit_session(self.file, "b"))
        self.write("SESSIONS = a,b\n")
        self.assertTrue(botadmin.admit_session(self.file, "c"))
        self.assertEqual(self.text(), "SESSIONS=a,b,c\n")

    def before_the_lock(self, edit):
        """Another writer finishes the moment before the lock is taken: a read done earlier would lose its change."""
        real, done, lock = oslock.flock, [], self.dir / "work.env.lock"

        def flock(f, op):
            if op & oslock.LOCK_EX and not done and lock.exists() and \
                    os.path.samestat(os.fstat(f if isinstance(f, int) else f.fileno()), lock.stat()):
                done.append(1)
                self.write(edit(self.text()))
            return real(f, op)
        self.addCleanup(lambda: self.assertTrue(done, "the lock was taken"))
        return mock.patch.object(oslock, "flock", flock)

    def test_two_writers_keep_both_changes(self):
        conn = {"NAME": "work", "OWNER": "ann", "TEAM": "t"}
        src = FILE + "BOT_OWNERS=ann:ann\nBOT_SERVICE=ann-a\n"
        for what, act, has in (
                ("admits", lambda: botadmin.admit_session(self.file, "c"), "SESSIONS=a,b,c\n"),
                ("removes", lambda: botadmin.unadmit_session(self.file, "b"), "SESSIONS=a\n"),
                ("renames a role", lambda: botadmin.rename_local(conn, "a", "z", True, "ann-a", "ann-z"),
                 "SESSIONS=z,b\n"),
                ("drops a prefix", lambda: botadmin._drop_env_write(conn, "ann-a", "a"), "BOT_SERVICE=a\n"),
                ("renames a prefix", lambda: botadmin._batch_local(conn, "ann", "bob", [], False, True),
                 "BOT_OWNERS=bob:ann\n")):
            with self.subTest(what):
                self.write(src)
                with self.before_the_lock(lambda t: t.replace("10-18", "10-19")):
                    act()
                self.assertIn(has, self.text())
                self.assertIn("HOURS=mon-fri 10-19\n", self.text())
        self.write(src)
        from aimost import cli_connection
        with self.before_the_lock(lambda t: t.replace("SESSIONS=a,b", "SESSIONS=a,b,c")), \
                mock.patch("sys.stdout"):
            self.assertEqual(cli_connection.main(["set", "work", "HOURS", "mon-fri 10-20"]), 0)
        self.assertIn("SESSIONS=a,b,c\n", self.text())
        self.assertIn("HOURS=mon-fri 10-20\n", self.text())

    def test_two_processes_at_once(self):
        head = "import sys; from pathlib import Path; from aimost import botadmin, cli_connection\n"
        env = dict(os.environ, PYTHONPATH=SRC, PYTHONUTF8="1")
        ps = [subprocess.Popen([sys.executable, "-c", head + body, str(self.file)], env=env,
                               stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True) for body in (
            "for i in range(40): assert cli_connection.main(['set', 'work', 'HOURS', f'mon-fri 1-{i}']) == 0",
            "for i in range(40): assert botadmin.admit_session(Path(sys.argv[1]), f'r{i}')")]
        stop, torn = threading.Event(), []

        def reader():
            while not stop.is_set():
                if not self.text().endswith("SOME_PLUGIN_KEY=abc\n"):
                    torn.append(1)
        t = threading.Thread(target=reader)
        t.start()
        try:
            for p in ps:
                err = p.communicate(timeout=120)[1]
                self.assertEqual(p.returncode, 0, err)
        finally:
            stop.set()
            t.join()
        self.assertFalse(torn, "a reader sees the old file or the new one")
        c = connections.read_env(self.file)
        self.assertEqual(c["HOURS"], "mon-fri 1-39")
        self.assertEqual(c["SESSIONS"], "a,b," + ",".join(f"r{i}" for i in range(40)))


if __name__ == "__main__":
    unittest.main()
