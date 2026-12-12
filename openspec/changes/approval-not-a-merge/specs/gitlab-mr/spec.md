## MODIFIED Requirements

### Requirement: MR activity becomes inbox events
For a linked MR, approval and its removal, notes by people (not the session's own account), a failed pipeline on HEAD (once per sha), merged and closed SHALL arrive as events in the session's inbox.
A green pipeline and anything that happened before linking MUST NOT arrive.
Merged or closed SHALL unlink the MR.

The approval event SHALL carry, below its first line, the line `an approval is not an order to merge: ask the owner what next (merge, wait for the owner's review, other) in the merge request's thread, with buttons; do not merge before the answer, unless merging is within your own standing permissions`.
An approval is a colleague's word, and merging is the *[owner](../../../../../docs/glossary.md#owner)*'s call; the event is where a session would first read it otherwise.
No other event carries the line.

#### Scenario: the MR is merged
- **WHEN** an MR opened by the session is merged
- **THEN** the session's inbox gets 🏁, the MR is unlinked
Test: `tests/test_gitlab.py`

#### Scenario: a colleague approves
- **WHEN** ann approves backend!12, linked to the session
- **THEN** the session's inbox gets `✅ @ann approved backend!12 (a link) «…»` and, below it, the line that an approval is not an order to merge; ann's later removal of the approval arrives without that line
Test: `tests/test_gitlab.py` (Watch.test_an_approval_says_it_is_not_a_merge_order) — NEW
