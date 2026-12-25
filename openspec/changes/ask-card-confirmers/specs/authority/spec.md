## MODIFIED Requirements

### Requirement: The owner's word comes only from what the chat server attests
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL accept a confirmation, an answer, a command or any other word as the *[owner](../../../../../docs/glossary.md#owner)*'s only when the chat server attests who gave it.
Attested words are a post authored by the *owner*'s human account, a reaction by the *owner*'s account, or a record of a button press by the *[edge account](../../../../../docs/glossary.md#edge-account)* — a post it authored, or an entry of `aimost_presses` in a *[card](../../../../../docs/glossary.md#card)* it authored.

The words counted as the *owner*'s are those of the *owner* and, within their role, of the role's *[co-owners](../../../../../docs/glossary.md#co-owner)*, as the canon of this spec already says.
A press on a confirmation also counts from the role's *[confirmers](../../../../../docs/glossary.md#confirmer)*, and a press on a question from its addressees or the role's *owner*, *co-owners* and *confirmers*.
Each is checked by the user id the *[edge](../../../../../docs/glossary.md#edge)*'s record carries against the allowed set (*owner*, *co-owners*, *confirmers*, and the question's addressees), never against a login string or a property of the post.

The *edge account*'s id SHALL be what the chat server says belongs to the `EDGE_ACCOUNT` login (the remembered id is a hint that the server confirms, and a session can write the file that holds it).
The *owner* SHALL be identified by the account id the connection remembers, never by a login string.
A *[bot](../../../../../docs/glossary.md#bot)* SHALL be any account the server flags as a *bot* or that the connection lists among its *bots*, other than the *edge account*.
The connection names the *edge account* by `EDGE_ACCOUNT`, and the *bridge* identifies it by the id it resolved once, whichever kind the account is.

An `aimost_presses` list on a post of any author other than the *edge account* MUST NOT count as a record.
The *bridge* MUST NOT take as proof the properties of a post a *bot* authored, a signature made with a secret the session can read, a file in the state directory, or the session's own inbox.
A *bot*'s post, edit or file is never evidence of the *owner*.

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
Test: NEW `tests/test_attest.py` (Records.test_a_press_list_on_a_bot_post_is_not_a_record)

#### Scenario: a confirmation recorded in its card
- **WHEN** `EDGE_PRESS_POSTS` is `off` and the *owner* presses "✅ Confirm" on the *edge*'s confirmation *card*
- **THEN** `aimost confirm` returns 0 and the confirmation is spent once, as with a record post
Test: NEW `tests/test_confirm.py` (RequestAttested.test_a_record_in_the_card_confirms)

#### Scenario: a confirmer answers a question of the role
- **WHEN** a *[confirmer](../../../../../docs/glossary.md#confirmer)* of a role presses an option of its question *card*
- **THEN** the press counts, by the user id the *edge*'s record carries, and the event keeps the sender role `person`
Test: `tests/test_waiting.py` (EdgeCard.test_a_confirmer_answers_the_roles_question), `tests/test_edge.py` (Addressees.test_a_confirmer_of_the_asking_role_presses)
