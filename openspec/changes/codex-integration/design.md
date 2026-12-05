# Design: Codex hooks from setup, the Codex turn source, the sandboxed default

Facts below were checked against codex-cli 0.142.2 on the maintainer's machine (`codex --help`, `codex exec --help`, `codex exec resume --help`, `codex app-server --help`, `codex features list`) and against the documentation and source cited inline.
The adapter facts were read in main (`src/aimost/adapters/codex.py`, `src/aimost/hooks.py`) after `wake-adapters` was archived and `session-contract` was merged.
What only a model turn can show is a probe question (P1–P12 and P14–P15), answered by group 0 of the tasks before any code.

## Facts the design rests on

- Hooks live in `hooks.json` next to each config layer — the user's is `$CODEX_HOME/hooks.json`, default `~/.codex/hooks.json` — or inline under `[hooks]` in that layer's `config.toml`; Codex warns at startup when one layer uses both (https://developers.openai.com/codex/hooks).
- A non-managed hook runs only once the [owner](../../../docs/glossary.md#owner) trusted it with `/hooks` in the CLI; trust is tied to the hook's current hash, so a new or changed hook is skipped until trusted again; `--dangerously-bypass-hook-trust` skips the check for one invocation (same page; `codex exec --help`).
- Trust is stored in the user's `config.toml` as `hooks.state."<key>".trusted_hash`, and the key of a hook from a file is positional — `file:<path>:<event>:<group index>:<handler index>` (https://github.com/openai/codex/blob/main/codex-rs/hooks/src/config_rules.rs, https://github.com/openai/codex/blob/main/codex-rs/app-server/src/effective_plugin_change.rs).
- The input of every turn-scoped hook carries `session_id`, `turn_id`, `transcript_path`, `cwd`, `hook_event_name`, `model` and `permission_mode`; `UserPromptSubmit` adds `prompt`, `Stop` adds `stop_hook_active` and `last_assistant_message`, `PreToolUse` adds `tool_name`, `tool_use_id`, `tool_input`, and `PostToolUse` adds `tool_response`; `session_id` is a required field of all four (https://github.com/openai/codex/tree/main/codex-rs/hooks/schema/generated).
- A `Stop` answer `{"decision": "block", "reason": …}` keeps Codex going: the reason becomes a continuation prompt that acts like a new user prompt (https://developers.openai.com/codex/hooks).
- `UserPromptSubmit` takes plain stdout or `hookSpecificOutput.additionalContext` as developer context; `PostToolUse` takes `hookSpecificOutput.additionalContext` and ignores plain stdout; a `PreToolUse` refusal is exit code 2 with the reason on stderr or `permissionDecision: "deny"` (same page and the output schemas).
- File edits reach `PreToolUse` with `tool_name` `apply_patch`; a matcher `Edit` or `Write` also matches it (https://github.com/openai/codex/blob/main/codex-rs/hooks/src/events/pre_tool_use.rs, the hooks page).
- Each handler has `additionalContextLimit`, a token threshold with default 2500; `0` passes the full context to the model (https://developers.openai.com/codex/config-reference).
- `approval_policy` takes `on-request`, `never` or a granular table, `never` being the value for non-interactive runs; `sandbox_mode` takes `read-only`, `workspace-write`, `danger-full-access`; `[sandbox_workspace_write]` holds `writable_roots` and `network_access` (same page).
- `workspace-write` keeps the network off unless the configuration turns it on, `never` works with every sandbox mode, and the bypass flag is "Elevated Risk … not recommended" (https://developers.openai.com/codex/agent-approvals-security).
- A rules file `<layer>/rules/<name>.rules` holds `prefix_rule(pattern=[…], decision="allow"|"prompt"|"forbidden")`, and `allow` runs the matching command outside the sandbox without prompting; the most restrictive matching rule wins (https://developers.openai.com/codex/rules).
- `codex exec -p <name>` layers `$CODEX_HOME/<name>.config.toml` on top of the user config; `codex exec resume [SESSION_ID] [PROMPT]` has no `--cd` and no `--sandbox` of its own, so the `codex` [adapter](../../../docs/glossary.md#adapter) passes `-C <dir>` to `exec` before `resume` (`codex exec --help`, `codex exec resume --help`).
- The rollout file `~/.codex/sessions/YYYY/MM/DD/rollout-<time>-<uuid>.jsonl` opens with a `session_meta` record carrying `id`, `session_id` and `cwd` (read on this machine).

## Decisions

### D1. The probe is a script and a checker, run by the maintainer

`tests/probe/codex-hooks.sh` makes a throwaway git repository under `mktemp -d`, registers a recording hook for `UserPromptSubmit`, `PreToolUse`, `PostToolUse` and `Stop` through `-c hooks.<Event>=…` session flags — never in `~/.codex` — and runs `codex exec --dangerously-bypass-hook-trust -s workspace-write` with a short scripted prompt, then `codex exec resume` of the same session.
The recording hook writes each input to `<probe dir>/<event>-<n>.json` and answers the first `Stop` with `{"decision": "block", "reason": "<marker>"}` and the first `PostToolUse` with an `additionalContext` marker the prompt asks the model to repeat.
`tests/test_codex_probe.py` reads the records and checks P1–P5, P7 and P11; it is skipped unless `AIMOST_CODEX_PROBE=1`, so the suite never spends a model turn.
P6, P8, P9, P10, P12, P14 and P15 need the interactive CLI, a rules file or the owner's own trust, and are a written checklist in the same script's header.
The bypass flag is used by the probe alone, in its throwaway directory; nothing the [bridge](../../../docs/glossary.md#bridge) ships passes it.
Alternative rejected: reading only the documentation — the maintainer's plan names "without this everything else is on faith", and P2, P6 and P8 are not documented.

### D2. The hooks go into `$CODEX_HOME/hooks.json`, appended, never touching the owner's entries

`aimost setup --codex` reads `$CODEX_HOME/hooks.json` (absent is an empty file), and for each event appends the bridge's matcher groups after the owner's own: `UserPromptSubmit` and `Stop` → `inbox`; `PostToolUse` (matcher `*`) → `inbox`; `PreToolUse` → `confirm-guard` and `quote-guard` (matcher `^Bash$`) and `peer-guard` (matcher `^(Bash|apply_patch)$`).
A handler is the bridge's when its `command` starts with the shim's absolute path (D3); every other key, group and handler is the owner's and is written back unchanged and in place.
Appending is what keeps the owner's trust: the trust key is positional, so a group inserted before theirs would shift their indices and Codex would skip their hooks until trusted again.
A run that finds the bridge's handlers already present and equal writes nothing and says so; one that finds them stale (a changed matcher or hook list) rewrites only the bridge's groups, in their positions.
Every write is preceded by a copy `hooks.json.aimost-<UTC time>.bak` and done by atomic replace; a file that is not valid JSON, or whose `hooks` is not an object, is refused, naming the parse error, and never rewritten.
When the user layer's `config.toml` declares an inline `[hooks]` table (a line-level scan for `[hooks` and `[[hooks.`), the write is refused — Codex warns on a layer with both forms — and the exact `[[hooks.<Event>]]` TOML is printed for the owner to add there.
`aimost setup --codex --remove` drops only the bridge's handlers, and a group left empty by that, with the same backup; it names the owner's groups that sat after the bridge's, because their indices shift and Codex asks to trust them again.
`aimost setup --check` reports the block whenever `codex` is on `PATH` or `$CODEX_HOME` exists: present and current, stale, partly present, or missing, each with the command that fixes it, and always the line that `/hooks` in Codex trusts the block; it also names `features.hooks` off, read from `codex features list`.
Alternatives rejected: inline `[hooks]` in `config.toml` — the bridge has no TOML writer that keeps an owner's comments and layout, and the file holds their trust table; a separate profile layer for the hooks — whether a profile layer's hooks are discovered and trusted like the user layer's is not documented, and the README's existing block already lives in the user layer; writing under `--fix` — `--fix` writes no harness settings by its own requirement, so this stays an explicit command.

### D3. A stable shim keeps the hook commands, and their trust, across updates

The hooks call `<config>/codex/aimost-hook <name>`, a two-line shell script whose content never changes: it reads the code root from `<config>/codex/code-root` and execs that root's `bin/aimost-hook`.
`aimost setup --codex` writes both; `aimost setup --fix` and the `units` hook after a plugin update rewrite `code-root` the way they move the service units, and never the shim.
A command that pointed into the plugin cache would change with every release, and a changed hook is skipped until trusted again (P12 checks that a rewritten `code-root` keeps the trust).
The shim keeps `bin/aimost-hook`'s silence: where the bridge is not set up it exits at once, printing nothing.

### D4. The turn source is a label the bridge's own `UserPromptSubmit` writes

On a Codex `UserPromptSubmit` the inbox hook classifies the `prompt` before it hands any event, and writes `<marks>/<role>.turn` = `{"turn_id", "source"}` by atomic replace:

- `wake` — the prompt starts with the dispatcher's wake prefix for this role (`aimost dispatch → <role>:`), as the adapter's resume and a `cmd` wake send it;
- `continuation` — the prompt equals the reason the inbox hook itself returned on this session's last blocking `Stop` (its hash recorded in `<marks>/<role>.stop-reason` when the hook blocks); the turn keeps the source it had;
- `owner` — any other prompt: typed into the terminal or given to a launch by the owner, since a post in the chat reaches a session only through the bridge's hooks and never as a prompt.

The events handed afterwards raise the label of a non-owner turn as the marks do today: `chat` when the owner's chat message is among them, `peer` when a peer's post is; a label never goes down within a turn.
An `owner` turn clears the `.peer` and `.chat` marks set before it, and in it the hook hands only the events before the first peer post with the one line about the rest — the rule a Claude Code turn the owner started already follows — so a peer's text never enters a turn labelled `owner`.
The peer guard refuses by the label when the input's `turn_id` equals the label's: `peer` is read-only, `owner` and `wake` pass; the confirmation guard treats `chat` as a chat-started turn.
With no label for the current `turn_id` — the hook block not trusted, an older bridge, a failed write — both guards decide on the marks exactly as today, which fails closed.
A Codex `turn_id` is per turn, so an interrupted turn that never reached `Stop` leaves a label of an older turn that no guard reads.
Alternative rejected: reading the rollout file like a Claude transcript — its records are another format the bridge would track release by release, and the hook input already carries the prompt.
P5 and P6 decide two edges: whether a Stop continuation fires `UserPromptSubmit` at all, and whether a message the owner types into a running turn does.

### D5. `apply_patch` in the peer guard

In a turn whose source is `peer`, the peer guard reads the target paths from the patch text in `tool_input` (the `*** Add File:`, `*** Update File:`, `*** Delete File:` and `*** Move to:` headers of the patch format) and refuses unless every path is inside the scratch directories, resolved against `cwd`.
A patch the guard cannot parse is refused — no path known, no write allowed.
P4 records the exact `tool_input` shape; the parser is written against the recorded sample.

### D6. Urgent events mid-turn for Codex

The inbox hook answers a Codex `PostToolUse` like a Claude Code one — urgent events only, as `hookSpecificOutput.additionalContext` — instead of passing.
The bridge's handlers carry `additionalContextLimit = 0` so a batch is never cut at the default 2500 tokens; the per-event cap `AIMOST_EVENT_MAX` still bounds each event.
P3 confirms the context reaches the model, P7 what Codex does above the limit.

### D7. The sandboxed default lives in a profile the bridge owns

`aimost setup --codex` writes `$CODEX_HOME/aimost.config.toml` — `approval_policy = "never"`, `sandbox_mode = "workspace-write"` — as a whole file the bridge owns, rewritten when its content differs from the template after a backup of the old one.
A role starts with `AIMOST_ROLE=<role> codex -p aimost`, and its wake entry carries `-p aimost` in `args` next to `-C <dir>`; the hint is the adapter's own, so the `codex` adapter's `hint` names both, and it reaches the owner wherever the adapter is asked for it — a closed role listed with `--adapter codex`, and an unlisted role or an entry naming no adapter on an installation with `AIMOST_DEFAULT_ADAPTER=codex`.
`never` is the docs' value for runs nobody watches — a resumed role has no terminal to answer a prompt — and the sandbox, with the bridge's guards in front of every command, is what limits it.
The bridge never writes `danger-full-access`, `--dangerously-bypass-approvals-and-sandbox` or `--dangerously-bypass-hook-trust` into any file or launch; `aimost setup --check` reads the role's wake entry and names one whose `args` carry either bypass flag or `-s danger-full-access`.
The rule lives in the role's working directory, never in the user's `$CODEX_HOME/rules` and never in the profile (D10): `<role dir>/.codex/rules/aimost.rules` holds one `prefix_rule(pattern=["aimost", ["post", "inbox", "thread", "file", "confirm"]], decision="allow")`, so the session's own answers reach the chat and its inbox cursor moves, while every other command stays in the sandbox without network, and no other Codex session of the owner is touched.
The guards still run on these commands in `PreToolUse`: the rule lifts the sandbox, not the peer or the confirmation guard.
The profile stays for approval and sandbox settings only.
Alternatives rejected: keys written into the owner's `config.toml` — the same TOML-writer problem as D2, and it would change every Codex session of the owner, not only the roles; `network_access = true` — it opens the network to every command of the turn; passing `-c` on each launch — it covers the bridge's resumes and not the owner's own start.
P8 decides whether `allow` gives the network and the bridge's state directory and whether a shell chain rides on it; P10 whether `-p` and `-C` before `resume` apply to the resumed session.

### D8. The adapter capabilities stay as main has them

`session-contract` names six capabilities of an adapter, every one optional: `live`, `sessions`, `nudge`, `wake`, `find`, `hint`.
The bundled `codex` adapter has `find`, `hint` and `wake` today (`adapters/codex.py`), and the map written by `note_session` from the first hook event; this change keeps all of them and adds none of `live`, `sessions`, `nudge`.
A Codex role is fire-and-forget: closed, it is brought back by `wake` (`codex exec resume`), and open, it reads its inbox at the next `UserPromptSubmit`, on `PostToolUse` (D6) and at `Stop` through its hooks.
The change touches `hint` (D7), and `find` and `wake` for the session name (D9).
The session id, the map and the "nobody to wake" path are main's and unchanged; P1 only verifies that the hook input carries `session_id`, which the map relies on.

### D9. The role of a Codex session is its session name

Probed 05.12, Codex 0.142.2, against a local model:

- Codex has `/rename <name>` in its TUI, and it works before the first message; it records `{"id":"<session uuid>","thread_name":"<name>","updated_at":"<iso>"}` as a line in `$CODEX_HOME/session_index.jsonl`; the rollout file does not carry the name.
- `codex resume <name>` and `codex exec resume <name> "<prompt>"` resume that session by name — the same id, the history kept.
- There is no launch flag for a name; `codex "/rename x"` does not rename — the text goes to the model as a prompt.
- Typing `/rename x` into the session's terminal pane (tmux `send-keys`, zellij `write-chars`) renames it.
- Not checked: whether a hook input carries the name.

The decision (maintainer, 05.12):

1. The role of a Codex session is its session name, as for Claude Code (the identity rule of `session-contract`); the name is optional and may be given at any time; once a session has a name it wins over `AIMOST_ROLE`, and until then `AIMOST_ROLE` and the adapter's map of role to session id work as today.
   The hook knows its `session_id`, so it looks up the last index line of that id; the lookup is cached by the file's size and modification time, so a hook does not read the whole index on every tool call.
2. Two optional ways a launching tool gives the name.
   a.
   A tool that starts the session in a pane types `/rename <role>` into it after the start — the session plugin's tab; this is a hand-off (tasks, group 7), the bridge does not depend on it.
   b.
   For a session without a pane, the bridge's first Codex hook event of a session that has `AIMOST_ROLE` and no name in the index appends the line in the observed format: append only, never rewriting another line, under a lock, at `$CODEX_HOME`.
   The probe gains a check that fails when the line's format changes; where the bridge meets a format it does not know, it falls back on its map and logs once.
3. The `codex` adapter resumes always by session id; the name only serves to find the id.
   `find` looks the name up in the index and answers the id of the newest line naming the role (by `updated_at`, then file order), and answers from the map when the role has no name there; `wake` runs `codex exec resume <id>`, never `resume <name>`.
   Reasons: an id is unique, while names collide (two sessions both renamed `ops`; opencode titles are not unique at all), and only Codex can resume by name, with unknown behaviour on duplicates — so one rule holds for every harness: `find(name)` returns an id and `wake` resumes that id.

Consequence to keep in view: the adapter requirement says a resume resolves through the bridge's map alone and a session that never spoke to the bridge is no session of that name; a name given by the owner is the one exception for `find`, stated by its own requirement; the resume itself stays by id.
`session-contract` rewrites the adapter requirement, so this change adds a requirement and does not modify that one.

### D10. The exec-policy rule lives in the role's working directory

Probed 05–06.12, Codex 0.142.2, against a local model:

- Rules are not read from a profile: `-p aimost` read `aimost.config.toml`, but rules placed next to it (`$CODEX_HOME/aimost.rules`, `$CODEX_HOME/aimost-rules/*.rules`, `$CODEX_HOME/aimost/rules/*.rules`) did not apply; the documentation says Codex scans `rules/` under every active config layer, and no config key moves the rules directory.
- `$CODEX_HOME/rules/*.rules` applies to every session of that `CODEX_HOME`, with or without `-p`.
- `<workdir>/.codex/rules/*.rules` applied in that directory once the directory was trusted, and not in another directory (documentation: project-local rules load only when the project `.codex/` layer is trusted).
- Not probed: whether `codex exec` honours the project rules when the trust is set by `[projects."<dir>"] trust_level = "trusted"` in `config.toml` instead of the interactive prompt (P14); whether the pattern with a nested alternative list matches — the verified form was a literal list (P15).

The decision (maintainer, 06.12, Q2):

1. `aimost setup --codex` writes `<role dir>/.codex/rules/aimost.rules` for every codex wake entry that pins a directory with `-C <dir>`, and `aimost wake add` of a codex role with `-C <dir>` writes the same file for that role; the file is the bridge's own, written after a backup of a differing one and by atomic replace.
2. The same step makes the directory trusted: it appends `[projects."<dir>"]` with `trust_level = "trusted"` to `$CODEX_HOME/config.toml` after a backup `config.toml.aimost-<UTC time>.bak`, only when the file has no table for that directory (an owner's own entry, trusted or not, is never touched) and only as an appended table — the bridge has no TOML writer that keeps the owner's layout (D2).
   The directories whose trust the bridge added are listed in `<config>/codex/trusted-dirs`; `--remove` deletes the rule files of the wake entries and removes exactly those tables from `config.toml`, with a backup.
3. Both steps are idempotent: a second run finds the rule equal and the table present and writes nothing.
4. `aimost setup --check` names every codex role whose pinned directory lacks the rule or the trust, each with the command that fixes it; a codex role without a pinned directory is named as having no place for the rule.
5. The user's `$CODEX_HOME/rules` is never written.
Alternatives rejected: `$CODEX_HOME/rules` — it lifts the sandbox for every Codex session of the owner, roles or not; a rule beside the profile — Codex does not read it.
If P14 shows that the config-set trust is not honoured by `codex exec`, the fallback is to name the directory in `--check` as needing the owner's one interactive trust, and to say so in the setup output.

## Probe questions (answered by group 0)

| # | Question | Answer |
| --- | --- | --- |
| P1 | Does every `UserPromptSubmit`, `PreToolUse`, `PostToolUse` and `Stop` input of `exec` and of `exec resume` carry `session_id`, equal to the rollout's `session_meta.id`? | pending |
| P2 | Does a `Stop` answer `{"decision": "block", "reason": …}` start a continuation whose next `Stop` has `stop_hook_active: true`, and under which `turn_id`? | pending |
| P3 | Does a `PostToolUse` `additionalContext` reach the model in the same turn? | pending |
| P4 | What `tool_name` and `tool_input` does a file edit carry in `PreToolUse` — the patch text under which key? | pending |
| P5 | Does the Stop continuation fire `UserPromptSubmit`, and is its `prompt` the reason verbatim? | pending |
| P6 | Does a message the owner types into a running TUI turn fire `UserPromptSubmit`, and under which `turn_id`? | pending |
| P7 | What reaches the model when a handler's context exceeds `additionalContextLimit`? | pending |
| P8 | Does a command allowed by the `aimost` prefix rule get the network and write the bridge's state directory, and does `aimost post … && <other>` run `<other>` outside the sandbox? | probed 05.12 (Codex 0.142.2, `workspace-write`, a rule allowing `touch <dir>/allowed` outside the workspace): the allowed command alone ran outside the sandbox; the same command chained with `&& touch <dir>/chained` ran whole inside the sandbox (the first `touch` failed read-only, the second never ran) — a chain does not ride on the rule. The network of an allowed command was not probed. |
| P9 | Do trusted hooks run in `codex exec resume`, and are untrusted ones skipped silently or with a line on stderr? | pending |
| P10 | Do `-p aimost` and `-C <dir>` given to `exec` before `resume` apply to the resumed session? | pending |
| P11 | Does the hook process inherit `AIMOST_ROLE` from the Codex process, and does it run outside the sandbox (writes under the state directory)? | pending |
| P12 | Does a hook keep its trust when the file its command runs changes but the command string does not (`trusted_content_hash`)? | pending |
| P14 | Does `codex exec` load `<workdir>/.codex/rules/*.rules` when the directory is trusted only by `[projects."<dir>"] trust_level = "trusted"` in `config.toml`, with no interactive prompt, and does an allowed `aimost` command then run outside the sandbox? | pending |
| P15 | Does `prefix_rule(pattern=["aimost", ["post", "inbox", "thread", "file", "confirm"]], …)` with the nested alternative list match `aimost post …` and each of the other four, and not `aimost wake add`? | pending |
| P13 | Does a hook input carry the session's name? | not checked 05.12 (the name is read from the index by id, so the answer only simplifies D9) |

## Risks

- The owner's own hooks after the bridge's lose their trust once when the bridge's block is removed; the removal names them.
- An owner who starts a role without `-p aimost` runs it under their own Codex config; `--check` sees only the wake entry, not a session started by hand.
- The prefix rule runs `aimost` outside the sandbox only in a role's pinned directory, and the trust entry makes that directory's project layer load; a session the owner starts there by hand gets the rule too, and the guards still decide on each call.
- A Codex release that changes the hook input, the trust key or the patch format breaks the guards quietly; the probe is the re-runnable check, and the turn label fails closed to the marks.
- A prompt starting with the wake prefix typed by the owner labels the owner's turn `wake`, which is stricter than `owner`, never looser.

## Open questions for the maintainer

- Q1. Is the profile `aimost.config.toml` with `-p aimost` the right home for the sandboxed default, rather than a line the owner adds to their own `config.toml`?
- Q2. Answered 06.12 (D10): the rule lives in the role's working directory, with the trust entry for it in `config.toml`; never in `$CODEX_HOME/rules`.
- Q3. Should a newer Codex session of a role replace the adapter map's entry (main keeps the first one), and through which command?
- Q4. May the bridge's handlers carry `additionalContextLimit = 0`, or should a batch be cut to the default?
- Q5. Should `--remove` refuse while the owner's groups follow the bridge's, instead of naming the re-trust they will need?
- Q6. Should `--check` read `hooks.state` to tell trusted from untrusted, which needs a TOML read the bridge has only on Python 3.11 and later?
