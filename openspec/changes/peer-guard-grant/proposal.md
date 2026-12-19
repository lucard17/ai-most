# A plugin's grant lets its command through in a peer turn: `peer-guard-grant`

## Why

A turn a role gets from a *[peer mark](../../../docs/glossary.md#peer-mark)* is held read-only: only reading commands and writes into the *[scratch directories](../../../docs/glossary.md#scratch-directory)* pass.
An agreed run of a plugin — for example a deploy window whose Go an approver pressed on the run's *[card](../../../docs/glossary.md#card)* — hands the role's turn a step command to run, and the consent is already recorded in the run.
The confirmation guard already asks the plugins' grants (`confirm.GRANTS`) before it asks for a *[card](../../../docs/glossary.md#card)*; the peer guard never asked them, so a step command of an agreed run was refused in a peer turn and the run waited for the *[owner](../../../docs/glossary.md#owner)*'s typed word.

## What changes

- The peer guard SHALL ask `confirm.GRANTS` for a shell command the read-only list refuses, as the confirmation guard asks them: a grant function's reason, given for the role, the command and the hook input, lets the command through; no reason leaves the guard as before, and an exception in a grant function counts as no reason.
- A command matching `confirm-deny` MUST NOT pass in a peer turn — neither on a grant nor on a confirmation; the deny list is checked before the grants.
- A grant opens no file-writing tool call and no other command of the turn; a read-only command asks no grant.

## Impact

- Affected specs: `authority` ("A peer-started turn is read-only" modified).
- Affected code: `src/aimost/hooks.py` (`peer_guard`).
- Affected tests: `tests/test_hooks.py` (PeerGuard: three tests).
- Affected documents: `docs/authority.md` §3 and the peer guard's decision chart.
- Deployment: the *[bridge](../../../docs/glossary.md#bridge)* alone; no plugin ships here, and a role whose plugins register no grant sees no change.
- Out of scope: the grant function itself (a plugin of its own repository, which reads the run's record); grants for file-writing tool calls.
