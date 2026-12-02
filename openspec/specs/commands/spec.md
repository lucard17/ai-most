# commands Specification

## Purpose
Mattermost slash commands (`/agent status`, `/unfollow @bot 2h`) give people a short way to talk to the bridge and to agent
roles. Mattermost calls a URL reachable from the chat server, so every command enters through the edge; the owner's machine
is reachable only through its own outbound connection. Hence a command runs in one of three places, chosen by its
**kind**:

| kind | runs | sees | examples |
| --- | --- | --- | --- |
| `edge` | in the edge, next to the server | chat API with the edge's bot, bots' status and heartbeat | `/unfollow`, `/bot-token`, `/agent status`, `/agent who` |
| `bridge` | in the owner's bridge | the owner's inboxes, registry, sessions | `/agent waiting`, `/agent mute`, `/agent follow` |
| `session` | in the role's session, as an inbox event | everything the session sees | `/agent ask deployer "…"` |

## Requirements

### Requirement: A command registry
Commands SHALL be declared in a registry: name, subcommand, arguments, help line, kind, and who may call
(`owner` / `peer` / `person`, by default `owner`). At the edge the caller is the `owner` of a bot it is the `owner_id` of,
a `peer` when it is a bot, otherwise a `person`; the bridge checks again with co-owners. Built-in commands and plugin
commands (see extensions) SHALL use the same registry. `aimost commands register` SHALL print (or, with an admin token, create) the Mattermost slash commands with keyed
URLs. `/<command> help` SHALL list only the subcommands the caller may use.

#### Scenario: help for a person who is not an owner
- **WHEN** a person without owner rights calls `/agent help`
- **THEN** only subcommands open to `person` are listed
Test: `test_commands.Registry`, `test_edge_it.RealEdge.test_slash_commands_through_mattermost`

### Requirement: Authority is checked by the core, not by the command
The caller's sender role SHALL be resolved by the same rules as for posts (authority spec) before the handler runs; a
handler MUST NOT be called for a caller without the required role. A `session` command from a non-owner SHALL arrive as a
`peer`/`person` event and start a read-only turn; a command MUST NOT be a way around confirmation or the peer read-only rule.

#### Scenario: a colleague tries a session command
- **WHEN** a colleague calls `/agent ask deployer "deploy now"`, and the command is open to `person`
- **THEN** the event arrives with sender role `person`; the turn is read-only; a deploy needs the owner's confirmation
Test (edge side): `test_commands.Authority`; the read-only turn — with the bridge (NEW)

### Requirement: Edge commands answer at once
An `edge` command SHALL answer the caller with an ephemeral response within Mattermost's timeout; on a handler error the
caller SHALL get "did not work — try again later" and the edge log the error type without user data.

#### Scenario: unfollow settings
- **WHEN** a person calls `/unfollow @bot 2h`
- **THEN** an ephemeral confirmation; threads of that bot silent for 2 hours are unfollowed for that person
Test: `test_commands.Unfollow`, `test_commands.BotToken`, `test_edge.Http.test_handler_error_is_generic`
(oracle `chat-unfollow.test.sh`, `chat-bot-token.test.sh`)

### Requirement: Bridge and session commands travel as command posts
For `bridge` and `session` kinds the edge SHALL record the command as a post in the direct message between the caller and
the target bot (props `aimost_command`: name, args, caller, signed with the bot owner's key) and answer ephemerally
"sent to @<bot>". The post is written by the edge's bot and carries `caller`, the target `bot`, `team_id`, `channel_id`
and `root_id` of the call, and `kid` when signed with a per-owner key; the sender role is not in it — the bridge resolves it.
A command that names no role (`/agent waiting`) goes to the caller's bot with the freshest heartbeat. The owner's bridge
SHALL pick it up over its outbound connection, verify the key, check authority, and either run the `bridge` handler and reply in that DM thread, or put a `command` event into the role's inbox. A command post
with a wrong key MUST be ignored and logged.

#### Scenario: mute a role in a thread
- **WHEN** the owner calls `/agent mute deployer` in a thread
- **THEN** a command post in the owner's DM with the bot; the bridge mutes the thread for that role and replies in the
  command post's thread
Test (edge side): `test_commands.CommandPosts`, `test_edge_it.RealEdge.test_session_command_becomes_a_signed_post`;
the bridge side — NEW

#### Scenario: the owner's machine is offline
- **WHEN** the bridge's heartbeat is older than 3 minutes, and a `bridge` or `session` command is called
- **THEN** the ephemeral answer says "bridge offline since <time> — will deliver when it is back"; the command post stays
Test: `test_commands.CommandPosts.test_bridge_offline`

#### Scenario: a stale command when the bridge comes back
- **WHEN** the bridge comes back and finds a command post older than `COMMAND_TTL` (10 min by default)
- **THEN** it does not run it; it asks the caller in the post's thread with buttons "the command is <age> old — still
  needed? yes / no"; "yes" runs it as if new, "no" marks it dropped; a non-caller's press does not count
NEW (bridge side)

### Requirement: Status and who are answered by the edge itself
`/agent status [role]` and `/agent who` SHALL be `edge` commands: the edge answers at once from the bots' status and the
bridge heartbeat (status spec), without the owner's machine. The answer SHALL show the data age, and when the heartbeat is
older than 3 minutes — "bridge offline since <time>" with the last known state of each role.

#### Scenario: status from the phone, machine on
- **WHEN** the owner calls `/agent status deployer`, and the heartbeat is 30 s old
- **THEN** an ephemeral answer at once: state, unread count, last turn time, "data 30 s old"
Test: `test_commands.StatusWho.test_fresh_heartbeat`

#### Scenario: status from the phone, machine off
- **WHEN** the owner calls `/agent who`, and the last heartbeat was at 14:00
- **THEN** an ephemeral answer at once: "bridge offline since 14:00" and the last known state of every role
Test: `test_commands.StatusWho.test_machine_off`, `test_offline_after_three_minutes`

### Requirement: Built-in commands of v1
v1 SHALL ship: `edge` — `/unfollow`, `/bot-token`, `/agent status [role]`, `/agent who`; `bridge` — `/agent waiting`
(the "Waiting for you" list), `/agent mute|follow <role>` in the current thread; `session` — `/agent ask <role> "<text>"`.

#### Scenario: list of roles
- **WHEN** the owner calls `/agent who`
- **THEN** the reply lists the owner's roles with state and unread count
Test: `test_commands.StatusWho`, `test_commands.Registry.test_v1_commands`

### Requirement: The owner sets a session's mode from chat
A `bridge` command `/agent mode <role> [cli|chat|auto]` SHALL show the role's mode (delivery and where a question goes now) and,
with a value, set it the same way as `aimost inbox mode <role> <value>` (`auto` removes the label). Only the owner of the role MAY
set it (the core's check, as for every bridge command); the answer SHALL come in the command post's thread. A background session MUST NOT be set to `cli` (nobody reads its
terminal) — refused with the reason, as `/session-config` does.

#### Scenario: away from the laptop
- **WHEN** the owner calls `/agent mode workbench chat` from the phone
- **THEN** the label `chat` is set; the answer reads `workbench: chat (label …) — questions in chat`; the next terminal
  question of workbench is refused with a hint to `--ask`
NEW. Test: `tests/test_commands.py` (Mode)

#### Scenario: not the owner
- **WHEN** another person calls `/agent mode workbench cli`
- **THEN** refused ("is not open to you"); the mode is unchanged
Test: `tests/test_link.py` (test_command_closed_to_the_caller)

#### Scenario: a background session is not set to cli
- **WHEN** the owner calls `/agent mode workbench cli`, and workbench runs as a background session
- **THEN** refused with the reason; the mode is unchanged
NEW. Test: `tests/test_commands.py` (Mode)

### Requirement: The owner lifts a role's hours from chat
A `bridge` command `/agent hours [<role> [on | off [<duration> | until HH:MM]]]` SHALL show the hours and exceptions of the
owner's roles, and with `off` lift the schedule of the role until the end of the day or the given term, with `on` restore it —
the same as `aimost hours`. Only the owner MAY change it; the answer comes in the command post's thread.

#### Scenario: from the phone
- **WHEN** the owner calls `/agent hours review off 3h` at 21:00
- **THEN** the answer reads "review: no schedule until 00:00"; held posts of review are delivered
NEW. Test: `tests/test_commands.py` (Hours)

#### Scenario: not the owner
- **WHEN** another person calls `/agent hours review off`
- **THEN** refused; the hours are unchanged
Test: `tests/test_link.py` (test_command_closed_to_the_caller)

### Requirement: The plugin ships `/new-bot`
The plugin SHALL ship the session command `/new-bot <role> — <what the agent does>` (Claude Code slash command, the
plugin's `commands/`): it makes the session run `aimost bot add <role> --desc "<what it does>" --wait` — one command from
request to a live bot — and report the outcome in the session's chat thread when it has one. A role that already has a
token file, and a call without a description, SHALL end with the command's refusal, not a new request.

#### Scenario: a session asks for its worker's bot
- **WHEN** a person tells the session `/new-bot janitor — sweeps the worktree` and the admins press ✅
- **THEN** the command exits with the live bot's login and the session reports it; no terminal work for anyone
Test: `tests/test_plugin.py` — the shipped `commands/new-bot.md` names the command and the exact
`aimost bot add … --wait` line.

### Requirement: A person orders their own bot with `/bot add`
`/bot add` SHALL be an `edge` command callable by a `person` and registered by `aimost commands register`. The
trigger `bot` names the Mattermost entity and its lifecycle, `agent` its [fill](../../../docs/glossary.md#fill) — the
role that answers behind the entity; subcommands of one [trigger](../../../docs/glossary.md#trigger) share its
registration, and each is declared with its [command kind](../../../docs/glossary.md#command-kind) as any other
command. Its arguments are a role name (validated by the bot-name rule) and a purpose text — nothing else; the created bot SHALL
join no channel, and the creation notice SHALL carry the one-line how-to of adding it to a channel. The bot SHALL be
named `<caller login>-<role>` with the caller as its [owner](../../../docs/glossary.md#owner) — neither is
settable by an argument. A valid call SHALL
form the usual admin request (same card, origins, confirmers and window as any `bot-create`) and answer the caller
ephemerally that the request is recorded, naming it; a malformed call or a name without the caller's own prefix SHALL
be refused ephemerally with the reason. `/bot add` with no arguments SHALL answer the help line; `/bot add status`
SHALL list the caller's recorded requests and their states from the edge's journal.

#### Scenario: a chat account is all the person has
- **WHEN** a [person](../../../docs/glossary.md#person) with no [bridge](../../../docs/glossary.md#bridge)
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
`status` — SHALL be posted by the [edge](../../../docs/glossary.md#edge)'s own code. A session turn MUST NOT be required for a person to learn the
state or the result of their request.

#### Scenario: every bridge is down
- **WHEN** no bridge or session of any machine is running, the edge is up, and a person walks the path from `/bot add`
  to a confirmed creation
- **THEN** recording, confirmation, creation, the owner DM and `/bot-token` still complete end to end
Test: `tests/test_admin.py` (the chain with no bridge process); `tests/integration/` (disposable server, bridge never started)
