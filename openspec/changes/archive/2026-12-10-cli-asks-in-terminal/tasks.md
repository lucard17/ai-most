# Tasks — cli-asks-in-terminal

## 1. Red tests first
- [x] `tests/test_hooks.py` (AskGuard): label `cli`, `aimost post --via c --ask "q" "1" "2"` with no `--to` and with `--to <owner>` — refused, the reason names the terminal; `--to someone-else` — passes; `aimost confirm …` — passes; label `chat` — passes.
- [x] `tests/test_hooks.py` (AskGuardAuto): `auto` with a bot, the owner typed after their latest chat word — the card to the owner refused; the owner's chat word is the latest — passes.
- [x] `tests/test_plugin.py`: the ask guard is registered on `Bash` too.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_hooks tests.test_plugin -v` — the new tests fail on main.

## 2. The guard
- [x] `ask_guard`: on the shell tool, parse the command for `aimost post` with `--ask` (a chain is read command by command, as the peer guard reads it); the addressees from `--to`, none meaning the owner; decide the place as for the question dialog and refuse a card where the place is the terminal.
- [x] `hooks/hooks.json`: the ask guard on `Bash`; the Codex hook list has no ask guard (Codex has no question dialog), nothing to add there.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; the check must catch a card to the owner that passes in `cli`, and a question to a colleague that is refused.

## 3. Documents
- [x] `docs/authority.md`, the section on where a session asks the owner: the card is refused where the terminal is the place.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
