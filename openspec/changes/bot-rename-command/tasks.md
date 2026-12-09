# Tasks — `/bot rename` from the chat

## 1. The press and the names (red first)

- [ ] Write the failing tests first: `tests/test_admin.py` (BotRename: the press follows the setting, any free name follows the setting, the rollback press follows the setting; BotPrefixRename: the rollback press follows the setting; BotDelete and BotEnable: the press follows the setting).
- [ ] `executor`: `EDGE_ADMIN_BOT_PRESS=confirmer|owner` (default `confirmer`) for `bot-rename`, `bot-prefix-rename`, `bot-delete`, `bot-enable` and their rollbacks; a bot owner who is a confirmer presses once.
- [ ] `executor`: `EDGE_ADMIN_RENAME_NAMES=any|prefix` (default `any`) in the dry run of `bot-rename`; a name under another person's login or held prefix refused under both.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_admin -v` — the check must catch: a confirmer's press refused under the default, an owner-only press accepted from a confirmer under `owner`, a free name refused under `any`, a name under another person's prefix accepted, and a free name accepted under `prefix`.

## 2. The command (red first)

- [ ] Write the failing tests first: `tests/test_commands.py` (BotRename: all to a claimed prefix, unclaimed prefix is refused, another person's bot is refused, status, help, the three forms parsed and nothing else).
- [ ] `edgecmds.bot_rename`: the three forms, the request formed by the edge's code with the caller as origin and bot owner, the ephemeral answers, `status` from the journal; the registry entry in `commands`.
- [ ] `executor`: the result of a request formed by `/bot rename` posted to the caller's direct message with the edge account, with the local command.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_commands tests.test_admin -v` and `AIMOST_IT=1 python3 -m unittest tests.test_admin_it` (BotRename.test_a_person_moves_their_bots) on the disposable stand — the check must catch: a request that names another person's bot, a request card for an unclaimed prefix, a result that reaches nobody, and an answer that needs a session turn.

## 3. Documents

- [ ] `docs/admin-relay.md`: `/bot rename` among the ways to ask, `EDGE_ADMIN_BOT_PRESS` and `EDGE_ADMIN_RENAME_NAMES` among the settings, and `EDGE_ADMIN_ORIGINS` entries for people.
- [ ] `README.md`: `/bot rename` in the command list.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
