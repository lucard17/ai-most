"""Fakes for hook, guard and dispatcher tests: Claude Code transcripts, a fake ``claude`` binary, extra env isolation."""

from __future__ import annotations

import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from helpers import IsolatedTest

EXTRA_ENV = ("AIMOST_CLAUDE_BIN", "AIMOST_WAKE_MIN_S", "AIMOST_WAKE_VERIFY_S", "AIMOST_RESUME_RETRY_S", "AIMOST_WAKE_ARGS",
             "AIMOST_WAKE_SETTINGS", "AIMOST_WAKE_NO_SCOPE", "AIMOST_POST_BIN", "AIMOST_BUSY_QUIET_S", "AIMOST_ASKS_DIR",
             "AIMOST_PEER_TMP", "AIMOST_PEER_WRITABLE", "AIMOST_CONFIRM_EVERY_S", "AIMOST_WAKE_HINT",
             "AIMOST_WAKE_ALERT_N", "AIMOST_WAKE_ALERT_COOLDOWN_S", "AIMOST_ADAPTERS_DIR", "AIMOST_CODEX_BIN",
             "AIMOST_WAKE_COURIER", "AIMOST_WAKE_TIMEOUT_S", "AIMOST_WAKE_MODEL", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN",
             "AIMOST_ASK_TERMINAL_S", "CLAUDE_CODE_AGENT", "CLAUDE_CODE_SESSION_ATTENDED", "AIMOST_LIVE_TTL_S", "AIMOST_WAKE_SETTLE_S", "AIMOST_LAUNCH_ENV", "AIMOST_LAUNCH_ENV_DROP", "AIMOST_LAUNCH_ENV_KEEP", "AIMOST_WAKE_MEM",
             "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy")

# the fake ``claude`` of ``SessionTest.fake_claude`` for Windows (the POSIX one is a sh script)
FAKE_CLAUDE_PY = """import os, sys
d = os.path.dirname(os.path.abspath(__file__))
a = sys.argv[1:]
if a[:1] == ["agents"]:
    sys.stdout.write(open(os.path.join(d, "agents.json")).read())
else:
    if "--bg" in " ".join(a):
        open(os.path.join(d, "bgenv"), "w").write("".join(f"{k}={v}\\n" for k, v in os.environ.items()))
    open(os.path.join(d, "calls"), "a").write(" ".join(a) + " @" + os.getcwd() + "\\n")
"""


def iso(offset_s: float = 0) -> str:
    return datetime.fromtimestamp(time.time() + offset_s, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.123Z")


class SessionTest(IsolatedTest):
    """IsolatedTest + the env keys hooks and the dispatcher read, + helpers to fake sessions."""

    def setUp(self) -> None:
        super().setUp()
        saved = {k: os.environ.pop(k, None) for k in EXTRA_ENV}

        def restore() -> None:
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
        self.addCleanup(restore)
        os.environ["AIMOST_LIVE_TTL_S"] = "0"   # the adapter's per-pass session list: every test sees its own list
        self.projects = self.tmp / "home" / ".claude" / "projects" / "p"
        self.projects.mkdir(parents=True)

    def session(self, name: str, cwd: Optional[str] = None, sid: Optional[str] = None) -> str:
        """A transcript titled ``name``; returns the session id."""
        sid = sid or str(uuid.uuid4())
        recs = [{"type": "custom-title", "customTitle": name, "sessionId": sid}]
        if cwd:
            recs.append({"type": "user", "cwd": cwd})
        self.transcript(sid).write_text("".join(json.dumps(r, separators=(",", ":")) + "\n" for r in recs))
        return sid

    def transcript(self, sid: str) -> Path:
        return self.projects / f"{sid}.jsonl"

    def append(self, sid: str, *recs: dict) -> None:
        with open(self.transcript(sid), "a") as f:
            for r in recs:
                f.write(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n")

    @staticmethod
    def user(kind: str, text: str = "x", offset_s: float = 0, uid: str = "") -> dict:
        return {"type": "user", "uuid": uid or str(uuid.uuid4()), "timestamp": iso(offset_s), "origin": {"kind": kind},
                "message": {"role": "user", "content": text}}

    @staticmethod
    def scheduled(text: str = "check the queue", offset_s: float = 0) -> dict:
        """The turn start Claude Code writes for a scheduled prompt (``CronCreate``, ``/loop``), as recorded live: a
        ``user`` record with ``turnOrigin: scheduled``, ``promptSource: system`` and no ``origin``."""
        return {"type": "user", "uuid": str(uuid.uuid4()), "timestamp": iso(offset_s), "isMeta": True,
                "message": {"role": "user", "content": text}, "promptSource": "system", "wakeupSource": "schedule_wakeup",
                "scheduledTaskId": "3e56e4f5", "turnOrigin": "scheduled", "queuePriority": "later"}

    @staticmethod
    def harness_prompt(turn_origin: str, text: str = "x", offset_s: float = 0, origin_kind: str = "") -> dict:
        """A ``user`` record a harness writes for a prompt nobody typed, by ``turnOrigin`` as recorded live: ``system``
        (a cross-session delivery notice), ``sdk`` (``claude -p``), ``auto_continuation`` (with ``origin.kind``
        ``auto-continuation``)."""
        rec = {"type": "user", "uuid": str(uuid.uuid4()), "timestamp": iso(offset_s), "isMeta": True,
               "message": {"role": "user", "content": text}, "promptSource": "system", "turnOrigin": turn_origin,
               "queuePriority": "later"}
        if origin_kind:
            rec["origin"] = {"kind": origin_kind}
        return rec

    @staticmethod
    def queued(kind: str, offset_s: float = 0, prompt: str = "do it") -> dict:
        return {"type": "attachment", "timestamp": iso(offset_s),
                "attachment": {"type": "queued_command", "prompt": prompt, "origin": {"kind": kind}}}

    def fake_claude(self, agents: list = ()) -> Path:
        """A ``claude`` that answers ``agents --json`` from agents.json and logs every other call (args @cwd) to calls."""
        d = self.tmp / "claude"
        d.mkdir(exist_ok=True)
        exe = d / "claude"
        if os.name != "nt":
            exe.write_text('#!/bin/sh\nd=$(dirname "$0")\nif [ "$1" = agents ]; then cat "$d/agents.json"; '
                           'else case "$*" in *--bg*) env > "$d/bgenv";; esac; echo "$* @$PWD" >> "$d/calls"; fi\n')
        else:   # the same in Python: a sh would see Git Bash's paths and environment, not the ones the bridge passed
            exe.write_text(f"#!{sys.executable}\n" + FAKE_CLAUDE_PY)
        exe.chmod(0o755)
        self.set_agents(list(agents))
        os.environ["AIMOST_CLAUDE_BIN"] = str(exe)
        return exe

    def set_agents(self, agents: list) -> None:
        (self.tmp / "claude" / "agents.json").write_text(json.dumps(agents))

    def calls(self) -> str:
        try:
            return (self.tmp / "claude" / "calls").read_text()
        except FileNotFoundError:
            return ""

    def clear_calls(self) -> None:
        (self.tmp / "claude" / "calls").write_text("")
