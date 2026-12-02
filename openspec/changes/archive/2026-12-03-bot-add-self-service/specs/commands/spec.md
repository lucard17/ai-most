## ADDED Requirements

### Requirement: A person orders their own bot with `/bot add`
`/bot add` SHALL be an `edge` command callable by a `person` and registered by `aimost commands register`. Its
arguments are a role name (validated by the bot-name rule) and a purpose text — nothing else; the created bot SHALL
join no channel, and the creation notice SHALL carry the one-line how-to of adding it to a channel. The bot SHALL be
named `<caller login>-<role>` with the caller as its [owner](../../../../../docs/glossary.md#owner) — neither is
settable by an argument. A valid call SHALL
form the usual admin request (same card, origins, confirmers and window as any `bot-create`) and answer the caller
ephemerally that the request is recorded, naming it; a malformed call or a name without the caller's own prefix SHALL
be refused ephemerally with the reason. `/bot add` with no arguments SHALL answer the help line; `/bot add status`
SHALL list the caller's recorded requests and their states from the edge's journal.

#### Scenario: a chat account is all the person has
- **WHEN** a [person](../../../../../docs/glossary.md#person) with no [bridge](../../../../../docs/glossary.md#bridge)
  installed, no connection file and no bot calls `/bot add agent "code review help"`
- **THEN** an ephemeral answer names the recorded request, and the admin-log card names that person as the asker —
  the name came from the command callback, not from any client file; when the bot is later created it joins no channel
  until the owner adds it
Test: `tests/test_commands.py` (BotAdd); `tests/integration/` (a real slash callback from the `colleague` account)

#### Scenario: a bot for a neighbor cannot be ordered
- **WHEN** the call carries another person's prefix in the name or any attempt to set the owner
- **THEN** an ephemeral refusal; no request post is created
Test: `tests/test_commands.py` (BotAdd)

#### Scenario: where is my request
- **WHEN** the caller later types `/bot add status`
- **THEN** their requests with states (recorded, confirmed, created, refused) from the journal — no session involved
Test: `tests/test_commands.py` (BotAdd)

### Requirement: The bot-request path answers from code, not from a session
Every answer to the person on the `/bot add` path — help, recording, refusal, the creation notice and its key hint,
`status` — SHALL be posted by the [edge](../../../../../docs/glossary.md#edge)'s own code. A session turn MUST NOT be required for a person to learn the
state or the result of their request.

#### Scenario: every bridge is down
- **WHEN** no bridge or session of any machine is running, the edge is up, and a person walks the path from `/bot add`
  to a confirmed creation
- **THEN** recording, confirmation, creation, the owner DM and `/bot-token` still complete end to end
Test: `tests/test_admin.py` (the chain with no bridge process); `tests/integration/` (disposable server, bridge never started)
