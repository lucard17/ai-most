## MODIFIED Requirements

### Requirement: A card to the owner is refused where the terminal is the place to ask
Where the ask guard lets the terminal question dialog through, the question SHALL be asked in the terminal, and its *[card](../../../../../docs/glossary.md#card)* in chat SHALL be the *[mirror card](../../../../../docs/glossary.md#mirror-card)* the *[bridge](../../../../../docs/glossary.md#bridge)* posts itself (`questions`: a question asked in the terminal gets a *mirror card*).
A shell command `aimost post … --ask` addressed to the *[owner](../../../../../docs/glossary.md#owner)* there SHALL be refused: it would be a second *card* for the same question and split its answers.
That is a session whose label is `cli`, and a session in `auto` with a *[bot](../../../../../docs/glossary.md#bot)* when the *owner* typed into it after their latest chat word.
The refusal SHALL say that the session asks in the terminal with the question dialog and ends the turn, that the *bridge* posts the question's mirror in chat itself, and that `/session-config mode chat` sends questions to chat.

A question is addressed to the *owner* when it has no `--to`, or when its `--to` names the *owner*.
These pass as before:
- a question whose `--to` names only other people;
- `aimost confirm` and a post without `--ask`;
- a subagent's call, as for the question dialog.

#### Scenario: a session in cli posts a card to the owner
- **WHEN** a session labelled `cli` runs `aimost post --via c --ask "Merge X?"
  "1" "2"` with no `--to`
- **THEN** refused; the reason says to ask in the terminal and end the turn, and that the *bridge* posts the mirror itself
Test: `tests/test_hooks.py` (AskGuard.test_a_card_to_the_owner_is_refused_in_cli)

#### Scenario: a session in cli asks a colleague
- **WHEN** a session labelled `cli` runs `aimost post --thread t --to colleague --ask "Ready?"
  "1" "2"`
- **THEN** it goes through
Test: `tests/test_hooks.py` (AskGuard.test_a_card_to_a_colleague_passes_in_cli)

#### Scenario: auto, the owner typed last
- **WHEN** a session in `auto` with a *bot* got the *owner*'s chat message at 10:00, the *owner* typed into its terminal at 10:05, and the session posts a *card* to the *owner*
- **THEN** refused, as the question dialog would be let through; had the chat message come at 10:10, the *card* would go through
Test: `tests/test_hooks.py` (AskGuardAuto.test_a_card_to_the_owner_is_refused_when_the_owner_typed_last)

## ADDED Requirements

### Requirement: A session does not answer its own question
In a role session's shell tool, `aimost ask new` and `aimost ask answer` SHALL be refused by the ask guard: the *bridge*'s hooks and a local panel call them, not the session.
The refusal SHALL name what passes: `aimost ask ls`, `aimost ask show` and `aimost ask cancel`, and the terminal dialog for asking.
A subagent's call SHALL be refused the same way.
This guard is against a session steered by injected text; a hostile process of the same operating-system user is outside the threat model.

#### Scenario: a session answers itself
- **WHEN** session `ops` runs `aimost ask answer ask-1 --option 1 --where panel` in its shell tool
- **THEN** refused; the record stays open
Test: `tests/test_hooks.py` (AskCommandGuard) — NEW

#### Scenario: a session lists its questions
- **WHEN** session `ops` runs `aimost ask ls --open --json`
- **THEN** it goes through
Test: `tests/test_hooks.py` (AskCommandGuard) — NEW

### Requirement: A panel answer is the owner's word only without a card
An answer given with `aimost ask answer --where panel` SHALL weigh as the *owner*'s word, as the *owner* typing in the terminal does, only for a question without a *card*.
For a question with a *card* it SHALL be refused with the *card*'s link: the *owner*'s word on a *card* comes only from what the chat server attests.
A confirmation (`aimost confirm`) SHALL have no mirror and no answer outside its *card*.

#### Scenario: a question without a card
- **WHEN** a panel answers `ask-1`, which has no *card*
- **THEN** the role's inbox gets an `answer` event with sender role `owner`
Test: `tests/test_ask_cli.py` (PanelWeight) — NEW

#### Scenario: a question with a card
- **WHEN** a panel answers `ask-2`, whose mirror *card* is open in chat
- **THEN** refused with the *card*'s link; no event is put
Test: `tests/test_ask_cli.py` (PanelWeight) — NEW
