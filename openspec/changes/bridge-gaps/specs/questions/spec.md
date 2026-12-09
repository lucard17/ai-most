## ADDED Requirements

### Requirement: A reply that waits on someone becomes a tracked wait
`aimost post --awaiting <who> [--remind <duration>]` SHALL record a wait of the posting role on `<who>` in the post's thread, with the post's last line as its note.
`<who>` is a login of a *[person](../../../../../docs/glossary.md#person)* or a *[bot](../../../../../docs/glossary.md#bot)*, or `owner` for the connection *[owner](../../../../../docs/glossary.md#owner)*.

**The schedule.** The reminders SHALL follow `AIMOST_WAIT_REMINDERS` — the pauses between them (`15m,30m,2h` by default) — then come every `AIMOST_WAIT_REPEAT` (24 h by default), and stop when the wait is `AIMOST_WAIT_MAX_AGE` (7 days by default) old.
`--remind <duration>` replaces the first pause; one under 15 minutes or over the maximum age MUST be refused with exit code 2 and nothing posted.

**A wait from the text.** A post without `--awaiting` SHALL record the same wait with the default schedule when its last non-empty line matches a wait phrase (built-in patterns plus `<config>/wait-patterns`) and mentions exactly one `@login` other than the role's own *bot*.
The CLI's output SHALL say so, with the command that closes it; `--no-wait` SHALL skip it.
A wait phrase with no mention or with several SHALL record nothing and print a hint to `--awaiting`.

A role SHALL have at most one open wait per thread: a new one replaces it.

**Reminders.** At each point of the schedule the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL post one reminder in the thread mentioning the awaited one, with the role, the time the wait began and its note, and put a `wait-due` event into the role's inbox.
From the reminder number `AIMOST_WAIT_OWNER_FROM` (3 by default) on, each reminder SHALL also mention the *owner*.
Past the maximum age it MUST NOT remind again.

**Closing.** The wait SHALL close on any of: the awaited one's post in the thread after the wait began, `aimost post --wait-done <id|thread>`, or a new wait in the same thread.
A closed wait MUST NOT remind.

**When the owner is awaited.** A wait on the *owner* SHALL also be one line in "Waiting for you", in its own section "Waits": the role, the note and a link to the thread.
The line SHALL go when the wait closes; the *owner*'s post in the thread closes it as any awaited one's does.

`aimost post --open-waits` SHALL list the role's open waits with their next reminder.

Test: `tests/test_waits.py`, `tests/test_post.py` (Waits) — NEW

#### Scenario: a wait with a reminder
- **WHEN** role review posts in thread `t1` at 12:00 the reply whose last line is "Waiting for @ann to confirm the column names", with the default schedule, and ann does not post in `t1`
- **THEN** at 12:15 `t1` gets "⏰ @ann — review is waiting on you since 12:00: Waiting for @ann to confirm the column names", and review's inbox gets `wait-due`; again at 12:45; at 14:45 the reminder mentions the *owner* too, and so does each daily one after it; after 7 days none
Test: `tests/test_waits.py` (Remind.test_the_schedule_grows_and_calls_the_owner_from_the_third) — NEW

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
