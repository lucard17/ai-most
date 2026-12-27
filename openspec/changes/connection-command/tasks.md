# Tasks — connection-command

## 1. Red tests first

- [ ] `tests/test_connection_command.py`: show, set, unset, the refusals, two writers.
- [ ] `tests/test_connection_command.py`: `ASK_RELAY_ROLE_<role>` is set and shown.
- [ ] `tests/test_hooks.py`: the button from chat, the typed turn, the peer's turn.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_connection_command.py"` — red on the old code.

## 2. Code

- [ ] `src/aimost/connections.py`: the shown keys, the one writer of a key under a lock; `src/aimost/botadmin.py`: admission, removal and the renames write through it.
- [ ] `src/aimost/cli_connection.py`: `ls`, `show`, `set`, `unset`, `--json`, `--from`, `--new`.
- [ ] `src/aimost/confirm.py`: the built-in pattern, and the same line in `src/aimost/data/config/confirm-patterns.example`; `src/aimost/hooks.py`: the peer guard's rule.
- [ ] `src/aimost/firstrun.py`, `src/aimost/link.py`, `src/aimost/edgecmds.py`, `commands/setup.md`: hints name `aimost connection set` or `unset`.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_connection_command.py"` and the same with `-p "test_hooks.py"` — green.

## 3. Documents

- [ ] `docs/connections.md`: the command with examples, the lists of shown and known hidden keys, how a secret is set, that the guard also matches the words in a search.
- [ ] `docs/authority.md`: a change of a connection needs the button; `README.md`: a line and the link.
- Verify: `test -f docs/connections.md && grep -q 'docs/connections.md' README.md && AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` — green.

## 4. The suite and the change gates

- [ ] Run the whole offline suite and the OpenSpec shape and prose gates.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests` — green.
