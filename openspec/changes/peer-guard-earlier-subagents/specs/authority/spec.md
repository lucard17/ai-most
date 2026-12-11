## MODIFIED Requirements

### Requirement: A peer-started turn is read-only
While the "peer turn" mark is set, or the harness's *[adapter](../../../../../docs/glossary.md#adapter)* says the turn is a peer's, the hook SHALL let through:
- in Bash, only commands from the read-only list;
- file writes only into the scratch directories (`/tmp` or `AIMOST_PEER_TMP`, and `PEER_WRITABLE` — `AIMOST_PEER_WRITABLE` and `<config>/peer-writable`, relative paths resolved against a `cd` in the chain or the session directory).

Writing and network commands on a peer's post MUST NOT run without a one-time *[owner](../../../../../docs/glossary.md#owner)* confirmation (`AIMOST_CONFIRM=<id>`).

What a file write is — the tool names that write, the paths one writes, and the tools known not to write — is a fact of the harness:
- named by the bundled *adapter* of the harness whose hook asks (its module constants `WRITE_TOOLS` and `READ_TOOLS`), read without calling the *adapter* and never from a shadowing one;
- the plugin registers the peer guard for every tool of its harness, so that a tool nobody named is seen;
- the policy, the scratch directories and the read-only list are one for every harness.

In a peer turn:
- a tool in `READ_TOOLS`, or named by the *owner* in `<config>/peer-tools` (one tool name per line, blank lines and `#` comments ignored), MUST pass;
- the file only adds, so a `WRITE_TOOLS` tool named there stays checked by its paths, and a file that cannot be read leaves the *adapter*'s lists in force, which `aimost setup --check` says;
- names in it are trusted as they stand, like those of `peer-readonly`;
- a tool in `WRITE_TOOLS` MUST be checked by its paths, and any other tool — an MCP tool, a tool the *adapter* does not know — MUST be refused with a reason naming the tool, the *adapter* and the file `peer-tools`;
- a listed writing tool whose paths cannot be read MUST be refused.

Outside a peer turn every tool passes.
A harness whose *adapter* names no `WRITE_TOOLS` has no peer guard, which `aimost setup --check` says and fails on.

A call of a subagent (`agent_id`) that an earlier turn launched SHALL keep its rights in a peer turn while the subagent has heard nothing since the mark:
- its transcript `<session>/subagents/agent-<id>.jsonl` next to the session's starts before the mark's time;
- the transcript has no entry at or after the mark's time from outside the subagent's own tool loop: a user entry that is not only tool results (a message the session sends it, a continuation, a notice), a queued command, or an entry without a time ends the exemption.

Without the transcript or its start time the guard holds.
A subagent does not read the inbox, so the peer's post reaches it only through the session; the session's own calls and subagents started after the mark stay read-only.
The mark SHALL keep the time of the first peer post until it is cleared: a later peer batch adds its names and does not move the time.

#### Scenario: a peer asks to push
- **WHEN** the turn was started by a peer's post, and the session calls `git push`
- **THEN** refused with a hint to `aimost confirm`
Test: `tests/test_hooks.py` (PeerGuard); oracle `chat-peer-guard.test.sh`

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

#### Scenario: a background subagent from the owner's turn
- **WHEN** the *owner*'s turn launched a subagent, then a peer's post set the mark, and the subagent, which has heard nothing from the session since, commits or edits
- **THEN** it goes through; a subagent started after the mark, one without a transcript, and the session itself are refused as before
Test: NEW `tests/test_hooks.py` (PeerGuard: subagent started before / after the peer post)

#### Scenario: the session speaks to an earlier subagent after the peer post
- **WHEN** a subagent started before the mark, and after the mark the session sends it a message (`SendMessage`), a meta message or a queued command, or an entry without a time lands in its transcript, and then it commits
- **THEN** refused as the session itself; the results of its own tool calls after the mark do not end its rights
Test: NEW `tests/test_hooks.py` (PeerGuard: a subagent that hears from the session after the peer post)

#### Scenario: a second peer batch in the same read-only period
- **WHEN** the mark is set and another peer's post is handed out
- **THEN** the mark names both peers and keeps the time of the first post
Test: NEW `tests/test_inbox.py` (PeerTurn: a later peer batch keeps the mark time)
