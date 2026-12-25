# Tasks — ask-card-confirmers

## 1. Red tests first

- [x] `tests/test_edge.py` (`Addressees`, `EdgeCards`): a press, a decline, a typed answer and a question about the card from the asking role's confirmer are taken; a stale or missing heartbeat leaves only the addressees.
- [x] `tests/test_waiting.py` (`EdgeCard`, `QuestionButton`): an answer, a decline, a discussion and a question about the card from the role's confirmer reach the session.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k confirmer -k stale_or_missing` — the confirmer cases fail on the old code.

## 2. The edge gate

- [x] `src/aimost/edgecards.py`: the question card takes presses from addressees and from the asking bot's fresh heartbeat confirmers; the "❓" button and the dialog check the same set.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_edge -v` — green.

## 3. The bridge count

- [x] `src/aimost/waiting.py`: `on_answers`, `on_discuss` and `on_questions` add the role's confirmers to the allowed ids; a sink question stays with the owner only.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_waiting -k test_confirm -v` — green.

## 4. Documents

- [x] `docs/authority.md`: a confirmer may answer the role's questions; a question card takes a press from its addressees and the role's owner, co-owners and confirmers, read from the asking bot's heartbeat.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines tests.test_diagrams` — green.

## 5. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
