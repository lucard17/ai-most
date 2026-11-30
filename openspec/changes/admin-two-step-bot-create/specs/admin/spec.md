## ADDED Requirements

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

## MODIFIED Requirements

### Requirement: The confirmer's press on its own post decides
The confirmation post SHALL show the plan first (channels and people by name, counts, the first targets), then the
rollback or **irreversible**, the fingerprint (sha256 of the normalized target and what it resolved to), who asks and why
(one line in code). Its buttons SHALL be signed with `EDGE_ADMIN_SECRET`, which MUST differ from every other edge key.
Execution SHALL happen only on a press by a confirmer, on that very post (its fingerprint and nonce equal the button's),
within 15 minutes, once, and only if a second dry run gives the same fingerprint. A press after the window SHALL be
refused with a journal line, and the post SHALL say so in the thread: the buttons come off, "⌛ the deadline has passed"
is appended. Only the admin role's bot (`EDGE_ADMIN_REQUESTER`) calls the command, with the command token
(`EDGE_ADMIN_CMD_TOKEN`); the request and the confirmation live in the private log channel (`EDGE_ADMIN_LOG_CHANNEL`).

#### Scenario: a press after the window
- **WHEN** the confirmer presses 16 minutes after the post
- **THEN** an ephemeral refusal, a `refused` journal line, and the post loses its buttons with "⌛ the deadline has passed"
Test: `tests/test_admin.py` (TwoStep.test_expired_press)
