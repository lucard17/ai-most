# questions Specification

## Purpose
Sessions ask people with buttons in chat (`aimost post --ask`), not with text: a question has addressees, the answer comes back as an event into the asking session's inbox, a free-text answer is checked by retelling before acting.
Questions of answer-sink plugins (see extensions) use the same mechanism, but their answer goes to the sink.

## Requirements

### Requirement: A question has addressees
A `--ask` question SHALL have addressees: in a direct message by default — the owner (or the person of that DM); in a channel `--to` MUST be given (otherwise exit code 2, no post).
Buttons MUST be accepted only from addressees: the edge refuses an outsider's press with a hint, the bridge does not count it, an outsider's answer MUST NOT close a question to the owner.

#### Scenario: a non-addressee presses
- **WHEN** a question "ready to merge?"
  to an MR author with `--to`, and an outsider presses a button
- **THEN** hint "your opinion — in the thread", the answer does not count
Test: `tests/test_questions.py` (Render — addressees in the button context); the edge's refusal and the bridge's count — Oracle: `chat-ask-to.test.sh`

#### Scenario: a channel question without addressees
- **WHEN** `--ask` in a channel without `--to`
- **THEN** exit code 2, no post
Test: `tests/test_post.py` (Asks.test_channel_ask_needs_to_and_flags_after_ask)

### Requirement: Addressees are notified
Addressees SHALL be mentioned in the first line, with the question text in the post body, not only in the attachment card; a question whose addressee would get no notification MUST NOT be sent.
Flags SHALL be read both before and after `--ask`; the recommendation `rec` is an option number or its text.

#### Scenario: a question to two people
- **WHEN** `--ask` with two items and `--to` two people
- **THEN** the first line mentions both, item titles are in the post body
Test: `tests/test_post.py` (Args, Asks.test_channel_ask_needs_to_and_flags_after_ask), `tests/test_questions.py` (Render.test_mentions_first_line_and_titles_in_body, Spec)

### Requirement: A free-text answer — retell before acting
An answer through "✍️ own answer" SHALL arrive as an event that requires, before acting, retelling it in the thread by its consequences and checking with buttons "right / not so"; a button answer MUST arrive without that requirement.

Acting on one's own reading of a free-text answer without the check MUST NOT happen.

#### Scenario: the owner answers in words
- **WHEN** the owner answered a question with own text
- **THEN** the `answer` event carries the retelling requirement
Test: `tests/test_waiting.py` (Real.test_free_text_answer_carries_the_retell_demand, Real.test_button_answer_reaches_the_session_once)

### Requirement: Questions as buttons, not text
A post with two or more questions as text MUST NOT be sent (exit code 4, hint `--ask`); text that is not a question to people (a quote, a log) SHALL pass with `--plain`.
The same rule SHALL apply to edits.

#### Scenario: two questions as text
- **WHEN** the post "Deploy?
  Or wait?"
- **THEN** exit code 4, nothing is posted
Test: `tests/test_post.py` (Basics.test_two_questions_as_text, Channels.test_edit_own_only)

### Requirement: A stale question is cancelled
A session SHALL cancel its question with `--cancel <ask-id|post_id> "<why>"`: the post is edited in place, buttons removed, it starts with "⏹ Question cancelled: …"; someone else's question MUST give exit code 3. An answer to a cancelled question MUST NOT reach the inbox.
`--ttl <hours>` SHALL cancel by deadline; no deadline by default.
`--open-asks` SHALL list the session's open questions.

#### Scenario: the question lost its point
- **WHEN** the session cancels its question with `--cancel` and a reason
- **THEN** no buttons; a press on stale markup does not reach the inbox
Test: `tests/test_post.py` (Asks.test_cancel_open_asks, Asks.test_answered_or_deleted_leaves_the_list), `tests/test_questions.py` (Misc.test_cancelled_patch_keeps_props); an answer after cancel and the ttl sweep — Test: `tests/test_waiting.py` (Real.test_answer_after_cancel_does_not_count, Real.test_ttl_cancels_at_the_deadline)

### Requirement: Questions to the owner are pinned in "Waiting for you"
Every `--ask` SHALL be its own post with its own ask-id; the number of open questions per session MUST NOT be limited.
With `WAITING_POST` on, the bridge SHALL keep one pinned post "Waiting for you" in the owner's direct message: open questions to the owner from all sessions and from answer sinks, `--blocking` on top with 🔴, then by age; answered and cancelled ones MUST NOT stay in the list.

#### Scenario: two questions of one session
- **WHEN** a session asked the owner two `--ask` questions in a row
- **THEN** two posts with different ask-ids, both are lines in "Waiting for you"
Test: `tests/test_waiting.py` (Real.test_pin_drop_and_snooze, Real.test_rows_blocking_on_top_then_oldest)

### Requirement: The bridge reminds about what waits for the owner
With `WAITING_POST` on, the bridge SHALL remind in the owner's direct message: a 🔴 question waiting longer than `WAITING_REMIND_AFTER_H` (1 h by default) — one post with a link, repeated not more often than `WAITING_REMIND_REPEAT_H` (2 h); at `WAITING_DIGEST_AT` hours (10:00, 18:00) — a digest "N waiting, M of them 🔴" and the three oldest.
Nothing waiting — no digest.

#### Scenario: a 🔴 question hangs
- **WHEN** a 🔴 question waits since 13:00
- **THEN** at 14:05 — a reminder, at 15:00 — none, at 16:10 — the second; an answered one — no reminders
Test: `tests/test_waiting.py` (Real.test_blocking_question_reminders, Real.test_digest_once_per_slot_and_none_when_empty)

### Requirement: A resolved question shows the answer
An answered item SHALL show "question → answer — who" in the post; a fully answered question SHALL show it for every item.
An empty "Resolved" post MUST NOT remain.

#### Scenario: the only item answered
- **WHEN** an addressee presses an option of the only item
- **THEN** the post starts with ✅ and contains "question → **answer** — @who"
Test: `tests/test_questions.py` (Render.test_partial_and_done); the press itself — Test: `tests/test_waiting.py` (Real.test_button_answer_reaches_the_session_once), `tests/test_edge_it.py`

### Requirement: Reminder to cancel hanging questions
If during a turn the owner spoke not by a button (terminal, chat message, free-text answer), and the session has open questions to the owner, the Stop hook SHALL once per turn block stopping: the list of open questions and the demand to cancel each with `aimost post --cancel` or keep it.
Without the owner's words or without open questions the hook MUST NOT interfere.

#### Scenario: the owner clarified the task in the terminal
- **WHEN** the session has an open question to the owner, and the owner wrote in the terminal during this turn
- **THEN** at Stop — the list and the demand; the second Stop of the same turn — silent
Oracle: `chat-stale-asks.test.sh`

#### Scenario: a turn without the owner's words
- **WHEN** the turn was started by another session's message, an open question exists
- **THEN** the Stop hook is silent about questions
Oracle: `chat-stale-asks.test.sh`

### Requirement: The owner drops a question from "Waiting for you"
Every `--ask` line in "Waiting for you" SHALL have a "not relevant" button.
The owner's press SHALL cancel the question with reason "dropped by @<owner> from Waiting for you" and put a `cancelled` event into the asking session's inbox; a press by anyone else MUST NOT cancel it.

#### Scenario: the owner drops a session's question
- **WHEN** the owner presses "not relevant" on a session's question line
- **THEN** the question is cancelled in place, the line is gone, the session's inbox gets `cancelled`
Test: `tests/test_waiting.py` (Real.test_pin_drop_and_snooze, Real.test_pin_marks_only_on_the_pin)

### Requirement: Discuss a question in a direct message
A `--ask` question outside a direct message SHALL have one button "💬 discuss in DM".
An addressee's press SHALL open a new thread "Discussion: <first line of the question> — <link to the original post>" in their DM with the session's bot, post one line "discussion moved to DM with @<who>" into the original thread, and put a `discuss` event with the DM thread into the session's inbox.

#### Scenario: an addressee opens a discussion
- **WHEN** an addressee of a channel question presses "💬 discuss in DM"
- **THEN** a "Discussion: …" post in their DM with the bot, a line in the original thread, a `discuss` event in the inbox
Test: `tests/test_waiting.py` (Real.test_discussion_in_a_dm)

### Requirement: A discussion does not break the question
Answer buttons MUST stay live after a discussion is opened.
A non-addressee's press MUST NOT open a discussion; a repeated press by the same person MUST NOT open a second thread.

#### Scenario: a non-addressee presses
- **WHEN** someone who is not an addressee presses the discuss button
- **THEN** a hint, no DM post, no event
Test: `tests/test_waiting.py` (Real.test_discussion_in_a_dm); the hint — the edge

### Requirement: The outcome of a discussion — one line in the original thread
A session SHALL send the outcome with `aimost post --conclude <DM thread root> "<outcome>"`: one line "Outcome of the discussion with @<person>: <outcome>" in the original thread, a mark in the DM thread.
Concluding someone else's discussion MUST give exit code 3; text checks SHALL apply as to a normal post.

#### Scenario: the session concludes
- **WHEN** the session calls `--conclude` with the root of its DM thread
- **THEN** the outcome line in the original thread, a mark in the DM thread
Test: `tests/test_post.py` (Conclude)

### Requirement: "Waiting for you" in sections
"Waiting for you" SHALL split lines into a section "Chat questions" and one section per answer sink.
A button mark MUST NOT be lost when the pin is redrawn.

#### Scenario: chat questions and a sink's question
- **WHEN** two session questions and one sink question wait for the owner
- **THEN** "Chat questions — 2" and "<sink> — 1", each line in its section
Test: `tests/test_waiting.py` (Offline.test_pin_sections_and_unique_action_ids, Real.test_redraw_does_not_lose_a_mark)

### Requirement: Snoozed is out of the list
Every "Waiting for you" line SHALL have a "snooze…" menu: a day, a week, until I say; only the owner snoozes.
A snoozed question MUST NOT show in the list, reminders, digest and the Stop hook until the deadline or "bring back…"; the bottom of the pin SHALL show "💤 snoozed: N".
The asking session SHALL get a `snoozed` event.

#### Scenario: the owner snoozes a question for a day
- **WHEN** the owner picks "snooze… a day" on a session's question line
- **THEN** the line is gone, "💤 snoozed: 1" at the bottom, the session gets `snoozed`, the Stop hook is silent about it; a day later the line is back
Test: `tests/test_waiting.py` (Real.test_pin_drop_and_snooze)

#### Scenario: a sink question snoozed "until I say"
- **WHEN** the owner snoozes a sink question "until I say"
- **THEN** the line is gone even a month later; "bring back…" returns it to its section
Test: `tests/test_waiting.py` (Real.test_snooze_by_someone_else_and_back)

### Requirement: Questions asked past the registry get into the registry
On `serve` start and on `aimost link backfill-asks [--days N]` the bridge SHALL record into the question registry open button questions of the connection's bots within the window (14 days by default) that are missing from it.
Answered, cancelled, deleted questions, posts by non-bots and questions already recorded MUST NOT be recorded again.
A question older than 7 days (`BACKFILL_SNOOZE_DAYS`) SHALL become "snoozed until I say" right away.

#### Scenario: a question asked before the registry existed
- **WHEN** an unanswered bot question hangs in the owner's DM, and it is not in the registry
- **THEN** after `backfill-asks` it is in the registry of the session from `props.agent`, addressed to the owner, and in "Waiting for you"; a repeated run adds nothing
Test: `tests/test_waiting.py` (Real.test_backfill)

### Requirement: Notify channels do not change the in-chat story
Enabling a `notify` channel MUST NOT add or remove any post in chat: the pinned "Waiting for you" and the reminder rules of "The bridge reminds about what waits for the owner" stay exactly as they are with channels on.
A channel is an additional pair of eyes, not a rerouting of the question.

#### Scenario: Telegram on, chat unchanged
- **WHEN** a question is asked and the `telegram` channel is enabled on the connection
- **THEN** the ask post, the pin and the chat reminders are identical to the channel-less ones; the only difference is the extra Telegram message

Test: `tests/test_waiting.py` (pin and reminders unchanged by design: the offer is additive)

### Requirement: A button is a short label, the meaning stands in the post text
An option of a `--ask` question, from the command line or from a `.json` spec, MAY carry its meaning: `{"label": "<button>", "text": "<meaning>"}` in a spec, `"<label> :: <meaning>"` on the command line (the separator with its spaces), or a plain label.
The label SHALL be at most 40 characters, counted as characters and not bytes, after its ends are trimmed; the meaning has no limit.
A question with a longer label MUST NOT be sent (exit code 4, nothing is posted), the same code as for a question over 300 characters.
An option without a label — an object with none, or nothing before " :: " — is refused the same way.

**The message of a long label** SHALL name the offending option by its number and the beginning of its text, and say the limit.
It SHALL say that the details of an option are its meaning, shown on the *[card](../../../docs/glossary.md#card)* next to its button, and show the good shape: `"1 :: <what and why>"` on the command line, `{"label": "1", "text": "<what and why>"}` in a spec, and `--rec N` for the recommended button.
There SHALL be no exception and no override: `--plain` does not apply to a question, and a text post without `--ask` has no options and is not checked.
The buttons the *[bridge](../../../docs/glossary.md#bridge)* adds itself and the star on the recommended one are outside the limit.

**A bare label** — a number or a single letter, optionally followed by a dot or a closing parenthesis — is a reference, and its meaning SHALL stand on the *card*.
A bare button with a meaning of its own passes.
Bare buttons without one SHALL take their meanings from a numbered list in the part's text, or in the question's context when the question has one part, and only when the list is plainly theirs:
- a line counts when it is a list item: the label, case as on the button, then ".", ")" or a dash, then a space ("1. …", "A) …", "1 — …"); prose that starts with a label ("A merge is pending", "1:30 deploy", "1 file was removed") is none;
- the items of the buttons' labels, and every other numbered or lettered list item beside them, are exactly one per button;
- they stand in one field, consecutive and in the buttons' order, each with text after the label.

Then the lines leave the text and become the meanings of their buttons.
Otherwise the question MUST NOT be sent (exit code 4, nothing is posted), and the message SHALL say to give each button its meaning, with both shapes.
A question of several parts takes no list from the shared context, and a part that mixes bare buttons with others takes none either.
This refusal is the asking *bridge*'s: the *edge*, checking a request, SHALL leave a list that is not plainly the buttons' where it is and draw the question as it came, so that a question of a *bridge* older than this rule is not refused there.

#### Scenario: a sentence with consequences as an option
- **WHEN** an option of 200 characters ("Yes (Recommended): I will do A, then B, because …") is passed to `--ask`
- **THEN** exit code 4, nothing is posted, the message names the option and the limit of 40 and says the details are the option's meaning, shown next to its button
Test: `tests/test_questions.py` (OptionLength.test_a_long_option_is_refused_with_the_message), `tests/test_post.py` (Asks.test_a_long_option_posts_nothing)

#### Scenario: a short label passes
- **WHEN** an option of 25 characters is passed
- **THEN** the question is posted with that button
Test: `tests/test_questions.py` (OptionLength.test_a_short_option_passes)

#### Scenario: exactly the limit and one over
- **WHEN** an option has exactly 40 characters, and then another has 41
- **THEN** the first passes and the second is refused
Test: `tests/test_questions.py` (OptionLength.test_the_limit_is_inclusive)

#### Scenario: characters, not bytes
- **WHEN** an option is 40 Cyrillic letters (80 bytes), or 40 emoji of one code point each, and another is 41 Cyrillic letters
- **THEN** the first two pass and the third is refused
Test: `tests/test_questions.py` (OptionLength.test_characters_not_bytes)

#### Scenario: a number or a numbered label
- **WHEN** the options are "1. Deploy now (Recommended)", "2. Wait"
- **THEN** they pass, and `--rec 1` puts the star on the first button
Test: `tests/test_questions.py` (OptionLength.test_numbers_and_numbered_labels_pass)

#### Scenario: a .json spec is checked as well
- **WHEN** a `.json` spec has a part with an option of 200 characters
- **THEN** the same refusal, exit code 4
Test: `tests/test_questions.py` (OptionLength.test_a_json_spec_is_checked)

#### Scenario: a plain text post is untouched
- **WHEN** a post without `--ask` is sent with `--plain`, with a line of 200 characters in it
- **THEN** the option rule is not involved and the post goes out
Test: `tests/test_post.py` (Asks.test_a_plain_post_has_no_option_rule)

#### Scenario: the refusal names the option and the limit
- **WHEN** the second of three options is over the limit
- **THEN** the message says "option 2", shows its beginning cut with an ellipsis and says "at most 40"
Test: `tests/test_questions.py` (OptionLength.test_the_message_names_the_option_and_the_limit)

#### Scenario: a label with its meaning
- **WHEN** a session runs `aimost post --ask "<question>" "✅ Merge :: merge the spec, code starts" "⏳ Wait :: not yet" --rec 1`, or a spec gives `{"label": "✅ Merge", "text": "merge the spec, code starts"}`
- **THEN** the buttons are "⭐ ✅ Merge" and "⏳ Wait", and the meanings stand next to them
Test: `tests/test_questions.py` (CardOptions.test_a_dict_option, CardOptions.test_a_colon_colon_option_on_the_command_line, CardOptions.test_the_label_limit_counts_the_label_only)

#### Scenario: numbered buttons without their meaning on the card
- **WHEN** a session runs `aimost post --ask "<question>" "1" "2" "3" --rec 1`
- **THEN** exit code 4, nothing is posted, and the message shows `"1 :: <what and why>"` and `{"label": "1", "text": "<what and why>"}`
Test: `tests/test_questions.py` (OptionMeaning.test_bare_labels_without_meaning_are_refused), `tests/test_post.py` (EdgeAsks.test_numbered_buttons_without_meaning_post_nothing)

#### Scenario: numbered buttons with their list
- **WHEN** a `.json` spec has `context` "1. Merge as it is (Recommended)\n2. Ask for changes\n3. Close" and the options "1", "2", "3"
- **THEN** the question is posted, the three lines leave the context and stand next to their buttons
Test: `tests/test_questions.py` (OptionMeaning.test_the_list_in_context_or_text_passes)

#### Scenario: a day summary is no meaning
- **WHEN** the context is "Today:\n1. #232 merged\n2. #233 open\nWhat next?\n1. Release\n2. Wait" and the options "1", "2"
- **THEN** exit code 4, nothing is posted: four lines start with a button's label for two buttons
Test: `tests/test_questions.py` (OptionMeaning.test_a_day_summary_is_no_meaning)

#### Scenario: a list that is not exactly the buttons'
- **WHEN** the list of buttons "1", "2" has a line between its items, is out of order, or goes on with "3. Later"
- **THEN** exit code 4, nothing is posted
Test: `tests/test_questions.py` (OptionMeaning.test_a_day_summary_is_no_meaning, OptionMeaning.test_several_parts_take_no_list_from_the_shared_context, OptionMeaning.test_mixed_bare_and_word_buttons_are_refused)

#### Scenario: prose is no meaning
- **WHEN** the buttons are "A", "B" under the context "A merge is pending\nB-side tests are red", or "1", "2" under "Plan:\n1:30 deploy\n2:00 notify"
- **THEN** exit code 4, nothing is posted
Test: `tests/test_questions.py` (OptionMeaning.test_prose_is_no_meaning, CardOptions.test_an_empty_label_before_the_separator_is_refused)

#### Scenario: an older bridge's list on the edge
- **WHEN** a *bridge* older than this rule asks a question of two parts with the list of the first part's buttons "1", "2" in the shared context
- **THEN** the *edge* draws the *card* with the list where it was, and refuses nothing
Test: `tests/test_edge.py` (EdgeCards.test_the_edge_draws_an_older_bridges_list_as_it_came), `tests/test_questions.py` (OptionMeaning.test_the_edge_draws_an_older_bridges_list_as_it_came)

#### Scenario: word options need no list
- **WHEN** a question has the options "Merge" and "Wait" and no context
- **THEN** the question is posted
Test: `tests/test_questions.py` (OptionMeaning.test_word_options_are_not_checked)

### Requirement: A question card is published by the edge
`aimost post --ask` SHALL ask the *[edge](../../../docs/glossary.md#edge)* for the question *card* (*edge* spec, "The *edge* publishes a *card* on its *[bot](../../../docs/glossary.md#bot)*'s request") and SHALL record the *card*'s id, not a post of its *bot*, in the registry of questions.
An answer SHALL count only on the *edge*'s *card* whose `requester` is the asking *bot*; a press on a question *card* a *bot* drew MUST NOT reach the inbox.
The *edge* SHALL redraw its own *card* after each answered part, each choice and each send.
`--cancel`, the deadline of `--ttl` and the redraw of a question a sink's plugin answered SHALL go to the *edge* as requests of kind `close` or `redraw`.

The free-text dialog SHALL stay as it is, recorded by the *edge* on its *card*.

#### Scenario: a question of two parts
- **WHEN** a role asks a question of two parts, and the *[owner](../../../docs/glossary.md#owner)* chooses an option in the first, types an answer in the second and presses "📨 Send answers"
- **THEN** the *edge*'s *card* shows both answers, and the session gets one `answer` event with both, carrying the retelling demand
Test: `tests/test_post.py` (EdgeAsks.test_a_question_goes_through_the_edge), `tests/test_edge.py` (EdgeCards.test_own_answer_in_several_questions_is_a_choice), `tests/test_waiting.py` (EdgeCard.test_sent_answers_reach_the_session_as_one_event)

#### Scenario: a press on a question card a bot drew
- **WHEN** a session posts a question *card* with its own *bot* and the *owner* presses a button
- **THEN** no record, no `answer` event
Test: `tests/test_waiting.py` (EdgeCard.test_a_bot_drawn_question_is_not_answered)

#### Scenario: the session cancels its question
- **WHEN** the session runs `aimost post --cancel <ask-id> "<why>"`
- **THEN** the *edge* closes its *card* in place with "⏹ Question cancelled: <why>", and a later press does not reach the inbox
Test: `tests/test_post.py` (EdgeAsks.test_cancel_goes_through_the_edge)

#### Scenario: the edge does not answer
- **WHEN** a role asks a question, and the command `/agent card` fails
- **THEN** `aimost post --ask` exits with code 3, the request post is deleted, and no question is in the thread, neither as a *card* nor as text
Test: `tests/test_post.py` (EdgeAsks.test_the_edge_down_refuses_a_question)

### Requirement: The owner declines a question
Every question *card* SHALL carry a "🚫 Decline" button, whatever `ASK_BUTTON` says; those who may answer the question MAY press it, and a press by anyone else MUST NOT count.
The *edge* SHALL record the press as an `answer` record with `declined: true` and no option, and SHALL redraw its *card* closed, "🚫 declined — @<who>", without buttons; no reason is asked.
The *[bridge](../../../docs/glossary.md#bridge)* SHALL put one `answer` event marked `declined`, without an option, into the asking session's inbox, and SHALL take the question as closed: the registry, the "Waiting for you" pin and the reminder to cancel hanging questions treat it as closed, and a later press MUST NOT reach the inbox.
A confirmation *card* SHALL NOT carry it; its "❌ Cancel" is the *owner*'s no.

#### Scenario: the owner declines
- **WHEN** the *owner* presses "🚫 Decline" on a question *card* of two parts with one part answered
- **THEN** the *card* reads "🚫 declined — @*owner*" without buttons, the session gets one `answer` event marked `declined` with no option, and the question leaves "Waiting for you"
Test: NEW — `tests/test_edge.py` (EdgeCards.test_decline_closes_the_card), `tests/test_waiting.py` (EdgeCard.test_a_decline_closes_the_question)

#### Scenario: a non-addressee declines
- **WHEN** a *[person](../../../docs/glossary.md#person)* who is not an addressee presses "🚫 Decline"
- **THEN** the *edge* answers that the question is for its addressees, records nothing, and the question stays open
Test: NEW — `tests/test_edge.py` (EdgeCards.test_a_non_addressee_cannot_decline)

### Requirement: An option's meaning stands next to its button
A part whose options carry meanings SHALL show, right above its buttons and after the part's own text, one line per button in the buttons' order: the label in bold, then " — " and the meaning, with ⭐ before the recommended one.
The meaning is markdown and renders inside the *card*'s text (a table, code, a link).
A part without meanings shows no such lines.

**Titles.** A question of one part SHALL show its question alone, with no number before it.
A question of several parts SHALL title each "Question <n> of <total>: <question>", and where the post body lists the questions, it lists them with bullets, not numbers.

**An answered part** SHALL show the chosen label in bold with its meaning and who answered ("✅ **✅ Merge** — merge the spec · @ann"), and without a meaning "✅ **<label>** — @<who>", as before.

**The session sees the *card*.** `aimost post --ask` SHALL print, after the link and the question's id, the *card* as the person will see it in plain text: the message, each part's title, text and meaning lines, and its buttons in brackets, the "🚫 Decline" the *edge* adds included, and "❓" when the connection asks for it.
When the *card* has meanings, the output SHALL end with a note that an older *edge* shows them as plain lines at the end of the part's text.

**The own-answer dialog** SHALL show the part's text and its meaning lines above the field, so the person sees what the buttons offer while typing.

#### Scenario: meanings above the buttons
- **WHEN** a question of one part has the text "why" and the options "✅ Merge :: merge the spec" and "⏳ Wait :: not yet" with `--rec 1`
- **THEN** the part reads "why", then "⭐ **✅ Merge** — merge the spec" and "**⏳ Wait** — not yet", and its title is the question alone
Test: `tests/test_questions.py` (CardOptions.test_one_line_per_button_above_the_buttons), `tests/test_post.py` (EdgeAsks.test_the_meanings_stand_next_to_the_buttons_and_the_agent_sees_the_card)

#### Scenario: several questions
- **WHEN** a question has two parts, "Deploy now" and "Notify the team"
- **THEN** they are titled "Question 1 of 2: Deploy now" and "Question 2 of 2: Notify the team", and the body lists them with bullets
Test: `tests/test_questions.py` (CardOptions.test_several_parts_are_titled_question_n_of_m, Render.test_mentions_first_line_and_titles_in_body)

#### Scenario: an answered part
- **WHEN** ann presses "✅ Merge", whose meaning is "merge the spec"
- **THEN** the part reads "✅ **✅ Merge** — merge the spec · @ann"
Test: `tests/test_questions.py` (CardOptions.test_an_answered_part_shows_the_label_its_meaning_and_who)

#### Scenario: the agent sees what it sent
- **WHEN** a session asks a question with meanings
- **THEN** the output ends with `the card as the person sees it:`, the meaning lines and "[⭐ ✅ Merge]  [⏳ Wait]  [✍️ own answer]", then "[🚫 Decline]"
Test: `tests/test_questions.py` (CardOptions.test_the_card_as_the_person_sees_it), `tests/test_post.py` (EdgeAsks.test_the_meanings_stand_next_to_the_buttons_and_the_agent_sees_the_card, EdgeAsks.test_the_question_button_follows_the_setting)

#### Scenario: the dialog shows the meanings
- **WHEN** the person presses "✍️ own answer" on a part with the text "why" and the buttons "go" (deploy now) and "stop" (wait)
- **THEN** the dialog opens with "why", then "**go** — deploy now" and "**stop** — wait"
Test: `tests/test_edge.py` (EdgeCards.test_the_own_answer_dialog_shows_the_meanings)

### Requirement: Several questions are answered together
On a question of several parts whose buttons are all the *edge*'s (no answer sink, no sink's own buttons), a press on an option SHALL be a choice, not an answer.
The chosen button SHALL carry ✅ in place of its star, the other buttons SHALL stay, and a press on another option of the same part SHALL change the choice.
A typed answer ("✍️ own answer") SHALL be a choice too: the part shows "✅ «<text>»", its button carries ✅, and a later option or typed answer replaces it.
The post body SHALL say how many parts are chosen and that a choice can change until "📨 Send answers" is pressed.

**The send.** "📨 Send answers" SHALL appear once every part has a choice.
Nothing SHALL reach the session, and nothing SHALL be recorded as an answer, before it is pressed; a press on it before every part has a choice is refused with a note and records nothing.
A press on it after the answers were sent — a second 📨 at the same moment, or a stale button — SHALL say they were already sent and record nothing: the *edge* serves one 📨 at a time and reads the *card* again before it records.
When it is pressed, every chosen part SHALL become an answer at once, by the person who pressed it, and the session SHALL get one `answer` event with all of them, one line per part, with the retelling demand when any part was typed.

**What stays.** A question of one part SHALL stay as it is: a press is the answer.
A question with an answer sink SHALL keep a press as the answer of its part.
An answer recorded without a send, as an *edge* older than this requirement records each press, SHALL still reach the session as an event of its own part.

#### Scenario: a choice changes
- **WHEN** the *owner* presses "yes" and then "no" in the first part of a question of two parts
- **THEN** the "no" button carries ✅, "yes" is still there, no record is written and the session gets nothing
Test: `tests/test_edge.py` (EdgeCards.test_a_choice_can_change_and_nothing_is_recorded_until_send), `tests/test_questions.py` (Choices.test_a_choice_carries_a_check_and_the_send_button_waits_for_every_part)

#### Scenario: the send button waits for every part
- **WHEN** one of two parts has a choice
- **THEN** there is no "📨 Send answers", and a send pressed anyway records nothing
Test: `tests/test_edge.py` (EdgeCards.test_send_before_every_part_is_chosen_records_nothing, EdgeCards.test_a_second_send_is_already_sent), `tests/test_questions.py` (Choices.test_a_choice_carries_a_check_and_the_send_button_waits_for_every_part)

#### Scenario: own answer among several questions
- **WHEN** the *owner* types "after 18:00" for the second part, then presses an option there, then types the answer again, chooses the first part and sends
- **THEN** until the send nothing is recorded, the *card* shows the typed answer with ✅ and then the option instead, and the send records the first part's option and the typed text
Test: `tests/test_edge.py` (EdgeCards.test_own_answer_in_several_questions_is_a_choice)

#### Scenario: one event for all answers
- **WHEN** the *owner* sends option "yes" for the first part and the typed "after 18:00" for the second
- **THEN** the session gets one `answer` event: "answers to ask-1, sent together:", "item 1 «p1»: yes", "item 2 «p2»: after 18:00" and the retelling demand
Test: `tests/test_waiting.py` (EdgeCard.test_sent_answers_reach_the_session_as_one_event, EdgeCard.test_an_unfinished_send_waits_for_its_last_record, EdgeCard.test_a_send_by_someone_not_allowed_does_not_count)

#### Scenario: an edge older than the send
- **WHEN** the *edge* records each press of a question of two parts as the answer of its part
- **THEN** the session gets one `answer` event per part, as before
Test: `tests/test_waiting.py` (EdgeCard.test_two_parts_on_the_edge_card)

#### Scenario: a single question
- **WHEN** a question has one part and its addressee presses an option
- **THEN** the press is the answer, as before
Test: `tests/test_edge.py` (EdgeCards.test_a_single_question_press_is_still_the_answer), `tests/test_questions.py` (Choices.test_a_single_question_and_a_sinks_question_do_not_choose)

### Requirement: An edge older than the meanings still shows them
The *bridge* SHALL send the meanings of a part both as its meanings and folded into the part's text, as "<label> — <meaning>" lines after the text, the folded block named in the request.
An *edge* that knows the meanings SHALL take the folded block out of the text before it checks the question, and draw the meanings next to the buttons.
An *edge* older than this requirement draws the part's text, so the meanings stand on its *card* and its own check of bare labels finds their lines.
A part without meanings SHALL be sent unchanged.

#### Scenario: the edge was not upgraded
- **WHEN** the *bridge* knows the meanings, the *edge* does not, and a question with "✅ Merge :: merge the spec, code starts" and "⏳ Wait :: not yet" is asked
- **THEN** the part on the *card* reads its text, then "✅ Merge — merge the spec, code starts" and "⏳ Wait — not yet"
Test: `tests/test_post.py` (EdgeAsks.test_an_edge_older_than_the_meanings_still_shows_them), `tests/test_questions.py` (OldEdge.test_the_meanings_are_folded_into_the_text_and_taken_out_again, OldEdge.test_nothing_is_folded_without_meanings)
