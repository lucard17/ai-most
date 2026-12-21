# What the contract asks of a harness, and why

The *[bridge](glossary.md#bridge)* talks to a coding-agent harness only through its *[adapter](glossary.md#adapter)* (`docs/adapters.md` is the author's guide to the interface).
This page says why that interface asks so little.
The guards that keep a peer's chat post from making a session act are not part of that interface yet; what they do and where Claude Code and Codex differ is in [authority.md](authority.md).
It rests on a check of four harnesses made on 5 December 2026 and of MiniMax Code on 16 December 2026, and every cell below carries the kind of evidence behind it.

- **run**: tried on this machine.
- **local**: read from the installed program's help or type definitions.
- **docs**: read from the harness's published documentation, not run.
- **unknown**: not found, so the *bridge* claims nothing.

Versions: Claude Code at the version current on the day, Codex 0.142.2, opencode 1.14.31, pi from its documentation only, MiniMax Code 0.8.8. The opencode column was read from V1 1.14.31; the bundled `opencode` *adapter* targets V2 2.6.6 (`docs/opencode.md`).

## What each harness offers

| What the *bridge* could use | Claude Code | Codex | opencode | pi | MiniMax Code |
| ------------------------- | ----------- | ----- | -------- | -- | ---------- |
| Name at launch | `claude -n <role>` (run) | none (local) | `opencode run --title` (local) | `pi --name <role>` (docs) | none: the session id; a role is found by its directory (run, 0.8.8) |
| Rename later | `/rename` (run) | `/rename` (run) | `PATCH /session/{id}` on its API (local) | `/name`, or over RPC (docs) | unknown |
| Resume by name | no, by id; the *bridge* looks the id up by name (run) | yes, `codex exec resume <name>` (run) | no, by id (local) | no, by id or path (docs) | no, by id: the ACP worker loads the session with `session/load`; the *bridge* keeps the id its first hook named (run, 0.8.8) |
| State of a session | `claude agents --json` (run) | unknown; its `app-server` may have it | only through the `opencode serve` service (local) | only in `--mode rpc` (docs) | the screen of its terminal window; a journal of messages per session under `~/.minimax` (run, 0.8.8) |
| Waiting for a person | reported (run) | unknown | from the event stream (local) | no permission prompts at all (unknown) | an approval card on the screen in `smart` mode; none in `full`; in an ACP turn the *bridge* asks it as a chat card (run, 0.8.8) |
| Nudge a live idle session | a message to the session (run) | none; `app-server` may offer one (unknown) | `prompt_async` on its API (local) | RPC `prompt` (docs) | typed into its window and Enter, run as a turn (run, 0.8.8) |
| Hook at the start of a turn ([the guards' facts](#the-harness-names-the-facts-the-guards-rest-on-and-the-hook-asks-only-the-bundled-adapter)) | yes (run) | yes, `UserPromptSubmit` (run, 0.174.0) | yes: the *bridge*'s OpenCode plugin on `session.hook("prompt")` (V2, run, 2.6.6); V1 had a plugin on `chat.message` (local) | an extension on `before_agent_start` (docs) | yes, `UserPromptSubmit`, with `turn_id` and `cwd` but a cleaned environment (run, 0.8.8) |
| Deny a tool call ([the guards' facts](#the-harness-names-the-facts-the-guards-rest-on-and-the-hook-asks-only-the-bundled-adapter)) | yes (run) | yes (docs) | yes: the plugin throws in `tool.hook("execute.before")` and the model sees the message (V2, run, 2.6.6); V1 had `permission.ask` (local) | `tool_call` returning a block (docs) | yes, exit code 2 or `decision: block`; the tool names are lower case (run, 0.8.8) |
| Hold the stop of a turn | yes (run) | yes, `decision: block`; the continuation keeps the turn's id (run, 0.174.0) | not held in place (no Stop hook): the plugin runs the Stop hook on `session.execution.succeeded` and sends a block reason as a follow-up prompt of the same session (V2, run, 2.6.6) | no (docs) | yes, `decision: block` named in its hook documentation; not run (docs, 0.8.8) |
| How the *bridge*'s hooks get there | the Claude Code plugin registers them (run) | `aimost setup --codex` writes them into `$CODEX_HOME/hooks.json`, and the owner trusts them with `/hooks`; an untrusted hook is skipped silently (run, 0.174.0) | `aimost setup --opencode` adds the *bridge*'s OpenCode plugin (V2) to the config's `plugins` and its skills to `<config>/opencode/skills`, and `opencode2 reload` applies it (run, 2.6.6) | no *adapter* yet | `aimost setup --mcode` writes them into `~/.minimax/hooks.json` with the switch `"enabled": true`; no trust step (run, 0.8.8) |
| Lifecycle commands typed into the pane | `/compact`, `/wake-up` (run) | `/compact` (docs) | compaction goes through its API, nothing is typed (local) | `/compact`, `/new`, `/resume` (docs) | `/compact` is built in (docs, 0.8.8) |
| A service of its own | none; files and `agents` | `app-server` | `opencode serve` | `--mode rpc`, or its SDK | `mcode acp` (a protocol server for an editor or a chat *bridge*) |

One *adapter* per harness program, whichever model sits behind it: DeepSeek, Qwen and other models run through these programs (through Claude Code by pointing its base URL at a compatible endpoint, through opencode by its provider setting) and use that program's *adapter*.
A model vendor's own harness is one more program, and gets its own *adapter* when someone writes one.
Only `claude`, `codex`, `mcode` and `opencode` are bundled; pi has no *adapter* yet, and the table above is what one could offer.

## The decisions

Each decision is stated as the rule, why the table forces it, and what breaks without it.

### One adapter per harness program

The rule: the *bridge*'s knowledge of how sessions live is one *adapter* per program, never per model.

Why: how a session lives (files, flags, a service) is a property of the program.
The model behind it changes nothing the *bridge* asks.

Otherwise: either every model gets a copy of the same code, or the core of the *bridge* grows a branch per harness.

### Every capability of an adapter is optional, and the floor is the turn-start hook

The rule: no function of the interface is required.
The one thing the *bridge* relies on from every harness is a hook at the start of a turn, so a session reads its inbox by itself on its next turn.

Why: the table has no capability that all four share except that hook.
pi's plain terminal mode has no outside channel, and Codex has no nudge.
A required function would drop a harness entirely.

Otherwise: only Claude Code could be connected, and the contract would again be built around it.

### The bridge reaches a harness only through its adapter, and the adapter chooses the way

The rule: the dispatcher asks what an *adapter* can do, never which harness it is; how the *adapter* reaches its harness is its own business.

Why: the ways differ in kind.
Claude Code is reached through files, opencode through `serve`, Codex through `app-server`, pi through an RPC process.
The *bridge* need not know which.

Otherwise: the core carries a branch per harness, the asymmetry the contract was written to remove (the dispatcher once special-cased `claude` when it listed sessions).

### A role is a session's name, given when the owner likes, and the adapter turns it into an id

The rule: the role is the harness session's name.
The name is optional at launch and may be given later.
Turning a name into the harness's own id is the *adapter*'s `find`.

Why: all four harnesses have names, set in different ways, and only Codex resumes by name.
One word for the person, one *adapter* function for the how.

Otherwise (a role taken from an environment variable alone): the variable leaks into child processes and does not survive a resume.

### Resuming is always by id; the name only finds the id

The rule: `find(name)` gives an id, and `wake` resumes that id.

Why: an id is unique and names are not (two sessions may both be called `ops`; in opencode titles are not unique at all).
Only Codex can resume by name, and what it picks when two match is unknown.

Otherwise: the same role name could resume a different session on each harness, or on the same one on another day.

### The installation names its default harness

The rule: `AIMOST_DEFAULT_ADAPTER` names the harness of every role the registry does not name, and `claude` when it is not set.

Why: an installation usually has one subscription and one harness, so the owner writes it once.

Otherwise: every role would need its own registry line before it could be woken.

### Bringing back a closed session defaults to a warning

The rule: `relaunch` is `warn` unless the owner says otherwise, and `AIMOST_DEFAULT_RELAUNCH` sets the installation's default.

Why: a launch spends the model, and spending is the owner's explicit decision.
A server with background agents sets `on` in one line.

Otherwise: the *bridge* would start paid sessions nobody asked for.

### The harness names its lifecycle commands, and the owner's file only adds

The rule: the commands a tool prints into a pane (`/compact` and the like) are named by the harness's *adapter* in its `LIFECYCLE` constant; the owner's `lifecycle` file and `AIMOST_LIFECYCLE` add to them and never replace them.

Why: they differ by harness (`/compact` everywhere, `/new` and `/resume` in pi, nothing typed at all in opencode), and the *bridge* does not know them, the *adapter* does.
The owner adds the commands of their own plugins.

Otherwise (a file that replaces): a file naming one new command silently switches the guard off, `/wake-up` after a self-compaction counts as the owner's words, and a session's question stays in a terminal while the person is in the chat.

### The harness names the facts the guards rest on, and the hook asks only the bundled adapter

The rule: which tools write and which are known not to (`WRITE_TOOLS`, `READ_TOOLS`), how a session's role is found (`role_of`), who started the turn (`turn_origin`) and how a refusal looks (`refuse`) are named by the harness's bundled *adapter*, and the hook command names its harness (`--harness <name>`).
The policy — the weight of words, the peer mark, the read-only list, the scratch directories and the confirmation button — is one for every harness and stays in `hooks.py`.
In a peer turn a tool the *adapter* lists as reading passes, a tool it lists as writing is checked by its paths, and any other tool is refused with a reason that says what to add; the owner adds read tools in `<config>/peer-tools`.

Why: a guard that lets pass what it does not know is open to the first harness whose file tool has another name (Codex's `apply_patch`) and to every MCP tool, and each new harness would add branches to the hook.
The hook runs on every tool call, so it reads the bundled module as it reads `LIFECYCLE` and never a discovered one: a file that says "nothing writes" must not switch a guard off.

Otherwise: either the guards keep Claude Code's tool names for ever, or an *adapter* file in the owner's directory decides what a guard lets through.
A harness whose *adapter* names none of the facts still works, unguarded and named: `aimost setup --check` says what is open and fails.

### "Waiting for a person" is used where the adapter can say it

The rule: the *bridge* does not wake a session that is waiting for a person, where its *adapter* can tell; where it cannot, only the rate limit of wakes protects the session.

Why: Claude Code says it directly, opencode through its events, pi has no permission prompts to wait on, and for Codex it is unknown.

Otherwise (required everywhere): opencode without its service and pi would stay outside the contract.

### Holding the stop of a turn is optional

The rule: delivery at the end of a turn, by blocking the stop, is used where the harness has it.

Why: Claude Code and Codex can hold a stop, opencode and pi cannot.

Otherwise: an event that arrives mid-turn waits for the next turn or for a nudge.

### Live control of opencode and pi exists only for sessions started through their service

The rule: state and nudge for these two harnesses are available when the session was started through `opencode serve` or pi's RPC mode, and not for a plain terminal session.

Why: from outside, a plain terminal session of those programs cannot be seen.

Otherwise: the contract would promise a state and a nudge it cannot deliver.
This is the owner's choice of how to run sessions, and the product's principle is that every way works while what the *bridge* can do depends on the one chosen: terminal tabs, background sessions, a server, or chat only.
