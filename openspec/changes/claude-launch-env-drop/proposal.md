# An adapter names the variables its launches never get: `claude-launch-env-drop`

## Why

A proxy in the dispatcher's unit is kept there for one harness (`codex`, whose provider refuses direct access), and every launch of every *[adapter](../../../docs/glossary.md#adapter)* inherits it.
Where Claude Code reaches its provider directly, that proxy slows or breaks the connection and ties every *[wake](../../../docs/glossary.md#wake)* to a tunnel.
`PROVIDER_ENV` cannot carry this: it is the union of the lists of every *adapter* in use, so naming a proxy there would take it away from `codex` too.

## What changes

- An *adapter* MAY declare `DROP_ENV`: names or prefixes of variables the dispatcher never passes to a launch of that *adapter*'s roles, matched in either case, in both launch-environment rules (`all`, `listed`) and even when `AIMOST_LAUNCH_ENV_KEEP` names them.
  The roles of other *adapters* keep those variables, and the dispatcher itself holds no variable's name.
- The bundled `claude` *adapter* declares `DROP_ENV = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")`; the courier's `claude -p` launch and the model messenger drop the same names.
- `docs/adapters.md` documents the new optional constant and the rule.

## Impact

- Affected specs: `delivery` (two requirements modified).
- Affected code: `src/aimost/dispatch.py` (`_adapter_drop_env`, `launch_env`), `src/aimost/adapters/claude.py` (`DROP_ENV`, `_model_nudge`), `src/aimost/wakecourier.py` (`launch_env`).
- Affected tests: `tests/test_dispatch.py` (`LaunchEnv`, `Courier`), `tests/test_wakecourier.py` (`Start`), `tests/fakes.py` (proxy variables isolated).
- Deployment: none beyond the release — a machine whose dispatcher carries a proxy for one harness stops passing it to `claude` roles; an operator's local `dispatch.py` patch is no longer needed.
