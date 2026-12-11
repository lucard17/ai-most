## ADDED Requirements

### Requirement: `/secret` is an edge command of the secret handoff
The registry SHALL have the *[trigger](../../../../../docs/glossary.md#trigger)* `secret`, an `edge` *[command kind](../../../../../docs/glossary.md#command-kind)* with four subcommands:
- `put <login>` and `cancel <id>`, open to `peer`;
- `take <id>`, open to `person` and `owner`;
- `status [<id>]`, open to `peer` and `owner`.

Its handlers are the *[secret handoff](../../../../../docs/glossary.md#secret-handoff)* of the `secrets` spec; `aimost commands register` SHALL register `secret` with the method `POST`, so that no command line reaches a URL.
`/secret help` SHALL show the subcommands the caller may use; with `EDGE_SECRET_SENDERS` empty it SHALL also say that nobody may send on this server.

Test: NEW — `tests/test_commands.py` (Registry.test_secret_subcommands)

#### Scenario: a person asks for help
- **WHEN** a person calls `/secret help`
- **THEN** only `take` is listed, with one line on what it does
Test: NEW — `tests/test_commands.py` (Registry.test_secret_subcommands)

#### Scenario: a person tries to send
- **WHEN** a person calls `/secret put bob`
- **THEN** refused as not open to them; nothing opened
Test: NEW — `tests/test_commands.py` (Registry.test_secret_subcommands)
