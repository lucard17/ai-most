# Design: purging a role's bot

## Decisions

### D1. How the executor reaches the server — the REST permanent user delete

The Mattermost 12 REST API has no delete endpoint for bots: `POST /bots/{id}/disable` is the server's own "delete" of a bot, which is why `bot-delete` retires and keeps the account.
Two verified ways delete an account for good:

- The REST permanent user delete, `DELETE /api/v4/users/{user_id}?permanent=true`.
  Documented since server 5.28 "for compliance reasons"; it requires `ServiceSettings.EnableAPIUserDeletion` set to `true` in the server's config, and the caller needs `edit_other_users` (the edge is a system admin).
  Source: https://docs.mattermost.com/api/reference/delete-user and https://docs.mattermost.com/administration-guide/configure/environment-configuration-settings.
  The setting is not in the System Console, but it is writable over the config patch API (D10); with it off, the token call answers 401 `api.user.delete_user.not_enabled.for_admin.app_error` (`server/channels/api4/user.go`, `deleteUser`, read 03.12).
- `mmctl user delete <user> --confirm`, run in local mode over the server's unix socket (`--local`, `ServiceSettings.EnableLocalMode`, socket `/var/tmp/mattermost_local.socket` by default; self-hosted only).
  Local mode skips the authentication and the `EnableAPIUserDeletion` setting (verified in the source, D10).
  Source: https://github.com/mattermost/mmctl/blob/master/docs/mmctl_user_delete.rst and https://docs.mattermost.com/administration-guide/manage/mmctl-command-line-tool.
  `mmctl bot` has `assign`, `create`, `disable`, `enable`, `list` and `update` — no delete.

Chosen: the REST permanent user delete, the same request on both routes D10 allows.
It keeps every guarantee the admin plugin already has — the [edge](../../../docs/glossary.md#edge)'s own client, the closed list of API methods and paths with `permanent=true` allowed per action, the fingerprint and the [journal](../../../docs/glossary.md#journal).
Not chosen: the `mmctl` binary shelled out from the edge — outside the path list, a second client; where the server's socket is reachable the edge sends the same REST request over it itself (D10).
The setting is not left on for good: the purge switches it on only around its own delete, or avoids it over the local socket (D10).

The `mmctl user delete` documentation says it "permanently deletes one or multiple users along with all related information including posts from the database", and both ways reach the same server deletion as far as the docs show.
What that means for the bot's posts is D9.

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
The delete takes the toggle route of D10; the open switch is kept in the CLI's state instead of a journal and healed before its next purge, and a restore that still fails ends the run with a nonzero exit code naming the setting.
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

### D9. The posts are preferred to stay; their loss is accepted when the server leaves no choice

The maintainer's decision (03.12), replacing "the bot's posts stay": the posts of a purged bot are preferred to stay, and when the server deletes them together with the account, that is accepted — the purge is then the complete removal of the bot, its posts included.
The trade-off accepted: the bot's messages in its channels go with it, with no copy, in exchange for a freed login and no disabled account left behind.
The edge does not delete the posts itself and does not try to keep them by another route; what happens to them is the server's permanent delete, and the probe of the first task group records which case the server takes (Q1).
That record decides the dry run's text, not whether the purge ships: the dry run reads the number of the bot's posts from the server before the press (Q8) and says either "Posts: N — deleted with the account, irreversible" or "Posts: N — stay"; the CLI's plan says the same.
When the count cannot be read, the dry run says "Posts: count unknown" with the same verdict — it never says "none" for an unread count.

### D10. The user-deletion setting is switched by the purge itself, never left on

The maintainer's decision (03.12), closing the former Q4: `ServiceSettings.EnableAPIUserDeletion` is not turned on for good — it is server-wide, and while it is on any token the server lets delete a user can delete one permanently, not only through the edge.
The purge owns the setting instead: it needs it only for its own delete, and leaves the server as it found it.

What the server does, read in its source (`master`, 03.12) and docs:

- The token route, `deleteUser` in `server/channels/api4/user.go`, reads `*c.App.Config().ServiceSettings.EnableAPIUserDeletion` on every request; off, it answers 401 `api.user.delete_user.not_enabled.for_admin.app_error` to a system admin.
  Source: https://github.com/mattermost/mattermost/blob/master/server/channels/api4/user.go
- The local route, `localDeleteUser` in `server/channels/api4/user_local.go`, is registered as `DELETE` on the same user path for the local socket (`api.APILocal`) and calls `PermanentDeleteUser` with no check of the setting; `PermanentDeleteUser` in `server/channels/app/user.go` has none either.
  `mmctl user delete` is the same REST call (`c.PermanentDeleteUser`) with no check of its own, so `mmctl --local user delete` works with the setting off.
  Sources: https://github.com/mattermost/mattermost/blob/master/server/channels/api4/user_local.go, https://github.com/mattermost/mattermost/blob/master/server/cmd/mmctl/commands/user.go; local mode: "The requests coming from the socket are treated as authorized", self-hosted only, socket `/var/tmp/mattermost_local.socket` by default — https://docs.mattermost.com/administration-guide/manage/mmctl-command-line-tool.html.
- The setting is writable over `PUT /api/v4/config/patch` (patch semantics: only the fields sent change; "Must have manage_system permission") — https://docs.mattermost.com/api/reference/patch-config.
  The field carries no access tag in `server/public/model/config.go`, so the patch handler's write filter requires `manage_system`, which the edge's token already holds (its start check reads `GET /config`); it is not `write_restrictable`, so `ExperimentalSettings.RestrictSystemAdmin` does not lock it.
  Docs: "This setting isn't available in the System Console and can only be set in `config.json`" (https://docs.mattermost.com/administration-guide/configure/environment-configuration-settings.html) — the System Console, not the API, is what that sentence rules out.
- No restart: the config store's `Set` (`server/config/store.go`) replaces the in-memory config and calls the listeners before it returns, and `deleteUser` reads the in-memory config per request.
  Two cases defeat a patch: a store opened read-only answers `ErrReadOnlyStore`, and a value pinned by the environment variable `MM_SERVICESETTINGS_ENABLEAPIUSERDELETION` stays the variable's value in memory whatever the patch says.
  Source: https://github.com/mattermost/mattermost/blob/master/server/config/store.go

Chosen: two routes, picked per server by what the edge can reach; the dry run names the route.

1. The local route, preferred.
   When the edge's config names the server's local socket (`EDGE_LOCAL_SOCKET`, the socket of a server with `ServiceSettings.EnableLocalMode` on, mounted into the edge container from the server's), the purge sends its one `DELETE /api/v4/users/{id}?permanent=true` over that socket and every other request over the token as before.
   No setting is read or written, no window opens.
   The socket's path list is a separate list of exactly that one entry, for `bot-purge` only; any other request over the socket is refused before sending ("outside the list").
   The edge checks the socket at start (a read of the bot by id over it) and reports a socket that does not answer; the purge then falls back to the toggle route and the dry run says so.
2. The toggle route, for a server whose socket the edge cannot reach (cloud, another host, local mode off).
   One journalled operation, enable → delete → restore:
   - Read `GET /config` and record the value found (`prev`; absent counts as the server default `false`).
     A config that cannot be read refuses the purge before the press — with no `prev` there is nothing to restore to.
   - `prev` is `true`: no patch, no restore; the dry run says "User deletion: already on on this server — left as is".
   - Otherwise write the journal line `switch: on` with `prev`, the request id and the time **before** the patch (write-ahead), patch `{"ServiceSettings": {"EnableAPIUserDeletion": true}}` and re-read; a value not `true` after the patch (read-only config, environment pin) stops the purge before the delete with "the server did not accept the switch", and the restore runs anyway.
   - The delete; one retry after a second when it answers 401 `not_enabled` (a cluster node that has not got the new config yet).
   - The restore, always — in a `finally` around the delete, also after a failed or refused delete: re-read; when the value is still the `true` the edge set, patch it back to `prev` and re-read; journal `switch: restored` only when the re-read equals `prev`.
     When the value is no longer `true`, someone changed it inside the window: the edge does not overwrite it and journals `switch: changed by someone else — left as is`.
     A restore that fails is retried three times a second apart; still failing, the journal gets `switch: left on` and the admin log channel a post naming the setting, the request and "restored at the next edge start or purge".
     The patch body is checked before sending: exactly that one field, `true` for the switch and `prev` for the restore; `PUT /config/patch` with any other field, or by any other action, is refused before sending.
     The toggle runs under the executor's purge lock: one purge at a time holds the switch, a second press waits for the first to finish.

The heal: a `switch: on` line without a following `switch: restored`, `switch: healed` or `switch: changed by someone else` is an open switch.
The edge looks for one at every start (next to its start check) and before the dry run of every `bot-purge`; for each it re-reads the config, patches the value back to the recorded `prev` when it is still `true`, re-reads, and journals `switch: healed` with the request id — or `switch: healed — nothing to restore` when the crash came before the patch took.
A heal at start posts one line into the admin log channel; a heal before a purge is shown in its dry run ("User deletion was left on by the purge of <request> at <time> — switched back").
A heal that cannot read or patch the config leaves the line open, reports it in the start check, and refuses every `bot-purge` until a heal succeeds.

The window, named honestly: on the toggle route, from the patch to the verified restore, the setting is on server-wide — every token the server lets delete a user (system admins; possibly a bot's owner for that bot, by `SessionHasPermissionToUserOrBot`, not verified) can delete any such user permanently over the API.
Normally that is three round trips and the server's own deletion of the account; with a crash it lasts until the edge is up again (its restart policy) or a purge runs.
Why that is acceptable: the setting is not a boundary against the edge, whose `manage_system` token can flip it at any time; what it guards against — another admin's script deleting users for good by mistake — needs that script to run inside a window of seconds the edge opened; every opening and closing is in the journal and, from the patch API, in the server's audit log (`patchConfig`); and a window left open is closed at the next start and announced.
Who may open it is unchanged (D2): the asker's own bot, or a bot of the edge owner for a person named in `EDGE_ADMIN_ORIGINS`, behind the confirmation button pressed by the bot's owner.
The local route has no window; its cost is that the edge container holds a socket that bypasses every server check — narrowed to the one path in code, and not much beyond what the `manage_system` token already allows.

Not chosen: leaving the setting on (the maintainer declined it); restoring to `false` blindly (would turn off a setting a server's admin had chosen to keep on); `mmctl` shelled out (D1).

## Risks

- When the server deletes the posts, a bot's messages that others still need (reports, answers in threads) go for good; the dry run's count is the only warning, and the owner who needs them retires instead of purging.
- A purged bot's login may not be reusable at once: a forum report says an account renamed to a permanently deleted user's name showed as deactivated (https://forum.mattermost.com/t/unable-to-reuse-old-username-when-account-permanently-deleted/15564); the probe checks a re-create of the same name.
- A retire rolled back does not bring the bot back into its private channels (D8); a member of each has to add it again.
- Purging the last live bot named `<prefix>-…` frees that person's bot prefix, exactly as a retire does today.
- Deleting the inbox loses unread events; the plan shows their count before `--apply`.
- A purge run on a machine that holds no local state (the chat server host) cleans nothing there; the result names `--purge --forget --apply` on the owner's machine, as the retire names `--forget`.
- On the toggle route, a crash between the patch and the restore leaves permanent user deletion on server-wide until the edge starts again or the next purge heals it (D10); the admin log post is the only alert while the edge is down.
- Each toggle rewrites the server's stored config through `SaveConfig` (formatting of a `config.json` may change) and leaves two `patchConfig` events in the server's audit log.
- An administrator who changes the setting inside the window keeps their value; the journal names it, and the edge does not restore over it.
- The local route mounts a socket that bypasses every server-side check into the edge container; the edge's path list is the only limit in code.

## Open questions for the maintainer

- Q1. What does the server actually do with the posts of a permanently deleted bot — delete them, or keep them under a deleted author?
  The `mmctl user delete` docs say "including posts"; the probe answers it, and the answer picks the dry run's text (D9).
- Q2. Does `DELETE /users/{id}?permanent=true` accept a bot account at all, or must the bot first be converted to a user (`POST /bots/{id}/convert_to_user`)?
  Not documented; the probe answers it.
- Q3. Only if the posts survive the account: how do they render (author shown as a deleted user, an id, nothing)?
  Not stated in the docs read; the probe records it, and the confirmation post's "what stays" line is written from the answer.
- Q4. Decisive for the toggle route (D10): on Mattermost 12, does `PUT /config/patch` of `EnableAPIUserDeletion` take effect for the next `DELETE /users/{id}?permanent=true` with no restart, and back off the same way?
  The source says yes (in-memory `Set`, per-request read); if a real server needs a restart, the toggle route is invalid and the purge ships with the local route only, refused on servers that cannot reach a socket.
  The probe of group 0 answers it, and also records whether the maintainer's server pins the setting by environment variable or opens its config read-only.
- Q5. Does the REST handler of the team member delete (`api4`, not read) refuse a bot in a group-constrained team, and does the channel member delete refuse an archived channel?
  The app layer read has neither check; the probe records the answer, and a refusal is handled by D8's "named, not retried".
- Q6. Do the system messages left by the removals ("removed from the channel", "removed from the team" in `town-square`) stay, or does the same request remove them as `system-messages-delete` would?
  D8 keeps them and keeps their number low by leaving the team instead of each channel; removing them would make the retire delete posts.
- Q7. Is the team member row deleted or only marked (`DeleteAt`), and does a marked row still count in the team's member count?
  `teamService.RemoveTeamMember` was not read; the probe checks that the count and the member list drop.
- Q8. Which read gives the number of a bot's posts, its channels left and archived ones included, with the edge's token?
  The probe checks a search `from:<login>` per team (`POST /teams/{id}/posts/search`, `include_deleted_channels`) against the three posts it made; the dry run uses the read that counts them all, and the path list opens it to `bot-purge` only.
