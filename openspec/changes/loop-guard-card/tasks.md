# Tasks — loop-guard-card

## 1. Red tests first
- [x] `tests/test_link.py`: the guard asks for a card with the three buttons, addressed to the owner and mentioning them, once per pause.
- [x] `tests/test_link.py`: "6 more" counts again from the press and hands over the stopped posts; a press by someone else changes nothing.
- [x] `tests/test_link.py`: "no limit" holds for this thread across a restart, another thread keeps the guard; "stop" keeps the pause without a new card until a person writes.
- [x] `tests/test_link.py`: "🚫 Decline" stops, an own answer goes on; the last post let through carries the warning.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_link.py"` — the new tests fail on main.

## 2. The code
- [x] `loopcard.py`: the card, its state per thread, the owner's press as the edge recorded it, the stopped posts.
- [x] `link.py`: `loop_guard` counts from the last "6 more" and skips a thread without limit; the card's sink; the warning on the last post let through; `release_held`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; live on the stand: each of the three buttons, the stopped posts reach the inbox after "6 more" and "no limit", not after "stop".

## 3. Documents
- [x] none: no document describes the loop guard; the card says what each button does, the module's header keeps the rest.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
