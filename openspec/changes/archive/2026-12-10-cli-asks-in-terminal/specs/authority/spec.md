## ADDED Requirements

### Requirement: A card to the owner is refused where the terminal is the place to ask
Where the ask guard lets the terminal question dialog through, a shell command `aimost post … --ask` addressed to the *[owner](../../../../../docs/glossary.md#owner)* SHALL be refused: the question *[card](../../../../../docs/glossary.md#card)* would go to chat.
That is a session whose label is `cli`, and a session in `auto` with a *[bot](../../../../../docs/glossary.md#bot)* when the *owner* typed into it after their latest chat word.
The refusal SHALL say that the session asks in the terminal with the question dialog and ends the turn, and that `/session-config mode chat` sends questions to chat.

A question is addressed to the *owner* when it has no `--to`, or when its `--to` names the *owner*.
These pass as before:
- a question whose `--to` names only other people;
- `aimost confirm` and a post without `--ask`;
- a subagent's call, as for the question dialog.

#### Scenario: a session in cli posts a card to the owner
- **WHEN** a session labelled `cli` runs `aimost post --via c --ask "Merge X?"
  "1" "2"` with no `--to`
- **THEN** refused; the reason says to ask in the terminal and end the turn
Test: NEW — `tests/test_hooks.py` (AskGuard.test_a_card_to_the_owner_is_refused_in_cli)

#### Scenario: a session in cli asks a colleague
- **WHEN** a session labelled `cli` runs `aimost post --thread t --to colleague --ask "Ready?"
  "1" "2"`
- **THEN** it goes through
Test: NEW — `tests/test_hooks.py` (AskGuard.test_a_card_to_a_colleague_passes_in_cli)

#### Scenario: auto, the owner typed last
- **WHEN** a session in `auto` with a *bot* got the *owner*'s chat message at 10:00, the *owner* typed into its terminal at 10:05, and the session posts a *card* to the *owner*
- **THEN** refused, as the question dialog would be let through; had the chat message come at 10:10, the *card* would go through
Test: NEW — `tests/test_hooks.py` (AskGuardAuto.test_a_card_to_the_owner_is_refused_when_the_owner_typed_last)
