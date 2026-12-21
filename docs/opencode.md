# OpenCode — the bundled adapter

[OpenCode](https://opencode.ai) V2 is a coding-agent harness with a shared background service: the service owns sessions, configuration, plugins and tool execution, and the CLI (`opencode2 run`, the TUI) is a client of it.
The *[bridge](glossary.md#bridge)* reaches a session through that service's loopback HTTP API and resumes a closed one with `opencode2 run --session <id>`.
The adapter ships as `src/aimost/adapters/opencode.py` and targets **V2** (2.6.6 at the time of writing); V1's API and plugin surface differ and are not supported.
The adapter's contract is in [adapters.md](adapters.md) (the `opencode` column of "The bundled adapters, exactly"); this page is the operator's guide.

## The binary and the service

- Install V2 with its postinstall: `npm install -g @opencode/cli@2.6.6` (an install interrupted half-way leaves a 229-byte shim that says "postinstall script was not run" — run the install again; the real binary is about 270 MB).
  The npm package installs two shims, `opencode` and `opencode2`.
- The adapter calls `opencode2` by default (`$AIMOST_OPENCODE_BIN` overrides it).
  On a machine with V1 installed through its own installer, `opencode` on `PATH` is V1, so the adapter does not use it.
- `opencode2 service start` starts the background service; `opencode2 service status` prints its URL (default port 49374, loopback only).
  The service is discovered by `opencode/service.json` in OpenCode's state directory (`$XDG_STATE_HOME` or `~/.local/state`; `$AIMOST_OPENCODE_STATE_DIR` overrides the directory): fields `url` and `password`.
  The API takes Basic auth `opencode:<password>`; the adapter uses only a loopback `http`/`https` URL with a password and never prints either.
- V2 reads its configuration from `~/.config/opencode` (`opencode.json(c)`, `agents/`, `skills/`, `plugins/`), and also reads `~/.claude/skills` and `~/.opencode` (the V1 directory) — for an isolated run set `XDG_CONFIG_HOME`, `XDG_DATA_HOME`, `XDG_STATE_HOME` and expect those two paths to be read anyway.
- Its API is described at `<url>/openapi.json`; `opencode2 api GET /api/info` is the quick check that the service answers.

## A role and its session

The adapter's map is `<state>/adapters/opencode-sessions.json` in the *bridge*'s state directory (`$AIMOST_STATE_DIR`, by default `~/.local/state/aimost`): a plain JSON object `{"role": "ses_..."}`.
A session joins the map through `note_session(role, id)` — called by the agent engine that creates the session, and by the *bridge*'s `inbox` hook on a session's first prompt once the plugin is installed (it hands the hook the role the session's metadata or title names); the first session to speak keeps the role, and the adapter writes the map only from `note_session`.
A role's session is created on the service (by the agent engine):

```sh
opencode2 api POST /api/session --data '{"title":"cx","agent":"cx","location":{"directory":"/srv/work"},"metadata":{"role":"cx"}}'
```

or by `opencode2 run --session <new id> --title <role> <prompt>` (a `--session` id that does not exist is created); `opencode2 run --title <role>` without `--session` creates a session with a generated id that has to be added to the map.
A custom agent (a role's instructions) is declared under `agents.<id>` in `opencode.json` (`mode`, `system`), and the session is created with `"agent":"<id>"`.

The wake registry entry names the adapter, the working directory in `--cwd`, the role's agent, its model and the auto-approval flag:

```toml
[[entry]]
name = "cx"
adapter = "opencode"
args = ["--cwd", "/srv/work", "--agent", "cx", "-m", "opencode/big-pickle", "--auto"]
relaunch = "on"
```

`--cwd` is the adapter's own argument (the pinned directory of the launch; `opencode2 run` has no `--cwd` flag, the session keeps its own location).
The rest of `args` is passed to `opencode2 run --session <id>` verbatim; an entry `model` is applied as `-m <model>` unless `-m`/`--model` is already in `args`.
The owner's global flags (`AIMOST_WAKE_ARGS`, a Claude `--settings`) are not applied and the first drop in a process is logged once.
`hint(name)` names the `aimost wake add <name> --adapter opencode --args --cwd --args <dir> --relaunch on` command and the map: the agent engine writes a role's session id there when it creates the session, and with `aimost setup --opencode` the *bridge*'s plugin joins a session whose title or metadata role is the role's name.

## Wake, liveness, nudge

- **Closed role** (`wake`): `opencode2 run --session <id> <args> <wake prompt>` from the pinned directory, started detached (`WAKE_DETACHED`) and judged by the inbox cursor within `AIMOST_WAKE_VERIFY_S` (300 s), as for Codex.
  `run --session` goes through the shared service and blocks until the turn ends; the service runs the prompt as a new turn of the same session.
  No map entry or no `--cwd`: the role is "nobody to wake" with the `hint` — the adapter never picks the harness's newest session.
- **Live session** (`live`): asks the service.
  `none` when the role has no session or the service answers 404 for it; `waiting` while `GET /api/session/{id}/permission` or `GET /api/session/{id}/form` is not empty (a person has to answer a permission request or a question); `busy` while the id is in `GET /api/session/active` (the server reports only `{"type":"running"}`); `idle` otherwise.
  `None` when the discovery file is absent, unusable, or a query fails or answers HTTP other than 200.
- **Nudge** (`nudge`): `POST /api/session/{id}/prompt` with `{"text": <wake text>, "delivery": "queue", "metadata": {"role": <name>}}` — the metadata carries the role to the *bridge*'s plugin — the wake text is the full wake prompt when the dispatcher's `/inbox` line matches (OpenCode has no `/inbox` command), otherwise `text` as given; the service accepts at once and runs the prompt as the next turn.
  `ok` on 2xx, `target` on 404, `fault` when the service is absent, does not answer or refuses otherwise; `fallback=True` answers `fault` (the prompt API is the only way).
- **Not present**: `sessions()` and `held()` — the adapter has no list of live sessions and no writer lock to probe (see the "Absent" cells in [adapters.md](adapters.md)).

## The guards' facts

`WRITE_TOOLS` is `shell` (`"shell"`), `write` and `edit` (the path is in `path`); `READ_TOOLS` is `read`, `glob`, `grep`, `webfetch`, `websearch`, `question`; `execute`, `subagent` and `skill` are in neither list (a skill may run scripts, as on Claude Code), so a peer turn is refused them until the owner lists them in `<config>/peer-tools`.
The role comes from `AIMOST_ROLE`, else from the session id of the hook input looked up in the map (the shared service runs a session without the role's environment, no `AIMOST_ROLE` reached the plugin in the probe); `turn_origin` reads the turn label `<marks>/<role>.turn`; `refuse` is the reason on stderr, exit code 2, which the plugin throws in `execute.before`.
The plugin calls these hooks with `--harness opencode` and passes the turn id as the prompt's message id; the ask guard is not wired for OpenCode yet, as the input shape of its `question` tool was not probed.

## Setup, the plugin and the skills

`aimost setup --opencode` installs the *bridge*'s side for OpenCode V2:

- `<config>/opencode/aimost-hook` — a stable hook shim that runs the `bin/aimost-hook` of the code its `code-root` names (the shim's content never changes; `aimost setup --fix` and the `units` hook move `code-root`);
- `<config>/opencode/plugin/index.js` — the plugin, rendered from `opencode-plugin/index.js` with the shim's path and the *bridge*'s config and state directories filled in;
- the plugin directory in OpenCode's config `plugins` array (`~/.config/opencode/opencode.json(c)`; `$AIMOST_OPENCODE_HOME`, else `$XDG_CONFIG_HOME/opencode`); a config that is not plain JSON (JSONC with comments) is never rewritten — the command refuses and prints the entry to add by hand; a backup `<file>.aimost-<UTC>.bak` precedes every write;
- the *bridge*'s skills `inbox`, `remind` and `session-mode` in `<config>/opencode/skills/<name>/SKILL.md`.

`opencode2 reload` applies the plugin and the skills.
`aimost setup --opencode --remove` takes back only the *bridge*'s entries and files (a skill whose text differs from the shipped one is left and named).
`aimost setup --check` reports the opencode lines where OpenCode is on the machine.

The plugin runs the *bridge*'s hooks (`aimost-hook <name> --harness opencode`) for a session whose role it knows — the prompt's `metadata.role`, else the session's `metadata.role`, else the session map, else its title when that names a role the *bridge* knows (a role of the wake registry on opencode, or one with an inbox) — and passes the role as `AIMOST_ROLE` (the shared service has no role environment).
Its hooks:

- `session.hook("prompt")`: the `inbox` hook joins the session to the map and labels the turn (`aimost_wake` in the hook input marks a wake whose text has no wake prefix — the engine's prompt with `metadata: {"source": "wake"}`); a wake turn's unread events are appended to the prompt text; `/session-mode …` is answered in place, in a session with no role too (the prompt text becomes the answer, as the prompt hook cannot block a prompt).
- `tool.hook("execute.before")`: `confirm-guard` and `quote-guard` for `shell`, `peer-guard` for every tool; a refusal (exit code 2) is `throw new Error(<stderr>)` — the harness cancels the call and the model sees the reason; any other failure of the hook (a missing shim, a timeout) leaves the call to the harness.
- `tool.hook("execute.after")`: `inbox` for urgent mid-turn events; their text goes into `session.hook("context")` as a system block of the next model request, once.
- `shell.hook("create.before")`: `AIMOST_ROLE` is set in the shell of a role's session, so `aimost post` and the skills answer as the role; a session known not to be a role gets none.
- `event.subscribe("session.execution.succeeded", "…failed", "…interrupted")`: the end of a turn (`Stop`); the rest of the inbox comes back as `{"decision": "block", "reason": …}` and the plugin sends it as a follow-up prompt of the same turn (`metadata: {"aimost": "inbox"}`).
  The subscriptions are server-wide across locations, so only the setup of the session's own location acts.

## What the probe recorded (V2, 2.6.6)

Live facts used by the adapter (live probe of 21.12.2026, recorded with the change `opencode-adapter`):

- `POST /api/session/{id}/prompt` returns the queued inbox item at once (`{"data": {"id": "msg_...", "type": "user", ...}}`); a turn runs as `session.execution.started` → `session.step.*` → `session.execution.succeeded`.
- `POST /api/session/{id}/compact` enqueues a `compaction` item (the API's compaction; there is no `/compact` command for `session/command`), and `GET /api/experimental/session/{id}/context/usage` reports `window.measured/limit/compactionTrigger/reserve` and `compacted/compactionCount`.
- `opencode2 run --session <id> --format json` prints one JSON object per line (`step_start`, `text`, `step_finish`) with `sessionID` and `part`.
- `opencode2 acp` speaks ACP v1 (`initialize`, `session/new|load|prompt`, `session/request_permission` with option ids `once`, `always`, `reject`).
- Plugins are local `.ts` files enabled in `opencode.json` `plugins` (a reload applies them); the plugin API offers `permission.hook("evaluate")`, `tool.hook("execute.before"/"after")`, `session.hook("prompt"/"context")`, `event.subscribe()`, and plugins may call `node:fs` and `node:child_process`.
- The *bridge*'s plugin, rendered by `aimost setup --opencode`, was run in an isolated profile (probe of 21.12.2026, recorded with the change `opencode-setup`): `event.prompt.text` set in the prompt hook reaches the model; a throw in `execute.before` cancels the call and the model sees the error's message; a block pushed into `event.system` reaches the next request; `ctx.session.get({sessionID})` answers the session's `title`, `metadata` and `location`; `ctx.session.prompt({sessionID, text, delivery, metadata})` starts a turn whose prompt hook sees the `metadata`; `ctx.shell.hook("create.before")` setting `event.env` reaches the shell; `ctx.event.subscribe()` delivers every event to every location's setup, so the session's own setup filters by `location.directory`; a throw in the prompt hook is an HTTP 500 error of the turn, not a block.
- Without a provider key V2 offers the free `opencode/*` models (public key); they hit a usage limit quickly and are for probing, not for roles.
