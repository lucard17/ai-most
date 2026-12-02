## ADDED Requirements

### Requirement: A command-formed request carries the server's caller
When the [edge](../../../../../docs/glossary.md#edge) forms an admin request itself from a slash command, the request's
[origin](../../../../../docs/glossary.md#origin) SHALL be the user the command
callback carried — never a field sent by a client. The `EDGE_ADMIN_ORIGINS` check, the
[confirmers](../../../../../docs/glossary.md#confirmer), the fingerprint and the window SHALL apply to such a request
unchanged. A client-sent request keeps today's rules; its exit-2 path (no
bot of the admin role on the machine) SHALL name `/bot add` as the way for a person without a bot.

#### Scenario: the asker cannot be chosen
- **WHEN** a `/bot add` request reaches the executor
- **THEN** origin and owner are the same server-verified login and the «only for the person who asks» check passes
  by construction; nothing in the request body was taken from a client file
Test: `tests/test_commands.py` (BotAdd asserts the executor sees origin == caller)

### Requirement: A created bot is announced to its owner by the edge
After executing a `bot-create` that was formed from `/bot add`, the edge SHALL open a direct
message to the owner from its own bot: the bot exists, the person is its owner, `/bot-token <name>` gives the key, and
one line says how the owner adds the bot to a channel (the bot joins none by itself). The post MUST NOT carry the
token or any secret. The [journal](../../../../../docs/glossary.md#journal) line stays as for any executed action; a failed DM
is logged and does not undo the creation.

#### Scenario: the person learns the fact from code
- **WHEN** the confirmer's ✅ executed a command-formed `bot-create`
- **THEN** the owner's DM arrives from the edge naming `/bot-token <name>`, with no session turn anywhere after the press
Test: `tests/test_admin.py`, `tests/integration/`
