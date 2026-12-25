## MODIFIED Requirements

### Requirement: The edge records presses next to the server
The *[edge](../../../../../docs/glossary.md#edge)* SHALL record a choice in the properties of the question or confirmation *[card](../../../../../docs/glossary.md#card)* (`props.aimost_answers`), for display, and SHALL also keep a record of the press.
The record SHALL carry the pressed *card*, the answer, the pressing user's id taken from the chat server's callback, the hash of the *card*'s text, the *[bot](../../../../../docs/glossary.md#bot)* that requested the *card* (`requester`, read from the *card*'s `aimost_card`) and, for a confirmation, the command block the *[owner](../../../../../docs/glossary.md#owner)* saw verbatim and its `merges` line.
All of it SHALL be read from the server at press time and never from the button's context.

**Where the record stands.** The record SHALL be a post of the *[edge account](../../../../../docs/glossary.md#edge-account)* in the *card*'s thread.
When the *edge*'s setting `EDGE_PRESS_POSTS` is `off`, it SHALL instead be an entry of the *card*'s own list `aimost_presses`, written in the same call that displays the choice, with no post; a press on a *bot*'s post (the pin's buttons) SHALL always be recorded by a post.
An entry in a *card* SHALL carry the same fields as a record post, its id `<card post id>:<n>` (`n` counted from 1 in the list) and its time from the *edge*'s clock.

**Which presses count.** A press on a confirmation or question *card* MUST be recorded only when the *card*'s author is the *edge account* itself and the *card*'s `edit_at` is the one the *edge*'s own last write left; a press on a *card* a *bot* drew, or on a *card* someone else edited, MUST NOT be recorded.
The *edge* SHALL write every change to its own *card*, including the choice it displays, through the posts API and keep the `edit_at` that call returns.
On a question *card* it SHALL take the addressees from the *card* and SHALL also accept a press from the asking role's *owner*, *[co-owners](../../../../../docs/glossary.md#co-owner)* and *[confirmers](../../../../../docs/glossary.md#confirmer)*, by the chat ids the asking *bot*'s heartbeat lists in `confirmers`; a missing or stale heartbeat leaves only the addressees.
A press by anyone else MUST NOT be recorded.

**Several questions.** A choice on a question of several parts (questions spec, "Several questions are answered together") SHALL be written as `aimost_choices` on the *card*, for display only: it has no record and counts for nothing.
"📨 Send answers" SHALL be recorded as one `answer` record per sent part, as a single press is, each also carrying `batch` — one id for the send — and `batch_parts`, the parts it sends; the user of every one of them is the presser of 📨.

**Display and proof.** Every property a press writes (`aimost_answers`, `aimost_confirm`, `aimost_waiting_drop`, `aimost_waiting_snooze`, `aimost_discuss`) SHALL be display and a pointer, and the same record SHALL stand behind each.
Whether an answer counts SHALL be decided by the *owner*'s *[bridge](../../../../../docs/glossary.md#bridge)*, from the *edge*'s record and never from the properties of the post.
The *bridge* SHALL count a record of a send only when the records of every part its `batch_parts` names are there, and SHALL never read `aimost_choices`.

#### Scenario: an addressee presses
- **WHEN** an addressee of a question presses a button of the *edge*'s *card*
- **THEN** the *card* shows the choice, the *edge*'s record is in the thread, and the *bridge* puts an `answer` into the asking session's inbox
Test: `test_edge.Addressees`, `test_edge_it.RealEdge.test_a_person_presses_a_button` (oracle `chat-ask-to.test.sh`, `chat-confirm-confirmers.test.sh`); `tests/test_edge.py` (PressRecords); `tests/test_edge_it.py` (the card through `/agent card`)

#### Scenario: a confirmer of the asking role presses
- **WHEN** a question *card* is addressed to one person, and the asking *bot*'s fresh heartbeat lists the id of the role's *confirmer*
- **THEN** the press is recorded and the *card* shows the choice, as for an addressee
Test: `tests/test_edge.py` (Addressees.test_a_confirmer_of_the_asking_role_presses, EdgeCards.test_a_confirmer_of_the_asking_role_declines, EdgeCards.test_a_confirmer_of_the_asking_role_answers_in_a_dialog, EdgeCards.test_a_confirmer_of_the_asking_role_asks_about_the_card)

#### Scenario: no fresh heartbeat
- **WHEN** the asking *bot*'s heartbeat is missing or stale, and someone who is neither an addressee nor named in the heartbeat presses
- **THEN** the *edge* answers that the question is for its addressees, records nothing, and the question stays open
Test: `tests/test_edge.py` (Addressees.test_a_stale_or_missing_heartbeat_leaves_only_addressees, Addressees.test_only_addressees_press)

#### Scenario: a press on a card a bot drew
- **WHEN** a role's *bot* posts a confirmation *card* of its own with "✅ Confirm" and "❌ Cancel", and the *owner* presses one of them
- **THEN** the *edge* records nothing and answers the presser that the *card* is not the *edge*'s
Test: `tests/test_edge.py` (EdgeCards.test_a_press_on_a_bot_drawn_card_is_not_recorded)

#### Scenario: a card edited after the edge's last write
- **WHEN** the *edge*'s *card* has an `edit_at` later than the one the *edge* wrote last, and the *owner* presses
- **THEN** the *edge* records nothing
Test: `tests/test_edge.py` (EdgeCards.test_a_card_edited_by_another_is_not_pressed)

#### Scenario: the posts are switched off
- **WHEN** `EDGE_PRESS_POSTS` is `off` and an addressee presses option 1 of a question *card*
- **THEN** the *card* shows the choice and carries one entry in `aimost_presses` naming the presser's user id, no post appears in the thread, and the *bridge* puts an `answer` into the asking session's inbox
Test: `tests/test_edge.py` (PressRecords.test_a_record_in_the_card_when_posts_are_off), `tests/test_edge_it.py` (RealEdge.test_a_press_without_a_record_post)

#### Scenario: the pin's press keeps its post
- **WHEN** `EDGE_PRESS_POSTS` is `off` and the *owner* presses "drop" on the pin "Waiting for you"
- **THEN** the *edge* posts a record in the pin's thread as before
Test: `tests/test_edge.py` (PressRecords.test_a_pin_press_is_posted_with_posts_off)

#### Scenario: a send is recorded part by part under one id
- **WHEN** the *owner* chooses an option in each of two parts and presses "📨 Send answers"
- **THEN** there are two `answer` records with the *owner*'s user id, one per part, with the same `batch` and `batch_parts` "1", "2", and `aimost_choices` is gone from the *card*
Test: `tests/test_edge.py` (EdgeCards.test_send_records_every_part_under_one_batch, EdgeCards.test_send_with_posts_off_keeps_the_records_in_the_card)

#### Scenario: a half-written send
- **WHEN** the *bridge* reads the thread while only the first of the two records of a send is posted
- **THEN** nothing reaches the session and the question is not taken as answered; once the second record is there, one event carries both
Test: `tests/test_waiting.py` (EdgeCard.test_an_unfinished_send_waits_for_its_last_record)
