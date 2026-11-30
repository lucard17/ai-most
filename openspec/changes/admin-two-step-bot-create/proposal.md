# Two-step bot creation; the edge checks its rights at start; an expired press answers

## Why

Mattermost 12.1 `POST /api/v4/bots` refuses a session that belongs to a bot (`createBot` checks `user.IsBot` after the
permission check, regardless of roles — bot.go v12.1.0). The edge executes with its bot token, so every confirmed
`bot-create` dies midway with 403 (journal of mp-chat, 01.12: `confirmed_by=l17 → started → error 403`). The dry run is
GET-only and cannot see this; the confirmer's press burns on a doomed plan.

Two smaller holes showed in the same incident: a press after the 15-minute window answers with an ephemeral line only —
the thread and the post look untouched — and the edge starts without proving its token can manage the system, so a
missing right surfaces only on the first press.

## What changes

- `bot-create` executes as `POST /users` (an ordinary account with the bot's login; a throwaway password, no welcome
  mail; the mail is `<login>@bots.<site host>`, shown in the plan) → `POST /users/<id>/convert_to_bot` (needs only
  `manage_system`, no `IsBot` check) → `PUT /bots/<id>` for the name and description → assign, team, channels as before.
  The edge no longer calls `POST /bots` at all; the path leaves the list.
- Rollback: a failure before the conversion removes the half-made user (`DELETE /users/<id>` — `manage_system`, no
  `IsBot` check); after it, as before, disable the bot.
- The edge runs `GET /config` at start when the admin plugin is on (a new plugin extension `startup`): no
  `manage_system` — the edge does not listen, and says why.
- A press after the window patches the confirmation post: "⌛ the deadline has passed", the buttons are removed, the
  journal keeps the refusal.

## Impact

- Affected specs: `admin` (execution of `bot-create`, rollback, press expiry), `edge` (plugin startup checks).
- Affected code: `aimost_admin/executor.py`, `aimost_admin/__init__.py`, `aimost/plugins.py`, `aimost/edge.py`,
  `tests/fakechat.py`, `tests/test_admin.py`.
- No change to the request form, `/admin` command, origins or confirmers; the confirmer sees one more line (the mail).
