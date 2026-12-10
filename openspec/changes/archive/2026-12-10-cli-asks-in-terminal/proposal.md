# A session asks the owner in the terminal when the terminal is the place: `cli-asks-in-terminal`

## Why

The ask guard covers one direction only.
A session whose questions belong in chat cannot ask in the terminal: its question dialog is refused with a hint to `aimost post --ask`.
The other way is open: a session in `cli` mode can still post a question *[card](../../../docs/glossary.md#card)* to the *[owner](../../../docs/glossary.md#owner)* in chat.
On 10.12 a session in `cli` did so, and the *owner* found a *card* in chat for a session they were typing into, and asked why.
The *owner*'s wish: the rule holds always, by a hook, not by a session's memory.

## What changes

- A new check on the shell tool, beside the ask guard: `aimost post … --ask` addressed to the *owner* is refused where the ask guard would let the terminal dialog through.
  That is a session whose label is `cli`, and a session in `auto` with a *[bot](../../../docs/glossary.md#bot)* when the *owner* typed into it after their latest chat word.
- The refusal says that the session asks in the terminal (the question dialog) and ends the turn, and how to make questions go to chat (`/session-config mode chat`).
- A question addressed only to other people (`--to` without the *owner*), `aimost confirm`, and a post without `--ask` pass as before.

## Impact

- Affected specs: `authority` (one requirement added).
- Affected code: `src/aimost/hooks.py` (the ask guard learns the shell tool), `hooks/hooks.json` (its registration on `Bash`), the Codex *[adapter](../../../docs/glossary.md#adapter)*'s hook list if it registers the ask guard.
- Affected tests: `tests/test_hooks.py` (AskGuard, AskGuardAuto), `tests/test_plugin.py` (registration).
- Deployment: a release of the plugin; nothing to set.
