## ADDED Requirements

### Requirement: Purging a bot deletes its account for good and keeps its posts
`bot-purge` SHALL permanently delete the asker's own bot account on the server — `DELETE /users/{id}?permanent=true`, the only `permanent=true` call on a user the path list allows, and only for this action — so that its login is free again.
Ownership, [origin](../../../../../docs/glossary.md#origin) and the press SHALL follow `bot-delete`: the target is `{"username"}`, "own" is checked against the server and never taken from the request, an origin `*` acts only on the asker's own bot, a person named in the list may also purge a bot of the edge owner, and the press SHALL count only by the bot's owner.
A disabled (retired) bot SHALL be purgeable.
The bot's posts SHALL stay in their channels; the action MUST NOT delete, move or edit a post.
The dry run SHALL list what is deleted (the account, its live tokens — revoked first, its team and channel memberships, its preferences) and what stays (the bot's posts in their channels), and SHALL be refused while `ServiceSettings.EnableAPIUserDeletion` is off, saying so in the confirmation post when the setting could not be read.
Before the delete the [edge](../../../../../docs/glossary.md#edge) SHALL save the account's profile into its state — id, username, display name, description, owner, team and channel memberships; no copy, no delete.
After the delete it SHALL read again and record `done` only when the user id answers 404. The confirmation post SHALL say **irreversible**, name the copy as the only trace, and say what the copy can do: a new bot of the same name, owner, description and channels through `bot-create`, with a new id, without the old tokens, and with the old account's posts not attributed to it.
A rollback of a `bot-purge` result SHALL be refused ("irreversible") with a [journal](../../../../../docs/glossary.md#journal) line. Test: `tests/test_admin.py` (BotPurge), `tests/test_admin_it.py` (BotPurge, on the disposable Mattermost) — NEW

#### Scenario: purge a retired bot
- **WHEN** ann asks to purge her retired bot @ann-deploy, which has one live token and three posts, and ann presses ✅
- **THEN** the dry run says **irreversible**, lists the account and "Live tokens: 1 — revoked first" as deleted and the posts as staying; after the press the token is revoked, `GET /users/{id}` answers 404, the three posts are still in their channel, the copy of the profile is in the state, and the post reads "done 1 of 1"
Test: `tests/test_admin.py` (BotPurge.test_purge_keeps_posts), `tests/test_admin_it.py` (BotPurge.test_purge_keeps_posts) — NEW

#### Scenario: a foreign bot, a person, a bot origin
- **WHEN** bob asks to purge ann's bot, or a request names a person's account, or the request's origin is a bot
- **THEN** refused before the dry run, no buttons, a `refused` journal line, nothing deleted
Test: `tests/test_admin.py` (BotPurge.test_refusals) — NEW

#### Scenario: the server forbids permanent user deletion
- **WHEN** `ServiceSettings.EnableAPIUserDeletion` is off
- **THEN** the dry run is refused naming the setting; when the config cannot be read, the confirmation post says the delete may fail
Test: `tests/test_admin.py` (BotPurge.test_user_deletion_off) — NEW

#### Scenario: a rollback is asked
- **WHEN** someone asks to roll back an executed `bot-purge`
- **THEN** "irreversible", a `refused` journal line, nothing written
Test: `tests/test_admin.py` (BotPurge.test_no_rollback) — NEW

#### Scenario: purged twice
- **WHEN** a second request names a login the server no longer knows
- **THEN** "no such bot — already purged or never was", no buttons, a `refused` journal line
Test: `tests/test_admin.py` (BotPurge.test_already_gone) — NEW

## MODIFIED Requirements

### Requirement: A closed action list and an API path list
The edge SHALL execute only `posts-delete`, `system-messages-delete`, `sidebar-category`, `channel-member-add`, `channel-member-remove`, `bot-create`, `bot-enable`, `bot-delete`, `bot-purge` and rollbacks of their results (`posts-delete`, `system-messages-delete` and `bot-purge` have none).
Anything else, a post in a DM or group message, adding someone to a private channel (`channel-member-add`, the channels of `bot-create` — "ask a member of that channel"), enabling, retiring or purging a bot whose owner is neither the person who asks nor — for a person named in the list — the edge owner (`EDGE_OWNER`; the owner field of a request does not count), a request whose origin is a bot, SHALL end in a refusal with a journal line and no write.
A request outside the list of API methods and paths SHALL be refused before sending; `permanent=true` only for the two post delete actions and, on `DELETE /users/{id}`, only for `bot-purge`.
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
