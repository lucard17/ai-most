# A closed Claude Code session is resumed with `/ai-most:inbox`: `namespaced-wake-word`

## Why

On 13.12 a closed session on a Windows laptop with the plugin alone was resumed by the *[dispatcher](../../../../docs/glossary.md#dispatcher-pass)* and answered "Unknown command: /inbox".
Claude Code 2.1.308 does not resolve the plugin's command by its short name when `/inbox` is the first prompt of a background resume (`claude --bg --resume <id> /inbox`).
The full name `/ai-most:inbox` is resolved in the same launch: the session read its inbox.
The canon promises the opposite — "a bare install answers its first wake" — so every user without a command `/inbox` of their own is hit, not only Windows.

## What changes

- The bundled `claude` *[adapter](../../../../docs/glossary.md#adapter)* ends the resume line with `/ai-most:inbox` instead of `/inbox`.
- A turn started by `/ai-most:inbox` counts as a *[wake](../../../../docs/glossary.md#wake)*, as one started by `/inbox` does, so the guards and the *[reminders](../../../../docs/glossary.md#reminder)* read it the same way.
- The message to a live session stays "N new in inbox — /inbox": it reaches the session as a message, not as a command.

## Impact

- Affected specs: `delivery` (the requirement "A harness *adapter* owns the way its sessions launch" modified), `commands` (the requirement "The plugin ships `/inbox`" modified).
- Affected code: `src/aimost/adapters/claude.py` (`wake`), `src/aimost/turn_origin.py` (`classify`), `src/aimost/firstrun.py` (the hint names the wake words), `commands/inbox.md` (the command names both wake words).
- Affected tests: `tests/test_adapters.py`, `tests/test_turn_origin.py`, `tests/test_dispatch.py`.
- Affected documents: `docs/adapters.md`.
- Deployment: a release of the plugin; nothing to set.
