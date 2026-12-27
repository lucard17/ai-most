## ADDED Requirements

### Requirement: A change of a connection from chat needs the owner's button
`aimost connection set` and `aimost connection unset` SHALL be a built-in pattern of the confirmation guard, in force also where the *[owner](../../../../../docs/glossary.md#owner)*'s own `confirm-patterns` file does not name it.
The command SHALL take its action only as its first word, and the pattern SHALL also match an action in quotes and one after a line continuation, so that no ordinary spelling passes by accident.
The pattern SHALL cover every key, because a key that is not secret may still say whose word counts or where the *[bot](../../../../../docs/glossary.md#bot)* tokens are sent.

In a peer's turn `aimost connection ls` and `aimost connection show` alone SHALL pass as reading; any other action SHALL be refused as writing unless the *owner* confirmed it.

#### Scenario: a confirmer named from chat
- **WHEN** a turn was started by the *owner*'s chat message, the session's mode is `chat`, and it runs `aimost connection set work CONFIRMERS "ops:bob"` without a confirmation
- **THEN** refused with the way to ask for the button; with a confirmation that lists the command it goes through once
Test: NEW `tests/test_hooks.py` (ConfirmGuard.test_a_connection_change_needs_the_button)

#### Scenario: other spellings
- **WHEN** in such a turn the session runs `aimost connection 'set' …`, or breaks the line with a backslash before `set`; and when it runs `aimost connection --json set …`
- **THEN** the first two are refused by the guard, and the command itself refuses the third with exit 2 and changes nothing
Test: NEW `tests/test_hooks.py` (ConfirmGuard.test_a_connection_change_in_other_spellings)

#### Scenario: the owner types in the terminal
- **WHEN** the *owner*'s own typed turn runs the same command
- **THEN** it goes through without a button
Test: NEW `tests/test_hooks.py` (ConfirmGuard.test_a_connection_change_passes_in_a_typed_turn)

#### Scenario: a peer's turn
- **WHEN** a peer's post started the turn, and the session runs `aimost connection show work`, then `aimost connection unset work HOURS`
- **THEN** the first goes through, the second is refused
Test: NEW `tests/test_hooks.py` (PeerGuard.test_a_connection_is_read_not_changed)
