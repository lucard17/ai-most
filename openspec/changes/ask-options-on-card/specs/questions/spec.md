## MODIFIED Requirements

### Requirement: A button is a short label, the meaning stands in the post text
**The limit.** An option of a `--ask` question, from the command line or from a `.json` spec, SHALL be at most 40 characters, counted as characters and not bytes, after its ends are trimmed.
A question with a longer option MUST NOT be sent (exit code 4, nothing is posted), the same code as for a question over 300 characters.
There SHALL be no exception and no override: `--plain` does not apply to a question, and a text post without `--ask` has no options and is not checked.
The buttons the *[bridge](../../../../../docs/glossary.md#bridge)* adds itself and the star on the recommended one are outside the limit.

**The refusal of a long option** SHALL:
- name the offending option by its number and the beginning of its text, and say the limit;
- say that the details of the options belong in the post text above the buttons, and that the button carries a short label or the option's number;
- show the good shape: a numbered list of the options in the post text, the buttons "1", "2", "3", the label "(Recommended)" on the recommended option in the list and `--rec N` for its button.

**A bare label.** An option that is a number or a single letter, optionally followed by "."
or ")", SHALL have its meaning on the *[card](../../../../../docs/glossary.md#card)* itself: the part's `text`, or the `context` of a question of one part, SHALL hold a line that starts with that label (for example "1. Merge as it is (Recommended) — …").
A question with a bare label whose meaning is not on the *card* MUST NOT be sent (exit code 4, nothing is posted).
The message SHALL say that the meaning of a numbered button belongs in the *card* and show a `.json` spec with the numbered list in `context`; on the command line, which has no field for the list, it SHALL say to use that spec.

**The good shape** the messages show SHALL put the numbered list into a `.json` spec, never into a separate post: into `context` for a question of one part, into each part's `text` for a question of several.

**One line per button.** For a part whose buttons are bare labels, the explaining lines SHALL be one per button, labelled exactly as the buttons and in their order.
A labelled line is one that starts with a label of the buttons' kind — a number for number buttons, any single letter in the buttons' case for letter buttons — followed by "."
or ")" and a space.

**Where, and the refusal.** They SHALL stand in the part's `text`, or in the `context` when the question has one part; a list there with more or fewer labelled lines, or a label out of order, MUST NOT be sent (exit code 4, nothing is posted).
The message SHALL say how many buttons and how many explaining lines it found, and show the good shape again.

**Next to the buttons.** The *card* SHALL show a part's explaining lines in that part's block, right above its buttons, and once: lines given in the `context` move from it into the block, so a long `context` never puts the meaning out of sight of the buttons.

#### Scenario: a sentence with consequences as an option
- **WHEN** an option of 200 characters ("Yes (Recommended): I will do A, then B, because …") is passed to `--ask`
- **THEN** exit code 4, nothing is posted, the message names the option and the limit of 40 and says the details belong in the post text above the buttons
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
- **WHEN** the options are "1", "2", "3", or "1. Deploy now (Recommended)", "2. Wait"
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

#### Scenario: numbered buttons without their meaning on the card
- **WHEN** a session runs `aimost post --ask "What do we do with repo!58?"
  "1" "2" "3" --rec 1`
- **THEN** exit code 4, nothing is posted, and the message shows a `.json` spec with "1. …", "2. …", "3. …" in `context`
Test: `tests/test_questions.py` (OptionMeaning.test_bare_labels_without_meaning_are_refused), `tests/test_post.py` (EdgeAsks.test_numbered_buttons_without_meaning_post_nothing)

#### Scenario: numbered buttons with the list in the card
- **WHEN** a `.json` spec has `context` "1. Merge as it is (Recommended)\n2. Ask for changes\n3. Close" and the options "1", "2", "3"
- **THEN** the question is posted, the list stands above the buttons
Test: `tests/test_questions.py` (OptionMeaning.test_the_list_in_context_or_text_passes)

#### Scenario: word options need no list
- **WHEN** a question has the options "Merge" and "Wait" and no context
- **THEN** the question is posted
Test: `tests/test_questions.py` (OptionMeaning.test_word_options_are_not_checked)

#### Scenario: more listed points than buttons
- **WHEN** the `context` lists "1." to "5." (a summary, then the options as points 3 and 4) and the buttons are "1" and "2"
- **THEN** exit code 4, nothing is posted, and the message says 2 buttons and 5 labelled lines
Test: NEW — `tests/test_questions.py` (OptionMeaning.test_the_list_matches_the_buttons)

#### Scenario: the meaning stands next to the buttons
- **WHEN** a question has a `context` of a dozen lines ending in "1. Deploy now", "2. Wait", "3. Skip" and the buttons "1", "2", "3"
- **THEN** it is posted, and the part's block shows those three lines right above its buttons
Test: NEW — `tests/test_questions.py` (Render.test_the_explaining_lines_stand_above_the_buttons)

#### Scenario: two parts, a list each
- **WHEN** a spec has two parts with bare-label buttons, each with its own "1. …", "2. …" in its `text`
- **THEN** both pass, and each block shows its own lines above its buttons
Test: NEW — `tests/test_questions.py` (OptionMeaning.test_two_parts_a_list_each)

#### Scenario: fewer lines than buttons, or out of order
- **WHEN** three buttons "1", "2", "3" stand under "1. Deploy" and "2. Wait" only, and then under "1. Deploy", "3. Skip", "2. Wait"
- **THEN** both are refused with exit code 4; the first message says 3 buttons and 2 labelled lines
Test: NEW — `tests/test_questions.py` (OptionMeaning.test_fewer_lines_or_out_of_order_are_refused)

#### Scenario: several parts, the lists in the context
- **WHEN** a spec has two parts with buttons "1", "2" each and both lists stand in `context`
- **THEN** refused with exit code 4: each part's list belongs in its own `text`
Test: NEW — `tests/test_questions.py` (OptionMeaning.test_several_parts_need_their_own_text)

#### Scenario: a line that only starts with a capital
- **WHEN** the buttons are "A" and "B", the `context` holds "A) Deploy", "B) Wait" and a line "I think we should deploy"
- **THEN** it passes: "I think" is not a labelled line
Test: NEW — `tests/test_questions.py` (OptionMeaning.test_a_sentence_is_not_a_labelled_line)

#### Scenario: more lettered points than letter buttons
- **WHEN** the buttons are "A" and "B" and the `context` lists "A) Summary", "B) Facts", "C) Deploy", "D) Wait"
- **THEN** refused with exit code 4: 2 buttons and 4 labelled lines
Test: NEW — `tests/test_questions.py` (OptionMeaning.test_more_letters_than_buttons_are_refused)
