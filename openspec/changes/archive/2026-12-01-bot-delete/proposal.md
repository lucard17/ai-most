# Retire a role's bot

## Why

`aimost bot add` exists since 0.1.12, but a bot cannot be retired: a role that is gone keeps its bot, its token and its
`SESSIONS` line in the chat and on the owner's machine. Mattermost 12 has no bot-delete endpoint over REST (probed on the
IT server, 12.1.0: `POST /bots/{id}/delete` and `/undelete` answer 404 — only server tools delete permanently), so
retiring a bot is what the server itself calls delete: `disable` (the bot gets `delete_at`, the agents directory already
excludes it, the posts stay), with the bot's live tokens revoked — a disabled bot's tokens are not revoked by the server
and would work again after an enable.

## What changes

- admin plugin: a new action `bot-delete` — a person asks for their own bot, the confirmer's press decides, the edge
  revokes the bot's live tokens and disables the bot; rollback (24 h) enables it again, the tokens are not brought back
  (the same stance as `bot-enable`). The press counts only by the bot's owner, as with `bot-enable`.
- CLI: `aimost bot rm <role>` — with an admin token it acts at once; without one it sends a `bot-delete` request, and
  after the press `aimost bot rm <role> --forget` cleans the local state. Either way the local state is cleaned: the token
  file removed, the role leaves `SESSIONS`, the bridge restarts. The inbox, wake list and posts stay.
- refusal rules: a person's account (4), someone else's bot (7), a disabled bot is already retired.

## Out of scope

Permanent deletion (no REST endpoint), deleting the role's inbox or its posts, removing the role from `WAKE_LIST` and
`CHANNEL_OWNERS` (the role may outlive its bot), bot names reserved by deleted accounts (MM keeps them).
