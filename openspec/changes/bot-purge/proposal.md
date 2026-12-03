# A role's bot can be purged: the server account and the role's local tails go, its posts stay

## Why

`aimost bot rm` retires a bot and nothing more: the tokens are revoked, the bot is disabled, the account keeps its name, and the role's inbox, wake entry and state stay on the [owner](../../../docs/glossary.md#owner)'s machine.
A role that is gone for good therefore leaves two kinds of litter: a disabled account that holds its login forever (a new role of the same name cannot get a bot), and local files that no command removes — the next look at the inbox directory, the wake registry or the activity state shows a role that no longer exists.
The owner can clean the files by hand only by knowing the layout, and cannot remove the account at all without server access.

## What changes

- A new executor action `bot-purge` of the admin plugin's [edge](../../../docs/glossary.md#edge) executor, next to `bot-create`, `bot-enable` and `bot-delete`: it permanently deletes a bot's server account, acting only on the asker's own bot under the same [origin](../../../docs/glossary.md#origin) rules as `bot-delete`, behind the usual [confirmer](../../../docs/glossary.md#confirmer)'s button, with a dry run that lists what is deleted and what stays, recorded in the [journal](../../../docs/glossary.md#journal), and marked **irreversible** — no rollback, only a copy of the account's profile from which a new bot of the same name can be ordered.
- `aimost bot rm <role> --purge` mirrors the retire flow: without `--apply` it only prints the plan; with an admin token `--apply` purges on the spot; without one it sends a `bot-purge` request, and after the press `aimost bot rm <role> --purge --forget --apply` removes the local tails.
- The local tails are a fixed list removed in a fixed order — the wake registry entry first, then the token file and the `SESSIONS` line, then the role's state files — each step safe to repeat, so a run that stopped midway resumes on the next run.
- A purge is refused for a person's account, for a bot the asker does not own, and while the role's session is live or its service unit is active.
- The bot's posts stay in their channels; status commands and the agent directory stop naming the purged bot.

## Impact

- Affected specs: `admin` (the `bot-purge` action added; the closed action list and its API paths modified), `status` (the purge from the CLI, its local tails, and what status and directory show afterwards added; the retire requirement points at the purge for what it keeps).
- Affected code: `src/aimost_admin/executor.py` (plan, execute, path list, refusal of a rollback), `src/aimost_admin/request.py` (`bot_request` gains the purge), `src/aimost/botadmin.py` (the server purge with an admin token, the local tails), `src/aimost/cli_bot.py` (`--purge`, `--apply`), `tests/test_admin.py`, `tests/test_botadmin.py`, `tests/test_admin_it.py`, `tests/test_commands.py`, `tests/test_agents.py`, `tests/test_openspec_shape.py` (the retire requirement leaves the frozen list), `docs/admin-relay.md` (the server setting a purge needs).
- Depends on the `wake-adapters` change: the wake entry is removed through its registry writer, `aimost wake rm`.
- Blocked on the open question in `design.md` about the server mechanism: the documented permanent user delete also deletes the user's posts, which this change must not do.
- Out of scope: the role's state kept by plugins (merge request watches, an adapter's own map of role to session) and the role's hand-written `services` line are named in the plan, not removed.
