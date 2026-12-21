// The ai-most bridge's OpenCode V2 plugin, written by `aimost setup --opencode`.
// It runs the bridge's hook commands (bin/aimost-hook <name> --harness opencode) for an OpenCode session and turns their
// answers back into the harness's own hooks: the inbox is handed into a wake turn's prompt, the rest at the end of a
// turn as a follow-up prompt; the guards refuse a tool call by throwing in execute.before; the role is the session's
// metadata role (or a known title), passed to the hooks as AIMOST_ROLE, and the role is joined to the session map.
// The quoted placeholders below are replaced by `aimost setup --opencode` with absolute paths.
import { Plugin } from "@opencode/plugin"
import fs from "node:fs"
import path from "node:path"
import { execFile } from "node:child_process"

const HOOK = "__AIMOST_HOOK__"
const CONFIG_DIR = "__AIMOST_CONFIG_DIR__"
const STATE_DIR = "__AIMOST_STATE_DIR__"
const ROLE_RE = /^[A-Za-z0-9._-]{1,80}$/
const WAKE_PREFIX = "aimost dispatch →"
const FOLLOW_UP = "inbox"
const HOOK_TIMEOUT_MS = 10000
const SESSION_MODE_RE = /^\s*\/(?:ai-most:)?session-mode(?:\s+\S+)?\s*$/

// Runs one hook command without blocking the service: the answer's exit code is 2 for a guard's refusal, 0 for a pass.
function runHook(name, payload, role) {
  return new Promise((resolve) => {
    const env = { ...process.env, AIMOST_CONFIG_DIR: CONFIG_DIR, AIMOST_STATE_DIR: STATE_DIR }
    if (role) env.AIMOST_ROLE = role
    else delete env.AIMOST_ROLE
    let done = false
    const finish = (r) => {
      if (!done) {
        done = true
        resolve(r)
      }
    }
    try {
      const child = execFile(
        HOOK,
        [name, "--harness", "opencode"],
        { encoding: "utf8", timeout: HOOK_TIMEOUT_MS, env, maxBuffer: 8 * 1024 * 1024 },
        (err, stdout, stderr) => {
          if (!err) return finish({ code: 0, stdout: String(stdout || ""), stderr: String(stderr || "") })
          const code = typeof err.code === "number" ? err.code : 1
          finish({ code, stdout: String(stdout || ""), stderr: String(stderr || "") })
        },
      )
      if (child && child.stdin) {
        child.stdin.on("error", () => {})
        child.stdin.end(JSON.stringify(payload))
      }
    } catch {
      finish({ code: 1, stdout: "", stderr: "" })
    }
  })
}

function parseJson(s) {
  const t = String(s || "").trim()
  if (!t) return null
  try {
    return JSON.parse(t)
  } catch {
    return null
  }
}

function mapRole(sessionID) {
  try {
    const m = JSON.parse(fs.readFileSync(path.join(STATE_DIR, "adapters", "opencode-sessions.json"), "utf8"))
    if (m && typeof m === "object") {
      for (const r of Object.keys(m)) {
        if (m[r] === sessionID && ROLE_RE.test(r)) return r
      }
    }
  } catch {}
  return null
}

function roleName(s) {
  return typeof s === "string" && ROLE_RE.test(s) ? s : null
}

// The roles of the wake registry that run on opencode: a session title is a role only when the bridge knows that role.
function wakeListRoles() {
  const out = new Set()
  try {
    const text = fs.readFileSync(path.join(CONFIG_DIR, "wake.list"), "utf8")
    let name = ""
    let adapter = ""
    const flush = () => {
      if (name && adapter === "opencode") out.add(name)
    }
    for (const raw of text.split(/\r?\n/)) {
      const line = raw.trim()
      if (line.startsWith("[[entry]]")) {
        flush()
        name = ""
        adapter = ""
        continue
      }
      const m = line.match(/^([A-Za-z_]+)\s*=\s*"([^"]*)"/)
      if (!m) continue
      if (m[1] === "name") name = m[2]
      else if (m[1] === "adapter") adapter = m[2]
    }
    flush()
  } catch {}
  return out
}

function knownRole(name) {
  if (!name) return false
  if (wakeListRoles().has(name)) return true
  try {
    return fs.existsSync(path.join(STATE_DIR, "inbox", name))
  } catch {
    return false
  }
}

const trimText = (s) => String(s || "").replace(/\n+$/, "")

export default Plugin.define({
  id: "aimost-bridge",
  async setup(ctx) {
    const dir = String((ctx && ctx.location && ctx.location.directory) || "")
    const sessions = new Map() // sessionID -> { role, turnId }
    const pending = new Map() // sessionID -> [system notes from urgent events]
    let turnSeq = 0

    // The role of a session, in the order the spec names it: the prompt's metadata.role, the session's metadata.role,
    // the session map, then its title when that title is a known role.
    const roleOf = async (sessionID, meta) => {
      const fromMeta = roleName(meta && meta.role)
      if (fromMeta) return fromMeta
      const known = sessions.get(sessionID)
      if (known && known.role) return known.role
      let info = null
      try {
        info = await ctx.session.get({ sessionID })
      } catch {}
      const fromSession = roleName(info && info.metadata && info.metadata.role)
      if (fromSession) return fromSession
      const mapped = mapRole(sessionID)
      if (mapped) return mapped
      const title = roleName(info && info.title)
      if (title && knownRole(title)) return title
      return null
    }

    const stateOf = async (sessionID, meta, messageID) => {
      const role = await roleOf(sessionID, meta)
      const turnId = messageID || `${sessionID}-t${Date.now().toString(36)}-${++turnSeq}`
      const st = { role, turnId }
      sessions.set(sessionID, st)
      return st
    }

    // Who started the turn and the inbox at its start: a wake's events are handed into the prompt itself (the prompt's
    // text is the plugin's to rewrite); an owner's prompt is labelled owner and its events wait for the turn's end.
    try {
      await ctx.session.hook("prompt", async (event) => {
        const sid = String((event && event.sessionID) || "")
        if (!sid) return
        const meta = event.metadata && typeof event.metadata === "object" ? event.metadata : {}
        if (meta.aimost === FOLLOW_UP) return // the plugin's own follow-up: the turn keeps its label
        const prompt = event.prompt || (event.prompt = { text: "" })
        const text = String(prompt.text ?? "")
        const msgId = String(event.messageID || "")
        const st = await stateOf(sid, meta, msgId)
        const payload = { hook_event_name: "UserPromptSubmit", session_id: sid, turn_id: st.turnId, prompt: text, cwd: dir }
        if (SESSION_MODE_RE.test(text)) {
          const sm = parseJson((await runHook("session-mode", payload, st.role)).stdout)
          if (sm && sm.decision === "block" && typeof sm.reason === "string" && sm.reason) {
            prompt.text =
              "The ai-most bridge answered this command in your place: " +
              sm.reason +
              "\n\nDo not use any tools. Reply with that answer and nothing else."
          }
          return
        }
        if (!st.role) return
        const wake = text.startsWith(`${WAKE_PREFIX} ${st.role}:`) || meta.source === "wake"
        const r = await runHook("inbox", { ...payload, aimost_wake: wake }, st.role)
        const handed = r.code === 0 ? trimText(r.stdout) : ""
        if (handed) {
          prompt.text =
            text +
            "\n\n" +
            handed +
            "\n\n(These events were handed to you and acknowledged by the bridge in this prompt — `aimost inbox unread` would print nothing now.)"
        }
      })
    } catch {}

    // Mid-turn: urgent events handed after a tool call go into the next model request's system context, once.
    try {
      await ctx.session.hook("context", async (event) => {
        const sid = String((event && event.sessionID) || "")
        const notes = pending.get(sid)
        if (notes && notes.length && Array.isArray(event.system)) {
          pending.delete(sid)
          event.system.push({ type: "text", text: notes.join("\n\n") })
        }
      })
    } catch {}

    // The guards: a refusal (exit code 2) is a throw, the harness cancels the call and shows the model the message;
    // any other failure of the hook (a missing shim, a timeout) leaves the call to the harness.
    try {
      await ctx.tool.hook("execute.before", async (event) => {
        const sid = String((event && event.sessionID) || "")
        const known = sessions.get(sid)
        const role = (known && known.role) || mapRole(sid)
        if (!role) return
        const tool = String(event.tool || "")
        const input = event.input && typeof event.input === "object" ? event.input : {}
        const payload = {
          hook_event_name: "PreToolUse",
          session_id: sid,
          turn_id: (known && known.turnId) || sid,
          tool_name: tool,
          tool_input: input,
          cwd: dir,
        }
        const names = tool === "shell" ? ["confirm-guard", "quote-guard", "peer-guard"] : ["peer-guard"]
        for (const name of names) {
          const r = await runHook(name, payload, role)
          if (r.code === 2) throw new Error(trimText(r.stderr) || `aimost ${name} refused the call`)
        }
      })
    } catch {}

    try {
      await ctx.tool.hook("execute.after", async (event) => {
        const sid = String((event && event.sessionID) || "")
        const known = sessions.get(sid)
        const role = (known && known.role) || mapRole(sid)
        if (!role) return
        const input = event.input && typeof event.input === "object" ? event.input : {}
        const r = await runHook(
          "inbox",
          {
            hook_event_name: "PostToolUse",
            session_id: sid,
            turn_id: (known && known.turnId) || sid,
            tool_name: String(event.tool || ""),
            tool_input: input,
            cwd: dir,
          },
          role,
        )
        if (r.code !== 0) return
        const j = parseJson(r.stdout)
        const extra = j && j.hookSpecificOutput && j.hookSpecificOutput.additionalContext
        if (typeof extra === "string" && extra.trim()) {
          const list = pending.get(sid) || []
          list.push(extra.replace(/\n+$/, ""))
          pending.set(sid, list)
        }
      })
    } catch {}

    // The shell a role's session runs gets its role in AIMOST_ROLE, so `aimost post` and the skills answer as the role.
    // A session known to be no role never gets one, nor does a shell of a location with more than one session.
    try {
      await ctx.shell.hook("create.before", async (event) => {
        if (!event || typeof event !== "object") return
        const sid = String(event.sessionID || event.sessionId || "")
        let role = null
        if (sid) {
          const st = sessions.get(sid)
          role = (st && st.role) || mapRole(sid)
        } else if (sessions.size === 1) {
          const only = sessions.values().next().value
          role = only && only.role ? only.role : null
        }
        if (role) event.env = { ...(event.env || {}), AIMOST_ROLE: role }
      })
    } catch {}

    // The end of a turn: the rest of the inbox comes back as a follow-up prompt of the same turn.
    try {
      void (async () => {
        const seen = new Set()
        const remember = (id) => {
          seen.add(id)
          while (seen.size > 500) seen.delete(seen.values().next().value)
        }
        const types = ["session.execution.succeeded", "session.execution.failed", "session.execution.interrupted"]
        for await (const ev of ctx.event.subscribe({ types })) {
          const id = String((ev && ev.id) || "")
          if (id) {
            if (seen.has(id)) continue
            remember(id)
          }
          const sid = String((ev && ev.data && ev.data.sessionID) || "")
          if (!sid) continue
          let loc = ""
          try {
            const info = await ctx.session.get({ sessionID: sid })
            loc = String((info && info.location && info.location.directory) || "")
          } catch {
            continue
          }
          let same = false
          try {
            same = path.resolve(loc) === path.resolve(dir)
          } catch {
            same = loc === dir
          }
          if (!same) continue // subscriptions are server-wide: only the session's own location handles its end
          pending.delete(sid)
          const known = sessions.get(sid)
          const role = (known && known.role) || mapRole(sid)
          if (!role) continue
          const r = await runHook(
            "inbox",
            { hook_event_name: "Stop", session_id: sid, turn_id: (known && known.turnId) || sid, cwd: dir },
            role,
          )
          const j = parseJson(r.stdout)
          const reason = j && j.decision === "block" && typeof j.reason === "string" ? j.reason : ""
          if (reason.trim()) {
            try {
              await ctx.session.prompt({ sessionID: sid, text: reason, delivery: "queue", metadata: { aimost: FOLLOW_UP } })
            } catch {}
          }
        }
      })().catch(() => {})
    } catch {}
  },
})
