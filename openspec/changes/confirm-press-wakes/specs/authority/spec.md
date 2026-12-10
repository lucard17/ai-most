## ADDED Requirements

### Requirement: A press on a confirmation reaches the session
When a press on a confirmation *[card](../../../../../docs/glossary.md#card)* counts — ✅ or ❌, by the *[owner](../../../../../docs/glossary.md#owner)*, a *[co-owner](../../../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../../../docs/glossary.md#confirmer)* of the role — the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL put one `answer` event into the inbox of the session that asked, once per record.
The event SHALL name the confirmation's id, its action and who pressed, and say what follows.
After ✅ that is to repeat the command with `AIMOST_CONFIRM=<id>`; after ❌, not to run it.

The event is a notice and MUST NOT count as a confirmation: a command passes only through the *[edge](../../../../../docs/glossary.md#edge)*'s record of the press, as before.
A press that does not count (by someone not allowed, on a *card* someone edited) MUST NOT put an event.

#### Scenario: the owner presses ✅ while the session is idle
- **WHEN** a session asked to confirm a merge, stopped waiting and ended its turn, and the *owner* presses ✅
- **THEN** one `answer` event names the confirmation and says to repeat the command with `AIMOST_CONFIRM=<id>`, and the session is woken for it
Test: NEW — `tests/test_waiting.py` (ConfirmPress.test_a_press_puts_one_event)

#### Scenario: a decline
- **WHEN** the *owner* presses ❌ on a confirmation
- **THEN** one event says the action is declined and is not to run
Test: NEW — `tests/test_waiting.py` (ConfirmPress.test_a_decline_puts_one_event)

#### Scenario: the event is not a confirmation
- **WHEN** an event of the same text lands in the inbox without the *edge*'s record, and the session runs the command with `AIMOST_CONFIRM=<id>`
- **THEN** refused as an unconfirmed action
Test: NEW — `tests/test_confirm.py` (RequestAttested.test_an_inbox_event_does_not_confirm)
