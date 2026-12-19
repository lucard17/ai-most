## ADDED Requirements

### Requirement: A closed `mcode` role is woken over the agent-client protocol
The `mcode` *[adapter](../../../../../docs/glossary.md#adapter)* SHALL wake a closed role with a detached worker, `aimost mcode-acp run <role> --unread <n>`, in the role's directory, and no longer with `mcode exec`.
The *adapter* SHALL declare `WAKE_DETACHED`: the dispatcher starts the launch detached and judges it by the *[inbox cursor](../../../../../docs/glossary.md#inbox-cursor)*, as it does for an *adapter* without `live`, while `live` still answers `busy` for as long as the worker holds the lock `<state>/adapters/mcode-acp/<role>.lock`.
A cursor that does not move within `AIMOST_WAKE_VERIFY_S` counts toward the role's *[streak](../../../../../docs/glossary.md#streak)* as an `adapter` failure.
While the same unread batch stays unread, the role is launched again no more often than every `AIMOST_RESUME_RETRY_S` (900 s); a newly arrived event may bring the next launch after `AIMOST_WAKE_MIN_S`.

The worker SHALL start `mcode acp` in the role's directory, passing the entry's `--no-ptc` and system-prompt arguments.
It SHALL send `initialize`, then `session/load` with the session the *adapter*'s map holds for the role (never `session/new`).
Next come `session/set_config_option` for `permissionMode` with the value of `AIMOST_MCODE_ACP_PERMISSION` (default `default`, Ask) and for `model` when the entry names one, then `session/prompt` with the wake text of `dispatch.wake_prompt`.

A failed `session/load` or a refused config option SHALL end the worker with a non-zero exit code and a line in `<state>/adapters/mcode-acp/<role>.log`; a worker that cannot take the lock MUST NOT start an `mcode` process.
The entry's `--permission` value is not passed to `mcode acp`: an ACP run always takes its mode from `AIMOST_MCODE_ACP_PERMISSION`, while a live terminal window keeps the mode of the user's `mcode` configuration.

#### Scenario: the launch of a closed role
- **WHEN** an `mcode` entry with a session and `--cwd` has unread events
- **THEN** the *adapter*'s wake is `[<python>, -m, aimost, mcode-acp, run, <role>, --unread, <n>]` in the role's directory, and the *adapter* declares `WAKE_DETACHED`
Test: `tests/test_adapters.py` (Mcode.test_wake_command) — NEW

#### Scenario: the dispatcher does not wait for the worker
- **WHEN** a closed role of an *adapter* that declares `WAKE_DETACHED` is woken
- **THEN** the launch starts detached (the pass returns before the command ends), `.woke` records `resume`, and a cursor that stays unread feeds the `adapter` streak
Test: `tests/test_dispatch.py` (DetachedWake) — NEW

#### Scenario: the worker resumes the role's session
- **WHEN** the worker runs for a role whose map holds session `mvs_1` and the entry names a model
- **THEN** `mcode acp` receives `initialize`, `session/load` with `mvs_1` and the role's directory, `permissionMode` `default`, `model` with the entry's value, and the wake text as `session/prompt`; `session/new` is never sent
Test: `tests/test_mcode_acp.py` (Worker.test_the_worker_resumes_the_role_session, Worker.test_the_entrys_model_is_set) — NEW

#### Scenario: a session that cannot be loaded
- **WHEN** `session/load` answers an error
- **THEN** the worker exits non-zero, its log names the failure, and no `session/new` is sent
Test: `tests/test_mcode_acp.py` (Worker.test_a_failed_load_ends_the_worker) — NEW

#### Scenario: a mode that cannot be set
- **WHEN** `session/set_config_option` for `permissionMode` answers an error
- **THEN** the worker exits non-zero without sending `session/prompt`, so the turn does not run on the configured mode
Test: `tests/test_mcode_acp.py` (Worker.test_a_mode_that_cannot_be_set_stops_the_worker) — NEW

#### Scenario: a running worker is busy
- **WHEN** a worker holds the role's lock
- **THEN** `live(role)` answers `busy`, and a second worker does not start another `mcode` process
Test: `tests/test_mcode_acp.py` (Worker.test_a_running_worker_is_live, Worker.test_a_second_worker_does_not_start) — NEW

### Requirement: A permission request of a woken `mcode` turn is asked as a chat card
When `mcode` sends `session/request_permission` in the worker's turn, the worker SHALL ask it as a question *[card](../../../../../docs/glossary.md#card)* of the role's *[bot](../../../../../docs/glossary.md#bot)* through `post.Poster.ask`: one part, with the *[owner](../../../../../docs/glossary.md#owner)* and the role's *[confirmers](../../../../../docs/glossary.md#confirmer)* of its connection as addressees.
The *card* SHALL go in the thread of the last unread chat event that carries a connection, else in the thread of the *owner*'s latest chat word handed to the role (`<marks>/<role>.owner-at`), else in the *owner*'s direct message of the role's connection.
The *card*'s buttons SHALL be the request's options in their order, labelled by the option's `name`, and an answer SHALL map back to the option's `optionId`; the first `allow_once` option is marked recommended.
The *card*'s title SHALL name the role and what is asked (`toolCall.title` and the `command` or `path` of `rawInput`, one line of at most 300 characters), and its text SHALL show the tool's name and kind with the input clipped.

A request whose `kind` is `other`, or whose option ids begin with `questionnaire:`, SHALL be asked as `mcode`'s own question: the question is the title and its options the buttons, with no recommended option.
A request with fewer than two options or with an empty `optionId` SHALL be answered `cancelled`, with one line in the worker's log.

The worker SHALL wait for the `answer` event of that question in the role's inbox: an option label SHALL be answered to `mcode` as `selected` with its `optionId`.
The *owner*'s decline, an answer that matches no option, and no press within `AIMOST_MCODE_ACP_PERM_TIMEOUT_S` (900 s) SHALL be answered as `cancelled`; on the timeout the worker SHALL close the *card* with `Poster.cancel`, and the *card*'s own deadline (`ttl`, the timeout in hours) SHALL close it if the worker is gone.
The worker SHALL consume the answer event (moving the cursor past it) only when it is the only visible unread event of the inbox; with any other event unread the answer stays for the session's own read, and the worker MUST NOT consume any other event.
A *card* that cannot be posted (no *[bot](../../../../../docs/glossary.md#bot)*, the *[edge](../../../../../docs/glossary.md#edge)* not answering) SHALL be answered `cancelled`, with one line in the worker's log, and the turn goes on.

#### Scenario: where the card goes
- **WHEN** the last unread chat event of role `mc` names connection `work` and thread `t1`, and the connection's *confirmers* are the *owner* and one *[co-owner](../../../../../docs/glossary.md#co-owner)*
- **THEN** the *card* is asked in thread `t1` to both, with `ttl` equal to the timeout in hours
Test: `tests/test_mcode_acp.py` (Permission.test_the_card_goes_to_the_thread_of_the_wake) — NEW

#### Scenario: the wake was already read
- **WHEN** no chat event is unread and the *owner*'s latest word handed to the role (`inbox.owner_at`) names connection `work` and thread `t9`
- **THEN** the *card* is asked in thread `t9`
Test: `tests/test_mcode_acp.py` (Permission.test_the_card_goes_to_the_owners_last_word_when_the_wake_is_read) — NEW

#### Scenario: no thread at all
- **WHEN** no chat event is unread and no *owner*'s word is marked for the role
- **THEN** the *card* is asked in the *owner*'s direct message of the role's connection, with an empty thread
Test: `tests/test_mcode_acp.py` (Permission.test_the_card_falls_back_to_the_connections_direct_message) — NEW

#### Scenario: Allow once
- **WHEN** a `write` request of role `mc` carries options `Allow once`, `Always allow`, `Deny`, and the *owner* presses `Allow once`
- **THEN** the *card* shows the options in that order with `Allow once` recommended, and `mcode` receives `selected` with `optionId` `allow-once`
Test: `tests/test_mcode_acp.py` (Permission.test_an_allow_once_press_answers_the_request) — NEW

#### Scenario: Deny
- **WHEN** the *owner* presses `Deny` on the same *card*
- **THEN** `mcode` receives `selected` with `optionId` `deny`
Test: `tests/test_mcode_acp.py` (Permission.test_a_deny_press_answers_its_option) — NEW

#### Scenario: a declined card
- **WHEN** the *owner* declines the *card* (`declined` answer event)
- **THEN** `mcode` receives `cancelled`
Test: `tests/test_mcode_acp.py` (Permission.test_a_declined_card_cancels_the_request) — NEW

#### Scenario: a free-text answer
- **WHEN** the *owner* answers the *card* with free text that matches no button
- **THEN** `mcode` receives `cancelled`
Test: `tests/test_mcode_acp.py` (Permission.test_a_free_text_answer_cancels_the_request) — NEW

#### Scenario: an unknown label
- **WHEN** the answer names a label that is not one of the *card*'s buttons
- **THEN** `mcode` receives `cancelled`
Test: `tests/test_mcode_acp.py` (Permission.test_an_unknown_label_cancels_the_request) — NEW

#### Scenario: no press in time
- **WHEN** nobody presses a button within `AIMOST_MCODE_ACP_PERM_TIMEOUT_S`
- **THEN** `mcode` receives `cancelled`, and the worker closes the *card* with `Poster.cancel`
Test: `tests/test_mcode_acp.py` (Permission.test_no_press_in_time_cancels_the_request) — NEW

#### Scenario: the answer event and other unread events
- **WHEN** the answer arrives as the only unread event of the inbox, and in another case beside an unread event
- **THEN** in the first case the cursor passes it (the inbox is empty), in the second it stays unread beside the other event
Test: `tests/test_mcode_acp.py` (Permission.test_the_answer_is_consumed_only_when_it_is_alone) — NEW

#### Scenario: a question of mcode
- **WHEN** `mcode` sends a request with `kind` `other` and questionnaire option ids, and the *owner* presses one of its buttons
- **THEN** the *card*'s title is the question, its buttons are the options in order with no recommended one, and `mcode` receives the pressed option's `optionId`
Test: `tests/test_mcode_acp.py` (Permission.test_a_question_of_mcode_gets_its_options) — NEW

#### Scenario: no card can be posted
- **WHEN** the *card* cannot be posted (no *bot*, the *edge* down)
- **THEN** the request is answered `cancelled`, the worker's log says so, and the turn finishes
Test: `tests/test_mcode_acp.py` (Permission.test_a_card_that_cannot_be_posted_cancels_the_request) — NEW

#### Scenario: a request too small to ask
- **WHEN** `session/request_permission` carries fewer than two options
- **THEN** the request is answered `cancelled`, no *card* is asked, and the worker's log says so
Test: `tests/test_mcode_acp.py` (Permission.test_a_request_with_too_few_options_is_cancelled) — NEW
