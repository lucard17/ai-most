## ADDED Requirements

### Requirement: A reply that waits on someone becomes a tracked wait
`aimost post --awaiting <who> [--remind <duration>]` SHALL record a wait of the posting role on `<who>` — a login of a *[person](../../../../../docs/glossary.md#person)* or a *[bot](../../../../../docs/glossary.md#bot)*, or `owner` for the connection *[owner](../../../../../docs/glossary.md#owner)* — in the post's thread, with the post's last line as its note and a deadline of `--remind`, or `AIMOST_WAIT_REMIND` (2 h by default) when not given; a deadline under `AIMOST_WAIT_REMIND_MIN` (15 minutes by default) or over `AIMOST_WAIT_REMIND_MAX` (7 days by default) MUST be refused with exit code 2 and nothing posted.
A post without `--awaiting` whose last non-empty line matches a wait phrase (built-in patterns plus `<config>/wait-patterns`) and mentions exactly one `@login` other than the role's own *bot* SHALL record the same wait with the default deadline, and the CLI's output SHALL say so with the command that closes it; `--no-wait` SHALL skip it, and a wait phrase with no mention or with several SHALL record nothing and print a hint to `--awaiting`.
A role SHALL have at most one open wait per thread: a new one replaces it.
At the deadline the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL post one reminder in the thread mentioning the awaited one, with the role, the time the wait began and its note, and put a `wait-due` event into the role's inbox; at `AIMOST_WAIT_SECOND_X` times the deadline (2 by default) it SHALL post one more reminder that also mentions the *owner*; after that it MUST NOT remind again.
The wait SHALL close on the awaited one's post in the thread after the wait began, on `aimost post --wait-done <id|thread>`, or on a new wait in the same thread; a closed wait MUST NOT remind.
A wait on the *owner* SHALL also be one line in "Waiting for you", in its own section "Waits": the role, the note and a link to the thread; the line SHALL go when the wait closes, and the *owner*'s post in the thread closes it as any awaited one's does.
`aimost post --open-waits` SHALL list the role's open waits with their deadlines. Test: `tests/test_waits.py`, `tests/test_post.py` (Waits) — NEW

#### Scenario: a wait with a reminder
- **WHEN** role review posts in thread `t1` the reply whose last line is "Waiting for @ann to confirm the column names", with `--awaiting ann --remind 1h` at 10:00, and ann does not post in `t1`
- **THEN** at 11:00 `t1` gets "⏰ @ann — review is waiting on you since 10:00: Waiting for @ann to confirm the column names", and review's inbox gets `wait-due`; at 12:00 one more reminder mentioning the *owner* too; none after that
Test: `tests/test_waits.py` (Remind.test_deadline_then_twice_then_silence) — NEW

#### Scenario: the phrase records the wait by itself
- **WHEN** role review posts a reply whose last line is "Waiting for @ann to confirm", without `--awaiting`
- **THEN** a wait on ann with the default deadline is recorded, and the CLI prints that it is tracked and the `--wait-done` command; the same post with `--no-wait` records nothing
Test: `tests/test_post.py` (Waits.test_phrase_records_a_wait) — NEW

#### Scenario: an ambiguous phrase
- **WHEN** a post's last line is "Waiting for @ann and @bob to agree"
- **THEN** no wait is recorded, and the output hints to `--awaiting`
Test: `tests/test_post.py` (Waits.test_two_mentions_only_hint) — NEW

#### Scenario: the awaited one answers
- **WHEN** ann posts in `t1` at 10:40
- **THEN** the wait is closed; no reminder at 11:00, and `--open-waits` no longer lists it
Test: `tests/test_waits.py` (Close.test_awaited_post_closes) — NEW

#### Scenario: a deadline out of bounds
- **WHEN** a post carries `--awaiting ann --remind 5m`
- **THEN** exit code 2, nothing posted, no wait recorded
Test: `tests/test_post.py` (Waits.test_deadline_bounds) — NEW

#### Scenario: a role waits on the owner
- **WHEN** role review posts "waiting for @*owner* to pick the schema" in a thread
- **THEN** "Waiting for you" gets a line under "Waits" naming review, the note and the thread; when the *owner* answers in that thread, the line goes
Test: `tests/test_waits.py` (Waiting.test_a_wait_on_the_owner_is_a_line_until_answered) — NEW
