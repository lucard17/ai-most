## ADDED Requirements

### Requirement: Working hours of a role
With `HOURS` set for a role, a post put into its inbox outside the hours by anyone but the owner or a co-owner of the role
SHALL be held: receipt 🌙 instead of 📬, no wake, and not handed to a running turn, until the hours open (or an exception lifts
them); then the held events are delivered in order and the session is woken as usual. The owner's posts, answers by button and
reactions MUST NOT be held, and a held event MUST NOT delay a later owner event. A bad `HOURS` value MUST NOT hold anything
(reported by `aimost setup --check`).

#### Scenario: a colleague at night
- **WHEN** review has `HOURS=mon-fri 10-19`, and a colleague mentions @owner-review on Tuesday at 23:00
- **THEN** the post gets 🌙, review is not woken; at 10:00 on Wednesday the session is woken and reads the post
NEW. Test: `tests/test_hours.py`, `tests/test_link.py`, `tests/test_dispatch.py`

#### Scenario: the owner at night
- **WHEN** the same, and the owner writes to @owner-review at 23:00
- **THEN** 📬 and the session is woken at once; the colleague's held post stays unread until 10:00
NEW. Test: `tests/test_inbox.py`, `tests/test_dispatch.py`

#### Scenario: a running turn at night
- **WHEN** review is in a turn at 23:00 on the owner's task, and a colleague writes to it
- **THEN** the post is not handed to the turn; it waits for 10:00
NEW. Test: `tests/test_hooks.py`

#### Scenario: an urgent evening
- **WHEN** the owner runs `aimost hours review off` (or `/agent hours review off`) at 20:00
- **THEN** until 23:59 review is woken by everyone as without `HOURS`, held posts are delivered now, the bot's status is
  🔓 "no schedule until 23:59"; at 00:00 the schedule holds again by itself
NEW. Test: `tests/test_hours.py`, `tests/test_commands.py`
