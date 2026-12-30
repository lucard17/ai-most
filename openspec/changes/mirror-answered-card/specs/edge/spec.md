## ADDED Requirements

### Requirement: A question card answered outside chat is closed as answered
When the *[edge](../../../../../docs/glossary.md#edge)* receives a `close` request with `outcome: answered` for a question *[card](../../../../../docs/glossary.md#card)*, it SHALL write, in one write, the buttons removed and the properties mark `aimost_answered` = {`where`, `answer`, `by`, `at`}.
The message SHALL start `✅ Ответ дан в терминале: <answer>` when `where` is `terminal`, or `✅ Ответ дан в панели: <answer>` when `where` is `panel`.
The request MUST carry `where` `terminal` or `panel` and a non-empty answer; `answered` for a confirmation *[card](../../../../../docs/glossary.md#card)*, or without that `where` or an answer, SHALL be refused and change nothing.

A *[card](../../../../../docs/glossary.md#card)* that already shows a pressed answer (`aimost_answers`) SHALL be left as it is: chat answered first.
A press or a dialog submission on a *card* with `aimost_answered` SHALL get `⏹ This question is closed: answered in the <where>: <answer> — the press is not taken`, with no record, and a redraw SHALL be refused; a second close SHALL change nothing.

#### Scenario: a question card answered in the terminal
- **WHEN** the *[bridge](../../../../../docs/glossary.md#bridge)* asks the *edge* to close its question *card* with `outcome: answered`, `where: terminal` and the answer "tonight"
- **THEN** the *card* starts `✅ Ответ дан в терминале: tonight`, has no buttons and carries `aimost_answered`; a press from a stale screen or a dialog submission gets the closed text, records nothing and changes nothing; a redraw is refused
Test: `tests/test_edge.py` (EdgeCards.test_a_question_card_is_closed_as_answered)

#### Scenario: the panel wording and a bad request
- **WHEN** the *bridge* closes a question *card* as answered with `where: panel`, then asks for `answered` without `where`, then for a confirmation *card*
- **THEN** the first starts `✅ Ответ дан в панели: <answer>`; the other two are refused and change nothing
Test: `tests/test_edge.py` (EdgeCards.test_a_question_card_answered_in_the_panel_and_a_bad_answered_close)

#### Scenario: a pressed card and an empty answer
- **WHEN** the *bridge* asks for `answered` with an empty answer on a fresh question *card*, then with an answer on a *card* that already shows a pressed answer
- **THEN** the first is refused; the second answers the *card*'s id and changes nothing — the *card* keeps its press and gets no `aimost_answered`
Test: `tests/test_edge.py` (EdgeCards.test_an_answered_close_needs_an_answer_and_yields_to_a_press)
