## ADDED Requirements

### Requirement: A command post is accepted only from the edge account
The bridge SHALL run a command post only when its author is the edge account named in the connection; a command post authored by any bot or any other account MUST be refused even when its signature is valid and the addressee is right.
A refused post SHALL be marked done and recorded in the [decision log](../../../../../docs/glossary.md#decision-log) with a reason, and no reply goes into its thread.

#### Scenario: a session writes a command post as the owner
- **WHEN** a session posts into a direct message with its own bot a command post whose `caller` is the owner, signed with the edge secret it read
- **THEN** nothing runs, the post is marked done, and the decision log has a `not-routed` record `command-not-from-edge`
Test: NEW (`tests/test_link.py`, red first)

#### Scenario: the edge's own command post
- **WHEN** the edge account writes a command post for a bot of the owner
- **THEN** it is verified and run as before
Test: NEW (`tests/test_link.py`)
