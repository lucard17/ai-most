"""Quiet window — the engine's markers and their path (delivery spec, "A quiet session is not handed messages while it
compacts itself"): `<aia state>/quiet/<sid>.json` names the session's title — the role's name — and when the window
opened. The path mirrors `aia.state.state_dir`; an old or broken marker silences nothing."""

from __future__ import annotations

import json
import os
import time
import unittest

from helpers import IsolatedTest

from aimost import quiet


class Path(IsolatedTest):
    def marker(self, role, at=None, name="sid-1"):
        d = quiet.quiet_dir()
        d.mkdir(parents=True, exist_ok=True)
        rec = {"sid": name, "title": role, "at": time.time() if at is None else at, "action": "compact"}
        (d / f"{name}.json").write_text(json.dumps(rec))

    def test_a_fresh_marker_of_the_role_is_quiet_and_another_role_is_not(self):
        self.marker("ops")
        self.assertTrue(quiet.is_quiet("ops"))
        self.assertFalse(quiet.is_quiet("review"))

    def test_no_dir_is_not_quiet(self):
        self.assertFalse(quiet.is_quiet("ops"))
        self.assertFalse(quiet.is_quiet(""))

    def test_an_old_marker_expires(self):
        self.marker("ops", at=time.time() - quiet.ttl() - 10)
        self.assertFalse(quiet.is_quiet("ops"))
        os.environ["AIMOST_QUIET_TTL_S"] = "100000"
        self.assertTrue(quiet.is_quiet("ops"))

    def test_a_broken_marker_is_not_quiet(self):
        d = quiet.quiet_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "x.json").write_text("{not json")
        (d / "y.json").write_text(json.dumps(["a list"]))
        self.assertFalse(quiet.is_quiet("ops"))

    def test_a_marker_with_an_impossible_time_is_not_quiet(self):
        d = quiet.quiet_dir()
        d.mkdir(parents=True, exist_ok=True)
        (d / "overflow.json").write_text('{"title": "ops", "at": 1' + "0" * 400 + "}")
        (d / "huge.json").write_text('{"title": "ops", "at": 1e300}')
        (d / "inf.json").write_text('{"title": "ops", "at": Infinity}')
        (d / "nan.json").write_text('{"title": "ops", "at": NaN}')
        (d / "ahead.json").write_text(json.dumps({"title": "ops", "at": time.time() + 4000}))
        self.assertFalse(quiet.is_quiet("ops"))

    def test_the_path_mirrors_the_engine(self):
        saved = {k: os.environ.get(k) for k in ("AIA_STATE_DIR", "XDG_RUNTIME_DIR", "XDG_STATE_HOME")}
        try:
            os.environ["AIA_STATE_DIR"] = str(self.tmp / "explicit")
            self.assertEqual(quiet.quiet_dir(), self.tmp / "explicit" / "quiet")
            os.environ.pop("AIA_STATE_DIR")
            rt = self.tmp / "run"
            rt.mkdir()
            os.environ["XDG_RUNTIME_DIR"] = str(rt)
            os.environ.pop("XDG_STATE_HOME", None)
            self.assertEqual(quiet.quiet_dir(), rt / "ai-most-agents" / "quiet")
            os.environ.pop("XDG_RUNTIME_DIR")
            os.environ["XDG_STATE_HOME"] = str(self.tmp / "xdg-state")
            self.assertEqual(quiet.quiet_dir(), self.tmp / "xdg-state" / "ai-most-agents" / "quiet")
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


if __name__ == "__main__":
    unittest.main()
