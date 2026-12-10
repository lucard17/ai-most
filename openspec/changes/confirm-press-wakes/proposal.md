# A press on a confirmation reaches the session: `confirm-press-wakes`

## Why

A press on a question *[card](../../../docs/glossary.md#card)* becomes an `answer` event in the asking session's inbox, and the event wakes the session.
A press on a confirmation *card* becomes nothing a session can see: the *[bridge](../../../docs/glossary.md#bridge)* keeps the record until the session runs its command again with `AIMOST_CONFIRM=<id>`.
So only a session that sits in `aimost confirm` and waits learns of the press; one that waited a short time, or ended its turn, never does.
On 10.12 the *[owner](../../../docs/glossary.md#owner)* pressed ✅ on a merge confirmation, the session had stopped waiting, and nothing happened until the *owner* asked in the terminal why.

## What changes

- An allowed press on a confirmation *card* (✅ or ❌, by the *owner*, a *[co-owner](../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../docs/glossary.md#confirmer)* of the role) puts one event into the requesting session's inbox, once per record.
- The event is an `answer`, so it wakes an idle session and reaches a working one after its next tool call.
- Its text names the confirmation, what it is for and who pressed, and says what to do next.
  After ✅ — repeat the command with `AIMOST_CONFIRM=<id>`; after ❌ — do not run it.
- The event is a notice and never proof: the command still passes only through the *[edge](../../../docs/glossary.md#edge)*'s record, as now.
- A press that does not count (by someone not allowed, on a *card* someone edited) puts nothing.

## Impact

- Affected specs: `authority` (one requirement added).
- Affected code: `src/aimost/waiting.py` (the reader of presses on a confirmation *card*), `src/aimost/confirm.py` (the text of the event).
- Affected tests: `tests/test_link.py` or `tests/test_waiting.py` (a press becomes one event), `tests/test_confirm.py` (the event does not confirm).
- Deployment: a release of the plugin and a restart of the *bridge*; the *edge* is unchanged.
