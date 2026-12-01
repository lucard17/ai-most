## MODIFIED Requirements

### Requirement: A closed action list and an API path list
The edge SHALL execute only `posts-delete`, `system-messages-delete`, `sidebar-category`, `channel-member-add`,
`channel-member-remove`, `bot-create`, `bot-enable`, `bot-delete` and rollbacks of their results. Anything else, a post in
a DM or group message, adding someone to a private channel (`channel-member-add`, the channels of `bot-create` — "ask a
member of that channel"), enabling or retiring a bot whose owner is neither the person who asks nor — for a person named in
the list — the edge owner (`EDGE_OWNER`; the owner field of a request does not count), a request whose origin is a bot,
SHALL end in a refusal with a journal line and no write. A request outside the list of API methods and paths SHALL be
refused before sending; `permanent=true` only for the two delete actions. Who may ask for what — `EDGE_ADMIN_ORIGINS`
(`<action>=<origin>|…;…`, `*` for all), by default the edge owner only. An origin `*` SHALL mean any person; asked through
it, `bot-create` SHALL create a bot only with the asker as its owner, and `bot-enable` and `bot-delete` SHALL act only on
the asker's own bot.

#### Scenario: a request to grant roles
- **WHEN** a request has `action: role-grant`
- **THEN** "is not in the list", no buttons, a `refused` journal line
Test: `tests/test_admin.py` (Refusals.test_closed_list_and_form, Refusals.test_dm_private_channels_and_foreign_bots,
Refusals.test_api_paths, Refusals.test_origins_setting)

#### Scenario: every person asks for their own bot
- **WHEN** `EDGE_ADMIN_ORIGINS=*=l17|sam_daniel;bot-create=*;bot-enable=*;bot-delete=*`, and a request from bob asks to
  retire bob's bot
- **THEN** the confirmation post comes; a request from bob for a bot of ann — `bot-create`, `bot-enable` or `bot-delete` —
  is refused
NEW. Test: `tests/test_admin.py` (AnyPerson.test_retire_own_and_foreign)

## ADDED Requirements

### Requirement: Retiring a bot revokes its tokens first
`bot-delete` SHALL retire the asker's own bot as the server itself deletes bots — `POST /bots/{id}/disable` (Mattermost 12
has no delete endpoint over REST): the bot's live tokens SHALL be revoked before disabling and re-checked, since the server
leaves them active and they would work again after an enable. The account and its posts SHALL stay. A rollback SHALL enable
the bot back within 24 h but MUST NOT bring the tokens back — the owner takes a new one with `/bot-token`; the confirmation
post and the rollback post SHALL say so. The press SHALL count only by the bot's owner, as with `bot-enable`.

#### Scenario: retire and roll back
- **WHEN** a request retires ann's bot with two live tokens, the owner presses, and later asks for a rollback
- **THEN** the dry run lists the bot, "Live tokens: 2 — revoked", the press revokes both and disables the bot
  (`include_deleted` shows `delete_at`), the posts of the bot are untouched; the rollback enables the bot, the tokens stay
  revoked and the post says the owner takes a new one with `/bot-token`
NEW. Test: `tests/test_admin.py` (BotDelete.test_retire_and_rollback)

#### Scenario: a retired bot is not retired twice
- **WHEN** a request retires a bot that is already disabled
- **THEN** "already retired", no buttons
NEW. Test: `tests/test_admin.py` (BotDelete.test_already_retired)
