## MODIFIED Requirements

### Requirement: A peer-started turn is read-only
While the "peer turn" mark is set, or the harness's [adapter](../../../../../docs/glossary.md#adapter) says the turn is a peer's, the hook SHALL let through in Bash only commands from the read-only list, and file writes only into the scratch directories (`/tmp` or `AIMOST_PEER_TMP`, and `PEER_WRITABLE` — `AIMOST_PEER_WRITABLE` and `<config>/peer-writable`, relative paths resolved against a `cd` in the chain or the session directory).
Writing and network commands on a peer's post MUST NOT run without a one-time owner confirmation (`AIMOST_CONFIRM=<id>`).
What a file write is — the tool names that write, and the paths one writes — is a fact of the harness, named by the bundled adapter of the harness whose hook asks (its module constant `WRITE_TOOLS`), read without calling the adapter and never from a shadowing one; the policy, the scratch directories and the read-only list are one for every harness.
In a peer turn a tool the adapter does not list as writing MUST be refused when the hook is asked about it, and a listed tool whose paths cannot be read MUST be refused; a harness whose adapter names no `WRITE_TOOLS` has no peer guard, which `aimost setup --check` says.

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
- **WHEN** the turn was started by a peer's post, and a harness whose adapter lists the writing tool `patch` (the path in its input's `target`) calls it for `src/app.py`
- **THEN** refused with the reason naming the scratch directories; the same call for `/tmp/x.py` goes through
Test: `tests/test_hooks.py` (GuardSeam.test_a_listed_writing_tool_is_guarded) — NEW

#### Scenario: a tool nobody listed
- **WHEN** in a peer turn the hook is asked about `mystery_tool`, which the adapter of its harness does not list
- **THEN** refused, naming the tool and the adapter; in a turn that is not a peer's it goes through
Test: `tests/test_hooks.py` (GuardSeam.test_an_unlisted_tool_is_refused_in_a_peer_turn) — NEW

#### Scenario: a tool whose paths cannot be read
- **WHEN** in a peer turn a listed writing tool arrives with an input its path reader cannot read
- **THEN** refused: no path known, no write allowed
Test: `tests/test_hooks.py` (GuardSeam.test_unreadable_paths_are_refused) — NEW

#### Scenario: a shadowing adapter does not name the tools
- **WHEN** a file in the adapters directory shadows the bundled `codex` adapter with a `WRITE_TOOLS` that lists nothing as writing
- **THEN** the peer guard still reads the bundled adapter's list and refuses the write
Test: `tests/test_hooks.py` (GuardSeam.test_a_shadowing_adapter_is_not_asked) — NEW

### Requirement: The owner's words in the terminal clear the peer mark
A message the owner types into the session's terminal in the middle of a peer turn SHALL clear the mark: the rest of the turn is the owner's.
Who started the turn is a fact of the harness, answered by the bundled adapter of the harness whose hook asks — its function `turn_origin(hook_input, since)`, read without calling a discovered adapter: `owner` (the owner's words started the turn, or were typed into it, at or after `since`), `owner_chat` (the owner's chat message started it), `peer` (a peer's post started it) or `unknown`.
The bridge's marks decide when the answer is `unknown` or the adapter has no such function, exactly as they do for a turn without a record; an answer `peer` MUST hold the guard even when the peer mark is gone, and an answer `owner` MUST clear the mark.
Messages from other sessions MUST NOT clear it.

#### Scenario: the owner types into the terminal mid-turn
- **WHEN** the peer mark is set, and the owner types into the session's terminal
- **THEN** the mark is cleared, a writing command goes through
Test: `tests/test_hooks.py` (PeerGuard: owner typing, owner turn after the mark), `tests/test_turn_origin.py`

#### Scenario: the adapter answers who started the turn
- **WHEN** the adapter of a harness answers `peer` for a turn whose peer mark was cleared by something else, and the session calls a writing command
- **THEN** refused as in a peer turn
Test: `tests/test_hooks.py` (GuardSeam.test_the_origin_answer_holds_the_guard_without_the_mark) — NEW

#### Scenario: an adapter that cannot tell
- **WHEN** the adapter answers `unknown` for a turn whose peer mark is set
- **THEN** the mark decides: a writing command is refused
Test: `tests/test_hooks.py` (GuardSeam.test_unknown_origin_falls_back_on_the_marks) — NEW

### Requirement: Dangerous actions in a chat-started turn need a button
In a turn started by the owner's chat message, a command matching `confirm-patterns` MUST go through only with the prefix of a fresh (at most 15 minutes old) unused confirmation; a command matching `confirm-deny` MUST NOT go through at all.
A confirmation SHALL be spent by its first use.

A dangerous action on chat text alone without a button, and reuse of a confirmation, MUST NOT go through.
A turn is chat-started when the chat mark is set or the adapter answers `owner_chat` for it.
Every refusal of every guard is the form of the harness whose hook refuses, made by the bundled adapter's function `refuse(reason)` (Claude Code: a `permissionDecision: deny` JSON on stdout; Codex: exit code 2 with the reason on stderr); a harness whose adapter has no `refuse` gets the Claude Code form.

#### Scenario: a deploy from chat
- **WHEN** the turn came from chat, and the session calls a deploy without `AIMOST_CONFIRM`
- **THEN** refused; with a confirmation — goes through once
Test: `tests/test_hooks.py` (ConfirmGuard), `tests/test_confirm.py` (Records)

#### Scenario: the refusal has the form of its harness
- **WHEN** a guard refuses for a harness whose adapter's `refuse` answers exit code 2 and a reason on stderr, and for one whose adapter has none
- **THEN** the first gets exit code 2 and the reason on stderr, the second the `deny` JSON
Test: `tests/test_hooks.py` (GuardSeam.test_refusal_comes_from_the_adapter) — NEW
