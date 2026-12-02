# admin Specification

## Purpose
Admin actions in the chat — deleting posts, system messages, sidebar categories for people, channel members, role bots —
without an admin password or token on any owner's machine. A role only ASKS for an action; the edge on the chat server
(already a system admin) makes a dry run, posts the plan with buttons, and executes only after a confirmer's press on that
post. It is the optional built-in plugin `aimost_admin` (off unless `AIMOST_PLUGINS=admin` / `PLUGINS=admin`).

Upstream: the working version's `chat-admin` role (after the D8 freeze point), ported with its company-specific parts as
settings (D18).

## Requirements

### Requirement: The edge executes, the owner's machine only asks
Admin actions SHALL be executed only by the edge with its own bot. The chat address, the confirmers and the admin button
secret SHALL come from the edge's environment (`EDGE_ADMIN_SECRET`, `EDGE_ADMIN_CONFIRMERS`), never from the caller's
settings. `aimost admin request --spec <file>|-` SHALL check the form by the same rules as the edge, post the request with
props `<prefix>_admin` {action, target, why, origin} as the admin role's bot into the log channel, and call
`/<command> <post id>` with that bot (`AIMOST_ADMIN_COMMAND`, default `admin`).

#### Scenario: a request from the owner's machine
- **WHEN** the admin role posts a request and calls the command
- **THEN** the edge posts a dry run with buttons; nothing is executed on the owner's machine
Test: `tests/test_admin.py` (Flow, Requester.test_form_and_send)

### Requirement: The confirmer's press on its own post decides
The confirmation post SHALL show the plan first (channels and people by name, counts, the first targets), then the
rollback or **irreversible**, the fingerprint (sha256 of the normalized target and what it resolved to), who asks and why
(one line in code). Its buttons SHALL be signed with `EDGE_ADMIN_SECRET`, which MUST differ from every other edge key.
Execution SHALL happen only on a press by a confirmer, on that very post (its fingerprint and nonce equal the button's),
within 15 minutes, once, and only if a second dry run gives the same fingerprint. A press after the window SHALL be
refused with a journal line, and the post SHALL say so in the thread: the buttons come off, "⌛ the deadline has passed"
is appended. Only the admin role's bot (`EDGE_ADMIN_REQUESTER`) calls the command, with the command token
(`EDGE_ADMIN_CMD_TOKEN`); the request and the confirmation live in the private log channel (`EDGE_ADMIN_LOG_CHANNEL`).

#### Scenario: the request changed after the post
- **WHEN** the targets changed after the dry run, then the confirmer presses
- **THEN** "the fingerprint does not match", nothing is touched
#### Scenario: a press after the window
- **WHEN** the confirmer presses 16 minutes after the post
- **THEN** an ephemeral refusal, a `refused` journal line, and the post loses its buttons with "⌛ the deadline has passed"

Test: `tests/test_admin.py` (Refusals.test_press_checks, Refusals.test_who_calls_and_where, Refusals.test_old_press_and_no,
Refusals.test_secret_must_be_its_own, TwoStep.test_expired_press)

### Requirement: A copy before, a check after, a rollback
Before writing, the edge SHALL save what changes into its state (`EDGE_ADMIN_STATE`); deleting posts — the copy first,
no copy — no delete, permanently afterwards, no rollback ("irreversible"); the posts of the log channel and of the edge are
never deleted. After writing it SHALL check by reading again and record `done` / `partial N of M` / `error` in the post, the
journal and the log channel. A rollback SHALL go the same way, within 24 h, once, never into a private channel, and remove
only what the edge added (a person's own categories and channels stay). A failure midway SHALL still record the result
and the rollback data of what was done; without the `started` journal line nothing starts.

A failed delete SHALL carry the first API error (status, error id, message; the status alone when the body is not JSON)
into the `partial` line and the edge log. The dry run of a permanent delete SHALL be refused while
`ServiceSettings.EnableAPIPostDeletion` is off (the server would answer 501 to every delete), and SHALL say so in the
confirmation post when the setting could not be read.

Test: `tests/test_admin.py` (DeletionRefusal)

#### Scenario: delete 3 posts
- **WHEN** a request to delete a root (with a reply) and another post, the confirmer presses
- **THEN** the post says **irreversible** before the press; the copy of 3 posts is in the state; all 3 are gone; "done 3 of 3"
Test: `tests/test_admin.py` (Flow, Refusals.test_rollback_limits, Refusals.test_audit_posts_are_not_deleted)

### Requirement: Role bots through the edge
Without an admin token, `aimost bot add` SHALL ask for `bot-create` (owner — `--owner` or the connection's `OWNER`) or, with
`--enable`, for `bot-enable`; for a person's bot (`--owner`) nobody issues a token — they take it with `/bot-token`, put it
into the token file (0600) and run `aimost bot add <role> --admit`. `--enable --owner` SHALL be refused. With `--wait`
the same command SHALL, after posting the request, poll the edge's confirmation post until the edge marks it executed or refused
(`--timeout`, default the confirmation window); on an executed own `bot-create` it SHALL claim the held token, write the
token file (0600), admit the role to `SESSIONS`, restart the bridge and answer with the checked bot's login; on a refusal
or an expiry nothing is written. Without `--wait` the command SHALL post the request and exit as before.

#### Scenario: the role's bot is disabled
- **WHEN** `aimost bot add <role> --enable` and the confirmer presses
- **THEN** its live tokens are revoked first, the bot is enabled; then `/bot-token` and `--admit`

#### Scenario: one command end to end
- **WHEN** `aimost bot add janitor --desc "…" --wait`, the confirmer presses ✅, and the requester claims
- **THEN** the token file exists 0600, the role is in `SESSIONS`, the bridge restarted, the token answers `/users/me`
Test: `tests/test_admin.py` (Flow.test_bot_create_and_enable, Requester.test_bot_add_without_an_admin_token_asks,
Requester.test_wait_claims_and_self_configures, Requester.test_wait_expired_writes_nothing), `tests/test_botadmin.py`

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

### Requirement: A confirmed self-create holds its token for the requester once
After a confirmed `bot-create` that creates a new bot whose owner is the request's origin (a self-request; not `--owner`),
the edge SHALL issue the bot's token and hold it once for the requester in its own state (0600): the value SHALL appear in
no journal line and in no chat post. The holder SHALL be delivered only by the `/admin claim` command, only to the bot that
sent that request post, only once, and only within the confirmation window; a second claim, a foreign caller or a late one
SHALL be refused with a journal line naming the request, never the value. When the window passes unclaimed the held token
SHALL be revoked and removed; `/bot-token` stays the person's way afterwards.

#### Scenario: the requester claims its token
- **WHEN** a `bot-create` request from the `admin` bot was confirmed and that bot calls `/admin claim <request post id>`
- **THEN** the command response (visible to that caller only) carries the token once; a second claim is refused

#### Scenario: a person cannot claim
- **WHEN** a human types the claim command, or the caller is not the requester's bot
- **THEN** a refusal in the response text; the token stays held, no post appears

#### Scenario: nobody claims in time
- **WHEN** the confirmation window passes after a confirmed create with no claim
- **THEN** the held token is revoked and removed; a later claim says "expired", `/bot-token` still works
Test: `tests/test_admin.py` (Claim.test_held_once_for_the_requester, Claim.test_claim_once_and_author),
`tests/test_admin_it.py` (the same chain over the disposable real Mattermost)

### Requirement: bot-create makes a bot through a throwaway account
`bot-create` SHALL create the login as an ordinary account (`POST /users`: the login, e-mail
`<login>@bots.<host of ServiceSettings.SiteURL>`, fallback `bots.invalid`, a generated password used once and never
stored, `disable_welcome_email`), convert it to a bot (`POST /users/<id>/convert_to_bot`), then set the display name and
description (`PUT /bots/<id>`) and assign, team and channels as before. `POST /bots` is not called and not in the path
list: Mattermost refuses it for a bot session regardless of roles, and the edge is a bot session. The plan and the
fingerprint cover the e-mail; the confirmation post shows it.

#### Scenario: a confirmed create makes a bot without POST /bots
- **WHEN** the confirmer presses the confirmation of a `bot-create`
- **THEN** the login exists as a bot with that owner, name and channels, and the calls contain no `POST /bots`
Test: `tests/test_admin.py` (TwoStep.test_create_is_two_step)

#### Scenario: a failure before the conversion rolls the user back
- **WHEN** the conversion to a bot fails midway
- **THEN** the result says "failure midway", the undo data names the half-made user, and the rollback removes that user
  instead of disabling a bot
Test: `tests/test_admin.py` (TwoStep.test_half_made_rollback)

### Requirement: The edge proves its admin rights at start
With the admin plugin enabled, the edge SHALL check its token against an endpoint that needs `manage_system`
(`GET /config`) before it listens; a refusal stops the start with that reason (`aimost edge check` prints the same).

#### Scenario: the token cannot manage the system
- **WHEN** `GET /config` answers 403
- **THEN** the edge does not start: "…no rights to manage the system…"
Test: `tests/test_admin.py` (TwoStep.test_startup_check)

### Requirement: A command-formed request carries the server's caller
When the [edge](../../../docs/glossary.md#edge) forms an admin request itself from a slash command, the request's
[origin](../../../docs/glossary.md#origin) SHALL be the user the command
callback carried — never a field sent by a client. The `EDGE_ADMIN_ORIGINS` check, the
[confirmers](../../../docs/glossary.md#confirmer), the fingerprint and the window SHALL apply to such a request
unchanged. A client-sent request keeps today's rules; its exit-2 path (no
bot of the admin role on the machine) SHALL name `/bot add` as the way for a person without a bot.

#### Scenario: the asker cannot be chosen
- **WHEN** a `/bot add` request reaches the executor
- **THEN** origin and owner are the same server-verified login and the «only for the person who asks» check passes
  by construction; nothing in the request body was taken from a client file
Test: `tests/test_commands.py` (BotAdd asserts the executor sees origin == caller)

### Requirement: A created bot is announced to its owner by the edge
After executing a `bot-create` that was formed from `/bot add`, the edge SHALL open a direct
message to the owner from its own bot: the bot exists, the person is its owner, `/bot-token <name>` gives the key, and
one line says how the owner adds the bot to a channel (the bot joins none by itself). The post MUST NOT carry the
token or any secret. The [journal](../../../docs/glossary.md#journal) line stays as for any executed action; a failed DM
is logged and does not undo the creation.

#### Scenario: the person learns the fact from code
- **WHEN** the confirmer's ✅ executed a command-formed `bot-create`
- **THEN** the owner's DM arrives from the edge naming `/bot-token <name>`, with no session turn anywhere after the press
Test: `tests/test_admin.py`, `tests/integration/`

### Requirement: A bot prefix claim is a command-formed request bound in the journal
A confirmed bot prefix claim SHALL be recorded in the edge journal with the claimant's user id, the token and the state
transitions (recorded, confirmed, claimed, refused), and it SHALL carry the caller's id from the command callback —
never a client-declared field. The card for a claim SHALL name the claimant and the token, travel the same window,
fingerprint and confirmer checks as any admin request, and every answer to the claimant on this path SHALL be posted
by the [edge](../../../docs/glossary.md#edge)'s code.

#### Scenario: every bridge is down
- **WHEN** no bridge or session of any machine is running, the edge is up, and a person walks `/bot prefix` from the
  call to a confirmed claim and then orders a bot under it
- **THEN** recording, confirmation, the claim answer and the order's recording answer all arrive — no session turn
  was needed
Test: `tests/test_admin.py` (the chain with no bridge process, BotPrefix); `tests/integration/` (disposable server,
bridge never started)
