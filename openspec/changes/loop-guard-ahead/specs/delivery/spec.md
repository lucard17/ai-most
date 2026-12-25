## MODIFIED Requirements

### Requirement: Agent loop guard
After `AIMOST_LINK_LOOP_LIMIT` (20) agent posts in a row in a thread without a person, the *[bridge](../../../../../docs/glossary.md#bridge)* MUST NOT deliver further posts of that thread.
In channels listed in `LOOP_FREE_CHANNELS` the guard MUST NOT apply.

**The *card* in advance.** One post short of the limit the *bridge* SHALL ask the *[edge](../../../../../docs/glossary.md#edge)* for the *[card](../../../../../docs/glossary.md#card)* in the thread, while the thread still goes on: addressed to the *[owner](../../../../../docs/glossary.md#owner)* and mentioning them, with the same three buttons.
The *card* SHALL be asked once per chain: a chain stopped with no answer MUST NOT get a second *card*, and a new chain after a person's post or an "N more" press gets its *card* again.
A press before the stop SHALL count as at the stop:
- "▶️ N more posts" — the count starts again from the press, the thread goes on and does not stop at the limit;
- "♾️ no limit in this thread" — the guard is off for this thread only, kept across restarts of the *bridge*;
- "⏹ stop the thread" — the thread stops at the limit as the guard would anyway, with no new *card*, until a person writes in it.

**The *owner*'s *card* at the stop.** After the limit the *bridge* SHALL ask the *edge* for the same *card* in the thread, once per chain, addressed to the *owner* and mentioning them, with three buttons:
- "▶️ 20 more posts" — the count starts again from the press, as after a person's post;
- "♾️ no limit in this thread" — the guard is off for this thread only, kept across restarts of the *bridge*;
- "⏹ stop the thread" — the thread stays paused until a person writes in it.
A *card* asked in advance SHALL serve as the *card* of the stop: none is drawn again.
Only the *owner*'s press as the *edge* recorded it SHALL count; the *edge*'s "✍️ own answer" counts as "N more", its "🚫 Decline" as "stop".
The posts the guard stopped SHALL be handed over on "N more" and on "no limit", not on "stop"; a person's post in the thread ends the pause and drops them.
With the *edge* not answering, the *bridge* SHALL post "⏸ waiting for a person" in the thread at the stop, naming the *owner* and saying to write in the thread.

A *card* in advance the *edge* did not draw leaves the stop to ask again.

**The warning.** The last post the guard lets through SHALL reach its addressee with a line saying that its next post in the thread stops it, and to mention the *owner* and ask for a word.

Endless *[bot](../../../../../docs/glossary.md#bot)*-to-*bot* talk MUST NOT wake roles, except in a thread where the *owner* pressed "no limit".

**Between people.** *Bots* of different people are caught by the *edge*, which sees every post (the loop arbiter, `looparb`).
A link is a *bot*'s post after another *bot*'s post addressed to it:
- by `@B`;
- for *bots* of the same *[bot owner](../../../../../docs/glossary.md#bot-owner)* also when B started the thread, owns the channel (`EDGE_CHANNEL_OWNERS`) or talked there after being mentioned.

A person's post or a *bot* post a person touched breaks the chain.
More than `EDGE_LOOP_LIMIT` (20) links with at least two authors SHALL put a signed mark `<prefix>_loop_pause` on the thread root — no post in the thread; DMs, group messages and `EDGE_LOOP_FREE_CHANNELS` are not read; the text of posts is neither stored nor logged.
A *bridge* MUST NOT wake a role by a *bot* post later than a valid mark (its own button key; renewed within `EDGE_LOOP_MAX_S`) unless a person wrote in the thread after the mark; the mark's *owners* SHALL see a "loop in a thread" line in "Waiting for you" with "continue".
The *edge* SHALL lift the mark on a person's post or on "continue" pressed by an *owner* of the loop's *bots*, renew it every `EDGE_LOOP_RENEW_S`, and remove a mark it did not set.

#### Scenario: bots of two people answer each other
- **WHEN** two *bots* of different people answer each other's mentions for the twenty-second time in a thread without a person
- **THEN** a mark on the root, no new post in the thread, no role woken by the thread, a "loop in a thread" line for both *owners*
Oracle: `chat-loop-edge.test.sh`. Test: `tests/test_looparb.py` (Chain, Mark, Lifting, *Bridge*)

#### Scenario: bots answer each other
- **WHEN** the twenty-first *bot* post in a row without a person appears in a thread
- **THEN** no delivery, one *card* for the *owner* in the thread with "▶️ 20 more posts", "♾️ no limit in this thread" and "⏹ stop the thread"
Oracle: `chat-loop-free.test.sh`. Test: `tests/test_link.py` (Rules.test_loop_guard, Rules.test_the_loop_guard_asks_the_owner_with_three_buttons)

#### Scenario: the card comes in advance
- **WHEN** the nineteenth *bot* post in a row without a person appears in a thread
- **THEN** the post is delivered and the *owner* gets the *card* in the thread, addressed and mentioned, with the same three buttons; the thread is not stopped
Test: `tests/test_link.py` (Rules.test_the_ahead_card_comes_one_post_before_the_limit)

#### Scenario: the owner lets the agents go on before the stop
- **WHEN** the *owner* presses "▶️ 20 more posts" on the *card* in advance
- **THEN** the count starts again from the press and the thread goes on; twenty more agent posts pass, and the twenty-first stops with the *card* that came in advance one post earlier
Test: `tests/test_link.py` (Rules.test_an_ahead_answer_lets_the_thread_go_on_without_a_stop)

#### Scenario: the owner stops the thread in advance
- **WHEN** the *owner* presses "⏹ stop the thread" on the *card* in advance
- **THEN** the thread goes on up to the limit, stops there as the guard would anyway, and no new *card* is drawn
Test: `tests/test_link.py` (Rules.test_stop_pressed_in_advance_stops_at_the_limit_without_a_new_card)

#### Scenario: no answer before the limit
- **WHEN** the *owner* does not press the *card* in advance and the thread reaches its limit
- **THEN** the thread stops and the *card* in advance is its *card*: no second *card* is drawn; a later "N more" press hands the stopped posts over
Test: `tests/test_link.py` (Rules.test_without_an_answer_the_stop_comes_once_with_no_second_card)

#### Scenario: the owner lets the agents go on
- **WHEN** the *owner* presses "▶️ 20 more posts"
- **THEN** the stopped posts reach their roles, and twenty more agent posts pass before the next *card*; a press by anyone else changes nothing
Test: `tests/test_link.py` (Rules.test_more_counts_again_from_the_press)

#### Scenario: a long working thread
- **WHEN** the *owner* presses "♾️ no limit in this thread" and the *bridge* restarts
- **THEN** every agent post of that thread is delivered, while another thread keeps the guard
Test: `tests/test_link.py` (Rules.test_no_limit_holds_for_this_thread_across_a_restart, Rules.test_no_limit_pressed_in_advance_turns_the_guard_off)

#### Scenario: the owner's stop on the *card* in advance
- **WHEN** the *owner* presses "⏹ stop the thread"
- **THEN** no agent post of the thread is delivered and no new *card* is drawn until a person writes in the thread
Test: `tests/test_link.py` (Rules.test_stop_keeps_the_thread_paused_without_a_new_card, Rules.test_the_edges_own_buttons_decline_stops_own_answer_goes_on)

#### Scenario: a person writes in the thread
- **WHEN** a person writes in the thread after the *card* in advance
- **THEN** the count breaks and the *card* in advance is over; the next chain asks its own *card*
Test: `tests/test_link.py` (Rules.test_a_person_in_the_thread_ends_the_ahead_card_chain, Rules.test_a_person_post_no_bot_got_still_ends_the_pause)

#### Scenario: the edge does not answer at the *card* in advance
- **WHEN** the *edge* does not draw the *card* in advance
- **THEN** no line is posted while the thread goes on; at the stop the *bridge* asks again and falls back to "⏸ waiting for a person"
Test: `tests/test_link.py` (Rules.test_ahead_card_not_drawn_when_the_edge_is_down_keeps_the_stop_for_later)

#### Scenario: the agent is warned
- **WHEN** the twentieth agent post in a row reaches a role
- **THEN** its event ends with the warning that the next post stops the thread and names the *owner*
Test: `tests/test_link.py` (Rules.test_the_last_post_let_through_carries_the_warning)

#### Scenario: an agents' work channel
- **WHEN** the same happens in a thread of a channel from `LOOP_FREE_CHANNELS`
- **THEN** all posts are delivered, no "⏸ waiting for a person"
Oracle: `chat-loop-free.test.sh`. Test: `tests/test_link.py` (Rules.test_loop_guard)

#### Scenario: the new default limit
- **WHEN** no `AIMOST_LINK_LOOP_LIMIT` or `EDGE_LOOP_LIMIT` is set
- **THEN** both the *bridge* and the *edge* use 20, and the variables still override it
Test: `tests/test_link.py` (Rules.test_the_default_limit_is_twenty), `tests/test_looparb.py` (Mark.test_the_limit_is_twenty_by_default_and_env_overrides)
