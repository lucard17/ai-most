## MODIFIED Requirements

### Requirement: Every delivery decision leaves one record in the decision log
The [bridge](../../../../../docs/glossary.md#bridge) SHALL write one record of the [decision log](../../../../../docs/glossary.md#decision-log) for every decision it, the inbox, the dispatcher or a delivery hook takes about a post, naming the decision by a reason code, the role, the connection, the post id and thread id where the decision concerns a post, and the inbox line number where an event exists.
The codes are: `routed` (a post reached a role's inbox, with the rule that matched), `not-routed` (with `no-rule`, `muted`, `edge-paused`, `loop-guard` or `unknown-addressee`, `command-not-from-edge` or `press-not-attested` as the reason), `excluded-role` (once per bridge start for a role the connection's `EXCLUDE` names), `event-written` (with the line number and whether the event is held), `held` and `released` (working hours), `peer-deferred` (a peer's post not handed over in an owner's turn), `wake-sent` (the kind, the adapter and the result — `ok`, `failed` or `timeout`), `wake-skipped` (with `mode-cli`, `cli-no-live`, `busy`, `waiting`, `served`, `relaunch-off`, `relaunch-warn`, `nobody`, `adapter-error`, `silent` or `unknown-fields` as the reason), `wake-verdict` (`read` or `not-read` with the seconds) and `read` (the line range an acknowledgement moved the cursor over, and who read).
A post that nobody could have expected to reach a role — talk between people, a bot's post that does not mention the role — SHALL leave no record.
A skipped wake SHALL be recorded once per role and batch of unread events, not once per dispatcher pass.
A record SHALL carry a schema version, a time and a one-line reason in words, and MUST NOT carry the text of a message beyond a preview of at most 80 characters taken after redaction.

#### Scenario: a post to a role whose mode is cli
- **WHEN** a person mentions the role's bot, and the role's mode is `cli`
- **THEN** the log has a `routed` record with the post id and `mention`, an `event-written` record with the inbox line, and a `wake-skipped` record with `mode-cli` naming the mode's source
- **AND** no `wake-sent` record exists for that line
Test: `tests/test_link.py` (Trace.test_routed_to_a_cli_role), `tests/test_dispatch.py` (Trace.test_cli_role_is_skipped_once_per_batch)

#### Scenario: a post nobody was meant to get
- **WHEN** two people talk in a thread of a channel no role owns, and one post mentions a name that is not in the chat
- **THEN** the talk leaves no record, and the mistyped name leaves a `not-routed` record with `unknown-addressee`
Test: `tests/test_link.py` (Trace.test_people_talk_leaves_nothing, Trace.test_unrouted_owner_post_no_rule_and_unknown_addressee)

#### Scenario: a thread guarded against a loop
- **WHEN** the loop guard stops the seventh agent post in a row of a thread
- **THEN** a `not-routed` record with `loop-guard` names the post and the thread, and a post stopped by the edge's pause mark leaves `edge-paused`
Test: `tests/test_link.py` (Trace.test_loop_guard_and_edge_pause)

#### Scenario: a post held for the working hours, then released
- **WHEN** a colleague's post arrives outside a role's `HOURS`, and the hours open later
- **THEN** a `held` record names the schedule at the time of the post, and a `released` record at the opening, before the `wake-sent` record
Test: `tests/test_inbox.py` (Trace.test_held_and_released), `tests/test_dispatch.py` (Trace.test_wake_after_release)

#### Scenario: the session reads
- **WHEN** a session acknowledges its unread events
- **THEN** one `read` record names the line range and the reader, written after the cursor moved
Test: `tests/test_inbox.py` (Trace.test_read_follows_the_cursor)
