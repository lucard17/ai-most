# A scheduled turn needs a button, and a confirmation lives its own life: `scheduled-turn-confirm`

## Why

A turn that Claude Code starts from a scheduled prompt (`CronCreate`, `/loop`) is written into the transcript as a `user` record with `turnOrigin: scheduled` and no `origin`.
The reader of who started a turn counted only records with `origin.kind` `human` or `peer`, so it skipped that record and took the *[owner](../../../docs/glossary.md#owner)*'s earlier typing as the turn's start.
A turn started by a schedule thus carried the *owner*'s word, and a dangerous command in it ran with no confirmation *[card](../../../docs/glossary.md#card)* — a hole in the confirmation guard.

The life of a confirmation was fixed at 15 minutes in code and in every message.
The maintainer decided on 14.12 to make it a setting, and to let one confirmation ask for a life of its own: an action the *owner* approves for later, within the hour, should not need a second press.

## What changes

- A scheduled prompt starts a turn of its own kind, `scheduled`; the *owner*'s typing of an earlier turn no longer becomes its start.
- In a scheduled turn a command matching `confirm-patterns` needs a fresh confirmation, and one matching `confirm-deny` never runs, as in a turn started by the *owner*'s chat message.
  A scheduled turn is not read-only: only a peer's post handed into it makes the rest of it so.
- Any other prompt nobody typed — a cross-session delivery notice (`turnOrigin: system`), `claude -p` (`sdk`), a kind of a later release — starts a turn of kind `system`, held the same way; only the listed continuations (a task notification, "limit reset, continue") go on with the turn they belong to.
- The *owner* typing into a scheduled turn does not lift the need of a button: strict on purpose.
- The `turn_origin` answer of an *[adapter](../../../docs/glossary.md#adapter)* gains `scheduled` and `system`; the bundled `claude` *adapter* answers it from the transcript.
  The confirmation guard asks only for a command that matches a pattern, so the transcript's tail is read only then.
- A peer's post that arrives during a scheduled turn comes at the end of that turn, as in a *[wake](../../../docs/glossary.md#wake)*, instead of waiting for a turn of its own.
- The life of a confirmation is the setting `AIMOST_CONFIRM_TTL_S` (900 seconds by default), or `aimost confirm --ttl <seconds>`, or `ttl` in the description.
  The *card* names that life, the session's record and mark keep it, and every check of age uses it; every message names the actual life.
  The default wait of `aimost confirm` is the life, at most 15 minutes; a record of an older release lives the 15 minutes its *card* showed.
- The *[bridge](../../../docs/glossary.md#bridge)* sends the life to the *[edge](../../../docs/glossary.md#edge)* beside the description (`life_s`); the confirmation lives what the drawn *card* names.
- `AIMOST_MERGE_TTL_S` stays capped by the life setting.

## Impact

- Affected specs: `authority` (seven requirements modified, "A confirmation lives its own life" added), `delivery` ("Urgent mid-turn, the rest at the end of the turn" modified), `edge` ("The *edge* publishes a *card* on its *[bot](../../../docs/glossary.md#bot)*'s request" modified).
- Affected code: `src/aimost/turn_origin.py`, `src/aimost/adapters/claude.py`, `src/aimost/hooks.py`, `src/aimost/confirm.py`, `src/aimost/confirm_spec.py`, `src/aimost/cli_confirm.py`, `src/aimost/edgecards.py`, `src/aimost/activity.py`.
- Affected tests: `tests/test_turn_origin.py`, `tests/test_adapters.py`, `tests/test_hooks.py`, `tests/test_confirm.py`, `tests/test_confirm_spec.py`, `tests/test_edge.py`, `tests/test_link.py`, and the helpers `tests/fakes.py`, `tests/attested.py`.
- Affected documents: `docs/authority.md`, `docs/commands.md`, `docs/admin-relay.md`.
- Deployment: the guard fix is the *bridge*'s alone.
  An *edge* older than this change ignores `life_s` and draws 15 minutes; a confirmation through it lives 15 minutes, whatever was asked, and `aimost confirm` says so.
  `EDGE_CARD_KEEP_MIN` on the *edge* (15 by default) should be at least the longest life the *bridges* ask for, or `/post delete` may take a pressed *card* while its confirmation still lives.
- Out of scope: the life of the *edge*'s admin request *cards* and of command posts (`COMMAND_TTL_S`).
