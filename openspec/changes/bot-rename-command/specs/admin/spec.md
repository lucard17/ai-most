## MODIFIED Requirements

### Requirement: Renaming a bot keeps its account
`bot-rename` SHALL change the login of the asker's own *[bot](../../../../../docs/glossary.md#bot)* in place, so that the *bot* keeps its user id, *[bot owner](../../../../../docs/glossary.md#bot-owner)*, tokens, posts, threads and channel memberships.
The *[edge](../../../../../docs/glossary.md#edge)* SHALL send `PUT /bots/{id}` with the new `username`, with the new `display_name` only when the display name equals the old login, and MUST NOT send `description`.

**The request.** The target SHALL be `{"username", "new_username"}` and MAY carry `"drop_prefix": true`.
The request SHALL be formed by the asking role's *bot* or by `/bot rename` (commands spec).
Ownership and *[origin](../../../../../docs/glossary.md#origin)* SHALL follow `bot-delete`:
- "own" is checked against the server and never taken from the request;
- an origin `*` acts only on the asker's own *bot*;
- a person named for this action in `EDGE_ADMIN_ORIGINS` by name, not through `*`, may also rename a *bot* of the *[edge owner](../../../../../docs/glossary.md#edge-owner)* (`EDGE_OWNER`).

**The press** SHALL count by `EDGE_ADMIN_BOT_PRESS`:
- `confirmer` (the default) — a *[confirmer](../../../../../docs/glossary.md#confirmer)* presses, as for every other action; the asker's request is the *bot owner*'s consent;
- `owner` — only the *bot owner* presses; a *confirmer* who is not the *bot owner*, pressing ✅ or ❌, is refused and spends neither the *[card](../../../../../docs/glossary.md#card)*'s nonce nor the *card*; the *bot owner*'s own ❌ ends the *card*.

A *bot owner* who is a *confirmer* presses once.

**Refusals.** The dry run SHALL refuse, with a `refused` *[journal](../../../../../docs/glossary.md#journal)* line and no buttons:
- a person's account;
- a *bot* owned by someone else;
- a disabled *bot* ("enable it first");
- a new name equal to the old one;
- a new name outside the server's username rule: 1 to 64 of `a-z0-9._-`, not `all`, `channel`, `matterbot` or `system`;
- a new name any user or *bot* already holds;
- without `drop_prefix`, a new name under another person's prefix — one that starts with `<p>-`, where `<p>` is another person's login or a *[bot prefix](../../../../../docs/glossary.md#bot-prefix)* another person holds.

**Which new names.** Without `drop_prefix` the new name SHALL follow `EDGE_ADMIN_RENAME_NAMES`:
- `any` (the default) — any free name the rules above allow: under the *bot owner*'s own prefix, under none, or under another prefix the *bot owner* holds;
- `prefix` — only a name that keeps the old one's `<p>-`, where `<p>` is the *bot owner*'s login or a prefix the *bot owner* holds; a *bot* whose name carries no such prefix is refused ("rename it with an admin token").

So with `any` one *bot* may change its prefix by `bot-rename`; `bot-prefix-rename` below moves all of the *bot owner*'s *bots* under a prefix at once.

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

**The rollback.** A rollback within 24 h, once, SHALL rename the *bot* back to the old login and display name from the copy.
It SHALL be refused, writing nothing, when the old login is held by anyone by then.
The rollback's press SHALL count as the rename's press does, by `EDGE_ADMIN_BOT_PRESS`.

The rollback post SHALL say that the *bot owner*'s local state is moved back by `aimost bot rename <new> <old>`.
For a drop it SHALL also say that the *[bridge](../../../../../docs/glossary.md#bridge)* must be restarted to learn the login back, and that `BOT_SERVICE`, if it names the login, is changed by hand.

Test: `tests/test_admin.py` (BotRename), `tests/test_admin_it.py` (BotRename, on the disposable Mattermost)

#### Scenario: rename the asker's own bot
- **WHEN** ann asks to rename her *bot* @ann-ext-ai, display name `ann-ext-ai`, to @ann-ai-delegate, and presses ✅
- **THEN** the dry run lists both logins and "id, tokens, posts, threads, channels — stay"; after the press `GET /users/{id}` answers `ann-ai-delegate` with display name `ann-ai-delegate`, `GET /users/username/ann-ext-ai` answers 404, the description is unchanged, and the post reads "done 1 of 1"
Test: `tests/test_admin.py` (BotRename.test_rename_own)

#### Scenario: a display name the owner chose
- **WHEN** the *bot*'s display name is `Delegate` and it is renamed
- **THEN** the patch carries no `display_name` and the display name stays `Delegate`
Test: `tests/test_admin.py` (BotRename.test_display_name_kept)

#### Scenario: refusals before the dry run
- **WHEN** a request renames bob's *bot* from ann, or a person's account, or a disabled *bot*, or to the same name, or to `channel`, or to a name a person holds, or from @ann-ext-ai to @bob-ext-ai (a name under bob's prefix)
- **THEN** each is refused naming its reason, no buttons, a `refused` journal line, nothing patched
Test: `tests/test_admin.py` (BotRename.test_refusals)

#### Scenario: on a real server
- **WHEN** on the disposable Mattermost a *bot* with a live token, a post mentioning it and a channel membership is renamed through the *edge*
- **THEN** the same token answers `GET /users/me` with the new login, the *bot* is still a member of the channel, its post is unchanged, and whether a system post appeared is recorded
Test: `tests/test_admin_it.py` (BotRename.test_rename_on_a_real_server)

#### Scenario: roll back
- **WHEN** the *bot owner* asks for a rollback of the rename within 24 h
- **THEN** the *bot* answers its old login again; when the old login was taken meanwhile, the rollback is refused naming its holder and nothing is patched
Test: `tests/test_admin.py` (BotRename.test_rollback, BotRename.test_rollback_name_taken, BotRename.test_the_rollback_press_follows_the_setting)

#### Scenario: drop the prefix of the asker's own bot
- **WHEN** ann asks with `drop_prefix` to rename her *bot* @ann-ai-most to @ai-most and presses ✅
- **THEN** the same id answers `ai-most`, `GET /users/username/ann-ai-most` answers 404, the token still answers `GET /users/me`, and the journal says `done`
Test: `tests/test_admin.py` (BotRename.test_drop_prefix)

#### Scenario: a drop takes the prefix off and nothing else
- **WHEN** a request with `drop_prefix` renames @ann-ai-most to @ann-ai-delegate or to `ai-most-2`, or a *bot* whose name carries no prefix of its *bot owner*, or to a bare name any user or *bot* holds, or an *edge* that does not know the field gets the same target
- **THEN** each is refused naming its reason, the *bot* with no prefix with "has no prefix to drop", no buttons, a `refused` journal line, nothing patched
Test: `tests/test_admin.py` (BotRename.test_drop_prefix_refusals)

#### Scenario: a drop of the last bot under a claimed prefix
- **WHEN** ann holds the claimed prefix `ep` with the one live *bot* @ep-review, and the drop of @ep-review is pressed
- **THEN** the dry run named the released claim, and afterwards another person's claim of `ep` proceeds like a first claim
Test: `tests/test_admin.py` (BotRename.test_drop_last_bot_frees_the_claim)

#### Scenario: roll back a drop
- **WHEN** the *bot owner* asks for a rollback of a drop within 24 h
- **THEN** the *bot* answers its prefixed login again and the post names the *bridge* restart
Test: `tests/test_admin.py` (BotRename.test_drop_prefix_rollback)

#### Scenario: a drop on a real server
- **WHEN** on the disposable Mattermost a *bot* with a live token and a channel membership drops its prefix through the *edge*
- **THEN** the same token answers the bare login and the membership stays
Test: `tests/test_admin_it.py` (BotRename.test_drop_prefix_on_a_real_server)

#### Scenario: a confirmer presses a person's rename
- **WHEN** Ivan's `/bot rename ivan-review ivan-reviewer` reached the *request card*, and a *confirmer* who is not Ivan presses ✅, with `EDGE_ADMIN_BOT_PRESS` unset
- **THEN** the press counts and the *bot* answers @ivan-reviewer; with `EDGE_ADMIN_BOT_PRESS=owner` the same press is refused and the *card* waits for Ivan
Test: `tests/test_admin.py` (BotRename.test_the_press_follows_the_setting) — NEW

#### Scenario: one bot to any free name
- **WHEN** Ivan asks to rename @ivan-review to @code-helper, and with another request @ivan-deploy to @ann-deploy, `EDGE_ADMIN_RENAME_NAMES` unset
- **THEN** the first passes its dry run and, after a *confirmer*'s press, the same id answers @code-helper; the second is refused as a name under another person's prefix; with `EDGE_ADMIN_RENAME_NAMES=prefix` the first is refused too
Test: `tests/test_admin.py` (BotRename.test_any_free_name_follows_the_setting) — NEW

### Requirement: A prefix rename moves all of an owner's bots by one press
`bot-prefix-rename` SHALL take `{"owner", "prefix", "new_prefix"}` and rename every *bot* of the batch from `<prefix>-<rest>` to `<new_prefix>-<rest>`, by the patch and the read-back of `bot-rename`.

**Who.** The target's `owner` — the *bot owner* of the batch — SHALL be the asker, or the *edge owner* for a person named for this action in `EDGE_ADMIN_ORIGINS` by name.
The press SHALL count as for `bot-rename`, by `EDGE_ADMIN_BOT_PRESS`: by a *confirmer* by default, only by that person with `owner`.

**The batch.** The *edge* SHALL derive the batch from the server and never take it from the request.
It is every *bot*, enabled or disabled, whose `owner_id` is that *bot owner*'s and whose login starts with `<prefix>-`, except one under a longer prefix that *bot owner* holds; it is read by `GET /bots?include_deleted=true` page by page.
A person's account, a *bot* of another *bot owner* and a shared *bot* MUST NOT be in it.
A disabled *bot* of the batch SHALL be renamed like an enabled one and stay disabled; its pair SHALL carry the marker "disabled" on the *card* and in the journal line.

**The new prefix.** `new_prefix` SHALL be one of:
- the *bot owner*'s login;
- a prefix whose holder (`prefix_holder`) is the *bot owner*;
- the *bot owner*'s latest executed claim not displaced (`active_prefix`).

It SHALL NOT equal `prefix`.
`prefix` itself needs no check, since only the *bot owner*'s own *bots* move away from it.

**Refusals.** The dry run SHALL refuse the whole batch, with a `refused` journal line, no buttons and no write, when:
- the batch is empty;
- `new_prefix` fails its check;
- any target login fails the server's username rule, or is held by any user or *bot* other than the same *bot*.

**What the press confirms.** Otherwise one *[request card](../../../../../docs/glossary.md#request-card)* with one ✅ SHALL list:
- every `@<prefix>-<rest> → @<new_prefix>-<rest>` pair;
- the *bots* that stay, and why;
- the *edge*'s own settings that name an old login, as residue.

Its fingerprint SHALL bind the pairs with the *bot* ids, so a batch changed between the *card* and the press is refused at the press.

**Execution.** The *edge* SHALL patch the pairs in the order of the old logins.
It SHALL write one journal line for the batch — `done n of n`, or `partial` with `done k of n` naming the pair that failed — with the pairs and ids in its data.
A later request for the same prefixes SHALL name a pair whose *bot* already answers the new login with the same id as renamed earlier, and rename the rest.

**The old prefix.** After the last pair the old prefix SHALL be held by nobody at once, by the existing rule: a prefix is held while its claimant owns a live *bot* carrying it.
There is no hold period, and nothing SHALL be written for it; a later claim of it by any person SHALL proceed like a first claim.

**The rollback.** A rollback within 24 h, once, SHALL rename every renamed pair back, in the reverse order.
It SHALL be refused as a whole, writing nothing, when any old login is held by anyone by then.
The rollback post SHALL name `aimost bot rename --all <new_prefix> <prefix> --local --apply` for the *bot owner*'s local state.
The rollback's press SHALL count as the batch's press does.

Test: `tests/test_admin.py` (BotPrefixRename), `tests/test_admin_it.py` (BotPrefixRename, on the disposable Mattermost)

#### Scenario: one card for the whole batch
- **WHEN** ann, who claimed `pn`, asks to move her *bots* from `ep` to `pn`, owning @ep-review and @ep-deploy, and presses ✅
- **THEN** one *card* lists both pairs with one ✅; after the press both *bots* answer their new logins with their old ids, the journal holds one line "done 2 of 2", and ann's `ep` is held by nobody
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
- **WHEN** @pn-review is a person's login, or `pn` is held by bob, or ann owns no *bot* under `ep-`, or the request moves bob's @ep-x
- **THEN** each is refused naming its reason, no buttons, a `refused` journal line, no *bot* patched; bob's @ep-x is never in ann's batch
Test: `tests/test_admin.py` (BotPrefixRename.test_refusals)

#### Scenario: a partial batch, asked again
- **WHEN** the patch of @ep-review failed after @ep-deploy was renamed, and ann asks again
- **THEN** the first journal line is `partial` "done 1 of 2"; the second *card* names @pn-deploy as renamed earlier and lists only @ep-review → @pn-review
Test: `tests/test_admin.py` (BotPrefixRename.test_partial_then_rest)

#### Scenario: the batch changed before the press
- **WHEN** ann creates @ep-new between the *card* and the press
- **THEN** the press is refused because the pairs no longer match the *card*, and nothing is patched
Test: `tests/test_admin.py` (BotPrefixRename.test_changed_before_press)

#### Scenario: roll back the batch
- **WHEN** ann asks for a rollback within 24 h
- **THEN** both *bots* answer their `ep-` logins again; when a person took @ep-deploy meanwhile, the rollback is refused naming them and neither *bot* is patched
Test: `tests/test_admin.py` (BotPrefixRename.test_rollback, BotPrefixRename.test_rollback_name_taken, BotPrefixRename.test_the_rollback_press_follows_the_setting)

### Requirement: Retiring a bot revokes its tokens first
`bot-delete` SHALL retire the asker's own *bot* as the server itself deletes *bots* — `POST /bots/{id}/disable` (Mattermost 12 has no delete endpoint over REST): the *bot*'s live tokens SHALL be revoked before disabling and re-checked, since the server leaves them active and they would work again after an enable.
The account and its posts SHALL stay.
A rollback SHALL enable the *bot* back within 24 h but MUST NOT bring the tokens back — the *bot owner* takes a new one with `/bot-token`; the confirmation post and the rollback post SHALL say so.
The press of `bot-delete`, of `bot-enable` and of their rollbacks SHALL count by `EDGE_ADMIN_BOT_PRESS`, as the press of a rename does: by a *[confirmer](../../../../../docs/glossary.md#confirmer)* by default, the asker's request being the *bot owner*'s consent; only by the *bot owner* with `owner`.

Test: `tests/test_admin.py` (BotDelete.test_the_press_follows_the_setting, BotEnable.test_the_press_follows_the_setting) — NEW

#### Scenario: retire and roll back
- **WHEN** a request retires ann's *bot* with two live tokens, a *confirmer* presses, and later the *bot owner* asks for a rollback
- **THEN** the dry run lists the *bot*, "Live tokens: 2 — revoked", the press revokes both and disables the *bot* (`include_deleted` shows `delete_at`), the posts of the *bot* are untouched; the rollback enables the *bot*, the tokens stay revoked and the post says the *bot owner* takes a new one with `/bot-token`
Test: `tests/test_admin.py` (BotDelete.test_retire_and_rollback) — NEW

#### Scenario: a retired bot is not retired twice
- **WHEN** a request retires a *bot* that is already disabled
- **THEN** "already retired", no buttons
Test: `tests/test_admin.py` (BotDelete.test_already_retired) — NEW
