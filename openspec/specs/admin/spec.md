# admin Specification

## Purpose
[Admin actions](../../../docs/glossary.md#admin-action) in the chat — deleting posts, system messages, sidebar categories for people, channel members, role bots — without an admin password or token on any owner's machine.
A role only ASKS for an action; the edge on the chat server (already a system admin) makes a dry run, posts the plan with buttons, and executes only after a confirmer's press on that post.
It is the optional built-in plugin `aimost_admin` (off unless `AIMOST_PLUGINS=admin` / `PLUGINS=admin`).

Upstream: the working version's `chat-admin` role (after the D8 freeze point), ported with its company-specific parts as settings (D18).

## Requirements

### Requirement: The edge executes, the owner's machine only asks
Admin actions SHALL be executed only by the edge with its own bot.
The chat address, the confirmers and the admin button secret SHALL come from the edge's environment (`EDGE_ADMIN_SECRET`, `EDGE_ADMIN_CONFIRMERS`), never from the caller's settings.
`aimost admin request --spec <file>|-` SHALL check the form by the same rules as the edge, post the request with props `<prefix>_admin` {action, target, why, origin} as the admin role's bot into the log channel, and call `/<command> <post id>` with that bot (`AIMOST_ADMIN_COMMAND`, default `admin`).

#### Scenario: a request from the owner's machine
- **WHEN** the admin role posts a request and calls the command
- **THEN** the edge posts a dry run with buttons; nothing is executed on the owner's machine
Test: `tests/test_admin.py` (Flow, Requester.test_form_and_send)

### Requirement: The confirmer's press on its own post decides
The confirmation post SHALL show the plan first (channels and people by name, counts, the first targets), then the rollback or **irreversible**, the fingerprint (sha256 of the normalized target and what it resolved to), who asks and why (one line in code).
Its buttons SHALL be signed with `EDGE_ADMIN_SECRET`, which MUST differ from every other edge key.
Execution SHALL happen only on a press by a confirmer, on that very post (its fingerprint and nonce equal the button's), within 15 minutes, once, and only if a second dry run gives the same fingerprint.
A press after the window SHALL be refused with a journal line, and the post SHALL say so in the thread: the buttons come off, "⌛ the deadline has passed" is appended.
Only the admin role's bot (`EDGE_ADMIN_REQUESTER`) calls the command, with the command token (`EDGE_ADMIN_CMD_TOKEN`); the request and the confirmation live in the private log channel (`EDGE_ADMIN_LOG_CHANNEL`).

#### Scenario: the request changed after the post
- **WHEN** the targets changed after the dry run, then the confirmer presses
- **THEN** "the fingerprint does not match", nothing is touched
#### Scenario: a press after the window
- **WHEN** the confirmer presses 16 minutes after the post
- **THEN** an ephemeral refusal, a `refused` journal line, and the post loses its buttons with "⌛ the deadline has passed"

Test: `tests/test_admin.py` (Refusals.test_press_checks, Refusals.test_who_calls_and_where, Refusals.test_old_press_and_no, Refusals.test_secret_must_be_its_own, TwoStep.test_expired_press)

### Requirement: A copy before, a check after, a rollback
Before writing, the *[edge](../../../docs/glossary.md#edge)* SHALL save what changes into its state (`EDGE_ADMIN_STATE`); deleting posts — the copy first, no copy — no delete, permanently afterwards, no rollback ("irreversible").
The audit is the admin log channel and the *edge*'s *[journal](../../../docs/glossary.md#journal)*: a post of the log channel is never deleted, and a post of the *[edge account](../../../docs/glossary.md#edge-account)* elsewhere only as "posts-delete takes the *edge*'s finished posts" allows.
After writing it SHALL check by reading again and record `done` / `partial N of M` / `error` in the post, the journal and the log channel.
A rollback SHALL go the same way, within 24 h, once, never into a private channel, and remove only what the *edge* added (a person's own categories and channels stay).

A failure midway SHALL still record the result and the rollback data of what was done; without the `started` journal line nothing starts.
A failed delete SHALL carry the first API error (status, error id, message; the status alone when the body is not JSON) into the `partial` line and the *edge* log.
The dry run of a permanent delete SHALL be refused while `ServiceSettings.EnableAPIPostDeletion` is off (the server would answer 501 to every delete), and SHALL say so in the confirmation post when the setting could not be read.

**Undo by the reverse action.** `bot-enable`, `bot-delete`, `bot-rename` and `bot-prefix-rename` SHALL have no rollback: each is undone by the reverse action, pressed like any other.
Their result post SHALL name the requests that undo it — `/bot rename <new> <old>`, `bot-enable` for a retired *[bot](../../../docs/glossary.md#bot)*, or for a prefix rename `/bot rename --all <new_prefix> <prefix>`.
When the *bot owner* already had *bots* under `<new_prefix>-` before the press, that `--all` would move them too, so a prefix rename's way back SHALL then be named pair by pair, one `/bot rename <new> <old>` for each renamed *bot*.

Test: `tests/test_admin.py` (DeletionRefusal, BotRename.test_no_rollback_the_reverse_is_named, BotPrefixRename.test_the_way_back_is_per_pair_when_the_new_prefix_had_bots)

#### Scenario: delete 3 posts
- **WHEN** a request to delete a root (with a reply) and another post, the *[confirmer](../../../docs/glossary.md#confirmer)* presses
- **THEN** the post says **irreversible** before the press; the copy of 3 posts is in the state; all 3 are gone; "done 3 of 3"
Test: `tests/test_admin.py` (Flow, Refusals.test_rollback_limits, Refusals.test_audit_posts_are_not_deleted)

#### Scenario: a post of the log channel
- **WHEN** a request names a post of the admin log channel, by any author
- **THEN** refused in the dry run, "post <id> is in the admin log: the audit is not deleted"
Test: `tests/test_admin.py` (Refusals.test_audit_posts_are_not_deleted)

#### Scenario: a rename is undone by the reverse rename
- **WHEN** Ivan's *bot* @ivan-review was renamed to @code-helper, and a rollback of that result is asked for
- **THEN** the rollback is refused as "no rollback: ask for the reverse action"; the result post of the rename named `/bot rename code-helper ivan-review`, and that request goes through a *confirmer*'s press like the first one
Test: `tests/test_admin.py` (BotRename.test_no_rollback_the_reverse_is_named)

### Requirement: Role bots through the edge
Without an admin token, `aimost bot add` SHALL ask for `bot-create` (bot owner — `--owner` or the connection's `OWNER`) or, with `--enable`, for `bot-enable`; for a person's bot (`--owner`) nobody issues a token — they take it with `/bot-token`, put it into the token file (0600) and run `aimost bot add <role> --admit`.
`--enable --owner` SHALL be refused.
With `--wait` the same command SHALL, after posting the request, poll the edge's confirmation post until the edge marks it executed or refused (`--timeout`, default the confirmation window); on an executed own `bot-create` it SHALL claim the held token, write the token file (0600), admit the role to `SESSIONS`, restart the bridge and answer with the checked bot's login; on a refusal or an expiry nothing is written.
Without `--wait` the command SHALL post the request and exit as before.

#### Scenario: the role's bot is disabled
- **WHEN** `aimost bot add <role> --enable` and the confirmer presses
- **THEN** its live tokens are revoked first, the bot is enabled; then `/bot-token` and `--admit`

#### Scenario: one command end to end
- **WHEN** `aimost bot add janitor --desc "…" --wait`, the confirmer presses ✅, and the requester claims
- **THEN** the token file exists 0600, the role is in `SESSIONS`, the bridge restarted, the token answers `/users/me`
Test: `tests/test_admin.py` (Flow.test_bot_create_and_enable, Requester.test_bot_add_without_an_admin_token_asks, Requester.test_wait_claims_and_self_configures, Requester.test_wait_expired_writes_nothing), `tests/test_botadmin.py`

### Requirement: A closed action list and an API path list
The *edge* SHALL execute only `posts-delete`, `system-messages-delete`, `sidebar-category`, `channel-member-add`, `channel-member-remove`, `bot-create`, `bot-enable`, `bot-delete`, `bot-rename`, `bot-prefix-rename` and `user-invite`.
Of these, only `sidebar-category`, `channel-member-add`, `channel-member-remove` and `bot-create` SHALL have a rollback of their results.

**Refusals.** These SHALL end in a refusal with a journal line and no write:
- anything else, and a post in a DM or group message;
- adding someone to a private channel (`channel-member-add`, the channels of `bot-create` — "ask a member of that channel");
- enabling, retiring or renaming a *bot* whose *[bot owner](../../../docs/glossary.md#bot-owner)* is neither the person who asks nor, for a person named for that action in `EDGE_ADMIN_ORIGINS` by name, the *[edge owner](../../../docs/glossary.md#edge-owner)* (`EDGE_OWNER`); the `owner` field of a request does not count;
- a request whose *[origin](../../../docs/glossary.md#origin)* is a *bot*.

**API paths.** A request outside the list of API methods and paths SHALL be refused before sending:
- `permanent=true` only for the two delete actions;
- `PUT /bots/{id}` only for `bot-create`, its rollback, `bot-rename` and `bot-prefix-rename`;
- `GET /bots` with `include_deleted` only for `bot-prefix-rename`;
- `GET /bots/{id}` with `include_deleted` also for `bot-rename` and `bot-prefix-rename`, to read the *bot owner* of the holder of a login;
- `POST /users` also for `user-invite`, and the paths of an invitation only for `user-invite` ("An invitation touches only its own paths").

**Who may ask.** Who may ask for what is `EDGE_ADMIN_ORIGINS` (`<action>=<origin>|…;…`, `*` for all), by default the *edge owner* only.
An origin `*` SHALL mean any person, except for `user-invite`, which refuses it.
Asked through `*`, `bot-create` SHALL create a *bot* only with the asker as its *bot owner*; `bot-enable`, `bot-delete` and `bot-rename` SHALL act only on the asker's own *bot*, and `bot-prefix-rename` only on the asker's own *bots*.

Test: `tests/test_admin.py` (Refusals.test_closed_list_and_form, Refusals.test_dm_private_channels_and_foreign_bots, Refusals.test_api_paths, Refusals.test_origins_setting)

#### Scenario: a request to grant roles
- **WHEN** a request has `action: role-grant`
- **THEN** "is not in the list", no buttons, a `refused` journal line
Test: `tests/test_admin.py` (Refusals.test_closed_list_and_form, Refusals.test_dm_private_channels_and_foreign_bots, Refusals.test_api_paths, Refusals.test_origins_setting)

#### Scenario: every person asks for their own bot
- **WHEN** `EDGE_ADMIN_ORIGINS=*=ann|carol;bot-create=*;bot-enable=*;bot-delete=*;bot-rename=*;bot-prefix-rename=*`, and a request from bob asks to retire or rename bob's *bot* or move bob's *bots* to bob's other prefix
- **THEN** the confirmation post comes; a request from bob for a *bot* of ann — `bot-create`, `bot-enable`, `bot-delete`, `bot-rename` or `bot-prefix-rename` with ann as the *bot owner* — is refused
Test: `tests/test_admin.py` (AnyPerson.test_retire_own_and_foreign, AnyPerson.test_rename_own_and_foreign, AnyPerson.test_prefix_rename_own_and_foreign)

#### Scenario: a bot patch outside the bot actions
- **WHEN** `bot-delete`, `channel-member-remove` or `sidebar-category` sends `PUT /bots/{id}`, or `bot-create` reads `GET /bots?include_deleted=true`
- **THEN** refused before sending: "outside the list"
Test: `tests/test_admin.py` (Refusals.test_api_paths)

#### Scenario: an invitation asked for through the any-person origin
- **WHEN** `EDGE_ADMIN_ORIGINS=*=alice;user-invite=*` is set and a request for `user-invite` is formed
- **THEN** the *edge* answers that `user-invite` does not accept the origin `*`, and no *[card](../../../docs/glossary.md#card)* is posted
Test: `tests/test_admin.py` (UserInvite.test_any_person_origin_is_refused)

### Requirement: Retiring a bot revokes its tokens first
`bot-delete` SHALL retire the asker's own *bot* as the server itself deletes *bots* — `POST /bots/{id}/disable` (Mattermost 12 has no delete endpoint over REST): the *bot*'s live tokens SHALL be revoked before disabling and re-checked, since the server leaves them active and they would work again after an enable.
The account and its posts SHALL stay.
A retired *bot* comes back by `bot-enable`, without its tokens — the *bot owner* takes a new one with `/bot-token`; the confirmation post and the result post SHALL say so.
The press of `bot-delete` and of `bot-enable` SHALL be a *confirmer*'s by the rule of `bot-rename`, the asker's request being the *bot owner*'s consent.

Test: `tests/test_admin.py` (BotDelete.test_a_confirmer_presses, BotEnable.test_a_confirmer_presses, BotRename.test_a_named_asker_does_not_press_for_another_persons_bot)

#### Scenario: retire, then enable again
- **WHEN** a request retires ann's *bot* with two live tokens, a *confirmer* presses, and later ann asks for `bot-enable` of it
- **THEN** the dry run lists the *bot*, "Live tokens: 2 — revoked", the press revokes both and disables the *bot* (`include_deleted` shows `delete_at`), the posts of the *bot* are untouched, and the result post names `bot-enable`; after a *confirmer*'s press of the enable the *bot* is enabled, the tokens stay revoked and the post says ann takes a new one with `/bot-token`
Test: `tests/test_admin.py` (BotDelete.test_retire_then_enable)

#### Scenario: a retired bot is not retired twice
- **WHEN** a request retires a *bot* that is already disabled
- **THEN** "already retired", no buttons
Test: `tests/test_admin.py` (BotDelete.test_already_retired)

### Requirement: A confirmed self-create holds its token for the requester once
After a confirmed `bot-create` that creates a new bot whose bot owner is the request's origin (a self-request; not `--owner`), the edge SHALL issue the bot's token and hold it once for the requester in its own state (0600): the value SHALL appear in no journal line and in no chat post.
The holder SHALL be delivered only by the `/admin claim` command, only to the bot that sent that request post, only once, and only within the confirmation window; a second claim, a foreign caller or a late one SHALL be refused with a journal line naming the request, never the value.
When the window passes unclaimed the held token SHALL be revoked and removed; `/bot-token` stays the person's way afterwards.

#### Scenario: the requester claims its token
- **WHEN** a `bot-create` request from the `admin` bot was confirmed and that bot calls `/admin claim <request post id>`
- **THEN** the command response (visible to that caller only) carries the token once; a second claim is refused

#### Scenario: a person cannot claim
- **WHEN** a human types the claim command, or the caller is not the requester's bot
- **THEN** a refusal in the response text; the token stays held, no post appears

#### Scenario: nobody claims in time
- **WHEN** the confirmation window passes after a confirmed create with no claim
- **THEN** the held token is revoked and removed; a later claim says "expired", `/bot-token` still works
Test: `tests/test_admin.py` (Claim.test_held_once_for_the_requester, Claim.test_claim_once_and_author), `tests/test_admin_it.py` (the same chain over the disposable real Mattermost)

### Requirement: bot-create makes a bot through a throwaway account
`bot-create` SHALL create the login as an ordinary account (`POST /users`: the login, e-mail `<login>@bots.<host of ServiceSettings.SiteURL>`, fallback `bots.invalid`, a generated password used once and never stored, `disable_welcome_email`), convert it to a bot (`POST /users/<id>/convert_to_bot`), then set the display name and description (`PUT /bots/<id>`) and assign, team and channels as before.
`POST /bots` is not called and not in the path list: Mattermost refuses it for a bot session regardless of roles, and the edge is a bot session.
The plan and the fingerprint cover the e-mail; the confirmation post shows it.

#### Scenario: a confirmed create makes a bot without POST /bots
- **WHEN** the confirmer presses the confirmation of a `bot-create`
- **THEN** the login exists as a bot with that owner, name and channels, and the calls contain no `POST /bots`
Test: `tests/test_admin.py` (TwoStep.test_create_is_two_step)

#### Scenario: a failure before the conversion rolls the user back
- **WHEN** the conversion to a bot fails midway
- **THEN** the result says "failure midway", the undo data names the half-made user, and the rollback removes that user instead of disabling a bot
Test: `tests/test_admin.py` (TwoStep.test_half_made_rollback)

### Requirement: The edge proves its admin rights at start
With the admin plugin enabled, the edge SHALL check its token against an endpoint that needs `manage_system` (`GET /config`) before it listens; a refusal stops the start with that reason (`aimost edge check` prints the same).

#### Scenario: the token cannot manage the system
- **WHEN** `GET /config` answers 403
- **THEN** the edge does not start: "…no rights to manage the system…"
Test: `tests/test_admin.py` (TwoStep.test_startup_check)

### Requirement: A command-formed request carries the server's caller
When the [edge](../../../docs/glossary.md#edge) forms an admin request itself from a slash command, the request's [origin](../../../docs/glossary.md#origin) SHALL be the user the command callback carried — never a field sent by a client.
The `EDGE_ADMIN_ORIGINS` check, the [confirmers](../../../docs/glossary.md#confirmer), the fingerprint and the window SHALL apply to such a request unchanged.
A client-sent request keeps today's rules; its exit-2 path (no bot of the admin role on the machine) SHALL name `/bot add` as the way for a person without a bot.

#### Scenario: the asker cannot be chosen
- **WHEN** a `/bot add` request reaches the executor
- **THEN** origin and owner are the same server-verified login and the «only for the person who asks» check passes by construction; nothing in the request body was taken from a client file
Test: `tests/test_commands.py` (BotAdd asserts the executor sees origin == caller)

### Requirement: A created bot is announced to its owner by the edge
After executing a `bot-create` that was formed from `/bot add`, the edge SHALL open a direct message to the new bot's bot owner from its own bot: the bot exists, the person is its bot owner, `/bot-token <name>` gives the key, and one line says how they add the bot to a channel (the bot joins none by itself).
The post MUST NOT carry the token or any secret.
The [journal](../../../docs/glossary.md#journal) line stays as for any executed action; a failed DM is logged and does not undo the creation.

#### Scenario: the person learns the fact from code
- **WHEN** the confirmer's ✅ executed a command-formed `bot-create`
- **THEN** the owner's DM arrives from the edge naming `/bot-token <name>`, with no session turn anywhere after the press
Test: `tests/test_admin.py`, `tests/integration/`

### Requirement: A bot prefix claim is a command-formed request bound in the journal
A confirmed bot prefix claim SHALL be recorded in the edge journal with the claimant's user id, the token and the state transitions (recorded, confirmed, claimed, refused), and it SHALL carry the caller's id from the command callback — never a client-declared field.
The card for a claim SHALL name the claimant and the token, travel the same window, fingerprint and confirmer checks as any admin request, and every answer to the claimant on this path SHALL be posted by the [edge](../../../docs/glossary.md#edge)'s code.

#### Scenario: every bridge is down
- **WHEN** no bridge or session of any machine is running, the edge is up, and a person walks `/bot prefix` from the call to a confirmed claim and then orders a bot under it
- **THEN** recording, confirmation, the claim answer and the order's recording answer all arrive — no session turn was needed
Test: `tests/test_admin.py` (the chain with no bridge process, BotPrefix); `tests/integration/` (disposable server, bridge never started)

### Requirement: Renaming a bot keeps its account
`bot-rename` SHALL change the login of the asker's own *bot* in place, so that the *bot* keeps its user id, *bot owner*, tokens, posts, threads and channel memberships.
The *edge* SHALL send `PUT /bots/{id}` with the new `username`, with the new `display_name` only when the display name equals the old login, and MUST NOT send `description`.

**The request.** The target SHALL be `{"username", "new_username"}` and MAY carry `"drop_prefix": true`.
The request SHALL be formed by the asking role's *bot* or by `/bot rename` (commands spec).
Ownership and origin SHALL follow `bot-delete`:
- "own" is checked against the server and never taken from the request;
- an origin `*` acts only on the asker's own *bot*;
- a person named for this action in `EDGE_ADMIN_ORIGINS` by name, not through `*`, may also rename a *bot* of the *edge owner*.

**The press.** A *confirmer* SHALL press, as for every other *[admin action](../../../docs/glossary.md#admin-action)*; the asker's request is the *bot owner*'s consent.
When the *bot owner* is not the asker — a person named for the action acting for the *[edge owner](../../../docs/glossary.md#edge-owner)*'s *bot* — the asker's own press SHALL NOT count and SHALL leave the *card* alive: another *confirmer* presses it, as for `user-invite`.

**Refusals.** The dry run SHALL refuse only what the server or ownership forbids, with a `refused` journal line and no buttons:
- a person's account;
- a *bot* owned by someone else;
- a disabled *bot* ("enable it first");
- a new name equal to the old one;
- a new name outside the server's username rule: 1 to 64 of `a-z0-9._-`, not `all`, `channel`, `matterbot` or `system`;
- a new name any user or *bot* already holds.

**Explained, then decided.** Any free name SHALL pass the dry run: under the *bot owner*'s own prefix, under none, or under another prefix.
Whether the name is a fit is the *confirmer*'s call, so the *card* SHALL say in words what the asker wants — "Ivan renames his *bot* @ivan-review to @code-helper" — and what a *confirmer* should know:
- a new name under a prefix that is another person's login, a *[bot prefix](../../../docs/glossary.md#bot-prefix)* another person holds, or another person's latest claim, naming that person;
- a bare name with no prefix, which others may want too.

**Dropping the prefix.** With `drop_prefix` the new name SHALL be exactly the old name without `<p>-`, and nothing else.
Here `<p>` is the longest prefix of the old name that the *bot owner*'s login or a prefix the *bot owner* holds supplies.
A *bot* whose name carries no such prefix SHALL be refused with the reason "has no prefix to drop"; the requester reports it with the exit code 10. The dry run of a drop SHALL also say:
- that a mention of the old login reaches nobody afterwards;
- that the directory shows the *bot* as "shared" until it is built another way;
- when it is the *bot owner*'s last live *bot* under a claimed prefix, that the claim is released at once;
- how many live *bots* keep the prefix.

**The dry run** SHALL list:
- the old and the new login, and whether the display name changes;
- what stays: id, tokens, posts, threads, channels, *bot owner*;
- that old posts keep the text `@<old>`;
- the *edge*'s own settings that name the old login, as residue for its admin.

**The check.** After the patch the *edge* SHALL read again and record `done` only when `GET /users/{id}` answers the new login and `GET /users/username/<old>` answers 404 — not found.

**The result post** SHALL name the reverse request, `/bot rename <new> <old>`, and the *bot owner*'s local step.
The local command takes roles, as the CLI's single form does: when both names carry the *bot owner*'s prefix `<p>`, it SHALL be `aimost bot rename <old role> <new role> [--prefix <p>] --local --apply` with `<p>-` taken off both.
Any other new name has no CLI form, and the post SHALL say so: the role's token file and the login in `BOT_SERVICE` are changed by hand and the *[bridge](../../../docs/glossary.md#bridge)* restarted.
For a drop it SHALL also say that the *bridge* must be restarted to learn the new login, and that `BOT_SERVICE`, if it names the login, is changed by hand.

Test: `tests/test_admin.py` (BotRename, BotRename.test_a_confirmer_presses), `tests/test_admin_it.py` (BotRename, on the disposable Mattermost)

#### Scenario: rename the asker's own bot
- **WHEN** ann asks to rename her *bot* @ann-ext-ai, display name `ann-ext-ai`, to @ann-ai-delegate, and a *confirmer* presses ✅
- **THEN** the dry run lists both logins and "id, tokens, posts, threads, channels — stay"; after the press `GET /users/{id}` answers `ann-ai-delegate` with display name `ann-ai-delegate`, `GET /users/username/ann-ext-ai` answers 404, the description is unchanged, and the post reads "done 1 of 1"
Test: `tests/test_admin.py` (BotRename.test_rename_own)

#### Scenario: a display name the owner chose
- **WHEN** the *bot*'s display name is `Delegate` and it is renamed
- **THEN** the patch carries no `display_name` and the display name stays `Delegate`
Test: `tests/test_admin.py` (BotRename.test_display_name_kept)

#### Scenario: refusals before the dry run
- **WHEN** a request renames bob's *bot* from ann, or a person's account, or a disabled *bot*, or to the same name, or to `channel`, or to a name a person holds
- **THEN** each is refused naming its reason, no buttons, a `refused` journal line, nothing patched
Test: `tests/test_admin.py` (BotRename.test_refusals)

#### Scenario: the card explains, the confirmer decides
- **WHEN** Ivan asks to rename @ivan-review to @code-helper, and with another request @ivan-deploy to @ann-deploy
- **THEN** both pass the dry run; the first *card* says "Ivan renames his *bot* @ivan-review to @code-helper" and notes a bare name; the second notes that `ann` is another person's login; each goes through only on a *confirmer*'s ✅, and ❌ ends it with nothing patched
Test: `tests/test_admin.py` (BotRename.test_the_card_explains_any_free_name)

#### Scenario: on a real server
- **WHEN** on the disposable Mattermost a *bot* with a live token, a post mentioning it and a channel membership is renamed through the *edge*
- **THEN** the same token answers `GET /users/me` with the new login, the *bot* is still a member of the channel, its post is unchanged, and whether a system post appeared is recorded
Test: `tests/test_admin_it.py` (BotRename.test_rename_on_a_real_server)

#### Scenario: drop the prefix of the asker's own bot
- **WHEN** ann asks with `drop_prefix` to rename her *bot* @ann-ai-most to @ai-most and a *confirmer* presses ✅
- **THEN** the same id answers `ai-most`, `GET /users/username/ann-ai-most` answers 404, the token still answers `GET /users/me`, the journal says `done`, and the result post names `/bot rename ai-most ann-ai-most` and the *bridge* restart
Test: `tests/test_admin.py` (BotRename.test_drop_prefix)

#### Scenario: a drop takes the prefix off and nothing else
- **WHEN** a request with `drop_prefix` renames @ann-ai-most to @ann-ai-delegate or to `ai-most-2`, or a *bot* whose name carries no prefix of its *bot owner*, or to a bare name any user or *bot* holds
- **THEN** each is refused naming its reason, the *bot* with no prefix with "has no prefix to drop", no buttons, a `refused` journal line, nothing patched
Test: `tests/test_admin.py` (BotRename.test_drop_prefix_refusals)

#### Scenario: a drop of the last bot under a claimed prefix
- **WHEN** ann holds the claimed prefix `ep` with the one live *bot* @ep-review, and the drop of @ep-review is pressed
- **THEN** the dry run named the released claim, and afterwards another person's claim of `ep` proceeds like a first claim
Test: `tests/test_admin.py` (BotRename.test_drop_last_bot_frees_the_claim)

#### Scenario: a drop on a real server
- **WHEN** on the disposable Mattermost a *bot* with a live token and a channel membership drops its prefix through the *edge*
- **THEN** the same token answers the bare login and the membership stays
Test: `tests/test_admin_it.py` (BotRename.test_drop_prefix_on_a_real_server)

### Requirement: A prefix rename moves all of an owner's bots by one press
`bot-prefix-rename` SHALL take `{"owner", "prefix", "new_prefix"}` and rename every *bot* of the batch from `<prefix>-<rest>` to `<new_prefix>-<rest>`, by the patch and the read-back of `bot-rename`.

**Who.** The target's `owner` — the *bot owner* of the batch — SHALL be the asker, or the *edge owner* for a person named for this action in `EDGE_ADMIN_ORIGINS` by name.
A *confirmer* SHALL press, by the rule of `bot-rename`.

**The batch.** The *edge* SHALL derive the batch from the server and never take it from the request.
It is every *bot*, enabled or disabled, whose `owner_id` is that *bot owner*'s and whose login starts with `<prefix>-`, except one under a longer prefix that *bot owner* holds; it is read by `GET /bots?include_deleted=true` page by page.
A person's account, a *bot* of another *bot owner* and a shared *bot* MUST NOT be in it.
A disabled *bot* of the batch SHALL be renamed like an enabled one and stay disabled; its pair SHALL carry the marker "disabled" on the *card* and in the journal line.

**The new prefix.** `new_prefix` SHALL NOT equal `prefix`.
Any other prefix SHALL pass the dry run; as for `bot-rename`, the *card* SHALL say what the asker wants and what a *confirmer* should know:
- a `new_prefix` that is not the *bot owner*'s login, a prefix they hold or their latest claim, with the hint `/bot prefix <new_prefix>` — or, when another person holds it or claimed it last, that such a claim is refused or takes it from that person;
- a `new_prefix` that is another person's login, a prefix another person holds or another person's latest claim, naming that person.

**Refusals.** The dry run SHALL refuse the whole batch, with a `refused` journal line, no buttons and no write, when:
- the batch is empty;
- `new_prefix` equals `prefix`;
- any target login fails the server's username rule, or is held by any user or *bot* other than the same *bot*.

**What the press confirms.** Otherwise one *[request card](../../../docs/glossary.md#request-card)* with one ✅ SHALL list:
- every `@<prefix>-<rest> → @<new_prefix>-<rest>` pair;
- the *bots* that stay, and why;
- the *edge*'s own settings that name an old login, as residue.

Its fingerprint SHALL bind the pairs with the *bot* ids, so a batch changed between the *card* and the press is refused at the press.

**Execution.** The *edge* SHALL patch the pairs in the order of the old logins.
It SHALL write one journal line for the batch — `done n of n`, or `partial` with `done k of n` naming the pair that failed — with the pairs and ids in its data.
A later request for the same prefixes SHALL name a pair whose *bot* already answers the new login with the same id as renamed earlier, and rename the rest.
The result post SHALL name the way back — `/bot rename --all <new_prefix> <prefix>`, or pair by pair when the *bot owner* already had *bots* under `<new_prefix>-` ("Undo by the reverse action") — and `aimost bot rename --all <prefix> <new_prefix> --local --apply` for the *bot owner*'s local state.

**The old prefix.** After the last pair the old prefix SHALL be held by nobody at once, by the existing rule: a prefix is held while its claimant owns a live *bot* carrying it.
There is no hold period, and nothing SHALL be written for it; a later claim of it by any person SHALL proceed like a first claim.

Test: `tests/test_admin.py` (BotPrefixRename, BotPrefixRename.test_a_confirmer_presses), `tests/test_admin_it.py` (BotPrefixRename, on the disposable Mattermost)

#### Scenario: one card for the whole batch
- **WHEN** ann, who claimed `pn`, asks to move her *bots* from `ep` to `pn`, owning @ep-review and @ep-deploy, and a *confirmer* presses ✅
- **THEN** one *card* lists both pairs with one ✅; after the press both *bots* answer their new logins with their old ids, the journal holds one line "done 2 of 2", the result post names `/bot rename --all pn ep`, and ann's `ep` is held by nobody
Test: `tests/test_admin.py` (BotPrefixRename.test_one_card_whole_batch)

#### Scenario: a disabled bot moves with the batch
- **WHEN** ann owns @ep-review and a disabled @ep-old, and asks to move her *bots* from `ep` to `pn`
- **THEN** the batch is read with `include_deleted=true`; the *card* lists @ep-old → @pn-old marked "disabled" next to @ep-review → @pn-review; after the press @pn-old answers with its old id and is still disabled, the journal line says "done 2 of 2" with the marker, and no login under `ep-` is left to ann
Test: `tests/test_admin.py` (BotPrefixRename.test_disabled_bot_included)

#### Scenario: the old prefix is released at once
- **WHEN** ann's batch from `ep` to `pn` is done and bob calls `/bot prefix ep` a minute later
- **THEN** `prefix_holder("ep")` answers nobody and bob's claim proceeds like a first claim; no hold record exists for `ep`
Test: `tests/test_admin.py` (BotPrefixRename.test_old_prefix_released_at_once)

#### Scenario: refused as a whole
- **WHEN** @pn-review is a person's login, or ann owns no *bot* under `ep-`, or the request moves bob's @ep-x
- **THEN** each is refused naming its reason, no buttons, a `refused` journal line, no *bot* patched; bob's @ep-x is never in ann's batch
Test: `tests/test_admin.py` (BotPrefixRename.test_refusals)

#### Scenario: a prefix that is not ann's
- **WHEN** ann asks to move her *bots* from `ep` to `pn`, and `pn` is held by bob
- **THEN** the dry run passes; the *card* says that `pn` is not ann's and is held by bob, with the hint `/bot prefix pn`; the batch moves only on a *confirmer*'s ✅
Test: `tests/test_admin.py` (BotPrefixRename.test_the_card_explains_the_prefix)

#### Scenario: a partial batch, asked again
- **WHEN** the patch of @ep-review failed after @ep-deploy was renamed, and ann asks again
- **THEN** the first journal line is `partial` "done 1 of 2"; the second *card* names @pn-deploy as renamed earlier and lists only @ep-review → @pn-review
Test: `tests/test_admin.py` (BotPrefixRename.test_partial_then_rest)

#### Scenario: the batch changed before the press
- **WHEN** ann creates @ep-new between the *card* and the press
- **THEN** the press is refused because the pairs no longer match the *card*, and nothing is patched
Test: `tests/test_admin.py` (BotPrefixRename.test_changed_before_press)

### Requirement: A person is created only by an approved request the edge formed itself
`user-invite` SHALL create one account in one team: the target is `{"team", "login", "email", "role", "channels"}`, `role` is `member` (the only role of the first version) and `channels` are public channels of that team.
The [edge](../../../docs/glossary.md#edge) SHALL accept `user-invite` only from a request it formed itself from a slash command: the [origin](../../../docs/glossary.md#origin) is the user the callback carried, and the request post MUST be authored by the edge's own bot.
A request that arrives through `aimost admin request`, from any other bot, from a session or from a file SHALL be refused with a `refused` [journal](../../../docs/glossary.md#journal) line and no card — so a turn started by a peer's post, which may only read, cannot create a person.
The execution SHALL happen only on a press by a [confirmer](../../../docs/glossary.md#confirmer) on that card, within the window, once, under the fingerprint rules of every admin action; the fingerprint covers the address, the login, the role and the channels.
The card SHALL show who asks, the login, the address, the role, the channels, that the account is created at once with a [one-time password](../../../docs/glossary.md#one-time-password) handed to the one who presses and that the person is asked in words to change it at the first sign-in (the server cannot force it), that **no rollback exists**, and who can press.
A press by the origin itself SHALL be refused, without spending the card, unless the origin is the edge owner (`EDGE_OWNER`).

#### Scenario: a request from a session is not a card
- **WHEN** a session of the admin role posts a `user-invite` request and calls `/admin <post id>`
- **THEN** "refused — a person is invited from `/user invite` in the chat", a `refused` journal line, no buttons
Test: `tests/test_admin.py` (UserInvite.test_only_the_edge_forms_it), `tests/test_hooks.py` (PeerGuard: `aimost admin request` in a peer turn)

#### Scenario: the asker's own press
- **WHEN** carol asks and is a confirmer but not the edge owner, and presses ✅ on her own card
- **THEN** an ephemeral refusal, the card stays alive, nothing is created; another confirmer's press executes
Test: `tests/test_admin.py` (UserInvite.test_the_asker_does_not_approve_themselves)

#### Scenario: a confirmed request
- **WHEN** alice asks `/user invite bob --email bob@example.org --role member --channel town-square`, and a confirmer presses ✅
- **THEN** the account `bob` exists, is in the team and the channel, the journal holds `ordered` (alice), `started` (the confirmer) and `done` (the login, the role, the channels), and the card says "no rollback"
Test: `tests/test_admin.py` (UserInvite.test_member_end_to_end)

### Requirement: The account gets a one-time password that only the approver sees
The edge SHALL create the account by `POST /users` with the login, the address, a generated password that satisfies the server's `PasswordSettings` (read by `GET /config`; the dry run is refused naming the setting when it cannot be read) and no welcome mail, then add it to the team and the channels.
The password SHALL be delivered once, in the answer to the press — an ephemeral text only the presser sees — and, in case it was missed, held in the edge's state (0600) for one `/user invite claim <request post id>` by the same confirmer within `EDGE_INVITE_HOLD_S` (default 900), after which the held value is removed.
The password MUST NOT appear in any post, journal line, edge log, error text or answer to the asker; a second claim, a claim by anyone else and a late claim SHALL be refused with a journal line naming the request, never the value.
The approver tells the person the password outside the chat and asks them to change it at the first sign-in, because the server has no way to force a change; the card and the answer to the press say both.
The generated password SHALL be at least 12 characters and satisfy `PasswordSettings`, whose minimum length the chat host sets to 8 with no other rule.
After `done` the edge SHALL keep the account in its state as having a temporary password (the login, the user id, the time) and SHALL watch it.
The person's own change is the line `/api/v4/users/{id}/password` (or `/api/v4/users/me/password`, the path as the client sent it) with `completed` in the account's audit record (`GET /users/{id}/audits`, read with the edge's own token) dated after the account's creation: when it is found, the journal gets `changed`.
When `EDGE_INVITE_TTL_H` (default 24) passes without such a line, the edge SHALL replace the password with a random one nobody sees (`PUT /users/{id}/password`), record `burned`, and post one line in the log channel — the account stays, and an operator gives the person a new start.
A server error while reading the record SHALL leave the account for the next pass: an account whose state is unknown is never burned.
The audit record SHALL be read again right before the burn's `PUT`, and a `completed` line found then SHALL record `changed` and skip the burn.
After `EDGE_INVITE_WATCH_FAILS` (default 6) passes in a row that failed for one account the edge SHALL post one line in the log channel naming the account (the login and the masked address) and the last answer, once per account, and SHALL still not burn it.
The watch SHALL pass once when the edge starts, which also removes every hold past `EDGE_INVITE_HOLD_S`, and then every `EDGE_INVITE_SWEEP_S` seconds (default 600; a value that is not a finite number from 1 to 86400, `0` included, is the default with a line in the edge log, so the watch is never off); a pass or a pause that fails SHALL be a log line and SHALL NOT end the watch.

#### Scenario: the approver takes the password once
- **WHEN** a confirmer presses ✅ and later calls `/user invite claim <request post id>` within 15 minutes, twice
- **THEN** the press answer carries the password to the presser only; the first claim answers it once; the second is refused; no post, journal line or log holds it
Test: `tests/test_admin.py` (UserInvite.test_password_goes_to_the_approver_once, UserInvite.test_password_is_in_no_post_journal_or_log)

#### Scenario: a stranger claims
- **WHEN** the asker, or another confirmer, or a late caller calls `/user invite claim <request post id>`
- **THEN** a refusal in the response, a journal line naming the request, the hold unchanged
Test: `tests/test_admin.py` (UserInvite.test_claim_is_for_the_approver_only)

#### Scenario: the person never signs in
- **WHEN** 24 hours pass and the account's audit record holds no `completed` line of the person's own password change after the account's creation
- **THEN** the temporary password is replaced by a random one, the journal says `burned`, the log channel has one line; the account is still there
Test: `tests/test_admin.py` (UserInvite.test_unchanged_password_is_burned, UserInvite.test_changed_password_is_recorded, UserInvite.test_a_server_error_never_burns_and_never_crashes)

#### Scenario: the person changes the password through `me`
- **WHEN** the person changes the password through `PUT /users/me/password`, or right after the pass's first read and before the burn
- **THEN** the journal says `changed` and nothing is overwritten
Test: `tests/test_admin.py` (UserInvite.test_a_change_through_users_me_is_recorded, UserInvite.test_a_line_about_another_account_is_not_a_change, UserInvite.test_a_change_between_the_read_and_the_burn_is_not_overwritten), `tests/test_admin_it.py` (UserInvite.test_probe_a_change_through_users_me, UserInvite.test_the_watch_on_a_real_server)

#### Scenario: the watch cannot read an account
- **WHEN** the audit read of one account answers 403 on six passes in a row
- **THEN** one line in the log channel names the account and the answer; nothing is burned; later passes post nothing more
Test: `tests/test_admin.py` (UserInvite.test_a_watch_that_keeps_failing_tells_the_owner_once, UserInvite.test_the_failure_count_is_for_consecutive_passes_and_the_threshold_is_a_setting)

#### Scenario: the sweep is switched off or set to nonsense
- **WHEN** `EDGE_INVITE_SWEEP_S` is `0`, `inf`, `nan` or text, and a hold is past its window
- **THEN** the edge log says the default 600 is used, the first pass at the start removes the hold, and the watch goes on
Test: `tests/test_admin.py` (UserInvite.test_a_sweep_that_is_switched_off_still_removes_a_held_password, UserInvite.test_the_sweep_interval_is_validated, UserInvite.test_a_failing_sleep_does_not_end_the_loop)

### Requirement: The first version creates members only
A `member` SHALL be a team member, with no channel required, created by `POST /users` and added by `POST /teams/{id}/members`.
`--role` SHALL be given; `guest` SHALL be refused before any card with the message that guest accounts need a licensed server edition and are not offered, and any other value SHALL be refused naming `member` as the only role.
The channels SHALL be public channels of the command's team that exist at the dry run; a private channel, a channel of another team and more than 10 distinct channels (a channel named twice counts once) SHALL be refused ("ask a member of that channel" for a private one).
When the team step fails after the account was created, the password SHALL NOT be handed out, SHALL be replaced by a random one at once, and the result SHALL be `error` naming the account that exists without a team, for an operator to remove; a failure only at a channel SHALL be `partial N of M`, the password handed out as usual.

#### Scenario: a guest is refused
- **WHEN** a request has `--role guest`
- **THEN** refused before the card: "guest accounts are not offered on this server — `--role member`", nothing recorded but a `refused` journal line
Test: `tests/test_admin.py` (UserInvite.test_guest_is_refused_clearly, UserInvite.test_channels_are_public_and_few, UserInvite.test_channels_are_deduplicated_before_they_are_counted), `tests/test_commands.py` (UserInvite.test_usage_and_refusals)

#### Scenario: the team step fails
- **WHEN** adding the new account to the team answers an error after the account was created
- **THEN** the account is in no team and no channel, its password is replaced, nothing is handed out, the result is `error` naming the account
Test: `tests/test_admin.py` (UserInvite.test_a_failed_team_step_leaves_no_reach)

### Requirement: A person who is already in the chat is not created again
The dry run SHALL read the address and the login with the edge's own rights and refuse when either belongs to an account, active or deactivated, naming the way out: `channel-member-add` for a person already in the chat, an operator for a deactivated one.
The answer to the asker SHALL be the same for a taken address and for a taken login ("that address or login is already in use"), so a request cannot be used to learn which addresses have accounts; the journal keeps the precise reason.
The login SHALL be one `NAME` login and not a reserved one; the address SHALL be one address as in "The address is personal data".

#### Scenario: the address has an account
- **WHEN** alice asks for `bob@example.org` and the server already has a user with that address
- **THEN** the asker's answer is the common one; the journal line names "address in use"; no card
Test: `tests/test_admin.py` (UserInvite.test_existing_person_is_refused_the_same_way, UserInvite.test_a_taken_plus_address_is_refused), `tests/test_admin_it.py` (UserInvite.test_probe_a_plus_address)

### Requirement: Creating people is rate-limited
`user-invite` SHALL refuse the request when its asker already has `EDGE_INVITE_OPEN_MAX` (default 3) cards not yet pressed or expired, or when `EDGE_INVITE_DAILY_MAX` (default 10) accounts have been created in the last 24 hours on this server, each time with a `refused` journal line naming the limit.
`user-invite` SHALL also refuse the request, with the answer "too many invitation requests today" (the same for a taken and a free address) and a `refused` journal line naming the limit, when its asker already has `EDGE_INVITE_REFUSED_MAX` (default 10) `refused` journal lines of the dry run (`stage: dry-run`) in the last 24 hours.
The dry run SHALL run before the request post is written: a request it refuses MUST leave no request post, so the address does not accumulate in the log channel, and no card.
A refused request MUST NOT post a card, and the limits MUST be counted from the journal, so a restart does not reset them.

#### Scenario: a fourth open card
- **WHEN** alice has three unpressed cards and asks again
- **THEN** refused: the limit of open requests; no fourth card
Test: `tests/test_admin.py` (UserInvite.test_limits_are_counted_from_the_journal)

#### Scenario: probing addresses
- **WHEN** alice asks eleven times for addresses that already have accounts
- **THEN** the first ten are answered "already in use" with no request post and no card, each with a `refused` journal line of the dry run; the eleventh and every later one, for a taken or a free address, is answered "too many invitation requests today"
Test: `tests/test_admin.py` (UserInvite.test_a_refusal_of_the_dry_run_leaves_no_request_post_and_no_address, UserInvite.test_refusals_are_limited_per_asker, UserInvite.test_only_refusals_that_tell_something_count, UserInvite.test_the_refusal_limit_defaults_to_ten)

### Requirement: The address is personal data and is masked outside the card
The address SHALL be checked as one address (one `@`, no whitespace, control or invisible characters, at most 254 characters, lower-cased) and SHALL appear in full only on the request card and the request post, which live in the private log channel.
The journal, the edge log, the answers to the asker and every error text carried from the chat server SHALL show it only masked (`b***@example.org`) with a digest of the lower-cased address (the first 12 hex characters of its sha256) to correlate lines.

#### Scenario: a failing server echoes the address
- **WHEN** the chat server answers the account creation with an error whose text contains the full address
- **THEN** the journal, the edge log and the answer to the asker carry the masked form and the digest, never the address
Test: `tests/test_admin.py` (UserInvite.test_address_is_masked_in_journal_log_and_errors)

### Requirement: The journal says who asked, who approved and what was made
For one request the journal SHALL hold `ordered` (the asker), `started` (the confirmer, the fingerprint), the result (`done` / `partial` / `error`, the user id, the login, the role, the channels, the digest and the masked address), and later `changed` or `burned`, never the password.
`/user invite status` SHALL answer from these lines, to the asker, for the asker's own requests only: the state in plain words (recorded, confirmed, created, password changed, password burned, refused) and the masked address.

#### Scenario: the asker looks at their requests
- **WHEN** alice calls `/user invite status` after one confirmed and one refused request
- **THEN** two lines, "created — `b***@example.org`" (or "password changed") and "refused — <reason>"; carol's requests are not listed
Test: `tests/test_admin.py` (UserInvite.test_status_lists_only_the_askers_own)

### Requirement: An invitation touches only its own paths
The API paths open to `user-invite` SHALL be `GET /config` (the password rule), `GET /users/email/<address>`, `GET /users/username/<login>`, `POST /users`, `PUT /users/{id}/password`, `POST /teams/{id}/members`, `POST /channels/{id}/members`, `GET /users/{id}`, `GET /users/{id}/audits` (read-only), and the reads the plan already uses; deactivating or deleting a person, a role change, `PUT /users/{id}` and any password path for another action MUST NOT be open to it.
`PUT /users/{id}/password` and `GET /users/{id}/audits` SHALL be sent only for an account this edge created and recorded as having a temporary password; an account whose password was changed or replaced is no longer open to them.

#### Scenario: the edge cannot touch an old account
- **WHEN** a request would set a password for an account the edge did not create
- **THEN** refused before sending
Test: `tests/test_admin.py` (UserInvite.test_calls_stay_on_the_invitation_paths, UserInvite.test_a_password_is_set_only_for_its_own_account, UserInvite.test_audit_reads_are_for_recorded_accounts_only, Refusals.test_api_paths)

### Requirement: Creating a person is proven over a real server
The whole chain SHALL be run against the disposable Mattermost: the command, the card, the press as the chat server makes it, the account made, a sign-in with the delivered password, the team and channel membership, the burn of an unchanged password, and the journal.
What a fake cannot say — whether the admin-created account may sign in, the answer for an existing address, the effect of `PUT /users/{id}/password` on the person's sessions — SHALL be recorded by a probe in the same file.

#### Scenario: the person signs in and the password is burned
- **WHEN** on the disposable server a member is created, the delivered password signs in, and a second account's password goes unchanged past the term
- **THEN** the first signs in and is in the team and the channel; the second's old password no longer signs in
Test: `tests/test_admin_it.py` (UserInvite.test_creation_on_a_real_server, UserInvite.test_probe)

### Requirement: posts-delete takes the edge's finished posts
Outside the admin log channel, `posts-delete` SHALL take a post of the *edge account* only when it is one of the kinds below and finished; any other post of the *edge account* SHALL be refused.
The check SHALL cover every post the request takes, the thread replies of a root included, in the dry run and again at the press.

**What is finished.**
- A status line (`<prefix>_admin_status`): its result is not `waiting`, or the end of its window (`until`) has passed.
- A confirmation *[card](../../../docs/glossary.md#card)*: it carries an answer (`<prefix>_confirm`) or `<prefix>_closed`, and its last edit by the *edge* is at least `EDGE_CARD_KEEP_MIN` minutes old.
- A question *card*: every part is answered, or it is cancelled or declined, and its last edit by the *edge* is at least `EDGE_CARD_KEEP_MIN` minutes old.
- A press record (`<prefix>_press`): the *card* it names is finished or gone.
- The agent directory (`<prefix>_agents`): `EDGE_AGENTS_CHANNEL` does not name its channel.

**The setting.** `EDGE_CARD_KEEP_MIN` SHALL default to 15; a value under 15 SHALL read as 15, because a *[bridge](../../../docs/glossary.md#bridge)* checks a ✅ against its *card* for 15 minutes.
A value that is not a number SHALL take the default with a log line naming the setting.
The last edit SHALL be the post's `edit_at`, or its `create_at` when it was never edited.

**The refusal.** A refused post SHALL be named by its id and its kind, with what still reads it, for example "post <id> is a confirmation *card* that still waits for a press".
The request SHALL record nothing else, as for every refusal of the dry run.

#### Scenario: a finished status line and an answered question card
- **WHEN** alice asks `/post delete` for a status line that says "done 1 of 1" and for a question *card* answered two hours ago, both in `it-ops`, and a *[confirmer](../../../docs/glossary.md#confirmer)* presses ✅
- **THEN** both posts and the *card*'s press records in its thread are gone, "done N of N"; the *[request card](../../../docs/glossary.md#request-card)* and the *journal* still hold the request's outcome
Test: `tests/test_admin.py` (EdgePosts.test_finished_edge_posts_are_deleted) — NEW, `tests/test_admin_it.py` (PostDelete.test_edge_residue_on_a_real_server) — NEW

#### Scenario: a live card
- **WHEN** a request names a confirmation *card* with its buttons still on, or a person's root whose thread holds one
- **THEN** refused in the dry run, naming the *card* as one that still waits for a press; nothing is posted
Test: `tests/test_admin.py` (EdgePosts.test_a_live_card_is_refused) — NEW

#### Scenario: a fresh answer
- **WHEN** a request names a confirmation *card* pressed ✅ five minutes ago
- **THEN** refused, naming the *card* as one a session may still check; the same request after `EDGE_CARD_KEEP_MIN` is planned
Test: `tests/test_admin.py` (EdgePosts.test_a_fresh_answer_is_kept) — NEW

#### Scenario: a status line in its window
- **WHEN** a request names a status line that says "waiting for ✅" and whose window ends in ten minutes
- **THEN** refused, naming it as a status line a session may still read; after the window it is planned
Test: `tests/test_admin.py` (EdgePosts.test_a_waiting_status_line_is_kept) — NEW

#### Scenario: a post of the edge of an unknown kind
- **WHEN** a request names a post of the *edge account* outside the log channel that carries none of the kinds above
- **THEN** refused, naming it as a post of the *edge* this release does not know to be finished
Test: `tests/test_admin.py` (EdgePosts.test_an_unknown_edge_post_is_refused) — NEW

### Requirement: posts-delete takes a finished request post in a bot's direct message with the edge
`posts-delete` SHALL take a post of a direct message only when that direct message is between the *edge account* and a *[bot](../../../docs/glossary.md#bot)*, the post is written by that *bot*, and it carries `<prefix>_card_request` or `<prefix>_admin`.
Such a post SHALL be finished: served by the *edge*, or older by the server's time than the 60 seconds within which the *edge* serves a request.
A request post that is neither SHALL be refused as one the *edge* may still serve.

**Who may ask.** The asker SHALL be the *bot*'s *[bot owner](../../../docs/glossary.md#bot-owner)* (`owner_id`) or the *[edge owner](../../../docs/glossary.md#edge-owner)*, named for `posts-delete` in `EDGE_ADMIN_ORIGINS`; a *confirmer* SHALL press as for every request, and the copy SHALL come first.
Anyone else SHALL get the answer a post they cannot read gets, which names nothing of its content.

**What stays refused.** Any other post of that direct message, the *edge account*'s own included, SHALL be refused.
A direct or group message with a person in it SHALL stay refused, whatever its posts carry.

#### Scenario: a card request its bridge failed to delete
- **WHEN** bob's *bot* `bob-ops` left a served `<prefix>_card_request` post an hour old in its direct message with the *edge account*, and bob asks `/post delete <its link> "left by a failed delete"`
- **THEN** the *request card* lists the post, a *confirmer*'s ✅ deletes it, "done 1 of 1"
Test: `tests/test_admin.py` (RequestResidue.test_a_finished_request_post_is_deleted) — NEW, `tests/test_commands.py` (PostDelete.test_a_request_post_in_a_bot_dm) — NEW

#### Scenario: a request still in its minute
- **WHEN** the request post is 20 seconds old and not served
- **THEN** refused as a request the *edge* may still serve
Test: `tests/test_admin.py` (RequestResidue.test_a_fresh_request_is_kept) — NEW

#### Scenario: someone else's bot
- **WHEN** alice, who is not the *bot owner* of `bob-ops` and not the *edge owner*, names that post
- **THEN** "post 1 is not found or not visible to you", nothing recorded
Test: `tests/test_commands.py` (PostDelete.test_a_request_post_of_another_owners_bot) — NEW

#### Scenario: another post of the same direct message, or a person's direct message
- **WHEN** a request names an ordinary post of `bob-ops` in that direct message, a post of the *edge account* there, or any post of a direct message between two people
- **THEN** refused, "a DM or a group message: not allowed"
Test: `tests/test_admin.py` (RequestResidue.test_other_dm_posts_stay_refused) — NEW

### Requirement: A status line expires after its outcome
The *edge* SHALL delete its own status line `EDGE_STATUS_TTL_H` hours after the request's outcome, on its sweep (`EDGE_INVITE_SWEEP_S`); `EDGE_STATUS_TTL_H` SHALL default to 24, and 0 SHALL keep every line.
The outcome's time SHALL be when `status_end` edited the line; for a line still `waiting`, the end of its window.
The outcome SHALL stay on the *request card* and in the *journal*, which the deletion does not touch.

**Only its own lines.** The sweep SHALL act only on the lines recorded in the *edge*'s state (`status/<request id>.json`) and MUST NOT list a channel.
Before the delete it SHALL read the post: a post that is gone, not written by the *edge account*, without `<prefix>_admin_status` or naming another *request card* SHALL drop the record and SHALL NOT be deleted.
The delete SHALL be an ordinary delete of the *edge*'s own post, not `permanent`.
A record of an older release without the outcome's time SHALL take the post's `edit_at` when the line has left `waiting`, and its `until` otherwise.

**When the delete fails.** A failed delete SHALL keep the record for the next pass and change nothing else.
Each pass SHALL write at most one log line about status lines, with the count not deleted and the first error.
A value of `EDGE_STATUS_TTL_H` that is not a non-negative number SHALL take the default with a log line naming the setting.

#### Scenario: a line a day after its outcome
- **WHEN** a status line was edited to "done 1 of 1" 24 hours and 5 minutes ago and the sweep runs
- **THEN** the line is gone, its record is removed, the *request card* still says done
Test: `tests/test_admin.py` (StatusExpiry.test_a_line_goes_a_day_after_its_outcome) — NEW

#### Scenario: a request nobody pressed
- **WHEN** a status line still says "waiting for ✅" and its window ended 25 hours ago
- **THEN** the sweep deletes it
Test: `tests/test_admin.py` (StatusExpiry.test_an_unpressed_line_counts_from_its_window) — NEW

#### Scenario: the server refuses the delete
- **WHEN** the server answers 500 to the delete
- **THEN** the line and its record stay, one log line names the count and the error, and the next pass tries again
Test: `tests/test_admin.py` (StatusExpiry.test_a_failed_delete_is_tried_again) — NEW

#### Scenario: a record that points at another post
- **WHEN** the record's post is a post of another author, or carries no status
- **THEN** nothing is deleted and the record is dropped
Test: `tests/test_admin.py` (StatusExpiry.test_only_its_own_lines) — NEW

#### Scenario: kept forever
- **WHEN** `EDGE_STATUS_TTL_H=0`
- **THEN** no status line is deleted, whatever its age
Test: `tests/test_admin.py` (StatusExpiry.test_zero_keeps_the_lines) — NEW

### Requirement: Bot posts expire by their term or by a 🗑️
The *[edge](../../../docs/glossary.md#edge)*'s *[expiry pass](../../../docs/glossary.md#expiry-pass)* SHALL delete a post of a *[bot](../../../docs/glossary.md#bot)* owned by a person when its term has ended, or when a 🗑️ of someone who may has stood its grace.
A *bot* owned by a person is a live *bot* whose `owner_id` is a user id; a plugin's *bot* and the *[edge account](../../../docs/glossary.md#edge-account)* are not.
The delete SHALL be an ordinary delete with the *edge account*'s rights, not `permanent`.

**Where the pass looks.** The pass SHALL read only the public and private channels the *bots* are in; it SHALL NOT read a direct or group message, nor the admin log channel.
In a channel whose member the *edge account* is not, the pass SHALL delete nothing and put no reaction, and its report SHALL name the channel with a ⚠️ line.

**The term.** The term SHALL come from the first of:
- the post's own `<prefix>_expires_at` (ms), written by `aimost post --expire`;
- the rule of the post's channel for its *[post kind](../../../docs/glossary.md#post-kind)* (`<prefix>_post_kind`, none read as `discussion`);
- the rule of `EDGE_POST_RULES_DEFAULT` for that kind, where the channel has no rule of it.

A rule `off` SHALL mean no term; a post with no term SHALL stay.

**A rule never reaches back.** The *edge* SHALL keep with each channel rule the time it was set, and with each default rule the time the *edge* first saw it.
A term by a rule SHALL count from the later of the post's creation and that time, so a new or shortened rule never takes a post that was already overdue under it.

**The countdown.** On every post with a term the pass SHALL keep two reactions of the *edge account*: ⏳ (`hourglass_flowing_sand`) and a keycap digit of the whole days left (`zero` … `nine`), taking an old digit off and putting the new one.
In the last day, and past the term, the digit SHALL be `zero`; at ten days or more only ⏳ SHALL stand.
A term SHALL delete a post only when the post already carries the *edge account*'s ⏳ and 0️⃣ from an earlier pass: a post the pass sees past its term without them — for the first time, or under a shortened rule — SHALL get ⏳ 0️⃣ and go at the next pass.

**♾️ and 🗑️.** A reaction counts only from the *bot*'s *[bot owner](../../../docs/glossary.md#bot-owner)*, the *[edge owner](../../../docs/glossary.md#edge-owner)* or a user id listed in `EDGE_POST_TRASHERS` (comma-separated, as `EDGE_ADMIN_CONFIRMERS`); any other SHALL be ignored and named in the report.
- ♾️ (`infinity`) SHALL keep the post for good: the pass SHALL take its countdown off and never delete it.
- 🗑️ (`wastebasket`) SHALL delete the post at the first pass after it has stood `EDGE_POST_TRASH_GRACE_MIN` minutes (720 by default), term or not; taken off before, it deletes nothing.
- ♾️ and 🗑️ on the same post SHALL keep it: ♾️ wins.

**Never deleted.** The pass SHALL NOT delete, and SHALL take its countdown off:
- a post of a person, of a plugin's *bot* or of the *edge account*;
- a pinned post;
- a root whose thread has a reply by anyone but the root's own *bot* and the *edge account*.

**Read again before the delete.** Right before each delete the pass SHALL read the post, its reactions and, for a root, its thread again.
A post that has been pinned, got a ♾️ that counts or a reply by anyone else, or lost the 🗑️ it was to go by SHALL NOT be deleted; the report SHALL list it under "Skipped: changed" with the reason.

**The trace.** Every deletion SHALL be a *[journal](../../../docs/glossary.md#journal)* line with the post's id, its *bot*, its channel, the source of its term, its whole text and, for a root, the id, author and whole text of every thread reply the server deletes with it.
Every pass SHALL write one *journal* line and one *edge* log line with the counts deleted, failed, skipped, countdowns changed, waiting, kept and ignored.
The report of a pass SHALL count the deletions of the last `EDGE_POST_SCAN_DAYS` days from the *journal*.

#### Scenario: a merge request announcement counts down and goes
- **WHEN** a channel has the rule `mr 5d`, a *bot* owned by ann posts with `--kind mr`, and the pass runs a minute later, two days later, four days later and five days later
- **THEN** the post shows ⏳ 4️⃣, then ⏳ 2️⃣, then ⏳ 0️⃣, and then it is gone; a *journal* line holds its text and the source "rule mr 5d"
Test: `tests/test_post_expiry.py` (Rules.test_a_rule_counts_down_and_deletes_at_its_term, Rules.test_ten_days_or_more_is_the_hourglass_alone) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: the post's own term and no term
- **WHEN** a post carries `--expire 1h` in a channel whose rule for its kind is 10 days, the pass marked it within that hour, and another post of the same *bot* has no kind and no term
- **THEN** the first goes at the first pass after that hour, with the source `--expire`; the second stays and carries no reaction
Test: `tests/test_post_expiry.py` (Rules.test_own_expiry_is_stronger_than_a_rule, Rules.test_no_term_stays_untouched, Rules.test_a_rule_off_overrides_the_edge_default) — NEW

#### Scenario: a rule set over old posts
- **WHEN** a *bot*'s announcement is ten days old and a channel admin sets `mr 3d` now
- **THEN** the next pass shows ⏳ 2️⃣ on it and deletes nothing; the post goes three days after the rule was set
Test: `tests/test_post_expiry.py` (Rules.test_a_rule_never_reaches_back) — NEW

#### Scenario: at least one pass with ⏳ 0️⃣
- **WHEN** the pass first sees a post whose own term ended a day ago, or a post with ⏳ alone or ⏳ 7️⃣ whose rule was shortened from `mr 10d` to `mr 1h` two hours ago
- **THEN** it puts ⏳ 0️⃣ and deletes nothing; the next pass deletes it
Test: `tests/test_post_expiry.py` (Rules.test_a_term_deletes_only_after_a_pass_with_the_hourglass, Rules.test_a_shortened_rule_shows_zero_for_one_pass_first) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: ♾️ keeps a post
- **WHEN** the *bot owner* puts ♾️ on a post with ⏳ 1️⃣, and on another post that also carries a 🗑️ past its grace
- **THEN** the next pass takes the ⏳ and the digit off the first, and both posts stay
Test: `tests/test_post_expiry.py` (Reactions.test_infinity_keeps_the_post_and_takes_the_countdown_off, Reactions.test_infinity_wins_over_the_wastebasket) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: 🗑️ after its grace, and from whom
- **WHEN** the *edge owner* puts 🗑️ on a *bot*'s post, and carol, who is neither its *bot owner* nor listed, puts 🗑️ on another
- **THEN** the first goes at the first pass 720 minutes later, not before; the second stays and the report names carol's reaction as ignored
Test: `tests/test_post_expiry.py` (Reactions.test_trash_goes_after_its_grace, Reactions.test_the_grace_is_a_setting, Reactions.test_who_may_mark) — NEW

#### Scenario: what the pass never takes
- **WHEN** a person's post, a post of the *edge account*, a plugin's post, a pinned *bot* post and a *bot*'s root with a reply by carol carry 🗑️ and a term that ended, and so do a *bot*'s posts in the admin log channel and in a group message
- **THEN** none is deleted; the report names the reason for each of the first five and does not mention the last two, which the pass never reads; a root whose replies are only by its own *bot* and the *edge account* goes with them, and the *journal* line holds the replies' texts
Test: `tests/test_post_expiry.py` (Never.test_what_the_pass_never_takes, Never.test_a_root_with_replies_of_its_own_bot_and_the_edge_goes) — NEW

#### Scenario: a channel the edge account is not in
- **WHEN** a *bot*'s post past its term and with a 🗑️ past its grace lies in a channel without the *edge account*
- **THEN** it stays, and the report says with a ⚠️ that nothing is counted down or deleted there
Test: `tests/test_post_expiry.py` (Never.test_not_a_member_nothing_goes) — NEW

#### Scenario: something changed after the scan
- **WHEN** between the pass's reading and its delete the post gets a ♾️, is pinned, gets carol's reply, or loses the 🗑️ it was to go by
- **THEN** it is not deleted and the report lists it under "Skipped: changed" with the reason
Test: `tests/test_post_expiry.py` (Recheck.test_infinity_after_the_scan, Recheck.test_pinned_after_the_scan, Recheck.test_a_reply_after_the_scan, Recheck.test_the_wastebasket_taken_off) — NEW

### Requirement: The expiry pass is switched off by default and runs on a schedule
The pass SHALL run only while `EDGE_POST_EXPIRE` is `on`; blank or `off` SHALL keep it off, and any other value SHALL read as off with a log line naming the setting.
With the switch off, the sweep SHALL read no channel and put no reaction, and `/post expire --now` SHALL be refused.
When the switch is off and the last pass was made with it on, the next sweep SHALL make one pass that only takes the *edge account*'s countdowns off, and record it; later sweeps SHALL read nothing.

**A channel switched off.** In a channel switched off by `/post expire channel off` the pass SHALL delete nothing and SHALL take its countdowns off; its rules SHALL be kept for when it is switched on again.

**The schedule.** The sweep SHALL run the pass once every `EDGE_POST_EXPIRE_EVERY_H` hours (24 by default; 0 — only on demand), counted from the time of the last pass the *edge* wrote to its state, so a restart does not run it again.
On the first start, and when the switch has just gone on, the first pass SHALL come one period later.
Only one pass SHALL run at a time: a sweep that finds a pass running SHALL skip, and `/post expire` SHALL answer that one is running.

**How far back.** The pass SHALL read the posts of each channel created in the last `EDGE_POST_SCAN_DAYS` days (30 by default), at most `EDGE_POST_SCAN_PAGES` pages of 200 posts (50 by default), each post once.
A channel cut short by the page limit SHALL be named in the report with a ⚠️ line.
A *bot* in no channel SHALL be read as having none, although the server answers its channel list with a body that is not JSON.
Each number SHALL be a non-negative number of the setting, blank taking the default and anything else the default with a log line naming the setting.

**A channel that fails.** An error of the server on one channel SHALL be a ⚠️ line of the report naming the channel, and the pass SHALL go on with the others.
A pass that cannot start, because the server's list of *bots* or the *edge owner* cannot be read, SHALL do nothing and be reported with a ⚠️ line.
In both cases the pass SHALL record its time, with what it could not read, so the sweep waits a full period before the next.

#### Scenario: a server that never switched it on
- **WHEN** `EDGE_POST_EXPIRE` is not set and a *bot*'s post carries a term that ended
- **THEN** the post stays, no reaction is put and the sweep reads no channel; `EDGE_POST_EXPIRE=yes` reads as off with a log line
Test: `tests/test_post_expiry.py` (Switches.test_off_by_default_no_pass_no_reactions, Switches.test_a_value_that_is_neither_is_off_with_a_line) — NEW

#### Scenario: switched off after a pass
- **WHEN** a pass left ⏳ 1️⃣ on a post and the operator sets `EDGE_POST_EXPIRE=off`
- **THEN** the next sweep takes the ⏳ and the digit off and deletes nothing; the sweeps after it read no channel
Test: `tests/test_post_expiry.py` (Switches.test_switching_off_takes_the_countdowns_off_once) — NEW

#### Scenario: a channel switched off
- **WHEN** a channel is switched off and a post there has a term that ended and a 🗑️ of its *bot owner*
- **THEN** the post stays and loses its countdown; switched on again, the next pass deletes it by its 🗑️
Test: `tests/test_post_expiry.py` (Switches.test_a_channel_switched_off) — NEW

#### Scenario: once a day, counted on disk
- **WHEN** the sweep runs at the start, 23 hours later, after a restart 24 hours later, an hour after that and 48 hours after the start, over a post whose term ends a minute after the start
- **THEN** the pass 24 hours after the start puts ⏳ 0️⃣ and the pass 48 hours after deletes the post; with `EDGE_POST_EXPIRE_EVERY_H=0` none runs; a post older than `EDGE_POST_SCAN_DAYS` is not read
Test: `tests/test_post_expiry.py` (Schedule.test_once_every_period_counted_on_disk, Schedule.test_zero_runs_only_on_demand, Never.test_posts_older_than_the_scan_are_not_read, Never.test_a_bot_in_no_channel_does_not_stop_the_pass) — NEW

#### Scenario: one channel fails, a long channel, two passes at once
- **WHEN** reading one channel's posts answers 500, another channel has more posts than `EDGE_POST_SCAN_PAGES` pages, and a sweep comes while `--now` runs
- **THEN** the report names the first as not read and the second as cut short, the posts of the other channels go as usual and the pass's time is recorded with the failed channel; the sweep runs no second pass
Test: `tests/test_post_expiry.py` (Never.test_a_channel_that_fails_is_a_line_and_the_pass_goes_on, Never.test_the_page_limit_is_a_setting_and_said, Recheck.test_one_pass_at_a_time, Rules.test_a_pass_that_cannot_start_is_recorded) — NEW

### Requirement: An admin purges the posts marked 🗑️ in a channel
`/post purge` SHALL list on a *[card](../../../docs/glossary.md#card)* the posts of the channel where it was typed that carry a 🗑️ by anyone, people's posts included, with no grace; the asker's ✅ SHALL delete exactly the posts listed.
It SHALL work whatever `EDGE_POST_EXPIRE` says.
The posts read SHALL be those created in the last `EDGE_POST_SCAN_DAYS` days; at most `EDGE_POST_PURGE_MAX` (100 by default) SHALL be listed, the *card* saying how many more there are.

**The *card*.** The *edge account* SHALL post the *card* in the channel, in the thread where the command was typed, with `<prefix>_purge` {channel, fingerprint, nonce, asker, end of the window}.
It SHALL list each post with its author, its first line and who put the 🗑️, and then the posts not taken with the reason; it SHALL name its window in minutes from the confirmation window the *edge* uses.
Its buttons SHALL be signed with `EDGE_ADMIN_SECRET`.
The fingerprint SHALL be the sha256 of the channel and, for each listed post, its id, its last edit, the people who put a 🗑️ on it and the id and last update of each reply in its thread.

**Never taken.** The purge SHALL NOT take:
- a pinned post;
- a root whose thread has a reply by a person other than the root's author;
- a post of the *edge account*.

The admin log channel and direct and group messages SHALL be refused before any *card*.

**The press.** A press SHALL count only on that *card*, by its asker, within the confirmation window (15 minutes), once, while the asker is still a system admin or the *edge owner*.
At the press the *edge* SHALL read the channel again: a list with another fingerprint SHALL be refused and nothing deleted.
Right before each delete it SHALL read the post, its reactions and its thread again: a post since pinned, without a 🗑️, or with a new reply by a person other than its author SHALL NOT be deleted and SHALL be a *journal* line "skipped: changed".
A press after the window, a ❌ or a refused list SHALL delete the *card* and nothing else.

**The trace.** Every deleted post SHALL be a *journal* line with its id, author, who put the 🗑️, its whole text and the id, author and whole text of every thread reply the server deletes with it.
The purge SHALL write one line into the admin log channel, "@<asker> purged N post(s) in ~<channel>", with the number skipped when there is one.
The *card* SHALL be deleted after the press; a *card* nobody pressed SHALL be deleted by the sweep once its window has passed.
`/post delete` SHALL refuse a purge *card* while it waits for a press and take it after its window.

#### Scenario: a system admin clears a channel
- **WHEN** in `~news` bob's post carries carol's 🗑️ and a *bot*'s post carries bob's, and root, a system admin, types `/post purge` and presses ✅
- **THEN** both posts are gone, the *card* is gone, the *journal* holds both texts and the admin log channel says "@root purged 2 post(s) in ~news"; an unmarked post stays
Test: `tests/test_post_expiry.py` (Purge.test_the_card_lists_and_the_press_deletes_exactly_those, Purge.test_declined, PurgeChecks.test_the_limit_and_the_window_come_from_settings) — NEW, `tests/test_admin_it.py` (PostExpiry.test_purge_on_a_real_server) — NEW

#### Scenario: what the purge never takes
- **WHEN** a pinned post, bob's root with carol's reply and a post of the *edge account* carry 🗑️, and so do bob's root with bob's own reply and a root with a *bot*'s reply
- **THEN** the *card* names the first three as not taken and the press leaves them; the last two go with their replies, whose texts are in the *journal*
Test: `tests/test_post_expiry.py` (Purge.test_what_is_never_taken, Purge.test_where_it_is_refused_and_nothing_to_do, PurgeChecks.test_the_replies_taken_with_a_root_are_in_the_journal) — NEW

#### Scenario: the list changed after the card
- **WHEN** someone puts a 🗑️ on another post, or a reply appears in a listed root's thread, between the *card* and the press
- **THEN** the press is refused as a changed list, nothing is deleted, the *card* is gone
Test: `tests/test_post_expiry.py` (Purge.test_the_list_changed_after_the_card, PurgeChecks.test_a_reply_after_the_card_changes_the_list) — NEW

#### Scenario: a post changed right before its delete
- **WHEN** a listed post loses its 🗑️ after the press read the channel and before its delete
- **THEN** that post stays with a *journal* line "skipped: changed", the others go, and the answer says one was skipped
Test: `tests/test_post_expiry.py` (PurgeChecks.test_each_post_is_read_again_before_its_delete) — NEW

#### Scenario: someone else presses, or too late, or twice
- **WHEN** ann presses root's *card*, or root presses it 16 minutes later, or a second time
- **THEN** each press is refused and nothing is deleted; the late press deletes the *card*; an unpressed *card* goes with the sweep after its window
Test: `tests/test_post_expiry.py` (Purge.test_only_the_asker_presses_once_within_the_window, Purge.test_a_second_press_is_refused, Purge.test_an_unpressed_card_goes_with_the_sweep, Purge.test_post_delete_takes_a_finished_card_only) — NEW
