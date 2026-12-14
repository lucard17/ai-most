## MODIFIED Requirements

### Requirement: Agent loop guard
After `AIMOST_LINK_LOOP_LIMIT` (6) agent posts in a row in a thread without a person, the *[bridge](../../../../../../docs/glossary.md#bridge)* MUST NOT deliver further posts of that thread.
In channels listed in `LOOP_FREE_CHANNELS` the guard MUST NOT apply.

**The *owner*'s *card*.** Once per pause the *bridge* SHALL ask the *[edge](../../../../../../docs/glossary.md#edge)* for a *[card](../../../../../../docs/glossary.md#card)* in the thread, addressed to the *[owner](../../../../../../docs/glossary.md#owner)* and mentioning them, with three buttons:
- "▶️ N more posts" — the count starts again from the press, as after a person's post;
- "♾️ no limit in this thread" — the guard is off for this thread only, kept across restarts of the *bridge*;
- "⏹ stop the thread" — the thread stays paused until a person writes in it.

Only the *owner*'s press as the *edge* recorded it SHALL count; the *edge*'s "✍️ own answer" counts as "N more", its "🚫 Decline" as "stop".
The posts the guard stopped SHALL be handed over on "N more" and on "no limit", not on "stop"; a person's post in the thread ends the pause and drops them.
With the *edge* not answering, the *bridge* SHALL post "⏸ waiting for a person" in the thread, naming the *owner* and saying to write in the thread.

**The warning.** The last post the guard lets through SHALL reach its addressee with a line saying that its next post in the thread stops it, and to mention the *owner* and ask for a word.

Endless *[bot](../../../../../../docs/glossary.md#bot)*-to-*bot* talk MUST NOT wake roles, except in a thread where the *owner* pressed "no limit".

**Between people.** *Bots* of different people are caught by the *edge*, which sees every post (the loop arbiter, `looparb`).
A link is a *bot*'s post after another *bot*'s post addressed to it:
- by `@B`;
- for *bots* of the same *[bot owner](../../../../../../docs/glossary.md#bot-owner)* also when B started the thread, owns the channel (`EDGE_CHANNEL_OWNERS`) or talked there after being mentioned.

A person's post or a *bot* post a person touched breaks the chain.
More than `EDGE_LOOP_LIMIT` (6) links with at least two authors SHALL put a signed mark `<prefix>_loop_pause` on the thread root — no post in the thread; DMs, group messages and `EDGE_LOOP_FREE_CHANNELS` are not read; the text of posts is neither stored nor logged.
A *bridge* MUST NOT wake a role by a *bot* post later than a valid mark (its own button key; renewed within `EDGE_LOOP_MAX_S`) unless a person wrote in the thread after the mark; the mark's *owners* SHALL see a "loop in a thread" line in "Waiting for you" with "continue".
The *edge* SHALL lift the mark on a person's post or on "continue" pressed by an *owner* of the loop's *bots*, renew it every `EDGE_LOOP_RENEW_S`, and remove a mark it did not set.

#### Scenario: bots of two people answer each other
- **WHEN** two *bots* of different people answer each other's mentions for the seventh time in a thread without a person
- **THEN** a mark on the root, no new post in the thread, no role woken by the thread, a "loop in a thread" line for both *owners*
Oracle: `chat-loop-edge.test.sh`. Test: `tests/test_looparb.py` (Chain, Mark, Lifting, *Bridge*)

#### Scenario: bots answer each other
- **WHEN** the seventh *bot* post in a row without a person appears in a thread
- **THEN** no delivery, one *card* for the *owner* in the thread with "▶️ 6 more posts", "♾️ no limit in this thread" and "⏹ stop the thread"
Oracle: `chat-loop-free.test.sh`. Test: `tests/test_link.py` (Rules.test_loop_guard, Rules.test_the_loop_guard_asks_the_owner_with_three_buttons)

#### Scenario: the owner lets the agents go on
- **WHEN** the *owner* presses "▶️ 6 more posts"
- **THEN** the stopped posts reach their roles, and six more agent posts pass before the next *card*; a press by anyone else changes nothing
Test: `tests/test_link.py` (Rules.test_more_counts_again_from_the_press)

#### Scenario: a long working thread
- **WHEN** the *owner* presses "♾️ no limit in this thread" and the *bridge* restarts
- **THEN** every agent post of that thread is delivered, while another thread keeps the guard
Test: `tests/test_link.py` (Rules.test_no_limit_holds_for_this_thread_across_a_restart)

#### Scenario: the owner stops the thread
- **WHEN** the *owner* presses "⏹ stop the thread"
- **THEN** no agent post of the thread is delivered and no new *card* is drawn until a person writes in the thread
Test: `tests/test_link.py` (Rules.test_stop_keeps_the_thread_paused_without_a_new_card, Rules.test_the_edges_own_buttons_decline_stops_own_answer_goes_on)

#### Scenario: the agent is warned
- **WHEN** the sixth agent post in a row reaches a role
- **THEN** its event ends with the warning that the next post stops the thread and names the *owner*
Test: `tests/test_link.py` (Rules.test_the_last_post_let_through_carries_the_warning)

#### Scenario: an agents' work channel
- **WHEN** the same happens in a thread of a channel from `LOOP_FREE_CHANNELS`
- **THEN** all posts are delivered, no "⏸ waiting for a person"
Oracle: `chat-loop-free.test.sh`. Test: `tests/test_link.py` (Rules.test_loop_guard)
