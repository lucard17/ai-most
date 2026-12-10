## ADDED Requirements

### Requirement: A press on a confirmation reaches the session
When a press on a confirmation *[card](../../../../../docs/glossary.md#card)* counts — ✅ or ❌, by the *[owner](../../../../../docs/glossary.md#owner)*, a *[co-owner](../../../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../../../docs/glossary.md#confirmer)* of the role — the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL put one `answer` event into the inbox of the session that asked, once per record.
The event SHALL name the confirmation's id, its action and who pressed, and say what follows.
After ✅ that is to repeat the command with `AIMOST_CONFIRM=<id>`; after ❌, not to run it.

On ✅ the *bridge* SHALL write the session's local mark of the confirmation from the *[edge](../../../../../docs/glossary.md#edge)*'s record, the same mark `aimost confirm` writes when it sees the press, so that the repeated command passes.
A press later than the life of a confirmation (15 minutes from the *card*'s post) SHALL write no mark, and its event SHALL say to ask again.
The end of the wait of `aimost confirm` MUST NOT close the *card*: it SHALL say that a later press comes as an event.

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
