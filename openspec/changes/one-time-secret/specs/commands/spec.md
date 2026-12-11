## ADDED Requirements

### Requirement: `/secret` is an edge command of the secret handoff
The registry SHALL have the *[trigger](../../../../../docs/glossary.md#trigger)* `secret`, an `edge` *[command kind](../../../../../docs/glossary.md#command-kind)* with four subcommands:
- `put <login>`, open to every caller at the registry, so that its handler, not the registry, answers who may send;
- `take <id>`, open to `person` and `owner`;
- `status [<id>]` and `cancel <id>`, open to `peer` and `owner` — the sending *[bot](../../../../../docs/glossary.md#bot)* and that *bot*'s *[bot owner](../../../../../docs/glossary.md#bot-owner)*.

A person, or a *bot* that `EDGE_SECRET_SENDERS` does not list, who calls `put` SHALL get the handler's refusal naming `EDGE_SECRET_SENDERS`, as the `secrets` spec says, and nothing is opened.

Its handlers are the *[secret handoff](../../../../../docs/glossary.md#secret-handoff)* of the `secrets` spec; `aimost commands register` SHALL register `secret` with the method `POST`, so that no command line reaches a URL.
`/secret help` SHALL show the subcommands the caller may use, `put` only to a listed *bot*; with `EDGE_SECRET_SENDERS` empty it SHALL also say that nobody may send on this server.

Test: NEW — `tests/test_commands.py` (Registry.test_secret_subcommands)

#### Scenario: a person asks for help
- **WHEN** a person calls `/secret help`
- **THEN** only `take` is listed, with one line on what it does
Test: NEW — `tests/test_commands.py` (Registry.test_secret_subcommands)

#### Scenario: a person tries to send
- **WHEN** a person calls `/secret put bob`
- **THEN** a refusal naming `EDGE_SECRET_SENDERS`; nothing opened, a `refused` journal line
Test: NEW — `tests/test_commands.py` (Registry.test_secret_subcommands), `tests/test_secrets.py` (Put.test_a_person_is_refused)
