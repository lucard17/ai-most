## ADDED Requirements

### Requirement: `mcode` is a bundled adapter in the Codex family
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL bundle a *[harness adapter](../../../../../docs/glossary.md#adapter)* `mcode` for MiniMax Code, and the hooks SHALL treat its sessions as Codex's: the inbox handed at the start of a turn, the *[turn label](../../../../../docs/glossary.md#turn-label)*, the guards, all with `--harness mcode`.
Whatever differs SHALL be a fact of the *adapter* and not a branch in the hooks beyond the list of the family.
The *adapter* SHALL wake a role as follows:
- through the detached ACP worker `aimost mcode-acp run <role> --unread <n>` in the role's directory, which resumes the stored session over `mcode acp` (the `mcode-acp` change), and never through `mcode exec`;
- not at all when the role has no stored session id or no `--cwd` in its entry, the dispatcher then naming which of the two is missing;
- with the session id noted by the first hook that names the role and never overwritten by a later one.

#### Scenario: a wake through the worker
- **WHEN** an event waits for role `ops`, whose `mcode` entry has `--cwd` and whose session id is noted
- **THEN** the *adapter*'s wake is `[<python>, -m, aimost, mcode-acp, run, ops, --unread, <n>]` in that directory, and the *adapter* declares `WAKE_DETACHED`
Test: `tests/test_adapters.py` (Mcode.test_wake_command) — NEW

#### Scenario: no session yet
- **WHEN** an event waits for an `mcode` role that has no noted session id
- **THEN** nothing is launched and the dispatcher's notice says the role has not started a session and how to start one
Test: `tests/test_adapters.py` (Mcode.test_wake_without_session) — NEW

#### Scenario: the first noted id stays
- **WHEN** a second session of the same role names itself to the *bridge*
- **THEN** the stored id is still the first one
Test: `tests/test_adapters.py` (Mcode.test_first_session_kept) — NEW

### Requirement: An `mcode` hook finds its role by the session's directory
A hook of `mcode` runs without the variables of the *bridge*, so the *adapter*'s `role_of` SHALL answer from the `cwd` in the hook input: the `--cwd` argument of an entry of the *[wake registry](../../../../../docs/glossary.md#wake-registry)* whose *adapter* is `mcode`, then the optional map `<config>/mcode-roles.json` from directory to role, which wins on a clash.
`AIMOST_ROLE` SHALL win over both where it is set.
An entry that names no *adapter* SHALL count as an `mcode` one where `AIMOST_DEFAULT_ADAPTER` names `mcode`, as the dispatcher counts it.

A subdirectory SHALL belong to the nearest directory above it that names a role, except that a role named at the *owner*'s home directory or at the filesystem root SHALL own that directory alone.
A directory that names no role, and has none above it, SHALL leave the session without one, and every guard SHALL pass it as it passes any session that is not a role.
The function MUST NOT raise on an unreadable registry or map and SHALL answer no role instead.

#### Scenario: the directory of an entry
- **WHEN** the registry holds an `mcode` entry `ops` with `--cwd /work/ops` and a hook arrives with that `cwd`
- **THEN** the role is `ops`
Test: `tests/test_hooks.py` (RoleOf.test_mcode_registry_directory) — NEW

#### Scenario: a subdirectory of an entry
- **WHEN** a hook arrives with a `cwd` below the `--cwd` of the entry `ops`
- **THEN** the role is `ops`
Test: `tests/test_hooks.py` (RoleOf.test_mcode_subdirectory) — NEW

#### Scenario: a role at the home directory
- **WHEN** the registry holds an `mcode` entry `me` with `--cwd` at the home directory and a hook arrives from a subdirectory of it
- **THEN** there is no role
Test: `tests/test_hooks.py` (RoleOf.test_mcode_a_role_at_home_does_not_swallow_the_tree) — NEW

#### Scenario: a directory nobody owns
- **WHEN** a hook arrives with a `cwd` that no entry and no map names
- **THEN** there is no role and the guards pass
Test: `tests/test_hooks.py` (RoleOf.test_mcode_unknown_directory) — NEW

#### Scenario: an unreadable registry
- **WHEN** the registry cannot be read
- **THEN** the answer is no role and nothing is raised
Test: `tests/test_hooks.py` (RoleOf.test_mcode_unreadable_registry) — NEW

#### Scenario: an entry without an adapter
- **WHEN** an entry names no *adapter*, has `--cwd /work/ops`, and `AIMOST_DEFAULT_ADAPTER` is `mcode`
- **THEN** a hook with that `cwd` finds the role, and without the variable it finds none
Test: `tests/test_hooks.py` (RoleOf.test_an_entry_without_an_adapter_follows_the_default) — NEW

### Requirement: The shell of an `mcode` session finds its role by the session's directory
A command of the *bridge* run in the shell of an `mcode` session SHALL take its role from the session's directory.
The rule is that of `role_of`: the `--cwd` of an entry of the *wake registry* whose *adapter* is `mcode`, then `<config>/mcode-roles.json`.
A subdirectory belongs to the nearest directory above it that names a role, except the *owner*'s home directory and the filesystem root.

This rule applies because `mcode` gives that shell none of the variables of the *bridge* and its session has no Claude Code transcript.
The directory SHALL count only while the shell carries `mcode`'s own tool variables (`__MAVIS_MCODE_TOOLS_*`) and the caller names no session id: a plain terminal opened in a role's directory SHALL find no role.

`AIMOST_ROLE`, where set, and the custom title of a Claude Code transcript SHALL win over the directory.

#### Scenario: a command in the shell of a session
- **WHEN** `aimost confirm` or another command that names the session runs in the shell of an `mcode` session whose directory belongs to the role `ops`
- **THEN** the role is `ops`
Test: `tests/test_hooks.py` (RoleOf.test_the_shell_of_an_mcode_session_finds_the_role_by_its_directory) — NEW

#### Scenario: a plain shell in the role's directory
- **WHEN** a command runs in a terminal outside `mcode` in the directory of the role `ops`
- **THEN** there is no role
Test: `tests/test_hooks.py` (RoleOf.test_the_shell_of_an_mcode_session_finds_the_role_by_its_directory) — NEW

#### Scenario: an earlier name wins over the directory
- **WHEN** `AIMOST_ROLE` is set, or the session id in `CLAUDE_CODE_SESSION_ID` names a Claude Code transcript with a custom title, in a shell that carries `mcode`'s tool variables
- **THEN** that name is the role, not the directory's
Test: `tests/test_hooks.py` (RoleOf.test_an_existing_name_wins_over_the_directory) — NEW

### Requirement: Setup writes the `mcode` hooks next to the owner's own
`aimost setup --mcode` SHALL write the *bridge*'s hooks into the hooks file of `mcode` with the top-level `"enabled": true`.
Every handler SHALL carry a `timeout` of at most 10 seconds and a `name` (`aimost: inbox`, `aimost: peer guard`, …), and the groups SHALL be:
- `inbox` for `UserPromptSubmit`, `PostToolUse` and `Stop`;
- `confirm-guard` and `quote-guard` for `PreToolUse` of the tools `bash` and `run_code`;
- `peer-guard` for `PreToolUse` of every tool.

The *bridge*'s groups SHALL be appended after the *[owner](../../../../../docs/glossary.md#owner)*'s own for each event; every key, group and handler that is not the *bridge*'s MUST keep its content and its position.
A run that finds the handlers present and current SHALL write nothing and say so.
Every write SHALL be preceded by a backup copy and done by atomic replace, and a file that is not valid JSON, or whose `hooks` is not an object of lists of groups, MUST NOT be rewritten.
`aimost setup --mcode --remove` SHALL remove only the *bridge*'s handlers and the groups that leaves empty.

A file that holds `"enabled": false` is the *owner*'s own switch: setup MUST NOT write it, MUST say that the key is the reason, and `--remove` MUST leave the key as it is.
A file with groups of the *owner*'s and no `"enabled": true` is refused the same way, because `mcode` reads such groups only with the switch on and setting it would start hooks the *owner* has never seen run.
A file without the key and without groups of the *owner*'s gets `"enabled": true`.

Where `mcode` is on `PATH` and a role has an `mcode` entry in the *[wake registry](../../../../../docs/glossary.md#wake-registry)*, `aimost setup --check` SHALL report the block as missing, stale or partly present with the command that fixes it, and a *shim* that names code which is gone.

A switch that stops the *bridge* SHALL be reported as a failure only where a role runs on `mcode`; with no such role the line says that the hooks are not needed yet.
An entry that names no *adapter* counts as an `mcode` one in the check where `AIMOST_DEFAULT_ADAPTER` names `mcode`.

It SHALL warn, without refusing, about an `mcode` entry that has no `--cwd`, none of `--no-ptc`, or a directory another entry also names.

**The *shim*.** The handlers SHALL call a *[shim](../../../../../docs/glossary.md#shim)* of their own with its own `code-root`, apart from the one written for Codex.
A rewrite of the Codex *shim* then cannot point `mcode`'s hooks at code that has no `mcode` *adapter*.

**No trust step.** `mcode` runs a listed hook without asking, so setup MUST NOT claim one.

#### Scenario: the owner already has a hook
- **WHEN** the hooks file holds `"enabled": true` and the *owner*'s `PreToolUse` group, and the *owner* runs `aimost setup --mcode`
- **THEN** the *owner*'s group keeps its content and is still first, the *bridge*'s groups follow, the top-level switch is on, and a backup copy exists
Test: `tests/test_mcode_setup.py` (HooksFile.test_owner_entries_kept) — NEW

#### Scenario: run twice
- **WHEN** `aimost setup --mcode` runs a second time on the file it wrote
- **THEN** nothing is written, no new backup appears, and the output says the block is current
Test: `tests/test_mcode_setup.py` (HooksFile.test_twice_is_a_no_op) — NEW

#### Scenario: a file the bridge cannot read
- **WHEN** the hooks file is not valid JSON
- **THEN** the write is refused naming the parse error and the file is unchanged
Test: `tests/test_mcode_setup.py` (HooksFile.test_invalid_json_refused) — NEW

#### Scenario: remove
- **WHEN** the *owner* runs `aimost setup --mcode --remove`
- **THEN** only the *bridge*'s handlers are gone and the *owner*'s groups are unchanged
Test: `tests/test_mcode_setup.py` (HooksFile.test_remove_keeps_owner_entries) — NEW

#### Scenario: the Codex shim is rewritten
- **WHEN** the Codex setup rewrites its *shim*'s `code-root`
- **THEN** the `mcode` *shim* and its `code-root` are as they were
Test: `tests/test_mcode_setup.py` (Shim.test_apart_from_codex) — NEW

#### Scenario: hooks the owner switched off
- **WHEN** the file holds `"enabled": false` and the *owner* runs `aimost setup --mcode`
- **THEN** the file and its backups are unchanged, the output names the key `enabled`, and the exit code is 1
Test: `tests/test_mcode_setup.py` (HooksFile.test_hooks_the_owner_switched_off_stay_off) — NEW

#### Scenario: the owner's hooks with no switch
- **WHEN** the file holds a group of the *owner*'s and no `enabled` key, and the *owner* runs `aimost setup --mcode`
- **THEN** the file and its backups are unchanged, the output names the key `enabled`, and the exit code is 1
Test: `tests/test_mcode_setup.py` (HooksFile.test_owner_hooks_without_the_switch_stay_dormant) — NEW

#### Scenario: no switch and nothing of the owner's
- **WHEN** the file holds no `enabled` key and no group of the *owner*'s, and the *owner* runs `aimost setup --mcode`
- **THEN** the file gets `"enabled": true` and the *bridge*'s groups
Test: `tests/test_mcode_setup.py` (HooksFile.test_a_missing_switch_without_owner_hooks_is_set) — NEW

#### Scenario: a file of an odd shape
- **WHEN** the file's `hooks` is a string, or its `Stop` is an object instead of a list of groups, and the *owner* runs `aimost setup --mcode`
- **THEN** the file is unchanged, the output says to fix it by hand
Test: `tests/test_mcode_setup.py` (HooksFile.test_a_file_of_an_odd_shape_is_refused_not_crashed_on) — NEW

#### Scenario: the check on a switched-off file
- **WHEN** the file holds `"enabled": false` and the *owner* runs `aimost setup --check`
- **THEN** a failure line names `"enabled": false` as the cause and does not offer `aimost setup --mcode` as the fix
Test: `tests/test_mcode_setup.py` (Check.test_a_switched_off_file_says_so_and_names_the_key) — NEW

#### Scenario: a switched-off file and no role on mcode
- **WHEN** the file holds `"enabled": false`, no role runs on `mcode`, and the *owner* runs `aimost setup --check`
- **THEN** the line says that the hooks are not needed yet, and the exit code is 0
Test: `tests/test_mcode_setup.py` (Check.test_a_switched_off_file_with_no_role_is_not_needed_yet) — NEW

#### Scenario: the check follows the default adapter
- **WHEN** an entry names no *adapter*, `AIMOST_DEFAULT_ADAPTER` is `mcode`, and the *owner* runs `aimost setup --check`
- **THEN** the entry is checked as an `mcode` one, and without the variable it is not
Test: `tests/test_mcode_setup.py` (Check.test_an_entry_without_an_adapter_follows_the_default) — NEW

#### Scenario: an entry the hooks cannot serve
- **WHEN** an `mcode` entry has no `--no-ptc`, and the *owner* runs `aimost setup --check`
- **THEN** a warning line names the entry and the flag, and the exit code is as without the entry
Test: `tests/test_mcode_setup.py` (Check.test_an_entry_without_no_ptc_or_cwd_or_a_shared_directory_is_a_warning) — NEW

### Requirement: Setup installs the bridge's skills for `mcode`
`aimost setup --mcode` SHALL copy the *bridge*'s skills into mcode's user skills directory, `<mcode home>/skills/<name>/SKILL.md`: `inbox`, `remind` and `session-mode`.
mcode offers a skill to the model by its `description`, and a prompt that starts with `/inbox` runs the `inbox` skill.

A skill file that is current SHALL not be rewritten; a changed or unreadable one SHALL be written again, and a run that writes nothing SHALL say so.
`aimost setup --mcode --remove` SHALL remove a skill file whose content is the shipped one and leave a file that differs from it, naming it, and SHALL exit non-zero when one is left.
`aimost setup --check` SHALL report a missing or changed skill as a failure with `aimost setup --mcode` as the fix, wherever a role of the wake list runs on mcode or the *bridge*'s hooks are installed.

#### Scenario: setup installs the skills
- **WHEN** `aimost setup --mcode` runs on a machine with mcode
- **THEN** `<mcode home>/skills/inbox/SKILL.md`, `remind/SKILL.md` and `session-mode/SKILL.md` hold the shipped files
Test: `tests/test_mcode_setup.py` (Skills.test_setup_installs_the_bridge_skills_and_remove_takes_them_out) — NEW

#### Scenario: a skill the owner changed
- **WHEN** the *owner* edited `inbox/SKILL.md` and runs `aimost setup --mcode --remove`
- **THEN** the file is left as it is, the output names it, and the command exits non-zero
Test: `tests/test_mcode_setup.py` (Skills.test_setup_rewrites_a_changed_skill_and_remove_leaves_it) — NEW

#### Scenario: a missing skill
- **WHEN** `aimost setup --check` runs and a skill file of the *bridge* is missing
- **THEN** it fails and names the skill and `aimost setup --mcode`
Test: `tests/test_mcode_setup.py` (Check.test_a_missing_skill_fails) — NEW

#### Scenario: a skill that is not the shipped one
- **WHEN** `aimost setup --check` runs and an installed skill file differs from the shipped one
- **THEN** it fails and names the skill, says stale, and names `aimost setup --mcode`
Test: `tests/test_mcode_setup.py` (Check.test_a_changed_skill_is_stale) — NEW

### Requirement: A role on `mcode` is seen live through its terminal window
Where a window of the terminal multiplexer carries the role's name in the configured session, the *adapter*'s `live` SHALL answer `busy` while the screen's footer offers to stop a running turn, `idle` while the input line is free, and `none` with no window; anything else SHALL be no answer.
The *adapter*'s `nudge` SHALL hand the wake text to that window as typed input followed by Enter, which the harness runs as a turn whose own hooks hand the inbox; with no window it SHALL answer `target` and the dispatcher SHALL wake the role over the agent-client protocol (the `mcode-acp` change).
A role's entry SHALL carry `--no-ptc`, because with programmatic tool calling on, a turn's commands reach the guards as one `run_code` call that the peer guard refuses whole; the *adapter*'s `hint` SHALL name it.

#### Scenario: a busy window
- **WHEN** the role's window shows a running turn
- **THEN** `live` answers `busy`, and the wake waits as for any live role
Test: `tests/test_adapters.py` (Mcode.test_live_busy) — NEW

#### Scenario: the nudge
- **WHEN** the role's window is idle and the dispatcher nudges it
- **THEN** the text and Enter are sent to that window and no ACP worker is launched
Test: `tests/test_adapters.py` (Mcode.test_nudge_types_into_the_window) — NEW

#### Scenario: no window
- **WHEN** no window carries the role's name
- **THEN** `live` answers `none` and `nudge` answers `target`
Test: `tests/test_adapters.py` (Mcode.test_no_window) — NEW

## MODIFIED Requirements

### Requirement: An adapter names the harness facts the guards rest on
A bundled *[adapter](../../../../../docs/glossary.md#adapter)* MAY name the four facts of its harness that the authority guards rest on (the first fact, which tools write and which only read, is two constants), which the hooks read from the bundled module of the harness of the hook input:
- `WRITE_TOOLS`, a mapping of the harness's tool names that write files or run commands to how their paths are read, and `READ_TOOLS`, the names of the tools that only read — a mapping's value is the marker `"shell"` for a tool whose input carries a shell command, or a function that answers the paths from the tool's input and the working directory;
- `role_of(hook_input)`, which answers the role name the session carries, or `None` — for `claude` the variable `AIMOST_ROLE`, else the session transcript's title; for `mcode` the session's directory (see the requirement on the role by directory);
- `turn_origin(hook_input, since)`, which answers who started the current turn from what the harness's own record shows — `owner`, `owner_chat`, `peer` or `unknown` — and never raises;
- `refuse(reason)`, which answers the hook output that makes the harness refuse a tool call, as a stdout text, a stderr text and an exit code.
An *adapter* MAY also name `CODE_TOOLS`, a mapping of the tools that run a script to the field of their input that holds it, and the confirmation guard SHALL match its patterns against that text as against a shell command; `mcode`'s `run_code` is one.
A refusal of such a script MUST NOT tell the session to put the confirmation prefix in front of the script: it SHALL say that the confirmation covers a command, and that the command is run through the shell tool.

The guards that act on a shell command SHALL recognise the shell tool as `Bash` or as a tool the *adapter* marks `"shell"`, and MUST NOT compare the tool's name with `Bash` alone.
Any of the four is optional and a missing one is a shape of the harness, never a failure; what each missing one leaves unguarded is said by `aimost setup --check`.
A function that raises or does not answer within 1 s MUST be treated as a missing one for that call, and the guard decides on what remains (the marks, the refusal of the Claude Code form).

#### Scenario: a lower-case shell tool
- **WHEN** a turn started by the *owner*'s chat message calls the tool `bash` of `mcode` with a merge command
- **THEN** the confirmation guard refuses it as it refuses `Bash` on Claude Code
Test: `tests/test_hooks.py` (ConfirmGuard.test_mcode_lower_case_shell) — NEW

#### Scenario: a harness with no mapping
- **WHEN** a harness's *adapter* names no `WRITE_TOOLS`
- **THEN** the guards recognise `Bash` only, as before
Test: `tests/test_hooks.py` (ConfirmGuard.test_no_mapping_means_bash_only) — NEW

#### Scenario: a merge batched through a script tool
- **WHEN** a turn started by the *owner*'s chat message calls `run_code` of `mcode` with a script that runs a merge command through `tools.bash`
- **THEN** the confirmation guard refuses it and says to run the command through the shell tool, and the quote guard does not read the script's template literals as a shell quote
Test: `tests/test_hooks.py` (ConfirmGuard.test_mcode_run_code_is_read_as_the_command_it_runs) — NEW
