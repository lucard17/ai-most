# Tasks — mirror-answered-card

## 1. Tests first
- [x] `tests/test_questions.py`: `answered_patch` keeps props, the terminal and panel lines, refuses a bad `where` and an empty answer; `tests/test_askstore.py`: `aimost_answered` reads as `answered`; `tests/test_edge.py`: a question card closed as answered (text, mark, no buttons, stale press and dialog submission refused, redraw refused, second close nothing), the panel wording, a bad `answered` close, a pressed card and an empty answer; `tests/test_mirror.py`: the terminal answer closes the card as answered, a stale press is refused, an older edge gets the cancelled close, a failed close is retried on the next pass, a late card not closed is tried again; `tests/test_ask_cli.py`: a panel answer to a carded question closes the card `✅ Ответ дан в панели: …`, a stale press is refused, the answer event is put.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_mirror.py"` — red on the old code.

## 2. The edge and the bridge
- [x] `src/aimost/questions.py`: `answered_patch`; `src/aimost/edge.py`: `answered_text`; `src/aimost/edgecards.py`: the `answered` outcome in `_change` (a pressed card is left as it is, an empty answer refused), the closed-card checks in `press`, `dialog` and redraw; `src/aimost/askstore.py`: `ask_state` reads `aimost_answered`.
- [x] `src/aimost/mirror.py`: `_close` takes `outcome` and `where`, falls back to the cancelled close on an edge that refuses `answered`; `answer`, `_adopt` and `_reclose` close an answered card as `answered`; `answer` accepts `where: panel` for a question with a card; a failed late close is retried on the next pass.
- [x] `mattermost-plugin/server/cards.go`: `cardRules.open` counts `aimost_answered` as closed; a case in `waiting_test.go`.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_edge.py"` and `-p "test_mirror.py"` — green; the Go tests of `mattermost-plugin/server` — green.

## 3. Documents
- [x] `docs/asks.md`: the example, the late card, the terminal bullet and the panel bullet; `docs/panel.md`: when a question leaves the panel and the local panel's answer; `docs/backlog.md`: the two implemented lines gone; `docs/glossary.md`: the mirror card entry; `SECURITY.md`: the two local words with a card; specs: authority (renamed panel rule and the attest requirement) and questions (panel paragraph, the `aimost ask` command).
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary` — green.

## 4. The suite and the change gates
- [x] Run the whole offline suite and the OpenSpec shape and prose gates.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests` — green.
