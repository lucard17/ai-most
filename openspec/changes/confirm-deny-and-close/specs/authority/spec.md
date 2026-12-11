## ADDED Requirements

### Requirement: A confirmation is not asked for a command that never runs
`aimost confirm` SHALL refuse with exit code 4, before anything is posted, when an entry of `commands` matches a pattern of `confirm-deny` (the *[owner](../../../../../docs/glossary.md#owner)*'s file plus the built-in patterns).
The refusal SHALL name the entry, the pattern and the pattern's hint, if it has one.
It SHALL refuse in any turn, as a confirmation of a denied command never lets it through.
`steps` and `merges` MUST NOT be matched against `confirm-deny`: a step is words, and a step that looks like a command is already refused.

A line `# hint: <text>` in `confirm-deny` SHALL give its text as the hint of the first pattern line after it, when no blank line stands between them.
Every other comment line SHALL stay free text that means nothing, so a file written before this rule keeps its meaning.
The guard's refusal of a denied command in a chat-started turn SHALL name the pattern's hint too.

#### Scenario: a card for a database write
- **WHEN** `confirm-deny` holds `# hint: write a migration and ask the owner to run it` above `\bpsql\b.*\bdelete\b`, and a session runs `aimost confirm` with `commands` = [`deploy.sh prod`, `psql -c "delete from jobs"`]
- **THEN** exit code 4, no *[card](../../../../../docs/glossary.md#card)* is posted, and the refusal names `commands[2]`, the pattern and "write a migration and ask the *owner* to run it"
Test: NEW — `tests/test_confirm.py` (Deny.test_a_denied_command_is_refused_before_the_post)

#### Scenario: an old deny file
- **WHEN** `confirm-deny` holds a free comment `# no writes from chat` above a pattern, and the guard refuses a command that matches it
- **THEN** the refusal is the one it was, with no hint
Test: NEW — `tests/test_confirm.py` (Deny.test_a_free_comment_is_not_a_hint), `tests/test_hooks.py` (ConfirmGuard.test_the_deny_refusal_names_the_hint)

#### Scenario: a step in words
- **WHEN** a step says "delete the old rows of the report table" and `commands` hold none that `confirm-deny` matches
- **THEN** the *card* is posted
Test: NEW — `tests/test_confirm.py` (Deny.test_steps_are_not_matched)

### Requirement: A session closes its confirmation card
`aimost post --cancel <confirmation id|post id> "<why>"` SHALL close the role's own confirmation *card* in place: the *[edge](../../../../../docs/glossary.md#edge)* removes the buttons and adds "⏹ cancelled: <why>".
A confirmation id SHALL be found through what the confirmation waits for after `aimost confirm` stopped waiting; a post id SHALL be taken when the post is a confirmation *card* of the *[edge account](../../../../../docs/glossary.md#edge-account)* whose requester is the role's *[bot](../../../../../docs/glossary.md#bot)*.
The `ask-` form and a question's post id SHALL cancel a question as before.

The command SHALL refuse, closing nothing:
- with exit code 3 a *card* another role asked for;
- with exit code 2 a confirmation pressed already, ✅ or ❌, naming the answer; the session's mark, if any, stays;
- with exit code 2 a confirmation id with nothing to find, saying that a confirmed one has its mark and that a *card* still waited for is named by its post id.

After the close nothing about the confirmation SHALL be waited for, so no later pass of the *[bridge](../../../../../docs/glossary.md#bridge)* closes the *card* again.
A waiting `aimost confirm` whose *card* was closed SHALL stop with exit code 2 naming the outcome.

#### Scenario: the session drops its action
- **WHEN** a session asked to confirm a deploy, stopped waiting, then decided the deploy is not needed and runs `aimost post --cancel 3fa9c1d2 "the fix went into the next release"`
- **THEN** the *card* shows "⏹ cancelled: the fix went into the next release" with no buttons, and a press on it is not taken
Test: NEW — `tests/test_post.py` (CancelConfirm.test_a_confirmation_id_closes_the_card), `tests/test_edge.py` (EdgeCards.test_a_closed_confirmation_takes_no_press)

#### Scenario: by the post id while the wait runs
- **WHEN** `aimost confirm` runs in the background, and the session runs `aimost post --cancel <the post id of its waiting line> "moot"`
- **THEN** the *card* is closed, and the waiting `aimost confirm` stops with exit code 2 and "⏹ cancelled: moot"
Test: NEW — `tests/test_post.py` (CancelConfirm.test_a_post_id_closes_the_card), `tests/test_confirm.py` (EdgeCard.test_a_closed_card_ends_the_wait)

#### Scenario: already confirmed
- **WHEN** the *owner* pressed ✅, and the session runs `aimost post --cancel <id> "moot"`
- **THEN** exit code 2, the *card* keeps "✅ confirmed", and the mark stays
Test: NEW — `tests/test_post.py` (CancelConfirm.test_a_pressed_confirmation_is_not_closed)

#### Scenario: another role's card
- **WHEN** a session runs `aimost post --cancel <post id>` on a confirmation *card* another role's *bot* asked for
- **THEN** exit code 3, nothing changes
Test: NEW — `tests/test_post.py` (CancelConfirm.test_another_roles_card_is_refused)

### Requirement: A confirmation card closes at the end of its life
When the life of a confirmation, 15 minutes from the post of its *card*, is over with no press, the *card* SHALL be closed with "⌛ expired without an answer" by a request of kind `close`.
`aimost confirm` SHALL send it when its wait reaches the end of the life; its default wait is the life, measured from the post.
For a shorter wait the *bridge* SHALL send it on its first pass after the end of the life, for the confirmations of its connection.

The *bridge* SHALL read the presses on the *card* first: a pressed *card* is not closed, and its press is told as before.
With the *edge* not answering, the *bridge* SHALL try again on the next pass, for as long as it keeps what the confirmation waits for.
A closed *card* SHALL be waited for no more.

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

## MODIFIED Requirements

### Requirement: A press on a confirmation reaches the session
When a press on a confirmation *[card](../../../../../docs/glossary.md#card)* counts — ✅ or ❌, by the *[owner](../../../../../docs/glossary.md#owner)*, a *[co-owner](../../../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../../../docs/glossary.md#confirmer)* of the role — the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL put one `answer` event into the inbox of the session that asked, once per record.
The event SHALL name the confirmation's id, its action and who pressed, and say what follows.
After ✅ that is to repeat the command with `AIMOST_CONFIRM=<id>`; after ❌, not to run it.

On ✅ the *bridge* SHALL write the session's local mark of the confirmation from the *[edge](../../../../../docs/glossary.md#edge)*'s record, the same mark `aimost confirm` writes when it sees the press, so that the repeated command passes.
A press later than the life of a confirmation (15 minutes from the *card*'s post) SHALL write no mark, and its event SHALL say to ask again.
The end of the wait of `aimost confirm` MUST NOT close the *card* while the life of the confirmation lasts: it SHALL say that a later press comes as an event.

The event is a notice and MUST NOT count as a confirmation: a command passes only through the mark written from the *edge*'s record of the press, as before.
A press that does not count (by someone not allowed, on a *card* someone edited) MUST NOT put an event.

#### Scenario: the owner presses ✅ while the session is idle
- **WHEN** a session asked to confirm a merge, stopped waiting and ended its turn, and the *owner* presses ✅
- **THEN** one `answer` event names the confirmation and says to repeat the command with `AIMOST_CONFIRM=<id>`, the session is woken for it, and the repeated command passes
Test: `tests/test_confirm.py` (EdgeCard.test_a_press_puts_one_event, EdgeCard.test_the_end_of_the_wait_leaves_the_card_open), `tests/test_link.py` (EdgeCards.test_a_press_on_a_confirmation_reaches_the_late_reader)

#### Scenario: a press after the life of a confirmation
- **WHEN** the *owner* presses ✅ 20 minutes after the *card* was posted
- **THEN** the event says the confirmation is too old and to ask again, and `AIMOST_CONFIRM=<id>` is refused
Test: `tests/test_confirm.py` (EdgeCard.test_a_late_press_writes_no_mark)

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
