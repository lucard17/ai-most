# An approval event says it is not a merge order: `approval-not-a-merge`

## In plain words

When a colleague approves a merge request a session opened, the session's inbox gets `✅ @ann approved backend!12 (a link) «title»`, and nothing more.
A session that reads it may take the approval for leave to merge, though merging is the *[owner](../../../docs/glossary.md#owner)*'s call unless a standing rule of the session says otherwise.
After this change the event carries a second line that says so and names the next step: ask the *owner* (and the approver) what next, in the merge request's thread, and do not merge before the answer.
Example: ann approves backend!12 → the inbox gets `✅ @ann approved backend!12 (a link) «title»` and below it `an approval is not an order to merge: ask the owner what next …`.

## Why

A session that merged on a colleague's approval alone would act on a peer's word as on the *owner*'s; the rule that a peer carries no authority is held elsewhere, but the event is where the wrong reading starts.

## What changes

- The approval event of a linked merge request gets one more line: `an approval is not an order to merge: ask the owner what next (merge, wait for the owner's review, other) in the merge request's thread, with buttons; do not merge before the answer, unless merging is within your own standing permissions`.
- The removal of an approval, notes, pipelines, merged and closed events stay as they are.

## Impact

- Affected specs: `gitlab-mr` (MODIFIED "MR activity becomes inbox events").
- Affected code: `src/aimost_gitlab/watch.py` (`poll`).
- Tests: `tests/test_gitlab.py`.
- Documents: none.
- Deployment: the *[bridge](../../../docs/glossary.md#bridge)* only; no *[edge](../../../docs/glossary.md#edge)* change.
