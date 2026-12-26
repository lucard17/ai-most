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
- an answer given with `aimost ask answer --where panel` to a question that has no *card*.

No other local answer counts: a panel answer to a question with a *card*, and `aimost ask new` or `aimost ask answer` from a role session's shell tool, are refused.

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

#### Scenario: a local panel answers
- **WHEN** a local panel answers a question without a *card*, and then another question whose mirror *card* is open
- **THEN** the first answer reaches the role with the *owner*'s weight; the second is refused with the *card*'s link
Test: `tests/test_ask_cli.py` (PanelWeight) — NEW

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
A subagent's call SHALL be refused the same way, although a subagent may open the question dialog: it runs on the same steerable text as its session.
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
