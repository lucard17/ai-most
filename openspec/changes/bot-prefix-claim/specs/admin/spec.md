## ADDED Requirements

### Requirement: A bot prefix claim is a command-formed request bound in the journal
A confirmed bot prefix claim SHALL be recorded in the edge journal with the claimant's user id, the token and the state
transitions (recorded, confirmed, claimed, refused), and it SHALL carry the caller's id from the command callback —
never a client-declared field. The card for a claim SHALL name the claimant and the token, travel the same window,
fingerprint and confirmer checks as any admin request, and every answer to the claimant on this path SHALL be posted
by the [edge](../../../../../docs/glossary.md#edge)'s code.

#### Scenario: every bridge is down
- **WHEN** no bridge or session of any machine is running, the edge is up, and a person walks `/bot prefix` from the
  call to a confirmed claim and then orders a bot under it
- **THEN** recording, confirmation, the claim answer and the order's recording answer all arrive — no session turn
  was needed
Test: `tests/test_admin.py` (the chain with no bridge process, BotPrefix); `tests/integration/` (disposable server,
bridge never started)
