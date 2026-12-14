## ADDED Requirements

### Requirement: A closed confirmation card takes no press
When the *[edge](../../../../../../docs/glossary.md#edge)* closes a confirmation *[card](../../../../../../docs/glossary.md#card)* on a request of kind `close`, it SHALL write `aimost_closed` = {`outcome`, `why`, `by`, `at`} into the *card*'s properties in the same write that removes the buttons and adds the outcome line.
A press on a *card* with that mark SHALL get "⏹ This confirmation is closed: <why> — the press is not taken", with no record and no change to the *card*.
A `close` of kind cancelled on a *card* pressed ✅ SHALL keep the text and the outcome line, add "⏹ withdrawn: <why>" and write `aimost_closed` the same way.
Any other `close` of a closed or pressed *card* SHALL change nothing and answer the *card*'s id.

#### Scenario: a press from a stale screen
- **WHEN** the *[owner](../../../../../../docs/glossary.md#owner)*'s client still shows the buttons of a *card* the session cancelled, and the *owner* presses ✅
- **THEN** the press gets "⏹ This confirmation is closed: <why> — the press is not taken", no record is written, and the *card* keeps "⏹ cancelled: <why>"
Test: NEW — `tests/test_edge.py` (EdgeCards.test_a_closed_confirmation_takes_no_press)

#### Scenario: closed twice
- **WHEN** the *[bridge](../../../../../../docs/glossary.md#bridge)* asks to close as expired a *card* the session already cancelled
- **THEN** the *card* keeps "⏹ cancelled: <why>", and the request is answered with its id
Test: NEW — `tests/test_edge.py` (EdgeCards.test_a_second_close_changes_nothing)

#### Scenario: a confirmed card is withdrawn
- **WHEN** the *card* shows "✅ confirmed — @<login>", and its requester asks to close it as cancelled
- **THEN** the *card* keeps that line, gets "⏹ withdrawn: <why>" and `aimost_closed`; a close as expired of the same *card* would change nothing
Test: NEW — `tests/test_edge.py` (EdgeCards.test_a_confirmed_card_is_withdrawn)
