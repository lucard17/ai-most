# Tasks — `/bot rename` from the chat

## 1. The press, the names and no rollback (red first)

- [ ] Write the failing tests first: `tests/test_admin.py` (BotRename: the card explains any free name, no rollback and the reverse is named; BotPrefixRename: the card explains the prefix; BotDelete and BotEnable: a confirmer presses; BotDelete: retire then enable).
- [ ] `executor`: a confirmer presses `bot-rename`, `bot-prefix-rename`, `bot-delete` and `bot-enable`; the bot-owner-only press rule goes.
- [ ] `executor`: the dry run of `bot-rename` and `bot-prefix-rename` refuses only a taken name, a name outside the username rule, another person's bot and an equal prefix; the card says what the asker wants and notes a name under another person's prefix, a bare name, and a prefix the asker does not hold.
- [ ] `executor`: the rollbacks of `bot-rename`, `bot-prefix-rename`, `bot-delete` and `bot-enable` removed with their API paths; a rollback of them is refused as "no rollback: ask for the reverse action"; the result post names the reverse request.
- [ ] Remove the tests of the removed rollbacks and of the owner-only press (BotRename.test_rollback, test_rollback_name_taken, test_only_the_owner_presses_a_rollback, test_drop_prefix_rollback; BotPrefixRename.test_rollback, test_rollback_name_taken; BotDelete.test_retire_and_rollback).

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_admin -v` — the check must catch: a confirmer's press refused, a name under another person's prefix refused or passed without a note, a bot rollback accepted, a result post without the reverse request.

## 2. The command (red first)

- [ ] Write the failing tests first: `tests/test_commands.py` (BotRename: all to a claimed prefix, an unclaimed prefix is named, another person's bot is refused, status, help, the three forms parsed and nothing else).
- [ ] `edgecmds.bot_rename`: the three forms, the request formed by the edge's code with the caller as origin and bot owner, the ephemeral answers with the card's notes, `status` from the journal; the registry entry in `commands`.
- [ ] `executor`: the result of a request formed by `/bot rename` posted to the caller's direct message with the edge account, with the local command and the reverse request.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_commands tests.test_admin -v` and `AIMOST_IT=1 python3 -m unittest tests.test_admin_it` (BotRename.test_a_person_moves_their_bots) on the disposable stand — the check must catch: a request that names another person's bot, an unclaimed prefix recorded without its note, a result that reaches nobody, and an answer that needs a session turn.

## 3. Documents

- [ ] `docs/admin-relay.md`: `/bot rename` among the ways to ask; the bot actions pressed by a confirmer; the card's notes as the guard; undo by the reverse action, the bot rollbacks gone; `EDGE_ADMIN_ORIGINS` entries for people.
- [ ] `README.md`: `/bot rename` in the command list.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
