# A role's bot can be purged: the server account and the role's local tails go

## Why

`aimost bot rm` retires a bot and nothing more: the tokens are revoked, the bot is disabled, the account keeps its name, and the role's inbox, wake entry and state stay on the [owner](../../../docs/glossary.md#owner)'s machine.
A role that is gone for good therefore leaves two kinds of litter: a disabled account that holds its login forever (a new role of the same name cannot get a bot), and local files that no command removes — the next look at the inbox directory, the wake registry or the activity state shows a role that no longer exists.
The owner can clean the files by hand only by knowing the layout, and cannot remove the account at all without server access.

## What changes

- A new executor action `bot-purge` of the admin plugin's [edge](../../../docs/glossary.md#edge) executor, next to `bot-create`, `bot-enable` and `bot-delete`: it permanently deletes a bot's server account, acting only on the asker's own bot under the same [origin](../../../docs/glossary.md#origin) rules as `bot-delete`, behind the usual [confirmer](../../../docs/glossary.md#confirmer)'s button, with a dry run that lists what is deleted and what stays, recorded in the [journal](../../../docs/glossary.md#journal), and marked **irreversible** — no rollback, only a copy of the account's profile from which a new bot of the same name can be ordered.
- The server setting that permits a permanent user delete over the API (`ServiceSettings.EnableAPIUserDeletion`) is never left on: where the edge can reach the server's local socket, the purge sends its one delete over it and needs no setting; elsewhere the purge switches the setting on for its own delete and back to the value it found, as one journalled operation whose restore is always attempted and checked by reading again, and a switch left on by a crash is put back at the next edge start or purge.
- `aimost bot rm <role> --purge` mirrors the retire flow: without `--apply` it only prints the plan; with an admin token `--apply` purges on the spot; without one it sends a `bot-purge` request, and after the press `aimost bot rm <role> --purge --forget --apply` removes the local tails.
- The local tails are a fixed list removed in a fixed order — the wake registry entry first, then the token file and the `SESSIONS` line, then the role's state files — each step safe to repeat, so a run that stopped midway resumes on the next run.
- A purge is refused for a person's account, for a bot the asker does not own, and while the role's session is live or its service unit is active.
- The bot's posts are preferred to stay; when the server deletes them together with the account, that is accepted and the purge is the complete removal.
  The dry run reads the number of the bot's posts from the server and, in that case, says how many are lost; status commands and the agent directory stop naming the purged bot.
- Both the retire (`bot-delete`, `aimost bot rm <role>` with an admin token) and the purge also take the bot out of its teams and channels: today a disabled bot keeps every membership, so the channel and team member counts and lists of the chat keep naming bots that no longer work.
  The dry run lists the memberships that go — counts, the names of public channels and teams, private channels as a count — each removal is checked by reading again, a run that stopped midway resumes, a retired bot that still holds memberships can be asked again for the cleanup alone, and a membership the server refuses to remove is named with the server's reason, not retried in a loop.
  A rollback of a retire puts the bot back into its team and public channels.

## Impact

- Affected specs: `admin` (the `bot-purge` action added; the closed action list and its API paths, and the retire — memberships removed, a retired bot with memberships cleanable — modified), `status` (the purge from the CLI, its local tails, and what status and directory show afterwards added; the retire requirement removes the memberships and points at the purge for what it keeps).
- Affected code: `src/aimost_admin/executor.py` (plan, execute, path list, refusal of a rollback; the user-deletion switch, its heal at start and the local socket route; the membership step shared by `bot-delete` and `bot-purge`, the `bot-delete` rollback), `src/aimost_admin/request.py` (`bot_request` gains the purge), `src/aimost/botadmin.py` (the server purge with an admin token, the local tails), `src/aimost/cli_bot.py` (`--purge`, `--apply`), `tests/test_admin.py`, `tests/test_botadmin.py`, `tests/test_admin_it.py`, `tests/test_commands.py`, `tests/test_agents.py`, `tests/test_openspec_shape.py` (both retire requirements leave the frozen list), `docs/admin-relay.md` (the local socket mount for the purge, and the toggle route where it cannot be mounted), `src/aimost/data/config/edge.env.example` (`EDGE_LOCAL_SOCKET`).
- The toggle route depends on the server applying a config patch without a restart (`design.md`, Q4); the probe of the first task group settles it, and without it the purge ships with the local route only.
- Depends on the `wake-adapters` change: the wake entry is removed through its registry writer, `aimost wake rm`.
- The probe of the first task group settles what the server does with the posts (`design.md`, Q1); its answer decides the text of the dry run, not whether the purge ships.
- The membership cleanup of the retire uses no permanent delete and can ship on its own.
- Out of scope: the role's state kept by plugins (merge request watches, an adapter's own map of role to session) and the role's hand-written `services` line are named in the plan, not removed.
