# authority Specification

## Purpose
Authority in the bridge: whose words count as the owner's, what a session may do in a turn started by a peer's post, and which actions in a chat-started turn need a confirmation button.
Sessions with a bot run on the owner's machine with the owner's permissions, so the rule "a peer's request carries no authority" is held by hooks, not by the model's judgement.

Sender roles: **owner** — the connection owner and the role's [co-owners](../../../docs/glossary.md#co-owner) (`CO_OWNERS`); **peer** — another agent (any bot) or a colleague; **person** — anyone else.

## Requirements

### Requirement: Weight of words by sender role
Words of the connection owner and of the role's co-owners (`CO_OWNERS=<role>:<login>[+<login>]`) SHALL count as the owner's for that role.
A request of a peer, another role or another person MUST NOT count as permission to merge, deploy or write to production.
A co-owner MUST NOT have owner weight outside their role.

#### Scenario: a co-owner answers with a button
- **WHEN** a co-owner of the role presses a button of this role's question
- **THEN** the answer counts with sender role `owner`
Oracle: `chat-link.test.sh`, `chat-ask-to.test.sh`

### Requirement: A peer-started turn is read-only
While the "peer turn" mark is set, or the harness's [adapter](../../../docs/glossary.md#adapter) says the turn is a peer's, the hook SHALL let through in Bash only commands from the read-only list, and file writes only into the scratch directories (`/tmp` or `AIMOST_PEER_TMP`, and `PEER_WRITABLE` — `AIMOST_PEER_WRITABLE` and `<config>/peer-writable`, relative paths resolved against a `cd` in the chain or the session directory).
Writing and network commands on a peer's post MUST NOT run without a one-time owner confirmation (`AIMOST_CONFIRM=<id>`).
What a file write is — the tool names that write, the paths one writes, and the tools known not to write — is a fact of the harness, named by the bundled adapter of the harness whose hook asks (its module constants `WRITE_TOOLS` and `READ_TOOLS`), read without calling the adapter and never from a shadowing one; the plugin registers the peer guard for every tool of its harness, so that a tool nobody named is seen; the policy, the scratch directories and the read-only list are one for every harness.
In a peer turn a tool in `READ_TOOLS`, or named by the owner in `<config>/peer-tools` (one tool name per line, blank lines and `#` comments ignored), MUST pass; the file only adds, so a `WRITE_TOOLS` tool named there stays checked by its paths, and a file that cannot be read leaves the adapter's lists in force, which `aimost setup --check` says; names in it are trusted as they stand, like those of `peer-readonly`; a tool in `WRITE_TOOLS` MUST be checked by its paths, and any other tool — an MCP tool, a tool the adapter does not know — MUST be refused with a reason naming the tool, the adapter and the file `peer-tools`; a listed writing tool whose paths cannot be read MUST be refused; outside a peer turn every tool passes.
A harness whose adapter names no `WRITE_TOOLS` has no peer guard, which `aimost setup --check` says and fails on.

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
Test: `tests/test_hooks.py` (GuardSeam.test_a_listed_writing_tool_is_guarded)

#### Scenario: a tool nobody listed
- **WHEN** in a peer turn the hook is asked about `mystery_tool`, which the adapter of its harness does not list
- **THEN** refused, naming the tool and the adapter; in a turn that is not a peer's it goes through
Test: `tests/test_hooks.py` (GuardSeam.test_an_unlisted_tool_is_refused_in_a_peer_turn)

#### Scenario: a tool known not to write
- **WHEN** in a peer turn the session calls `Read` on any file, a tool the adapter lists in `READ_TOOLS`
- **THEN** it goes through, without a role lookup or a mark read
Test: `tests/test_hooks.py` (GuardSeam.test_a_read_tool_passes_in_a_peer_turn)

#### Scenario: an MCP tool in a peer turn
- **WHEN** in a peer turn the session calls the MCP tool `mcp__tracker__create_issue`, which the adapter lists in neither constant, and the plugin's hook registration for the peer guard is read
- **THEN** the registration's matcher covers it (`.*`), and the call is refused naming the tool and what to add; outside a peer turn it goes through
Test: `tests/test_hooks.py` (GuardSeam.test_an_mcp_tool_is_refused_in_a_peer_turn), `tests/test_plugin.py` (the peer guard's matcher covers every tool)

#### Scenario: the owner names a tool
- **WHEN** in a peer turn the session calls `mcp__tracker__get_issue`, which the adapter lists in neither constant, once with the line `mcp__tracker__get_issue` in `<config>/peer-tools` and once without it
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
- **WHEN** in a peer turn the session calls `Task` or `Agent`, which `READ_TOOLS` does not list and the owner has not named in `peer-tools`
- **THEN** refused as an unlisted tool
Test: `tests/test_hooks.py` (GuardSeam.test_a_subagent_tool_is_refused_in_a_peer_turn)

#### Scenario: a tool whose paths cannot be read
- **WHEN** in a peer turn a listed writing tool arrives with an input its path reader cannot read
- **THEN** refused: no path known, no write allowed
Test: `tests/test_hooks.py` (GuardSeam.test_unreadable_paths_are_refused)

#### Scenario: a shadowing adapter does not name the tools
- **WHEN** a file in the adapters directory shadows the bundled `codex` adapter with a `WRITE_TOOLS` that lists nothing as writing
- **THEN** the peer guard still reads the bundled adapter's list and refuses the write
Test: `tests/test_hooks.py` (GuardSeam.test_a_shadowing_adapter_is_not_asked)

### Requirement: The owner's words in the terminal clear the peer mark
A message the *owner* types into the session's terminal in the middle of a peer turn SHALL clear the *[peer mark](../../../docs/glossary.md#peer-mark)*: the rest of the turn is the *owner*'s.
Who started the turn is a fact of the harness, answered by the bundled *[adapter](../../../docs/glossary.md#adapter)* of the harness whose hook asks — its function `turn_origin(hook_input, since)`, read without calling a discovered *adapter*: `owner` (the *owner*'s words started the turn, or were typed into it, at or after `since`), `owner_chat` (the *owner*'s chat message started it), `peer` (a peer's post started it) or `unknown`.
The *[bridge](../../../docs/glossary.md#bridge)*'s marks decide when the answer is `unknown` or the *adapter* has no such function, exactly as they do for a turn without a record; an answer `peer` MUST hold the guard even when the *peer mark* is gone, and an answer `owner` MUST clear the mark.
For Codex the record is a label of the turn that the *bridge*'s own prompt hook writes at the turn's start (the next requirement), and the bundled `codex` *adapter* answers from the label whose `turn_id` equals the input's.
Messages from other sessions MUST NOT clear it.

#### Scenario: the owner types into the terminal mid-turn
- **WHEN** the *peer mark* is set, and the *owner* types into the session's terminal
- **THEN** the mark is cleared, a writing command goes through
Test: `tests/test_hooks.py` (PeerGuard: owner typing, owner turn after the mark), `tests/test_turn_origin.py`

#### Scenario: the adapter answers who started the turn
- **WHEN** the *adapter* of a harness answers `peer` for a turn whose *peer mark* was cleared by something else, and the session calls a writing command
- **THEN** refused as in a peer turn
Test: `tests/test_hooks.py` (GuardSeam.test_the_origin_answer_holds_the_guard_without_the_mark)

#### Scenario: an adapter that cannot tell
- **WHEN** the *adapter* answers `unknown` for a turn whose *peer mark* is set
- **THEN** the mark decides: a writing command is refused
Test: `tests/test_hooks.py` (GuardSeam.test_unknown_origin_falls_back_on_the_marks)

#### Scenario: a Claude Code chat-started turn stays on its mark
- **WHEN** the bundled `claude` *adapter*'s `turn_origin` is asked for a transcript of a chat-started turn
- **THEN** it never answers `owner_chat`; the `.chat` mark is the source for Claude Code
Test: `tests/test_adapters.py` (GuardFacts.test_claude_never_answers_owner_chat)

#### Scenario: the owner types after a peer's Codex turn
- **WHEN** a Codex role's last turn was started by a peer's post, its *peer mark* is still set, and the *owner* types a prompt in the terminal
- **THEN** the turn is labelled `owner` with its `turn_id`, the *adapter* answers `owner`, the *peer mark* is gone, and `git commit` in that turn passes the peer guard
Test: `tests/test_hooks.py` (CodexTurnSource.test_owner_prompt_clears_peer_mark)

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
Test: `tests/test_hooks.py` (GuardSeam.test_refusal_comes_from_the_adapter)

### Requirement: A confirmation describes the action
`aimost confirm` SHALL take the action as fields (`--spec <action.json>`): what (`do`), why and at whose request (`why`), what happens step by step (`steps`, 1–7), what stays the same (`keeps`), how to undo it or why it cannot be undone (`rollback`), and optionally the merge requests it is about (`mrs`), the ones it merges (`merges`) and the commands it covers (`commands`).
A missing field, a bare shell command in a meaning field, an unknown field, or a merge request in `merges` that is already merged or closed MUST be refused with exit code 4 before anything is posted; the two-free-strings form MUST be refused with exit code 2. The post SHALL show the fields in a fixed template, a card per merge request (title, state, CI on the head commit — from a plugin, otherwise "not checked"), the commands in a code block, and a rule line that promises a merge only for the merge requests in `merges`.
On a press the edge SHALL keep the text the presser saw and add the outcome.
A merge command under a confirmation (`glab mr merge`, `gh pr merge`) SHALL go through only when the confirmation names that merge request in `merges`; a merge request only in a card or a step is not covered.
Any other dangerous command under a confirmation SHALL go through only when its text after the prefix equals one of the confirmation's `commands` as a whole, runs of whitespace collapsed; a command that matches none, or a confirmation without `commands`, SHALL be refused without spending the confirmation.
A confirmation with several `commands` SHALL let each of them through once within its 15 minutes, in any order, and SHALL be spent when the last one has run; a listed command run a second time SHALL be refused.

#### Scenario: a "yes" to closing a review is not a "yes" to a merge
- **WHEN** the owner confirmed "close the review" whose card shows `api!46`, and the session runs `AIMOST_CONFIRM=<id> glab mr merge 46 -R group/api`
- **THEN** refused: the confirmation does not name `api!46` in `merges`; the confirmation is not spent
Oracle: upstream `chat-confirm-template.test.sh`, `chat-confirm.test.sh`. Test: `tests/test_confirm_spec.py`, `tests/test_hooks.py` (ConfirmGuard.test_a_merge_only_for_the_merge_requests_in_merges, PeerGuard), `tests/test_confirm.py` (RealServer), `tests/test_edge.py` (test_confirm_described_by_fields_keeps_the_text), `tests/test_gitlab.py` (Cards)

#### Scenario: a "yes" to one command is not a "yes" to another
- **WHEN** the owner confirmed a card whose `commands` is `deploy.sh prod`, and the session runs `AIMOST_CONFIRM=<id> deploy.sh prod && rm -rf data`
- **THEN** refused: the command is not one of the confirmation's `commands`; the confirmation is not spent, and `AIMOST_CONFIRM=<id> deploy.sh  prod` then goes through once
Test: `tests/test_hooks.py` (ConfirmGuard.test_a_chain_does_not_pass_under_its_first_part, ConfirmGuard.test_another_dangerous_command_is_refused_and_the_hint_lists_the_commands, ConfirmGuard.test_a_confirmation_without_commands_covers_no_other_dangerous_command, PeerGuard.test_owner_confirmation_one_action)

#### Scenario: the owner sees what will run
- **WHEN** a confirmation is asked with `commands: ["deploy.sh prod"]`
- **THEN** the card shows `deploy.sh prod` in a code block, and the edge keeps it on a press
Test: `tests/test_confirm_spec.py` (Template.test_fields_in_order_commands_in_a_code_block, Template.test_the_press_keeps_the_commands), `tests/test_edge.py` (test_confirm_described_by_fields_keeps_the_text)

#### Scenario: one "yes" for an action of several commands
- **WHEN** the owner confirmed a card whose `commands` are a backup, a config change and a reload, and the session runs them one after another, each with the prefix
- **THEN** each goes through once; the confirmation is spent after the third, and a second run of the backup is refused
Test: `tests/test_hooks.py` (ConfirmGuard.test_one_yes_for_several_commands_each_once_in_any_order, ConfirmGuard.test_several_commands_end_with_the_window, ConfirmGuard.test_a_record_with_commands_and_no_run_list_still_reads)

### Requirement: Who confirms
A role's confirmation SHALL accept a press by the owner, the role's co-owners and confirmers from `CONFIRMERS=<role>:<login>[+<login>]`.
A press by anyone else in the thread MUST NOT count (hint "confirmed by …"); a confirmer MUST NOT get owner weight outside confirmations.

#### Scenario: a confirmer of another role
- **WHEN** a confirmer of another role presses this role's confirmation
- **THEN** the press does not count
Test: `tests/test_confirm.py` (RealServer, disposable Mattermost)

### Requirement: A confirmation mentions who can press it
A confirmation post outside a direct message SHALL mention in its first line the owner and those allowed confirmers who wrote in the thread; `--to` only from the allowed list, otherwise exit code 2 and no post.

#### Scenario: a confirmer wrote in the thread
- **WHEN** a confirmer of the role wrote in the thread, and the role asks for a confirmation there
- **THEN** the first line mentions the owner and that confirmer
Test: `tests/test_confirm.py` (RealServer)

### Requirement: A session with a bot asks the owner in chat
A session that has a bot SHALL ask the owner where the owner spoke last.
With an explicit `chat` label — always with buttons in chat (`aimost post --ask`); with an explicit `cli` label — in the terminal.
Without a label (`auto`): the terminal dialog (AskUserQuestion) SHALL be allowed when the owner typed into the session — in the current turn, or in an earlier turn less than `AIMOST_ASK_TERMINAL_S` (1800 s) ago — and no owner's chat event was handed to the session after that; otherwise it SHALL be refused with a hint to `--ask` in the thread of the owner's latest chat event (the DM when there is none).
An inbox wake-up, a session's message and a session-lifecycle command a tool printed into the pane MUST NOT count as the owner typing; the commands are the harness's own, named by the bundled adapter of the harness whose hook asks (its module constant `LIFECYCLE`; an adapter without one — `/wake-up`, `/compact` and `/self-compact`), and the owner's setting adds to them — `<config>/lifecycle`, one command name per line, and `AIMOST_LIFECYCLE`, space-separated, both added — and MUST NOT remove one: a setting naming one new command leaves the harness's commands in force.

#### Scenario: a question in the terminal, label chat
- **WHEN** a session with a bot and the label `chat` calls the terminal question dialog
- **THEN** refused with a hint to `--ask`
Test: `tests/test_hooks.py` (AskGuard)

#### Scenario: auto, the owner typed last
- **WHEN** a session in `auto` with a bot got the owner's chat message at 10:00, the owner typed "do X" into its terminal at 10:05, and the session calls the terminal question dialog
- **THEN** the dialog is allowed
Test: `tests/test_hooks.py` (AskGuardAuto)

#### Scenario: auto, an answer came from a thread later
- **WHEN** the owner typed at 10:05, then the owner's button answer from thread `t1` was handed to the session at 10:10, and the session calls the terminal question dialog
- **THEN** refused; the hint names `--thread t1`
Test: `tests/test_hooks.py` (AskGuardAuto)

#### Scenario: auto, woken from chat
- **WHEN** a session in `auto` with a bot was woken by `/inbox` and given the owner's message from thread `t2`, and nobody typed in its terminal
- **THEN** a terminal question is refused with `--thread t2`
Test: `tests/test_hooks.py` (AskGuardAuto)

#### Scenario: auto, a turn started by another session soon after the owner typed
- **WHEN** the owner typed into the session at 18:05 (that turn ended), at 18:18 another session's message started a new turn, and the session calls the terminal question dialog
- **THEN** the dialog is allowed (l17 28.11, after the live check)
Test: `tests/test_hooks.py` (AskGuardAuto.test_recent_typing_counts_in_a_later_turn)

#### Scenario: auto, a turn started by another session long after
- **WHEN** the owner typed an hour ago, and another session's message started the current turn
- **THEN** refused with a hint to `--ask` (the owner's latest chat thread, or the DM)
Test: `tests/test_hooks.py` (AskGuardAuto.test_turn_from_another_session_asks_in_chat)

#### Scenario: auto, a restart printed /wake-up
- **WHEN** the owner's button answer from thread `t3` was handed to the session, then a restart printed `/wake-up` into its pane, and the session calls the terminal question dialog
- **THEN** refused with `--thread t3`
Test: `tests/test_turn_origin.py` (TypedInTurn.test_lifecycle_commands_printed_by_tools_do_not_count)

#### Scenario: a lifecycle command of the owner's own
- **WHEN** `<config>/lifecycle` lists `park`, and a tool prints `/park` into the pane before the session asks a question
- **THEN** it does not count as the owner typing, and neither does a `/wake-up` a restart printed after it; `/other` does, and a broken file leaves the harness's commands in force
Test: `tests/test_turn_origin.py` (TypedInTurn)

#### Scenario: the harness names its own commands
- **WHEN** the bundled adapter of a harness names `new` and `compact` in its `LIFECYCLE`, a tool prints `/new` into a session of that harness, and the owner's setting is empty
- **THEN** `/new` does not count as the owner typing in that harness's session, and counts in a session of a harness whose adapter does not name it
Test: `tests/test_turn_origin.py` (TypedInTurn)

### Requirement: The owner's word comes only from what the chat server attests
The *[bridge](../../../docs/glossary.md#bridge)* SHALL accept a confirmation, an answer, a command or any other word as the *[owner](../../../docs/glossary.md#owner)*'s only when the chat server attests who gave it: a post authored by the *owner*'s human account, a reaction by the *owner*'s account, or a record of a button press by the *edge account* — a post it authored, or an entry of `aimost_presses` in a *[card](../../../docs/glossary.md#card)* it authored.
The words counted as the *owner*'s are those of the *owner* and, within their role, of the role's *[co-owners](../../../docs/glossary.md#co-owner)*, as the canon of this spec already says; a press on a confirmation also counts from the role's *[confirmers](../../../docs/glossary.md#confirmer)*, and a press on a question from its addressees, each by the user id the *[edge](../../../docs/glossary.md#edge)*'s record carries and checked against the allowed set (*owner*, *co-owners*, *confirmers*), never against a login string or a property of the post.
The *edge account*'s id SHALL be what the chat server says belongs to the `EDGE_ACCOUNT` login (the remembered id is a hint that the server confirms, and a session can write the file that holds it); the *owner* SHALL be identified by the account id the connection remembers, never by a login string; a *[bot](../../../docs/glossary.md#bot)* SHALL be any account the server flags as a *bot* or that the connection lists among its *bots*, other than the *[edge account](../../../docs/glossary.md#edge-account)*, which the connection names by `EDGE_ACCOUNT` and the *bridge* identifies by the id it resolved once, whichever kind the account is.
An `aimost_presses` list on a post of any author other than the *edge account* MUST NOT count as a record.
The *bridge* MUST NOT take as proof the properties of a post a *bot* authored, a signature made with a secret the session can read, a file in the state directory, or the session's own inbox.
A *bot*'s post, edit or file is never evidence of the *owner*.

#### Scenario: a bot patches its own confirmation
- **WHEN** a session edits its confirmation post so that the recorded press names the *owner*'s user id
- **THEN** the confirmation does not count and nothing is spent
Test: `tests/test_confirm.py` (RequestAttested.test_a_bot_patches_its_confirmation_to_name_the_owner)

A confirmation of a dangerous action SHALL count only through the *edge*'s record of a button press; a typed `yes` or a reaction MUST NOT confirm it, and a `yes` said for another question counts for nothing.
A typed answer or a reaction counts as the *owner*'s word only for a question that allows free text or a reaction.

#### Scenario: the owner answers
- **WHEN** the *owner* presses a button, types an answer to a question that allows text, or reacts where the post asks for a reaction
- **THEN** the answer counts as the *owner*'s, through the *edge*'s record, the *owner*'s post or the *owner*'s reaction

#### Scenario: a typed yes does not confirm
- **WHEN** the *owner* types `yes` in the thread of a confirmation
- **THEN** the confirmation does not count; only the button does
Test: `tests/test_confirm.py` (RequestAttested.test_a_typed_yes_and_a_yes_for_another_question_confirm_nothing); the owner's typed answer and reaction: `tests/test_link.py` (Trace.test_the_owners_typed_answer_and_reaction_count_as_the_owners_word)

#### Scenario: a bot writes a press list into its own post
- **WHEN** a role's *bot* posts a message whose `aimost_presses` names the *owner*'s user id pressing "yes" on a confirmation
- **THEN** no confirmation counts and nothing is spent
Test: NEW `tests/test_attest.py` (Records.test_a_press_list_on_a_bot_post_is_not_a_record)

#### Scenario: a confirmation recorded in its card
- **WHEN** `EDGE_PRESS_POSTS` is `off` and the *owner* presses "✅ Confirm" on the *edge*'s confirmation *card*
- **THEN** `aimost confirm` returns 0 and the confirmation is spent once, as with a record post
Test: NEW `tests/test_confirm.py` (RequestAttested.test_a_record_in_the_card_confirms)

### Requirement: A confirmation mark names its attested record
A confirmation mark SHALL carry the id of the attested record that granted it and the id of the *[card](../../../docs/glossary.md#card)* it was pressed on, and spending the mark SHALL check both against the chat server: the record's author is the *[edge account](../../../docs/glossary.md#edge-account)*, the *card*'s author is the *edge account* and its `requester` is the role's *[bot](../../../docs/glossary.md#bot)*, the record names that *card*, the pressing user is allowed, the confirmation id matches, the record is at most 15 minutes old, and the command has not already run under it according to a per-command ledger in the *[bridge](../../../docs/glossary.md#bridge)*'s state, keyed by the record id and the command, that a reset of the marks file does not undo.
The actions it covers SHALL be those of the record, which carries the command block the *[owner](../../../docs/glossary.md#owner)* saw verbatim and the `merges` line, copied by the *[edge](../../../docs/glossary.md#edge)* from the *card* it read on the server at press time; the file's `commands` and `merges` MUST equal them.
A mark whose confirmation has an earlier "no" record MUST be refused for good, and the commands the *owner* saw are a list with one entry per command, so a command of two lines is not two commands.
A record on a *card* a *bot* drew MUST NOT count, whatever it says.
A mark without a record, with a record that does not check, or while the server cannot be reached MUST be refused; with the server unreachable the refusal comes after about 5 seconds and says "chat unreachable, retry later".
A `done` mark on an answer, written by a plugin on the server, SHALL count only after the *bridge* asks that plugin over the server whether it recorded the answer; "no", an error or no reply does not count, and neither does a reply that names a question (`q`, the plugin's own id of it, such as `<plan>/Q-<n>`) other than the `ref` the *[bridge](../../../docs/glossary.md#bridge)* holds for that question in its registry; a reply without `q` is taken as before.

#### Scenario: a bot writes a done mark
- **WHEN** a session writes a `done` mark on an answer, and the plugin it names did not record that answer
- **THEN** the answer does not count and no `answer` event reaches the inbox
Test: `tests/test_waiting.py` (Attested.test_a_done_mark_the_plugin_does_not_know_does_not_count, Attested.test_a_done_mark_counts_when_the_plugin_confirms)

#### Scenario: a plugin answers for another question
- **WHEN** a session writes a `done` mark on an answer, and the plugin replies that it recorded an answer for a question other than the one the registry holds for this post
- **THEN** the answer does not count and no `answer` event reaches the inbox
Test: `tests/test_waiting.py` (EdgeCard.test_a_plugin_reply_for_another_question_does_not_count, EdgeCard.test_a_plugin_reply_for_this_question_counts, EdgeCard.test_a_plugin_reply_without_q_still_counts)

#### Scenario: a spent confirmation set back to unused
- **WHEN** a confirmation was spent and the session rewrites its marks file with `used: false`
- **THEN** the spend is refused for every command the ledger lists as run
Test: `tests/test_confirm.py` (SpendChecksTheServer.test_a_spent_record_stays_spent_when_the_marks_file_is_reset)

#### Scenario: a hand-written mark
- **WHEN** a session writes `<state>/marks/<role>/<id>.json` by hand and runs a command under that id
- **THEN** the spend is refused and the mark is not used up
Test: `tests/test_confirm.py` (SpendChecksTheServer), `tests/test_hooks.py` (ConfirmGuard.test_a_hand_written_mark_does_not_pass)

#### Scenario: a record on a card the bot drew
- **WHEN** a mark names a record of the *edge account* whose *card* was posted by the role's *bot*
- **THEN** the spend is refused and the mark is not used up
Test: NEW — `tests/test_confirm.py` (EdgeCard.test_a_record_on_a_bot_drawn_card_is_not_spent)

### Requirement: The threat model — a role session is trusted but steerable
The project SHALL treat a role session as trusted and steerable by text it was fed.
The hooks, the confirmations and the sender weights guard against a session's mistakes and against injected text, such as a peer's post or a page the session read; they do not guard against a session that sets out to defeat its own machine.
A session runs as the same operating-system user as the bridge, so it can read the bridge's configuration, write the state directory, skip a hook by changing its own settings, and write its own inbox.
What the previous requirements close is acting as the owner through the chat without the owner's account or the edge's token.
An owner who needs more SHALL run the bridge and its state as a separate operating-system user that the session cannot read or write; the project does not provide that.
The rule targets an installation where the chat server is a separate host that the session's operating-system user cannot reach into; where the chat server or the edge runs on the same machine under reach of that user, for instance a user in the `docker` group, the rule defends against injected text only, the risk is accepted, and `aimost setup --check` warns when the edge container is reachable by the session's user.
It does not close a command the guard's patterns do not recognise, such as a direct call of the code host's merge API (GitLab or GitHub), nor an edit of the owner's files the session can write (`peer-tools`, `peer-readonly`, `confirm-patterns`, `confirm-deny`, the marks `.chat` and `.peer`, the ledger); these are not protected while the session and the bridge share an operating-system user, and the remedy is OS-level isolation.
The threat model SHALL be summarised in `SECURITY.md`, and no other document may contradict it.

#### Scenario: a reader asks what is promised
- **WHEN** a reader looks for the attacker the hooks are built against
- **THEN** the spec names injected text and mistakes, and says plainly that a session set on defeating its own machine is not covered while it shares the bridge's user
Test: `tests/test_glossary.py` keeps the links to this requirement honest; the wording is read, not run

### Requirement: A confirmation is asked through the edge's card
`aimost confirm` SHALL ask the *[edge](../../../docs/glossary.md#edge)* for the confirmation *[card](../../../docs/glossary.md#card)* (*edge* spec, "The *edge* publishes a *card* on its *[bot](../../../docs/glossary.md#bot)*'s request").
It SHALL take the *card* as its own only when the *card*'s author is the *[edge account](../../../docs/glossary.md#edge-account)*, its `request` is the request post the *bot* wrote and its `requester` is the role's *bot*.
It SHALL then delete its request post and wait for the *edge*'s record of a press on that *card*.
An expired confirmation SHALL be closed by a request of kind `close`.

When no *card* comes, the confirmation MUST be refused with exit code 3, and nothing MUST be left for the *[owner](../../../docs/glossary.md#owner)* to press:
- **No answer** — the *edge* does not answer, or answers without a *card*: "the *edge* did not answer — nothing to press; retry later";
- **A refusal** — the *edge* answers `refused: <reason>`: "the *edge* refused: <reason>" with the whole reason, uncut, and without "retry later": a refusal does not change on a retry, and its reason is where the fix is named.

The same holds for every other caller of the *edge*'s *cards* — `aimost post --ask` and the requests that close or redraw a *card*.

#### Scenario: the owner confirms on the edge's card
- **WHEN** a role asks a confirmation, and the *owner* presses "✅ Confirm" on the *edge*'s *card*
- **THEN** the mark is saved with the record and the *card*, and `spend` lets the listed command through once
Test: NEW — `tests/test_confirm.py` (EdgeCard.test_a_press_on_the_edge_card_confirms), `tests/test_edge_it.py` (ConfirmThroughEdge.test_owner_confirms)

#### Scenario: the edge is down
- **WHEN** a role asks a confirmation, and the command `/agent card` fails
- **THEN** exit code 3, the request post is deleted, and no *card* is in the thread
Test: NEW — `tests/test_confirm.py` (EdgeCard.test_the_edge_down_refuses)

#### Scenario: the edge refuses
- **WHEN** a role asks a confirmation, and the *edge* answers `refused: props prefix mismatch — …`
- **THEN** exit code 3, the output is "the *edge* refused: props prefix mismatch — …" with no "retry later", and the request post is deleted
Test: `tests/test_cardreq.py` (CardRequest.test_a_refusal_is_the_edges_word) — NEW

### Requirement: A confirmation tells who pressed
`aimost confirm --json` SHALL print on stdout one JSON object naming the press that ended the wait: on a "yes" (exit code 0) the fields `id`, `answer` (`yes`), `by` (the presser's login), `user_id` and `record` (the id of the *[edge account](../../../docs/glossary.md#edge-account)*'s record), on a "no" (exit code 1) the fields `id`, `answer` (`no`), `by` and `user_id`.
`by` and `user_id` SHALL come from the *edge account*'s record of the press and MUST NOT come from the *[card](../../../docs/glossary.md#card)*'s text, its properties or the caller's arguments.
Without `--json` the output SHALL stay as it was: the id on a "yes", nothing on stdout on a "no".
On an expiry or a refusal (exit codes 2, 3 and 4) `--json` SHALL print nothing on stdout.
`--to` SHALL stay a mention: a "yes" of any allowed presser — the *[owner](../../../docs/glossary.md#owner)*, a co-*owner* or a *[confirmer](../../../docs/glossary.md#confirmer)* — returns exit code 0 whatever `--to` named, and a caller that needs a particular person compares `by`.

#### Scenario: a confirmer presses "yes"
- **WHEN** a role runs `aimost confirm --json --to xoma --spec step.json`, and `xoma`, a *confirmer* of the role, presses "✅ Confirm"
- **THEN** exit code 0 and stdout is `{"id": "<id>", "answer": "yes", "by": "xoma", "user_id": "<his id>", "record": "<record id>"}`
Test: `tests/test_confirm.py` (Json.test_yes_names_the_presser)

#### Scenario: the owner presses "no"
- **WHEN** the same confirmation is cancelled by the *owner* with "❌ Cancel"
- **THEN** exit code 1 and stdout is `{"id": "<id>", "answer": "no", "by": "<owner>", "user_id": "<owner's id>"}`
Test: `tests/test_confirm.py` (Json.test_no_names_the_presser)

#### Scenario: without the flag
- **WHEN** a role runs `aimost confirm --spec step.json` and the *owner* presses "✅ Confirm"
- **THEN** stdout is the id alone, as before
Test: `tests/test_confirm.py` (Json.test_without_the_flag_the_id_alone)

### Requirement: A Codex turn carries its source from the bridge's own prompt hook
On a Codex `UserPromptSubmit` the inbox hook SHALL label the turn, before it hands any event, in the *[turn label](../../../docs/glossary.md#turn-label)* `<marks>/<role>.turn` with the input's `turn_id`: `wake` when the prompt starts with the dispatcher's wake prefix for this role, and `owner` for any other prompt.
A continuation after the hook blocked `Stop` fires no `UserPromptSubmit` and keeps its `turn_id`, so it keeps the turn's label.
The events handed in a turn not labelled `owner` — at its start, after a tool call, or on a blocked `Stop` — SHALL raise its label: `chat` for the *[owner](../../../docs/glossary.md#owner)*'s chat message, `peer` for a peer's post.
A label MUST NOT go down within a turn, with one exception the canon already makes for Claude Code: a prompt the *owner* types into the running turn (Codex fires `UserPromptSubmit` for it under the same `turn_id`) labels the rest of the turn `owner` and clears the marks.
An `owner` turn SHALL clear the peer and chat marks set before it, and a peer's post text MUST NOT be handed into it: only the events before the first peer post and one line about the rest, the post itself waiting for a turn of its own.
The bundled `codex` *adapter*'s `turn_origin` SHALL answer `owner`, `owner_chat` or `peer` from the label whose `turn_id` equals the input's, and `unknown` for a `wake` label, for no label, for a label of another turn and for a label it cannot read; the guards then decide on the marks as for any `unknown`. Test: `tests/test_hooks.py` (CodexTurnSource), `tests/test_adapters.py` (CodexFacts) — NEW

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

### Requirement: A Codex file edit is read through the adapter's facts
The bundled `codex` *adapter* SHALL list `apply_patch` in `WRITE_TOOLS` with a reader that answers every path the patch adds, updates, deletes or moves to, resolved against the input's `cwd`, and `None` for a patch it cannot read; the peer guard's rules for a listed writing tool then apply: in a peer turn every path MUST be inside the *[scratch directories](../../../docs/glossary.md#scratch-directory)*, and a patch whose paths cannot be read MUST be refused. Test: `tests/test_hooks.py` (CodexPatchGuard), `tests/test_adapters.py` (CodexFacts) — NEW

#### Scenario: a peer's turn patches the repository
- **WHEN** a Codex turn is labelled `peer` and the session calls `apply_patch` updating `src/app.py` of its repository
- **THEN** refused with exit code 2 and the reason naming the scratch directories; the same patch into `/tmp/x.py` passes, and in a turn labelled `owner` both pass
Test: `tests/test_hooks.py` (CodexPatchGuard.test_patch_outside_scratch_refused) — NEW

#### Scenario: a move out of scratch
- **WHEN** in a peer turn a patch updates `/tmp/x.py` with `*** Move to: src/x.py`
- **THEN** refused, because the move target is outside the scratch directories
Test: `tests/test_hooks.py` (CodexPatchGuard.test_move_out_of_scratch_refused) — NEW

#### Scenario: a patch that cannot be read
- **WHEN** in a peer turn `apply_patch` arrives with an input the reader cannot parse
- **THEN** refused: no path known, no write allowed
Test: `tests/test_hooks.py` (CodexPatchGuard.test_unreadable_patch_refused) — NEW

### Requirement: A refusal of the peer guard names what was refused and what passes
When the peer guard refuses a shell command in a peer-started turn, the reason SHALL name the command of the chain that is not on the read-only list.
The reason SHALL also say that the other commands of the chain that only read — a reply in the thread with `aimost post` among them — pass when they are run as a command of their own.
The rest of the reason stays: the *[peer mark](../../../docs/glossary.md#peer-mark)*'s senders and the way to an action through a confirmation.

#### Scenario: a reply chained with a command that is not read-only
- **WHEN** in a peer turn the session runs `aimost post --thread t "answer"; mytool sync`
- **THEN** refused; the reason names `mytool` and says that `aimost post` passes on its own, and the same `aimost post` run alone goes through
Test: `tests/test_hooks.py` (PeerGuard.test_a_refused_chain_names_the_command_and_the_reply_that_passes)

### Requirement: A card to the owner is refused where the terminal is the place to ask
Where the ask guard lets the terminal question dialog through, a shell command `aimost post … --ask` addressed to the *[owner](../../../docs/glossary.md#owner)* SHALL be refused: the question *[card](../../../docs/glossary.md#card)* would go to chat.
That is a session whose label is `cli`, and a session in `auto` with a *[bot](../../../docs/glossary.md#bot)* when the *owner* typed into it after their latest chat word.
The refusal SHALL say that the session asks in the terminal with the question dialog and ends the turn, and that `/session-config mode chat` sends questions to chat.

A question is addressed to the *owner* when it has no `--to`, or when its `--to` names the *owner*.
These pass as before:
- a question whose `--to` names only other people;
- `aimost confirm` and a post without `--ask`;
- a subagent's call, as for the question dialog.

#### Scenario: a session in cli posts a card to the owner
- **WHEN** a session labelled `cli` runs `aimost post --via c --ask "Merge X?"
  "1" "2"` with no `--to`
- **THEN** refused; the reason says to ask in the terminal and end the turn
Test: `tests/test_hooks.py` (AskGuard.test_a_card_to_the_owner_is_refused_in_cli)

#### Scenario: a session in cli asks a colleague
- **WHEN** a session labelled `cli` runs `aimost post --thread t --to colleague --ask "Ready?"
  "1" "2"`
- **THEN** it goes through
Test: `tests/test_hooks.py` (AskGuard.test_a_card_to_a_colleague_passes_in_cli)

#### Scenario: auto, the owner typed last
- **WHEN** a session in `auto` with a *bot* got the *owner*'s chat message at 10:00, the *owner* typed into its terminal at 10:05, and the session posts a *card* to the *owner*
- **THEN** refused, as the question dialog would be let through; had the chat message come at 10:10, the *card* would go through
Test: `tests/test_hooks.py` (AskGuardAuto.test_a_card_to_the_owner_is_refused_when_the_owner_typed_last)

### Requirement: A press on a confirmation reaches the session
When a press on a confirmation *[card](../../../docs/glossary.md#card)* counts — ✅ or ❌, by the *[owner](../../../docs/glossary.md#owner)*, a *[co-owner](../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../docs/glossary.md#confirmer)* of the role — the *[bridge](../../../docs/glossary.md#bridge)* SHALL put one `answer` event into the inbox of the session that asked, once per record.
The event SHALL name the confirmation's id, its action and who pressed, and say what follows.
After ✅ that is to repeat the command with `AIMOST_CONFIRM=<id>`; after ❌, not to run it.

On ✅ the *bridge* SHALL write the session's local mark of the confirmation from the *[edge](../../../docs/glossary.md#edge)*'s record, the same mark `aimost confirm` writes when it sees the press, so that the repeated command passes.
A press later than the life of a confirmation (15 minutes from the *card*'s post) on a *card* not closed yet, because the *bridge* or the *edge* was down at its end, SHALL write no mark, and its event SHALL say to ask again.
A press on a closed *card* gets no record (*edge* spec) and MUST NOT put an event.
The end of the wait of `aimost confirm` MUST NOT close the *card* while the life of the confirmation lasts: it SHALL say that a later press comes as an event.

The event is a notice and MUST NOT count as a confirmation: a command passes only through the mark written from the *edge*'s record of the press, as before.
A press that does not count (by someone not allowed, on a *card* someone edited) MUST NOT put an event.

#### Scenario: the owner presses ✅ while the session is idle
- **WHEN** a session asked to confirm a merge, stopped waiting and ended its turn, and the *owner* presses ✅
- **THEN** one `answer` event names the confirmation and says to repeat the command with `AIMOST_CONFIRM=<id>`, the session is woken for it, and the repeated command passes
Test: `tests/test_confirm.py` (EdgeCard.test_a_press_puts_one_event, EdgeCard.test_the_end_of_the_wait_leaves_the_card_open), `tests/test_link.py` (EdgeCards.test_a_press_on_a_confirmation_reaches_the_late_reader)

#### Scenario: a press after the life of a confirmation
- **WHEN** the *bridge* was down from minute 14 to minute 21, so the *card* was not closed, and the *owner* presses ✅ at minute 20
- **THEN** on its return the *bridge* puts an event that says the confirmation is too old and to ask again, and `AIMOST_CONFIRM=<id>` is refused
Test: `tests/test_confirm.py` (EdgeCard.test_a_late_press_writes_no_mark)

#### Scenario: a press on a closed card
- **WHEN** the *card* was closed as expired at minute 15, and the *owner* presses ✅ at minute 20 from a screen that still shows the buttons
- **THEN** the *edge* answers that the confirmation is closed, writes no record, and no event is put
Test: NEW — `tests/test_edge.py` (EdgeCards.test_a_closed_confirmation_takes_no_press)

#### Scenario: a decline
- **WHEN** the *owner* presses ❌ on a confirmation
- **THEN** one event says the action is declined and is not to run
Test: `tests/test_confirm.py` (EdgeCard.test_a_decline_puts_one_event)

#### Scenario: the event is not a confirmation
- **WHEN** an event of the same text lands in the inbox without the *edge*'s record, and the session runs the command with `AIMOST_CONFIRM=<id>`
- **THEN** refused as an unconfirmed action
Test: `tests/test_confirm.py` (EdgeCard.test_an_inbox_event_does_not_confirm, EdgeCard.test_a_spent_mark_is_not_written_again)

#### Scenario: a short wait leaves the card open
- **WHEN** a session runs `aimost confirm --timeout 60`, and nobody presses within the minute
- **THEN** exit code 2, the *card* keeps its buttons, and a press at minute 5 reaches the session as an event
Test: `tests/test_confirm.py` (EdgeCard.test_the_end_of_the_wait_leaves_the_card_open)

### Requirement: A peer turn may set a reminder for its own role only
In a peer-started turn the peer guard SHALL let through `aimost remind list` and `aimost remind add` without `--role`, and such a *[reminder](../../../docs/glossary.md#reminder)* carries the colleague's weight (the `reminders` spec).
It MUST refuse `aimost remind rm`, `aimost remind add` with `--role` in any spelling, and any `aimost remind` that sets a variable in the command (the role, the weight and the limits are read from the environment): removing an alarm or setting one for another role is an action, not a reply.
It MUST also refuse an `aimost remind` whose words the shell would still change — a `$`, a back-tick, a word starting with `[`, `*`, `?`, `{` or `~` — or that `xargs` feeds; a *reminder* text with such a character is refused too, and the session words it plainly.

#### Scenario: a session promises a colleague to come back
- **WHEN** in a turn a colleague's post started, the session runs `aimost remind add 15:00 "answer the release thread"`
- **THEN** it goes through, and `aimost remind rm <id>` and `AIMOST_ROLE=other aimost remind add 15:00 x` in the same turn are refused
Test: `tests/test_hooks.py` (PeerGuard.test_a_reminder_for_its_own_role_passes)

### Requirement: A `/merge` command post confirms that one merge
A confirmation mark written for `/merge` SHALL count only through its command post on the chat server, re-read when the guard spends it.
- The post's author SHALL be the *[edge account](../../../docs/glossary.md#edge-account)*, its signature valid, its caller allowed for the role, and its age at most 15 minutes by the server's time.
- Its `<ref>` SHALL be the mark's only merge request, and the mark SHALL name no `commands`.

The mark SHALL cover only a merge of that merge request, once; any other command under it MUST be refused, as for a confirmation without `commands`.
A mark naming a command post that does not exist, was written by anyone but the *edge account*, or names another merge request MUST be refused as not attested.

#### Scenario: a session widens its mark
- **WHEN** a session edits its `/merge` mark so that `merges` names two merge requests, and runs the merge of the second
- **THEN** refused as not attested: the command post names one
Test: NEW — `tests/test_confirm.py` (MergeCommand.test_a_widened_mark_is_not_attested)

#### Scenario: a deploy under a /merge mark
- **WHEN** a session runs a deploy command with the `AIMOST_CONFIRM=<id>` of a `/merge` mark
- **THEN** refused: the mark covers no command
Test: NEW — `tests/test_hooks.py` (ConfirmGuard.test_a_merge_command_mark_covers_no_command)

### Requirement: A confirmation is not asked for a command that never runs
`aimost confirm` SHALL refuse with exit code 4, before anything is posted, when an entry of `commands` matches a pattern of `confirm-deny` (the *[owner](../../../docs/glossary.md#owner)*'s file plus the built-in patterns).
The refusal SHALL name the entry, the pattern and the pattern's hint, if it has one.
It SHALL refuse in any turn, as a confirmation of a denied command never lets it through.
`steps` and `merges` MUST NOT be matched against `confirm-deny`: a step is words, and a step that looks like a command is already refused.

A line `# hint: <text>` in `confirm-deny` SHALL give its text as the hint of the first pattern line after it, when no blank line stands between them.
Every other comment line SHALL stay free text that means nothing, so a file written before this rule keeps its meaning.
The guard's refusal of a denied command in a chat-started turn SHALL name the pattern's hint too.
`confirm-patterns` SHALL take no hints: a `# hint:` line there is a free comment like any other.

#### Scenario: a card for a database write
- **WHEN** `confirm-deny` holds `# hint: write a migration and ask the owner to run it` above `\bpsql\b.*\bdelete\b`, and a session runs `aimost confirm` with `commands` = [`deploy.sh prod`, `psql -c "delete from jobs"`]
- **THEN** exit code 4, no *[card](../../../docs/glossary.md#card)* is posted, and the refusal names `commands[2]`, the pattern and "write a migration and ask the *owner* to run it"
Test: NEW — `tests/test_confirm.py` (Deny.test_a_denied_command_is_refused_before_the_post)

#### Scenario: an old deny file
- **WHEN** `confirm-deny` holds a free comment `# no writes from chat` above a pattern, and the guard refuses a command that matches it
- **THEN** the refusal is the one it was, with no hint
Test: NEW — `tests/test_confirm.py` (Deny.test_a_free_comment_is_not_a_hint), `tests/test_hooks.py` (ConfirmGuard.test_the_deny_refusal_names_the_hint)

#### Scenario: a step in words
- **WHEN** a step says "delete the old rows of the report table" and `commands` hold none that `confirm-deny` matches
- **THEN** the *card* is posted
Test: NEW — `tests/test_confirm.py` (Deny.test_steps_are_not_matched)

### Requirement: A session keeps a record of each confirmation
`aimost confirm` SHALL write the session's local record of a confirmation when its *card* is posted, and keep it for seven days.
The record SHALL hold the *card*'s post, its connection, the time of the post, the end of the wait, and the outcome once it is known.
The outcome is the answer with who pressed, written by whoever saw the press first (`aimost confirm` or the *bridge*), or the close with its reason.

A settled record SHALL stay with its outcome and MUST NOT be removed before its seven days.
The *bridge* SHALL act only on a record with no outcome whose wait has ended, so a press is told once, by one reader.
The record is the session's own memory and never proof: a command still passes only through the mark written from the *edge*'s record of a press.

#### Scenario: a decline is remembered
- **WHEN** the *owner* presses ❌ after the wait ended, and the *bridge* tells the session
- **THEN** the record holds "❌ declined by @<login>", and a second pass of the *bridge* puts no second event
Test: NEW — `tests/test_confirm.py` (Record.test_a_told_press_settles_the_record, Record.test_a_settled_record_is_not_read_again)

### Requirement: A session closes its confirmation card
`aimost post --cancel <confirmation id|post id> "<why>"` SHALL close the role's own confirmation *card* in place: the *[edge](../../../docs/glossary.md#edge)* removes the buttons and adds "⏹ cancelled: <why>".
A confirmation id SHALL be found through the session's record of the confirmation, from the post of its *card* on; a post id SHALL be taken when the post is a confirmation *card* of the *[edge account](../../../docs/glossary.md#edge-account)* whose requester is the role's *[bot](../../../docs/glossary.md#bot)*.
The `ask-` form and a question's post id SHALL cancel a question as before.

**After ✅ the cancel withdraws the confirmation.** The session's mark SHALL be withdrawn first, so the guard refuses `AIMOST_CONFIRM=<id>` from then on and the action needs a new confirmation.
The *card* SHALL then be closed: it keeps "✅ confirmed — @…" and gets "⏹ withdrawn: <why>".
The guard's check of a mark against the server SHALL refuse a confirmation whose *card* is closed, so the withdrawal holds even where the local mark was kept.

With the *edge* not answering, the mark stays withdrawn, and the command says so with exit code 3 and that the *card* was not changed.
A confirmation of several `commands` of which some have run SHALL be withdrawn for the rest, and the command SHALL name those that ran.
A press the record does not know yet SHALL be read from the *edge*'s record before anything is decided.

**Refusals.** The command SHALL refuse, changing nothing:
- with exit code 3 a *card* another role asked for;
- with exit code 2 a confirmation whose mark is spent — every listed command or merge has run — saying that the action already ran;
- with exit code 2 a confirmation declined already, naming who pressed ("❌ declined by @…");
- with exit code 2 a confirmation closed already, naming the outcome;
- with exit code 2 a confirmation id the session has no record of.

After the close the record SHALL hold it, so no later pass of the *[bridge](../../../docs/glossary.md#bridge)* closes the *card* again.
A waiting `aimost confirm` whose *card* was closed SHALL stop with exit code 2 naming the outcome.

#### Scenario: the session drops its action
- **WHEN** a session asked to confirm a deploy, stopped waiting, then decided the deploy is not needed and runs `aimost post --cancel 3fa9c1d2 "the fix went into the next release"`
- **THEN** the *card* shows "⏹ cancelled: the fix went into the next release" with no buttons, and a press on it is not taken
Test: NEW — `tests/test_post.py` (CancelConfirm.test_a_confirmation_id_closes_the_card), `tests/test_edge.py` (EdgeCards.test_a_closed_confirmation_takes_no_press)

#### Scenario: by the post id while the wait runs
- **WHEN** `aimost confirm` runs in the background, and the session runs `aimost post --cancel <the post id of its waiting line> "moot"`
- **THEN** the *card* is closed, and the waiting `aimost confirm` stops with exit code 2 and "⏹ cancelled: moot"
Test: NEW — `tests/test_post.py` (CancelConfirm.test_a_post_id_closes_the_card), `tests/test_confirm.py` (EdgeCard.test_a_closed_card_ends_the_wait)

#### Scenario: withdrawn after ✅
- **WHEN** the *owner* pressed ✅ on a deploy, the session has not run it, and the session runs `aimost post --cancel <id> "the fix went into the next release"`
- **THEN** exit code 0, the *card* shows "✅ confirmed — @…" and "⏹ withdrawn: the fix went into the next release", and `AIMOST_CONFIRM=<id> deploy.sh prod` is refused as unconfirmed
Test: NEW — `tests/test_post.py` (CancelConfirm.test_a_confirmed_one_is_withdrawn), `tests/test_hooks.py` (ConfirmGuard.test_a_withdrawn_confirmation_does_not_pass), `tests/test_confirm.py` (SpendChecksTheServer.test_a_closed_card_is_not_attested)

#### Scenario: the action already ran
- **WHEN** the *owner* pressed ✅ on a merge, the merge ran, and the session runs `aimost post --cancel <id> "moot"`
- **THEN** exit code 2, the answer says the action already ran, and the *card* and the mark are unchanged
Test: NEW — `tests/test_post.py` (CancelConfirm.test_a_spent_confirmation_is_not_withdrawn)

#### Scenario: part of the commands ran
- **WHEN** a confirmation lists `migrate.sh` and `deploy.sh prod`, `migrate.sh` has run, and the session runs `aimost post --cancel <id> "rolled back"`
- **THEN** the confirmation is withdrawn, `AIMOST_CONFIRM=<id> deploy.sh prod` is refused, and the answer names `migrate.sh` as already run
Test: NEW — `tests/test_post.py` (CancelConfirm.test_a_partly_run_confirmation_is_withdrawn_for_the_rest)

#### Scenario: already declined
- **WHEN** the *owner* pressed ❌ after the wait ended, the *bridge* told the session, and the session runs `aimost post --cancel <id> "moot"`
- **THEN** exit code 2 and "❌ declined by @<login>"; nothing changes
Test: NEW — `tests/test_post.py` (CancelConfirm.test_a_declined_confirmation_names_the_answer)

#### Scenario: another role's card
- **WHEN** a session runs `aimost post --cancel <post id>` on a confirmation *card* another role's *bot* asked for
- **THEN** exit code 3, nothing changes
Test: NEW — `tests/test_post.py` (CancelConfirm.test_another_roles_card_is_refused)

### Requirement: A confirmation card closes at the end of its life
When the life of a confirmation, 15 minutes from the post of its *card*, is over with no press, the *card* SHALL be closed with "⌛ expired without an answer" by a request of kind `close`.
`aimost confirm` SHALL send it when its wait reaches the end of the life; its default wait is the life, measured from the post.
When the *edge* does not answer that request, the record SHALL stay with no outcome and `aimost confirm` SHALL say that the *bridge* closes the *card* later.
For a shorter wait the *bridge* SHALL send it on its first pass after the end of the life, for the confirmations of its connection.

The *bridge* SHALL read the presses on the *card* first: a pressed *card* is not closed, and its press is told as before.
With the *edge* not answering, the *bridge* SHALL try again on each pass while the record has no outcome, within its seven days.
A closed *card* SHALL get the close as its record's outcome.

#### Scenario: the default wait
- **WHEN** a session runs `aimost confirm` with no `--timeout`, and nobody presses
- **THEN** after 15 minutes from the post the *card* shows "⌛ expired without an answer" with no buttons, and the command ends with exit code 2
Test: NEW — `tests/test_confirm.py` (EdgeCard.test_the_end_of_the_life_closes_the_card)

#### Scenario: a short wait
- **WHEN** a session runs `aimost confirm --timeout 60`, nobody presses, and 15 minutes pass from the post
- **THEN** the *card* stays open for those 15 minutes, then the *bridge*'s next pass closes it as expired
Test: NEW — `tests/test_link.py` (EdgeCards.test_the_bridge_closes_an_expired_confirmation)

#### Scenario: a press just before the end
- **WHEN** the *owner* presses ✅ at minute 14, and the *bridge*'s pass comes at minute 16
- **THEN** the *card* is not closed, and the press reaches the session as an event
Test: NEW — `tests/test_link.py` (EdgeCards.test_a_pressed_confirmation_is_not_expired)

#### Scenario: the edge is down at the end of the default wait
- **WHEN** a session runs `aimost confirm` with no `--timeout`, nobody presses, and the *edge* does not answer the close at minute 15
- **THEN** exit code 2 with "the *bridge* closes the *card* later", the record has no outcome, and the *bridge*'s first pass after the *edge* is back closes the *card* as expired
Test: NEW — `tests/test_confirm.py` (EdgeCard.test_an_unanswered_close_is_left_to_the_bridge), `tests/test_link.py` (EdgeCards.test_the_bridge_closes_an_expired_confirmation)
