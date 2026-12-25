## MODIFIED Requirements

### Requirement: A question has addressees
A `--ask` question SHALL have addressees: in a direct message by default — the *owner* (or the person of that DM); in a channel `--to` MUST be given (otherwise exit code 2, no post).
Buttons MUST be accepted only from those who may answer it: its addressees and the asking role's *owner*, *[co-owners](../../../../../docs/glossary.md#co-owner)* and *[confirmers](../../../../../docs/glossary.md#confirmer)*; the *edge* refuses an outsider's press with a hint, the *bridge* does not count it, an outsider's answer MUST NOT close a question to the *owner*.

#### Scenario: a non-addressee presses
- **WHEN** a question "ready to merge?"
  to an MR author with `--to`, and an outsider presses a button
- **THEN** hint "your opinion — in the thread", the answer does not count
Test: `tests/test_questions.py` (Render — addressees in the button context); the edge's refusal and the bridge's count — Oracle: `chat-ask-to.test.sh`

#### Scenario: a channel question without addressees
- **WHEN** `--ask` in a channel without `--to`
- **THEN** exit code 2, no post
Test: `tests/test_post.py` (Asks.test_channel_ask_needs_to_and_flags_after_ask)

### Requirement: The owner declines a question
Every question *[card](../../../../../docs/glossary.md#card)* SHALL carry a "🚫 Decline" button, whatever `ASK_BUTTON` says; those who may answer the question — its addressees and the asking role's *owner*, *co-owners* and *[confirmers](../../../../../docs/glossary.md#confirmer)* — MAY press it, and a press by anyone else MUST NOT count.
The *edge* SHALL record the press as an `answer` record with `declined: true` and no option, and SHALL redraw its *card* closed, "🚫 declined — @<who>", without buttons; no reason is asked.
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL put one `answer` event marked `declined`, without an option, into the asking session's inbox, and SHALL take the question as closed: the registry, the "Waiting for you" pin and the *[reminder](../../../../../docs/glossary.md#reminder)* to cancel hanging questions treat it as closed, and a later press MUST NOT reach the inbox.
A confirmation *card* SHALL NOT carry it; its "❌ Cancel" is the *owner*'s no.

#### Scenario: the owner declines
- **WHEN** the *owner* presses "🚫 Decline" on a question *card* of two parts with one part answered
- **THEN** the *card* reads "🚫 declined — @*owner*" without buttons, the session gets one `answer` event marked `declined` with no option, and the question leaves "Waiting for you"
Test: NEW — `tests/test_edge.py` (EdgeCards.test_decline_closes_the_card), `tests/test_waiting.py` (EdgeCard.test_a_decline_closes_the_question)

#### Scenario: a non-addressee declines
- **WHEN** a *[person](../../../../../docs/glossary.md#person)* who is not an addressee presses "🚫 Decline"
- **THEN** the *edge* answers that the question is for its addressees, records nothing, and the question stays open
Test: NEW — `tests/test_edge.py` (EdgeCards.test_a_non_addressee_cannot_decline)

### Requirement: Discuss a question in a direct message
A `--ask` question outside a direct message SHALL have one button "💬 discuss in DM".
A press by an addressee, or by the asking role's *owner*, *co-owner* or *[confirmer](../../../../../docs/glossary.md#confirmer)*, SHALL open a new thread "Discussion: <first line of the question> — <link to the original post>" in their DM with the session's *bot*.
That press SHALL also post one line "discussion moved to DM with @<who>" into the original thread and put a `discuss` event with the DM thread into the session's inbox.

#### Scenario: an addressee opens a discussion
- **WHEN** an addressee of a channel question presses "💬 discuss in DM"
- **THEN** a "Discussion: …" post in their DM with the *bot*, a line in the original thread, a `discuss` event in the inbox
Test: `tests/test_waiting.py` (Real.test_discussion_in_a_dm, EdgeCard.test_a_confirmer_opens_a_discussion)

### Requirement: A discussion does not break the question
Answer buttons MUST stay live after a discussion is opened.
A press by anyone who may not answer the question MUST NOT open a discussion; a repeated press by the same person MUST NOT open a second thread.

#### Scenario: a non-addressee presses
- **WHEN** someone who is not an addressee presses the discuss button
- **THEN** a hint, no DM post, no event
Test: `tests/test_waiting.py` (Real.test_discussion_in_a_dm); the hint — the edge

## ADDED Requirements

### Requirement: A role's owner, co-owners and confirmers answer its questions
A question *card* of a role SHALL accept presses from the role's *[owner](../../../../../docs/glossary.md#owner)*, *co-owners* and *[confirmers](../../../../../docs/glossary.md#confirmer)* on the same terms as its addressees, without naming them in `--to`.
The *[edge](../../../../../docs/glossary.md#edge)* SHALL read their chat ids from the asking *[bot](../../../../../docs/glossary.md#bot)*'s heartbeat (`confirmers`); a missing or stale heartbeat leaves only the addressees.
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL count an answer, a decline, a discussion, a question about the *card* and a sent batch from those people likewise, with the sender role `person` unless the presser is the *owner* or a *co-owner*.
A sink question stays with the *owner* only, and a confirmation *card* keeps its own allowed list.

#### Scenario: a confirmer answers and declines
- **WHEN** a question *card* is addressed to someone else, and a *confirmer* of the asking role presses an option or "🚫 Decline"
- **THEN** the *edge* records the press, the *bridge* puts one `answer` event into the asking session's inbox, and a decline closes the question
Test: `tests/test_edge.py` (Addressees.test_a_confirmer_of_the_asking_role_presses, EdgeCards.test_a_confirmer_of_the_asking_role_declines, EdgeCards.test_a_confirmer_of_the_asking_role_answers_in_a_dialog), `tests/test_waiting.py` (EdgeCard.test_a_confirmer_answers_the_roles_question, EdgeCard.test_a_confirmer_declines_the_roles_question)

#### Scenario: a confirmer discusses or asks about the card
- **WHEN** a *confirmer* of the asking role presses "💬 discuss in DM" or "❓" on the role's question *card*
- **THEN** the discussion opens in their DM or the question reaches the session, with the sender role `person`
Test: `tests/test_edge.py` (EdgeCards.test_a_confirmer_of_the_asking_role_asks_about_the_card), `tests/test_waiting.py` (EdgeCard.test_a_confirmer_opens_a_discussion, QuestionButton.test_a_confirmer_asks_about_the_card)

#### Scenario: an outsider still presses in vain
- **WHEN** someone who is neither an addressee nor in the asking *bot*'s fresh heartbeat presses the *card*
- **THEN** the *edge* refuses the press, records nothing, and the *bridge* counts nothing
Test: `tests/test_edge.py` (Addressees.test_a_stale_or_missing_heartbeat_leaves_only_addressees, EdgeCards.test_a_non_addressee_cannot_decline), `tests/test_waiting.py` (EdgeCard.test_a_non_addressee_decline_does_not_close, EdgeCard.test_a_send_by_someone_not_allowed_does_not_count, QuestionButton.test_a_stranger_may_not_ask)
