# Token usage of `mcode` turns and the plan's remainder: `mcode-usage`

## Why

A role on MiniMax Code (`mcode`) leaves no record of what it spent: the counts exist only inside `mcode`'s own session files, which the *[bridge](../../../docs/glossary.md#bridge)* never reads.
The remainder of the MiniMax M Plan is a percentage the provider's endpoint returns on request, and nothing asks it.
Without either, the *[owner](../../../docs/glossary.md#owner)* cannot see what a role on `mcode` costs, nor how much of the plan is left before a long task.

A prototype on 16 December 2026 showed the facts the work rests on: an `mcode` session writes every assistant message with its usage into its `messages.jsonl`, and the plan's remainder answers a plain GET with the subscription key.

## What changes

- The Stop hook of an `mcode` session whose directory names a role reads the session's `messages.jsonl` from the offset of the previous read and appends one line per assistant message to the usage file `<state>/mcode-usage.jsonl`.
  The record is taken on every Stop, whether or not the inbox is empty; a message already in the file is not written twice.
- `aimost mcode-usage report [--role R] [--days N] [--json]` sums the usage file per role and model: turns, fresh, cached and output tokens.
- `aimost mcode-usage quota [--json]` reads the subscription key from its file (`AIMOST_MINIMAX_KEY_FILE`, default `~/.config/minimax/key.env`, the variable `MINIMAX_SUB_KEY`) and asks the provider's endpoint for the remaining percent of the 5-hour window and of the week.
  The key never appears in the output.

## Impact

- Affected specs: `delivery` (two requirements added).
- Affected code: new `src/aimost/mcode_usage.py` and `src/aimost/cli_mcode_usage.py`; `src/aimost/hooks.py` calls the recorder at the Stop of an `mcode` session before the inbox decides anything.
- Affected tests: new `tests/test_mcode_usage.py`; `tests/test_hooks.py` (a Stop of an `mcode` role with an empty inbox still records).
- Deployment: nothing to configure beyond the key file the subscription already has; a role on `mcode` starts recording after the usual `aimost setup --mcode`.
- Out of scope: the permission requests of the agent-client protocol shown as chat buttons, auto-compaction for `mcode`, and the display of these numbers in the panel of `ai-most-agents`.
