"""Claude Code plugin (repo root is the plugin): manifest, hook registration, the hook wrapper stays silent without the
bridge (delivery spec: hooks stay silent where there is no chat)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

from helpers import IsolatedTest

from aimost import __version__, hooks

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "bin" / "aimost-hook"


class Manifest(IsolatedTest):
    def test_plugin_and_marketplace(self):
        p = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text())
        self.assertEqual((p["name"], p["version"], p["license"]), ("ai-most", __version__, "MIT"))
        m = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text())
        self.assertEqual([(x["name"], x["source"]) for x in m["plugins"]], [("ai-most", "./")])

    def test_the_changelog_names_the_current_version(self):
        """A release adds its notes to CHANGELOG.md, newest first (CONTRIBUTING, "Releasing")."""
        heads = re.findall(r"(?m)^## (\d+\.\d+\.\d+) — \d{4}-\d\d-\d\d$", (ROOT / "CHANGELOG.md").read_text())
        self.assertTrue(heads, "CHANGELOG.md has no '## X.Y.Z — YYYY-MM-DD' heading")
        self.assertEqual(heads[0], __version__, "the newest entry of CHANGELOG.md is the current version")

    def test_hooks_registered_as_the_hook_bodies_expect(self):
        reg = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
        got = set()
        for event, groups in reg.items():
            for g in groups:
                for h in g["hooks"]:
                    m = re.fullmatch(r"\$\{CLAUDE_PLUGIN_ROOT\}/bin/aimost-hook ([a-z-]+)( --harness claude)?", h["command"])
                    self.assertTrue(m, h["command"])
                    self.assertIn(m.group(1), set(hooks.HOOKS) | {"gitlab"})
                    got.add((event, g.get("matcher", ""), m.group(1)))
        self.assertEqual(got, {("SessionStart", "", "units"), ("PostToolUse", "*", "inbox"), ("PostToolUse", "Bash", "gitlab"), ("Stop", "", "inbox"), ("Stop", "", "wait-guard"), ("UserPromptSubmit", "", "session-mode"),
                               ("PreToolUse", "AskUserQuestion|Bash", "ask-guard"),
                               ("PreToolUse", "Bash", "confirm-guard"), ("PreToolUse", "Bash", "quote-guard"),
                               ("PreToolUse", ".*", "peer-guard"), ("PostToolUse", "AskUserQuestion", "ask-mirror"),
                               ("PostToolUseFailure", "AskUserQuestion", "ask-mirror")})

    def test_every_guard_names_its_harness(self):
        reg = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
        guards = [(g.get("matcher", ""), h["command"]) for groups in reg.values() for g in groups for h in g["hooks"]
                  if h["command"].split()[1] in ("ask-guard", "confirm-guard", "quote-guard", "peer-guard", "wait-guard")]
        self.assertEqual(len(guards), 5)
        for matcher, command in guards:
            self.assertTrue(command.endswith(" --harness claude"), command)

    def test_the_peer_guard_sees_every_tool(self):
        """A tool nobody named (an MCP tool) is seen by the hook only when the matcher covers it."""
        reg = json.loads((ROOT / "hooks" / "hooks.json").read_text())["hooks"]
        matchers = [g["matcher"] for g in reg["PreToolUse"] if "peer-guard" in g["hooks"][0]["command"]]
        self.assertEqual(matchers, [".*"])
        for tool in ("Bash", "Read", "mcp__tracker__create_issue", "apply_patch", "Task"):
            self.assertTrue(re.fullmatch(matchers[0], tool), tool)

    def test_setup_command(self):
        text = (ROOT / "commands" / "setup.md").read_text()
        self.assertTrue(text.startswith("---\ndescription: "))
        self.assertIn("aimost setup $ARGUMENTS", text)

    def test_new_bot_command(self):
        text = (ROOT / "commands" / "new-bot.md").read_text()
        self.assertTrue(text.startswith("---\ndescription: "))
        self.assertIn("aimost bot add <role> --desc \"<what the agent does>\" --wait", text)

    def test_inbox_command(self):
        # the dispatcher's wake message ends with `/inbox` — the plugin must ship that word (first-run-bootstrap)
        text = (ROOT / "commands" / "inbox.md").read_text()
        self.assertTrue(text.startswith("---\ndescription: "))
        self.assertIn("aimost inbox unread <role> --ack", text)

    def test_remind_skill(self):
        # reminders spec: the skill tells an agent the forms and the three commands, and not to use its own alarm
        text = (ROOT / "skills" / "remind" / "SKILL.md").read_text()
        self.assertTrue(text.startswith("---\nname: remind\ndescription: "))
        for needle in ("aimost remind add <when>", "aimost remind list", "aimost remind rm <id>", "+30m",
                       "2026-12-11 08:40", "CronCreate"):
            self.assertIn(needle, text)


class Wrapper(IsolatedTest):
    """The wrapper with a recording fake python: proves when Python is (not) started at all."""

    def setUp(self):
        super().setUp()
        self.rec = self.tmp / "py-called"
        fake = self.tmp / "fakepy"
        # what the started Python itself sees (on Windows Git Bash hands a native program Windows paths)
        code = "import os, sys; open(sys.argv[1], 'w').write(os.environ.get('PYTHONPATH', '') + '|' + ' '.join(sys.argv[2:]))"
        fake.write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" -c "{code}" "{self.rec.as_posix()}" "$@"\n')
        fake.chmod(0o755)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith(("AIMOST_", "XDG_"))}
        self.env.update(HOME=str(self.tmp / "home"), AIMOST_PYTHON=str(fake))

    def run_hook(self, name, *args, **env):
        return subprocess.run([str(HOOK), name, *args], input="{}", capture_output=True, text=True,
                              env=dict(self.env, **env))

    def home_files(self):
        return sorted(str(p.relative_to(self.tmp / "home")) for p in (self.tmp / "home").rglob("*"))

    def test_silent_without_the_bridge(self):
        for name in list(hooks.HOOKS) + ["gitlab"]:
            r = self.run_hook(name)
            self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""), name)
        self.assertFalse(self.rec.exists(), "no Python start without the bridge")
        self.assertEqual(self.home_files(), [])

    def test_runs_where_the_bridge_is(self):
        state = self.tmp / "home" / ".local" / "state" / "aimost"
        (state / "inbox").mkdir(parents=True)
        self.run_hook("inbox")
        pp, args = self.rec.read_text().strip().split("|")
        self.assertEqual(args, "-m aimost hook inbox")
        self.assertEqual(os.path.normpath(pp.split(os.pathsep)[0]), str(ROOT / "src"))
        self.rec.unlink()
        self.run_hook("gitlab")
        self.assertEqual(self.rec.read_text().strip().split("|")[1], "-m aimost gitlab hook")
        self.rec.unlink()
        self.run_hook("confirm-guard")
        self.assertFalse(self.rec.exists(), "guards look at the marks directory")
        (state / "marks").mkdir()
        self.run_hook("peer-guard")
        self.assertTrue(self.rec.exists())
        self.run_hook("peer-guard", "--harness", "claude")
        self.assertEqual(self.rec.read_text().strip().split("|")[1], "-m aimost hook peer-guard --harness claude",
                         "the flag reaches the hook body")

    def test_overrides_respected(self):
        (self.tmp / "inb").mkdir()
        self.run_hook("ask-guard", AIMOST_INBOX_DIR=str(self.tmp / "inb"))
        self.assertTrue(self.rec.exists())

    def test_units_hook_runs_when_the_mcode_code_root_exists(self):
        cfg = self.tmp / "home" / ".config" / "aimost" / "mcode"
        cfg.mkdir(parents=True)
        (cfg / "code-root").write_text("/somewhere\n")
        self.run_hook("units")
        self.assertTrue(self.rec.exists(), "an mcode-only machine's plugin update refreshes its mcode code-root")
        self.assertEqual(self.rec.read_text().strip().split("|")[1], "-m aimost hook units")

    def test_aimost_wrapper_runs_the_checkout(self):
        env = dict(self.env)
        env.pop("AIMOST_PYTHON")
        r = subprocess.run([str(ROOT / "bin" / "aimost"), "--version"], capture_output=True, text=True, env=env)
        self.assertEqual(r.stdout.strip(), __version__)
