## ADDED Requirements

### Requirement: The owner retires a role's bot
`aimost bot rm <role>` SHALL retire the role's bot. With an admin token the CLI SHALL revoke the bot's live tokens and
disable the bot (the server's delete; the account and its posts stay) and clean the local state: the token file removed,
the role removed from the connection's `SESSIONS`, the bridge restarted. Without an admin token the CLI SHALL send a
`bot-delete` request of the admin plugin (admin spec) and say that after the press `aimost bot rm <role> --forget` does
the local cleanup; `--forget` SHALL clean the local state without touching the chat and SHALL be safe to run twice. An
already disabled bot SHALL count as retired (the command succeeds, local state is cleaned). The role's inbox, wake list,
owned channels and the bot's posts SHALL stay. A name taken by a person's account (exit code 4) and a bot owned by
someone else (exit code 7) MUST NOT be retired silently.

#### Scenario: retire with an admin token
- **WHEN** the owner runs `aimost bot rm deploy` and holds an admin token
- **THEN** the bot @owner-deploy is disabled with its tokens revoked, the token file is gone, `deploy` is no longer in
  `SESSIONS`; a second run succeeds too and says the bot is already retired (if the chat stops listing the name entirely,
  the run is a local no-op)
NEW. Test: `tests/test_botadmin.py` (Rm), `tests/test_botadmin.py` (Real, on the disposable Mattermost)

#### Scenario: retire through the admin plugin
- **WHEN** the owner runs `aimost bot rm deploy` without an admin token
- **THEN** a `bot-delete` request in the admin log channel and the hint to run `aimost bot rm deploy --forget` after the
  press; `--forget` removes the token file and the `SESSIONS` line
NEW. Test: `tests/test_admin.py` (Requester.test_bot_rm_asks)
