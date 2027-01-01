## MODIFIED Requirements

### Requirement: A peer-started turn is read-only
While the "peer turn" mark is set, or the harness's *[adapter](../../../../../docs/glossary.md#adapter)* says the turn is a peer's, the hook SHALL let through in Bash only commands from the read-only list.
File writes pass only into the scratch directories (`/tmp` or `AIMOST_PEER_TMP`, and `PEER_WRITABLE` — `AIMOST_PEER_WRITABLE` and `<config>/peer-writable`, relative paths resolved against a `cd` in the chain or the session directory).

Writing and network commands on a peer's post MUST NOT run without a one-time *owner* confirmation (`AIMOST_CONFIRM=<id>`).
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL NOT set the *[peer mark](../../../../../docs/glossary.md#peer-mark)* for a chat post of a *[bot](../../../../../docs/glossary.md#bot)* that is one of the connection's own *bots* or a *bot* whose login the *owner* listed in `<config>/peer-bots` (one login per line, a leading `@` allowed, blank lines and `#` comments ignored).

Such a post MUST NOT raise a *turn label* to `peer` either.
Such a post is still a peer's for delivery: it waits for a turn of its own in the *owner*'s turn.

A post of a colleague, of another person and of any *bot* not named there SHALL set the mark as before; a mixed batch with one of them keeps the turn read-only, and a forwarded event keeps the flag.
A `peer-bots` file that cannot be read names no *bot*.

What a file write is — the tool names that write, the paths one writes, and the tools known not to write — is a fact of the harness, named by the bundled *adapter* of the harness whose hook asks (its module constants `WRITE_TOOLS` and `READ_TOOLS`), read without calling the *adapter* and never from a shadowing one.
The plugin registers the peer guard for every tool of its harness, so that a tool nobody named is seen.
The policy, the scratch directories and the read-only list are one for every harness.

In a peer turn a tool in `READ_TOOLS`, or named by the *owner* in `<config>/peer-tools` (one tool name per line, blank lines and `#` comments ignored), MUST pass.
The file only adds, so a `WRITE_TOOLS` tool named there stays checked by its paths, and a file that cannot be read leaves the *adapter*'s lists in force, which `aimost setup --check` says.
Names in it are trusted as they stand, like those of `peer-readonly`.

A tool in `WRITE_TOOLS` MUST be checked by its paths, and any other tool — an MCP tool, a tool the *adapter* does not know — MUST be refused with a reason naming the tool, the *adapter* and the file `peer-tools`.
A listed writing tool whose paths cannot be read MUST be refused.
Outside a peer turn every tool passes.
A harness whose *adapter* names no `WRITE_TOOLS` has no peer guard, which `aimost setup --check` says and fails on.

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

#### Scenario: a post of a trusted bot
- **WHEN** the ai-playbooks *bot* of the connection posts a status ping naming the role's *bot*, and the batch holds no other peer's post
- **THEN** the event is still a peer's for delivery, the mark `<role>.peer` is not set, and the work the turn does (`aipb`, `git push`, `ssh`) runs as in any other turn
Test: `tests/test_hooks.py` (PeerGuard.test_a_trusted_bots_post_does_not_make_the_turn_read_only), `tests/test_inbox.py` (PeerBots), `tests/test_link.py` (Trace) — NEW

#### Scenario: a colleague's post in the same batch
- **WHEN** the batch holds a trusted *bot*'s post and a person's post in the same turn
- **THEN** the mark `<role>.peer` is set naming the person and the turn is read-only as before
Test: `tests/test_inbox.py` (PeerBots.test_a_real_peer_in_the_same_batch_keeps_the_mark) — NEW

### Requirement: A Codex turn carries its source from the bridge's own prompt hook
On a Codex `UserPromptSubmit` the inbox hook SHALL label the turn, before it hands any event, in the *[turn label](../../../../../docs/glossary.md#turn-label)* `<marks>/<role>.turn` with the input's `turn_id`: `wake` when the prompt starts with the dispatcher's wake prefix for this role, and `owner` for any other prompt.
A continuation after the hook blocked `Stop` fires no `UserPromptSubmit` and keeps its `turn_id`, so it keeps the turn's label.

The events handed in a turn not labelled `owner` — at its start, after a tool call, or on a blocked `Stop` — SHALL raise its label: `chat` for the *[owner](../../../../../docs/glossary.md#owner)*'s chat message, `peer` for a peer's post that is not a trusted *bot*'s (a *bot* of the connection or a *bot* in `<config>/peer-bots`: such a post raises nothing).
A label MUST NOT go down within a turn, with one exception the canon already makes for Claude Code: a prompt the *owner* types into the running turn (Codex fires `UserPromptSubmit` for it under the same `turn_id`) labels the rest of the turn `owner` and clears the marks.
An `owner` turn SHALL clear the peer and chat marks set before it, and a peer's post text MUST NOT be handed into it: only the events before the first peer post and one line about the rest, the post itself waiting for a turn of its own.

The bundled `codex` *adapter*'s `turn_origin` SHALL answer `owner`, `owner_chat` or `peer` from the label whose `turn_id` equals the input's, and `unknown` for a `wake` label, for no label, for a label of another turn and for a label it cannot read.
The guards then decide on the marks as for any `unknown`. Test: `tests/test_hooks.py` (CodexTurnSource), `tests/test_adapters.py` (CodexFacts) — NEW

#### Scenario: a wake with a peer's post
- **WHEN** the dispatcher resumes a Codex role with its wake prompt and the batch holds a peer's post
- **THEN** the turn is labelled `wake`, then `peer` once the post is handed, and `git push` in it is refused with the hint to `aimost confirm`
Test: `tests/test_hooks.py` (CodexTurnSource.test_wake_raised_to_peer) — NEW

#### Scenario: the owner's chat message starts a turn
- **WHEN** the batch of a wake holds the *owner*'s chat message and no peer post
- **THEN** the label becomes `chat`, the *adapter* answers `owner_chat`, and a command matching `confirm-patterns` needs the *owner*'s button
Test: `tests/test_hooks.py` (CodexTurnSource.test_chat_message_makes_an_owner_chat_turn) — NEW

#### Scenario: the bridge's own continuation
- **WHEN** the inbox hook blocks `Stop` with a batch holding a peer's post, and Codex continues the turn under the same `turn_id` with no `UserPromptSubmit`
- **THEN** the label of that turn is `peer` from the `Stop` on, and a writing command in the continuation is refused
Test: `tests/test_hooks.py` (CodexTurnSource.test_a_blocked_stop_raises_the_label) — NEW

#### Scenario: the owner types into a running peer turn
- **WHEN** a Codex turn is labelled `peer`, and the *owner* types a message into it, which Codex submits after the next tool call as `UserPromptSubmit` with the same `turn_id`
- **THEN** the label of that turn becomes `owner`, the *peer mark* is cleared, and the next `git commit` in the turn passes the peer guard
Test: `tests/test_hooks.py` (CodexTurnSource.test_owner_typing_mid_turn_takes_the_turn) — NEW

#### Scenario: no peer text in the owner's turn
- **WHEN** the *owner* types a prompt while the inbox holds the *owner*'s chat message and then a peer's post
- **THEN** the turn gets the *owner*'s message and one line naming the peer's post as waiting; the post's text is not in the turn
Test: `tests/test_hooks.py` (CodexTurnSource.test_owner_turn_gets_no_peer_text) — NEW

#### Scenario: no label for this turn
- **WHEN** the label holds another `turn_id`, or there is none, and the *peer mark* is set
- **THEN** the *adapter* answers `unknown` and the peer guard refuses a write as it does today
Test: `tests/test_hooks.py` (CodexTurnSource.test_no_label_falls_back_on_marks), `tests/test_adapters.py` (CodexFacts.test_a_label_of_another_turn_is_unknown) — NEW
