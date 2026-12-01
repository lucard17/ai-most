# status Specification

## Purpose
From the chat one can see that an agent is alive and what it is doing: whether a message arrived, was read, whether a turn
is running, whether the session waits for a permission. Everything is set by the bridge, hooks and dispatcher; the session
does nothing for it.

## Requirements

### Requirement: Alive and busy is visible
In a chat-started turn the bridge SHALL show "typing…" in the thread, a progress post — only in a direct message, the bot's
state — as the user status and reactions 🔨/✋/✅ on the post that started the turn. The bridge MUST NOT change the bot's
avatar. Progress posts MUST NOT appear in channel threads; turn reactions MUST NOT be removed.

#### Scenario: a long turn from a direct message
- **WHEN** the owner wrote in a direct message, and the turn lasts more than 20 seconds
- **THEN** a progress post with the latest steps, at the end — the outcome
Test: `tests/test_activity.py`

### Requirement: A role served by a service
A role may be answered by a background service instead of a Claude Code session: a line `<role> systemd <unit>` or
`<role> launchd <label>` in `<config>/services` (`AIMOST_SERVICES`). Its bot's status SHALL follow the service — active: no
status (idle), not active: ⚫ "not running" — and so SHALL the bridge heartbeat. The dispatcher MUST NOT wake such a role nor
tell the owner "nobody to wake": the service reads the role's inbox itself.

#### Scenario: a chat bot answered by a unit
- **WHEN** `<config>/services` has `argus systemd argus-chat.service`, the unit is active, and no Claude session is named argus
- **THEN** the bot @argus has no custom status; an unread event of argus wakes nobody and posts nothing to the owner
NEW. Test: `tests/test_activity.py` (Offline.test_role_served_by_a_service), `tests/test_dispatch.py`
(Wake.test_role_served_by_a_service_is_not_woken)

### Requirement: A session waiting for a permission is visible to the owner
A session stopped on a permission prompt SHALL be shown as a separate state ✋, and after 120 s — with one direct message
to the owner (repeated at most every 30 minutes). A waiting session MUST NOT be shown as "not running"; the notice MUST NOT
go to a shared channel.

#### Scenario: the session stopped on a prompt
- **WHEN** the session waits for a permission for more than 120 seconds
- **THEN** the owner gets one direct message; the same wait is not reported again
Test: `tests/test_activity.py`

### Requirement: Bridge heartbeat
The bridge SHALL write a heartbeat at least once a minute into a place the edge can read without the owner's machine: the
preference `aimost_heartbeat/state` of each role bot, written with that bot's own token (a bot may not patch its own user
props, but may write its own preferences; the edge's admin bot reads them, other people cannot), a JSON value with `seen`
— time, `state` — running / idle / waiting / not running, `role`, unread count, last turn time, `hours` — open, next opening,
exception end — and `tz`, the owner's UTC offset. A missing heartbeat MUST NOT change the bots' visible status by itself; the
edge interprets its age.

#### Scenario: the machine goes to sleep
- **WHEN** the bridge stops at 14:00
- **THEN** `seen` stays 14:00; the edge reports "bridge offline since 14:00" from 14:03 on
Test: `test_commands.StatusWho`, `test_commands.Heartbeat`, `test_link.Real.test_heartbeat`, `test_edge_it.RealEdge.test_slash_commands_through_mattermost`

### Requirement: Receipts by reactions
The addressee's bot SHALL put 📬 when the bridge put the post into the inbox, 👀 when the session read it, ⚠️ — not
delivered. A failing receipt MUST NOT break delivery.

#### Scenario: a post delivered and read
- **WHEN** the post is in the inbox, and the session has read it
- **THEN** the post has 📬 and 👀 from the addressee's bot
Oracle: `chat-link-multibot.test.sh`. Test: `tests/test_link.py` (Real.test_dm_mention_thread_and_receipt,
Real.test_cli_mode_receipt_and_read_receipt)

### Requirement: One bot per role
Every role SHALL have its own bot and SHALL post with its token: a person's bot is `<OWNER>-<role>` or a short prefix of the
person's choice, shared bots have no prefix; without `OWNER`, `aimost bot add` refuses. Posting for a role with another
bot's token or through a webhook with a substituted name MUST NOT happen.

#### Scenario: the role's bot is deactivated
- **WHEN** `aimost bot add` for a role whose bot is deactivated
- **THEN** the bot is enabled, the token is new and written to a file, not printed; without an admin token — a `bot-enable`
  request to the edge (admin spec)
Test: `tests/test_botadmin.py`, `tests/test_admin.py` (Requester.test_bot_add_without_an_admin_token_asks)

### Requirement: Bots for other people are created by a chat admin
Bots for other people SHALL be created by a chat admin (`aimost bot add --owner <login>`, description required): the bot is
assigned to that person, no token is issued by the admin — the owner takes one with `/bot-token <bot>` (commands spec) —
and the admin's own connection is untouched. An `--owner` that is a bot or does not exist (exit code 6), silently moving
a bot owned by someone else (exit code 7), self-service accounts, and turning a person's account into a bot (exit code 4)
MUST NOT happen.

#### Scenario: a person's login instead of a bot name
- **WHEN** the admin creates a bot with a name taken by a person's account
- **THEN** refused, exit code 4
Test: `tests/test_botadmin.py`

### Requirement: The agent directory is built from bot profiles
The agent directory SHALL be built from bot profile descriptions (deleted bots excluded) and published as a pinned post
edited in place; a hand-kept list of agents MUST NOT exist.

#### Scenario: nothing changed
- **WHEN** the directory is published, and no profile changed
- **THEN** nothing is written
Test: `tests/test_agents.py`

### Requirement: Hours are visible in the bot's status
Outside a role's hours its bot's status SHALL be 🌙 "until <next opening>", during an exception — 🔓 "no schedule until <end>".
🔨 and ✋ SHALL stay above both. The bridge SHALL rewrite the status once after it was offline, whatever its cache says (the
edge may have set it meanwhile).

#### Scenario: evening
- **WHEN** review has `HOURS=mon-fri 10-19`, no turn runs, it is Friday 20:00
- **THEN** @owner-review shows 🌙 "until Mon 10:00"
NEW. Test: `tests/test_activity.py`

### Requirement: Offline is visible to everyone
When a bot's heartbeat is older than 3 minutes the edge SHALL set the bot's status — 🌙 "until <time>" if the last heartbeat
said the hours are closed until later, else ⚫ "bridge offline since <time>" (the owner's local time) — and SHALL answer a
person who writes to the bot (direct message, mention, a reply in the bot's thread) with one ephemeral post naming the
same. The post MUST still reach the inbox when the bridge is back. The edge MUST NOT touch a status it did not set.

#### Scenario: the laptop is off
- **WHEN** the owner's laptop is off since 18:40, and a colleague writes to @owner-deployer in a direct message
- **THEN** the bot shows ⚫ "bridge offline since 18:40"; the colleague sees an ephemeral "@owner's bridge is offline since
  18:40 — the post will arrive when the machine is back"; after the laptop is on, the post is in the deployer inbox and the
  status is the bridge's again
NEW. Test: `tests/test_edge.py` (Offline), `tests/test_edge_it.py`

#### Scenario: the laptop is off at night
- **WHEN** the same at 23:00, and the last heartbeat said the hours open at 10:00
- **THEN** 🌙 "until 10:00" and the ephemeral "outside working hours — the role answers from 10:00"
NEW. Test: `tests/test_edge.py` (Offline)

### Requirement: The owner retires a role's bot
`aimost bot rm <role>` SHALL retire the role's bot. With an admin token the CLI SHALL revoke the bot's live tokens and
disable the bot (the server's delete; the account and its posts stay) and clean the local state: the token file removed,
the role removed from the connection's `SESSIONS`, the bridge restarted. Without an admin token the CLI SHALL send a
`bot-delete` request of the admin plugin (admin spec) and say that after the press `aimost bot rm <role> --forget` does
the local cleanup; `--forget` SHALL clean the local state without touching the chat and SHALL be safe to run twice. An
already disabled bot SHALL count as retired (the command succeeds, local state is cleaned). The role's inbox, wake list,
owned channels and the bot's posts SHALL stay. A name taken by a person's account (exit code 4) and a bot owned by
someone else (exit code 7) MUST NOT be retired silently.

#### Scenario: retire with an admin token
- **WHEN** the owner runs `aimost bot rm deploy` and holds an admin token
- **THEN** the bot @owner-deploy is disabled with its tokens revoked, the token file is gone, `deploy` is no longer in
  `SESSIONS`; a second run succeeds too and says the bot is already retired (if the chat stops listing the name entirely,
  the run is a local no-op)
NEW. Test: `tests/test_botadmin.py` (Rm), `tests/test_botadmin.py` (Real, on the disposable Mattermost)

#### Scenario: retire through the admin plugin
- **WHEN** the owner runs `aimost bot rm deploy` without an admin token
- **THEN** a `bot-delete` request in the admin log channel and the hint to run `aimost bot rm deploy --forget` after the
  press; `--forget` removes the token file and the `SESSIONS` line
NEW. Test: `tests/test_admin.py` (Requester.test_bot_rm_asks)

### Requirement: A session waiting for a permission is visible to the owner
A session stopped on a permission prompt SHALL be shown as a separate state ✋, and after 120 s — with one direct message
to the owner (repeated at most every 30 minutes). The notice SHALL name the reason the bridge itself knows, most
specific first: an unconsumed `aimost confirm` record of the role within its TTL — the notice names **that action** as
what waits for the owner's approval; failing that, a current turn started by another session's message or by an inbox
wake-up — the notice says it waits **on a message from another session** (naming the sender when the transcript says
it); failing that the CLI's own report — with `permission` in it the transcript's last tool call may be added as a
detail, otherwise the report's text; failing all, "a person". The transcript's last tool call MUST NOT be presented as
the reason when the bridge holds something more specific, and the hint line SHALL point where that reason is answered
(the chat for a confirmation, the session's inbox for a message). A waiting session MUST NOT be shown as "not running";
the notice MUST NOT go to a shared channel.

#### Scenario: the session stopped on a prompt
- **WHEN** the session waits for a permission for more than 120 seconds
- **THEN** the owner gets one direct message; the same wait is not reported again
Test: `tests/test_activity.py`

#### Scenario: a confirmation is what waits
- **WHEN** the session has an unconsumed confirmation of the action "merge repo!9" and waits, and its transcript's
  last tool call is "Bash: check the schedule"
- **THEN** the notice says it waits for the owner's approval of `merge repo!9`, does not mention "check the schedule",
  and points to the chat for the buttons
NEW. Test: `tests/test_activity.py` (Real.test_waiting_notify_names_the_bridge_reason)

#### Scenario: a message of another session is what waits
- **WHEN** the session's current turn was started by a message of another session, the bridge holds no confirmation of
  it, and the CLI reports "permission"
- **THEN** the notice says it waits on a message from another session and names the sender; the last tool call is not
  blamed
NEW. Test: `tests/test_activity.py` (Real.test_waiting_notify_names_the_bridge_reason)

### Requirement: A retire names the owner's own copies
A retire executed where the owner's local state is not (on the chat server host, in the edge container) cleans nothing
there. When `aimost bot rm <role>` retires the bot and finds nothing to clean locally (no token file, the role not in
`SESSIONS`), its result SHALL name the trap: the owner's machine keeps its own token file and `SESSIONS` line, and says
how to remove them there (`aimost bot rm <role> --forget`). When the local state was cleaned, the result stays as is.

#### Scenario: retired from the edge host
- **WHEN** an operator with an admin token runs `aimost bot rm deploy` on a machine that has no local state for the role
- **THEN** the bot is retired on the chat and the result adds that the owner's own copies may remain and `--forget` on
  the owner's machine removes them
NEW. Test: `tests/test_botadmin.py` (Rm)
