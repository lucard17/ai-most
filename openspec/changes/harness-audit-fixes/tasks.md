# Tasks — harness-audit-fixes

## 1. Fixes (red first)

- [x] Write failing tests first:
  - `tests/test_setup.py` (`CodexCheck`: missing shim, non-executable shim, non-executable hook in `code-root`, missing or dead `code-root`; `GuardCheck`: per-fact lines on a bundled adapter, a third-party adapter with all facts still unguarded; `FirstRun`: `mcode`-only and `codex`-only machines need no Claude plugin or `crossSessionInbound`, a `claude` role still does), `tests/test_plugin.py` (`Wrapper`: the `units` gate runs for an `mcode/code-root`).
  - `tests/test_mcode_setup.py` (`Refresh`: `refresh_code_root` moves `code-root` and keeps hooks and shim, writes nothing where never set up, `firstrun.fix` and `hooks.units_hook` move it).
  - `tests/test_mcode_acp.py` (`Worker.test_a_missing_lock_is_a_read_only_probe`), `tests/test_inbox.py` (`InboxKnown.test_mcode_live_read_creates_no_lock_or_directory`).
  - `tests/test_adapters.py` (`Mcode`: no tmux binary/server/session or no matching window is an answered no-window (`none`/`target`), a failed or timed-out tmux query is `None`/`fault`, fallback ask returns `fault` without touching tmux, hint names `--relaunch on`).
  - `tests/test_dispatch.py` (`DetachedWake`: a detached resume that died is caught by settle; `LaunchEnv`: codex and mcode provider variables stripped in all and listed modes, named once at start without values).
- [x] `src/aimost/codex_setup.py`: `_has_entry` requires an executable `bin/aimost-hook`; `_shim_problem` and the `check` lines cover a missing or non-executable shim and a missing or dead `code-root` (including a non-executable hook).
- [x] `src/aimost/mcode_setup.py`: `code_root_file`, `code_root`, `_write_root`, `refresh_code_root`; `src/aimost/firstrun.py` (`fix`) and `src/aimost/hooks.py` (`units_hook`) refresh both `code-root` files.
- [x] `src/aimost/mcode_acp.py`: `lock_path` no longer creates the directory; `running` opens read-only and answers `False` without creating anything; `_hold` keeps the write path that creates the directory and lock.
- [x] `src/aimost/adapters/mcode.py`: `PROVIDER_ENV`; `_tmux`/`_pane_query` treat no binary, no server/session or no matching window as an answered no-window and keep `None`/`fault` for a timed-out or failed query; `hint` names `--relaunch on`; `nudge` honors `fallback` with a `fault` note.
- [x] `src/aimost/adapters/codex.py`: `PROVIDER_ENV`.
- [x] `src/aimost/dispatch.py`: the detached branch arms `.settle` when `plan.live`.
- [x] `src/aimost/firstrun.py`: `_guard_facts` reads bundled modules only and reports non-bundled adapters unguarded; `_claude_roles` makes the Claude plugin and `crossSessionInbound` checks conditional.
- [x] `bin/aimost-hook`: the `units` gate runs where an `mcode/code-root` exists too, so a plugin update refreshes it on an mcode-only machine.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_setup -k test_codex_setup -k test_mcode_setup -k test_mcode_acp -k test_adapters -k Mcode -k Codex -k test_dispatch -k test_hooks -k test_inbox -v` — the check must catch: a dead Codex shim reported current, an unrefreshed mcode `code-root`, a missing tmux server as `None` or a failed tmux query as `none`, a read creating the mcode lock directory, a `hint` without `--relaunch on`, a fallback nudge running tmux, codex/mcode provider variables reaching a launch, a detached resume unarmed for settle, a third-party adapter reported guarded, and a non-claude machine failing for the Claude plugin or `crossSessionInbound`.

## 2. Documents

- [x] none: `docs/adapters.md`, `docs/codex.md`, `docs/mcode.md`, `README.md` and the canon `delivery` spec sync are owned by a separate owner-approved stage; this change records the changed facts in its proposal and spec delta.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_openspec_shape -k test_glossary -k test_prose_lines -v`

## 3. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
