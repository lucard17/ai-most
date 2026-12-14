# Tasks — card-options

## 1. Red tests first
- [x] `tests/test_questions.py`: an option as `{"label", "text"}` and as `"label :: meaning"`; the label limit counts the label only; the strict list — taken when exactly one line per button, consecutive and in order, refused for a day summary, a gap, a wrong order, a "3." beside two buttons, a shared context of several parts and mixed buttons; one line per button above the buttons; "Question n of m"; an answered part with its meaning; choices and "📨 Send answers"; the preview; the fold for an old edge.
- [x] `tests/test_edge.py`: a choice changes and records nothing; the send records every part under one batch, with record posts and without; a send before every part is chosen records nothing; own answer among several questions is a choice; a single question is still answered by a press.
- [x] `tests/test_waiting.py`: a send is one event; a half-written send waits; a send by someone not allowed does not count.
- [x] `tests/test_post.py`: the meanings stand next to the buttons through the edge, the output shows the card; an old edge still shows them.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k CardOptions -k Choices -k OldEdge -k send -k meaning` — the new cases fail on main.

## 2. The question and the card
- [x] `questions.py`: `split_options` (in `norm_rec` and `check`), `lift_numbered` replacing the loose meaning check, `render` with the meaning lines, titles, bullets, choices and the send button, `preview`, `wire` and `unfold`.
- [x] `edgecards.py`: `aimost_choices`, the choice on a press and on a typed answer, `_press_send` with `batch` and `batch_parts`; a redraw keeps the choices.
- [x] `waiting.py`: `complete` and one event per send; `post.py`: the fold in the request and the preview in the output; `textcheck.py` checks the meanings as text.
- [x] Hints: the long-label message, the ask-guard hook, `aimost post --help`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green.

## 3. Documents
- [x] `docs/authority.md`, the limits of questions: a choice is display only, a send records every part, and the text hash is checked for a one-part question only.
- [x] `aimost post --help`: the option with its meaning, the strict list, several questions sent together, the preview.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
