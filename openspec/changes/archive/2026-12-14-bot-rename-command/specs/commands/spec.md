## ADDED Requirements

### Requirement: A person renames their own bots with `/bot rename`
`/bot rename` SHALL be an `edge` command callable by `owner` and `person` and registered by `aimost commands register`, in three forms:
- `--all <old prefix> <new prefix>` forms a `bot-prefix-rename` request moving every *[bot](../../../../../../docs/glossary.md#bot)* of the caller under the old prefix;
- `<old login> <new login>` forms a `bot-rename` request;
- `<login> --drop-prefix` forms a `bot-rename` request with `drop_prefix`.

**Who.** The caller SHALL be the request's *[origin](../../../../../../docs/glossary.md#origin)* and its *[bot owner](../../../../../../docs/glossary.md#bot-owner)*, both taken from the command callback.
No argument names another person; the *[edge](../../../../../../docs/glossary.md#edge)* forms the request with its own code, as for `/bot prefix`.

**The answer.** A valid call SHALL answer the caller ephemerally that the request is recorded, naming it and every pair the dry run lists.
The call SHALL be refused ephemerally, with the reason and no *request card*, when:
- it is malformed;
- the dry run refuses it;
- `EDGE_ADMIN_ORIGINS` does not allow the origin for the action.

What a *[confirmer](../../../../../../docs/glossary.md#confirmer)* should know — a prefix the caller does not hold, a name under another person's prefix — SHALL NOT refuse the call: the *request card* says it, and the recording answer repeats it, with the hint `/bot prefix <new>` for an unclaimed prefix.

**The result** SHALL reach the caller as one post of the *edge* account in its direct message with the caller, naming the pairs and the command that moves the local state on a machine with a *[bridge](../../../../../../docs/glossary.md#bridge)*.

**Help and status.** `/bot rename` with no arguments SHALL answer the help line.
`/bot rename status` SHALL list the caller's rename requests and their states from the *edge*'s *[journal](../../../../../../docs/glossary.md#journal)*.

Test: `tests/test_commands.py` (BotRename), `tests/test_admin_it.py` (BotRename.test_a_person_moves_their_bots, on the disposable Mattermost)

#### Scenario: a person moves their bots to their claimed prefix
- **WHEN** Ivan, who claimed `ep` and owns @ivan-review and @ivan-deploy, types `/bot rename --all ivan ep`, and a *confirmer* presses ✅ on the *[request card](../../../../../../docs/glossary.md#request-card)*
- **THEN** Ivan's ephemeral answer named the request and both pairs; after the press both *bots* answer @ep-review and @ep-deploy with their old ids, and Ivan's direct message with the *edge* account says "done 2 of 2" with `aimost bot rename --all ivan ep --local --apply`
Test: `tests/test_commands.py` (BotRename.test_all_to_a_claimed_prefix), `tests/test_admin_it.py` (BotRename.test_a_person_moves_their_bots)

#### Scenario: an unclaimed prefix
- **WHEN** Ivan types `/bot rename --all ivan pn` without a claim of `pn`
- **THEN** the request is recorded; the ephemeral answer and the *request card* both say that `pn` is not Ivan's, with the hint `/bot prefix pn`, and the *bots* move only on a *confirmer*'s ✅
Test: `tests/test_commands.py` (BotRename.test_unclaimed_prefix_is_named)

#### Scenario: another person's bot is out of reach
- **WHEN** Ivan types `/bot rename ann-review ivan-review`
- **THEN** an ephemeral refusal naming the *bot* as not his; no *request card*, nothing renamed
Test: `tests/test_commands.py` (BotRename.test_another_persons_bot_is_refused)

#### Scenario: where is my rename
- **WHEN** Ivan later types `/bot rename status`
- **THEN** his rename requests with their states (recorded, done, partial, declined, expired, refused) from the journal — no session involved
Test: `tests/test_commands.py` (BotRename.test_status)

## MODIFIED Requirements

### Requirement: A claimed bot prefix replaces the login in future bot names
When the caller of `/bot add` holds a confirmed *[bot prefix](../../../../../../docs/glossary.md#bot-prefix)* claim, the *bot* SHALL be named `<prefix>-<role>` — the prefix being the caller's latest confirmed claim — and the recording answer SHALL echo the full name the *bot* will get; with no claim the name stays `<caller login>-<role>`.
A claim or a later re-claim MUST NOT by itself change the name of any live *bot*.
The *[owner](../../../../../../docs/glossary.md#owner)*'s live *bots* move to a new prefix in one of two ways, and `/bot rename` asks for either from the chat:
- all at once, by the prefix rename — every *bot* of the *owner* under the old prefix by one operation (status spec, "The *owner* moves all their *bots* to a new prefix in one operation"; admin spec, `bot-prefix-rename`);
- one by one, by `bot-rename` to any free name, which a *confirmer* approves (admin spec, "Renaming a *bot* keeps its account").


Once the last of them moved, the old prefix SHALL be held by nobody at once — no hold period — even though mentions of the old logins may then reach a *bot* of whoever claims it next.

#### Scenario: the handle is what was promised
- **WHEN** a person whose `ep` claim is confirmed calls `/bot add review "code review help"`
- **THEN** the *[card](../../../../../../docs/glossary.md#card)* and the creation create `@ep-review`, and the ephemeral recording answer already named that full name
Test: `tests/test_commands.py` (BotPrefix, name resolution)

#### Scenario: rebranding moves forward, never sideways
- **WHEN** the holder of `ep` claims `pn` and orders `pn-review` while `ep-review` is still alive
- **THEN** only `pn-review` gets the new name, `@ep-review` is untouched, and `ep` stays held while that *bot* lives
Test: `tests/test_commands.py` (BotPrefix, name resolution and holding)

#### Scenario: the owner moves the rest, and the old prefix is free
- **WHEN** the holder of `ep` claimed `pn` and moved all their *bots* by the prefix rename, so no live *bot* of theirs is named `ep-…`
- **THEN** `ep` is held by nobody at once, with no hold period, and another person's `/bot prefix ep` right after proceeds like any first claim, while the mover's next `/bot add` still names `@pn-<role>`
Test: `tests/test_commands.py` (BotPrefix.test_free_after_prefix_rename)

#### Scenario: the owner drops the prefix of the last bot, and the prefix is free
- **WHEN** the holder of `ep` has one live *bot* @ep-review and drops its prefix, so no live *bot* of theirs is named `ep-…`
- **THEN** `ep` is held by nobody at once, and another person's `/bot prefix ep` right after proceeds like any first claim
Test: `tests/test_admin.py` (BotRename.test_drop_last_bot_frees_the_claim)
