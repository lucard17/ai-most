## MODIFIED Requirements

### Requirement: A peer-started turn is read-only
While the "peer turn" mark is set, or the harness's *[adapter](../../../../../docs/glossary.md#adapter)* says the turn is a peer's, the hook SHALL let through in Bash only commands from the read-only list, commands matching a template of `<config>/peer-state`, and file writes only into the scratch directories:
- `/tmp` (or `AIMOST_PEER_TMP`);
- the directories of `PEER_WRITABLE` — `AIMOST_PEER_WRITABLE` and `<config>/peer-writable`;
- relative paths, resolved against a `cd` in the chain or the session directory.

`<config>/peer-state` names commands that write the session's own state — compressing its context, marking a step of a deploy window, setting a *[reminder](../../../../../docs/glossary.md#reminder)*.
The file holds one command template per line, blank lines and `#` comments ignored; a template is whitespace-separated words, each a regular expression matched whole, the first against the basename of the command and the following against its arguments in order.
Words after the template are free arguments, so an option that must not pass is matched by a template word.
A line whose expression does not compile is skipped.

A shell command matching a template SHALL pass, as a command of the read-only list does.
A variable set before the command — an assignment, a `for`/`select` loop variable, `read`, `printf -v` — or anywhere earlier in the chain makes it no state command.
A wrapper before it matches no template, and a command word carrying `$`, a back-tick, a glob or a brace expansion MUST NOT pass: the expansion, not the word matched, would pick the file.

A command named by a path inside a *[scratch directory](../../../../../docs/glossary.md#scratch-directory)* (as of that point of the chain) MUST NOT pass on a template: the session may have written that file itself.
A `cd` that may not change the directory of the rest of the chain — behind `&&`, `||`, `|`, `|&`, `&`, or inside an `if`/loop/group command — leaves the directory unknown, so a relative path MUST NOT pass on a template.

A command with a read rule of its own is checked by that rule, never by a template.
A state template MUST NOT pass a command matching `confirm-deny`, as the command itself or inside a substitution; it opens no file-writing tool call, and another command of the chain is checked as usual.
The templates are trusted as they stand, like those of `peer-readonly`; a file that cannot be read adds no template, which `aimost setup --check` says.

Writing and network commands on a peer's post MUST NOT run without a one-time *[owner](../../../../../docs/glossary.md#owner)* confirmation (`AIMOST_CONFIRM=<id>`) or a plugin's grant: a function of `confirm.GRANTS`, given the role, the command and the hook input, that answers a reason SHALL let that command through, as the confirmation guard asks the same list.
A command matching `confirm-deny` MUST NOT pass in a peer turn, on a grant or on a confirmation: the deny list is checked before the grants.
The grants SHALL be asked for a shell command the read-only list refuses and that matches no `confirm-deny` pattern, and for no other.
A grant MUST NOT pass a file-writing tool call, and an exception in a grant function counts as no reason.

What a file write is — the tool names that write, the paths one writes, and the tools known not to write — is a fact of the harness, named by the bundled *adapter* of the harness whose hook asks (its module constants `WRITE_TOOLS` and `READ_TOOLS`), read without calling the *adapter* and never from a shadowing one.
The plugin registers the peer guard for every tool of its harness, so that a tool nobody named is seen.
The policy, the scratch directories and the read-only list are one for every harness.

In a peer turn a tool in `READ_TOOLS`, or named by the *owner* in `<config>/peer-tools` (one tool name per line, blank lines and `#` comments ignored), MUST pass.
The file only adds, so a `WRITE_TOOLS` tool named there stays checked by its paths, and a file that cannot be read leaves the *adapter*'s lists in force, which `aimost setup --check` says.
Names in it are trusted as they stand, like those of `peer-readonly`.

A tool in `WRITE_TOOLS` MUST be checked by its paths, and any other tool — an MCP tool, a tool the *adapter* does not know — MUST be refused with a reason naming the tool, the *adapter* and the file `peer-tools`.
A listed writing tool whose paths cannot be read MUST be refused; outside a peer turn every tool passes.

A harness whose *adapter* names no `WRITE_TOOLS` has no peer guard, which `aimost setup --check` says and fails on.

#### Scenario: a peer asks to push
- **WHEN** the turn was started by a peer's post, and the session calls `git push`
- **THEN** refused with a hint to `aimost confirm`
Test: `tests/test_hooks.py` (PeerGuard); oracle `chat-peer-guard.test.sh`

#### Scenario: a state command passes
- **WHEN** `<config>/peer-state` holds the templates `state-cli compact request` and `deploy-window (done|wait|skip|now)`, and in a peer turn the session calls `state-cli compact request "focus"` or `deploy-window done 2 --proof x`
- **THEN** both pass; a command that does not match a template, a variable (an assignment, a loop variable, `read`) before the command or set earlier in the chain, a wrapper before it, a path inside a *scratch directory*, a command with a read rule of its own, another command of the chain and a write outside the scratch directories are still refused
Test: `tests/test_hooks.py` (PeerGuard.test_a_state_command_passes_in_a_peer_turn) — NEW

#### Scenario: a broken template and an unreadable file
- **WHEN** a line of `<config>/peer-state` does not compile as a regular expression, and later the file cannot be read
- **THEN** the broken line is skipped and the next template works; the unreadable file adds no template, and `aimost setup --check` names the file
Test: `tests/test_hooks.py` (PeerGuard.test_a_broken_state_template_is_skipped_and_an_unreadable_file_adds_nothing), `tests/test_setup.py` (GuardCheck.test_an_unreadable_peer_state_is_named) — NEW

#### Scenario: a state template does not lift the deny list
- **WHEN** in a peer turn the command matches a template of `peer-state` and a `confirm-deny` pattern, as the command itself or inside a substitution
- **THEN** refused — as the command itself with the deny list's hint, inside a substitution by the state check; the command is not confirmed and no grant is asked
Test: `tests/test_hooks.py` (PeerGuard.test_the_deny_list_is_checked_before_a_state_template) — NEW

#### Scenario: a grant lets a step command pass
- **WHEN** in a peer turn the session calls a shell command that the read-only list refuses, and a function of `confirm.GRANTS` answers a reason for the role, the command and the hook input
- **THEN** the command passes; another command of the turn and a file write outside the scratch directories are still refused, and a read-only command asks no grant
Test: `tests/test_hooks.py` (PeerGuard.test_a_grant_lets_a_step_command_pass) — NEW

#### Scenario: a grant does not lift the deny list
- **WHEN** in a peer turn the command matches `confirm-deny`, alone or under an `AIMOST_CONFIRM` prefix, and a function of `confirm.GRANTS` answers a reason
- **THEN** refused, and the grants were not asked
Test: `tests/test_hooks.py` (PeerGuard.test_a_grant_does_not_lift_the_deny_list) — NEW

#### Scenario: a grant that raises is no grant
- **WHEN** a function of `confirm.GRANTS` raises for the command
- **THEN** the guard refuses as without it and asks the next function
Test: `tests/test_hooks.py` (PeerGuard.test_a_grant_that_raises_is_no_grant) — NEW

#### Scenario: a loop or a branch of reading commands
- **WHEN** in a peer turn the session runs `for b in 1 2; do git log -1 $b; done` (or `while`/`until`/`if`/`{ … }`/`!`)
- **THEN** it goes through: shell grammar words are not commands, the commands inside are checked as usual; a writing command inside the loop is refused
Test: `tests/test_hooks.py` (PeerGuard: shell loops and branches)

#### Scenario: a line break is a command separator
- **WHEN** in a peer turn the command is `git log` and `rm -rf x` on two lines
- **THEN** refused: a line break ends a command like `;`; a backslash-newline joins lines into one command
Test: `tests/test_hooks.py` (PeerGuard: shell loops and branches)

#### Scenario: a tool of another harness writes
- **WHEN** the turn was started by a peer's post, and a harness whose *adapter* lists the writing tool `patch` (the path in its input's `target`) calls it for `src/app.py`
- **THEN** refused with the reason naming the scratch directories; the same call for `/tmp/x.py` goes through
Test: `tests/test_hooks.py` (GuardSeam.test_a_listed_writing_tool_is_guarded)

#### Scenario: a tool nobody listed
- **WHEN** in a peer turn the hook is asked about `mystery_tool`, which the *adapter* of its harness does not list
- **THEN** refused, naming the tool and the *adapter*; in a turn that is not a peer's it goes through
Test: `tests/test_hooks.py` (GuardSeam.test_an_unlisted_tool_is_refused_in_a_peer_turn)

#### Scenario: a tool known not to write
- **WHEN** in a peer turn the session calls `Read` on any file, a tool the *adapter* lists in `READ_TOOLS`
- **THEN** it goes through, without a role lookup or a mark read
Test: `tests/test_hooks.py` (GuardSeam.test_a_read_tool_passes_in_a_peer_turn)

#### Scenario: an MCP tool in a peer turn
- **WHEN** in a peer turn the session calls the MCP tool `mcp__tracker__create_issue`, which the *adapter* lists in neither constant, and the plugin's hook registration for the peer guard is read
- **THEN** the registration's matcher covers it (`.*`), and the call is refused naming the tool and what to add; outside a peer turn it goes through
Test: `tests/test_hooks.py` (GuardSeam.test_an_mcp_tool_is_refused_in_a_peer_turn), `tests/test_plugin.py` (the peer guard's matcher covers every tool)

#### Scenario: the owner names a tool
- **WHEN** in a peer turn the session calls `mcp__tracker__get_issue`, which the *adapter* lists in neither constant, once with the line `mcp__tracker__get_issue` in `<config>/peer-tools` and once without it
- **THEN** it goes through with the line, and without it is refused with a reason that names `peer-tools`
Test: `tests/test_hooks.py` (GuardSeam.test_a_tool_named_in_peer_tools_passes_a_peer_turn)

#### Scenario: peer-tools never lifts a writer
- **WHEN** `<config>/peer-tools` names `Write`, and in a peer turn the session writes `src/app.py`
- **THEN** refused as before: the file adds read tools and never removes a `WRITE_TOOLS` entry
Test: `tests/test_hooks.py` (GuardSeam.test_peer_tools_does_not_lift_a_writer)

#### Scenario: an unreadable peer-tools
- **WHEN** `<config>/peer-tools` cannot be read, and in a peer turn the session calls an unlisted tool
- **THEN** refused as without the file, and `aimost setup --check` names the file
Test: `tests/test_hooks.py` (GuardSeam.test_an_unreadable_peer_tools_changes_nothing), `tests/test_setup.py` (GuardCheck.test_an_unreadable_peer_tools_is_named)

#### Scenario: a subagent tool in a peer turn
- **WHEN** in a peer turn the session calls `Task` or `Agent`, which `READ_TOOLS` does not list and the *owner* has not named in `peer-tools`
- **THEN** refused as an unlisted tool
Test: `tests/test_hooks.py` (GuardSeam.test_a_subagent_tool_is_refused_in_a_peer_turn)

#### Scenario: a tool whose paths cannot be read
- **WHEN** in a peer turn a listed writing tool arrives with an input its path reader cannot read
- **THEN** refused: no path known, no write allowed
Test: `tests/test_hooks.py` (GuardSeam.test_unreadable_paths_are_refused)

#### Scenario: a shadowing adapter does not name the tools
- **WHEN** a file in the *adapters* directory shadows the bundled `codex` *adapter* with a `WRITE_TOOLS` that lists nothing as writing
- **THEN** the peer guard still reads the bundled *adapter*'s list and refuses the write
Test: `tests/test_hooks.py` (GuardSeam.test_a_shadowing_adapter_is_not_asked)
