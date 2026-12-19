"""The ``mcode`` adapter against the real ``mcode`` (delivery spec: "``mcode`` is a bundled adapter in the Codex family",
"A closed ``mcode`` role is woken over the agent-client protocol").

Runs only with ``AIMOST_IT=1`` and ``mcode`` on ``PATH`` signed in to a plan; it spends a few short turns of it. The
bridge's own directories are scratch, and the run never touches ``~/.minimax/hooks.json``: the wake is checked by the
session its ACP worker resumes (the turn lands in the noted session and in no other), not by a hook: the guard's
refusal in a turn the chat started can only be seen through the hooks file ``mcode`` reads, which is the owner's, so
that stand is run by hand (docs/mcode.md) and not here."""

from __future__ import annotations

import os

REAL_HOME = os.environ.get("HOME", "")   # read before the tests' isolation: mcode's sign-in lives in the real home

import helpers  # noqa: F401

import base64
import json
import re
import shutil
import subprocess
import time
import unittest
import uuid
from pathlib import Path

from fakes import SessionTest

from aimost.adapters import mcode

RUN = os.environ.get("AIMOST_IT") == "1" and shutil.which("mcode") is not None


def session_ids(stream: str) -> set:
    return set(re.findall(r'"sessionId":"(mvs_[0-9a-f]+)"', stream))


def session_dir(sid: str) -> Path:
    # mcode's own layout: *-session_<base64url(session id)>/messages.jsonl under ~/.minimax/v2/sessions (0.8.8)
    tag = base64.urlsafe_b64encode(sid.encode("utf-8")).decode("ascii").rstrip("=")
    hits = list((Path(REAL_HOME) / ".minimax" / "v2" / "sessions").glob(f"*/*/*/*-session_{tag}"))
    if not hits:
        raise AssertionError(f"no session directory for {sid}")
    return hits[0]


@unittest.skipUnless(RUN, "needs AIMOST_IT=1 and a signed-in mcode on PATH")
class Wake(SessionTest):
    @staticmethod
    def env() -> dict:
        # the stand checks the resumed session, not the permission cards: without a bot for this throwaway role a
        # tool call in Ask mode would have no card to press
        return dict(os.environ, HOME=REAL_HOME, USERPROFILE=REAL_HOME, PYTHONPATH=helpers.SRC, PYTHONUTF8="1",
                    AIMOST_MCODE_ACP_PERMISSION="bypassPermissions")

    def exec(self, *args: str, cwd: Path) -> str:
        r = subprocess.run(["mcode", "exec", "--permission", "full", "--no-ptc", "--max-steps", "3", "--timeout", "2m",
                            "--output-format", "stream-json", *args], cwd=cwd, capture_output=True, text=True, timeout=180, env=self.env())
        return r.stdout

    def test_a_wake_resumes_the_session_and_opens_no_second_one(self):
        work = self.tmp / "proj"
        work.mkdir()
        first = session_ids(self.exec("Reply with the single word ready.", cwd=work))
        self.assertEqual(len(first), 1, first)
        sid = next(iter(first))
        role = f"it-role-{uuid.uuid4().hex[:8]}"   # a fresh name: the wake text of an old run cannot match it
        mcode.note_session(role, sid)
        wl = self.tmp / "wake.list"
        wl.write_text("version = 1\n\n[[entry]]\nname = \"" + role + "\"\nadapter = \"mcode\"\n"
                      f"args = {json.dumps(['--cwd', str(work), '--no-ptc'])}\nrelaunch = \"on\"\n")
        os.environ["AIMOST_WAKE_LIST"] = str(wl)
        started = time.time() - 1
        argv, cwd = mcode.wake(role, model=None, args=["--cwd", str(work), "--no-ptc"], flags={}, unread=1)
        self.assertEqual(argv[1:3], ["-m", "aimost"], "the wake is the ACP worker")
        r = subprocess.run(argv, cwd=cwd, capture_output=True, text=True, timeout=480, env=self.env())
        self.assertEqual(r.returncode, 0, r.stderr or r.stdout)
        log = (self.tmp / "state" / "adapters" / "mcode-acp" / f"{role}.log").read_text(encoding="utf-8")
        self.assertIn(f"({sid})", log)
        self.assertIn("turn ended (end_turn)", log)
        # the turn landed in the noted session, and no other session of mcode received that wake text
        fragment = f"aimost dispatch → {role}"
        root = Path(REAL_HOME) / ".minimax" / "v2" / "sessions"
        recent = [p for p in root.glob("*/*/*/*-session_*/messages.jsonl") if p.stat().st_mtime >= started]
        with_wake = {p.parent for p in recent if fragment in p.read_text(encoding="utf-8", errors="replace")}
        self.assertEqual(with_wake, {session_dir(sid)}, "the wake ran in the noted session and opened no other")


if __name__ == "__main__":
    unittest.main()
