# Tasks — mirror-answered-card

## 1. Tests first
- [x] `tests/test_questions.py`: `answered_patch` keeps props, the terminal and panel lines; `tests/test_askstore.py`: `aimost_answered` reads as `answered`; `tests/test_edge.py`: a question card closed as answered (text, mark, no buttons, stale press refused, redraw refused, second close nothing), the panel wording, a bad `answered` close; `tests/test_mirror.py`: the terminal answer closes the card as answered and a stale press is refused.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_mirror.py"` — red on the old code.

## 2. The edge and the bridge
- [x] `src/aimost/questions.py`: `answered_patch`; `src/aimost/edge.py`: `answered_text`; `src/aimost/edgecards.py`: the `answered` outcome in `_change`, the closed-card checks in `press`, `dialog` and redraw; `src/aimost/askstore.py`: `ask_state` reads `aimost_answered`.
- [x] `src/aimost/mirror.py`: `_close` takes `outcome` and `where`; `answer`, `_adopt` and `_reclose` close an answered card as `answered`.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_edge.py"` and `-p "test_mirror.py"` — green.

## 3. Documents
- [x] `docs/asks.md`: the example, the late card and the terminal bullet.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary` — green.

## 4. The suite and the change gates
- [x] Run the whole offline suite and the OpenSpec shape and prose gates.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests` — green.
