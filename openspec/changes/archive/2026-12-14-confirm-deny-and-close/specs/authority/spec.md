## ADDED Requirements

### Requirement: A confirmation is not asked for a command that never runs
`aimost confirm` SHALL refuse with exit code 4, before anything is posted, when an entry of `commands` matches a pattern of `confirm-deny` (the *[owner](../../../../../../docs/glossary.md#owner)*'s file plus the built-in patterns).
The refusal SHALL name the entry, the pattern and the pattern's hint, if it has one.
It SHALL refuse in any turn, as a confirmation of a denied command never lets it through.
`steps` and `merges` MUST NOT be matched against `confirm-deny`: a step is words, and a step that looks like a command is already refused.

A line `# hint: <text>` in `confirm-deny` SHALL give its text as the hint of the first pattern line after it, when no blank line stands between them.
Every other comment line SHALL stay free text that means nothing, so a file written before this rule keeps its meaning.
The guard's refusal of a denied command in a chat-started turn SHALL name the pattern's hint too.
`confirm-patterns` SHALL take no hints: a `# hint:` line there is a free comment like any other.

#### Scenario: a card for a database write
- **WHEN** `confirm-deny` holds `# hint: write a migration and ask the owner to run it` above `\bpsql\b.*\bdelete\b`, and a session runs `aimost confirm` with `commands` = [`deploy.sh prod`, `psql -c "delete from jobs"`]
- **THEN** exit code 4, no *[card](../../../../../../docs/glossary.md#card)* is posted, and the refusal names `commands[2]`, the pattern and "write a migration and ask the *owner* to run it"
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
`aimost post --cancel <confirmation id|post id> "<why>"` SHALL close the role's own confirmation *card* in place: the *[edge](../../../../../../docs/glossary.md#edge)* removes the buttons and adds "⏹ cancelled: <why>".
A confirmation id SHALL be found through the session's record of the confirmation, from the post of its *card* on; a post id SHALL be taken when the post is a confirmation *card* of the *[edge account](../../../../../../docs/glossary.md#edge-account)* whose requester is the role's *[bot](../../../../../../docs/glossary.md#bot)*.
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

After the close the record SHALL hold it, so no later pass of the *[bridge](../../../../../../docs/glossary.md#bridge)* closes the *card* again.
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

## MODIFIED Requirements

### Requirement: A press on a confirmation reaches the session
When a press on a confirmation *[card](../../../../../../docs/glossary.md#card)* counts — ✅ or ❌, by the *[owner](../../../../../../docs/glossary.md#owner)*, a *[co-owner](../../../../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../../../../docs/glossary.md#confirmer)* of the role — the *[bridge](../../../../../../docs/glossary.md#bridge)* SHALL put one `answer` event into the inbox of the session that asked, once per record.
The event SHALL name the confirmation's id, its action and who pressed, and say what follows.
After ✅ that is to repeat the command with `AIMOST_CONFIRM=<id>`; after ❌, not to run it.

On ✅ the *bridge* SHALL write the session's local mark of the confirmation from the *[edge](../../../../../../docs/glossary.md#edge)*'s record, the same mark `aimost confirm` writes when it sees the press, so that the repeated command passes.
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
