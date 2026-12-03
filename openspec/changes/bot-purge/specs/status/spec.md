## ADDED Requirements

### Requirement: The owner purges a role's bot
`aimost bot rm <role> --purge` SHALL remove the role for good: the bot's server account and the role's local tails; the bot's posts stay or go as the server's permanent delete takes them (admin spec, "Purging a bot deletes its account for good").
Without `--apply` it SHALL print the plan — that the purge is irreversible, what is deleted on the server (with an admin token: the bot's team and channel memberships with counts and names, and the number of its posts read from the server with "deleted with the account" or "stay" as the admin spec says; without one: "memberships and posts — counted by the edge's dry run"), each local tail with "present" or "not there", the count of unread inbox events, what stays — and write nothing and send nothing.
With `--apply` and an admin token the CLI SHALL revoke the bot's live tokens, take the bot out of its teams and channels as the edge does (admin spec, "Retiring a bot takes it out of its teams and channels"), delete the account permanently — switching `ServiceSettings.EnableAPIUserDeletion` on only for that delete and back to the value it found, as the edge's toggle route does (admin spec, "A purge never leaves permanent user deletion on"), with the open switch kept in its state instead of a journal and healed before its next purge, and a restore that still fails ending the run with a nonzero exit code that names the setting — and check that it is gone by reading again, then remove the local tails; with `--apply` and no admin token it SHALL send a `bot-purge` request of the admin plugin (admin spec) and say that after the press `aimost bot rm <role> --purge --forget --apply` removes the local tails.
`--purge --forget` SHALL touch nothing on the server and SHALL refuse while the chat still lists the bot's login, and when the chat cannot be asked — with any working token of the connection, the purged role's own being the one that cannot answer.
A name taken by a person's account (exit code 4) and a bot owned by someone else (exit code 7) MUST NOT be purged.
While the role's session is live as the [bridge](../../../../../docs/glossary.md#bridge)'s live-session view sees it, while the role's `services` unit is active, or while that view does not answer, the purge SHALL be refused with exit code 8 before any write, naming the session or the unit to end first; a role whose harness cannot report liveness SHALL be named in the plan as "liveness unknown — close it yourself" and not refused.
A purge executed on a machine that holds no local state for the role SHALL name the trap as the retire does: the [owner](../../../../../docs/glossary.md#owner)'s machine keeps its own tails, removed there by `aimost bot rm <role> --purge --forget --apply`. Test: `tests/test_botadmin.py` (Purge, Purge.test_switch_restored, Purge.test_switch_heal), `tests/test_admin.py` (Requester.test_bot_rm_purge_asks) — NEW

#### Scenario: the plan first
- **WHEN** the owner runs `aimost bot rm deploy --purge` with no `--apply`
- **THEN** the plan says the purge is irreversible, names the account @owner-deploy as deleted, its memberships ("1 team, 4 channels" and their names), "Posts: 12 — deleted with the account" on a server that deletes them, each local tail with its state and the unread count; no file changed, no request posted, no API write sent
Test: `tests/test_botadmin.py` (Purge.test_dry_run_writes_nothing) — NEW

#### Scenario: purge with an admin token
- **WHEN** the owner runs `aimost bot rm deploy --purge --apply` and holds an admin token
- **THEN** the tokens are revoked, the bot is in no team and no channel, the account answers 404, the posts of @owner-deploy are gone or still in their channels exactly as the plan said, every local tail is gone; the result names `aimost agents publish` for the directory
Test: `tests/test_botadmin.py` (Purge.test_with_admin_token), `tests/test_botadmin.py` (Real, on the disposable Mattermost) — NEW

#### Scenario: the admin-token purge switches user deletion back
- **WHEN** the owner runs `aimost bot rm deploy --purge --apply` with an admin token on a server whose setting is `false`, and the delete answers 500; then runs it again after a crash left the switch on
- **THEN** the first run patches the setting back to `false`, re-reads it and exits naming the failed delete; the second run heals the open switch before its plan and says so
Test: `tests/test_botadmin.py` (Purge.test_switch_restored, Purge.test_switch_heal) — NEW

#### Scenario: purge through the admin plugin
- **WHEN** the owner runs `aimost bot rm deploy --purge --apply` without an admin token
- **THEN** a `bot-purge` request in the admin log channel and the hint to run `aimost bot rm deploy --purge --forget --apply` after the press; that command run before the press refuses because the chat still lists @owner-deploy, and run after it removes the local tails
Test: `tests/test_admin.py` (Requester.test_bot_rm_purge_asks), `tests/test_botadmin.py` (Purge.test_forget_waits_for_the_server) — NEW

#### Scenario: a live session
- **WHEN** the owner runs `aimost bot rm deploy --purge --apply` while the session named deploy is open, or while `claude agents --json` does not answer
- **THEN** exit code 8, the message names the session to end first, nothing written on the server or on disk
Test: `tests/test_botadmin.py` (Purge.test_live_role_refused) — NEW

### Requirement: A purge removes the role's local tails in a fixed order and resumes
The local half of a purge SHALL remove, in this order: the role's wake registry entry through `aimost wake rm <role>`; the token file and the role in the connection's `SESSIONS`, then a bridge restart; under the inbox directory `<role>.jsonl`, `.cursor`, `.lock`, `.mode`, `.mute`, `.follow`, `.held` and the role's keys in `wake-failures.json`; under the marks directory `<role>.chat`, `.peer`, `.owner-words`, `.owner-at` and the directory `<role>/`; under the state directory `activity/<role>.json`, the role's keys in `activity/status.json` and `activity/waiting.json`, `hours/<role>.json`, `asks/<role>.jsonl` and `link/<connection>.<role>.json`.
With an admin token the server half SHALL run after the wake entry and before the token file, so a failed server delete leaves a role that can still be retired or purged again.
Each step SHALL check presence first and report "removed" or "not there"; a second run SHALL succeed as a no-op that says so, and a run stopped midway SHALL resume at the first remaining step.
The role's line in `<config>/services`, its `HOURS` entry in the connection file and the state kept by plugins SHALL be named in the result and left untouched.
Files of other roles, the shared logs and the keys of other roles in the shared files MUST NOT change. Test: `tests/test_botadmin.py` (PurgeTails) — NEW

#### Scenario: stopped midway, run again
- **WHEN** the first run removed the wake entry, the token file and the `SESSIONS` line, then failed on the inbox directory, and the owner runs the same command again
- **THEN** the second run reports the first three as "not there", removes the rest and exits 0; a third run reports everything "not there" and exits 0
Test: `tests/test_botadmin.py` (PurgeTails.test_resume_and_twice) — NEW

#### Scenario: a neighbour role is untouched
- **WHEN** roles deploy and review share the inbox, marks and activity directories, and deploy is purged
- **THEN** every file of review and its keys in `status.json`, `waiting.json` and `wake-failures.json` are byte-identical before and after
Test: `tests/test_botadmin.py` (PurgeTails.test_neighbour_untouched) — NEW

### Requirement: A purged bot leaves status and the directory
After a purge `/agent who` and `/agent status` SHALL not list the bot, and `/agent status <role>` SHALL answer "No bot for role `<role>`.".
The agent directory SHALL not carry the bot from its next publication on; the purge's result SHALL name `aimost agents publish` because the pinned post is edited only then.
The edge SHALL set no offline status for the purged account. Test: `tests/test_commands.py` (StatusWho.test_purged_bot_absent), `tests/test_agents.py` (Table.test_purged_bot_absent) — NEW

#### Scenario: after the purge
- **WHEN** @owner-deploy was purged and the owner calls `/agent who`, then `/agent status deploy`
- **THEN** the list has no row for it, the second answer is "No bot for role `deploy`."; the next `aimost agents publish` drops its row
Test: `tests/test_commands.py` (StatusWho.test_purged_bot_absent), `tests/test_agents.py` (Table.test_purged_bot_absent) — NEW

## MODIFIED Requirements

### Requirement: The owner retires a role's bot
`aimost bot rm <role>` SHALL retire the role's bot.
With an admin token the CLI SHALL revoke the bot's live tokens, disable the bot (the server's delete; the account and its posts stay), take it out of its teams and channels as the edge does (admin spec, "Retiring a bot takes it out of its teams and channels") and clean the local state: the token file removed, the role removed from the connection's `SESSIONS`, the bridge restarted.
Without an admin token the CLI SHALL send a `bot-delete` request of the admin plugin (admin spec) and say that after the press `aimost bot rm <role> --forget` does the local cleanup; `--forget` SHALL clean the local state without touching the chat and SHALL be safe to run twice.
An already disabled bot SHALL count as retired (the command succeeds, local state is cleaned), and its remaining memberships SHALL be removed by the same run.
The result SHALL name the removed memberships by count, and each membership the server refused with its error id; a refused membership SHALL NOT fail the retire (exit code 0) and a second run SHALL retry it.
The role's inbox, wake list, the channels themselves (the bot's memberships go, not the channels) and the bot's posts SHALL stay; the account and the remaining local tails go only with `--purge` ("The owner purges a role's bot").
A name taken by a person's account (exit code 4) and a bot owned by someone else (exit code 7) MUST NOT be retired silently. Test: `tests/test_botadmin.py` (Rm, Rm.test_removes_memberships, Rm.test_retired_bot_memberships), `tests/test_admin.py` (Requester.test_bot_rm_asks) — NEW

#### Scenario: retire with an admin token
- **WHEN** the owner runs `aimost bot rm deploy` and holds an admin token
- **THEN** the bot @owner-deploy is disabled with its tokens revoked, it is in no team and no channel and the result names "1 team, 3 channels removed", the token file is gone, `deploy` is no longer in `SESSIONS`; a second run succeeds too and says the bot is already retired (if the chat stops listing the name entirely, the run is a local no-op)
Test: `tests/test_botadmin.py` (Rm), `tests/test_botadmin.py` (Real, on the disposable Mattermost) — NEW

#### Scenario: retire through the admin plugin
- **WHEN** the owner runs `aimost bot rm deploy` without an admin token
- **THEN** a `bot-delete` request in the admin log channel and the hint to run `aimost bot rm deploy --forget` after the press; `--forget` removes the token file and the `SESSIONS` line
Test: `tests/test_admin.py` (Requester.test_bot_rm_asks) — NEW

#### Scenario: a bot retired before, still in its channels
- **WHEN** the owner runs `aimost bot rm deploy` with an admin token for @owner-deploy, disabled long ago and still in one team and two channels, and the server refuses one of the channels
- **THEN** "already retired", the team and one channel removed, the refused channel named with the server's error id, exit code 0; a second run retries only that channel
Test: `tests/test_botadmin.py` (Rm.test_retired_bot_memberships) — NEW
