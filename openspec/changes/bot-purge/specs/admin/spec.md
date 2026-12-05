## ADDED Requirements

### Requirement: Purging a bot deletes its account for good
`bot-purge` SHALL permanently delete the asker's own bot account on the server — `DELETE /users/{id}?permanent=true`, the only `permanent=true` call on a user the path list allows, and only for this action — so that its login is free again.
Ownership, [origin](../../../../../docs/glossary.md#origin) and the press SHALL follow `bot-delete`: the target is `{"username"}`, "own" is checked against the server and never taken from the request, an origin `*` acts only on the asker's own bot, a person named in the list may also purge a bot of the edge owner, and the press SHALL count only by the bot's owner.
A disabled (retired) bot SHALL be purgeable.
The action itself MUST NOT send a post delete, move or edit; what happens to the bot's posts is the server's permanent delete, and the edge SHALL know which case its server takes from the recorded probe (design, Q1).
The dry run SHALL read the number of the bot's posts from the server before the press and SHALL state it: "Posts: N — deleted with the account" when the server's purge deletes them, "Posts: N — stay" when it keeps them, and "Posts: count unknown" with the same verdict when the count cannot be read — never "none" for an unread count.
The dry run SHALL list what is deleted (the account, its live tokens — revoked first, its team and channel memberships — removed before the delete as in "Retiring a bot takes it out of its teams and channels", its preferences, and the posts when the server deletes them) and what stays, and SHALL name the route of the delete ("A purge never leaves permanent user deletion on").
Before the delete the [edge](../../../../../docs/glossary.md#edge) SHALL save the account's profile into its state — id, username, display name, description, owner, team and channel memberships; no copy, no delete.
After the delete it SHALL read again and record `done` only when the user id answers 404. The confirmation post SHALL say plainly that the purge is **irreversible**, repeat the post count and its verdict, name the copy as the only trace, and say what the copy can do: a new bot of the same name, owner, description and channels through `bot-create`, with a new id, without the old tokens, and with no post of the old account attributed to it.
A rollback of a `bot-purge` result SHALL be refused ("irreversible") with a [journal](../../../../../docs/glossary.md#journal) line. Test: `tests/test_admin.py` (BotPurge), `tests/test_admin_it.py` (BotPurge, on the disposable Mattermost) — NEW

#### Scenario: purge a retired bot on a server that deletes the posts
- **WHEN** ann asks to purge her retired bot @ann-deploy, which has one live token and three posts, on a server whose permanent delete takes the posts, and ann presses ✅
- **THEN** the dry run says **irreversible**, lists the account, "Live tokens: 1 — revoked first" and "Posts: 3 — deleted with the account" as deleted; after the press the token is revoked, `GET /users/{id}` answers 404, the copy of the profile is in the state, the edge sent no post delete of its own, and the post reads "done 1 of 1"
Test: `tests/test_admin.py` (BotPurge.test_purge_posts_deleted) — NEW

#### Scenario: purge on a server that keeps the posts
- **WHEN** the same purge runs on a server whose permanent delete leaves the posts
- **THEN** the dry run lists "Posts: 3 — stay" under what stays and still says **irreversible**; after the press the three posts are still in their channel
Test: `tests/test_admin.py` (BotPurge.test_purge_posts_stay) — NEW

#### Scenario: the post count cannot be read
- **WHEN** the server does not answer the read of the bot's posts
- **THEN** the dry run says "Posts: count unknown — deleted with the account" (or "— stay", by the recorded case), never "Posts: 0"
Test: `tests/test_admin.py` (BotPurge.test_post_count_unknown) — NEW

#### Scenario: on a real server
- **WHEN** on the disposable Mattermost a bot with three posts is purged through the edge
- **THEN** the posts the dry run counted are deleted or still readable exactly as its verdict said, and the login answers 404
Test: `tests/test_admin_it.py` (BotPurge.test_purge_posts_as_planned) — NEW

#### Scenario: a foreign bot, a person, a bot origin
- **WHEN** bob asks to purge ann's bot, or a request names a person's account, or the request's origin is a bot
- **THEN** refused before the dry run, no buttons, a `refused` journal line, nothing deleted
Test: `tests/test_admin.py` (BotPurge.test_refusals) — NEW

#### Scenario: a rollback is asked
- **WHEN** someone asks to roll back an executed `bot-purge`
- **THEN** "irreversible", a `refused` journal line, nothing written
Test: `tests/test_admin.py` (BotPurge.test_no_rollback) — NEW

#### Scenario: a purge takes the memberships first
- **WHEN** ann purges @ann-deploy, a member of team `core`, of the public channels ~ops and ~deploys and of one private channel
- **THEN** the dry run lists "Team core: ~ops, ~deploys, 1 private channel — removed"; after the press `GET /users/{id}/teams` and the channel member reads answer no membership before the account is deleted; when the server refuses one membership, the permanent delete still runs and the result names the refusal
Test: `tests/test_admin.py` (BotPurge.test_purge_removes_memberships) — NEW

#### Scenario: purged twice
- **WHEN** a second request names a login the server no longer knows
- **THEN** "no such bot — already purged or never was", no buttons, a `refused` journal line
Test: `tests/test_admin.py` (BotPurge.test_already_gone) — NEW

### Requirement: A purge never leaves permanent user deletion on
The edge MUST NOT need `ServiceSettings.EnableAPIUserDeletion` on outside a purge, and MUST NOT leave it other than it found it.
When the edge's `EDGE_LOCAL_SOCKET` names the server's local socket and the socket answers, `bot-purge` SHALL send its one `DELETE /api/v4/users/{id}?permanent=true` over the socket and every other request over the token; it SHALL neither read nor write the setting, and any other request over the socket SHALL be refused before sending.
Otherwise it SHALL switch the setting as one journalled operation under the purge lock: read `GET /config` and record the value found (`prev`); when `prev` is `true`, delete with no patch and no restore; else journal `switch: on` with `prev` before `PUT /config/patch` of that one field to `true`, re-read, and not delete unless the re-read is `true`; then restore — always, after a failed or refused delete too — by patching back to `prev` while the value is still the `true` the edge set, and journal `switch: restored` only when a re-read equals `prev`.
A value someone else changed inside the window SHALL be left as is and journalled; a restore still failing after three retries SHALL be journalled `switch: left on` and posted in the admin log channel.
A config that cannot be read SHALL refuse the toggle route before the press.
At every start and before every `bot-purge` dry run the edge SHALL heal each `switch: on` without a closing line — patch back to its `prev` when the value is still `true`, re-read, journal `switch: healed` — and show the heal in the admin log channel (start) or in the dry run (purge); while a heal fails, the start check SHALL report it and `bot-purge` SHALL be refused.
The dry run SHALL name the route: "over the local socket", "switched on for the delete, back to <prev> after", or "already on — left as is". Test: `tests/test_admin.py` (BotPurge.test_switch_enable_delete_restore, BotPurge.test_switch_already_on, BotPurge.test_switch_restored_after_failed_delete, BotPurge.test_switch_not_accepted, BotPurge.test_switch_restore_fails, BotPurge.test_switch_changed_by_someone_else, BotPurge.test_switch_config_unreadable, BotPurge.test_local_socket, SwitchHeal), `tests/test_admin_it.py` (BotPurge.test_switch_on_a_real_server, BotPurge.test_local_socket_on_a_real_server, SwitchProbe, on the disposable Mattermost) — NEW

#### Scenario: enable, delete, restore
- **WHEN** ann purges @ann-deploy on a server with the setting off and no socket configured, and presses ✅
- **THEN** the journal has, in this order, `switch: on` (prev `false`), the patch, a re-read `true`, the delete, a patch back to `false`, a re-read `false` and `switch: restored`; the patch bodies carry that one field only; `GET /users/{id}` answers 404
Test: `tests/test_admin.py` (BotPurge.test_switch_enable_delete_restore) — NEW

#### Scenario: the setting was already on
- **WHEN** the same purge runs on a server whose setting is `true`
- **THEN** the dry run says "already on — left as is"; no config patch is sent, and the setting is `true` afterwards
Test: `tests/test_admin.py` (BotPurge.test_switch_already_on) — NEW

#### Scenario: the delete fails inside the window
- **WHEN** the delete answers 500 after the switch went on
- **THEN** the patch back to `false` is still sent, the re-read is `false`, the journal has `switch: restored`, and the result names the failed delete
Test: `tests/test_admin.py` (BotPurge.test_switch_restored_after_failed_delete) — NEW

#### Scenario: the server does not take the switch
- **WHEN** the re-read after the patch is still `false` (the config is read-only or pinned by `MM_SERVICESETTINGS_ENABLEAPIUSERDELETION`)
- **THEN** no delete is sent, the result says "the server did not accept the switch", and the restore step still runs and closes the journal line
Test: `tests/test_admin.py` (BotPurge.test_switch_not_accepted) — NEW

#### Scenario: the restore fails, or someone changed the value
- **WHEN** every patch back answers 500, or the re-read before the restore is already `false` because an admin changed it
- **THEN** in the first case three retries, `switch: left on` and a post in the admin log channel; in the second, no patch back and `switch: changed by someone else — left as is`
Test: `tests/test_admin.py` (BotPurge.test_switch_restore_fails, BotPurge.test_switch_changed_by_someone_else) — NEW

#### Scenario: the config cannot be read
- **WHEN** `GET /config` fails and no socket is configured
- **THEN** the purge is refused before the press, naming the config read; no patch is sent
Test: `tests/test_admin.py` (BotPurge.test_switch_config_unreadable) — NEW

#### Scenario: healed at the next start or purge
- **WHEN** the edge crashed after `switch: on` and the patch, and starts again — or, the start heal having failed, a new `bot-purge` is asked
- **THEN** the setting is patched back to the recorded `prev`, re-read, `switch: healed` is journalled and one line is posted in the admin log channel (start) or the dry run says "User deletion was left on by the purge of <request> at <time> — switched back" (purge); when the crash came before the patch took, `switch: healed — nothing to restore` and no patch; while the heal fails, the start check reports it and the purge is refused
Test: `tests/test_admin.py` (SwitchHeal.test_heal_at_start, SwitchHeal.test_heal_before_purge, SwitchHeal.test_heal_fails_refuses) — NEW

#### Scenario: over the local socket
- **WHEN** `EDGE_LOCAL_SOCKET` names an answering socket and ann purges @ann-deploy
- **THEN** the dry run says "over the local socket"; the permanent delete goes over the socket, every other request over the token, no `GET /config` or config patch is sent; on the disposable Mattermost the account answers 404 with the setting `false` throughout
Test: `tests/test_admin.py` (BotPurge.test_local_socket), `tests/test_admin_it.py` (BotPurge.test_local_socket_on_a_real_server) — NEW

#### Scenario: on a real server, the toggle route
- **WHEN** on the disposable Mattermost with the setting `false` a bot is purged through the edge with no socket configured
- **THEN** the account answers 404 and `GET /config` reads `EnableAPIUserDeletion: false` afterwards
Test: `tests/test_admin_it.py` (BotPurge.test_switch_on_a_real_server) — NEW

### Requirement: Retiring a bot takes it out of its teams and channels
`bot-delete` and `bot-purge` SHALL remove the bot from every team it is a member of (`DELETE /teams/{id}/members/{id}`, which takes the team's channels with it, `town-square` and archived channels included) and then from any channel membership still read after that (`DELETE /channels/{id}/members/{id}`); direct and group messages are not memberships here.
The dry run SHALL list per team the channels that go: public channels by name, archived ones marked, private channels as a count only, with the totals ("Memberships: 1 team, 5 channels"); the [journal](../../../../../docs/glossary.md#journal)'s copy SHALL keep the team and channel ids.
Each removal SHALL be checked by reading again and counted in "done k of n"; a team or channel already left SHALL be reported "not there" and not sent.
A membership the server refuses SHALL be named in the result and the journal with the server's error id, counted as not done, and not retried within the run; it SHALL NOT undo the retire or stop the purge.
`bot-delete` of an already retired bot SHALL plan the membership removal alone when memberships remain, and SHALL be refused "already retired" when none remain.
The bot's posts MUST NOT change; the action SHALL send no post delete. Test: `tests/test_admin.py` (BotDelete.test_retire_removes_memberships, BotDelete.test_retired_bot_with_memberships, BotDelete.test_refused_membership_named, BotDelete.test_resume), `tests/test_admin_it.py` (BotDelete.test_memberships_on_a_real_server, on the disposable Mattermost) — NEW

#### Scenario: retire takes the memberships
- **WHEN** ann retires @ann-deploy, a member of team `core`, of ~town-square, ~ops and one private channel, with three posts
- **THEN** the dry run lists "Team core: ~town-square, ~ops, 1 private channel — removed" and does not name the private channel; after the press the tokens are revoked, the bot is disabled, `GET /users/{id}/teams` lists no `core`, no channel member read answers, the three posts are unchanged, and the post reads "done"
Test: `tests/test_admin.py` (BotDelete.test_retire_removes_memberships) — NEW

#### Scenario: a bot retired before this change
- **WHEN** a request retires @ann-old, disabled long ago and still a member of one team and two channels
- **THEN** the dry run says "already retired — memberships only" and lists them; after the press they are gone and the bot stays disabled; a third request is refused "already retired"
Test: `tests/test_admin.py` (BotDelete.test_retired_bot_with_memberships) — NEW

#### Scenario: the server refuses one membership
- **WHEN** the server answers 400 to one of the removals
- **THEN** the other removals are done, the result reads "done k of n" and names the membership with the server's error id, the bot stays disabled; a new request plans only what is left
Test: `tests/test_admin.py` (BotDelete.test_refused_membership_named) — NEW

#### Scenario: stopped midway
- **WHEN** the edge stopped after leaving one of two teams, and the same retire is asked again
- **THEN** the dry run lists only the second team and its channels; the first is not sent again
Test: `tests/test_admin.py` (BotDelete.test_resume) — NEW

#### Scenario: on a real server
- **WHEN** on the disposable Mattermost a bot in a team, its `town-square`, a public, a private and an archived channel is retired through the edge
- **THEN** the team member list and count and every channel's member list and count drop by the bot, its posts are readable, and the system messages left in the channels are recorded
Test: `tests/test_admin_it.py` (BotDelete.test_memberships_on_a_real_server) — NEW

## MODIFIED Requirements

### Requirement: A closed action list and an API path list
The edge SHALL execute only `posts-delete`, `system-messages-delete`, `sidebar-category`, `channel-member-add`, `channel-member-remove`, `bot-create`, `bot-enable`, `bot-delete`, `bot-purge` and rollbacks of their results (`posts-delete`, `system-messages-delete` and `bot-purge` have none).
Anything else, a post in a DM or group message, adding someone to a private channel (`channel-member-add`, the channels of `bot-create` — "ask a member of that channel"), enabling, retiring or purging a bot whose owner is neither the person who asks nor — for a person named in the list — the edge owner (`EDGE_OWNER`; the owner field of a request does not count), a request whose origin is a bot, SHALL end in a refusal with a journal line and no write.
A request outside the list of API methods and paths SHALL be refused before sending; `permanent=true` only for the two post delete actions and, on `DELETE /users/{id}`, only for `bot-purge`; `DELETE /teams/{id}/members/{id}` only for `bot-delete` and `bot-purge`; the read that counts a bot's posts and `PUT /config/patch` — with `ServiceSettings.EnableAPIUserDeletion` as its only field — only for `bot-purge`; over the local socket only the permanent user delete of `bot-purge`.
Who may ask for what — `EDGE_ADMIN_ORIGINS` (`<action>=<origin>|…;…`, `*` for all), by default the edge owner only.
An origin `*` SHALL mean any person; asked through it, `bot-create` SHALL create a bot only with the asker as its owner, and `bot-enable`, `bot-delete` and `bot-purge` SHALL act only on the asker's own bot.

#### Scenario: a request to grant roles
- **WHEN** a request has `action: role-grant`
- **THEN** "is not in the list", no buttons, a `refused` journal line
Test: `tests/test_admin.py` (Refusals.test_closed_list_and_form, Refusals.test_dm_private_channels_and_foreign_bots, Refusals.test_api_paths, Refusals.test_origins_setting)

#### Scenario: every person asks for their own bot
- **WHEN** `EDGE_ADMIN_ORIGINS=*=ann|carol;bot-create=*;bot-enable=*;bot-delete=*;bot-purge=*`, and a request from bob asks to retire or purge bob's bot
- **THEN** the confirmation post comes; a request from bob for a bot of ann — `bot-create`, `bot-enable`, `bot-delete` or `bot-purge` — is refused
Test: `tests/test_admin.py` (AnyPerson.test_retire_own_and_foreign, AnyPerson.test_purge_own_and_foreign) — NEW

#### Scenario: a permanent user delete outside the purge
- **WHEN** any action other than `bot-purge` (a `bot-create` rollback included) sends `DELETE /users/{id}?permanent=true`
- **THEN** refused before sending: "outside the list"
Test: `tests/test_admin.py` (Refusals.test_api_paths) — NEW

#### Scenario: a config patch outside the switch
- **WHEN** any action other than `bot-purge` sends `PUT /config/patch`, or `bot-purge` sends one with any other field, or any request other than its permanent user delete goes over the local socket
- **THEN** refused before sending: "outside the list"
Test: `tests/test_admin.py` (Refusals.test_api_paths) — NEW

#### Scenario: a team member delete outside the bot actions
- **WHEN** `channel-member-remove` or `sidebar-category` sends `DELETE /teams/{id}/members/{id}`
- **THEN** refused before sending: "outside the list"
Test: `tests/test_admin.py` (Refusals.test_api_paths) — NEW

### Requirement: Retiring a bot revokes its tokens first
`bot-delete` SHALL retire the asker's own bot as the server itself deletes bots — `POST /bots/{id}/disable` (Mattermost 12 has no delete endpoint over REST): the bot's live tokens SHALL be revoked before disabling and re-checked, since the server leaves them active and they would work again after an enable.
After disabling it SHALL take the bot out of its teams and channels ("Retiring a bot takes it out of its teams and channels").
The account and its posts SHALL stay.
A rollback SHALL enable the bot back within 24 h, SHALL put it back into the teams and public channels recorded in the copy, SHALL name the private channels with "ask a member of that channel", and MUST NOT bring the tokens back — the owner takes a new one with `/bot-token`; the confirmation post and the rollback post SHALL say so.
The press SHALL count only by the bot's owner, as with `bot-enable`. Test: `tests/test_admin.py` (BotDelete.test_retire_and_rollback, BotDelete.test_already_retired) — NEW

#### Scenario: retire and roll back
- **WHEN** a request retires ann's bot with two live tokens, a member of team `core`, ~ops and one private channel, the owner presses, and later asks for a rollback
- **THEN** the dry run lists the bot, "Live tokens: 2 — revoked" and the memberships, the press revokes both, disables the bot (`include_deleted` shows `delete_at`) and removes the memberships, the posts of the bot are untouched; the rollback enables the bot and puts it back into `core` and ~ops, names the private channel to ask a member of, the tokens stay revoked and the post says the owner takes a new one with `/bot-token`
Test: `tests/test_admin.py` (BotDelete.test_retire_and_rollback) — NEW

#### Scenario: a retired bot is not retired twice
- **WHEN** a request retires a bot that is already disabled and holds no membership
- **THEN** "already retired", no buttons
Test: `tests/test_admin.py` (BotDelete.test_already_retired) — NEW
