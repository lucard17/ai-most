## MODIFIED Requirements

### Requirement: A command registry
Commands SHALL be declared in a registry: name, subcommand, arguments, help line, kind, and who may call
(`owner` / `peer` / `person`, by default `owner`). At the edge the caller is the `owner` of a bot it is the `owner_id` of,
a `peer` when it is a bot, otherwise a `person`; the bridge checks again with co-owners. Built-in commands and plugin
commands (see extensions) SHALL use the same registry. `aimost commands register` SHALL print (or, with an admin token,
create) the Mattermost slash commands with keyed URLs; printed bodies SHALL carry the resolved team id when a
Mattermost token is available, and SHALL say on stderr when the team id is only the team name. `/<command> help` SHALL
list only the subcommands the caller may use.

#### Scenario: help for a person who is not an owner
- **WHEN** a person without owner rights calls `/agent help`
- **THEN** only subcommands open to `person` are listed
Test: `tests/test_commands.py` (Registry, RegisterCli), `tests/test_edge_it.py`
(RealEdge.test_slash_commands_through_mattermost)
