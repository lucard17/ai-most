# Tasks — loop-guard-ahead

## 1. The count and the card in advance (red first)

- [x] `tests/test_link.py` (`Rules.test_the_default_limit_is_twenty`, `Rules.test_the_ahead_card_comes_one_post_before_the_limit`, `Rules.test_an_ahead_answer_lets_the_thread_go_on_without_a_stop`, `Rules.test_without_an_answer_the_stop_comes_once_with_no_second_card`, `Rules.test_stop_pressed_in_advance_stops_at_the_limit_without_a_new_card`, `Rules.test_no_limit_pressed_in_advance_turns_the_guard_off`, `Rules.test_a_person_in_the_thread_ends_the_ahead_card_chain`, `Rules.test_ahead_card_not_drawn_when_the_edge_is_down_keeps_the_stop_for_later`): red on `origin/main`; the old tests moved to the limit twenty.
- [x] `src/aimost/loopcard.py`: default limit 20, `ahead`/`stop` in the state, the card in advance, `trip` reusing it, `on_answer` for both cards, `lift`.
- [x] `src/aimost/link.py`: `LOOP_LIMIT` default 20 and the `loop_guard` step that calls `ahead` at the limit minus one.
- [x] `tests/test_looparb.py` (`Mark.test_the_limit_is_twenty_by_default_and_env_overrides` and the chains moved to 21 links): red on `origin/main`.
- [x] `src/aimost/looparb.py`, `src/aimost/edge.py`: `EDGE_LOOP_LIMIT` default 20 and the headers.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_link.py"` and `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_looparb.py"` — the new tests fail on `origin/main`, green now.

## 2. The spec delta

- [x] `openspec/changes/loop-guard-ahead/specs/delivery/spec.md`: the requirement "Agent loop guard" modified — the limit 20, the card in advance, the three presses before the stop, the single card per chain, the edge-down case.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_openspec_shape.py"` and `-p "test_glossary.py"` — green.

## 3. Documents

- [x] none: the limit, the card and its buttons live in the `delivery` spec and the module headers; `docs/` does not describe the loop guard.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_prose_lines.py"` — green.

## 4. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
