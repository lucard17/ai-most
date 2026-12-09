## MODIFIED Requirements

### Requirement: Receipts by reactions
The addressee's *[bot](../../../../../docs/glossary.md#bot)* SHALL put 📬 when the *[bridge](../../../../../docs/glossary.md#bridge)* put the post into the inbox, 👀 when the session read it, ⚠️ — not delivered.
The delivery hook SHALL put ✍️ instead of 👀 on a post it hands over in the middle of a running turn (after a tool call): the post entered the work under way.

The delivery hook SHALL put ⏳ once on a post that is unread while a turn runs and that this turn will not take, and the *bot*'s ⏳ SHALL be removed when 👀 goes on.
Such a post is:
- a kind handed over only at the end of a turn;
- a peer's post in the *[owner](../../../../../docs/glossary.md#owner)*'s turn;
- a post to a Codex role during a turn the *owner*'s own prompt started (its events wait for that turn's `Stop`).


A post held by the hours keeps 🌙, a post to a session in `cli` mode keeps ⌨️; neither gets ⏳.
A failing receipt MUST NOT break delivery.

#### Scenario: a post delivered and read
- **WHEN** the post is in the inbox, and the session has read it
- **THEN** the post has 📬 and 👀 from the addressee's *bot*
Oracle: `chat-link-multibot.test.sh`. Test: `tests/test_link.py` (Real.test_dm_mention_thread_and_receipt, Real.test_cli_mode_receipt_and_read_receipt)

#### Scenario: a message taken into the running turn
- **WHEN** the session is in a turn, and the *owner*'s message is handed over after its next tool call
- **THEN** the post has 📬 and ✍️, and no 👀
Test: `tests/test_hooks.py` (Receipts.test_mid_turn_hand_over_is_writing_hand) — NEW

#### Scenario: a post that waits for the end of the turn
- **WHEN** the session is in the *owner*'s turn, and a peer's post arrives
- **THEN** after the next tool call the post has 📬 and ⏳; when the session reads it after the turn, ⏳ is gone and 👀 is on
Test: `tests/test_hooks.py` (Receipts.test_waiting_post_gets_hourglass_then_eyes) — NEW
