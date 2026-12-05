## MODIFIED Requirements

### Requirement: Bridge and session commands travel as command posts
For `bridge` and `session` kinds the edge SHALL record the command as a post in the direct message between the caller and the target bot (props `aimost_command`: name, args, caller, signed with the bot owner's key) and answer ephemerally "sent to @<bot>".
The post is written by the [edge account](../../../../../docs/glossary.md#edge-account) and carries `caller`, the target `bot`, `team_id`, `channel_id` and `root_id` of the call, and `kid` when signed with a per-owner key; the sender role is not in it — the bridge resolves it.
A command that names no role (`/agent waiting`) goes to the caller's bot with the freshest heartbeat.
The owner's bridge SHALL pick it up over its outbound connection, verify the key, check authority, and either run the `bridge` handler and reply in that DM thread, or put a `command` event into the role's inbox.
A command post with a wrong key MUST be ignored and logged.

#### Scenario: mute a role in a thread
- **WHEN** the owner calls `/agent mute deployer` in a thread
- **THEN** a command post in the owner's DM with the bot; the bridge mutes the thread for that role and replies in the command post's thread
Test (edge side): `test_commands.CommandPosts`, `test_edge_it.RealEdge.test_session_command_becomes_a_signed_post`; the bridge side — NEW

#### Scenario: the owner's machine is offline
- **WHEN** the bridge's heartbeat is older than 3 minutes, and a `bridge` or `session` command is called
- **THEN** the ephemeral answer says "bridge offline since <time> — will deliver when it is back"; the command post stays
Test: `test_commands.CommandPosts.test_bridge_offline`

#### Scenario: a stale command when the bridge comes back
- **WHEN** the bridge comes back and finds a command post older than `COMMAND_TTL` (10 min by default)
- **THEN** it does not run it; it asks the caller in the post's thread with buttons "the command is <age> old — still needed?
  yes / no"; "yes" runs it as if new, "no" marks it dropped; a non-caller's press does not count
NEW (bridge side)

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
