## MODIFIED Requirements

### Requirement: The edge publishes a card on its bot's request
A *[card](../../../../../docs/glossary.md#card)* — a confirmation or a question with buttons — SHALL be published by the *[edge account](../../../../../docs/glossary.md#edge-account)*, never by a role's *[bot](../../../../../docs/glossary.md#bot)*.
A *bot* SHALL ask for it with a request post (`aimost_card_request`, kind `confirm`, `ask`, `close` or `redraw`) written into its own direct message with the *edge account*, and the command `/agent card <request post id>` called with the same *bot* in that direct message.
The request SHALL name where the *card* goes — `place` = {`channel_id`, `root_id`?} — for `confirm` and `ask`.
The request post SHALL NOT be written where a person reads: a post there notifies them, and the request is deleted a second later, so the notification would lead to a post that no longer exists.

The *[edge](../../../../../docs/glossary.md#edge)* SHALL serve the request only when:
- the callback's caller is a *bot*, and the request post's author is that caller;
- the post is in the channel of the call, not deleted, at most 60 seconds old by the server's time and not served before;
- its content passes the *[bridge](../../../../../docs/glossary.md#bridge)*'s own checks (`confirm_spec.check`, `questions.check`), and the addressees are people, not *bots*.

When the call comes from the caller's direct message with the *edge account*, the *card*'s channel SHALL be `place.channel_id`, where the caller MUST be a member, and its thread `place.root_id`, which MUST be a post of that channel.
A request without a `place`, or with a place the caller is not a member of, SHALL be refused.
A request post written in the *card*'s own channel, by a *bridge* older than this rule, SHALL still be served there, as before.

For `confirm` and `ask` it SHALL draw the *card* with its own template and its own buttons, signed with a key only the *edge* holds (never `EDGE_SECRET`).
It SHALL publish it as the *edge account* in that channel and thread, with a first line that names the *bot* that asks, with `aimost_card` = {kind, id or q, requester, request, agent, nonce, at}, and answer `card <post id>`.
A `confirm` request MAY carry `life_s` beside the description, the confirmation's life in seconds: the *card*'s rule line SHALL name it, and a request without it SHALL get 15 minutes.
A `life_s` that is not a positive number of seconds up to a week SHALL be refused.

For `close` and `redraw` it SHALL act only on its own *card* whose `requester` is the caller, and write the *card* itself.
A refused request SHALL get an answer naming the reason and no *card*.

#### Scenario: a role asks for a confirmation card
- **WHEN** a role's *bot* posts a request of kind `confirm` with the place of a thread into its direct message with the *edge account* and calls `/agent card <its id>` there
- **THEN** a *card* by the *edge account* appears in that thread with "✅ Confirm" and "❌ Cancel", its first line names that *bot*, its `requester` is that *bot*, and the *bot* gets `card <post id>` in the command's answer
Test: `tests/test_edge.py` (EdgeCards.test_a_bot_request_becomes_an_edge_card), `tests/test_edge_it.py` (EdgeCardsOnTheServer.test_a_bot_asks_and_the_edge_publishes)

#### Scenario: nobody is notified of the request
- **WHEN** a role's *bot* asks the *[owner](../../../../../docs/glossary.md#owner)* a question in their direct message
- **THEN** the *owner*'s mention count of that direct message grows by one, for the *card*, and no notification points to the deleted request
Test: `tests/test_edge_it.py` (EdgeCardsOnTheServer.test_the_request_notifies_nobody) — NEW

#### Scenario: a place the bot is not in
- **WHEN** a *bot* asks for a *card* with `place.channel_id` of a channel it is not a member of, or a `root_id` of another channel
- **THEN** refused, no *card*
Test: `tests/test_edge.py` (EdgeCards.test_the_place_must_be_the_bots) — NEW

#### Scenario: a bridge older than the rule
- **WHEN** a *bot* writes the request into the thread itself and calls `/agent card` there, as before
- **THEN** the *card* appears in that thread, as before
Test: `tests/test_edge.py` (EdgeCards.test_a_request_in_the_place_itself_is_still_served) — NEW

#### Scenario: a bot asks with another bot's request
- **WHEN** *bot* A calls `/agent card` with the id of a request post that *bot* B wrote
- **THEN** refused, no *card*
Test: `tests/test_edge.py` (EdgeCards.test_a_request_of_another_author_is_refused)

#### Scenario: a request served twice, or too old
- **WHEN** the same request id is sent a second time, or a request post is 2 minutes old
- **THEN** refused, no second *card*
Test: `tests/test_edge.py` (EdgeCards.test_a_request_is_served_once_and_fresh)

#### Scenario: an honest "Cancel"
- **WHEN** the *owner* presses "❌ Cancel" on the *edge*'s confirmation *card*
- **THEN** the *edge*'s record says `no`, whatever the role put into its request
Test: `tests/test_edge.py` (EdgeCards.test_cancel_is_no), `tests/test_edge_it.py` (EdgeCardsOnTheServer.test_cancel_is_no)

#### Scenario: a card of an hour
- **WHEN** a *bot* asks for a confirmation *card* with `life_s` 3600, another with none, and a third with `life_s` 0
- **THEN** the first *card*'s rule line says "1 hour", the second's "15 minutes", and the third is refused with no *card*
Test: `tests/test_edge.py` (EdgeCards.test_the_card_names_the_life_the_request_asks)
