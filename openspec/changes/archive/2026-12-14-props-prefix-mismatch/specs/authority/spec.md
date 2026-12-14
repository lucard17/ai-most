## MODIFIED Requirements

### Requirement: A confirmation is asked through the edge's card
`aimost confirm` SHALL ask the *[edge](../../../../../../docs/glossary.md#edge)* for the confirmation *[card](../../../../../../docs/glossary.md#card)* (*edge* spec, "The *edge* publishes a *card* on its *[bot](../../../../../../docs/glossary.md#bot)*'s request").
It SHALL take the *card* as its own only when the *card*'s author is the *[edge account](../../../../../../docs/glossary.md#edge-account)*, its `request` is the request post the *bot* wrote and its `requester` is the role's *bot*.
It SHALL then delete its request post and wait for the *edge*'s record of a press on that *card*.
An expired confirmation SHALL be closed by a request of kind `close`.

When no *card* comes, the confirmation MUST be refused with exit code 3, and nothing MUST be left for the *[owner](../../../../../../docs/glossary.md#owner)* to press:
- **No answer** — the *edge* does not answer, or answers without a *card*: "the *edge* did not answer — nothing to press; retry later";
- **A refusal** — the *edge* answers `refused: <reason>`: "the *edge* refused: <reason>" with the whole reason, uncut, and without "retry later": a refusal does not change on a retry, and its reason is where the fix is named.

The same holds for every other caller of the *edge*'s *cards* — `aimost post --ask` and the requests that close or redraw a *card*.

#### Scenario: the owner confirms on the edge's card
- **WHEN** a role asks a confirmation, and the *owner* presses "✅ Confirm" on the *edge*'s *card*
- **THEN** the mark is saved with the record and the *card*, and `spend` lets the listed command through once
Test: NEW — `tests/test_confirm.py` (EdgeCard.test_a_press_on_the_edge_card_confirms), `tests/test_edge_it.py` (ConfirmThroughEdge.test_owner_confirms)

#### Scenario: the edge is down
- **WHEN** a role asks a confirmation, and the command `/agent card` fails
- **THEN** exit code 3, the request post is deleted, and no *card* is in the thread
Test: NEW — `tests/test_confirm.py` (EdgeCard.test_the_edge_down_refuses)

#### Scenario: the edge refuses
- **WHEN** a role asks a confirmation, and the *edge* answers `refused: props prefix mismatch — …`
- **THEN** exit code 3, the output is "the *edge* refused: props prefix mismatch — …" with no "retry later", and the request post is deleted
Test: `tests/test_cardreq.py` (CardRequest.test_a_refusal_is_the_edges_word) — NEW
