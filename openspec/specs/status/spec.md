# status Specification

## Purpose
From the chat one can see that an agent is alive and what it is doing: whether a message arrived, was read, whether a turn is running, whether the session waits for a permission.
Everything is set by the bridge, hooks and dispatcher; the session does nothing for it.

## Requirements

### Requirement: Alive and busy is visible
In a chat-started turn the bridge SHALL show "typing…" in the thread, a progress post — only in a direct message, the bot's state — as the user status and reactions 🔨/✋/✅ on the post that started the turn.
The bridge MUST NOT change the bot's avatar.
Progress posts MUST NOT appear in channel threads; turn reactions MUST NOT be removed.

#### Scenario: a long turn from a direct message
- **WHEN** the owner wrote in a direct message, and the turn lasts more than 20 seconds
- **THEN** a progress post with the latest steps, at the end — the outcome
Test: `tests/test_activity.py`

### Requirement: A role served by a service
A role may be answered by a background service instead of a Claude Code session: a line `<role> systemd <unit>` or `<role> launchd <label>` in `<config>/services` (`AIMOST_SERVICES`).
Its bot's status SHALL follow the service — active: no status (idle), not active: ⚫ "not running" — and so SHALL the bridge heartbeat.
The dispatcher MUST NOT wake such a role nor tell the owner "nobody to wake": the service reads the role's inbox itself.

#### Scenario: a chat bot answered by a unit
- **WHEN** `<config>/services` has `argus systemd argus-chat.service`, the unit is active, and no Claude session is named argus
- **THEN** the bot @argus has no custom status; an unread event of argus wakes nobody and posts nothing to the owner
NEW. Test: `tests/test_activity.py` (Offline.test_role_served_by_a_service), `tests/test_dispatch.py` (Wake.test_role_served_by_a_service_is_not_woken)

### Requirement: Bridge heartbeat
The bridge SHALL write a heartbeat at least once a minute into a place the edge can read without the owner's machine: the preference `aimost_heartbeat/state` of each role bot, written with that bot's own token (a bot may not patch its own user props, but may write its own preferences; the edge's admin bot reads them, other people cannot), a JSON value with `seen` — time, `state` — running / idle / waiting / not running, `role`, unread count, last turn time, `hours` — open, next opening, exception end — and `tz`, the owner's UTC offset.
A missing heartbeat MUST NOT change the bots' visible status by itself; the edge interprets its age.

#### Scenario: the machine goes to sleep
- **WHEN** the bridge stops at 14:00
- **THEN** `seen` stays 14:00; the edge reports "bridge offline since 14:00" from 14:03 on
Test: `test_commands.StatusWho`, `test_commands.Heartbeat`, `test_link.Real.test_heartbeat`, `test_edge_it.RealEdge.test_slash_commands_through_mattermost`

### Requirement: Receipts by reactions
The addressee's bot SHALL put 📬 when the bridge put the post into the inbox, 👀 when the session read it, ⚠️ — not delivered.
A failing receipt MUST NOT break delivery.

#### Scenario: a post delivered and read
- **WHEN** the post is in the inbox, and the session has read it
- **THEN** the post has 📬 and 👀 from the addressee's bot
Oracle: `chat-link-multibot.test.sh`. Test: `tests/test_link.py` (Real.test_dm_mention_thread_and_receipt, Real.test_cli_mode_receipt_and_read_receipt)

### Requirement: One bot per role
Every role SHALL have its own bot and SHALL post with its token: a person's bot is `<OWNER>-<role>` or a short prefix of the person's choice, shared bots have no prefix; without `OWNER`, `aimost bot add` refuses.
Posting for a role with another bot's token or through a webhook with a substituted name MUST NOT happen.

#### Scenario: the role's bot is deactivated
- **WHEN** `aimost bot add` for a role whose bot is deactivated
- **THEN** the bot is enabled, the token is new and written to a file, not printed; without an admin token — a `bot-enable` request to the edge (admin spec)
Test: `tests/test_botadmin.py`, `tests/test_admin.py` (Requester.test_bot_add_without_an_admin_token_asks)

### Requirement: Bots for other people are created by a chat admin
Bots for other people SHALL be created by a chat admin (`aimost bot add --owner <login>`, description required): the bot is assigned to that person, no token is issued by the admin — the bot owner takes one with `/bot-token <bot>` (commands spec) — and the admin's own connection is untouched.
An `--owner` that is a bot or does not exist (exit code 6), silently moving a bot owned by someone else (exit code 7), self-service accounts, and turning a person's account into a bot (exit code 4) MUST NOT happen.

#### Scenario: a person's login instead of a bot name
- **WHEN** the admin creates a bot with a name taken by a person's account
- **THEN** refused, exit code 4
Test: `tests/test_botadmin.py`

### Requirement: The agent directory is built from bot profiles
The agent directory SHALL be built from *[bot](../../../docs/glossary.md#bot)* profile descriptions (deleted and disabled *bots* excluded) and published as one pinned post with the mark `<prefix>_agents`, edited in place; a hand-kept list of agents MUST NOT exist.
A directory SHALL be a pinned post with the mark written by the *[edge account](../../../docs/glossary.md#edge-account)* or by a *bot*; a person's post with the mark is not a directory and no publication touches it.
A publication SHALL look for the directory among the channel's pinned posts by its mark, whoever of those wrote it, and SHALL leave at most one pinned directory in the channel: the *edge* unpins the copies of *bots*, and a client refuses to add one next to another account's.
No publication SHALL choose a channel by itself: the channel is always one a setting or the caller names.

#### Scenario: nothing changed
- **WHEN** the directory is published, and no profile changed
- **THEN** nothing is written
Test: `tests/test_agents.py`

### Requirement: Hours are visible in the bot's status
Outside a role's hours its bot's status SHALL be 🌙 "until <next opening>", during an exception — 🔓 "no schedule until <end>".
🔨 and ✋ SHALL stay above both.
The bridge SHALL rewrite the status once after it was offline, whatever its cache says (the edge may have set it meanwhile).

#### Scenario: evening
- **WHEN** review has `HOURS=mon-fri 10-19`, no turn runs, it is Friday 20:00
- **THEN** @owner-review shows 🌙 "until Mon 10:00"
NEW. Test: `tests/test_activity.py`

### Requirement: Offline is visible to everyone
When a bot's heartbeat is older than 3 minutes the edge SHALL set the bot's status — 🌙 "until <time>" if the last heartbeat said the hours are closed until later, else ⚫ "bridge offline since <time>" (the owner's local time) — and SHALL answer a person who writes to the bot (direct message, mention, a reply in the bot's thread) with one ephemeral post naming the same.
The post MUST still reach the inbox when the bridge is back.
The edge MUST NOT touch a status it did not set.

#### Scenario: the laptop is off
- **WHEN** the owner's laptop is off since 18:40, and a colleague writes to @owner-deployer in a direct message
- **THEN** the bot shows ⚫ "bridge offline since 18:40"; the colleague sees an ephemeral "@owner's bridge is offline since 18:40 — the post will arrive when the machine is back"; after the laptop is on, the post is in the deployer inbox and the status is the bridge's again
NEW. Test: `tests/test_edge.py` (Offline), `tests/test_edge_it.py`

#### Scenario: the laptop is off at night
- **WHEN** the same at 23:00, and the last heartbeat said the hours open at 10:00
- **THEN** 🌙 "until 10:00" and the ephemeral "outside working hours — the role answers from 10:00"
NEW. Test: `tests/test_edge.py` (Offline)

### Requirement: The owner retires a role's bot
`aimost bot rm <role>` SHALL retire the role's bot.
With an admin token the CLI SHALL revoke the bot's live tokens and disable the bot (the server's delete; the account and its posts stay) and clean the local state: the token file removed, the role removed from the connection's `SESSIONS`, the bridge restarted.
Without an admin token the CLI SHALL send a `bot-delete` request of the admin plugin (admin spec) and say that after the press `aimost bot rm <role> --forget` does the local cleanup; `--forget` SHALL clean the local state without touching the chat and SHALL be safe to run twice.
An already disabled bot SHALL count as retired (the command succeeds, local state is cleaned).
The role's inbox, wake list, owned channels and the bot's posts SHALL stay.
A name taken by a person's account (exit code 4) and a bot owned by someone else (exit code 7) MUST NOT be retired silently.

#### Scenario: retire with an admin token
- **WHEN** the owner runs `aimost bot rm deploy` and holds an admin token
- **THEN** the bot @owner-deploy is disabled with its tokens revoked, the token file is gone, `deploy` is no longer in `SESSIONS`; a second run succeeds too and says the bot is already retired (if the chat stops listing the name entirely, the run is a local no-op)
NEW. Test: `tests/test_botadmin.py` (Rm), `tests/test_botadmin.py` (Real, on the disposable Mattermost)

#### Scenario: retire through the admin plugin
- **WHEN** the owner runs `aimost bot rm deploy` without an admin token
- **THEN** a `bot-delete` request in the admin log channel and the hint to run `aimost bot rm deploy --forget` after the press; `--forget` removes the token file and the `SESSIONS` line
NEW. Test: `tests/test_admin.py` (Requester.test_bot_rm_asks)

### Requirement: A session waiting for a permission is visible to the owner
A session stopped on a permission prompt SHALL be shown as a separate state ✋, and after 120 s — with one direct message to the owner (repeated at most every 30 minutes).
The notice SHALL name the reason the bridge itself knows, most specific first: an unconsumed `aimost confirm` record of the role within its TTL — the notice names **that action** as what waits for the owner's approval; failing that, a current turn started by another session's message or by an inbox wake-up — the notice says it waits **on a message from another session** (naming the sender when the transcript says it); failing that the CLI's own report — with `permission` in it the transcript's last tool call may be added as a detail, otherwise the report's text; failing all, "a person".
The transcript's last tool call MUST NOT be presented as the reason when the bridge holds something more specific, and the hint line SHALL point where that reason is answered (the chat for a confirmation, the session's inbox for a message).
A waiting session MUST NOT be shown as "not running"; the notice MUST NOT go to a shared channel.

#### Scenario: the session stopped on a prompt
- **WHEN** the session waits for a permission for more than 120 seconds
- **THEN** the owner gets one direct message; the same wait is not reported again
Test: `tests/test_activity.py`

#### Scenario: a confirmation is what waits
- **WHEN** the session has an unconsumed confirmation of the action "merge repo!9" and waits, and its transcript's last tool call is "Bash: check the schedule"
- **THEN** the notice says it waits for the owner's approval of `merge repo!9`, does not mention "check the schedule", and points to the chat for the buttons
NEW. Test: `tests/test_activity.py` (Real.test_waiting_notify_names_the_bridge_reason)

#### Scenario: a message of another session is what waits
- **WHEN** the session's current turn was started by a message of another session, the bridge holds no confirmation of it, and the CLI reports "permission"
- **THEN** the notice says it waits on a message from another session and names the sender; the last tool call is not blamed
NEW. Test: `tests/test_activity.py` (Real.test_waiting_notify_names_the_bridge_reason)

### Requirement: A retire names the owner's own copies
A retire executed where the owner's local state is not (on the chat server host, in the edge container) cleans nothing there.
When `aimost bot rm <role>` retires the bot and finds nothing to clean locally (no token file, the role not in `SESSIONS`), its result SHALL name the trap: the owner's machine keeps its own token file and `SESSIONS` line, and says how to remove them there (`aimost bot rm <role> --forget`).
When the local state was cleaned, the result stays as is.

#### Scenario: retired from the edge host
- **WHEN** an operator with an admin token runs `aimost bot rm deploy` on a machine that has no local state for the role
- **THEN** the bot is retired on the chat and the result adds that the owner's own copies may remain and `--forget` on the owner's machine removes them
NEW. Test: `tests/test_botadmin.py` (Rm)

### Requirement: `aimost trace` tells the story of a message or of a role
`aimost trace <role|post-id|thread-id> [--since <when>]` SHALL print, from the [decision log](../../../docs/glossary.md#decision-log) and the role's inbox files, either the story of one post or thread across every role it reached — in time order, one line per decision, each with its reason code — or the recent decisions of one role preceded by the role's present state (mode and its source, unread count, last event, last wake).
The last line SHALL be one sentence that answers "why was it not woken / not delivered" from the newest fact: `delivered and read`, `read` where only the cursor proves it, `held until the hours open`, `not delivered: <reason>`, `not woken: <reason>`, `woken at <time>, not read`, `woken at <time>, waiting for the check` (the check has not run yet), `waiting for the next dispatcher pass`, or `unread; the log has no wake or skip record for it (it may predate the log)` (an older unread event the log says nothing about); a reason of `mode-cli` SHALL name the mode's source and the command that changes it (`aimost inbox mode <role> chat`).
An argument that is both a role name and an id present in the log MUST be refused as ambiguous until `--as role|id` is given.
The command MUST NOT write anything, MUST show no message body beyond the recorded preview, and exits 0 when it found something, 1 when it found nothing (saying whether the log is off, empty or has no such id), 2 on a usage error.

#### Scenario: a post sat unread because the role is in cli mode
- **WHEN** the owner runs `aimost trace <post-id>` for a post that reached a `cli` role
- **THEN** the story lists `routed`, `event-written` and `wake-skipped` with `mode-cli`, and the last line says the role was not woken because its mode is `cli`, since when, and how to change it
Test: `tests/test_trace_cli.py` (Story.test_cli_role_one_line_why)

#### Scenario: a post that reached nobody
- **WHEN** the post is in a thread of a channel no role owns, or mentions a name nobody has
- **THEN** the last line says `not delivered` with the reason code of the record, and no wake is mentioned
Test: `tests/test_trace_cli.py` (Story.test_not_delivered_names_the_code)

#### Scenario: the recent decisions of a role
- **WHEN** the owner runs `aimost trace alice --since 2h`
- **THEN** the role's mode, unread count, last event and last wake come first, then every decision of the last two hours that concerned the role
Test: `tests/test_trace_cli.py` (RoleView)

#### Scenario: a post read before the log existed
- **WHEN** the post's event has a line number at or below the role's cursor and no record names it
- **THEN** the last line says `read (the cursor is past it, no record)`
Test: `tests/test_trace_cli.py` (Story.test_read_without_a_record)

### Requirement: `aimost web` is a read-only viewer on the loopback address
`aimost web` SHALL serve a read-only viewer built on the standard library alone, bound to a loopback address only — 127.0.0.1 by default, a non-loopback `--bind` refused with exit 2 — answering `GET` and `HEAD` and nothing else, and refusing a request whose `Host` header is not the bound loopback name and port.
The viewer MUST NOT write to the state directory, the connection files or the chat, MUST NOT run a command taken from a request, and MUST NOT send a cross-origin header; its pages SHALL carry no script and load no remote resource.

#### Scenario: another address
- **WHEN** the owner starts `aimost web --bind 0.0.0.0`
- **THEN** it refuses with exit 2 and serves nothing
Test: `tests/test_web.py` (Bind)

#### Scenario: a rebound name
- **WHEN** a request reaches the loopback port with `Host: evil.example`
- **THEN** the answer is 403 with no page
Test: `tests/test_web.py` (Host)

#### Scenario: a write verb
- **WHEN** a client sends `POST`, `PUT` or `DELETE`
- **THEN** the answer is 405, and the state directory is unchanged
Test: `tests/test_web.py` (Methods)

### Requirement: The viewer shows roles, decisions and the services' logs
The viewer SHALL have a roles page — one row per role with its mode and the mode's source, unread count, last event, last wake with how it ended (`waiting for the check` until the check has run) and whether the session is live (`unknown` when the liveness query does not answer) — a timeline page of the decision log with filters by role, reason code, post id, thread id, time and a word, a story page that shows what `aimost trace` shows for one id, and a logs page with the tail of the bridge's service logs: the journal of the two core units, by fixed unit names, and the dispatcher's own log file.
Every value on a page SHALL be redacted as the decision log is and escaped as text, whatever its source; a page view MUST NOT create or touch any file of the state directory.

#### Scenario: the roles table
- **WHEN** the owner opens the roles page, and one role is in `cli` mode with three unread events
- **THEN** its row shows `cli`, the label's source, `3`, the time of its last event and of its last wake, and the live column
Test: `tests/test_web.py` (Roles)

#### Scenario: a hostile preview
- **WHEN** a recorded preview holds `<script>` and an email address
- **THEN** the page shows the text escaped and the address redacted
Test: `tests/test_web.py` (Escaping)

#### Scenario: the logs page without a journal
- **WHEN** the machine has no `journalctl`
- **THEN** the logs page shows the dispatcher's log file and says the journal is not available
Test: `tests/test_web.py` (Logs)

#### Scenario: a page view changes nothing
- **WHEN** every page is opened once
- **THEN** no file in the state directory is created, written or touched
Test: `tests/test_web.py` (NoWrites)

### Requirement: The owner renames a role's bot in place
`aimost bot rename <old> <new>` SHALL rename the role's own bot on the server without creating a new one — the same user id, tokens, posts, threads, channels and bot owner (admin spec, "Renaming a bot keeps its account") — and move the role's local state from `<old>` to `<new>`; both logins SHALL be built by the rule of `aimost bot add` with the same `--shared` and `--prefix`, so the new login keeps the old one's prefix; the one form that removes the prefix is `--drop-prefix` (requirement "The owner drops a role bot's prefix in place").
The one exception is the prefix rename `aimost bot rename --all <old prefix> <new prefix>` (requirement "The owner moves all their bots to a new prefix in one operation"): it changes the prefix and keeps each role's part, and only for every bot of the owner under the old prefix at once; the single form never changes a prefix and, with `--drop-prefix`, only removes it.
Without `--apply` it SHALL print the plan — both logins, the server step, each local item with "present" or "not there", the role's open questions and unconsumed confirmations by count with the advice to settle them first, and the residue — and write nothing and send nothing.
With `--apply` and an admin token the CLI SHALL patch the bot and check by reading again that the new login answers with the same id and the old one answers 404, then move the local state; with `--apply` and no admin token it SHALL send a `bot-rename` request of the admin plugin (admin spec) and say that after the press `aimost bot rename <old> <new> --local --apply` moves the local state.
`--local` SHALL touch nothing on the server and SHALL be refused unless the role's own token answers `GET /users/me` with the new login, and when the chat cannot be asked.
The rename MUST NOT happen, before any write, for: a name outside the role rule or a bot login outside the server's username rule, or the same name (exit code 2); an old login that is a person's account (exit code 4); a bot owned by someone else (exit code 7); a live session named `<old>` or `<new>` in the [bridge](../../../docs/glossary.md#bridge)'s live-session view, an active `services` unit of the role, or a view that does not answer (exit code 8, naming what to end first); a new login any user or bot holds, or local state under the new name that no unfinished rename explains (exit code 9, naming it); an old bot that is not in the chat or is disabled while no unfinished rename of it is recorded (exit code 10).
The result SHALL end with the manual residue, each with its exact command: give the role's session the new name (`/rename <new>` in the resumed session, or `claude -n <new>`), the lines naming the role in the routes file and in `<config>/services`, pattern entries of the connection file, a bot description that names the old role, the edge's settings that name the old login, and `aimost agents publish` for the directory; executed on a machine without the role's local state, it SHALL name `--local --apply` on the [owner](../../../docs/glossary.md#owner)'s machine. Test: `tests/test_botadmin.py` (Rename), `tests/test_admin.py` (Requester.test_bot_rename_asks)

#### Scenario: the plan first
- **WHEN** the owner runs `aimost bot rename ext-ai ai-delegate` with no `--apply`
- **THEN** the plan names @owner-ext-ai → @owner-ai-delegate, each local item with its state, "open questions: 1 — answers to them go to the old name, settle them first", and the residue; no file changed, no request posted, no API write sent
Test: `tests/test_botadmin.py` (Rename.test_plan_writes_nothing)

#### Scenario: rename with an admin token
- **WHEN** the owner runs `aimost bot rename ext-ai ai-delegate --apply` and holds an admin token
- **THEN** `GET /users/{id}` answers `owner-ai-delegate` with the old id, the token file is `bots/<connection>/ai-delegate` and answers `GET /users/me`, `ai-delegate` stands in `SESSIONS` where `ext-ai` stood, every local item is under the new name, and the result ends with the residue
Test: `tests/test_botadmin.py` (Rename.test_with_admin_token), `tests/test_botadmin.py` (Real, on the disposable Mattermost)

#### Scenario: rename through the admin plugin
- **WHEN** the owner runs `aimost bot rename ext-ai ai-delegate --apply` without an admin token
- **THEN** a `bot-rename` request in the admin log channel and the hint to run `--local --apply` after the press; that command run before the press is refused because the role's token still answers `owner-ext-ai`, and run after it moves the local state
Test: `tests/test_admin.py` (Requester.test_bot_rename_asks), `tests/test_botadmin.py` (Rename.test_local_waits_for_the_server)

#### Scenario: refusals
- **WHEN** the new name is `ai_delegate!`, or equals the old one, or @owner-ai-delegate is a person's account, or the bot belongs to someone else, or the session named ext-ai is open, or `claude agents --json` does not answer
- **THEN** exit codes 2, 2, 9, 7, 8 and 8; nothing written on the server or on disk
Test: `tests/test_botadmin.py` (Rename.test_refusals)

### Requirement: A rename moves the role's local state in a fixed order and resumes
The local half of a rename SHALL, with the units `aimost-link.service` and `aimost-dispatch.service` that were active stopped for its duration and started again afterwards (also when a step fails), move in this order: the token file and the connection file's entries naming the role exactly (`SESSIONS`, `EXCLUDE`, `RELAY`, `ADMIN_BOT`, `CO_OWNERS`, `CONFIRMERS`, `HOURS`, `CHANNEL_OWNERS`, `BOT_SHARED`, `THREAD_ROUTE`, and the login in `BOT_SERVICE`), rewritten in place; the wake registry entry through `aimost wake show`, `add` and `rm`, the new entry added before the old one is removed; under the inbox directory `<old>.jsonl`, `.cursor`, `.mode`, `.mute`, `.follow`, `.held` and the role's keys in `wake-failures.json`; under the marks directory `<old>.chat`, `.peer`, `.owner-words`, `.owner-at` and the directory `<old>/`; under the state directory `activity/<old>.json` with its `name` field, the role's keys in `activity/status.json` and `activity/waiting.json`, `hours/<old>.json`, `asks/<old>.jsonl` and `link/<connection>.<old>.json`.
Entries of the connection file that are patterns SHALL be named, not rewritten; on a bridge without the registry writer the wake list SHALL be named, not touched.
A rename record under the state directory SHALL exist from before the first write until after the last, so a run stopped anywhere — the server renamed and nothing local moved included — finishes on the next run of the same command.
Each step SHALL check presence first and report "moved" or "not there"; a rerun that finds the record SHALL finish the rename and say what was moved and what was not there, and a rerun of a finished rename without its record SHALL be refused with exit 10 ("not in the chat") and write nothing, because the new role's own token proves nothing about connection entries and shared-file keys that name a role no longer on this machine.
An event log appended under the old name after the move SHALL be appended to the new one by the next run; any other old-name file found next to its new-name file SHALL be named and left.
Files of other roles and the keys of other roles in the shared files MUST NOT change. Test: `tests/test_botadmin.py` (RenameLocal)

#### Scenario: stopped after the server, run again
- **WHEN** the first run patched the bot and failed before moving the token file, and the owner runs the same command again
- **THEN** the second run reports the server step done ("@owner-ai-delegate already, same id"), moves every local item, starts the units it stopped and exits 0; a third run, the record gone, is refused with exit 10 and writes nothing
Test: `tests/test_botadmin.py` (RenameLocal.test_resume_and_twice)

#### Scenario: the units are stopped meanwhile
- **WHEN** the bridge and the dispatcher are active and a step of the local half fails
- **THEN** both were stopped before the first local move and are active again after the run
Test: `tests/test_botadmin.py` (RenameLocal.test_units_restarted_on_failure)

#### Scenario: a neighbour role is untouched
- **WHEN** roles ext-ai and review share the inbox, marks and activity directories and the `CONFIRMERS` key, and ext-ai is renamed
- **THEN** every file of review and its keys and entries are byte-identical before and after, and `CONFIRMERS=ext-ai:ann,review:bob` becomes `CONFIRMERS=ai-delegate:ann,review:bob`
Test: `tests/test_botadmin.py` (RenameLocal.test_neighbour_untouched)

#### Scenario: a stray old-name event
- **WHEN** after a finished rename another session appends an event to `ext-ai` and the owner runs the command again
- **THEN** the event is appended to `ai-delegate.jsonl` after its last line, `ext-ai.jsonl` is gone, and the cursor is unchanged
Test: `tests/test_botadmin.py` (RenameLocal.test_stray_event_merged)

### Requirement: The owner moves all their bots to a new prefix in one operation
When the owner's [bot prefix](../../../docs/glossary.md#bot-prefix) changes — their login changed on the server, or they claimed another prefix with `/bot prefix` — `aimost bot rename --all <old> <new> [--via C]` SHALL rename every bot of the batch from `<old>-<rest>` to `<new>-<rest>` by one operation; `--all` SHALL NOT go with `--shared` or `--prefix`.
The batch SHALL be every bot, enabled or disabled, the server lists with the owner as its owner (`GET /bots?include_deleted=true`) whose login starts with `<old>-`, except a login that starts with a longer prefix the owner also holds; it MUST NOT include a person's account, a bot of another owner even when its login starts with `<old>-`, or a shared bot (no prefix).
A disabled bot SHALL be renamed and stay disabled, and its pair SHALL carry the marker "disabled" in the dry run and the result.
The owner SHALL be the person the connection's `OWNER` names; when `OWNER` no longer answers on the server (the login change), the person `<new>` names, and the batch is still only the bots the server lists with that person's user id as their owner.
`<new>` SHALL be the owner's current login, or a prefix the owner holds or last claimed (admin spec, the prefix check of `bot-prefix-rename`); with an admin token the CLI SHALL refuse a `<new>` that is another person's login or under which a live bot of another owner exists.
Without `--apply` it SHALL print the dry run — every `@<old>-<rest> → @<new>-<rest>` pair, a disabled bot's pair marked "disabled", the bots that stay and why, every target login already held with its holder, the local items per role and the residue — and write and send nothing.
Validation SHALL be all or nothing: an invalid target login, a target held by any user or bot other than the same bot, an empty batch, or a live session of a role whose name changes SHALL refuse the whole batch before any write, with the exit codes of the single form (2, 9, 10, 8), and 7 for a `<new>` that is someone else's.
With `--apply` the CLI SHALL write the batch record `<state>/rename/prefix-<old>.json` (the pairs with bot ids) before the first write, rename on the server pair by pair in the order of the old logins, each patched and read back as in the single form, and only after the last pair run one local half; with no admin token it SHALL send one `bot-prefix-rename` request (admin spec) and say that after the press `aimost bot rename --all <old> <new> --local --apply` moves the local state, refused while any role's own token still answers its old login.
A rerun of the same command SHALL take its pairs from the record, recognise a pair whose bot already answers the new login with the same id as renamed earlier, rename the rest and finish the local half; the record SHALL be removed after the last step, and a finished batch rerun SHALL be a no-op that says so.
Every run with `--apply`, `--local` included, SHALL hold one lock per old prefix on the machine; a second run SHALL be refused with exit 1 and write nothing.
The local half SHALL be the one of "A rename moves the role's local state in a fixed order and resumes", run once with the units stopped once: a role whose name starts with `<old>-` (named with its prefix) SHALL be renamed to `<new>-<rest>` by it, a role whose name carries no prefix SHALL keep its name and its files; in the connection file the logins in `BOT_SERVICE`, the `<old>:` entries of `BOT_OWNERS`, and `OWNER` when it is `<old>` and no longer answers SHALL be rewritten to `<new>`.
The result SHALL list per role what its running session needs: nothing for a role whose name stayed (it posts with the same token, and the bridge restart gives it the new login), and the residue of the single form for a role whose name changed.
After the last pair the old prefix SHALL be free at once, with no hold period.
The reverse is the batch `aimost bot rename --all <new> <old>`, accepted once `<old>` is the owner's again (their login, or claimed again with `/bot prefix <old>`). Test: `tests/test_botadmin.py` (RenameAll)

#### Scenario: the dry run lists every pair
- **WHEN** ann holds `ep` and claimed `pn`, owns @ep-review, @ep-deploy and a disabled @ep-old, bob owns @ep-x, and ann runs `aimost bot rename --all ep pn`
- **THEN** the dry run lists @ep-deploy → @pn-deploy, @ep-old → @pn-old marked "disabled" and @ep-review → @pn-review, @ep-x as not hers and staying, the local items of roles review and deploy (names unchanged, nothing to move) and the residue; no file changed, no request posted, no API write sent
Test: `tests/test_botadmin.py` (RenameAll.test_dry_run_lists_every_pair)

#### Scenario: a disabled bot is renamed and stays disabled
- **WHEN** ann owns @ep-review and a disabled @ep-old and runs `aimost bot rename --all ep pn --apply` with an admin token
- **THEN** the bots are read with `include_deleted=true`; @ep-old becomes @pn-old with the same id and is still disabled, the result marks it "disabled", and `GET /users/username/ep-old` answers 404
Test: `tests/test_botadmin.py` (RenameAll.test_disabled_bot_included)

#### Scenario: one taken target refuses the batch
- **WHEN** a person already holds the login @pn-review and ann runs `aimost bot rename --all ep pn --apply`
- **THEN** exit code 9 naming @pn-review and its holder; @ep-deploy is not renamed either, no batch record is written, nothing changed on disk
Test: `tests/test_botadmin.py` (RenameAll.test_one_taken_target_refuses_all)

#### Scenario: stopped midway, run again
- **WHEN** the first `--apply` renamed @ep-deploy and failed on @ep-review, and ann runs the same command again
- **THEN** the second run reports @pn-deploy as renamed earlier (same id), renames @ep-review, runs the local half once and exits 0; a third run says the batch is finished and exits 0
Test: `tests/test_botadmin.py` (RenameAll.test_resume_after_partial)

#### Scenario: the owner's login changed
- **WHEN** the server renamed the person ann to anna, the connection still says `OWNER=ann` and `BOT_OWNERS=ann:ann`, and the owner runs `aimost bot rename --all ann anna --apply` with an admin token
- **THEN** @ann-review becomes @anna-review with the same id, the role review keeps its token file, the connection says `OWNER=anna` and `BOT_OWNERS=anna:anna`, and the result says for review "name unchanged — nothing to restart"
Test: `tests/test_botadmin.py` (RenameAll.test_login_change)

#### Scenario: a role named with its prefix
- **WHEN** the role `ep-review` (its token file `bots/<connection>/ep-review`) is in the batch and its session is live
- **THEN** exit code 8 naming the session, nothing renamed; once the session ended, the run renames the bot and moves the role's local state to `pn-review` as the single rename does, and the result names `/rename pn-review` for its session
Test: `tests/test_botadmin.py` (RenameAll.test_role_named_with_prefix)

### Requirement: The bridge suggests the prefix rename after the owner's login changed
The [bridge](../../../docs/glossary.md#bridge) SHALL check, at its start and then once an hour per connection, whether the owner's login changed.
The owner id is the id `OWNER` answered the first time it named a person, remembered in `<state>/link/<connection>.owner.json`.
Without that memory the person `OWNER` answers as is the owner and is remembered from then on; the bots' owner as the admin token of this machine reads it (`GET /bots/{id}`) never takes the place away, so an earlier admin's ownership of the bots, or bots made before the account existed, do not make that admin the owner.
One stop remains: when the admin token's own holder made every bot named under `OWNER`, is another person than the one `OWNER` answers as, and that person's account is younger than the earliest of those bots (`create_at` of both), the bridge stops, naming `OWNER` and the one action that helps — set `OWNER` to the holder's login, or write the owner's id into the memory file.
Where `OWNER` answers nobody, the one id other than the admin token's holder that owns those bots is the owner; where there is none, the bridge stops as before.
Accepted: a stranger who took the stale login passes as the owner when there is no memory and the stop does not apply — no admin token on the machine, bots made by another account than the holder's, or a stranger older than the bots.
The login changed when `GET /users/{owner id}` answers a login other than `OWNER` — `OWNER` answering 404 or naming another person's id included.
When it changed, the bridge SHALL resolve the owner by that id, count only that id's words as the owner's, and serve as usual instead of stopping; when `OWNER` answers nobody and neither a memory nor the admin token names the owner it SHALL stop as before, naming `OWNER`.
It SHALL then post one card, to the owner alone, in the direct messages between the owner and the connection's service bot (`BOT_SERVICE`), or the first bot of the batch by login order when there is none: "Your login changed: `<old>` → `<new>`", the dry run of `aimost bot rename --all <old> <new>` (every pair, a disabled bot's pair marked "disabled", the bots that stay and why, every taken target with its holder, the roles whose names change), what stays, the command it stands for, and the buttons "✅ Rename" and "❌ Not now"; when the dry run refuses, the card SHALL say why and carry no rename button; the dry run refuses also on a machine with neither an admin token nor the admin role's bot (`ADMIN_BOT`, else `admin`), because the press's command could only stop at exit 2, and the card then names what is missing.
The card SHALL be posted once per change: a mark `<state>/prefix-suggest/<connection>.json` (`old`, `new`, the pairs with ids, the post id, the answer) keeps a restart and the hourly check from posting it again, "❌ Not now" ends the suggestion for that change, a new card comes only for a different `<new>`, none comes while a batch record of `<old>` exists, and the mark SHALL be removed when the batch finishes.
Nothing SHALL be renamed and nothing local SHALL move until the press; the press SHALL count only by the owner's id, not by co-owners or confirmers.
The press SHALL run the batch by the same path as `aimost bot rename --all <old> <new> --apply`, in a transient user unit so that it outlives the stop of the bridge's own unit: with an admin token it renames and moves the local state; without one it sends the one `bot-prefix-rename` request whose ✅ at the edge is the confirmation, and the result names `aimost bot rename --all <old> <new> --local --apply`.
The card's fingerprint SHALL bind the pairs and ids, so a press after the batch changed is refused and the card is replaced by one with the fresh dry run. Test: `tests/test_link.py` (PrefixSuggest)

#### Scenario: the login changed, one card
- **WHEN** the server renamed ann to anna, the connection says `OWNER=ann`, ann owns @ann-review and a disabled @ann-old, and the bridge starts
- **THEN** the bridge serves with the owner found by id instead of stopping, and one card in anna's direct messages with the service bot reads "Your login changed: `ann` → `anna`" and lists @ann-review → @anna-review and @ann-old → @anna-old marked "disabled", with "✅ Rename" and "❌ Not now"; no bot is patched, no request is posted and no local file moves
Test: `tests/test_link.py` (PrefixSuggest.test_login_change_one_card)

#### Scenario: an earlier admin made the bots
- **WHEN** the bots `ann-*` were made with another admin's token (ops), `OWNER=ann` still answers as a person older than the bots, nothing changed and there is no memory
- **THEN** ann is the owner and remembered, and no card "ann → ops" is posted
Test: `tests/test_link.py` (PrefixSuggestOwnerOfBots.test_an_earlier_admins_bots_do_not_take_the_owner_who_answers)

#### Scenario: bots made before the account existed
- **WHEN** an earlier admin (ops, not the token holder) made the bots `ann-*` before ann's account existed, `OWNER=ann` answers as a person younger than the bots, and there is no memory
- **THEN** ann is the owner and remembered, and no card "ann → ops" is posted
Test: `tests/test_link.py` (PrefixSuggestOwnerOfBots.test_bots_made_before_the_account_existed_do_not_take_the_owner_who_answers)

#### Scenario: a stranger took the old login
- **WHEN** the owner made the bots with their own admin token, the login changed `ann` → `anna`, a stranger took `ann` afterwards and there is no memory
- **THEN** the bridge stops naming `OWNER`, `OWNER=anna` and the memory file, and remembers nobody, because the stranger was made after the bots and the admin token's holder made them all
Test: `tests/test_link.py` (PrefixSuggestOwnerOfBots.test_a_person_made_after_the_bots_cannot_be_their_owner, test_the_stop_names_the_one_action_that_helps)

#### Scenario: the owner holds the admin token and a bot is older than the account
- **WHEN** the owner's own admin token made the bots, one of them is older than the owner's account, `OWNER` answers the owner, and there is no memory
- **THEN** the bridge starts with the owner remembered
Test: `tests/test_link.py` (PrefixSuggestOwnerOfBots.test_the_owner_with_their_own_admin_token_does_not_stop_when_a_bot_is_older_than_the_account)

#### Scenario: no admin token and no memory
- **WHEN** the machine holds only the roles' bots, there is no memory, and a stranger holds the login `OWNER` names
- **THEN** the person `OWNER` answers as is the owner, as before this change
Test: `tests/test_link.py` (PrefixSuggestBotToken.test_without_a_memory_and_an_admin_token_the_person_owner_answers_as_is_the_owner)

#### Scenario: no way to send the request
- **WHEN** the machine holds only the roles' bots, neither an admin token nor the admin role's bot, and the login changed
- **THEN** the card says "neither an admin token nor a bot of the admin role" and carries no button, and the hourly check does not post it again while the cause stands
Test: `tests/test_link.py` (PrefixSuggestBotToken.test_without_an_admin_token_and_an_admin_role_bot_the_card_has_no_button)

#### Scenario: no repeat
- **WHEN** the bridge restarts twice and the hourly check runs three times with the same change, and the owner then presses "❌ Not now"
- **THEN** exactly one card was posted, and none follows after "Not now"; a later rename of the person to annie brings one new card for `ann` → `annie`
Test: `tests/test_link.py` (PrefixSuggest.test_dedup)

#### Scenario: only the owner's press runs it
- **WHEN** a co-owner of the connection presses "✅ Rename", and then anna presses it
- **THEN** the co-owner's press changes nothing; anna's press starts `aimost bot rename --all ann anna --apply` in a transient user unit, which without an admin token posts one `bot-prefix-rename` request, and the direct messages name `--local --apply` for after the edge's ✅
Test: `tests/test_link.py` (PrefixSuggest.test_press_runs_the_batch)

#### Scenario: the batch changed before the press
- **WHEN** anna creates @ann-new between the card and her press
- **THEN** the press is refused, nothing is renamed, and the card is replaced by one that lists @ann-new → @anna-new too
Test: `tests/test_link.py` (PrefixSuggest.test_changed_before_press)

### Requirement: Status and the directory follow a rename
After a rename `/agent status <new>` SHALL answer for the bot under its new login, and the heartbeat SHALL name the new role from its first write after the bridge restart.
The agent directory SHALL carry the bot under its new login from its next publication on, with its description unchanged; the rename's result SHALL name `aimost agents publish`.
Buttons posted by the bot before the rename SHALL keep working: they are bound to its user id and owner, which a rename does not change. Test: `tests/test_commands.py` (StatusWho.test_renamed_bot), `tests/test_agents.py` (Table.test_renamed_bot), `tests/test_edge.py` (OwnerKeys.test_rename_keeps_buttons)

#### Scenario: after the rename
- **WHEN** @owner-ext-ai was renamed to @owner-ai-delegate and the owner calls `/agent status ai-delegate`
- **THEN** the answer is the bot's row under @owner-ai-delegate; the next `aimost agents publish` shows that login with the old description
Test: `tests/test_commands.py` (StatusWho.test_renamed_bot), `tests/test_agents.py` (Table.test_renamed_bot)

#### Scenario: a button from before the rename
- **WHEN** the owner presses a confirmation button the bot posted under its old login
- **THEN** the edge accepts it as before, without a new owner lookup failing
Test: `tests/test_edge.py` (OwnerKeys.test_rename_keeps_buttons)

### Requirement: The owner drops a role bot's prefix in place
`aimost bot rename <role> --drop-prefix [--prefix <p>] [--apply] [--local] [--via C]` SHALL rename the role's own bot from `<p>-<role>` to `<role>` — `<p>` being `--prefix`, else the connection's `OWNER` — with the same user id, tokens, posts, threads, channels and bot owner (admin spec, "Renaming a bot keeps its account"), and SHALL NOT change the role's name, its token file or its `SESSIONS` entry; it takes exactly one name, and `--shared`, `--all` and `--owner-id` with it are usage errors (exit code 2).
Without `--apply` it SHALL print the plan — both logins, the server step, the local step (the connection file's `BOT_SERVICE` login, "present" or "not there", and the restart of the bridge's units), what a drop changes for others (a mention of the old login reaches nobody; the directory shows the bot as "shared"; when it is the owner's last live bot under a claimed prefix, the prefix is released at once) and the residue — and write nothing and send nothing.
With `--apply` and an admin token the CLI SHALL write the rename record, patch the bot, read again that the bare login answers with the same id and the old one answers 404, then stop the active `aimost-link.service` and `aimost-dispatch.service`, rewrite the login in `BOT_SERVICE` where the connection file names it, start the units again (also when a step fails), and remove the record; with no admin token it SHALL send a `bot-rename` request with `drop_prefix` (admin spec) and say that after the press `aimost bot rename <role> --drop-prefix --local --apply` does the local half.
`--local` SHALL touch nothing on the server and SHALL be refused unless the role's own token answers `GET /users/me` with the bare login, and when the chat cannot be asked.
A live session of the role and an active `services` unit of the role MUST NOT refuse the drop, because the role's name, and every file keyed by it, does not change; until the units restarted the running bridge still routes a mention of the old login and not of the new one, and the result says so.
The drop MUST NOT happen, before any write, for: a role named with its prefix, which loses its name with it and is renamed by `aimost bot rename <role> <bare name> --shared` (exit code 2, naming that command); a bare login outside the server's username rule or a reserved one (exit code 2); a prefixed login that is a person's account (exit code 4); a bot owned by someone else (exit code 7); a bare login any user or bot holds (exit code 9, naming it); a prefixed bot that is not in the chat or is disabled while no unfinished drop of it is recorded, and a bot that already answers the bare login with no record of an unfinished drop — "already bare, nothing to drop" (exit code 10).
A rename of a role with an unfinished drop record SHALL be refused (exit code 9, naming the drop to finish first).
A rerun of the same command SHALL finish an unfinished drop from its record and say what was done; a rerun of a finished drop without its record is the "already bare" refusal and writes nothing.
The result SHALL end with the residue, each with its exact command: later `aimost bot rm` and `aimost bot rename` of this role need `--shared` to find the bot, `aimost agents publish` for the directory, the edge's settings that name the old login, a bot description that names the prefix, and `--local --apply` on the [owner](../../../docs/glossary.md#owner)'s machine when run where the role's state is not.
`aimost bot rm <role>` SHALL refuse, with exit code 2 naming the login and `--shared`, when the login by the prefix rule is not in the chat and the role's own token file answers another login; a token the chat refuses (401) says nothing. Test: `tests/test_botadmin.py` (DropNames, DropPrefix, Rm.test_refuses_a_stranded_bot), `tests/test_admin.py` (Requester.test_bot_drop_prefix_asks)

#### Scenario: the plan first
- **WHEN** the owner `ann` runs `aimost bot rename ai-most --drop-prefix` with no `--apply`
- **THEN** the plan names @ann-ai-most → @ai-most with the role `ai-most` unchanged, the `BOT_SERVICE` step and the restart of the units, the three consequences for others and the residue; no file changed, no request posted, no API write sent
Test: `tests/test_botadmin.py` (DropPrefix.test_plan_writes_nothing)

#### Scenario: a drop with an admin token and a live session
- **WHEN** the session `ai-most` is live and the owner runs `aimost bot rename ai-most --drop-prefix --apply` with an admin token
- **THEN** `GET /users/{id}` answers `ai-most` with the same id, the token file `bots/<connection>/ai-most` and the `SESSIONS` entry are untouched and the token answers `GET /users/me`, `BOT_SERVICE` names the bare login where it named the prefixed one, both units were stopped and are active again, and the exit code is 0
Test: `tests/test_botadmin.py` (DropPrefix.test_with_admin_token_and_a_live_session)

#### Scenario: a drop through the admin plugin
- **WHEN** the owner runs the same command without an admin token
- **THEN** one `bot-rename` request with `drop_prefix` goes to the admin log channel with the hint to run `--local --apply`; that command run before the press is refused because the token still answers `ann-ai-most`, and run after it restarts the units
Test: `tests/test_admin.py` (Requester.test_bot_drop_prefix_asks), `tests/test_botadmin.py` (DropPrefix.test_local_waits_for_the_server)

#### Scenario: stopped after the server, run again
- **WHEN** the first run patched the bot and failed before the units restarted, and the owner runs the same command again
- **THEN** the second run reports the server step done ("@ai-most already, same id"), finishes the local half, removes the record and exits 0; a third run is refused with exit 10 "already bare" and writes nothing
Test: `tests/test_botadmin.py` (DropPrefix.test_resume_and_twice)

#### Scenario: refusals
- **WHEN** the role is named `ann-ai-most`, or @ai-most is held by a person's account, or the bot belongs to someone else, or @ann-ai-most is not in the chat, or the bot already answers `ai-most`, or `--shared` goes with the flag
- **THEN** exit codes 2, 9, 7, 10, 10 and 2; nothing written on the server or on disk
Test: `tests/test_botadmin.py` (DropPrefix.test_refusals)

#### Scenario: a neighbour is untouched
- **WHEN** the roles `ai-most` and `review` share the connection file and the inbox directory, and `ai-most` drops its prefix
- **THEN** every file and every entry of `review` is byte-identical before and after
Test: `tests/test_botadmin.py` (DropPrefix.test_neighbour_untouched)

#### Scenario: rm finds a dropped bot
- **WHEN** the role `ai-most` dropped its prefix and the owner runs `aimost bot rm ai-most` without `--shared`
- **THEN** exit code 2 naming `@ai-most` and `--shared`; the token file and the `SESSIONS` entry stay and the bot is not retired
Test: `tests/test_botadmin.py` (Rm.test_refuses_a_stranded_bot)

### Requirement: The edge keeps the agent directory
When `EDGE_AGENTS_CHANNEL` names a channel by its id, the *[edge](../../../docs/glossary.md#edge)* SHALL keep the agent directory in it; empty, the default, the *edge* SHALL publish no directory.
The directory SHALL list the *bots* of that channel's team: the active members of the team that are *bots* (`GET /users?in_team=<team id>&active=true`, page by page, `is_bot` set), each with its description.
The *bot owner* of each SHALL be read from `GET /bots` (page by page, `user_id` → `owner_id`); `GET /bots` alone does not say which team a *bot* is in.
A failed publication SHALL be a log line, tried again on the next sweep, and SHALL NOT change the result of any action.

**Whose.** "Whose" SHALL be `@<login>` of the *[bot owner](../../../docs/glossary.md#bot-owner)* (`owner_id`), read from the server.
It SHALL be "shared" when the server records the *edge account* as its `owner_id`, or the *bot*'s login is listed in `EDGE_AGENTS_SHARED`.
The *bots* listed in `EDGE_AGENTS_SERVICE` SHALL be named apart as service *bots*, as a client's `BOT_SERVICE` names them.

**When.** The *edge* SHALL publish after the result of an executed `bot-create`, `bot-enable`, `bot-delete`, `bot-rename` or `bot-prefix-rename`, or of a rollback of one, when the result is `done` or `partial`.
It SHALL also publish on its sweep when its last publication is `EDGE_AGENTS_EVERY_H` hours old; the default SHALL be 6, and 0 SHALL publish only after *bot* actions.
A value that is not a non-negative number SHALL take the default with a log line naming the setting.

**One post.** The directory SHALL be the newest pinned post of the channel with the mark written by the *edge account*, edited in place.
Without one, the *edge* SHALL post and pin it, then delete every older marked post of its own and unpin every other pinned marked post written by a *bot*.
It SHALL NOT delete a post of another account, and SHALL leave a person's marked post alone.
Every post it deletes or unpins SHALL get a *[journal](../../../docs/glossary.md#journal)* line naming the post, its author and what was done.

#### Scenario: a bot is created
- **WHEN** `EDGE_AGENTS_CHANNEL` names `agents` and a *[confirmer](../../../docs/glossary.md#confirmer)* presses ✅ on a `bot-create` of `alice-review` that ends "done"
- **THEN** the directory in `agents` is edited in place and lists @alice-review as alice's, with its description; no second post appears
Test: `tests/test_agents.py` (EdgeDirectory.test_a_bot_action_republishes) — NEW, `tests/test_admin_it.py` (Directory.test_the_edge_keeps_the_directory) — NEW

#### Scenario: a colleague's bot
- **WHEN** `bob-notes` is owned by bob on the server and no client's `BOT_OWNERS` names bob's prefix
- **THEN** its row reads "@bob"; a *bot* owned by the *edge account* reads "shared"
Test: `tests/test_agents.py` (EdgeDirectory.test_whose_comes_from_the_server) — NEW

#### Scenario: two directories pinned by bots
- **WHEN** the *edge* first publishes in a channel where two *bots* each pinned a marked directory
- **THEN** the *edge*'s own directory is posted and pinned, both *bots*' posts are unpinned and stay, and the *journal* has a line for each
Test: `tests/test_agents.py` (EdgeDirectory.test_copies_are_unpinned_not_deleted) — NEW

#### Scenario: no channel set
- **WHEN** `EDGE_AGENTS_CHANNEL` is empty and a *bot* is created
- **THEN** no directory is posted, in `town-square` or anywhere
Test: `tests/test_agents.py` (EdgeDirectory.test_no_channel_no_directory) — NEW

#### Scenario: a profile changed
- **WHEN** a *bot*'s description changes in its profile, and the last publication is 6 hours old
- **THEN** the next sweep edits the directory in place
Test: `tests/test_agents.py` (EdgeDirectory.test_the_sweep_republishes) — NEW

### Requirement: `aimost agents publish` names its channel and never doubles
`aimost agents publish` SHALL take the channel from `--channel`, else from the connection's `AGENTS_CHANNEL`.
Without both it SHALL refuse with exit code 2 and the hint to pass `--channel` or set `AGENTS_CHANNEL`, and write nothing.

**Whose directory it is.** It SHALL look among the channel's pinned posts for the mark, whoever wrote it.
A directory of the *edge account* there SHALL be refused with exit code 2, "the *edge* keeps the directory in ~<channel>"; a directory of another account SHALL be refused with exit code 2, naming that account.
Only the client's own directory SHALL be edited, and without any directory it SHALL create one.
"Whose" on a client SHALL stay the connection's `BOT_OWNERS` rule, as `aimost agents table` shows it.

#### Scenario: no channel
- **WHEN** a session runs `aimost agents publish` with no `--channel` and no `AGENTS_CHANNEL`
- **THEN** exit code 2 with the hint; nothing is posted in `town-square`
Test: `tests/test_agents.py` (Publish.test_no_channel_is_refused) — NEW

#### Scenario: the edge keeps it
- **WHEN** a session publishes into the channel where the *edge*'s directory is pinned
- **THEN** exit code 2, "the *edge* keeps the directory in ~agents"; no post
Test: `tests/test_agents.py` (Publish.test_the_edges_directory_is_not_doubled) — NEW

#### Scenario: another bot's directory
- **WHEN** the session's *bot* is `bob-ops` and the pinned directory of the channel was written by `alice-ops`
- **THEN** exit code 2 naming @alice-ops; no second directory
Test: `tests/test_agents.py` (Publish.test_another_bots_directory_is_not_doubled) — NEW

#### Scenario: a directory pinned earlier
- **WHEN** a session that published into `town-square` before this change runs `aimost agents publish --channel town-square`
- **THEN** its own directory there is edited in place, as before
Test: `tests/test_agents.py` (Publish.test_its_own_directory_is_edited) — NEW
