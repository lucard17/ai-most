# Tasks — namespaced-wake-word

## 1. Red tests first
- [x] `tests/test_adapters.py`: the resume line of the bundled `claude` adapter ends with `/ai-most:inbox`.
- [x] `tests/test_turn_origin.py`: a turn started by `/ai-most:inbox`, typed or recorded as the command, is a wake.
- [x] `tests/test_dispatch.py`: the resume lines the dispatcher runs end with `/ai-most:inbox`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_adapters.py"` and the same for `test_turn_origin.py` and `test_dispatch.py` — the new tests fail on main.

## 2. The code
- [x] `adapters/claude.py` `wake`: the last word of the launch line is `/ai-most:inbox`.
- [x] `turn_origin.classify`: `/ai-most:inbox` and its command record are a wake.
- [x] `firstrun`: the hint about the plugin names the wake words as they are now.
- [x] `commands/inbox.md`: the command says it runs for both wake words.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; the check must catch a launch line that ends with a bare `/inbox`.

## 3. Documents
- [x] `docs/adapters.md`: the resume line of `claude` (the overview, the adapter's section, the `wake` row of the table, the example adapter) ends with `/ai-most:inbox`, and why.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
