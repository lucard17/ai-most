## MODIFIED Requirements

### Requirement: A copy before, a check after, a rollback
Before writing, the *[edge](../../../../../../docs/glossary.md#edge)* SHALL save what changes into its state (`EDGE_ADMIN_STATE`); deleting posts — the copy first, no copy — no delete, permanently afterwards, no rollback ("irreversible"); the posts of the log channel and of the *edge* are never deleted.
After writing it SHALL check by reading again and record `done` / `partial N of M` / `error` in the post, the *[journal](../../../../../../docs/glossary.md#journal)* and the log channel.
A rollback SHALL go the same way, within 24 h, once, never into a private channel, and remove only what the *edge* added (a person's own categories and channels stay).
A failure midway SHALL still record the result and the rollback data of what was done; without the `started` journal line nothing starts.

**Undo by the reverse action.** `bot-enable`, `bot-delete`, `bot-rename` and `bot-prefix-rename` SHALL have no rollback: each is undone by the reverse action, pressed like any other.
Their result post SHALL name the requests that undo it — `/bot rename <new> <old>`, `bot-enable` for a retired *[bot](../../../../../../docs/glossary.md#bot)*, or for a prefix rename `/bot rename --all <new_prefix> <prefix>`.
When the *bot owner* already had *bots* under `<new_prefix>-` before the press, that `--all` would move them too, so a prefix rename's way back SHALL then be named pair by pair, one `/bot rename <new> <old>` for each renamed *bot*.

A failed delete SHALL carry the first API error (status, error id, message; the status alone when the body is not JSON) into the `partial` line and the *edge* log.
The dry run of a permanent delete SHALL be refused while `ServiceSettings.EnableAPIPostDeletion` is off (the server would answer 501 to every delete), and SHALL say so in the confirmation post when the setting could not be read.

Test: `tests/test_admin.py` (DeletionRefusal, BotRename.test_no_rollback_the_reverse_is_named, BotPrefixRename.test_the_way_back_is_per_pair_when_the_new_prefix_had_bots)

#### Scenario: delete 3 posts
- **WHEN** a request to delete a root (with a reply) and another post, the *[confirmer](../../../../../../docs/glossary.md#confirmer)* presses
- **THEN** the post says **irreversible** before the press; the copy of 3 posts is in the state; all 3 are gone; "done 3 of 3"
Test: `tests/test_admin.py` (Flow, Refusals.test_rollback_limits, Refusals.test_audit_posts_are_not_deleted)

#### Scenario: a rename is undone by the reverse rename
- **WHEN** Ivan's *bot* @ivan-review was renamed to @code-helper, and a rollback of that result is asked for
- **THEN** the rollback is refused as "no rollback: ask for the reverse action"; the result post of the rename named `/bot rename code-helper ivan-review`, and that request goes through a *confirmer*'s press like the first one
Test: `tests/test_admin.py` (BotRename.test_no_rollback_the_reverse_is_named)

### Requirement: A closed action list and an API path list
The *edge* SHALL execute only `posts-delete`, `system-messages-delete`, `sidebar-category`, `channel-member-add`, `channel-member-remove`, `bot-create`, `bot-enable`, `bot-delete`, `bot-rename`, `bot-prefix-rename` and `user-invite`.
Of these, only `sidebar-category`, `channel-member-add`, `channel-member-remove` and `bot-create` SHALL have a rollback of their results.

**Refusals.** These SHALL end in a refusal with a journal line and no write:
- anything else, and a post in a DM or group message;
- adding someone to a private channel (`channel-member-add`, the channels of `bot-create` — "ask a member of that channel");
- enabling, retiring or renaming a *bot* whose *[bot owner](../../../../../../docs/glossary.md#bot-owner)* is neither the person who asks nor, for a person named for that action in `EDGE_ADMIN_ORIGINS` by name, the *[edge owner](../../../../../../docs/glossary.md#edge-owner)* (`EDGE_OWNER`); the `owner` field of a request does not count;
- a request whose *[origin](../../../../../../docs/glossary.md#origin)* is a *bot*.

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
- **THEN** the *edge* answers that `user-invite` does not accept the origin `*`, and no *[card](../../../../../../docs/glossary.md#card)* is posted
Test: `tests/test_admin.py` (UserInvite.test_any_person_origin_is_refused)

### Requirement: Renaming a bot keeps its account
`bot-rename` SHALL change the login of the asker's own *bot* in place, so that the *bot* keeps its user id, *bot owner*, tokens, posts, threads and channel memberships.
The *edge* SHALL send `PUT /bots/{id}` with the new `username`, with the new `display_name` only when the display name equals the old login, and MUST NOT send `description`.

**The request.** The target SHALL be `{"username", "new_username"}` and MAY carry `"drop_prefix": true`.
The request SHALL be formed by the asking role's *bot* or by `/bot rename` (commands spec).
Ownership and origin SHALL follow `bot-delete`:
- "own" is checked against the server and never taken from the request;
- an origin `*` acts only on the asker's own *bot*;
- a person named for this action in `EDGE_ADMIN_ORIGINS` by name, not through `*`, may also rename a *bot* of the *edge owner*.

**The press.** A *confirmer* SHALL press, as for every other *[admin action](../../../../../../docs/glossary.md#admin-action)*; the asker's request is the *bot owner*'s consent.
When the *bot owner* is not the asker — a person named for the action acting for the *[edge owner](../../../../../../docs/glossary.md#edge-owner)*'s *bot* — the asker's own press SHALL NOT count and SHALL leave the *card* alive: another *confirmer* presses it, as for `user-invite`.

**Refusals.** The dry run SHALL refuse only what the server or ownership forbids, with a `refused` journal line and no buttons:
- a person's account;
- a *bot* owned by someone else;
- a disabled *bot* ("enable it first");
- a new name equal to the old one;
- a new name outside the server's username rule: 1 to 64 of `a-z0-9._-`, not `all`, `channel`, `matterbot` or `system`;
- a new name any user or *bot* already holds.

**Explained, then decided.** Any free name SHALL pass the dry run: under the *bot owner*'s own prefix, under none, or under another prefix.
Whether the name is a fit is the *confirmer*'s call, so the *card* SHALL say in words what the asker wants — "Ivan renames his *bot* @ivan-review to @code-helper" — and what a *confirmer* should know:
- a new name under a prefix that is another person's login, a *[bot prefix](../../../../../../docs/glossary.md#bot-prefix)* another person holds, or another person's latest claim, naming that person;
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
Any other new name has no CLI form, and the post SHALL say so: the role's token file and the login in `BOT_SERVICE` are changed by hand and the *[bridge](../../../../../../docs/glossary.md#bridge)* restarted.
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

**What the press confirms.** Otherwise one *[request card](../../../../../../docs/glossary.md#request-card)* with one ✅ SHALL list:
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
