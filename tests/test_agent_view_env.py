"""A role's tab may run with ``CLAUDE_CODE_DISABLE_AGENT_VIEW`` (no /background there); every ``claude`` the bridge
starts from that tab must not inherit it (delivery: "A claude the bridge starts never inherits the agent-view switch")."""
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from aimost import claude_store, wakecourier
from aimost.adapters import claude as claude_adapter

VAR = "CLAUDE_CODE_DISABLE_AGENT_VIEW"


class AgentViewEnv(unittest.TestCase):
    def test_clean_env_drops_it_and_keeps_the_rest(self):
        env = claude_adapter.clean_env({VAR: "1", "HOME": "/h"})
        self.assertNotIn(VAR, env)
        self.assertEqual(env["HOME"], "/h")

    def test_the_courier_launch_drops_it(self):
        self.assertNotIn(VAR, wakecourier.launch_env({VAR: "1", "HOME": "/h"}))

    def test_the_agents_list_drops_it(self):
        seen = []

        def run(argv, **kw):
            seen.append(kw.get("env") or {})
            return subprocess.CompletedProcess(argv, 0, stdout="[]", stderr="")

        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {VAR: "1"}), \
                mock.patch.object(claude_store, "roots", return_value=[Path(d)]), \
                mock.patch.object(claude_store.subprocess, "run", side_effect=run):
            self.assertEqual(claude_store.agents_list("claude"), [])
        self.assertTrue(seen)
        self.assertNotIn(VAR, seen[0])
        self.assertIn("CLAUDE_CONFIG_DIR", seen[0])

    def test_the_version_query_drops_it(self):
        seen = []

        def run(argv, **kw):
            seen.append(kw.get("env"))
            return subprocess.CompletedProcess(argv, 0, stdout="2.1.329 (Claude Code)", stderr="")

        with mock.patch.dict(os.environ, {VAR: "1"}), \
                mock.patch.object(claude_adapter.subprocess, "run", side_effect=run):
            self.assertTrue(claude_adapter._claude_version())
        self.assertIsNotNone(seen[0])
        self.assertNotIn(VAR, seen[0])


if __name__ == "__main__":
    unittest.main()
