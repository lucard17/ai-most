## MODIFIED Requirements

### Requirement: A panel answer is the owner's word
An answer given with `aimost ask answer --where panel` SHALL weigh as the *[owner](../../../../../docs/glossary.md#owner)*'s word, as the *[owner](../../../../../docs/glossary.md#owner)* typing in the terminal does, for a question with or without a *[card](../../../../../docs/glossary.md#card)*.
For a question with a *[card](../../../../../docs/glossary.md#card)* it SHALL close the *[card](../../../../../docs/glossary.md#card)* as answered in the panel (the *[edge](../../../../../docs/glossary.md#edge)*'s `answered` close, `where: panel`) before the `answer` event is put.
A press the *[edge](../../../../../docs/glossary.md#edge)* recorded before that close SHALL win as chat's answer, as for a terminal answer.
A confirmation (`aimost confirm`) SHALL have no mirror and no answer outside its *[card](../../../../../docs/glossary.md#card)*.

This requirement replaces `A panel answer is the owner's word only without a card` of change `ask-mirror`.

#### Scenario: a question without a card
- **WHEN** a panel answers `ask-1`, which has no *[card](../../../../../docs/glossary.md#card)*
- **THEN** the role's inbox gets an `answer` event with sender role `owner`
Test: `tests/test_ask_cli.py` (PanelWeight.test_a_question_without_a_card)

#### Scenario: a question with a card
- **WHEN** a panel answers `ask-2`, whose mirror *[card](../../../../../docs/glossary.md#card)* is open in chat
- **THEN** the *[card](../../../../../docs/glossary.md#card)* closes with `✅ Ответ дан в панели: <answer>` and no buttons, a later press on it is refused by the *[edge](../../../../../docs/glossary.md#edge)*, and the role's inbox gets the `answer` event
Test: `tests/test_ask_cli.py` (PanelWeight.test_a_question_with_a_card)
