"""Shared test setup: every test gets its own HOME and state directories, nothing touches the real ones."""

from __future__ import annotations

import os as _os

# the props prefix is read once, at import: the machine's own (~/.config/aimost/props-prefix, e.g. `chat` after a team
# switch) must not leak into the tests — they run with the default unless the run sets AIMOST_PROPS_PREFIX itself
_os.environ.setdefault("AIMOST_PROPS_PREFIX", "aimost")

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SRC = str(Path(__file__).resolve().parent.parent / "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

ENV_KEYS = ("HOME", "USERPROFILE", "XDG_CONFIG_HOME", "XDG_STATE_HOME", "AIMOST_CONFIG_DIR", "AIMOST_STATE_DIR", "AIMOST_INBOX_DIR",
            "AIMOST_MARKS_DIR", "AIMOST_LINK_STATE_DIR", "AIMOST_WAKE_LIST", "AIMOST_ROLE", "AIMOST_URGENT_KINDS",
            "AIMOST_EVENT_MAX", "AIMOST_PLUGINS", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CONFIG_DIR",
            "AIMOST_CLAUDE_HOME", "AIMOST_CLAUDE_SETTINGS", "AIMOST_UNIT_DIR", "AIMOST_LAUNCHD_DIR",
            "AIMOST_SYSTEMCTL", "AIMOST_SERVICE_MANAGER", "AIMOST_TRACE", "AIMOST_TRACE_DIR",
            "AIMOST_TRACE_MAX_BYTES", "AIMOST_TRACE_PREVIEW", "AIMOST_ADAPTERS_DIR", "CODEX_HOME", "AIMOST_CODEX_BIN",
            "AIMOST_LOGIN_SHELL", "AIMOST_CWD_CACHE", "AIMOST_TITLE_INDEX_DIR",
            "AIMOST_SESSION_MAP_DIR", "AIMOST_SESSION_MAP_SLACK_S", "AIMOST_ACTIVITY_SYNC", "APPDATA",
            "AIA_STATE_DIR", "AIMOST_QUIET_TTL_S", "XDG_RUNTIME_DIR",
            "AIMOST_MCODE_BIN", "AIMOST_MCODE_TMUX_SESSION", "AIMOST_MCODE_ACP_PERMISSION",
            "AIMOST_MCODE_ACP_PERM_TIMEOUT_S", "AIMOST_MCODE_ACP_POLL_S", "AIMOST_CLAUDE_CONFIG_DIRS",
            "AIMOST_OPENCODE_BIN", "AIMOST_OPENCODE_STATE_DIR", "AIMOST_OPENCODE_HOME", "AIMOST_DIALOGS")


class IsolatedTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self._saved = {k: os.environ.get(k) for k in ENV_KEYS}
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        os.environ["HOME"] = str(self.tmp / "home")
        os.environ["USERPROFILE"] = os.environ["HOME"]   # Windows: expanduser("~") reads USERPROFILE, never HOME
        if os.name == "nt":
            os.environ["APPDATA"] = str(self.tmp / "home" / "AppData" / "Roaming")   # the user config dir on Windows
        os.environ["AIMOST_STATE_DIR"] = str(self.tmp / "state")
        os.environ["AIMOST_CONFIG_DIR"] = str(self.tmp / "config")
        os.environ["AIA_STATE_DIR"] = str(self.tmp / "aia-state")   # the engine's runtime state (quiet markers)
        os.environ["AIMOST_CODEX_BIN"] = str(self.tmp / "no-codex")   # the machine's own Codex is not this test's
        os.environ["AIMOST_OPENCODE_BIN"] = str(self.tmp / "no-opencode")   # nor the machine's own OpenCode
        os.environ["AIMOST_CWD_CACHE"] = str(self.tmp / "cwd-cache.json")   # not the machine's own, in the runtime dir
        # the activity step and reaction run inline: a detached `aimost activity` process outlives the test and writes
        # into its temporary directory while it is removed; the tests of the detached path unset it and wait for it
        os.environ["AIMOST_ACTIVITY_SYNC"] = "1"
        (self.tmp / "home").mkdir()
        from aimost import attest, trace
        attest.forget()        # what the server said about the edge account lives in the process: not across tests
        trace.reset()          # the log's once-an-hour failure memo and the loaded secrets are per test
        try:
            from aimost import dialogs
            dialogs.reset()    # the dialog database's once-an-hour failure memo, too
        except ImportError:
            pass

    def tearDown(self) -> None:
        for k, v in self._saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self._tmp.cleanup()

    def true_program(self) -> str:
        """A program that does nothing and succeeds, as ``/bin/true`` — which Windows does not have."""
        if os.name != "nt":
            return "/bin/true"
        exe = self.tmp / "true"
        exe.write_text("#!/bin/sh\nexit 0\n")
        return str(exe)

    def assertMode(self, st: os.stat_result, mode: int, msg: str = None) -> None:
        """POSIX permission bits of a stat result; Windows has none to check (ACLs, not modes)."""
        if os.name != "nt":
            self.assertEqual(st.st_mode & 0o777, mode, msg)

    def shadow_claude(self, source: str) -> dict:
        """A ``claude`` adapter of the owner's own in the adapters directory (discovery prefers it to the bundled one):
        the dispatcher asks it and no ``claude`` program. Returns the env for a subprocess too."""
        import textwrap
        d = self.tmp / "shadow"
        d.mkdir(exist_ok=True)
        (d / "claude.py").write_text(textwrap.dedent(source))
        os.environ["AIMOST_ADAPTERS_DIR"] = str(d)
        return {"AIMOST_ADAPTERS_DIR": str(d)}

    def claude_listing(self, rows: list) -> dict:
        """Env for a subprocess whose `claude agents --json` answers `rows` (a stand-in executable)."""
        import json
        fake = self.tmp / "fake-claude"
        fake.write_text("#!/bin/sh\necho '" + json.dumps(rows) + "'\n")
        fake.chmod(0o755)
        return {"AIMOST_CLAUDE_BIN": str(fake)}

    def aimost(self, *args: str, env: dict = None, input: str = None) -> subprocess.CompletedProcess:
        e = dict(os.environ, PYTHONPATH=SRC, PYTHONUTF8="1", **(env or {}))
        return subprocess.run([sys.executable, "-m", "aimost", *args], capture_output=True, text=True, encoding="utf-8",
                              env=e, input=input)
