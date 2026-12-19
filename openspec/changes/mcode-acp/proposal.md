# Permission requests of a woken `mcode` turn as chat cards: `mcode-acp`

## Why

A closed role on MiniMax Code (`mcode`) is woken with `mcode exec`, which asks nobody: a command its policy doubts either stops the unattended turn at its own approval prompt or runs in a mode that asks nothing at all.
The harness's agent-client protocol (`mcode acp`) carries those requests to the client as `session/request_permission`; the prototype of 16 December 2026 showed the request, its options and a *[card](../../../docs/glossary.md#card)* answered with a button.
With the decision that a woken turn runs in Ask and its requests become chat *cards*, the *[owner](../../../docs/glossary.md#owner)* sees what a closed role wants to do and allows or refuses it from the chat.

## What changes

- A closed `mcode` role is woken by a detached worker, `aimost mcode-acp run <role> --unread <n>`: it starts `mcode acp` in the role's directory, resumes the session from the *[adapter](../../../docs/glossary.md#adapter)*'s map with `session/load`, sets `permissionMode` to `default` (Ask, `AIMOST_MCODE_ACP_PERMISSION`) and the entry's model on that process only, and sends the wake text as `session/prompt`.
  A live terminal window keeps the permission mode of the user's `mcode` configuration.
- A `session/request_permission` of that turn is asked as a question *card* of the role's *[bot](../../../docs/glossary.md#bot)*: the request's options as buttons, the *owner* and the role's *[confirmers](../../../docs/glossary.md#confirmer)* as addressees, in the thread of the waking event; a press answers `mcode` with the option's `optionId`, a decline or no press within `AIMOST_MCODE_ACP_PERM_TIMEOUT_S` (900 s) is `cancelled`.
- The *adapter* declares `WAKE_DETACHED`: the dispatcher starts the worker detached and judges the wake by the *[inbox cursor](../../../docs/glossary.md#inbox-cursor)*; `live` answers `busy` while the worker holds the role's lock.

## Impact

- Affected specs: `delivery` (two requirements added).
- Affected code: new `src/aimost/mcode_acp.py` and `src/aimost/cli_mcode_acp.py`; `src/aimost/adapters/mcode.py` (`wake`, `live`, `WAKE_DETACHED`); `src/aimost/adapters/__init__.py` and `src/aimost/dispatch.py` (a detached launch of a *[liveness](../../../docs/glossary.md#liveness)* *adapter*); `src/aimost/inbox.py` (`ack_one`).
- Affected tests: new `tests/test_mcode_acp.py`; `tests/test_adapters.py` (the `mcode` wake command, a busy worker), `tests/test_dispatch.py` (a `WAKE_DETACHED` launch), `tests/test_inbox.py` (`ack_one`).
- Deployment: nothing to configure; a role already woken on `mcode` uses the worker after the usual `aimost setup --mcode` and an `mcode` on `PATH`.
- Out of scope: auto-compaction for `mcode`, the start of an `mcode` session by the panel of `ai-most-agents`, and a free-text answer passed to `mcode` as a permission option.
