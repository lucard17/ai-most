## RENAMED Requirements

- FROM: `### Requirement: A panel answer is the owner's word only without a card`
- TO: `### Requirement: A panel answer is the owner's word`

## MODIFIED Requirements

### Requirement: The owner's word comes only from what the chat server attests
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL accept a confirmation, an answer, a command or any other word as the *[owner](../../../../../docs/glossary.md#owner)*'s only when the chat server attests who gave it:
- a post authored by the *owner*'s human account;
- a reaction by the *owner*'s account;
- a record of a button press by the *[edge account](../../../../../docs/glossary.md#edge-account)* — a post it authored, or an entry of `aimost_presses` in a *[card](../../../../../docs/glossary.md#card)* it authored.

**Whose words.** The words counted as the *owner*'s are those of the *owner* and, within their role, of the role's *[co-owners](../../../../../docs/glossary.md#co-owner)*, as the canon of this spec already says.
A press on a confirmation also counts from the role's *[confirmers](../../../../../docs/glossary.md#confirmer)*, and a press on a question from its addressees.
Each is checked by the user id the *[edge](../../../../../docs/glossary.md#edge)*'s record carries against the allowed set (*owner*, *co-owners*, *confirmers*), never against a login string or a property of the post.

**Identities.** The *edge account*'s id SHALL be what the chat server says belongs to the `EDGE_ACCOUNT` login: the remembered id is a hint that the server confirms, and a session can write the file that holds it.
The *owner* SHALL be identified by the account id the connection remembers, never by a login string.
A *[bot](../../../../../docs/glossary.md#bot)* SHALL be any account the server flags as a *bot* or that the connection lists among its *bots*, other than the *edge account*, which the connection names by `EDGE_ACCOUNT` and the *bridge* identifies by the id it resolved once, whichever kind the account is.

**Not proof.** An `aimost_presses` list on a post of any author other than the *edge account* MUST NOT count as a record.
The *bridge* MUST NOT take as proof the properties of a post a *bot* authored, a signature made with a secret the session can read, a file in the state directory, or the session's own inbox.
A *bot*'s post, edit or file is never evidence of the *owner*.

**Two local words.** Outside chat, two words SHALL weigh as the *owner*'s, as the *owner* typing into the session's terminal already does:
- the answer given in the terminal question dialog, recorded only by the *bridge*'s hook after that dialog;
- an answer given with `aimost ask answer --where panel` to a question with or without a *card*; for a question with a *card* the *card* is closed as answered in the panel before the `answer` event is put, and a press the *edge* recorded first wins as chat's answer.

No other local answer counts: `aimost ask new` or `aimost ask answer` from a role session's shell tool are refused.

#### Scenario: a bot patches its own confirmation
- **WHEN** a session edits its confirmation post so that the recorded press names the *owner*'s user id
- **THEN** the confirmation does not count and nothing is spent
Test: `tests/test_confirm.py` (RequestAttested.test_a_bot_patches_its_confirmation_to_name_the_owner)

A confirmation of a dangerous action SHALL count only through the *edge*'s record of a button press; a typed `yes` or a reaction MUST NOT confirm it, and a `yes` said for another question counts for nothing.
A typed answer or a reaction counts as the *owner*'s word only for a question that allows free text or a reaction.

#### Scenario: the owner answers
- **WHEN** the *owner* presses a button, types an answer to a question that allows text, or reacts where the post asks for a reaction
- **THEN** the answer counts as the *owner*'s, through the *edge*'s record, the *owner*'s post or the *owner*'s reaction

#### Scenario: a typed yes does not confirm
- **WHEN** the *owner* types `yes` in the thread of a confirmation
- **THEN** the confirmation does not count; only the button does
Test: `tests/test_confirm.py` (RequestAttested.test_a_typed_yes_and_a_yes_for_another_question_confirm_nothing); the owner's typed answer and reaction: `tests/test_link.py` (Trace.test_the_owners_typed_answer_and_reaction_count_as_the_owners_word)

#### Scenario: a bot writes a press list into its own post
- **WHEN** a role's *bot* posts a message whose `aimost_presses` names the *owner*'s user id pressing "yes" on a confirmation
- **THEN** no confirmation counts and nothing is spent
Test: `tests/test_attest.py` (Records.test_a_press_list_on_a_bot_post_is_not_a_record)

#### Scenario: a confirmation recorded in its card
- **WHEN** `EDGE_PRESS_POSTS` is `off` and the *owner* presses "✅ Confirm" on the *edge*'s confirmation *card*
- **THEN** `aimost confirm` returns 0 and the confirmation is spent once, as with a record post
Test: `tests/test_confirm.py` (RequestAttested.test_a_record_in_the_card_confirms)

#### Scenario: a local panel answers
- **WHEN** a local panel answers a question without a *card*, and then another question whose mirror *card* is open
- **THEN** the first answer reaches the role with the *owner*'s weight; the second also reaches it, and its *card* closes as answered in the panel (`✅ Ответ дан в панели: <answer>`)
Test: `tests/test_ask_cli.py` (PanelWeight)

### Requirement: A panel answer is the owner's word
An answer given with `aimost ask answer --where panel` SHALL weigh as the *[owner](../../../../../docs/glossary.md#owner)*'s word, as the *[owner](../../../../../docs/glossary.md#owner)* typing in the terminal does, for a question with or without a *[card](../../../../../docs/glossary.md#card)*.
For a question with a *[card](../../../../../docs/glossary.md#card)* it SHALL close the *[card](../../../../../docs/glossary.md#card)* as answered in the panel (the *[edge](../../../../../docs/glossary.md#edge)*'s `answered` close, `where: panel`) before the `answer` event is put.
A press the *[edge](../../../../../docs/glossary.md#edge)* recorded before that close SHALL win as chat's answer, as for a terminal answer.
A confirmation (`aimost confirm`) SHALL have no mirror and no answer outside its *[card](../../../../../docs/glossary.md#card)*.

#### Scenario: a question without a card
- **WHEN** a panel answers `ask-1`, which has no *[card](../../../../../docs/glossary.md#card)*
- **THEN** the role's inbox gets an `answer` event with sender role `owner`
Test: `tests/test_ask_cli.py` (PanelWeight.test_a_question_without_a_card)

#### Scenario: a question with a card
- **WHEN** a panel answers `ask-2`, whose mirror *[card](../../../../../docs/glossary.md#card)* is open in chat
- **THEN** the *[card](../../../../../docs/glossary.md#card)* closes with `✅ Ответ дан в панели: <answer>` and no buttons, a later press on it is refused by the *[edge](../../../../../docs/glossary.md#edge)*, and the role's inbox gets the `answer` event
Test: `tests/test_ask_cli.py` (PanelWeight.test_a_question_with_a_card)
