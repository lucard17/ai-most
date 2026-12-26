## MODIFIED Requirements

### Requirement: A role with two live sessions is not woken, and its owner is told at once which is which
When an *[adapter](../../../../../docs/glossary.md#adapter)*'s `sessions()` reports more than one current live session named after a role that has unread events, the dispatcher MUST NOT nudge or resume the role: the events SHALL wait in the inbox, and a live session of the role takes them through its own hooks on its next turn.

A row carrying `superseded_in` is a live process whose conversation was continued in another live session: it is not current and `sessions_of` drops it, so it never counts toward the two.

At the first pass that sees it, the *[owner](../../../../../docs/glossary.md#owner)* SHALL get one direct message from the role's own *[bot](../../../../../docs/glossary.md#bot)* telling the sessions apart, one line each from the *adapter*'s rows: the `session_id`, background or terminal, its `cwd`, when it started, when it was last active, and which one to keep — the one active last.
The message SHALL name the sessions to stop, and repeats only when new events arrive and the role still has more than one session.

The *[decision log](../../../../../docs/glossary.md#decision-log)* SHALL record `wake-skipped` with the reason `ambiguous`.
A row of `sessions()` MAY carry `session_id`, `started_at` and `last_active_at`; the bundled `claude` *adapter* gives them.
`aimost setup --check` SHALL list such a role as a failure naming its sessions.
An *adapter* without `sessions()` cannot tell, and its roles are woken as before.

#### Scenario: a session and its copy
- **WHEN** `sessions()` reports two live rows named `ops` — one in a terminal active a minute ago, one in the background idle for an hour — and a chat message arrives for `ops`
- **THEN** no nudge and no resume is sent, the *bot* of `ops` sends the *owner* one direct message with a line per session and the advice to keep the one in the terminal, and the *decision log* has `wake-skipped` with `ambiguous`
Test: `tests/test_dispatch.py` (Ambiguous.test_two_sessions_are_neither_nudged_nor_resumed_and_the_owner_is_told)

#### Scenario: no new events
- **WHEN** the next pass finds the same two rows and no new events
- **THEN** no second message is sent
Test: `tests/test_dispatch.py` (Ambiguous.test_no_new_events_no_second_message)

#### Scenario: one session again
- **WHEN** one of the two sessions is stopped and a new event arrives
- **THEN** the role is woken as before
Test: `tests/test_dispatch.py` (Ambiguous.test_one_session_again_is_woken_as_before)

#### Scenario: a superseded row does not make a role ambiguous
- **WHEN** two live rows carry the role's name and the older one's transcript names the newer live session in a `continued-in` record, and an event arrives
- **THEN** the older row is marked `superseded_in` and dropped from the count, the role is nudged as one live session, and no ambiguous-session message is sent
Test: `tests/test_dispatch.py` (ContinuedIn.test_a_live_superseded_session_is_not_ambiguous_and_the_current_one_is_woken)

## ADDED Requirements

### Requirement: A session continued in another live one is superseded while the new one is live
A Claude Code session that moved to another process — an interactive session continued in the background, a `--resume` that creates a new session id — leaves a `continued-in` record at the tail of the old transcript naming `continuedInSessionId`.
The bundled `claude` *[adapter](../../../../../docs/glossary.md#adapter)* SHALL read the last 64 KiB of the transcript of each live session and mark the row `superseded_in` with that session id when the target session is live.
The marked row SHALL stay in `sessions()` with the mark.
A `continued-in` record whose target is not live SHALL leave the row unmarked and current, as before.

The answer SHALL be cached by transcript path, size and modification time, so a record appended to a live transcript is seen.

The *adapter*'s `live()` and the dispatcher's `dispatch.live` and `dispatch.status` SHALL count only current live sessions.
The *[liveness](../../../../../docs/glossary.md#liveness)* rows the dispatcher gets through `sessions_of` SHALL drop a row carrying `superseded_in`, so the ambiguous-session check, the *bot* status, the waiting *[reminder](../../../../../docs/glossary.md#reminder)* and the setup check count one session per role.
Two current live sessions under one name SHALL remain ambiguous as before.

`find(name)` SHALL follow the `continued-in` chain from the session found to the latest session of the chain whether or not any session is live, so a closed role resumes the latest conversation.
A cycle or a link whose transcript is gone SHALL answer the session found first, as before.

#### Scenario: a live session continued in another live one
- **WHEN** two live Claude Code sessions carry the role's name, and the older transcript's tail has a `continued-in` record naming the newer live session
- **THEN** `sessions()` lists both rows, the older with `superseded_in` set to the newer id, `live()` follows the current one, and a *[dispatcher pass](../../../../../docs/glossary.md#dispatcher-pass)* nudges it without an ambiguous-session message
Test: `tests/test_adapters.py` (ContinuedIn.test_a_live_row_continued_in_a_live_one_is_marked_and_not_current), `tests/test_dispatch.py` (ContinuedIn.test_a_live_superseded_session_is_not_ambiguous_and_the_current_one_is_woken)

#### Scenario: the target session is not live
- **WHEN** a live session's transcript has a `continued-in` record naming a session that is not live
- **THEN** the row is unmarked and current, and two live rows still trigger the ambiguous-session rule
Test: `tests/test_adapters.py` (ContinuedIn.test_a_target_that_is_not_live_leaves_the_old_row_alone), `tests/test_dispatch.py` (ContinuedIn.test_a_continuation_that_is_not_live_keeps_two_live_sessions_ambiguous)

#### Scenario: a closed role resumes the latest session of the chain
- **WHEN** both sessions of the chain are closed and the role has unread events
- **THEN** the resume uses the latest session id of the chain, not the old one; a longer chain ends at its last session
Test: `tests/test_adapters.py` (ContinuedIn.test_find_follows_the_chain_to_the_latest_session_when_both_are_closed, ContinuedIn.test_find_follows_a_longer_chain), `tests/test_dispatch.py` (ContinuedIn.test_a_closed_role_resumes_the_latest_session_of_the_chain)

#### Scenario: a cycle or a broken chain
- **WHEN** the `continued-in` links form a cycle, or name a session whose transcript is gone
- **THEN** `find` answers the session found first, as before
Test: `tests/test_adapters.py` (ContinuedIn.test_find_keeps_the_found_session_on_a_cycle, ContinuedIn.test_find_keeps_the_found_session_when_the_chain_is_broken)

#### Scenario: only the tail counts, and it is read again when the transcript grows
- **WHEN** a `continued-in` record is older than the last 64 KiB of the transcript, or two records are in the tail, or one is appended to a live transcript
- **THEN** a record outside the tail is not read, the last record in the tail decides, and an appended record is seen on the next lookup
Test: `tests/test_adapters.py` (ContinuedIn.test_a_record_outside_the_tail_is_not_read, ContinuedIn.test_only_the_last_record_in_the_tail_decides, ContinuedIn.test_the_tail_is_read_again_after_the_transcript_grows)
