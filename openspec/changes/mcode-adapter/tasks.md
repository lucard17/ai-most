# Tasks — mcode-adapter

## 1. The adapter module (red first)

- [x] Write the failing tests first: `tests/test_adapters.py` (the `mcode` module answers the interface functions and its column exists), `tests/test_hooks.py` (RoleOf: the registry's directory, the hand-kept map, an unknown directory, `AIMOST_ROLE`).
- [x] `src/aimost/adapters/mcode.py`: the name, `WRITE_TOOLS`, `READ_TOOLS`, `role_of`, `turn_origin`, `refuse`, the session map (`note_session`, `find`, `hint`), `wake`, `live`, `nudge`.
- [x] `src/aimost/adapters/__init__.py`: add `mcode` to the bundled list; `src/aimost/hooks.py`: add it to the Codex family and note the session by harness.

Verify: `python3 -m unittest tests.test_adapters tests.test_hooks -v` — the check must catch: a role found for a directory no entry names, a session id overwritten by a second noting, a wake without `--cwd`.

## 2. The shell test (red first)

- [x] Write the failing test first: `tests/test_hooks.py` (ConfirmGuard and QuoteGuard: a lower-case `bash` call with a merge command is refused in a turn the chat started; a harness without the mapping behaves as before).
- [x] `src/aimost/hooks.py`: one function that answers whether the tool is the shell from the name and the adapter's `WRITE_TOOLS`; both guards use it.

Verify: `python3 -m unittest tests.test_hooks -v` — the check must catch: a guard that still compares with `Bash`, a `write` tool taken for the shell.

## 3. `aimost setup --mcode` (red first)

- [x] Write the failing tests first: `tests/test_mcode_setup.py` (the file written with the switch on, the owner's groups kept, twice is a no-op, an invalid file refused, remove, the shim and `code-root` apart from Codex's).
- [x] `src/aimost/mcode_setup.py` and `--mcode` in `src/aimost/cli_setup.py`; a `--check` line for a missing or stale block on a machine with `mcode`.
- [x] The *bridge*'s skills for `mcode`: `mcode-skills/inbox/SKILL.md`, `mcode-skills/session-mode/SKILL.md` and the shared `skills/remind/SKILL.md`, copied by `install_skills`, removed by `remove` and reported by `check`; tests in `Skills` and `Check` of `tests/test_mcode_setup.py`.

Verify: `python3 -m unittest tests.test_mcode_setup tests.test_setup -v` — the check must catch: a rewrite of the owner's group, a missing `"enabled": true`, a shim shared with Codex.

## 4. The stand

- [x] A run of the real `mcode` on a disposable setup: a wake through the ACP worker, a guard refusal in a chat-started turn, the nudge into a window; recorded as an integration test that is skipped where `mcode` is absent.

Verify: `AIMOST_IT=1 python3 -m unittest tests.test_mcode_it -v` — the check must catch: a refusal that does not reach the model, a wake that opens a second session.

## 5. Documents

- [x] `docs/mcode.md`: what runs where, `aimost setup --mcode`, the entry a role needs, the permission modes and what each leaves to the guards; linked from the README.
- [x] `docs/adapters.md` and `docs/harnesses.md`: the `mcode` column and row, with what each method does or "Absent".
- [x] The glossary needs no new term; the spec gates are green after the delta is applied.

Verify: `python3 -m unittest tests.test_adapters tests.test_glossary tests.test_openspec_shape tests.test_prose_lines -v` — the check must catch: an adapter without a documented column, a term used without its link.
