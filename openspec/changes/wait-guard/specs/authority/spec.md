## ADDED Requirements

### Requirement: A turn does not end waiting for the owner's answer without a question card
When the last assistant message of the turn says in the first person that the session waits for the *[owner](../../../../../docs/glossary.md#owner)*'s answer, word, decision, confirmation, choice or approval.
The same holds when it waits until the *owner* answers: the Stop hook `wait-guard` SHALL block the stop once per turn with a reason that says: no question, no answer — ask with a *[card](../../../../../docs/glossary.md#card)* or do not wait.
The message SHALL be the last assistant text of the transcript tail, else the hook input's `last_assistant_message`; a turn with neither passes.
Quoted text (`«…»`, `“…”`, `"…"`), inline code and fenced blocks are not read, and the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL read the text without them.

A negated wait (`не жду`, `not waiting`) and a third-person one (`the job is waiting`) are not read.

**What is a wait for the *owner*:**
- a first-person wait in Russian or English (`жду`/`ждём`/`ожидаю`, `waiting for`, `awaiting`, `waiting until`) about an answer, word, decision, confirmation, choice or approval, or waiting until the *owner* answers (`пока владелец не ответит`);
- tied to the *owner* (`l17`, `владелец`, `owner`, `тебя`/`твой`/`ваш`, `you`/`your`) or naming nobody;
- a wait that names another actor after `от`/`from` (`от ai-plan`, `from ai-plan`) or another role's answer (`for ai-plan's answer`), and a wait for the inbox, are not it.

**What is a *card*:**
- an open ask record of the role that has a post and whose addressees include the *owner* of its connection;
- a confirmation mark of the role that is unused, not withdrawn, within its life and has a *card*.

**When the guard is silent:**
- the *bridge* is not set up here; the session is no role or a subagent;
- the ask place is the terminal (the *owner* sits in the session and sees the words there);
- the role has no way to ask with a *card*: no *[bot](../../../../../docs/glossary.md#bot)* on its connection and no relay (`ASK_MIRROR_VIA`);
- a Stop at which the role has unread inbox events or the *[inbox cursor](../../../../../docs/glossary.md#inbox-cursor)* moved in the last five seconds: the inbox hook hands those events at that very Stop.

Once per turn the mark `<marks>/<role>.wait-asked` holds the id of the turn's first record; without a turn id a Stop with `stop_hook_active` passes, and a mark that cannot be written passes on `stop_hook_active` too.
The reason names the way to ask: the ask skill (`/ask`), or `aimost post --thread <thread> --to <owner> --ask "<question>" "<option>" …`; for a role without a *bot* the relay form `aimost post --via <connection> --to <owner> --ask …`; text in a thread is not a question.

#### Scenario: waiting without a card is blocked once
- **WHEN** the last assistant message says `Жду ответа l17.` and the role has no *card*, then the Stop comes again in the same turn
- **THEN** the first Stop is blocked with a reason naming `wait-guard` and `aimost post`, the second is silent, and a new turn is blocked again
Test: NEW `tests/test_waitguard.py` (Guard.test_blocks_a_wait_without_a_card, Guard.test_once_per_turn)

#### Scenario: an open card to the owner lets the turn end
- **WHEN** the role has an open ask record with a post addressed to the *owner* of its connection, and the last message waits for the *owner*
- **THEN** the stop is not blocked
Test: NEW `tests/test_waitguard.py` (Guard.test_an_open_card_to_the_owner_lets_it_pass)

#### Scenario: a closed question or another addressee is no card
- **WHEN** the ask record is answered, or its addressees are not the *owner*, and the message waits for the *owner*
- **THEN** the stop is blocked
Test: NEW `tests/test_waitguard.py` (Guard.test_an_answered_or_foreign_question_is_no_card, Guard.test_a_question_to_someone_else_is_no_card)

#### Scenario: a live confirmation is a card
- **WHEN** the role has an unused confirmation mark with a *card* within its life, and the message waits for the *owner*'s confirmation
- **THEN** the stop is not blocked; a spent confirmation leaves the stop blocked
Test: NEW `tests/test_waitguard.py` (Guard.test_a_live_confirmation_is_a_card, Guard.test_a_spent_confirmation_is_no_card)

#### Scenario: not every mention of waiting is a wait for the owner
- **WHEN** the message says `Готово, всё зелёное.`, a quoted `«жду ответа l17»`, `Жду ответа от ai-plan.`, `не жду ответа` or `The CI job is waiting for your approval.`
- **THEN** the stop is not blocked
Test: NEW `tests/test_waitguard.py` (Guard.test_quiet_when_not_waiting, Guard.test_quoted_or_coded_wait_is_not_counted, Guard.test_wait_for_another_role_is_quiet, Phrases.test_not_a_wait_for_the_owner)

#### Scenario: the last message without a transcript, stop_hook_active, no role
- **WHEN** the input has `last_assistant_message` without a transcript, then with `stop_hook_active`, or the session is no role, or a subagent
- **THEN** the message is judged from the input, `stop_hook_active` without a turn id passes, and no role or a subagent means silence
Test: NEW `tests/test_waitguard.py` (Guard.test_last_assistant_message_without_a_transcript, Guard.test_stop_hook_active_without_a_turn_id, Guard.test_no_role_no_guard, Guard.test_a_subagent_is_silent)

#### Scenario: silent where the owner sits, where there is no card way, and beside the inbox hook
- **WHEN** the *owner* sits in the terminal (`cli`, typed a moment ago), or the role has no *bot* and no relay, or the inbox has unread events or a cursor moved this second, or the *bridge* is not set up
- **THEN** the stop is not blocked, and a *bridge* that is not set up gets no inbox directory written
Test: NEW `tests/test_waitguard.py` (Guard.test_the_owner_sitting_in_the_terminal_is_not_blocked, Guard.test_a_role_without_a_card_way_is_silent, Guard.test_unread_inbox_skips_the_stop, Guard.test_a_fresh_inbox_cursor_skips_the_stop, Guard.test_not_installed_is_silent_and_writes_nothing)
