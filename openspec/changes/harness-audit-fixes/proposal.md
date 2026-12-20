# Harness audit fixes: `harness-audit-fixes`

## Why

A read-only audit of the bundled `codex` and `mcode` harnesses found small gaps between the documented contract and the code.
The hook *[shim](../../../docs/glossary.md#shim)* of `codex` could be gone while `aimost setup --check` still called its hooks current, and `mcode`'s *[shim](../../../docs/glossary.md#shim)* `code-root` was not refreshed after a plugin update.
Some probes answered a failed query like a closed session or wrote state on a read, and a few *[adapter](../../../docs/glossary.md#adapter)* answers (`hint`, `nudge`, `PROVIDER_ENV`, *[liveness](../../../docs/glossary.md#liveness)*) lagged the contract.

A machine whose roles all run `codex` or `mcode` was also asked for the Claude Code plugin and its `crossSessionInbound` setting, and `--check` trusted guard facts of a third-party *adapter* that the hooks never read.

## What changes

- `codex_setup.check` reports a missing or non-executable *[shim](../../../docs/glossary.md#shim)* and a missing or dead `code-root` (a `bin/aimost-hook` without the executable bit included) as failures naming `aimost setup --codex`, and never calls the block current when the *[shim](../../../docs/glossary.md#shim)* cannot run.
- `mcode_setup.refresh_code_root` mirrors the `codex` one; `aimost setup --fix` and the `units` hook refresh both `code-root` files after a plugin update.
- `mcode.live` answers `None` only when the `tmux` query did not answer (timed out or failed); no `tmux` binary, no server or session, or no matching window is an answered no-window (`none` for `live`, `target` for `nudge`).
- `mcode_acp.running` probes the lock read-only: an absent lock or directory is not created by a read, including `aimost inbox known`.
- `mcode.hint` names `--relaunch on` in its `aimost wake add` command, and `mcode.nudge` honors `fallback` like `codex`: a fallback ask runs nothing and answers `fault` with a note; a failed tmux query is a `fault`.
- `codex` and `mcode` declare `PROVIDER_ENV` (`OPENAI_`, `LLM_API_KEY`; `MINIMAX_`), so those variables never reach a launch and their names are logged once at start without values.
- A detached wake of an *adapter* with *[liveness](../../../docs/glossary.md#liveness)* (`WAKE_DETACHED`) arms the settle check like a synchronous resume, while fire-and-forget *adapters* without `live` do not.
- `--check` reads guard facts only from bundled modules: a non-bundled *adapter* is reported unguarded even when its file defines the facts.
- The Claude Code plugin and `crossSessionInbound` checks apply only when at least one machine or *[wake-registry](../../../docs/glossary.md#wake-registry)* role resolves to the `claude` *[adapter](../../../docs/glossary.md#adapter)*.

## Impact

- Affected specs: `delivery` (five requirements modified).
- Affected code: `src/aimost/codex_setup.py`, `src/aimost/mcode_setup.py`, `src/aimost/mcode_acp.py`, `src/aimost/adapters/mcode.py`, `src/aimost/adapters/codex.py`, `src/aimost/dispatch.py`, `src/aimost/firstrun.py`, `src/aimost/hooks.py`, `bin/aimost-hook`.
- Affected tests: `tests/test_setup.py`, `tests/test_mcode_setup.py`, `tests/test_mcode_acp.py`, `tests/test_adapters.py`, `tests/test_dispatch.py`, `tests/test_inbox.py`, `tests/test_plugin.py`.
- Documents: none in this change — `docs/adapters.md`, `docs/codex.md`, `docs/mcode.md` and the canon sync are left to a separate stage.
- Packaging: none.
