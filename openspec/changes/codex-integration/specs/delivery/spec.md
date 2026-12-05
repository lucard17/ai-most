## MODIFIED Requirements

### Requirement: Codex uses the same inboxes
For Codex (hook input with `turn_id`) the role name SHALL be the session's own name once it has one, and `AIMOST_ROLE` until then, and the inbox SHALL be handed over at the start of the turn (UserPromptSubmit), in the middle of it after a tool call (PostToolUse, urgent events only, as `hookSpecificOutput.additionalContext`) and at its end (Stop).

An agent outside Claude Code SHALL be woken through the wake registry: by a [harness adapter](../../../../../docs/glossary.md#adapter) that names its harness — the bundled `codex` one — or by its own `cmd` entry (which gets the role, the number of events and a prompt) where the bridge ships no adapter for the harness.
Where the hook format differs events MUST NOT be swallowed silently: a Codex `PostToolUse` that carries no urgent event passes and leaves its events for `Stop`.

#### Scenario: a Codex turn starts
- **WHEN** a role runs on Codex and starts a turn
- **THEN** unread inbox events are part of the turn's context
Test: `tests/test_hooks.py` (InboxHook: codex, ConfirmGuard: codex), `tests/test_dispatch.py` (OwnCommand)

## ADDED Requirements

### Requirement: Setup writes the Codex hooks next to the owner's own
`aimost setup --codex` SHALL write the [bridge](../../../../../docs/glossary.md#bridge)'s hooks into Codex's user hooks file `$CODEX_HOME/hooks.json`: `inbox` for `UserPromptSubmit`, `Stop` and `PostToolUse`, `confirm-guard` and `quote-guard` for `PreToolUse` of `Bash`, and `peer-guard` for `PreToolUse` of `Bash` and `apply_patch`, each calling the bridge's shim `<config>/codex/aimost-hook`, whose command does not change when the bridge is updated.
The bridge's groups SHALL be appended after the [owner](../../../../../docs/glossary.md#owner)'s own for each event; every key, group and handler that is not the bridge's MUST keep its content and its position, because Codex keys a hook's trust by its position.
A run that finds the bridge's handlers present and current SHALL write nothing and say so; one that finds them stale SHALL rewrite only the bridge's groups.
Every write SHALL be preceded by a copy `hooks.json.aimost-<UTC time>.bak` and done by atomic replace; a file that is not valid JSON MUST NOT be rewritten, and while the user's `config.toml` declares inline `[hooks]` the write SHALL be refused with the same block printed as TOML for the owner to add.
`aimost setup --codex --remove` SHALL remove only the bridge's handlers and the groups that leaves empty, with the same backup, naming the owner's groups whose position shifted.
The bridge MUST NOT write hook trust and MUST NOT configure `--dangerously-bypass-hook-trust`; the result and `aimost setup --check` SHALL name `/hooks` in Codex as the step that trusts the block.
Where `codex` is on `PATH` or `$CODEX_HOME` exists, `aimost setup --check` SHALL report the block as current, stale, partly present or missing, and `features.hooks` turned off, each with the command that fixes it. Test: `tests/test_codex_setup.py` (HooksFile), `tests/test_setup.py` (CodexCheck) — NEW

#### Scenario: the owner already has a hook
- **WHEN** `hooks.json` holds the owner's `PreToolUse` group with matcher `^Bash$` and their own command, and the owner runs `aimost setup --codex`
- **THEN** the owner's group is byte-identical and still first under `PreToolUse`, the bridge's groups follow it, a `.bak` copy of the old file exists, and the output names `/hooks` in Codex
Test: `tests/test_codex_setup.py` (HooksFile.test_owner_entries_kept) — NEW

#### Scenario: run twice
- **WHEN** `aimost setup --codex` runs a second time on the file it wrote
- **THEN** nothing is written, no new backup appears, and the output says the block is current
Test: `tests/test_codex_setup.py` (HooksFile.test_twice_is_a_no_op) — NEW

#### Scenario: a file the bridge cannot read
- **WHEN** `hooks.json` is not valid JSON, or the user's `config.toml` has a `[[hooks.Stop]]` table
- **THEN** the write is refused naming the parse error, or the inline table with the block printed as TOML; the file is unchanged
Test: `tests/test_codex_setup.py` (HooksFile.test_invalid_json_refused, HooksFile.test_inline_hooks_refused) — NEW

#### Scenario: remove
- **WHEN** the owner runs `aimost setup --codex --remove` and one of their `Stop` groups follows the bridge's
- **THEN** only the bridge's handlers are gone, the owner's groups are unchanged in content, and the output names the `Stop` group whose position shifted and says `/hooks` asks to trust it again
Test: `tests/test_codex_setup.py` (HooksFile.test_remove_keeps_owner_entries) — NEW

#### Scenario: an update does not ask for trust again
- **WHEN** the plugin is updated and `aimost setup --fix` runs
- **THEN** `<config>/codex/code-root` names the new code and the hook commands in `hooks.json` and the shim's content are unchanged
Test: `tests/test_codex_setup.py` (HooksFile.test_update_keeps_commands) — NEW

#### Scenario: Codex installed, block missing
- **WHEN** `codex` is on `PATH`, `hooks.json` has no bridge handler, and the owner runs `aimost setup --check`
- **THEN** a failure line names `aimost setup --codex`; on a machine without Codex no Codex line is printed
Test: `tests/test_setup.py` (CodexCheck.test_missing_block, CodexCheck.test_no_codex) — NEW

### Requirement: A Codex session gets urgent events mid-turn
On a Codex `PostToolUse` the inbox hook SHALL hand urgent events as `hookSpecificOutput.additionalContext`, as it does for Claude Code, and leave the other events for `Stop` or the next turn; it MUST NOT print plain text there, which Codex ignores.
The bridge's `PostToolUse` handler SHALL carry `additionalContextLimit = 0`, so a batch is not cut by Codex's default threshold; the per-event cap still applies.
The rules for a session in `cli` mode and for a turn the owner started apply unchanged. Test: `tests/test_hooks.py` (InboxHook.test_codex_post_tool_use), `tests/test_codex_setup.py` (HooksFile.test_context_limit) — NEW

#### Scenario: an urgent event during a Codex turn
- **WHEN** a Codex role is in a turn and an urgent event arrives, and the next tool call ends
- **THEN** the hook answers `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": …}}` with the event, and the cursor moves past it
Test: `tests/test_hooks.py` (InboxHook.test_codex_post_tool_use) — NEW

#### Scenario: nothing urgent
- **WHEN** only a non-urgent event waits during a Codex turn
- **THEN** `PostToolUse` passes, and the event is handed at `Stop`
Test: `tests/test_hooks.py` (InboxHook.test_codex_post_tool_use_not_urgent) — NEW

### Requirement: A Codex session's role is its session name, given at any time
The role of a Codex session SHALL be its session name, as for Claude Code: the name Codex records for the session id in `$CODEX_HOME/session_index.jsonl` (the last line of that id, `thread_name`), when it matches the inbox name pattern.
The name is optional and may be given at any time; once a session has a name it MUST win over `AIMOST_ROLE`, and until then `AIMOST_ROLE` together with the `codex` adapter's map of role to session id SHALL work as before.
A tool that starts the session in a terminal pane (tmux or zellij) MAY give the name by typing `/rename <role>` into the pane after the start; the bridge MUST NOT depend on it.
For a session without a pane, the bridge's first Codex hook event of a session that has `AIMOST_ROLE` and no name in the index SHALL append the line `{"id": "<session id>", "thread_name": "<role>", "updated_at": "<ISO time>"}` to the index: append only, never rewriting another line, under a lock, at the index of `$CODEX_HOME`.
When the index cannot be read in the observed format — a line that is not a JSON object with those three keys where a name is looked up, or a changed file name — the bridge SHALL fall back on its map, write nothing into the index, and log the failure once.
The bridge's probe SHALL include a check that fails when the observed format of the index line changes.

#### Scenario: a session named after it started
- **WHEN** a Codex session started with `AIMOST_ROLE=builder` is renamed `ops` with `/rename ops`, and a hook event follows
- **THEN** the hook's role is `ops`, not `builder`, and the inbox read is the inbox of `ops`
Test: `tests/test_hooks.py` (CodexRoleName.test_name_wins_over_env) — NEW

#### Scenario: no name yet
- **WHEN** a Codex session has `AIMOST_ROLE=builder` and no line in the index
- **THEN** the hook's role is `builder` and the map entry for `builder` is written as before
Test: `tests/test_hooks.py` (CodexRoleName.test_env_until_named) — NEW

#### Scenario: a background session gets its name from the bridge
- **WHEN** the first hook event of a Codex session with `AIMOST_ROLE=builder` arrives and the index has no line for its id
- **THEN** one line `{"id": …, "thread_name": "builder", "updated_at": …}` is appended, every earlier line is byte-identical, and a second event appends nothing
Test: `tests/test_codex_name.py` (IndexWrite.test_append_once, IndexWrite.test_other_lines_untouched) — NEW

#### Scenario: two sessions start at once
- **WHEN** two sessions' first events append to the same index at the same time
- **THEN** both lines are present and each is a whole line
Test: `tests/test_codex_name.py` (IndexWrite.test_concurrent_appends) — NEW

#### Scenario: `CODEX_HOME` is set
- **WHEN** `CODEX_HOME` names another directory
- **THEN** the lookup and the append use that directory's index
Test: `tests/test_codex_name.py` (IndexWrite.test_codex_home) — NEW

#### Scenario: the index changed its format
- **WHEN** the index holds a last line for the session id that has no `thread_name`, or the file is not made of JSON objects
- **THEN** the role is taken from `AIMOST_ROLE` and the map, nothing is written into the index, and the log has one line about it however many events follow
Test: `tests/test_codex_name.py` (IndexFormat.test_falls_back_and_logs_once) — NEW

#### Scenario: the probe notices a new format
- **WHEN** a session is renamed in a real Codex and the line it records no longer has `id`, `thread_name` and `updated_at`
- **THEN** the probe check fails naming the line
Test: `tests/test_codex_probe.py` (IndexLine) — NEW

### Requirement: The Codex adapter finds a session by its name and resumes it by id
The `codex` adapter's `find` SHALL look the name up in `$CODEX_HOME/session_index.jsonl`: the newest line naming the role (by `updated_at`, then file order) gives the session id, and the adapter's map gives it only when the role has no name there; its `wake` SHALL always run `codex exec resume <id>` and never `codex exec resume <name>`.
This holds where the adapter requirement says a resume resolves through the map alone: a name the owner or a launching tool gave the session is the role's own session, and a role with neither a name nor a map entry stays the "nobody to wake" case.

#### Scenario: a named session is found by name and resumed by its id
- **WHEN** a closed `codex` role `ops` has a name `ops` in the index and a map entry with another id
- **THEN** the wake command is `codex exec resume <the id from the index> …`, with the entry's `args` as before
Test: `tests/test_adapters.py` (CodexAdapter.test_wake_by_name) — NEW

#### Scenario: a session without a name is woken by id
- **WHEN** a closed `codex` role has a map entry and no session named after it
- **THEN** the wake command carries the mapped session id, as today
Test: `tests/test_adapters.py` (CodexAdapter.test_wake_by_id) — NEW

#### Scenario: find prefers the name
- **WHEN** the index names session A `ops`, and the map entry of `ops` holds session B
- **THEN** `find` answers A
Test: `tests/test_adapters.py` (CodexAdapter.test_find_prefers_name) — NEW

#### Scenario: two sessions named alike
- **WHEN** two index lines name `ops`, an older session that was renamed away and a newer one
- **THEN** `find` answers the newer id
Test: `tests/test_adapters.py` (CodexAdapter.test_find_newest_of_two_names) — NEW

#### Scenario: a session renamed away
- **WHEN** a session named `ops` is renamed `ops-old` and nothing else is named `ops`, and the map entry of `ops` holds another session
- **THEN** `find` answers the map's session, and the renamed one is not woken for `ops`
Test: `tests/test_adapters.py` (CodexAdapter.test_find_renamed_away) — NEW
