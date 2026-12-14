## MODIFIED Requirements

### Requirement: The owner's words in the terminal clear the peer mark
A message the *[owner](../../../../../docs/glossary.md#owner)* types into the session's terminal in the middle of a peer turn SHALL clear the *[peer mark](../../../../../docs/glossary.md#peer-mark)*: the rest of the turn is the *owner*'s.
Messages from other sessions MUST NOT clear it.

Who started the turn is a fact of the harness, answered by the bundled *[adapter](../../../../../docs/glossary.md#adapter)* of the harness whose hook asks — its function `turn_origin(hook_input, since)`, read without calling a discovered *adapter*:
- `owner` — the *owner*'s words started the turn, or were typed into it, at or after `since`;
- `owner_chat` — the *owner*'s chat message started it;
- `peer` — a peer's post started it;
- `scheduled` — a prompt the harness fired on a schedule started it, and the *owner* has not typed into it at or after `since`;
- `system` — a prompt the harness or a program put in started it (a cross-session delivery notice, `claude -p`, a kind of prompt the *adapter* does not know), and the *owner* has not typed into it at or after `since`;
- `unknown`.

The *[bridge](../../../../../docs/glossary.md#bridge)*'s marks decide when the answer is `unknown` or the *adapter* has no such function, exactly as they do for a turn without a record.
An answer `peer` MUST hold the guard even when the *peer mark* is gone, and an answer `owner` MUST clear the mark.
For Codex the record is a label of the turn that the *bridge*'s own prompt hook writes at the turn's start (the next requirement), and the bundled `codex` *adapter* answers from the label whose `turn_id` equals the input's.

The bundled `claude` *adapter* answers `scheduled` when the turn's start in the transcript is a record with `turnOrigin: scheduled`, and `system` for a record whose `turnOrigin` is any other value it does not list; with `since` 0 it reads no transcript and answers `unknown`.
It lists as going on with the turn, not starting one: a task notification, the "limit reset, continue" prompt (`auto_continuation`, so a turn of the *owner*'s stays the *owner*'s), and a record of `human` or `peer` without that `origin.kind`.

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

#### Scenario: the claude adapter names a scheduled turn
- **WHEN** the *owner* typed a task, then a `/loop` prompt started the current turn, and the bundled `claude` *adapter* is asked with a `since` after the *owner*'s typing
- **THEN** it answers `scheduled`; with `since` 0 it answers `unknown`, and after the *owner* types into the turn it answers `owner`
Test: `tests/test_adapters.py` (GuardFacts.test_claude_answers_scheduled_for_a_scheduled_turn)

### Requirement: Dangerous actions in a chat-started turn need a button
In a turn started by the *owner*'s chat message, or by a scheduled prompt, a command matching `confirm-patterns` MUST go through only with the prefix of an unused confirmation within its life (the requirement "A confirmation lives its own life").
A command matching `confirm-deny` MUST NOT go through at all.
A confirmation SHALL be spent by its first use.

A dangerous action on chat text alone without a button, and reuse of a confirmation, MUST NOT go through.
A turn is chat-started when the chat mark is set or the *adapter* answers `owner_chat` for it.

**A scheduled turn.** A turn is scheduled when the *adapter* answers `scheduled` for it: a prompt the harness fired on a schedule (Claude Code's `CronCreate` or `/loop`) started it.
Such a prompt is not the *owner*'s word, whoever set the schedule, and the *owner*'s typing of an earlier turn MUST NOT carry over into it.

A turn the *adapter* answers `system` for is held the same way: a prompt nobody typed is never the *owner*'s word.
The *owner* typing into such a turn MUST NOT lift the need of a button: the guard asks who started the turn, not who typed last, and the *owner*'s next turn of their own is theirs.
A scheduled turn is not read-only for that: only a peer's post handed into it makes the rest of it read-only, as in any turn.
The guard asks who started the turn only for a command that matches `confirm-deny` or `confirm-patterns`.

Every refusal of every guard is the form of the harness whose hook refuses, made by the bundled *adapter*'s function `refuse(reason)` (Claude Code: a `permissionDecision: deny` JSON on stdout; Codex: exit code 2 with the reason on stderr).
A harness whose *adapter* has no `refuse` gets the Claude Code form.

#### Scenario: a deploy from chat
- **WHEN** the turn came from chat, and the session calls a deploy without `AIMOST_CONFIRM`
- **THEN** refused; with a confirmation — goes through once
Test: `tests/test_hooks.py` (ConfirmGuard), `tests/test_confirm.py` (Records)

#### Scenario: the refusal has the form of its harness
- **WHEN** a guard refuses for a harness whose *adapter*'s `refuse` answers exit code 2 and a reason on stderr, and for one whose *adapter* has none
- **THEN** the first gets exit code 2 and the reason on stderr, the second the `deny` JSON
Test: `tests/test_hooks.py` (GuardSeam.test_refusal_comes_from_the_adapter)

#### Scenario: a deploy in a scheduled turn
- **WHEN** the *owner* typed "loop every 10 minutes: deploy when green", and a `/loop` prompt then starts a turn that calls a deploy without `AIMOST_CONFIRM`
- **THEN** refused with a refusal that names the scheduled prompt; with a fresh confirmation — goes through once; a command matching `confirm-deny` is refused even with one
Test: `tests/test_hooks.py` (ConfirmGuard.test_a_scheduled_turn_needs_a_button, ConfirmGuard.test_a_scheduled_turn_in_cli_mode_asks_in_the_terminal), `tests/test_turn_origin.py` (Origin.test_a_scheduled_prompt_starts_a_turn_of_its_own)

#### Scenario: the owner's turn after a scheduled one
- **WHEN** a scheduled turn ended, and the *owner* types "deploy web-6 now" into the terminal
- **THEN** the deploy goes through without a confirmation, and a writing command in a scheduled turn with no peer's post passes the peer guard
Test: `tests/test_hooks.py` (ConfirmGuard.test_the_owners_turn_after_a_scheduled_one_is_the_owners, PeerGuard.test_a_scheduled_turn_is_not_read_only)

#### Scenario: the owner types into a scheduled turn
- **WHEN** a `/loop` prompt started the turn, the *owner* types into it, and the session calls a deploy without `AIMOST_CONFIRM`
- **THEN** refused: the turn is still the schedule's
Test: `tests/test_hooks.py` (ConfirmGuard.test_the_owner_typing_into_a_scheduled_turn_does_not_lift_the_card)

#### Scenario: a turn a delivery notice started, and a continued one
- **WHEN** a cross-session delivery notice (`turnOrigin: system`) started the turn after the *owner*'s earlier task, and the session calls a deploy; later the *owner* asks for the deploy and the turn is continued by "limit reset, continue"
- **THEN** the first deploy is refused; the second goes through, as in the *owner*'s turn
Test: `tests/test_hooks.py` (ConfirmGuard.test_a_turn_a_program_started_needs_a_button), `tests/test_turn_origin.py` (Origin.test_a_prompt_nobody_typed_is_never_the_owners, Origin.test_a_continuation_stays_with_its_turn)

### Requirement: A confirmation describes the action
`aimost confirm` SHALL take the action as fields (`--spec <action.json>`):
- what (`do`), why and at whose request (`why`), what happens step by step (`steps`, 1–7), what stays the same (`keeps`), how to undo it or why it cannot be undone (`rollback`);
- optionally the merge requests it is about (`mrs`), the ones it merges (`merges`), the commands it covers (`commands`) and its life in seconds (`ttl`, the requirement "A confirmation lives its own life").

A missing field, a bare shell command in a meaning field, an unknown field, or a merge request in `merges` that is already merged or closed MUST be refused with exit code 4 before anything is posted.
The two-free-strings form MUST be refused with exit code 2. The post SHALL show the fields in a fixed template, a *[card](../../../../../docs/glossary.md#card)* per merge request (title, state, CI on the head commit — from a plugin, otherwise "not checked"), the commands in a code block, and a rule line that promises a merge only for the merge requests in `merges`.
On a press the *[edge](../../../../../docs/glossary.md#edge)* SHALL keep the text the presser saw and add the outcome.

A merge command under a confirmation (`glab mr merge`, `gh pr merge`) SHALL go through only when the confirmation names that merge request in `merges`; a merge request only in a *card* or a step is not covered.
Any other dangerous command under a confirmation SHALL go through only when its text after the prefix equals one of the confirmation's `commands` as a whole, runs of whitespace collapsed.
A command that matches none, or a confirmation without `commands`, SHALL be refused without spending the confirmation.
A confirmation with several `commands` SHALL let each of them through once within its life, in any order, and SHALL be spent when the last one has run; a listed command run a second time SHALL be refused.

#### Scenario: a "yes" to closing a review is not a "yes" to a merge
- **WHEN** the *owner* confirmed "close the review" whose *card* shows `api!46`, and the session runs `AIMOST_CONFIRM=<id> glab mr merge 46 -R group/api`
- **THEN** refused: the confirmation does not name `api!46` in `merges`; the confirmation is not spent
Oracle: upstream `chat-confirm-template.test.sh`, `chat-confirm.test.sh`. Test: `tests/test_confirm_spec.py`, `tests/test_hooks.py` (ConfirmGuard.test_a_merge_only_for_the_merge_requests_in_merges, PeerGuard), `tests/test_confirm.py` (RealServer), `tests/test_edge.py` (test_confirm_described_by_fields_keeps_the_text), `tests/test_gitlab.py` (*Cards*)

#### Scenario: a "yes" to one command is not a "yes" to another
- **WHEN** the *owner* confirmed a *card* whose `commands` is `deploy.sh prod`, and the session runs `AIMOST_CONFIRM=<id> deploy.sh prod && rm -rf data`
- **THEN** refused: the command is not one of the confirmation's `commands`; the confirmation is not spent, and `AIMOST_CONFIRM=<id> deploy.sh  prod` then goes through once
Test: `tests/test_hooks.py` (ConfirmGuard.test_a_chain_does_not_pass_under_its_first_part, ConfirmGuard.test_another_dangerous_command_is_refused_and_the_hint_lists_the_commands, ConfirmGuard.test_a_confirmation_without_commands_covers_no_other_dangerous_command, PeerGuard.test_owner_confirmation_one_action)

#### Scenario: the owner sees what will run
- **WHEN** a confirmation is asked with `commands: ["deploy.sh prod"]`
- **THEN** the *card* shows `deploy.sh prod` in a code block, and the *edge* keeps it on a press
Test: `tests/test_confirm_spec.py` (Template.test_fields_in_order_commands_in_a_code_block, Template.test_the_press_keeps_the_commands), `tests/test_edge.py` (test_confirm_described_by_fields_keeps_the_text)

#### Scenario: one "yes" for an action of several commands
- **WHEN** the *owner* confirmed a *card* whose `commands` are a backup, a config change and a reload, and the session runs them one after another, each with the prefix
- **THEN** each goes through once; the confirmation is spent after the third, and a second run of the backup is refused
Test: `tests/test_hooks.py` (ConfirmGuard.test_one_yes_for_several_commands_each_once_in_any_order, ConfirmGuard.test_several_commands_end_with_the_window, ConfirmGuard.test_a_record_with_commands_and_no_run_list_still_reads)

### Requirement: A confirmation mark names its attested record
A confirmation mark SHALL carry the id of the attested record that granted it and the id of the *card* it was pressed on, and spending the mark SHALL check both against the chat server:
- the record's author is the *[edge account](../../../../../docs/glossary.md#edge-account)*, the *card*'s author is the *edge account* and its `requester` is the role's *[bot](../../../../../docs/glossary.md#bot)*, and the record names that *card*;
- the pressing user is allowed, and the confirmation id matches;
- the record is no older than the confirmation's life, and the rule line the presser saw names that life;
- the command has not already run under it according to a per-command ledger in the *bridge*'s state, keyed by the record id and the command, that a reset of the marks file does not undo.

The actions it covers SHALL be those of the record, which carries the command block the *owner* saw verbatim and the `merges` line, copied by the *edge* from the *card* it read on the server at press time; the file's `commands` and `merges` MUST equal them.
A mark whose confirmation has an earlier "no" record MUST be refused for good, and the commands the *owner* saw are a list with one entry per command, so a command of two lines is not two commands.
A record on a *card* a *bot* drew MUST NOT count, whatever it says.
A mark without a record, with a record that does not check, or while the server cannot be reached MUST be refused; with the server unreachable the refusal comes after about 5 seconds and says "chat unreachable, retry later".

A `done` mark on an answer, written by a plugin on the server, SHALL count only after the *bridge* asks that plugin over the server whether it recorded the answer.
"No", an error or no reply does not count, and neither does a reply that names a question (`q`, the plugin's own id of it, such as `<plan>/Q-<n>`) other than the `ref` the *bridge* holds for that question in its registry; a reply without `q` is taken as before.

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

### Requirement: A press on a confirmation reaches the session
When a press on a confirmation *[card](../../../../../docs/glossary.md#card)* counts — ✅ or ❌, by the *[owner](../../../../../docs/glossary.md#owner)*, a *[co-owner](../../../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../../../docs/glossary.md#confirmer)* of the role — the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL put one `answer` event into the inbox of the session that asked, once per record.
The event SHALL name the confirmation's id, its action and who pressed, and say what follows.
After ✅ that is to repeat the command with `AIMOST_CONFIRM=<id>`; after ❌, not to run it.

On ✅ the *bridge* SHALL write the session's local mark of the confirmation from the *[edge](../../../../../docs/glossary.md#edge)*'s record, the same mark `aimost confirm` writes when it sees the press, so that the repeated command passes.
A press later than the life of a confirmation (its own life from the *card*'s post, 15 minutes by default) on a *card* not closed yet, because the *bridge* or the *edge* was down at its end, SHALL write no mark, and its event SHALL say to ask again.
A press on a closed *card* gets no record (*edge* spec) and MUST NOT put an event.
The end of the wait of `aimost confirm` MUST NOT close the *card* while the life of the confirmation lasts: it SHALL say that a later press comes as an event.

The event is a notice and MUST NOT count as a confirmation: a command passes only through the mark written from the *edge*'s record of the press, as before.
A press that does not count (by someone not allowed, on a *card* someone edited) MUST NOT put an event.

#### Scenario: the owner presses ✅ while the session is idle
- **WHEN** a session asked to confirm a merge, stopped waiting and ended its turn, and the *owner* presses ✅
- **THEN** one `answer` event names the confirmation and says to repeat the command with `AIMOST_CONFIRM=<id>`, the session is woken for it, and the repeated command passes
Test: `tests/test_confirm.py` (EdgeCard.test_a_press_puts_one_event, EdgeCard.test_the_end_of_the_wait_leaves_the_card_open), `tests/test_link.py` (EdgeCards.test_a_press_on_a_confirmation_reaches_the_late_reader)

#### Scenario: a press after the life of a confirmation
- **WHEN** a confirmation has the default life, the *bridge* was down from minute 14 to minute 21, so the *card* was not closed, and the *owner* presses ✅ at minute 20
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

### Requirement: A `/merge` command post confirms that one merge
A confirmation mark written for `/merge` SHALL count only through its command post on the chat server, re-read when the guard spends it.
- The post's author SHALL be the *[edge account](../../../../../docs/glossary.md#edge-account)*, its signature valid, its caller allowed for the role, and its age at most the life of a confirmation (`AIMOST_CONFIRM_TTL_S`, 15 minutes by default; `AIMOST_MERGE_TTL_S` may shorten it, never lengthen it) by the server's time.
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

### Requirement: A confirmation card closes at the end of its life
When the life of a confirmation, its own life counted from the post of its *card*, is over with no press, the *card* SHALL be closed with "⌛ expired without an answer" by a request of kind `close`.
`aimost confirm` SHALL send it when its wait reaches the end of the life; its default wait is the life, at most 15 minutes, measured from the post.
When the *edge* does not answer that request, the record SHALL stay with no outcome and `aimost confirm` SHALL say that the *bridge* closes the *card* later.
For a shorter wait the *bridge* SHALL send it on its first pass after the end of the life, for the confirmations of its connection.

The *bridge* SHALL read the presses on the *card* first: a pressed *card* is not closed, and its press is told as before.
With the *edge* not answering, the *bridge* SHALL try again on each pass while the record has no outcome, within its seven days.
A closed *card* SHALL get the close as its record's outcome.

#### Scenario: the default wait
- **WHEN** a session runs `aimost confirm` with no `--timeout` and no `--ttl`, and nobody presses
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

#### Scenario: a card of an hour
- **WHEN** a session runs `aimost confirm --ttl 3600 --timeout 60`, and nobody presses
- **THEN** the *bridge*'s pass 20 minutes after the post leaves the *card* open, and its first pass after the hour closes it as expired
Test: `tests/test_link.py` (EdgeCards.test_a_card_closes_at_the_end_of_its_own_life)

## ADDED Requirements

### Requirement: A confirmation lives its own life
The life of a confirmation SHALL be counted from the post of its *[card](../../../../../docs/glossary.md#card)*, and each confirmation SHALL have its own.
- **The default** is the setting `AIMOST_CONFIRM_TTL_S`, 900 seconds when unset; a value that is not a positive finite number of seconds up to a week (`nan`, `inf`, a negative number, a word) SHALL read as 900.
- **Per confirmation** `aimost confirm --ttl <seconds>` or the field `ttl` of the description SHALL set it, the option winning over the field; a value that is not a positive number of seconds up to a week MUST be refused before anything is posted, with exit code 2 for the option and 4 for the field.

The *card*'s rule line SHALL name that life in words ("one action, 1 hour"), and the session's record of the confirmation and its mark SHALL keep it.
Every check of age SHALL use that confirmation's own life: the guard's spend, the *[bridge](../../../../../docs/glossary.md#bridge)*'s reading of a late press, its close of the *card* at the end of the life and the default wait of `aimost confirm`.

A record or a mark written by an older release, which carries no life, SHALL live 15 minutes, what its *card* showed, whatever the setting says now.
The default wait of `aimost confirm` SHALL be the life, at most 15 minutes: a longer life leaves the *card* open after the wait, and a later press comes as an event.
The refusals and the notices of age SHALL name the life they apply ("used or older than 1 hour").

**The life is bound to the *card*.** The *bridge* SHALL send the life beside the description in its *card* request (`life_s`), never inside it, and SHALL take as the confirmation's life the one the drawn *card* names.
An *[edge](../../../../../docs/glossary.md#edge)* older than this requirement ignores `life_s` and draws 15 minutes; the confirmation then lives 15 minutes, and `aimost confirm` SHALL say so.
A mark whose life differs from the one its *card*'s rule line named MUST NOT be attested, because the *edge*'s record carries the rule line the presser saw.

#### Scenario: an hour, and the default
- **WHEN** the *owner* presses ✅ on a confirmation asked with `--ttl 3600`, and on one asked with no life, and the session runs each command 20 minutes later
- **THEN** the first goes through, and the second is refused as "used or older than 15 minutes"
Test: `tests/test_confirm.py` (RequestAttested.test_a_confirmation_of_an_hour_is_usable_after_twenty_minutes), `tests/test_hooks.py` (ConfirmGuard.test_a_confirmation_of_its_own_life)

#### Scenario: where the life comes from
- **WHEN** a confirmation is asked with no life, with `AIMOST_CONFIRM_TTL_S=1800`, with that setting set to `nan`, with `ttl` 7200 in the description, and with that description and `--ttl 600`
- **THEN** it lives 900, 1800, 900, 7200 and 600 seconds
Test: `tests/test_confirm.py` (RequestAttested.test_the_life_comes_from_the_description_and_the_setting, Life)

#### Scenario: a life that is not one
- **WHEN** a session runs `aimost confirm --ttl x`, or a description carries `"ttl": "an hour"`
- **THEN** exit code 2 for the option and 4 for the description, and nothing is posted
Test: `tests/test_confirm_spec.py` (Cli.test_a_ttl_that_is_not_a_life, Check.test_the_life_of_the_confirmation), `tests/test_confirm.py` (RequestAttested.test_a_life_that_is_not_one_is_refused_before_the_post)

#### Scenario: a long life does not hold the command
- **WHEN** a session runs `aimost confirm --ttl 604800`, and nobody presses within 15 minutes
- **THEN** the command ends with exit code 2 saying the *card* stays open for 7 days, and the *card* keeps its buttons
Test: `tests/test_confirm.py` (RequestAttested.test_the_default_wait_is_at_most_fifteen_minutes, Life.test_words_and_a_records_life)

#### Scenario: a mark of an older release
- **WHEN** `AIMOST_CONFIRM_TTL_S` is 3600, and a mark written before this change, on a *card* that showed 15 minutes, is spent 20 minutes after the press
- **THEN** refused as "used or older than 15 minutes"
Test: `tests/test_confirm.py` (RequestAttested.test_a_mark_of_an_older_release_lives_fifteen_minutes)

#### Scenario: a mark given a longer life
- **WHEN** the *owner* pressed ✅ on a *card* that named 15 minutes, and the session sets the life in its mark file to an hour and runs the command 20 minutes later
- **THEN** refused as not attested
Test: `tests/test_confirm.py` (RequestAttested.test_a_mark_given_a_longer_life_does_not_check)

#### Scenario: an edge older than the life
- **WHEN** a session asks `--ttl 3600` through an *edge* that draws its own 15 minutes
- **THEN** the *card* names 15 minutes, `aimost confirm` says the confirmation lives 15 minutes as the *card* says, and the command is refused 20 minutes after the press
Test: `tests/test_confirm.py` (RequestAttested.test_an_edge_that_takes_no_life_draws_fifteen_minutes)
