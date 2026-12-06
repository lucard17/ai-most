## ADDED Requirements

### Requirement: Messages of one turn are handed over as one block, the newest governs
A hand-over of the inbox — mid-turn after a tool call, at the end of a turn, at the start of a Codex turn, or `aimost inbox unread --ack` — that carries two or more `message` events or free-text answers of people SHALL open with one line naming their number and the rule: where they conflict, the newest governs, and the [owner](../../../../../docs/glossary.md#owner)'s word governs over anyone else's whatever its time.
Inside the block the events SHALL keep their arrival order, the newest message of each sender marked "(newest)".
A later hand-over within the same turn SHALL open with "continues the block handed at HH:MM", naming the earlier hand-overs of the turn; a new turn starts a new block.
A peer's or another person's message MUST NOT be presented as governing over the owner's; a button answer is outside the rule, it answers its own question.
Mid-turn, the hand-over SHALL wait while the newest unread message is younger than `AIMOST_COALESCE_S` (8 s), but not after the oldest unread one is `AIMOST_COALESCE_MAX_S` (30 s) old; the end of a turn MUST NOT wait.
The rules on peers' posts in an owner's turn, on held events and on the `cli` mode stay as they are. Test: `tests/test_hooks.py` (Block), `tests/test_inbox.py` (Block) — NEW

#### Scenario: two contradicting posts during a turn
- **WHEN** the session works on the owner's task, and the owner posts "deploy to stage" at 14:00:01 and "no, wait — do not deploy" at 14:00:05 in the same thread
- **THEN** after the next tool call past 14:00:13 both are handed over in one block that opens "2 messages arrived while you were working — where they conflict, the newest governs", the second marked "(newest)"
Test: `tests/test_hooks.py` (Block.test_burst_is_one_block_newest_governs) — NEW

#### Scenario: the block continues later in the turn
- **WHEN** a block was handed over at 14:00:13, and the owner posts again at 14:03 in the same turn
- **THEN** that hand-over opens with "continues the block handed at 14:00"; the first hand-over of the next turn has no such line
Test: `tests/test_hooks.py` (Block.test_later_hand_over_continues_the_block) — NEW

#### Scenario: a colleague's later word does not override the owner
- **WHEN** within one turn the owner asks "merge it" and later a colleague in the same thread writes "don't merge"
- **THEN** the block's head says the owner's word governs over anyone else's; the colleague's message is not marked as governing over the owner's
Test: `tests/test_hooks.py` (Block.test_owner_governs_over_a_later_person) — NEW

#### Scenario: a steady stream is not held for ever
- **WHEN** a person posts every 5 s during a turn
- **THEN** no message waits more than 30 s past its arrival for a tool call to hand it over
Test: `tests/test_hooks.py` (Block.test_window_is_capped) — NEW

### Requirement: A failed wake is told in the thread that waits
When a wake of a role fails, the dispatcher SHALL post one line from the role's bot into the thread of the newest unread event that has a post — or into the owner's direct message through the relay when the role has no bot — naming the role, the class of the failure and whether a retry follows.
The class SHALL be one of `usage-limit`, `rate-limit`, `auth`, `context-full`, `not-found`, `timeout`, `not-read`, `adapter`, `unknown`.
For `rate-limit`, `timeout`, `not-read` and `unknown` the line SHALL name the time of the next attempt by the dispatcher's rules; for `usage-limit`, `auth`, `context-full`, `not-found` and `adapter` it SHALL say "no retry until" the fix, and the dispatcher MUST NOT attempt that kind of wake for the role again until a new event arrives, the role's wake entry changes, `AIMOST_WAKE_PARK_S` (3600 s) pass, or a reset time the harness named passes.
Further failures of the same episode SHALL edit that line (attempts, next attempt), and the first success SHALL close it with "✅ <role> woke at HH:MM"; one line per role and thread per episode.
The line MUST NOT carry the harness's error text; the log keeps it.
Failing to post the line MUST NOT stop the dispatcher; the owner's streak alert ("A streak of the same wake failure alerts the owner once") is unchanged. Test: `tests/test_dispatch.py` (FailureLine) — NEW

#### Scenario: the provider's rate limit
- **WHEN** a person's post waits for role review, and the idle wake fails with a rate-limit message on stderr
- **THEN** the person's thread gets "⚠️ review did not wake: rate-limit — next attempt about HH:MM" from review's bot, without the stderr text; the next failure edits that line; the success after it closes it with "✅ review woke at HH:MM"
Test: `tests/test_dispatch.py` (FailureLine.test_rate_limit_is_told_and_closed) — NEW

#### Scenario: a login that expired
- **WHEN** the resume of a closed role fails with an authentication error
- **THEN** the line says "auth — no retry until the harness is logged in again", and no resume of that role is attempted on the following passes until a new event arrives or an hour passes
Test: `tests/test_dispatch.py` (FailureLine.test_permanent_class_parks_the_kind) — NEW

#### Scenario: an adapter that does not load
- **WHEN** the role's wake entry names an adapter that fails to import
- **THEN** the line names the class `adapter`, and the owner's streak alert still follows its own rule
Test: `tests/test_dispatch.py` (FailureLine.test_adapter_class) — NEW

### Requirement: A chat turn that ends on an error is told in its thread
When the harness reports that a turn ended on an error (for Claude Code its turn-failure hook), and the turn is a chat turn, the [bridge](../../../../../docs/glossary.md#bridge) SHALL post one line from the role's bot into the turn's thread naming the role, the class of the failure out of the same list as a failed wake, and whether a retry follows: the time the dispatcher wakes the role again when unread events remain, otherwise "no automatic retry — write again".
The line MUST NOT carry the harness's error text.
A turn started in the terminal MUST NOT be told in the chat. Test: `tests/test_hooks.py` (TurnFailure) — NEW

#### Scenario: the usage limit mid-turn
- **WHEN** a chat turn of role review stops on the provider's usage limit, and no unread events remain
- **THEN** the turn's thread gets "⚠️ review stopped: usage-limit — no automatic retry, write again after the limit resets"
Test: `tests/test_hooks.py` (TurnFailure.test_usage_limit_in_a_chat_turn) — NEW

#### Scenario: a terminal turn fails
- **WHEN** a turn the owner started in the terminal ends on an error
- **THEN** nothing is posted
Test: `tests/test_hooks.py` (TurnFailure.test_terminal_turn_is_not_told) — NEW

### Requirement: The resume command is in the header of the role's direct messages
The bridge SHALL keep one line starting "▶ resume:" in the header of the direct-message channel between the owner and the role's bot, with the command that continues the role's session in a terminal as the role's [adapter](../../../../../docs/glossary.md#adapter) builds it (`resume_hint`), for every role whose adapter names a session.
The command MUST NOT carry a permission bypass flag.
Only that line SHALL be written: the rest of the header stays as it is, the line is rewritten only when the command changes, at most every `AIMOST_RESUME_HEADER_S` (600 s), and removed when the adapter names no session; a header that would pass the server's length limit SHALL be left untouched and named in the log.
With `RESUME_HEADER=channels` on the connection the line SHALL also be kept in the header of each channel the role owns; with `RESUME_HEADER=off` in none. Test: `tests/test_link.py` (ResumeHeader) — NEW

#### Scenario: a role resumed in the terminal
- **WHEN** role review has the Claude Code session `<id>` in `~/p/review`, and the owner's direct messages with review's bot carry the header "Code review bot"
- **THEN** the header reads "Code review bot" and the line "▶ resume: `cd ~/p/review && claude --resume <id>`"; a new session of review rewrites only that line
Test: `tests/test_link.py` (ResumeHeader.test_line_kept_and_replaced) — NEW

#### Scenario: an owned channel without the opt-in
- **WHEN** review owns channel `reviews`, and the connection does not set `RESUME_HEADER=channels`
- **THEN** the header of `reviews` is not touched
Test: `tests/test_link.py` (ResumeHeader.test_channels_only_by_opt_in) — NEW

## MODIFIED Requirements

### Requirement: The owner's reaction is an event
The owner's reaction on a role's post SHALL reach the role as a `reaction` event with meaning: 👍 — yes, ❌ — no, 👀 — seen.
A reaction on a confirmation post MUST NOT become an event: ✅ and ❌ there are the press of its button (authority spec, "A reaction on the confirmation post is the same press"), and when someone whose press would count puts another yes-meaning emoji there, the role's bot SHALL answer once in the thread "Only ✅ or the button confirms".

#### Scenario: the owner puts 👍
- **WHEN** the owner puts 👍 on a role's post
- **THEN** the role's inbox gets a `reaction` event "yes"
Oracle: `chat-link.test.sh`. Test: `tests/test_link.py` (Real.test_owner_reaction_is_an_event)

#### Scenario: the owner puts 👍 on a confirmation
- **WHEN** the owner puts 👍 on a role's confirmation post
- **THEN** the role's inbox gets no event, and the thread gets "Only ✅ or the button confirms" once
Test: `tests/test_link.py` (Rules.test_reaction_on_a_confirmation_is_not_an_event) — NEW
