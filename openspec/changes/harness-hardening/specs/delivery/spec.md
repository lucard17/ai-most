## MODIFIED Requirements

### Requirement: An adapter names the harness facts the guards rest on
A bundled *[adapter](../../../../../docs/glossary.md#adapter)* MAY name the four facts of its harness that the authority guards rest on (the first fact, which tools write and which only read, is two constants).
The hooks read them from the bundled module of the harness whose hook asks — as they read `LIFECYCLE` — without calling a discovered *adapter* and never from a shadowing one, because a hook runs on every tool call.
Importing a bundled *adapter* module in a hook MUST take at most 50 ms:
- `WRITE_TOOLS`, a mapping of the harness's tool names that write files or run commands to how their paths are read — the marker `"shell"` for a tool whose input carries a shell command, or a function of the tool's input and the working directory that answers the list of paths the call writes, or `None` when it cannot read them;
- `READ_TOOLS`, the names of the tools known not to write; no name is in both;
- `role_of(hook_input)`, which answers the role name the session carries, or `None` — for `claude` the variable `AIMOST_ROLE`, else the session transcript's title;
- `turn_origin(hook_input, since)`, which answers who started the current turn from what the harness's own record shows — `owner`, `owner_chat`, `peer` or `unknown` — and never raises;
- `refuse(reason)`, which answers the hook output that makes the harness refuse a tool call, as a stdout text, a stderr text and an exit code.

The bundled `claude` *adapter* SHALL name them with the behaviour the guards had before the interface existed: the writing tools `Bash`, `Edit`, `Write` and `NotebookEdit`; the origin read from Claude Code's transcript, never `owner_chat`; the `permissionDecision: deny` JSON; and the role from `AIMOST_ROLE` or the title.
Its `READ_TOOLS` SHALL be the tools Claude Code documents as never writing: `Read`, `Grep`, `Glob`, `LS`, `NotebookRead`, `WebSearch`, `WebFetch`, `TodoWrite`, `BashOutput`, `ExitPlanMode`, `AskUserQuestion`, `ToolSearch`, `ListAgents`.
Not `Task`, `Agent`, `Skill`, `KillShell`, `SendMessage`, `Monitor`, the scheduling tools or an MCP tool.

The bundled `codex` *adapter* SHALL name its exit code 2 refusal, its role from `AIMOST_ROLE`, the writing tools `Bash` and `apply_patch` (the paths of a patch read from its headers), a `READ_TOOLS` of only the tools known not to write, and the origin read from the label the *bridge*'s prompt hook writes for the turn, `unknown` where there is none.
The bundled `mcode` *adapter* SHALL name its facts too: the lower-case writing tools `bash`, `write`, `edit` and `run_code` with its paths unreadable, the reading tools `read`, `glob` and `grep`, and the role read from the session's directory.
The origin SHALL be read from the turn's label, and the refusal SHALL be the exit code 2 form.

Any of the four is optional and a missing one is a shape of the harness, never a failure; what each missing one leaves unguarded is said by `aimost setup --check`.
A function that raises or does not answer within 1 s MUST be treated as a missing one for that call, and the guard decides on what remains (the marks, the refusal of the Claude Code form).

The policy these facts feed — the weight of words, the *[peer mark](../../../../../docs/glossary.md#peer-mark)*, the read-only list, the scratch directories and the confirmation button — is one for every harness and is not in an *adapter*.

#### Scenario: the facts are read from the bundled module
- **WHEN** an *adapter* file in the *adapters* directory shadows `codex` and defines its own `WRITE_TOOLS`, `turn_origin` and `refuse`
- **THEN** the hooks answer with the bundled *adapter*'s facts and the shadowing file is not imported by a hook
Test: `tests/test_hooks.py` (GuardSeam.test_a_shadowing_adapter_is_not_asked)

#### Scenario: a function of the facts raises
- **WHEN** the bundled *adapter*'s `turn_origin` raises for a hook input
- **THEN** the guard decides on the marks and the hook does not fail
Test: `tests/test_hooks.py` (GuardSeam.test_a_raising_origin_is_unknown)

#### Scenario: the bundled facts are documented
- **WHEN** a bundled *adapter* defines `WRITE_TOOLS`, `READ_TOOLS`, `role_of`, `turn_origin` or `refuse`
- **THEN** `docs/adapters.md` names it in the section "The bundled *adapters*, exactly", and the interface table lists the four
Test: `tests/test_adapters.py` (BundledDocs.test_the_constants_outside_the_interface_are_named_in_the_section, GuardFacts.test_the_interface_table_lists_the_guard_facts)

#### Scenario: the import stays cheap
- **WHEN** a bundled *adapter* module is imported in a fresh interpreter, as a hook does
- **THEN** the import takes at most 50 ms
Test: `tests/test_adapters.py` (GuardFacts.test_a_bundled_import_stays_under_the_ceiling)

#### Scenario: a tool is in only one list
- **WHEN** a bundled *adapter* names both `WRITE_TOOLS` and `READ_TOOLS`
- **THEN** no tool name is in both
Test: `tests/test_adapters.py` (GuardFacts.test_no_tool_is_both_read_and_write)

#### Scenario: the role is found through the adapter
- **WHEN** a session of the bundled `claude` *adapter* has `AIMOST_ROLE` unset and a custom title `dev` in its transcript, and again with `AIMOST_ROLE=ops` set
- **THEN** the role is `dev`, and `ops` the second time; for an *adapter* that names no `role_of` no role is found and no guard applies
Test: `tests/test_hooks.py` (GuardSeam.test_the_role_is_found_through_the_adapter)

#### Scenario: the codex adapter names its facts
- **WHEN** the bundled `codex` *adapter* is asked for its facts
- **THEN** `WRITE_TOOLS` lists `Bash` and `apply_patch`, `turn_origin` answers from the turn's label, and the import stays under the ceiling
Test: `tests/test_adapters.py` (CodexFacts) — NEW

#### Scenario: the hook command names its harness
- **WHEN** a guard runs as `aimost-hook peer-guard --harness codex`, and again without the flag with `turn_id` in the input, and with `--harness unknown-name`
- **THEN** the first and the second use the bundled `codex` *adapter*'s facts, the third has no facts and passes the call
Test: `tests/test_hooks.py` (GuardSeam.test_the_harness_flag_names_the_adapter)

#### Scenario: Claude Code behaves as before
- **WHEN** the existing peer-guard, confirm-guard and turn-origin tests run against the bundled `claude` *adapter*'s facts
- **THEN** they pass unchanged
Test: `tests/test_hooks.py` (PeerGuard, ConfirmGuard), `tests/test_turn_origin.py`

#### Scenario: the mcode adapter names its facts
- **WHEN** the bundled `mcode` *adapter* is asked for its facts
- **THEN** `WRITE_TOOLS` lists `bash`, `write`, `edit` and `run_code`, `READ_TOOLS` lists `read`, `glob` and `grep`, `role_of` answers from the session's directory, `turn_origin` answers from the turn's label, and `refuse` answers stderr with exit code 2; its import stays under the ceiling
Test: `tests/test_adapters.py` (McodeFacts, GuardFacts.test_a_bundled_import_stays_under_the_ceiling) — NEW

### Requirement: Setup writes the Codex hooks next to the owner's own
`aimost setup --codex` SHALL write the *[bridge](../../../../../docs/glossary.md#bridge)*'s hooks into Codex's user hooks file `$CODEX_HOME/hooks.json`: `inbox` for `UserPromptSubmit`, `PostToolUse` and `Stop`, `confirm-guard` and `quote-guard` for `PreToolUse` of `Bash`, and `peer-guard` for `PreToolUse` of every tool, the guards with `--harness codex`.
The handler of `PostToolUse` SHALL carry `additionalContextLimit` `0` so that a batch is not cut, and every handler SHALL call the *bridge*'s *[shim](../../../../../docs/glossary.md#shim)* `<config>/codex/aimost-hook`, whose command does not change when the *bridge* is updated.
The *bridge*'s groups SHALL be appended after the *[owner](../../../../../docs/glossary.md#owner)*'s own for each event; every key, group and handler that is not the *bridge*'s MUST keep its content and its position, because Codex keys a hook's trust by its position.
A run that finds the *bridge*'s handlers present and current SHALL write nothing and say so; one that finds them stale SHALL rewrite only the *bridge*'s groups.

Every write SHALL be preceded by a copy `hooks.json.aimost-<UTC time>.bak` and done by atomic replace; a file that is not valid JSON MUST NOT be rewritten, and while the user's `config.toml` declares inline `[hooks]` the write SHALL be refused with the same block printed as TOML for the *owner* to add.
`aimost setup --codex --remove` SHALL remove only the *bridge*'s handlers and the groups that leaves empty, with the same backup, naming the *owner*'s groups whose position shifted.
Every handler SHALL carry a `statusMessage` naming it (`aimost: inbox`, `aimost: peer guard`, …), the only label Codex shows for a hook.
The *bridge* MUST NOT write hook trust and MUST NOT configure `--dangerously-bypass-hook-trust`; the result and `aimost setup --check` SHALL name the step that trusts the block — `/hooks` in the CLI, Settings → Hooks → Trust all in the desktop app — and say that an untrusted hook is skipped without a word.

`aimost setup --codex` and `--check` SHALL check that `aimost` resolves in a login shell, since Codex runs a session's commands through one, and name the fix where it does not.
The fix SHALL name a launcher that exists for the running code: the checkout's `bin/aimost`, the console script of an installed package, or a wrapper of the running Python.
Where `codex` is on `PATH` or `$CODEX_HOME` exists, `aimost setup --check` SHALL report the block as current, stale, partly present or missing, and `features.hooks` turned off, each with the command that fixes it.

Where the Python it runs on can read TOML (3.11 and later), it SHALL also say which of the block's handlers have a `trusted_hash` under `hooks.state` in `config.toml`.
The *bridge* cannot recompute Codex's hash, so a handler with an entry is reported as trusted once, to be trusted again after any edit.
Elsewhere `aimost setup --check` SHALL say that it cannot tell.
A *bridge* handler copied into the hooks file by hand, without the *shim*, SHALL be kept as the *owner*'s, and `aimost setup --check` SHALL warn that both blocks call the inbox and offer to remove the hand-copied one. Test: `tests/test_codex_setup.py` (HooksFile), `tests/test_setup.py` (CodexCheck) — NEW

A failing `codex features list` command SHALL be read as "cannot tell", and MUST NOT be reported as `features.hooks` turned off.
A bare `[hooks]` table in `config.toml` SHALL be detected as inline hooks on every Python version, without relying on the TOML reader.

#### Scenario: the owner already has a hook
- **WHEN** `hooks.json` holds the *owner*'s `PreToolUse` group with matcher `^Bash$` and their own command, and the *owner* runs `aimost setup --codex`
- **THEN** the *owner*'s group keeps its content and key order and is still first under `PreToolUse`, the *bridge*'s groups follow it — the peer guard with matcher `.*` and `--harness codex` — a `.bak` copy of the old file exists, and the output names `/hooks` in Codex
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
- **WHEN** the *owner* runs `aimost setup --codex --remove` and one of their `Stop` groups follows the *bridge*'s
- **THEN** only the *bridge*'s handlers are gone, the *owner*'s groups are unchanged in content, and the output names the `Stop` group whose position shifted and says `/hooks` asks to trust it again
Test: `tests/test_codex_setup.py` (HooksFile.test_remove_keeps_owner_entries) — NEW

#### Scenario: an update does not ask for trust again
- **WHEN** the plugin is updated and `aimost setup --fix` runs
- **THEN** `<config>/codex/code-root` names the new code and the hook commands in `hooks.json` and the *shim*'s content are unchanged
Test: `tests/test_codex_setup.py` (HooksFile.test_update_keeps_commands) — NEW

#### Scenario: Codex installed, block missing
- **WHEN** `codex` is on `PATH`, `hooks.json` has no *bridge* handler, and the *owner* runs `aimost setup --check`
- **THEN** a failure line names `aimost setup --codex`; on a machine without Codex no Codex line is printed
Test: `tests/test_setup.py` (CodexCheck.test_missing_block, CodexCheck.test_no_codex) — NEW

#### Scenario: a hand-copied block beside the bridge's
- **WHEN** `hooks.json` holds a hand-copied `aimost-hook inbox` handler and the *bridge*'s own block, and the *owner* runs `aimost setup --check`
- **THEN** a warning says both call the inbox and names the hand-copied handler to remove; an event in the inbox is handed once
Test: `tests/test_setup.py` (CodexCheck.test_hand_copied_block_warned), `tests/test_hooks.py` (InboxHook: codex, two hooks one event) — NEW

#### Scenario: trusted or not
- **WHEN** the Python is 3.11 or later and `config.toml` holds no `hooks.state` entry for the block's handlers, and again with a `trusted_hash` entry for each
- **THEN** `aimost setup --check` says the block is not trusted, and then that it was trusted; on an older Python it says it cannot tell; each time it names `/hooks` and Settings → Hooks
Test: `tests/test_setup.py` (CodexCheck.test_trust_state) — NEW

#### Scenario: the hooks carry their names, and `aimost` is in reach
- **WHEN** `aimost setup --codex` writes the block on a machine where `bash -lc 'command -v aimost'` prints nothing
- **THEN** every handler of the block has a `statusMessage` starting with `aimost:`, and the output names the login-shell fix for `aimost`
Test: `tests/test_codex_setup.py` (HooksFile.test_handlers_are_named, HooksFile.test_login_shell_path) — NEW

#### Scenario: a failing features query
- **WHEN** `codex features list` exits non-zero, whether it prints `hooks` on or off
- **THEN** `aimost setup --check` does not report `features.hooks` off
Test: `tests/test_setup.py` (CodexCheck.test_a_failing_features_query_is_not_read_as_hooks_off) — NEW

#### Scenario: a bare hooks table on an older Python
- **WHEN** `config.toml` holds a bare `[hooks]` table and the Python running setup has no TOML reader
- **THEN** `aimost setup --codex` refuses the write and prints its block as TOML; a `[hooks.state]` table alone is not hooks
Test: `tests/test_codex_setup.py` (HooksFile.test_a_bare_hooks_table_is_refused_even_without_tomllib) — NEW

#### Scenario: the login-shell fix names a working launcher
- **WHEN** the code runs from an installed package whose console script is not on the login PATH
- **THEN** the fix names the package's console script, or wraps the running Python when no console script is found, and never the wheel's nonexistent `bin/aimost`
Test: `tests/test_codex_setup.py` (HooksFile.test_the_link_hint_points_to_the_installed_console_script, HooksFile.test_the_link_hint_wraps_python_when_an_installed_package_has_no_console_script) — NEW

## ADDED Requirements

### Requirement: An installed package carries the hook entry and the skills its setup needs
A built wheel SHALL carry `bin/aimost-hook` with its executable bit, `mcode-skills/inbox/SKILL.md`, `mcode-skills/session-mode/SKILL.md` and `skills/remind/SKILL.md` under the installed `aimost` package, beside the modules.
`codex_setup.code_root()` and `mcode_setup.code_root()` SHALL answer the repository root of a checkout when it has an executable `bin/aimost-hook`, and otherwise the installed package directory that carries it.
`aimost setup --codex` and `aimost setup --mcode` SHALL work from an unpacked wheel: `code-root` names the installed package directory, the *[shim](../../../../../docs/glossary.md#shim)* runs the hook entry, and the mcode skills are installed.
A source distribution SHALL carry the same assets and a wheel built from it SHALL keep them; a build with a missing asset MUST fail loudly instead of writing an empty wheel.

#### Scenario: the wheel carries what setup needs
- **WHEN** the wheel is built
- **THEN** it contains the executable `aimost/bin/aimost-hook` and the three shipped skills
Test: `tests/test_packaging.py` (Wheel.test_wheel_carries_the_hook_entry_and_skills_setup_needs)

#### Scenario: setup from an unpacked wheel
- **WHEN** the wheel is unpacked into a site directory and `aimost setup --codex` and `aimost setup --mcode` run from it
- **THEN** both succeed, each `code-root` names the installed package directory, the mcode skills match the shipped files, and the mcode *shim* runs the hook from another directory without `PYTHONPATH` and notes the session
Test: `tests/test_packaging.py` (Wheel.test_an_installed_wheel_sets_up_codex_and_mcode)

#### Scenario: a checkout still resolves to its root
- **WHEN** the code runs from a repository checkout
- **THEN** `code_root()` answers the repository root that holds the executable `bin/aimost-hook`
Test: `tests/test_packaging.py` (CheckoutRoot.test_checkout_code_root_is_the_repository_root)

#### Scenario: a wheel built from the source distribution
- **WHEN** the source distribution is built and unpacked, and a wheel is built from it
- **THEN** the source distribution carries `bin/aimost-hook` and the three skills, the wheel keeps them with the hook executable, and a build with `bin/aimost-hook` removed fails loudly
Test: `tests/test_packaging.py` (Wheel.test_sdist_carries_the_assets_and_a_wheel_built_from_it_keeps_them, Wheel.test_build_fails_loudly_when_an_asset_is_missing)

### Requirement: The mcode hooks setup preserves positions and checks the run chain
A stale *[bridge](../../../../../docs/glossary.md#bridge)* block in the mcode hooks file SHALL be rewritten at its own positions, surplus *bridge* groups dropped, and every *[owner](../../../../../docs/glossary.md#owner)* group after it kept in place.

An empty or whitespace-only hooks file SHALL be read as an empty object, like the Codex hooks file.
A write backup name SHALL gain a numeric suffix when a copy of that name already exists.

A run that finds the block, the *[shim](../../../../../docs/glossary.md#shim)* and `code-root` current SHALL rewrite none of them and say that nothing was written.

`aimost setup --check` for mcode SHALL fail a missing or non-executable *shim* and a `code-root` that is not an absolute path with an executable `bin/aimost-hook`.
It SHALL also fail when `aimost` does not resolve in a login shell, naming a working launcher for a checkout or installed package.

It SHALL warn, without failing, about an mcode entry of the *[wake registry](../../../../../docs/glossary.md#wake-registry)* without `--relaunch on`, naming the complete `aimost wake add` command that keeps the entry's *adapter*, model and args and sets `--relaunch on`.
An absent `relaunch` SHALL be resolved with the dispatcher's installation default (`AIMOST_DEFAULT_RELAUNCH`).

#### Scenario: an empty hooks file
- **WHEN** the mcode hooks file exists but is empty or whitespace-only, and the *owner* runs `aimost setup --mcode`
- **THEN** it is read as an empty object, the *bridge*'s block and `"enabled": true` are written, and the exit code is 0
Test: `tests/test_mcode_setup.py` (HooksFile.test_an_empty_or_whitespace_only_file_is_valid_empty_json)

#### Scenario: a stale block keeps its place
- **WHEN** the *bridge*'s group changed and an *owner* group follows it, and the *owner* runs `aimost setup --mcode`
- **THEN** the *bridge*'s group is rewritten where it stood, the *owner*'s group after it keeps its place, and a surplus *bridge* group is dropped
Test: `tests/test_mcode_setup.py` (HooksFile.test_a_stale_block_keeps_its_place_and_the_owner_group_after_it, HooksFile.test_a_surplus_bridge_group_is_dropped_and_the_owner_group_stays)

#### Scenario: a backup in the same second
- **WHEN** two writes happen in the same UTC second
- **THEN** the second backup gets a `-2` suffix and the first is unchanged
Test: `tests/test_mcode_setup.py` (HooksFile.test_backup_name_gets_a_unique_suffix_on_collision)

#### Scenario: a current run writes nothing
- **WHEN** the block, the *shim* and `code-root` are already current and the *owner* runs `aimost setup --mcode` again
- **THEN** the *shim* and `code-root` keep their modification times and the output says the block is current
Test: `tests/test_mcode_setup.py` (HooksFile.test_a_current_run_does_not_rewrite_shim_or_code_root)

#### Scenario: a dead or non-executable shim
- **WHEN** the mcode *shim* is missing, is not executable, or its `code-root` names an absolute directory without an executable `bin/aimost-hook`, and the *owner* runs `aimost setup --check`
- **THEN** the check exits non-zero and names `aimost setup --mcode` as the fix
Test: `tests/test_mcode_setup.py` (Check.test_a_missing_or_non_executable_shim_fails, Check.test_a_non_executable_hook_in_the_code_root_fails)

#### Scenario: aimost out of a login shell and an entry without relaunch on
- **WHEN** `aimost` does not resolve in the login shell, or an mcode entry of the *wake registry* lacks `--relaunch on`, and the *owner* runs `aimost setup --check`
- **THEN** the missing login-shell `aimost` is a failure naming the link hint, and the missing `--relaunch on` is a warning that does not change the exit code
Test: `tests/test_mcode_setup.py` (Check.test_login_shell_and_relaunch_are_checked)

#### Scenario: the relaunch fix keeps the entry
- **WHEN** an mcode entry with a model and args lacks `--relaunch on` and the *owner* runs `aimost setup --check`
- **THEN** the warning names the complete `aimost wake add` command, and running it keeps the *adapter*, model and args and sets `relaunch` `on`
Test: `tests/test_mcode_setup.py` (Check.test_the_relaunch_command_preserves_the_entry_when_run)

#### Scenario: the installation default relaunch applies
- **WHEN** `AIMOST_DEFAULT_RELAUNCH` is `on`, an mcode entry sets no `relaunch`, and the *owner* runs `aimost setup --check`
- **THEN** the check does not warn about `--relaunch on`
Test: `tests/test_mcode_setup.py` (Check.test_default_relaunch_on_is_resolved_like_the_dispatcher)

#### Scenario: a binary code-root file
- **WHEN** the mcode `code-root` holds bytes that are not UTF-8 and the *owner* runs `aimost setup --check`, then `aimost setup --mcode`
- **THEN** the check reports that the *shim* runs no code, and setup rewrites `code-root`
Test: `tests/test_mcode_setup.py` (Check.test_a_binary_code_root_is_reported_and_rewritten)
