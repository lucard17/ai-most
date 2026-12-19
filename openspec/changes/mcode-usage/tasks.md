# Tasks — mcode-usage

## 1. The recorder (red first)

- [x] Write the failing tests first: `tests/test_mcode_usage.py` (a Stop records the new message; a second Stop reads only what is new; a rewritten file does not double-count; an unfinished line waits; no role records nothing) and `tests/test_hooks.py` (a Stop of an `mcode` role with an empty inbox records).
- [x] `src/aimost/mcode_usage.py`: find the session's `messages.jsonl` by `session_id`, read from the saved offset under a lock, append `{at, role, model, session, turn, message, fresh, cached, cache_write, out}` lines to `<state>/mcode-usage.jsonl`, nothing printed, nothing raised.
- [x] `src/aimost/adapters/mcode.py`: a `record_usage(hook_input)` function over the same `role_of`; `src/aimost/hooks.py`: the Stop path of the inbox hook calls it for an `mcode` session before the empty-inbox return.

Verify: `python3 -m unittest tests.test_mcode_usage tests.test_hooks -v` — the check must catch: a message counted twice after a rewrite, a turn with an empty inbox left unrecorded, a raise on a missing session file.

## 2. The commands (red first)

- [x] Write the failing tests first: `tests/test_mcode_usage.py` (report sums by role and model, skips a broken line, filters by `--days`, an empty report without a file; quota prints the percents and the resets, `--json`, a failed request never prints the key, a missing key names the file and the variable).
- [x] `src/aimost/cli_mcode_usage.py`: `report [--role R] [--days N] [--json]` and `quota [--json]`, with `AIMOST_MINIMAX_KEY_FILE`, `AIMOST_MINIMAX_QUOTA_URL` and the prototype's text line.

Verify: `python3 -m unittest tests.test_mcode_usage -v` — the check must catch: the key on stdout or stderr, a broken line failing the report, a non-zero exit on a missing usage file.

## 3. Documents

- [x] `docs/mcode.md`: a section "Usage and the plan's remainder" — the usage file and its line, `aimost mcode-usage report` and `quota`, the key file setting; linked from `docs/adapters.md` if the adapter table names methods.

Verify: `python3 -m unittest tests.test_mcode_usage tests.test_glossary tests.test_openspec_shape tests.test_prose_lines -v` — the check must catch: a glossary term used without its link, a requirement without its tests.

## 4. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — all green.
