# commands Specification

## Purpose
Mattermost slash commands (`/agent status`, `/unfollow @bot 2h`) give people a short way to talk to the bridge and to agent roles.
Mattermost calls a URL reachable from the chat server, so every command enters through the edge; the owner's machine is reachable only through its own outbound connection.
Hence a command runs in one of three places, chosen by its **kind**:

| kind | runs | sees | examples |
| --- | --- | --- | --- |
| `edge` | in the edge, next to the server | chat API with the edge's bot, bots' status and heartbeat | `/unfollow`, `/bot-token`, `/agent status`, `/agent who` |
| `bridge` | in the owner's bridge | the owner's inboxes, registry, sessions | `/agent waiting`, `/agent mute`, `/agent follow` |
| `session` | in the role's session, as an inbox event | everything the session sees | `/agent ask deployer "…"` |

## Requirements

### Requirement: A command registry
Commands SHALL be declared in a registry: name, subcommand, arguments, help line, kind, and who may call (`owner` / `peer` / `person`, by default `owner`).
At the edge the caller has the sender role `owner` toward a bot whose bot owner (`owner_id`) it is, a `peer` when it is a bot, otherwise a `person`; the bridge checks again with co-owners.
Built-in commands and plugin commands (see extensions) SHALL use the same registry.
`aimost commands register` SHALL print (or, with an admin token, create) the Mattermost slash commands with keyed URLs.
`/<command> help` SHALL list only the subcommands the caller may use.

#### Scenario: help for a person who is not an owner
- **WHEN** a person without owner rights calls `/agent help`
- **THEN** only subcommands open to `person` are listed
Test: `test_commands.Registry`, `test_edge_it.RealEdge.test_slash_commands_through_mattermost`

### Requirement: Authority is checked by the core, not by the command
The caller's sender role SHALL be resolved by the same rules as for posts (authority spec) before the handler runs; a handler MUST NOT be called for a caller without the required role.
A `session` command from a non-owner SHALL arrive as a `peer`/`person` event and start a read-only turn; a command MUST NOT be a way around confirmation or the peer read-only rule.

#### Scenario: a colleague tries a session command
- **WHEN** a colleague calls `/agent ask deployer "deploy now"`, and the command is open to `person`
- **THEN** the event arrives with sender role `person`; the turn is read-only; a deploy needs the owner's confirmation
Test (edge side): `test_commands.Authority`; the read-only turn — with the bridge (NEW)

### Requirement: Edge commands answer at once
An `edge` command SHALL answer the caller with an ephemeral response within Mattermost's timeout; on a handler error the caller SHALL get "did not work — try again later" and the edge log the error type without user data.

#### Scenario: unfollow settings
- **WHEN** a person calls `/unfollow @bot 2h`
- **THEN** an ephemeral confirmation; threads of that bot silent for 2 hours are unfollowed for that person
Test: `test_commands.Unfollow`, `test_commands.BotToken`, `test_edge.Http.test_handler_error_is_generic` (oracle `chat-unfollow.test.sh`, `chat-bot-token.test.sh`)

### Requirement: Bridge and session commands travel as command posts
For `bridge` and `session` kinds the edge SHALL record the command as a post in the direct message between the caller and the target bot (props `aimost_command`: name, args, caller, signed with the bot owner's key) and answer ephemerally "sent to @<bot>".
The post is written by the [edge account](../../../docs/glossary.md#edge-account) and carries `caller`, the target `bot`, `team_id`, `channel_id` and `root_id` of the call, and `kid` when signed with a per-owner key; the sender role is not in it — the bridge resolves it.
A command that names no role (`/agent waiting`) goes to the caller's bot with the freshest heartbeat.
The owner's bridge SHALL pick it up over its outbound connection, verify the key, check authority, and either run the `bridge` handler and reply in that DM thread, or put a `command` event into the role's inbox.
A command post with a wrong key MUST be ignored and logged.

#### Scenario: mute a role in a thread
- **WHEN** the owner calls `/agent mute deployer` in a thread
- **THEN** a command post in the owner's DM with the bot; the bridge mutes the thread for that role and replies in the command post's thread
Test (edge side): `test_commands.CommandPosts`, `test_edge_it.RealEdge.test_session_command_becomes_a_signed_post`; the bridge side: `tests/test_link.py` (Real.test_mute_command_in_a_thread)

#### Scenario: the owner's machine is offline
- **WHEN** the bridge's heartbeat is older than 3 minutes, and a `bridge` or `session` command is called
- **THEN** the ephemeral answer says "bridge offline since <time> — will deliver when it is back"; the command post stays
Test: `test_commands.CommandPosts.test_bridge_offline`

#### Scenario: a stale command when the bridge comes back
- **WHEN** the bridge comes back and finds a command post older than `COMMAND_TTL` (10 min by default)
- **THEN** it does not run it; it asks the caller in the post's thread with buttons "the command is <age> old — still needed?
  yes / no"; "yes" runs it as if new, "no" marks it dropped; a non-caller's press does not count
`tests/test_link.py` (test_stale_command_answer, Real.test_stale_command_asks_the_caller)

### Requirement: Status and who are answered by the edge itself
`/agent status [role]` and `/agent who` SHALL be `edge` commands: the edge answers at once from the bots' status and the bridge heartbeat (status spec), without the owner's machine.
The answer SHALL show the data age, and when the heartbeat is older than 3 minutes — "bridge offline since <time>" with the last known state of each role.

#### Scenario: status from the phone, machine on
- **WHEN** the owner calls `/agent status deployer`, and the heartbeat is 30 s old
- **THEN** an ephemeral answer at once: state, unread count, last turn time, "data 30 s old"
Test: `test_commands.StatusWho.test_fresh_heartbeat`

#### Scenario: status from the phone, machine off
- **WHEN** the owner calls `/agent who`, and the last heartbeat was at 14:00
- **THEN** an ephemeral answer at once: "bridge offline since 14:00" and the last known state of every role
Test: `test_commands.StatusWho.test_machine_off`, `test_offline_after_three_minutes`

### Requirement: Built-in commands of v1
v1 SHALL ship: `edge` — `/unfollow`, `/bot-token`, `/agent status [role]`, `/agent who`; `bridge` — `/agent waiting` (the "Waiting for you" list), `/agent mute|follow <role>` in the current thread; `session` — `/agent ask <role> "<text>"`.

#### Scenario: list of roles
- **WHEN** the owner calls `/agent who`
- **THEN** the reply lists the owner's roles with state and unread count
Test: `test_commands.StatusWho`, `test_commands.Registry.test_v1_commands`

### Requirement: The owner sets a session's mode from chat
A `bridge` command `/agent mode <role> [cli|chat|auto]` SHALL show the role's mode (delivery and where a question goes now) and, with a value, set it the same way as `aimost inbox mode <role> <value>` (`auto` is written like the other two).
Only the owner of the role MAY set it (the core's check, as for every bridge command); the answer SHALL come in the command post's thread.
A background session MUST NOT be set to `cli` (nobody reads its terminal) — refused with the reason, as `aimost inbox mode` does.

#### Scenario: away from the laptop
- **WHEN** the owner calls `/agent mode workbench chat` from the phone
- **THEN** the mode `chat` is written; the answer reads `workbench: chat (since …; questions in chat)`; the next terminal question of workbench is refused with a hint to `--ask`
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
A `bridge` command `/agent hours [<role> [on | off [<duration> | until HH:MM]]]` SHALL show the hours and exceptions of the owner's roles, and with `off` lift the schedule of the role until the end of the day or the given term, with `on` restore it — the same as `aimost hours`.
Only the owner MAY change it; the answer comes in the command post's thread.

#### Scenario: from the phone
- **WHEN** the owner calls `/agent hours review off 3h` at 21:00
- **THEN** the answer reads "review: no schedule until 00:00"; held posts of review are delivered
NEW. Test: `tests/test_commands.py` (Hours)

#### Scenario: not the owner
- **WHEN** another person calls `/agent hours review off`
- **THEN** refused; the hours are unchanged
Test: `tests/test_link.py` (test_command_closed_to_the_caller)

### Requirement: The plugin ships `/new-bot`
The plugin SHALL ship the session command `/new-bot <role> — <what the agent does>` (Claude Code slash command, the plugin's `commands/`): it makes the session run `aimost bot add <role> --desc "<what it does>" --wait` — one command from request to a live bot — and report the outcome in the session's chat thread when it has one.
A role that already has a token file, and a call without a description, SHALL end with the command's refusal, not a new request.

#### Scenario: a session asks for its worker's bot
- **WHEN** a person tells the session `/new-bot janitor — sweeps the worktree` and the admins press ✅
- **THEN** the command exits with the live bot's login and the session reports it; no terminal work for anyone
Test: `tests/test_plugin.py` — the shipped `commands/new-bot.md` names the command and the exact `aimost bot add … --wait` line.

### Requirement: A person orders their own bot with `/bot add`
`/bot add` SHALL be an `edge` command callable by a `person` and registered by `aimost commands register`.
The trigger `bot` names the Mattermost entity and its lifecycle, `agent` its [fill](../../../docs/glossary.md#fill) — the role that answers behind the entity; subcommands of one [trigger](../../../docs/glossary.md#trigger) share its registration, and each is declared with its [command kind](../../../docs/glossary.md#command-kind) as any other command.
Its arguments are a role name (validated by the bot-name rule) and a purpose text — nothing else; the created bot SHALL join no channel, and the creation notice SHALL carry the one-line how-to of adding it to a channel.
The bot SHALL be named `<prefix>-<role>` when the caller holds a confirmed bot prefix claim (see the naming requirement below) and `<caller login>-<role>` otherwise, with the caller as its [bot owner](../../../docs/glossary.md#bot-owner) — neither the name prefix nor the bot owner is settable by an argument.
A valid call SHALL form the usual admin [request card](../../../docs/glossary.md#request-card) (same origins, confirmers and window as any `bot-create`) and answer the caller ephemerally that the request is recorded, naming it; a malformed call or a name without the caller's own prefix or claimed prefix SHALL be refused ephemerally with the reason.
`/bot add` with no arguments SHALL answer the help line; `/bot add status` SHALL list the caller's recorded requests and their states from the edge's journal.

#### Scenario: a chat account is all the person has
- **WHEN** a [person](../../../docs/glossary.md#person) with no [bridge](../../../docs/glossary.md#bridge) installed, no connection file and no bot calls `/bot add agent "code review help"`
- **THEN** an ephemeral answer names the recorded request, and the admin-log card names that person as the asker — the name came from the command callback, not from any client file; when the bot is later created it joins no channel until the owner adds it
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
Every answer to the person on the `/bot add` path — help, recording, refusal, the creation notice and its key hint, `status` — SHALL be posted by the [edge](../../../docs/glossary.md#edge)'s own code.
A session turn MUST NOT be required for a person to learn the state or the result of their request.

#### Scenario: every bridge is down
- **WHEN** no bridge or session of any machine is running, the edge is up, and a person walks the path from `/bot add` to a confirmed creation
- **THEN** recording, confirmation, creation, the owner DM and `/bot-token` still complete end to end
Test: `tests/test_admin.py` (the chain with no bridge process); `tests/integration/` (disposable server, bridge never started)

### Requirement: A person claims a short bot prefix for their bot names
`/bot prefix <short>` SHALL be an `edge` command callable by a `person` and registered by `aimost commands register`.
Its only argument is a short token checked to be a legal first segment of a bot name; nothing else is settable.
A valid call SHALL form the usual admin request (same card, origins, confirmers and window as a `bot-create`), naming the caller as the claimant from the command callback, and answer the caller ephemerally that the request is recorded; `/bot prefix` with no arguments SHALL answer the help line and `/bot prefix status` SHALL list the caller's claims with states (recorded, confirmed, claimed, refused) from the [edge](../../../docs/glossary.md#edge)'s [journal](../../../docs/glossary.md#journal).
A claim SHALL be refused ephemerally when the token is already held by another person, and the refusal SHALL name the reason.

#### Scenario: the claim travels like an order
- **WHEN** a [person](../../../docs/glossary.md#person) calls `/bot prefix ep` and a [confirmer](../../../docs/glossary.md#confirmer) presses inside the window
- **THEN** the ephemeral answers record and then confirm the claim, the card named the claimant and the token from the callback, and the journal holds the claim
Test: `tests/test_commands.py` (BotPrefix)

#### Scenario: one prefix, one person
- **WHEN** `ep` is held — its last confirmed claimant owns a live bot named `ep-…` — and another person calls `/bot prefix ep`
- **THEN** an ephemeral refusal naming the reason; no request post is created
Test: `tests/test_commands.py` (BotPrefix)

#### Scenario: a freed prefix is free again
- **WHEN** the holder's last live bot carrying `ep-` is removed and a third person claims `ep`
- **THEN** the claim proceeds like any first claim
Test: `tests/test_commands.py` (BotPrefix)

### Requirement: A claimed bot prefix replaces the login in future bot names
When the caller of `/bot add` holds a confirmed *[bot prefix](../../../docs/glossary.md#bot-prefix)* claim, the *bot* SHALL be named `<prefix>-<role>` — the prefix being the caller's latest confirmed claim — and the recording answer SHALL echo the full name the *bot* will get; with no claim the name stays `<caller login>-<role>`.
A claim or a later re-claim MUST NOT by itself change the name of any live *bot*.
The *[owner](../../../docs/glossary.md#owner)*'s live *bots* move to a new prefix in one of two ways, and `/bot rename` asks for either from the chat:
- all at once, by the prefix rename — every *bot* of the *owner* under the old prefix by one operation (status spec, "The *owner* moves all their *bots* to a new prefix in one operation"; admin spec, `bot-prefix-rename`);
- one by one, by `bot-rename` to any free name, which a *confirmer* approves (admin spec, "Renaming a *bot* keeps its account").


Once the last of them moved, the old prefix SHALL be held by nobody at once — no hold period — even though mentions of the old logins may then reach a *bot* of whoever claims it next.

#### Scenario: the handle is what was promised
- **WHEN** a person whose `ep` claim is confirmed calls `/bot add review "code review help"`
- **THEN** the *[card](../../../docs/glossary.md#card)* and the creation create `@ep-review`, and the ephemeral recording answer already named that full name
Test: `tests/test_commands.py` (BotPrefix, name resolution)

#### Scenario: rebranding moves forward, never sideways
- **WHEN** the holder of `ep` claims `pn` and orders `pn-review` while `ep-review` is still alive
- **THEN** only `pn-review` gets the new name, `@ep-review` is untouched, and `ep` stays held while that *bot* lives
Test: `tests/test_commands.py` (BotPrefix, name resolution and holding)

#### Scenario: the owner moves the rest, and the old prefix is free
- **WHEN** the holder of `ep` claimed `pn` and moved all their *bots* by the prefix rename, so no live *bot* of theirs is named `ep-…`
- **THEN** `ep` is held by nobody at once, with no hold period, and another person's `/bot prefix ep` right after proceeds like any first claim, while the mover's next `/bot add` still names `@pn-<role>`
Test: `tests/test_commands.py` (BotPrefix.test_free_after_prefix_rename)

#### Scenario: the owner drops the prefix of the last bot, and the prefix is free
- **WHEN** the holder of `ep` has one live *bot* @ep-review and drops its prefix, so no live *bot* of theirs is named `ep-…`
- **THEN** `ep` is held by nobody at once, and another person's `/bot prefix ep` right after proceeds like any first claim
Test: `tests/test_admin.py` (BotRename.test_drop_last_bot_frees_the_claim)

### Requirement: The plugin ships `/inbox`
The plugin SHALL ship the session command `/inbox` (Claude Code slash command, the plugin's `commands/`): it resolves the role the way the hooks resolve it (`AIMOST_ROLE`, else the session name), runs `aimost inbox unread <role> --ack`, and processes the events in the session.
The dispatcher's wake message to a live session ends with the word `/inbox`, and a closed session is resumed with the command's full name `/ai-most:inbox`; both are guaranteed by the plugin itself, so a bare install answers its first wake instead of erroring on an unknown command.
A turn started by either form SHALL count as a wake-up of the inbox, not as the *[owner](../../../docs/glossary.md#owner)*'s words.

#### Scenario: the first wake on a bare install
- **WHEN** a session woken by the dispatcher types `/inbox` on a machine where only the plugin was installed
- **THEN** the command exists, resolves the session's own role and brings the unread events with one ack
Test: `tests/test_plugin.py` — the shipped `commands/inbox.md` names the command and the exact `aimost inbox unread … --ack` line.

#### Scenario: a background resume on a machine with the plugin alone
- **WHEN** the dispatcher resumes a closed Claude Code session in the background on a machine where `/inbox` exists only as the plugin's command
- **THEN** the session runs the plugin's command and reads its inbox, instead of answering "Unknown command: /inbox"
Test: NEW — `tests/test_adapters.py` (ClaudeAdapter wake line); live: Claude Code 2.1.308 on Windows, 13.12

### Requirement: `/user invite` is an edge command that forms an admin request
`/user invite <login> --email <address> --role member --channel <channel> [--channel …]` SHALL be an `edge` [command kind](../../../docs/glossary.md#command-kind) of the [trigger](../../../docs/glossary.md#trigger) `user`, open to `owner` and `person`, whose handler forms a `user-invite` admin request itself: the origin is the user the callback carried, the team is the team of the channel the command was typed in, and the answer to the caller says "recorded", the request's post id and that a confirmer has 15 minutes.
Every flag SHALL be required except `--channel`; a flag given twice other than `--channel`, an unknown flag and a missing value SHALL be answered with the usage line and record nothing.
`status`, `claim` and `help` as the first word followed by flags SHALL be answered that they are words of the command and not a login, and record nothing.
A well-formed command the executor refuses (a guest role, an address that is not one address, a reserved login, more than 10 channels) SHALL be answered with the reason and leave a `refused` journal line of the asker, which `/user invite status` lists.
A caller who is a bot SHALL be refused; a caller the origins list does not name SHALL be answered that inviting is not open to them.
Without the admin plugin the command SHALL answer that inviting is not set up on this server.
`/user invite status` SHALL list the caller's own requests (admin spec); `/user invite claim <request post id>` SHALL deliver the held [one-time password](../../../docs/glossary.md#one-time-password) to the confirmer who pressed, once (admin spec).
`/user help` and `/user invite help` SHALL list the subcommands the caller may use.

#### Scenario: a colleague asks for a person
- **WHEN** alice, named for `user-invite` in `EDGE_ADMIN_ORIGINS`, types `/user invite bob --email bob@example.org --role member --channel town-square` in a channel of team `it`
- **THEN** an ephemeral "recorded — request <id>", a card in the log channel naming alice as the asker, and nothing created yet
Test: `tests/test_commands.py` (UserInvite.test_the_command_forms_the_request)

#### Scenario: a malformed command
- **WHEN** a caller types `/user invite bob --role member` (no `--email`), or `--role admin`
- **THEN** the usage line, no request recorded, no journal line of an order; for `--role guest` the answer says guest accounts are not offered on this server
Test: `tests/test_commands.py` (UserInvite.test_usage_and_refusals, UserInvite.test_every_refusal_of_the_command_is_a_journal_line, UserInvite.test_the_words_of_the_command_are_not_logins), `tests/test_admin_it.py` (UserInvite.test_probe_the_login_rule)

#### Scenario: a bot types the command
- **WHEN** a bot calls `/user invite …` through the slash command endpoint
- **THEN** refused: a request comes from a person; no card
Test: `tests/test_commands.py` (UserInvite.test_a_bot_cannot_ask)

#### Scenario: no session is needed
- **WHEN** no bridge or session of any machine is running and a person walks `/user invite` from the call to the press and the claim
- **THEN** every answer to the asker and the confirmer is posted by the edge's code
Test: `tests/test_admin_it.py` (UserInvite.test_creation_on_a_real_server, with no bridge process)

### Requirement: A command post is accepted only from the edge account
The bridge SHALL run a command post only when its author is the edge account named in the connection; a command post authored by any bot or any other account MUST be refused even when its signature is valid and the addressee is right.
A refused post SHALL be marked done and recorded in the [decision log](../../../docs/glossary.md#decision-log) with a reason, and no reply goes into its thread.

#### Scenario: a session writes a command post as the owner
- **WHEN** a session posts into a direct message with its own bot a command post whose `caller` is the owner, signed with the edge secret it read
- **THEN** nothing runs, the post is marked done, and the decision log has a `not-routed` record `command-not-from-edge`
Test: `tests/test_link.py` (Trace.test_a_command_post_by_a_bot_is_not_run), `tests/test_link.py` (Real.test_a_command_post_of_any_other_account_is_not_run)

#### Scenario: the edge's own command post
- **WHEN** the edge account writes a command post for a bot of the owner
- **THEN** it is verified and run as before
Test: `tests/test_link.py` (Trace.test_the_edges_own_command_post_runs, Trace.test_the_edges_bridge_command_runs_and_replies)

### Requirement: `/agent card` carries a bot's card request to the edge
The registry SHALL have `/agent card <request post id>`, an `edge` command open to `peer` only, so that a *[person](../../../docs/glossary.md#person)*'s `/agent help` does not list it; its handler is the *[card](../../../docs/glossary.md#card)* request of the *[edge](../../../docs/glossary.md#edge)* spec.
The *[bridge](../../../docs/glossary.md#bridge)* SHALL write the request post into the direct message of the role's *[bot](../../../docs/glossary.md#bot)* with the *[edge account](../../../docs/glossary.md#edge-account)*, with the place of the *card* in it, call the command there with that *bot* through the chat server's command API, naming the team, read the *card*'s id from the command's answer, and delete the request post.
No slash command is registered anew: the subcommand belongs to the existing `/agent`.

#### Scenario: a person calls it
- **WHEN** a person calls `/agent card <some post id>`
- **THEN** refused as not open to them, no *card*
Test: `tests/test_commands.py` (Registry.test_agent_card_is_for_bots_only)

#### Scenario: a bot asks from its direct message with the edge account
- **WHEN** a role's *bot* writes a request with the place of its direct message with the *[owner](../../../docs/glossary.md#owner)* into its direct message with the *edge account* and calls `/agent card <id>` there, naming the team
- **THEN** the chat server calls the *edge*, the *card* appears in the direct message with the *owner*, and the *bot* gets `card <post id>` back
Test: `tests/test_edge_it.py` (EdgeCardsOnTheServer.test_a_bot_asks_and_the_edge_publishes)

### Requirement: `/post delete` is an edge command that forms an admin request
`/post delete <post> [<post>…] "<why>"` SHALL be an `edge` *[command kind](../../../docs/glossary.md#command-kind)* of the *[trigger](../../../docs/glossary.md#trigger)* `post`, open to `owner` and `person`, whose handler forms a `posts-delete` *[admin action](../../../docs/glossary.md#admin-action)* request itself.
The *[origin](../../../docs/glossary.md#origin)* SHALL be the user the callback carried, and the answer to the caller says "recorded", the request's post id and that a *[confirmer](../../../docs/glossary.md#confirmer)* has 15 minutes.
`/post help` and `/post delete help` SHALL show the usage and say who may ask.

**The arguments.** A `<post>` SHALL be a permalink of a post of this server (`…/<team>/pl/<post id>`) or a bare post id; the same post named twice SHALL count once; at most 100 posts.
The last argument SHALL be the reason, in quotes, and SHALL NOT be empty.
A command without a reason, without a post, with more than 100 posts, or with a link to another server SHALL be answered with the usage line and record nothing.

**Who may ask.** The asker SHALL be a member of the channel of every named post.

**A request post left behind.** For a request post in a *[bot](../../../docs/glossary.md#bot)*'s direct message with the *[edge account](../../../docs/glossary.md#edge-account)* (admin spec, "posts-delete takes a finished request post in a *bot*'s direct message with the *edge*") the asker SHALL instead be that *bot*'s *[bot owner](../../../docs/glossary.md#bot-owner)* or the *[edge owner](../../../docs/glossary.md#edge-owner)*.

**Who is answered alike.** A post that does not exist, or whose channel the asker is not a member of, SHALL be refused with the same answer, "post <n> is not found or not visible to you", which names its position in the command and nothing of its content, and record nothing.
A caller who is a *bot* SHALL be refused; a caller whom the `posts-delete` entry of `EDGE_ADMIN_ORIGINS` does not name SHALL be answered that deleting posts is not open to them.
Without the admin plugin the command SHALL answer that deleting posts is not set up on this server.

**What the executor refuses.** A well-formed command the executor refuses SHALL be answered with the reason and leave a `refused` journal line of the asker:
- a post in a direct or group message, except a finished request post in a *bot*'s direct message with the *edge account*;
- a post of the log channel;
- a post of the *[edge](../../../docs/glossary.md#edge)* that is not finished (admin spec, "posts-delete takes the *edge*'s finished posts");
- post deletion through the API switched off on the server.

#### Scenario: an admin asks to delete two posts
- **WHEN** alice, named for `posts-delete` in `EDGE_ADMIN_ORIGINS` and a member of `it-ops`, types `/post delete https://chat.example.org/it/pl/<a> <b> "a password pasted by mistake"`, both posts being in `it-ops`
- **THEN** an ephemeral "recorded — request <id>", a *[request card](../../../docs/glossary.md#request-card)* in the log channel naming alice as the asker and listing both posts with their authors, marked **irreversible**, and nothing deleted yet; after a *confirmer*'s ✅ both posts are gone and the *request card* says "done 2 of 2"
Test: `tests/test_commands.py` (PostDelete.test_the_command_forms_the_request), `tests/test_admin_it.py` (PostDelete.test_deletion_on_a_real_server)

#### Scenario: a post the asker cannot read
- **WHEN** alice names a post of a private channel alice is not a member of, or an id that does not exist
- **THEN** "post 1 is not found or not visible to you", the same words in both cases, no request recorded
Test: `tests/test_commands.py` (PostDelete.test_an_unreadable_post_is_not_described)

#### Scenario: a malformed command
- **WHEN** a caller types `/post delete <id>` with no reason, or `/post delete "why"` with no post, or 101 posts, or a link of another server
- **THEN** the usage line, no request recorded
Test: `tests/test_commands.py` (PostDelete.test_usage)

#### Scenario: a caller the list does not name, or a bot
- **WHEN** bob, not named for `posts-delete`, types a well-formed command, or a *bot* calls it through the slash command endpoint
- **THEN** bob is answered that deleting posts is not open to them, the *bot* that a request comes from a person; no *request card*
Test: `tests/test_commands.py` (PostDelete.test_who_may_ask)

#### Scenario: a request post its bridge left behind
- **WHEN** bob names a served *card* request of his *bot* `bob-ops`, an hour old, in its direct message with the *edge account*, which bob is not a member of
- **THEN** "recorded — request <id>", and after a *confirmer*'s ✅ the post is gone; alice naming the same post gets "post 1 is not found or not visible to you"
Test: `tests/test_commands.py` (PostDelete.test_a_request_post_in_a_bot_dm, PostDelete.test_a_request_post_of_another_owners_bot) — NEW

#### Scenario: a live card of the edge
- **WHEN** alice names a confirmation *[card](../../../docs/glossary.md#card)* of the *edge* whose buttons still wait for a press
- **THEN** "refused" with the reason naming the *card* as one that still waits, a `refused` journal line of alice, no *request card*
Test: `tests/test_commands.py` (PostDelete.test_a_live_card_is_refused) — NEW

### Requirement: A person renames their own bots with `/bot rename`
`/bot rename` SHALL be an `edge` command callable by `owner` and `person` and registered by `aimost commands register`, in three forms:
- `--all <old prefix> <new prefix>` forms a `bot-prefix-rename` request moving every *[bot](../../../docs/glossary.md#bot)* of the caller under the old prefix;
- `<old login> <new login>` forms a `bot-rename` request;
- `<login> --drop-prefix` forms a `bot-rename` request with `drop_prefix`.

**Who.** The caller SHALL be the request's *[origin](../../../docs/glossary.md#origin)* and its *[bot owner](../../../docs/glossary.md#bot-owner)*, both taken from the command callback.
No argument names another person; the *[edge](../../../docs/glossary.md#edge)* forms the request with its own code, as for `/bot prefix`.

**The answer.** A valid call SHALL answer the caller ephemerally that the request is recorded, naming it and every pair the dry run lists.
The call SHALL be refused ephemerally, with the reason and no *request card*, when:
- it is malformed;
- the dry run refuses it;
- `EDGE_ADMIN_ORIGINS` does not allow the origin for the action.

What a *[confirmer](../../../docs/glossary.md#confirmer)* should know — a prefix the caller does not hold, a name under another person's prefix — SHALL NOT refuse the call: the *request card* says it, and the recording answer repeats it, with the hint `/bot prefix <new>` for an unclaimed prefix.

**The result** SHALL reach the caller as one post of the *edge* account in its direct message with the caller, naming the pairs and the command that moves the local state on a machine with a *[bridge](../../../docs/glossary.md#bridge)*.

**Help and status.** `/bot rename` with no arguments SHALL answer the help line.
`/bot rename status` SHALL list the caller's rename requests and their states from the *edge*'s *[journal](../../../docs/glossary.md#journal)*.

Test: `tests/test_commands.py` (BotRename), `tests/test_admin_it.py` (BotRename.test_a_person_moves_their_bots, on the disposable Mattermost)

#### Scenario: a person moves their bots to their claimed prefix
- **WHEN** Ivan, who claimed `ep` and owns @ivan-review and @ivan-deploy, types `/bot rename --all ivan ep`, and a *confirmer* presses ✅ on the *[request card](../../../docs/glossary.md#request-card)*
- **THEN** Ivan's ephemeral answer named the request and both pairs; after the press both *bots* answer @ep-review and @ep-deploy with their old ids, and Ivan's direct message with the *edge* account says "done 2 of 2" with `aimost bot rename --all ivan ep --local --apply`
Test: `tests/test_commands.py` (BotRename.test_all_to_a_claimed_prefix), `tests/test_admin_it.py` (BotRename.test_a_person_moves_their_bots)

#### Scenario: an unclaimed prefix
- **WHEN** Ivan types `/bot rename --all ivan pn` without a claim of `pn`
- **THEN** the request is recorded; the ephemeral answer and the *request card* both say that `pn` is not Ivan's, with the hint `/bot prefix pn`, and the *bots* move only on a *confirmer*'s ✅
Test: `tests/test_commands.py` (BotRename.test_unclaimed_prefix_is_named)

#### Scenario: another person's bot is out of reach
- **WHEN** Ivan types `/bot rename ann-review ivan-review`
- **THEN** an ephemeral refusal naming the *bot* as not his; no *request card*, nothing renamed
Test: `tests/test_commands.py` (BotRename.test_another_persons_bot_is_refused)

#### Scenario: where is my rename
- **WHEN** Ivan later types `/bot rename status`
- **THEN** his rename requests with their states (recorded, done, partial, declined, expired, refused) from the journal — no session involved
Test: `tests/test_commands.py` (BotRename.test_status)

### Requirement: `/merge` allows one merge request to a role
`/merge <ref> [<role>]` SHALL be a `bridge` command: its handler on the *[owner](../../../docs/glossary.md#owner)*'s *[bridge](../../../docs/glossary.md#bridge)* writes a confirmation mark, not an inbox `command` event.
`<ref>` SHALL be `<repo>!<N>` or `<repo>#<N>`, the two forms naming the same merge request.

**Which role.** With `<role>` the *[edge](../../../docs/glossary.md#edge)* SHALL address the command post to a *[bot](../../../docs/glossary.md#bot)* of that role the caller may confirm for: one the caller owns, or one whose *bridge* names the caller among the role's *confirmers* in its heartbeat.
The caller's own *bot* of the role SHALL come first, since a heartbeat is the *bot*'s own word; in a thread where another's *bot* of that role asked, a caller it does not list SHALL be refused.
A caller who may confirm for no *bot* of the role SHALL be refused at once.

Without `<role>` the *edge* SHALL take the *bot* that asked where the command is typed, in this order, and address the post to it — never to the caller's freshest *bot*:
- the thread root's *bot*: its post, or a *[card](../../../docs/glossary.md#card)* it requested;
- else the one role *bot* that posted in the thread, a *card*'s requester included; two or more name none;
- else, in a direct message between the caller and a *bot*, that *bot*.

When none is found, or the chat server cannot be read, a command without `<role>` SHALL be answered with the usage and write nothing.

**What the *bridge* does.** When it takes the command post, it SHALL check that the caller is the *owner*, a *[co-owner](../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../docs/glossary.md#confirmer)* of the role and that the merge request is open.
It SHALL then write the role's confirmation mark — `merges` the one merge request, no `commands`, its record the command post — and put one `answer` event into the role's inbox, naming the merge request and the caller and saying to merge it with `AIMOST_CONFIRM=<id>`.

**Refusals, nothing written:**
- by the *edge* at once, in the answer only the caller sees: a `<ref>` of neither form, no role and no *bot* found as above, or a named role with no *bot* the caller may confirm for;
- by the *bridge*, in the thread of the command post: a caller who is not the *owner*, a *co-owner* or a *confirmer* of the role, or a merge request that is merged or closed;
- a command post older than 15 minutes when the *bridge* takes it, also in the thread; a `/merge` MUST NOT take the "still needed?"
  path of an old command — a merge needs a fresh word.

#### Scenario: the owner allows a merge in the session's thread
- **WHEN** in the thread where the *bot* of `ai-most` asked "merge #230?", the *owner* types `/merge ai-most#230`
- **THEN** `ai-most` gets one `answer` event saying "merge ai-most#230 allowed by @<*owner*'s login> with /merge — run it with `AIMOST_CONFIRM=<id>`", and `AIMOST_CONFIRM=<id> gh pr merge 230 -R o/ai-most` passes the guard once
Test: NEW — `tests/test_link.py` (MergeCommand.test_the_owner_allows_one_merge)

#### Scenario: a colleague types /merge
- **WHEN** a person who is not the *owner*, a *co-owner* or a *confirmer* of `ai-most` types `/merge ai-most#230` in the thread where its *bot* asked
- **THEN** refused by the *bridge* in the command post's thread; no mark and no event
- **AND** `/merge ai-most#230 ai-most` from the same person is refused by the *edge* at once, and no command post is written
Test: NEW — `tests/test_link.py` (MergeCommand.test_a_colleague_is_refused)

#### Scenario: an old /merge
- **WHEN** the *bridge* was offline, and takes a `/merge` command post 20 minutes old
- **THEN** refused in the thread, "a /merge older than 15 minutes — type it again"; no "still needed?"
  buttons, no mark
Test: NEW — `tests/test_link.py` (MergeCommand.test_an_old_merge_is_refused_without_buttons)

#### Scenario: no role and no thread
- **WHEN** the *owner* types `/merge ai-most#230` in a channel, outside any thread of a role's *bot*
- **THEN** the usage line, naming `<role>`; nothing written
Test: NEW — `tests/test_commands.py` (Merge.test_a_command_without_a_role_outside_a_thread)

### Requirement: `/agent edge` tells a bot the edge's version and props prefix
The registry SHALL have `/agent edge`, an `edge` command open to `peer` only, so that a *[person](../../../docs/glossary.md#person)*'s `/agent help` does not list it.
It SHALL answer `edge <version> prefix <props prefix>` — the values the running *[edge](../../../docs/glossary.md#edge)* reports at `GET /version` — as an ephemeral answer, posting nothing.
It exists so that a *[bridge](../../../docs/glossary.md#bridge)*, which reaches the *edge* only through the chat server, can read the *edge*'s props prefix with its own *[bot](../../../docs/glossary.md#bot)*'s token.

#### Scenario: a bot asks
- **WHEN** a role's *bot* calls `/agent edge` in its direct message with the *[edge account](../../../docs/glossary.md#edge-account)* through the chat server's command API
- **THEN** the answer is `edge <version> prefix <prefix>` of the running *edge*, and no post is written
Test: `tests/test_commands.py` (Registry.test_agent_edge_is_for_bots_only) — NEW

#### Scenario: a person calls it
- **WHEN** a person calls `/agent edge`
- **THEN** refused as not open to them
Test: `tests/test_commands.py` (Registry.test_agent_edge_is_for_bots_only) — NEW

### Requirement: `/post expire` sets a channel's rules and runs the pass
`/post expire` SHALL be an `edge` *[command kind](../../../docs/glossary.md#command-kind)* of the *[trigger](../../../docs/glossary.md#trigger)* `post`, open to `owner` and `person`; a *[bot](../../../docs/glossary.md#bot)* SHALL be refused.
Without the admin plugin it SHALL answer that post expiry is not set up on this server.
`/post expire` and `/post expire help` SHALL show the usage.

**The rules and the switch of a channel.** In the channel where it is typed:
- `/post expire rule <kind> <duration|off>` SHALL set how long the *bots*' posts of that *[post kind](../../../docs/glossary.md#post-kind)* live there (`status`, `mr`, `report`, `discussion`; a duration like `30m`, `12h`, `3d`);
- `/post expire channel off|on` SHALL switch the channel off as a whole, or on again, keeping its rules;
- `/post expire rules` SHALL show the rules of each kind with their source (the channel, or `EDGE_POST_RULES_DEFAULT`), whether the channel is off, and whether the *[expiry pass](../../../docs/glossary.md#expiry-pass)* is off on the *[edge](../../../docs/glossary.md#edge)*.

A rule and the switch SHALL be set only by a channel admin (`scheme_admin` of the caller's membership) or the *[edge owner](../../../docs/glossary.md#edge-owner)*; anyone else SHALL be refused and nothing kept.
The *edge* SHALL keep them in its state while the pass is off, and every change SHALL be a *[journal](../../../docs/glossary.md#journal)* line naming who, the channel and what.
Anyone may read the rules.

**The pass on demand.** `/post expire --dry-run` SHALL report what a pass would do now, writing nothing: each post with the source of its term and the days left, what would go, what waits, what ♾️ keeps, which reactions are ignored and what is never deleted.
`/post expire --now` SHALL run the pass; it SHALL be refused while `EDGE_POST_EXPIRE` is off.
Both SHALL run apart from the slash command's request: the command SHALL answer at once that it started, and the report SHALL come as a post into the caller's direct message with the *[edge account](../../../docs/glossary.md#edge-account)*.

**Who may run it.** Both SHALL be open only to the *edge owner* and the *[confirmers](../../../docs/glossary.md#confirmer)*, because the report names posts of channels the caller may not be in.
A command of any other shape SHALL be answered with the usage line and change nothing.

#### Scenario: a channel admin sets a rule
- **WHEN** bob, a channel admin of `~news`, types `/post expire rule mr 3d` there, and carol, not one, types the same
- **THEN** bob gets "Rule set" and the rules with `mr` — goes after 3d, and a *journal* line; carol is refused and nothing changes; carol may read `/post expire rules`
Test: `tests/test_post_expiry.py` (ExpireCommand.test_rules_are_set_by_channel_admins_and_the_edge_owner, ExpireCommand.test_the_channel_switch, ExpireCommand.test_usage) — NEW

#### Scenario: the pass on demand
- **WHEN** bob types `/post expire --now`, then ann, the *edge owner*, types `--dry-run` and `--now`
- **THEN** bob is refused; each of ann's commands answers "Started" at once, the dry run's report in her direct message with the *edge account* deletes nothing, and the pass's report there says "deleted" once the post carried ⏳ from an earlier pass
Test: `tests/test_post_expiry.py` (ExpireCommand.test_the_pass_runs_off_the_request_and_reports_by_dm, ExpireCommand.test_the_command_does_not_wait_for_the_pass, ExpireCommand.test_a_bot_is_refused) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: the pass is off on the edge
- **WHEN** `EDGE_POST_EXPIRE` is off and ann types `/post expire --now`, `rules` and `rule mr 3d`
- **THEN** `--now` is refused naming the setting, `rules` and the dry run's report say the pass is off, and the rule is kept
Test: `tests/test_post_expiry.py` (ExpireCommand.test_off_on_the_edge) — NEW

### Requirement: `/post purge` is open to system admins and the edge owner
`/post purge` SHALL be an `edge` *command kind* of the *trigger* `post`, typed with no arguments in the channel to purge; it forms the purge of the admin spec, "An admin purges the posts marked 🗑️ in a channel".
The caller SHALL be a system admin of the server (`system_admin` in the caller's roles) or the *edge owner*; anyone else SHALL be answered that a purge is for them, and a *bot* SHALL be refused.
Without the admin plugin it SHALL answer that purging is not set up on this server; `/post purge help` SHALL say what it does and who may.
The answer SHALL say how many posts the *[card](../../../docs/glossary.md#card)* lists and that nothing is deleted until the caller's ✅, or that nothing here carries a 🗑️ that may go.

#### Scenario: who may purge
- **WHEN** bob, neither a system admin nor the *edge owner*, types `/post purge`, and so does a *bot*, and then ann, the *edge owner*
- **THEN** bob and the *bot* are refused with no *card*; ann gets the *card* listing the marked post
Test: `tests/test_post_expiry.py` (Purge.test_who_may_purge) — NEW, `tests/test_admin_it.py` (PostExpiry.test_purge_on_a_real_server) — NEW
