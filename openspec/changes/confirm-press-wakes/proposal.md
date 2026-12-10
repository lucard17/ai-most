# A press on a confirmation reaches the session: `confirm-press-wakes`

## Why

A press on a question *[card](../../../docs/glossary.md#card)* becomes an `answer` event in the asking session's inbox, and the event wakes the session.
A press on a confirmation *card* is seen only by the `aimost confirm` that still waits for it: that command reads the *[edge](../../../docs/glossary.md#edge)*'s record, writes the session's local mark of the confirmation, and the guard spends that mark when the command runs with `AIMOST_CONFIRM=<id>`.
When the wait runs out, `aimost confirm` closes the *card* as expired, so a later press counts for nothing and no mark is ever written.
So a session that waited a short time, or ended its turn, never learns of the press, and could not use it if it did.
On 10.12 the *[owner](../../../docs/glossary.md#owner)* pressed ✅ on a merge confirmation, the session had stopped waiting, and nothing happened until the *owner* asked in the terminal why.

## What changes

- The end of the wait no longer closes the *card*: it stays open for the life of a confirmation (15 minutes from its post), and `aimost confirm` says that a later press comes as an event.
- An allowed press on a confirmation *card* (✅ or ❌, by the *owner*, a *[co-owner](../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../docs/glossary.md#confirmer)* of the role) puts one event into the requesting session's inbox, once per record.
- On ✅ the *[bridge](../../../docs/glossary.md#bridge)* writes the session's local mark of the confirmation, the same one `aimost confirm` writes when it sees the press, from the *edge*'s record; a press later than the life of a confirmation writes no mark, and the event says to ask again.
- The event is an `answer`, so it wakes an idle session and reaches a working one after its next tool call.
- Its text names the confirmation, what it is for and who pressed, and says what to do next.
  After ✅ — repeat the command with `AIMOST_CONFIRM=<id>`; after ❌ — do not run it.
- The event is a notice and never proof: the command still passes only through the mark written from the *edge*'s record, as now.
- A press that does not count (by someone not allowed, on a *card* someone edited) puts nothing.

## Impact

- Affected specs: `authority` (one requirement added).
- Affected code: `src/aimost/link.py` (records of kind `confirm` are passed on, today only `question` ones are), `src/aimost/waiting.py` (a new reader of presses on a confirmation *card*, remembering told records by id as `on_questions` does), `src/aimost/confirm.py` (the mark written by the *bridge*, the end of the wait without closing the *card*, the text of the event).
- Affected tests: `tests/test_link.py` or `tests/test_waiting.py` (a press becomes one event), `tests/test_confirm.py` (the event does not confirm).
- Deployment: a release of the plugin and a restart of the *bridge*; the *edge* is unchanged.
