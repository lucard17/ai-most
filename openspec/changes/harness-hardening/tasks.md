# Tasks — harness-hardening

## 1. Packaging (red first)

- [x] Write failing tests first: `tests/test_packaging.py` (`Wheel`: the wheel carries executable `aimost/bin/aimost-hook` and the three skills; an unpacked wheel answers `code_root()` as the installed package directory, `aimost setup --codex` and `--mcode` succeed and the mcode shim reaches the hook entry; `CheckoutRoot`: a checkout still resolves to the repository root).
- [x] `setup.py`: a `build_py` command copies `bin/aimost-hook`, `mcode-skills` and `skills` into the `aimost` package tree of the wheel.
- [x] `src/aimost/codex_setup.py`: `code_root()` returns the checkout root when it has an executable `bin/aimost-hook`, else the installed package directory that carries it (`mcode_setup.code_root()` follows).

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_packaging -v` — the check catches a wheel without `bin/aimost-hook` or skills, a non-executable hook entry, and an installed layout where `code_root()` resolves to a parent without the entry.

## 2. mcode setup polish (red first)

- [x] Write failing tests first: `tests/test_mcode_setup.py` (`HooksFile`: empty/whitespace file, stale block in place with the owner group after and a surplus bridge group dropped, unique backup suffix `-2`, current run does not rewrite shim or code-root; `Check`: missing/non-executable shim, non-executable hook in `code-root`, login-shell `aimost` and `--relaunch on` warnings, the relaunch command preserving the entry when run, default `AIMOST_DEFAULT_RELAUNCH` resolution and a binary `code-root`).
- [x] `src/aimost/mcode_setup.py`: `read()` treats an empty file as `{}`; `merged()` mirrors the Codex positional rewrite; `_backup()` adds a suffix on collision; `write_shim()` and `_write_root()` write only on change and tolerate a non-UTF-8 `code-root`; `_shim_problem()` and `check()` validate the shim and absolute `code-root`, fail on `aimost` missing from the login shell and warn about entries without `--relaunch on` with the complete preserving `aimost wake add` command and the dispatcher's default relaunch.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_mcode_setup -v` — the check catches an empty hooks file refused, a stale block moving past the owner group, a colliding backup overwritten, a current run rewriting the shim, and a dead or non-executable shim passing `--check`.

## 3. mcode guard facts tests

- [x] `tests/test_adapters.py` (`McodeFacts`): direct tests of the bundled mcode adapter — import, exact `WRITE_TOOLS`/`READ_TOOLS`, `role_of` by env then directory, `turn_origin` from marks with the same rules as Codex, `refuse` stderr and exit code 2; `GuardFacts.test_a_bundled_import_stays_under_the_ceiling` already loops over every bundled adapter including `mcode`.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k McodeFacts -k GuardFacts -v` — the check catches a changed tool map, a role not found by the session directory, a label of another turn answered, or a refusal not exit code 2.

## 4. Codex audit nits (red first)

- [x] Write failing tests first: `tests/test_setup.py` (`CodexCheck.test_a_failing_features_query_is_not_read_as_hooks_off`), `tests/test_codex_setup.py` (`HooksFile.test_a_bare_hooks_table_is_refused_even_without_tomllib`), `tests/test_adapters.py` (`CodexAdapter.test_the_nudge_line_matches_the_dispatchers_wording`).
- [x] `src/aimost/codex_setup.py`: `_hooks_feature` checks `returncode`; `inline_hooks` detects a bare `[hooks]` table through `_inline_text` on every Python.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_setup -k test_codex_setup -k CodexAdapter -v` — the check catches a failing `codex features list` read as `hooks` off, a bare `[hooks]` missed without TOML, and a changed nudge wording that `NEW_IN_RE` no longer matches.

## 5. Documents

- [x] none: `docs/adapters.md`, `docs/codex.md`, `docs/mcode.md`, `README.md` and the canon `delivery` spec sync are owned by a separate owner-approved stage; this change records the changed facts in its proposal and spec delta.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_openspec_shape -k test_glossary -k test_prose_lines -v`

## 6. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
