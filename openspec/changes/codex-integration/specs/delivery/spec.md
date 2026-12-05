## MODIFIED Requirements

### Requirement: Codex uses the same inboxes
For Codex (hook input with `turn_id`) the role name SHALL come from `AIMOST_ROLE`, and the inbox SHALL be handed over at the start of the turn (UserPromptSubmit), in the middle of it after a tool call (PostToolUse, urgent events only, as `hookSpecificOutput.additionalContext`) and at its end (Stop).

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
