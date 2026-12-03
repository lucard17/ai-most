# Design: purging a role's bot

## Decisions

### D1. How the executor reaches the server — the REST permanent user delete, pending Q1

The Mattermost 12 REST API has no delete endpoint for bots: `POST /bots/{id}/disable` is the server's own "delete" of a bot, which is why `bot-delete` retires and keeps the account.
Two verified ways delete an account for good:

- The REST permanent user delete, `DELETE /api/v4/users/{user_id}?permanent=true`.
  Documented since server 5.28 "for compliance reasons"; it requires `ServiceSettings.EnableAPIUserDeletion` set to `true` in the server's config, and the caller needs `edit_other_users` (the edge is a system admin).
  Source: https://docs.mattermost.com/api/reference/delete-user and https://docs.mattermost.com/administration-guide/configure/environment-configuration-settings.
  The setting is config-file only; with it off, `mmctl` reports "Permanent user deletion feature is not enabled" and the REST call is reported by third parties to fall back to a deactivation (unverified).
- `mmctl user delete <user> --confirm`, run in local mode over the server's unix socket (`--local`, `ServiceSettings.EnableLocalMode`, socket `/var/tmp/mattermost_local.socket` by default; self-hosted only).
  Local mode skips the authentication and, per Mattermost developers, the `EnableAPIUserDeletion` setting.
  Source: https://github.com/mattermost/mmctl/blob/master/docs/mmctl_user_delete.rst and https://docs.mattermost.com/administration-guide/manage/mmctl-command-line-tool.
  `mmctl bot` has `assign`, `create`, `disable`, `enable`, `list` and `update` — no delete.

Chosen: the REST permanent user delete.
It keeps every guarantee the admin plugin already has — the [edge](../../../docs/glossary.md#edge)'s own token, the closed list of API methods and paths with `permanent=true` allowed per action, the fingerprint and the [journal](../../../docs/glossary.md#journal) — and needs nothing new on the server host.
`mmctl` in local mode would need the server's socket mounted into the edge container and a binary shelled out from the edge, outside the path list, with rights that bypass every server-side check; the repo uses `mmctl --local` only in setup docs and in the disposable test server, never in the edge.
The cost of the choice: the server admin turns `EnableAPIUserDeletion` on once, and the dry run refuses while it is off — the same pattern as `EnableAPIPostDeletion` for `posts-delete`.

**This decision is not implementable as specified until Q1 is answered**: the `mmctl user delete` documentation says it "permanently deletes one or multiple users along with all related information including posts from the database", and both ways reach the same server deletion as far as the docs show.
The spec keeps the maintainer's decision — the posts stay — and the first task group is a probe on the disposable Mattermost that settles what the server really does.

### D2. Origin, ownership and confirmation — exactly `bot-delete`'s

`bot-purge` takes the target `{"username"}` only; "own" is checked against the server (`GET /bots/{id}?include_deleted=true`), never taken from the request.
The asker's own bot, or — for a person named in `EDGE_ADMIN_ORIGINS` — a bot of the edge owner; an origin `*` acts only on the asker's own bot; the press counts only by the bot's owner.
A disabled (retired) bot is purgeable — retire now, purge later is the expected path.

### D3. Irreversible, with a copy instead of a rollback

The confirmation post says **irreversible**, as for deleting posts; `/admin rollback` of a `bot-purge` result is refused.
Before the delete the edge writes into its state the account's profile: id, username, display name, description, owner, team and channel memberships, and the number of live tokens revoked.
What the copy is for, and all it can do: an admin orders a new bot with the same name, owner, description and channels through `bot-create`.
The new bot has a new user id; the old account's posts are not re-attributed to it; tokens, preferences (the heartbeat among them) and sidebar state of the old account do not come back.

### D4. The CLI mirrors the retire, with a dry run by default

`aimost bot rm <role> --purge` prints the plan and writes nothing, sends nothing; `--apply` acts, the way `aimost migrate` acts only with `--apply`.
With an admin token the CLI does the server half itself over REST, in the same order as the edge (revoke the live tokens, remove the memberships (D8), delete permanently, check by reading again), then the local tails; no journal exists on that path, as for the retire with an admin token.
Without one, `--apply` sends the `bot-purge` request and says that after the press `aimost bot rm <role> --purge --forget --apply` removes the local tails.
`--purge --forget` refuses while the chat still lists the account (the press has not happened, was declined or failed) and refuses when the chat cannot be asked — a role whose bot still exists never loses its inbox by a premature run.
It asks with any working token of the connection (the relay bot's, another role's); the purged role's own token is the one that cannot answer.

### D5. The local tails and their order

What a role leaves on the machine, found in code (the order is the removal order):

1. The wake registry entry — through `aimost wake rm <role>`, the registry's only writer (`paths.wake_list()`); first, so nothing relaunches the session while the rest goes.
2. The token file `<config>/bots/<connection>/<role>` and the role in the connection's `SESSIONS` — the existing `forget`, which restarts the bridge; after this the bridge appends no new event for the role.
3. Under `paths.inbox_dir()`: `<role>.jsonl`, `.cursor`, `.lock`, `.mode`, `.mute`, `.follow`, `.held`, and the role's keys in `wake-failures.json`.
4. Under `paths.marks_dir()`: `<role>.chat`, `.peer`, `.owner-words`, `.owner-at` and the directory `<role>/` of confirmation records.
5. Under the state directory: `activity/<role>.json` and the role's keys in `activity/status.json` and `activity/waiting.json`; `hours/<role>.json`; `asks/<role>.jsonl`; `link/<connection>.<role>.json` (the bot's channel-scan cursor).

Each step checks presence before acting and reports "removed" or "not there", so a second run is a no-op that says so and a run that stopped midway resumes at the first remaining step.
The server half goes before step 2 on the admin-token path: a failed delete leaves a role whose token file still lets the owner retire or retry.
Named in the plan and left alone: a line of the role in `<config>/services` (the owner's hand-written file, no bridge writer), state kept by plugins, the role's `HOURS` entry in the connection file.

### D6. A live role is refused, not stopped

The purge refuses (exit code 8) while the role's session is live as the bridge's live-session view sees it — the view that sets the bot's 🔨, ✋ or no status against ⚫ "not running" — or while the role's `services` unit is active.
The owner ends the session or stops the unit and runs again.
Stopping a session is not the bridge's to do, and a live session would recreate the inbox and marks files the moment its hooks run, and post with a revoked token.
When the live-session view does not answer, the purge refuses as well (fail closed, as the dispatcher leaves such roles alone).
A role whose harness cannot report liveness is named in the plan as "liveness unknown — close it yourself"; `--apply` proceeds, and step 1 has already taken away the dispatcher's way to relaunch it.

### D7. What status and the directory show afterwards

`/agent who` and `/agent status` list the owner's bots from the server and skip deleted ones; a purged account is not listed at all, and `/agent status <role>` answers "No bot for role `<role>`.".
The agent directory is built from the team's active bot accounts; a purged account is absent from the next `aimost agents publish`, and the pinned post keeps its old row until then — the CLI's result names that command.
The edge sets no offline status for an account that does not exist.

### D8. Memberships go with the retire and the purge — inside the bot actions, by leaving the team

What the server does, read in its source (`server/channels/app/channel.go`, `server/channels/app/team.go` on `master`, 03.12):

- `DELETE /channels/{id}/members/{user_id}` refuses the default channel `town-square` for anyone but a guest (`api.channel.remove.default.app_error`, 400); in a group-constrained channel a bot is exempt from the group check; the app layer has no check for an archived channel.
  Every removal by another user posts a system message "removed from the channel" into that channel; a failure to post does not fail the removal.
- `DELETE /teams/{id}/members/{user_id}` (`leaveTeam`) removes the user from every channel of the team, archived ones and `town-square` included, direct and group messages excepted, with no group-constraint check in the app layer.
  It posts one system message into `town-square` only while `ServiceSettings.ExperimentalEnableDefaultChannelLeaveJoinMessages` is on.

Chosen: the membership step lives inside `bot-delete` and `bot-purge` and removes the bot from each team it is a member of, then reads the bot's teams and channels again; a channel membership still there after its team is gone is removed one by one with the channel member delete.
The dry run lists, per team, the channels that go with it — public channels by name, private channels as a count, archived ones marked — because the confirmation post is read by the whole admin log channel and the bot's private channels are not its owner's to disclose there (the same reason a refusal does not tell a private channel's members); the [journal](../../../docs/glossary.md#journal)'s copy keeps the ids.
The order: the tokens revoked, the bot disabled (retire) or the profile copied (purge), then the memberships, then for the purge the permanent delete; the retire's main effect is not held hostage by a channel the server refuses to let go.

Not reused: the `channel-member-remove` action.
It is one channel and one user per request with its own press — the 104 memberships of the maintainer's 23 active bots would be 104 presses at their retire — it does not touch teams, and each of its removals leaves a "removed from the channel" system post, where the team leave leaves none or one.
The code is shared, not the action: the same API paths and the same "gone on re-read" check.
The path list opens `DELETE /teams/{id}/members/{id}` to `bot-delete` and `bot-purge` only, the channel member delete to them besides the two member actions, and `GET /users/{id}/teams` and `GET /users/{id}/teams/{id}/channels` (`include_deleted`) for reading.

Idempotent and resumable: each team and channel is checked before acting and reported "removed" or "not there".
`bot-delete` of a retired bot that still holds memberships plans the membership step alone instead of "already retired"; with none left it stays "already retired".
This is also how the bots retired before this change are cleaned.
A membership the server refuses is not retried within the run: it is named with the server's error id, counted as not done ("done k of n"), and the next request retries it; the retire stays a retire.
For the purge a refused membership does not block the permanent delete.

A rollback of a retire enables the bot and puts it back into its teams and public channels from the copy; private channels are named "ask a member of that channel", the rule of `channel-member-add`.
The posts of the bot are never touched; the system messages the removals may leave are posted by the edge, not by the bot (Q6).

## Risks

- Q1 answered "posts go with the account" makes D1 contradict the maintainer's scope; nothing ships until the maintainer decides.
- A purged bot's login may not be reusable at once: a forum report says an account renamed to a permanently deleted user's name showed as deactivated (https://forum.mattermost.com/t/unable-to-reuse-old-username-when-account-permanently-deleted/15564); the probe checks a re-create of the same name.
- A retire rolled back does not bring the bot back into its private channels (D8); a member of each has to add it again.
- Purging the last live bot named `<prefix>-…` frees that person's bot prefix, exactly as a retire does today.
- Deleting the inbox loses unread events; the plan shows their count before `--apply`.
- A purge run on a machine that holds no local state (the chat server host) cleans nothing there; the result names `--purge --forget --apply` on the owner's machine, as the retire names `--forget`.

## Open questions for the maintainer

- Q1 (blocking).
  The documented permanent delete removes the user's posts (`mmctl user delete` docs); no verified server path deletes an account and keeps its posts.
  If the probe confirms it: accept that a purge deletes the bot's posts, or keep the posts by not deleting the account (retire plus a rename of the disabled bot that frees its login), or drop the server half?
- Q2. Does `DELETE /users/{id}?permanent=true` accept a bot account at all, or must the bot first be converted to a user (`POST /bots/{id}/convert_to_user`)?
  Not documented; the probe answers it.
- Q3. If posts do survive the account, how do they render (author shown as a deleted user, an id, nothing)?
  Not stated in the docs read; the probe records it, and the confirmation post's "what stays" line is written from the answer.
- Q4. May the edge host turn `ServiceSettings.EnableAPIUserDeletion` on?
  It is server-wide: any system admin's token can then delete any user permanently, not only through the edge.
- Q5. Does the REST handler of the team member delete (`api4`, not read) refuse a bot in a group-constrained team, and does the channel member delete refuse an archived channel?
  The app layer read has neither check; the probe records the answer, and a refusal is handled by D8's "named, not retried".
- Q6. Do the system messages left by the removals ("removed from the channel", "removed from the team" in `town-square`) stay, or does the same request remove them as `system-messages-delete` would?
  D8 keeps them and keeps their number low by leaving the team instead of each channel; removing them would make the retire delete posts.
- Q7. Is the team member row deleted or only marked (`DeleteAt`), and does a marked row still count in the team's member count?
  `teamService.RemoveTeamMember` was not read; the probe checks that the count and the member list drop.
