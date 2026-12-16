"""The ``mcode`` adapter against the real ``mcode`` (delivery spec: "``mcode`` is a bundled adapter in the Codex family").

Runs only with ``AIMOST_IT=1`` and ``mcode`` on ``PATH`` signed in to a plan; it spends a few short turns of it. The
bridge's own directories are scratch, and the run never touches ``~/.minimax/hooks.json``: the wake is checked by the
session id it opens, not by a hook: the guard's refusal in a turn the chat started can only be seen through the hooks
file ``mcode`` reads, which is the owner's, so that stand is run by hand (docs/mcode.md) and not here."""

from __future__ import annotations

import os

REAL_HOME = os.environ.get("HOME", "")   # read before the tests' isolation: mcode's sign-in lives in the real home

import helpers  # noqa: F401

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

from fakes import SessionTest

from aimost.adapters import mcode

RUN = os.environ.get("AIMOST_IT") == "1" and shutil.which("mcode") is not None


def session_ids(stream: str) -> set:
    return set(re.findall(r'"sessionId":"(mvs_[0-9a-f]+)"', stream))


@unittest.skipUnless(RUN, "needs AIMOST_IT=1 and a signed-in mcode on PATH")
class Wake(SessionTest):
    @staticmethod
    def env() -> dict:
        return dict(os.environ, HOME=REAL_HOME, USERPROFILE=REAL_HOME)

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
        mcode.note_session("it-role", sid)
        argv, cwd = mcode.wake("it-role", model=None, args=["--cwd", str(work), "--permission", "full", "--no-ptc",
                                                           "--max-steps", "4", "--timeout", "1m"],
                               flags={}, unread=1)
        i = argv.index("--session")
        r = subprocess.run(argv[:i] + ["--output-format", "stream-json"] + argv[i:], cwd=cwd, capture_output=True,
                           text=True, timeout=180, env=self.env())
        # the run may stop at its step limit: the wake prompt sends the model to a scratch inbox, which has nothing
        self.assertEqual(session_ids(r.stdout), {sid}, "the wake ran in the noted session and opened no other")


if __name__ == "__main__":
    unittest.main()
