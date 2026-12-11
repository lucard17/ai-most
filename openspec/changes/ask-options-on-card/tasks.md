# Tasks — ask-options-on-card

## 1. Red tests first
- [ ] `tests/test_questions.py` (OptionMeaning): five labelled lines and two buttons are refused with "2 buttons, 5 lines"; a label out of order is refused; one list per part in each part's `text` passes; one part with the list in `context` passes.
- [ ] `tests/test_questions.py` (Render): the explaining lines stand in the part's block above its buttons, also when they came from `context`.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_questions tests.test_post` — the new tests fail on main.

## 2. The check and the card
- [ ] `questions.py` `_check_meaning`: count and order of the labelled lines against the bare-label buttons, per part; the message with both counts and the good shape.
- [ ] `questions.py` `render`: the part's explaining lines moved into its block above the buttons — taken out of the `context`, shown once.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green; the check must catch a list of five for two buttons.

## 3. Documents
- [ ] `docs/` where asking with buttons is described (the good shape: one line per button, in the part's `text` for a question of several parts).
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
