## ADDED Requirements

### Requirement: `/agent edge` tells a bot the edge's version and props prefix
The registry SHALL have `/agent edge`, an `edge` command open to `peer` only, so that a *[person](../../../../../../docs/glossary.md#person)*'s `/agent help` does not list it.
It SHALL answer `edge <version> prefix <props prefix>` — the values the running *[edge](../../../../../../docs/glossary.md#edge)* reports at `GET /version` — as an ephemeral answer, posting nothing.
It exists so that a *[bridge](../../../../../../docs/glossary.md#bridge)*, which reaches the *edge* only through the chat server, can read the *edge*'s props prefix with its own *[bot](../../../../../../docs/glossary.md#bot)*'s token.

#### Scenario: a bot asks
- **WHEN** a role's *bot* calls `/agent edge` in its direct message with the *[edge account](../../../../../../docs/glossary.md#edge-account)* through the chat server's command API
- **THEN** the answer is `edge <version> prefix <prefix>` of the running *edge*, and no post is written
Test: `tests/test_commands.py` (Registry.test_agent_edge_is_for_bots_only) — NEW

#### Scenario: a person calls it
- **WHEN** a person calls `/agent edge`
- **THEN** refused as not open to them
Test: `tests/test_commands.py` (Registry.test_agent_edge_is_for_bots_only) — NEW
