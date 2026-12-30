# A plugin that does not grant a command can say why: `grant-refusal-reason`

## Why

A plugin's grant lets a dangerous command through without a confirmation *[card](../../../docs/glossary.md#card)*, for example a step of an agreed run.
When the grant abstains, the confirmation guard refuses with its general text, and the plugin's own reason — say, that the command quotes its remote part in a way the step check does not read — is lost.
A session then cannot tell what to change in the command.

## What changes

- A grant may answer `confirm.NoGrant(<why>)`: false, so it lets nothing through, carrying one line of reason; the plugin registry names the plugin on it.
- A plugin may also register `reg.grant_refusal(fn)`: `fn(role, command, hook input)` answers a reason or None, asked only when no grant let the command through.
- The confirmation guard's refusal of a dangerous command, and the peer guard's refusal of a command the read-only list does not allow, ends with one line `plugin <name>: <why>` per reason, at most 300 characters each; without a reason the text is as before.
- Nothing else changes: a reason never lets a command through, and an error in a refusal function is skipped.

## Impact

- Affected specs: `authority` (one requirement added).
- Affected code: `src/aimost/confirm.py` (`NoGrant`, `GRANT_REFUSALS`, `refusal_lines`), `src/aimost/plugins.py` (`grant` names a `NoGrant`, `grant_refusal`), `src/aimost/hooks.py` (`confirm_guard`, `peer_guard`).
- Affected tests: `tests/test_hooks.py`.
- Documents: a line in `docs/authority.md`.
- Deployment: a new *[bridge](../../../docs/glossary.md#bridge)* release; plugins that use it fall back to None on an older *bridge*.
