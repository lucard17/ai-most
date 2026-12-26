## ADDED Requirements

### Requirement: The bridge records the dialogs of a role
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL keep a *[dialog database](../../../../../docs/glossary.md#dialog-database)* in `<state>/dialogs.sqlite` (mode 0600).
It SHALL record one dialog per connection and thread, the role's part in it, the members seen and the messages in and out.

**In.** The inbox SHALL record a chat event that carries a thread and a connection — `message`, `question`, `answer`, `reaction`, `command` — after it appended the event.
The *bridge*'s own chat paths SHALL mark such events `"src": "chat"`, and only marked events SHALL be recorded live.
A *[reminder](../../../../../docs/glossary.md#reminder)* and a peer's `aimost inbox put` SHALL NOT be recorded.
An incoming message SHALL be keyed by a digest of its kind, post id, sender and text, plus its time only when it has no post id.

**Out.** `aimost post` and `aimost post --ask` SHALL record one message per command after the chat server accepted it: the id of its first post and the full text.
`--edit` SHALL update the stored text of that post; `--conclude` SHALL record its post in the source thread; `--cancel` and `--pin` SHALL NOT be recorded.
Writing the same message again SHALL add nothing.

**Never at the cost of delivery.** A failure to open or write the database MUST NOT stop or change a delivery or a post; a write SHALL wait for the database at most 200 ms.
The failure SHALL be named on standard error at most once an hour; `AIMOST_DIALOGS=0` SHALL turn the database off.

**Text.** Every stored text SHALL pass the redaction of the *[decision log](../../../../../docs/glossary.md#decision-log)* and be cut to 4000 characters; a dialog's title SHALL be the first line of its root post, at most 200 characters.

#### Scenario: a person writes to a role in a thread
- **WHEN** a person posts in a thread and the post reaches the role's inbox
- **THEN** the database has the dialog of that connection and thread, the role's part open with `opened_by` `event`, the person as a member, and the message with direction `in`
Test: NEW `tests/test_dialogs.py` (Record.test_incoming_event_opens_a_dialog)

#### Scenario: two answers to one card
- **WHEN** two answers to the parts of one question *[card](../../../../../docs/glossary.md#card)* reach the inbox, and the same events are written again
- **THEN** the database holds two messages, not one and not four
Test: NEW `tests/test_dialogs.py` (Record.test_a_message_is_stored_once)

#### Scenario: a reminder is not a dialog
- **WHEN** a *reminder* with a thread fires into the role's inbox, and a peer puts a message with `--via` and `--thread`
- **THEN** the database records neither
Test: NEW `tests/test_dialogs.py` (Record.test_reminders_and_peer_puts_are_not_recorded)

#### Scenario: an edited post
- **WHEN** the role posts in a thread and then edits that post with `--edit`
- **THEN** the dialog holds one outgoing message with the edited text
Test: NEW `tests/test_dialogs.py` (Record.test_edit_updates_the_text)

#### Scenario: the database cannot be written
- **WHEN** the database file is unwritable and an event reaches the inbox, and the role posts
- **THEN** the event is in the inbox and the post went out; standard error names the failure once
Test: NEW `tests/test_dialogs.py` (Record.test_a_broken_database_costs_nothing)

### Requirement: A post that opens a dialog in a channel names its reason
The rule SHALL be decided after the poster resolved the target and before anything is posted.
A post SHALL need `--why "<reason>"` when its target is an open or a private channel and either it starts a thread, or the role has no dialog with its target thread.
Without a needed reason `aimost post` and `aimost post --ask` SHALL exit 2, name the rule, and post nothing.

**No reason needed.**
- a post into a direct or a group message, a new thread or not;
- a reply in a thread the role already has a dialog in, found by any recorded post id of that thread;
- a reply in the thread of the running turn on the same connection, whatever the database holds;
- `--edit`, `--cancel`, `--conclude` and `--pin`.

**The reason.** It SHALL be one line of at most 300 characters; a line break or a longer text SHALL be refused with exit 2. It SHALL be stored as the role's reason of the dialog, with `opened_by` `post`; a reason on a post that does not need one SHALL be stored only when the dialog has none yet.
It SHALL NOT be added to the post's text.

**Database off or unreadable.** Only the first case SHALL hold then: a new thread in an open or private channel needs the reason, a post into an existing thread passes.

**Relay.** A relay post SHALL be decided the same way, on the target the relay resolved.

#### Scenario: a new thread in a channel without a reason
- **WHEN** a role runs `aimost post --channel team --new-thread "text"` with no `--why`
- **THEN** the command exits 2, says that a new thread in a channel needs `--why`, and no post is created
Test: NEW `tests/test_post.py` (Why.test_a_new_thread_needs_a_reason)

#### Scenario: a first post into a foreign thread
- **WHEN** a role posts with `--thread T` into a channel thread it has no dialog in, first without and then with `--why "asked by the owner to check the deploy"`
- **THEN** the first call exits 2 and posts nothing; the second posts and the role's dialog of T stores the reason with `opened_by` `post`
Test: NEW `tests/test_post.py` (Why.test_a_foreign_thread_needs_a_reason_once)

#### Scenario: a report to the owner
- **WHEN** a role woken by a *reminder* runs `aimost post "the deploy window is at 9:00"`, which starts a thread in the *[owner](../../../../../docs/glossary.md#owner)*'s direct message
- **THEN** the post goes out with no reason and the dialog's `opened_by` is `reply`
Test: NEW `tests/test_post.py` (Why.test_direct_messages_need_no_reason)

#### Scenario: a reply in a known thread
- **WHEN** a person wrote to the role in channel thread T and the role replies in T with no `--why`
- **THEN** the reply is posted and stored as `out` in the same dialog
Test: NEW `tests/test_post.py` (Why.test_a_reply_needs_no_reason)

#### Scenario: the turn's thread with a broken database
- **WHEN** a person wrote to the role in channel thread T, the database could not record it, and the role replies in the turn with no `--thread` and no `--why`
- **THEN** the reply goes out into T
Test: NEW `tests/test_post.py` (Why.test_the_turns_thread_needs_no_reason)

#### Scenario: a pin and an edit
- **WHEN** a role updates its status pin with `--pin` and edits an earlier channel post with `--edit`, both with no `--why`
- **THEN** both pass
Test: NEW `tests/test_post.py` (Why.test_pin_edit_cancel_conclude_need_no_reason)

#### Scenario: the database is off
- **WHEN** `AIMOST_DIALOGS=0` and a role posts into channel thread T with no `--why`, then starts a new channel thread with no `--why`
- **THEN** the first post goes out and the second exits 2
Test: NEW `tests/test_post.py` (Why.test_structural_rule_without_the_database)

### Requirement: `aimost dialog` reads and closes the role's dialogs
`aimost dialog` SHALL offer:
- `ls [--state open|closed|all] [--since <when>] [--conn C] [--json]`: the role's dialogs, the latest activity first, open by default;
- `show <thread> [--conn C] [--last N] [--json]`: one dialog with its reason, state, members and messages, from the database only;
- `search <words> [--limit N] [--json]`: messages of the role's dialogs that match, newest first;
- `log --since-id N [--limit N] --json`: messages with an id above N in id order, ids never reused;
- `close <thread> [--conn C] [--note "<text>"]`: closes the dialog for the role only;
- `backfill`: writes the recorded event kinds of the role's inbox file as `in` messages with `opened_by` `backfill` and no reason; running it again adds nothing.

Every `--json` output SHALL be JSON lines, one object per dialog or message.
A thread id SHALL be the root post's or any recorded message's post id; an id two connections share without `--conn` SHALL exit 2.

**State.** A new incoming message for the role SHALL open a closed dialog again; an outgoing post SHALL keep it closed.

**Whose dialogs.** The own role SHALL be `AIMOST_ROLE`, else the session's name; with none and no `--role` or `--all-roles` the command SHALL exit 2. `--role <role>` and `--all-roles` SHALL be refused with exit 2, printing nothing of another role, whenever an own role resolves or the process runs in an agent harness session's shell.

#### Scenario: open dialogs of a role
- **WHEN** a role has an open dialog with a person and a closed one, and runs `aimost dialog ls --json`
- **THEN** one line is printed, the open dialog, with its connection, thread, title, reason, state, members, message count and last activity
Test: NEW `tests/test_cli_dialog.py` (Ls.test_open_dialogs_by_default)

#### Scenario: one dialog and a search
- **WHEN** a role runs `aimost dialog show T --json` and `aimost dialog search deploy --json`
- **THEN** `show` prints T with its reason, members and messages without a call to the chat server, and `search` prints the matching messages of the role's own dialogs only
Test: NEW `tests/test_cli_dialog.py` (Show.test_from_the_database_only, Search.test_own_dialogs_only)

#### Scenario: a closed dialog wakes up
- **WHEN** a role closed dialog T with a note and a person writes in T again
- **THEN** `aimost dialog show T` reports it open and still prints the note
Test: NEW `tests/test_cli_dialog.py` (Close.test_new_message_reopens)

#### Scenario: a loader follows the log
- **WHEN** a loader ran `aimost dialog log --since-id 0 --json`, remembered the last id N, and two messages arrive
- **THEN** `aimost dialog log --since-id N --json` prints exactly those two, in id order
Test: NEW `tests/test_cli_dialog.py` (Log.test_cursor_gives_only_new)

#### Scenario: a role asks for another role's dialogs
- **WHEN** a command with `AIMOST_ROLE` set runs `aimost dialog ls --role other`
- **THEN** it exits 2 and prints no dialog of `other`
Test: NEW `tests/test_cli_dialog.py` (Whose.test_a_role_cannot_read_another)

#### Scenario: backfill twice
- **WHEN** the role's inbox file holds three chat events with a thread and a *reminder*, and `aimost dialog backfill` runs twice
- **THEN** the database holds three messages with `opened_by` `backfill`
Test: NEW `tests/test_cli_dialog.py` (Backfill.test_idempotent)
