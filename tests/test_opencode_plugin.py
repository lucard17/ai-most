"""The rendered OpenCode plugin (``opencode-plugin/index.js``) driven under Node with a mocked plugin context and a fake
hook shim: the prompt hook (role resolution, wake detection, inbox appended, session-mode, the follow-up skip), the
guards thrown in ``execute.before`` (only exit code 2 refuses), the mid-turn system block delivered once, the shell's
``AIMOST_ROLE``, and the Stop follow-up at the end of a turn (deduplicated, own location only).

Skipped where Node is not installed."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import unittest
from pathlib import Path

from helpers import IsolatedTest

from aimost import paths

NODE = shutil.which("node")

HARNESS = r"""
import fs from "node:fs"
import path from "node:path"
import { pathToFileURL } from "node:url"

const [pluginPath, workDir, hookDir] = process.argv.slice(2)
const mod = await import(pathToFileURL(pluginPath).href)
const plugin = mod.default
const assert = (cond, msg) => { if (!cond) throw new Error("FAIL: " + msg) }
assert(plugin && plugin.id === "aimost-bridge", "plugin id")
const sleep = (ms) => new Promise((r) => setTimeout(r, ms))
const waitFor = async (fn, ms = 3000) => {
  const t0 = Date.now()
  while (!fn()) {
    if (Date.now() - t0 > ms) throw new Error("timeout waiting")
    await sleep(20)
  }
}

function makeCtx(dir, infoOf) {
  const hooks = {}
  const prompts = []
  const queue = []
  let waiter = null
  const iterator = {
    next: () => new Promise((resolve) => {
      if (queue.length) return resolve({ value: queue.shift(), done: false })
      waiter = resolve
    }),
    return: async () => ({ done: true }),
  }
  const push = (ev) => {
    if (waiter) {
      const w = waiter
      waiter = null
      w({ value: ev, done: false })
    } else queue.push(ev)
  }
  const ctx = {
    location: { directory: dir },
    session: {
      hook: async (name, fn) => { hooks["session." + name] = fn },
      get: async ({ sessionID }) => infoOf(sessionID),
      prompt: async (arg) => { prompts.push(arg); return { id: "msg" } },
    },
    tool: { hook: async (name, fn) => { hooks["tool." + name] = fn } },
    shell: { hook: async (name, fn) => { hooks["shell." + name] = fn } },
    event: { subscribe: ({ types }) => ({ [Symbol.asyncIterator]: () => iterator }) },
  }
  return { ctx, hooks, prompts, push }
}

const dirA = path.join(workDir, "workA")
const dirB = path.join(workDir, "workB")
fs.mkdirSync(dirA, { recursive: true })
fs.mkdirSync(dirB, { recursive: true })

const infos = {
  ses_1: { id: "ses_1", title: "whatever", metadata: { role: "cx" }, location: { directory: dirA } },
  ses_2: { id: "ses_2", title: "not a role at all", metadata: {}, location: { directory: dirA } },
  ses_3: { id: "ses_3", title: "cx", metadata: {}, location: { directory: dirA } },
  ses_4: { id: "ses_4", title: "random", metadata: {}, location: { directory: dirA } },
  ses_other: { id: "ses_other", title: "cx", metadata: { role: "cx" }, location: { directory: dirB } },
}
const { ctx, hooks, prompts, push } = makeCtx(dirA, (sid) => infos[sid] || null)
await plugin.setup(ctx)

// ── 1. the prompt hook
const log = () => {
  try {
    return fs.readFileSync(path.join(hookDir, "log.jsonl"), "utf8").trim().split("\n").filter(Boolean).map((l) => JSON.parse(l))
  } catch { return [] }
}
const clear = () => { try { fs.unlinkSync(path.join(hookDir, "log.jsonl")) } catch {} }
const respond = (name, out = "", err = "", rc = 0) => {
  for (const [suffix, text] of [[".out", out], [".err", err], [".rc", String(rc)]]) {
    try { fs.writeFileSync(path.join(hookDir, name + suffix), text) } catch {}
  }
}
respond("inbox", "📬 Inbox: hello\n")
respond("session-mode", "")

let ev = { sessionID: "ses_1", messageID: "m1", prompt: { text: "aimost dispatch → cx: 1 new in the inbox." }, metadata: {} }
await hooks["session.prompt"](ev)
assert(ev.prompt.text.includes("📬 Inbox: hello"), "a wake prompt gets the inbox appended")
let calls = log()
let inboxCall = calls.find((c) => c.name === "inbox")
assert(inboxCall, "inbox hook was called")
assert(inboxCall.role === "cx", "role from the session metadata passed as AIMOST_ROLE")
assert(inboxCall.argv.join(" ") === "inbox --harness opencode", "hook argv")
assert(inboxCall.input.hook_event_name === "UserPromptSubmit", "hook event name")
assert(inboxCall.input.turn_id === "m1", "turn id is the prompt's message id")
assert(inboxCall.input.aimost_wake === true, "the role's wake prefix is a wake")
assert(!calls.some((c) => c.name === "session-mode"), "session-mode runs only for a /session-mode prompt")

// an owner prompt: not a wake, nothing appended when the hook answers nothing
clear()
respond("inbox", "")
ev = { sessionID: "ses_1", messageID: "m2", prompt: { text: "what time is it?" }, metadata: {} }
await hooks["session.prompt"](ev)
assert(ev.prompt.text === "what time is it?", "an owner prompt is left as it is")
inboxCall = log().find((c) => c.name === "inbox")
assert(inboxCall && inboxCall.input.aimost_wake === false, "an owner prompt is not a wake")

// a wake prompt of another role's prefix is not a wake
clear()
ev = { sessionID: "ses_1", messageID: "m3", prompt: { text: "aimost dispatch → other: 1 new in the inbox." }, metadata: {} }
await hooks["session.prompt"](ev)
assert(log().find((c) => c.name === "inbox").input.aimost_wake === false, "a wake prefix of another role is not a wake")

// an engine wake with metadata source wake is a wake without the prefix
clear()
ev = { sessionID: "ses_1", messageID: "m4", prompt: { text: "the focus brief" }, metadata: { source: "wake" } }
await hooks["session.prompt"](ev)
assert(log().find((c) => c.name === "inbox").input.aimost_wake === true, "metadata source wake is a wake")

// the plugin's own follow-up is skipped
clear()
ev = { sessionID: "ses_1", messageID: "m5", prompt: { text: "rest of the inbox" }, metadata: { aimost: "inbox" } }
await hooks["session.prompt"](ev)
assert(log().length === 0, "the follow-up prompt calls no hook")
assert(ev.prompt.text === "rest of the inbox", "the follow-up prompt is untouched")

// /session-mode is answered in place
clear()
respond("session-mode", '{"decision": "block", "reason": "cx: auto → chat (background)"}')
ev = { sessionID: "ses_1", messageID: "m6", prompt: { text: "/session-mode" }, metadata: {} }
await hooks["session.prompt"](ev)
assert(ev.prompt.text.startsWith("The ai-most bridge answered this command in your place: cx: auto → chat"), "session-mode answer")
assert(!log().some((c) => c.name === "inbox"), "session-mode answer stops before the inbox hook")

// the same in a session with no role: the hook answers "no name"
clear()
respond("session-mode", '{"decision": "block", "reason": "this session has no name — /rename <role> first."}')
ev = { sessionID: "ses_2", messageID: "m7", prompt: { text: "/session-mode cli" }, metadata: {} }
await hooks["session.prompt"](ev)
assert(ev.prompt.text.includes("this session has no name"), "session-mode answer without a role")
assert(log()[0].role === null, "no role is passed for a non-role session")
respond("session-mode", "")

// a title is a role only when the bridge knows that role
clear()
respond("inbox", "HANDED")
ev = { sessionID: "ses_3", messageID: "m8", prompt: { text: "aimost dispatch → cx: 1 new in the inbox." }, metadata: {} }
await hooks["session.prompt"](ev)
assert(log().find((c) => c.name === "inbox").role === "cx", "a known title (wake.list) is a role")
clear()
ev = { sessionID: "ses_4", messageID: "m9", prompt: { text: "hello" }, metadata: {} }
await hooks["session.prompt"](ev)
assert(log().length === 0, "a plain prompt in a non-role session calls no hook at all")
assert(ev.prompt.text === "hello", "a non-role session's prompt is untouched")

// ── 2. guards in execute.before
respond("inbox", "")
clear()
respond("peer-guard", "", "", 0)
respond("confirm-guard", "", "", 0)
respond("quote-guard", "", "", 0)
await hooks["tool.execute.before"]({ sessionID: "ses_1", tool: "shell", input: { command: "ls" } })
calls = log().map((c) => c.name)
assert(JSON.stringify(calls) === JSON.stringify(["confirm-guard", "quote-guard", "peer-guard"]), "a shell call runs all three guards: " + calls)
const shellCall = log().find((c) => c.name === "peer-guard")
assert(shellCall.input.tool_name === "shell" && shellCall.input.tool_input.command === "ls", "the guard input")
assert(shellCall.input.hook_event_name === "PreToolUse" && shellCall.input.session_id === "ses_1", "the guard input names the session")
assert(shellCall.input.turn_id === "m6", "turn id is the last prompt message id: " + shellCall.input.turn_id)
clear()
await hooks["tool.execute.before"]({ sessionID: "ses_1", tool: "read", input: { path: "/x" } })
assert(JSON.stringify(log().map((c) => c.name)) === JSON.stringify(["peer-guard"]), "a non-shell call runs peer-guard only")

// only exit code 2 refuses
clear()
respond("quote-guard", "", "✍ aimost quote-guard: bad backtick\n", 2)
let threw = ""
try { await hooks["tool.execute.before"]({ sessionID: "ses_1", tool: "shell", input: { command: "x" } }) } catch (e) { threw = String(e.message) }
assert(threw.includes("quote-guard: bad backtick"), "exit code 2 throws the stderr as the error: " + threw)
respond("quote-guard", "", "", 0)
respond("peer-guard", "", "boom\n", 1)
threw = ""
try { await hooks["tool.execute.before"]({ sessionID: "ses_1", tool: "shell", input: { command: "x" } }) } catch (e) { threw = String(e.message) }
assert(threw === "", "a failing hook (not exit code 2) leaves the call to the harness")
respond("peer-guard", "", "", 0)

// a non-role session's tools call no guard
clear()
await hooks["tool.execute.before"]({ sessionID: "ses_4", tool: "shell", input: { command: "ls" } })
assert(log().length === 0, "a non-role session's tool call calls no hook")

// ── 3. execute.after and the context block, once
respond("inbox", '{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "URGENT-1"}}')
clear()
await hooks["tool.execute.after"]({ sessionID: "ses_1", tool: "shell", input: { command: "ls" } })
assert(log().find((c) => c.name === "inbox").input.hook_event_name === "PostToolUse", "PostToolUse input")
const sys1 = []
await hooks["session.context"]({ sessionID: "ses_1", system: sys1 })
assert(sys1.length === 1 && sys1[0].text === "URGENT-1", "the urgent event is a system block")
const sys2 = []
await hooks["session.context"]({ sessionID: "ses_1", system: sys2 })
assert(sys2.length === 0, "the block is delivered once, to the next request only")
respond("inbox", "")

// ── 4. the shell's AIMOST_ROLE
let se = { sessionID: "ses_1", env: { FOO: "1" } }
await hooks["shell.create.before"](se)
assert(se.env.AIMOST_ROLE === "cx" && se.env.FOO === "1", "a role's shell gets AIMOST_ROLE")
se = { sessionID: "ses_4", env: {} }
await hooks["shell.create.before"](se)
assert(!se.env.AIMOST_ROLE, "a session known not to be a role gets none")
se = { sessionID: "ses_unknown", env: {} }
await hooks["shell.create.before"](se)
assert(!se.env.AIMOST_ROLE, "an unknown session's shell gets none")

// ── 5. the end of a turn: Stop and the follow-up prompt
respond("inbox", '{"decision": "block", "reason": "REST of the inbox"}')
const before = prompts.length
push({ id: "e1", type: "session.execution.succeeded", data: { sessionID: "ses_1" } })
await waitFor(() => prompts.length === before + 1)
assert(prompts[before].sessionID === "ses_1" && prompts[before].text === "REST of the inbox", "the follow-up prompt carries the block reason")
assert(prompts[before].delivery === "queue" && prompts[before].metadata.aimost === "inbox", "the follow-up is marked")
const stopCall = log().filter((c) => c.name === "inbox").pop()
assert(stopCall.input.hook_event_name === "Stop" && stopCall.role === "cx", "Stop ran as the role")
// a duplicate event is handled once
push({ id: "e1", type: "session.execution.succeeded", data: { sessionID: "ses_1" } })
// another location's session is not handled here
push({ id: "e2", type: "session.execution.succeeded", data: { sessionID: "ses_other" } })
// a non-role session's end sends nothing
push({ id: "e3", type: "session.execution.succeeded", data: { sessionID: "ses_4" } })
await sleep(500)
assert(prompts.length === before + 1, "no duplicate, no foreign location, no non-role prompt")
respond("inbox", '{"decision": "block", "reason": "SECOND"}')
push({ id: "e4", type: "session.execution.interrupted", data: { sessionID: "ses_1" } })
await waitFor(() => prompts.length === before + 2)
assert(prompts[before + 1].text === "SECOND", "an interrupted turn's Stop hands what is left")

console.log("ALL OK")
"""

FAKE_SHIM = r'''#!/usr/bin/env python3
import json, os, sys
d = os.path.dirname(os.path.abspath(__file__))
name = sys.argv[1] if len(sys.argv) > 1 else ""
raw = sys.stdin.read()
with open(os.path.join(d, "log.jsonl"), "a") as f:
    f.write(json.dumps({"name": name, "argv": sys.argv[1:], "role": os.environ.get("AIMOST_ROLE"),
                        "input": json.loads(raw or "{}")}) + "\n")
rc = 0
try:
    rc = int(open(os.path.join(d, name + ".rc")).read().strip())
except Exception:
    pass
try:
    sys.stdout.write(open(os.path.join(d, name + ".out")).read())
except Exception:
    pass
try:
    sys.stderr.write(open(os.path.join(d, name + ".err")).read())
except Exception:
    pass
sys.exit(rc)
'''


class OpencodePluginTest(IsolatedTest):
    def setUp(self):
        super().setUp()
        self.root = Path(__file__).resolve().parent.parent
        self.work = self.tmp / "work"
        self.work.mkdir()
        (paths.config_dir()).mkdir(parents=True, exist_ok=True)
        self.shim = paths.config_dir() / "opencode" / "aimost-hook"
        self.shim.parent.mkdir(parents=True, exist_ok=True)
        self.shim.write_text(FAKE_SHIM, encoding="utf-8")
        self.shim.chmod(0o755)
        (paths.config_dir() / "wake.list").write_text(
            'version = 1\n\n[[entry]]\nname = "cx"\nadapter = "opencode"\n'
            f'args = {json.dumps(["--cwd", str(self.work)])}\n\n[[entry]]\nname = "zz"\nadapter = "codex"\n')
        from aimost import opencode_setup
        text = opencode_setup.render_plugin(self.root)
        self.assertIsNotNone(text, "the plugin template is missing")
        text = text.replace('import { Plugin } from "@opencode/plugin"', "const Plugin = { define: (d) => d }")
        self.plugin = self.tmp / "plugin" / "index.mjs"
        self.plugin.parent.mkdir(parents=True, exist_ok=True)
        self.plugin.write_text(text, encoding="utf-8")
        self.harness = self.tmp / "harness.mjs"
        # the fake shim lives in the config dir; the plugin renders HOOK as <config>/opencode/aimost-hook
        self.harness.write_text(HARNESS, encoding="utf-8")

    @unittest.skipUnless(NODE, "node is not installed")
    def test_the_plugin_hooks_over_a_mocked_context(self):
        r = subprocess.run([NODE, str(self.harness), str(self.plugin), str(self.work), str(self.shim.parent)], capture_output=True, text=True,
                           timeout=120, cwd=str(self.work))
        self.assertEqual(r.returncode, 0, r.stdout[-2000:] + "\n" + r.stderr[-2000:])
        self.assertIn("ALL OK", r.stdout)
