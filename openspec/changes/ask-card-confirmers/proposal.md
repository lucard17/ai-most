# A role's owner, co-owners and confirmers answer its questions

## Why

A role's *[owner](../../../docs/glossary.md#owner)*, its *[co-owners](../../../docs/glossary.md#co-owner)* and its *[confirmers](../../../docs/glossary.md#confirmer)* may press that role's confirmation buttons, but not its question *[cards](../../../docs/glossary.md#card)*: the *[edge](../../../docs/glossary.md#edge)* takes a question press only from the addressees named in `--to`, and the *[bridge](../../../docs/glossary.md#bridge)* counts it the same way.
So a question asked in a channel must list every person who may answer it, or a confirmation-capable person is refused with "only they may answer it".
The asking *[bot](../../../docs/glossary.md#bot)* already writes its role's *owner*, *co-owners* and *confirmers* into its heartbeat for `/merge`; the same list describes who answers for that role.

## What changes

- A press on a question *card* is taken from its addressees and also from the asking role's *owner*, *co-owners* and *confirmers*, without listing them in `--to`.
  The *edge* reads their chat ids from the asking *bot*'s heartbeat (`confirmers`); a missing or stale heartbeat leaves only the addressees.
- The *bridge* counts an answer, a decline, a discussion, a question about the *card* and a sent batch from the same people.
- An answer from a *confirmer* keeps the sender role `person`: the list allows the press, it does not give *owner* weight to words.
- Confirmation *cards* and sink questions are unchanged: confirmations already take those presses, and a sink question stays with the *owner* only.

## Impact

- Affected specs: `questions` (one requirement added, three clarified), `edge` (one requirement modified), `authority` (one requirement modified).
- Affected code: `src/aimost/edgecards.py`, `src/aimost/waiting.py`.
- Affected tests: `tests/test_edge.py`, `tests/test_waiting.py`.
- Documents: `docs/authority.md`.
- Deployment: both the *edge* and the *bridge* take the change; an older *edge* still refuses *confirmers*, and an older *bridge* still ignores their presses.
