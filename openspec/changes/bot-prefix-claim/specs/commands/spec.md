## ADDED Requirements

### Requirement: A person claims a short bot prefix for their bot names
`/bot prefix <short>` SHALL be an `edge` command callable by a `person` and registered by `aimost commands register`.
Its only argument is a short token checked to be a legal first segment of a bot name; nothing else is settable. A
valid call SHALL form the usual admin request (same card, origins, confirmers and window as a `bot-create`), naming
the caller as the claimant from the command callback, and answer the caller ephemerally that the request is recorded;
`/bot prefix` with no arguments SHALL answer the help line and `/bot prefix status` SHALL list the caller's claims
with states (recorded, confirmed, claimed, refused) from the [edge](../../../../../docs/glossary.md#edge)'s [journal](../../../../../docs/glossary.md#journal). A claim SHALL be refused ephemerally
when the token is already held by another person, and the refusal SHALL name the reason.

#### Scenario: the claim travels like an order
- **WHEN** a [person](../../../../../docs/glossary.md#person) calls `/bot prefix ep` and a [confirmer](../../../../../docs/glossary.md#confirmer) presses inside the window
- **THEN** the ephemeral answers record and then confirm the claim, the card named the claimant and the token from
  the callback, and the journal holds the claim
Test: `tests/test_commands.py` (BotPrefix)

#### Scenario: one prefix, one person
- **WHEN** `ep` is held — its last confirmed claimant owns a live bot named `ep-…` — and another person calls
  `/bot prefix ep`
- **THEN** an ephemeral refusal naming the reason; no request post is created
Test: `tests/test_commands.py` (BotPrefix)

#### Scenario: a freed prefix is free again
- **WHEN** the holder's last live bot carrying `ep-` is removed and a third person claims `ep`
- **THEN** the claim proceeds like any first claim
Test: `tests/test_commands.py` (BotPrefix)

### Requirement: A claimed bot prefix replaces the login in future bot names
When the caller of `/bot add` holds a confirmed bot prefix claim, the bot SHALL be named `<prefix>-<role>` — the prefix
being the caller's latest confirmed claim — and the recording answer SHALL echo the full name the bot will get; with
no claim the name stays `<caller login>-<role>`. A claim or a later re-claim MUST NOT change the name of any live
bot, and no command of this change or any future one renames bots.

#### Scenario: the handle is what was promised
- **WHEN** a person whose `ep` claim is confirmed calls `/bot add review "code review help"`
- **THEN** the card and the creation create `@ep-review`, and the ephemeral recording answer already named that
  full name
Test: `tests/test_commands.py` (BotPrefix, name resolution)

#### Scenario: rebranding moves forward, never sideways
- **WHEN** the holder of `ep` claims `pn` and orders `pn-review` while `ep-review` is still alive
- **THEN** only `pn-review` gets the new name, `@ep-review` is untouched, and `ep` stays held
  while that bot lives
Test: `tests/test_commands.py` (BotPrefix, name resolution and holding)

## MODIFIED Requirements

### Requirement: A person orders their own bot with `/bot add`
`/bot add` SHALL be an `edge` command callable by a `person` and registered by `aimost commands register`. Its
arguments are a role name (validated by the bot-name rule) and a purpose text — nothing else; the created bot SHALL
join no channel, and the creation notice SHALL carry the one-line how-to of adding it to a channel. The bot SHALL be
named `<prefix>-<role>` when the caller holds a confirmed bot prefix claim (see the naming requirement above) and
`<caller login>-<role>` otherwise, with the caller as its [owner](../../../../../docs/glossary.md#owner) — neither the
name prefix nor the owner is settable
by an argument. A valid call SHALL form the usual admin request (same card, origins, confirmers and window as any
`bot-create`) and answer the caller ephemerally that the request is recorded, naming it; a malformed call or a name
without the caller's own prefix or claimed prefix SHALL be refused ephemerally with the reason. `/bot add` with no
arguments SHALL answer the help line; `/bot add status` SHALL list the caller's recorded requests and their states
from the edge's journal.

#### Scenario: a chat account is all the person has
- **WHEN** a person with no bridge installed, no connection file and no bot calls `/bot add agent "code review help"`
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
