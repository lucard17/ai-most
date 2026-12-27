## ADDED Requirements

### Requirement: A change of a connection from chat needs the owner's button
`aimost connection set` and `aimost connection unset` SHALL be a built-in pattern of the confirmation guard, in force also where the *[owner](../../../../../docs/glossary.md#owner)*'s own `confirm-patterns` file does not name it.
The pattern SHALL cover every key, because a key that is not secret may still say whose word counts or where the *[bot](../../../../../docs/glossary.md#bot)* tokens are sent.

In a peer's turn `aimost connection ls` and `aimost connection show` SHALL pass as reading, and `set` and `unset` SHALL be refused as writing.

#### Scenario: a confirmer named from chat
- **WHEN** a turn was started by the *owner*'s chat message, and the session runs `aimost connection set work CONFIRMERS "ops:bob"` without a confirmation
- **THEN** refused with the way to ask for the button; with a confirmation that lists the command it goes through once
Test: NEW `tests/test_hooks.py` (ConfirmGuard.test_a_connection_change_needs_the_button)

#### Scenario: the owner types in the terminal
- **WHEN** the *owner*'s own typed turn runs the same command
- **THEN** it goes through without a button
Test: NEW `tests/test_hooks.py` (ConfirmGuard.test_a_connection_change_passes_in_a_typed_turn)

#### Scenario: a peer's turn
- **WHEN** a peer's post started the turn, and the session runs `aimost connection show work`, then `aimost connection unset work HOURS`
- **THEN** the first goes through, the second is refused
Test: NEW `tests/test_hooks.py` (PeerGuard.test_a_connection_is_read_not_changed)
