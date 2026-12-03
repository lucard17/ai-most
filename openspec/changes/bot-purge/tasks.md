# Tasks — purging a role's bot

## 0. Probe the server before any code (answers design Q1–Q3)

- [ ] Against the disposable Mattermost of `tests/integration/` (local mode on, `EnableAPIUserDeletion` set through `mmctl --local config set`): create a bot, post three posts with its token, call `DELETE /users/{id}?permanent=true` with the edge's token; record whether the call accepts a bot account or needs `POST /bots/{id}/convert_to_user` first, whether the posts survive, how a surviving post shows its author, and whether a new bot of the same login can be created at once.
- [ ] Record the answers in `design.md` (Q1–Q3 closed or the maintainer's choice named) before group 1 starts; if the posts do not survive, stop here — the maintainer decides.

Verify: `AIMOST_IT=1 python3 -m unittest tests.test_admin_it.BotPurgeProbe -v` — the check must catch: a permanent delete that takes the bot's posts with it (the assertion "three posts still readable after the delete" fails), and a login that cannot be re-created after the purge.

## 1. The executor action `bot-purge` (red first)

- [ ] Write the failing tests first: `tests/test_admin.py` (BotPurge: keeps posts, refusals, user deletion off, no rollback, already gone; AnyPerson.test_purge_own_and_foreign; Refusals.test_api_paths for a permanent user delete outside the purge).
- [ ] Add `bot-purge` to `ACTIONS` and `ACTIONS_HELP`; `validate` takes `{"username"}` only, as for `bot-delete`.
- [ ] `plan`: the ownership and origin checks of `bot-delete` (a retired bot allowed), the live tokens, the "deleted / stays" lines, the refusal while `EnableAPIUserDeletion` is off or the note when it cannot be read.
- [ ] Path list: `DELETE /users/{id}` with `permanent` only for `bot-purge`; the tokens read and revoke paths and `GET /config` opened to it; `path_ok` allows `permanent=true` on users only for this action.
- [ ] `execute`: write the profile copy (no copy, no delete), revoke the tokens and re-check, delete permanently, read again — `done` only on 404.
- [ ] `post_text` says **irreversible** for `bot-purge` and what the copy can do; `rollback_plan` refuses it; the press counts only by the bot's owner.
- [ ] `request.bot_request` builds the `bot-purge` request.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_admin -v` — the check must catch: a purge of a foreign bot or a person reaching a write, a `permanent=true` user delete sent by any other action, a rollback of a purge that is not refused, a `done` while the user id still answers, and a delete that ran before the copy was written.

## 2. The CLI `aimost bot rm <role> --purge` (red first)

- [ ] Write the failing tests first: `tests/test_botadmin.py` (Purge: dry run writes nothing, with an admin token, forget waits for the server, live role refused), `tests/test_admin.py` (Requester.test_bot_rm_purge_asks).
- [ ] Parse `--purge` and `--apply` in `cli_bot._rm`; `--apply` without `--purge` and `--purge` with `--shared` follow the retire's rules; update the module docstring and exit codes (8 — the role is live).
- [ ] Without `--apply`: print the plan from the server's answers and the local tails, write and send nothing.
- [ ] With an admin token: `botadmin.purge` — the checks of `rm`, the live-role refusal, the server half in the order of the executor, then the local tails.
- [ ] Without one: send the request; `--purge --forget --apply` asks the chat with another working token of the connection and refuses while the login is listed or the chat cannot be asked.
- [ ] The live-role check: the bridge's live-session view and `services.states()`; refuse when the view does not answer; a harness without liveness is named, not refused.
- [ ] The result names `aimost agents publish`, and names `--purge --forget --apply` on the owner's machine when nothing was cleaned here.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_botadmin tests.test_admin -v` — the check must catch: a dry run that touches a file or sends an API write, a `--forget` that removes the inbox while the chat still lists the bot, and a purge of a live role (or with a silent live-session view) that writes anything.

## 3. The local tails: order, idempotency, neighbours (red first)

- [ ] Write the failing tests first: `tests/test_botadmin.py` (PurgeTails: resume and twice, neighbour untouched).
- [ ] `botadmin.purge_tails`: the ordered list of the spec, each step "removed" / "not there"; the wake entry through the registry writer of the `wake-adapters` change (`aimost wake rm`); keys removed from the shared JSON files by atomic replace.
- [ ] Name, do not touch: the `services` line, the `HOURS` entry, plugin state.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_botadmin -v` — the check must catch: a step that fails on a second run, a run stopped midway that does not resume, a changed byte in another role's files or keys, and a wake entry removed by a write that bypasses the registry writer.

## 4. Status and directory afterwards

- [ ] Write `tests/test_commands.py` (StatusWho.test_purged_bot_absent) and `tests/test_agents.py` (Table.test_purged_bot_absent) against a fake server where the purged user answers 404 and is absent from the lists.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_commands tests.test_agents -v` — the check must catch: a purged bot listed by `/agent who`, an `/agent status <role>` answer other than "No bot for role", and a directory row for it.

## 5. Over the disposable Mattermost, and the spec gates

- [ ] `tests/test_admin_it.py` (BotPurge.test_purge_keeps_posts) and `tests/test_botadmin.py` (Real) for the admin-token purge.
- [ ] Remove `("openspec/specs/status/spec.md", "The owner retires a role's bot")` from `CANON_UNKEPT` in `tests/test_openspec_shape.py` when the delta is archived (the modified requirement now carries `Test:`).
- [ ] `docs/admin-relay.md`: the one-time `EnableAPIUserDeletion` step for servers that allow `bot-purge`.

Verify: `AIMOST_IT=1 python3 -m unittest tests.test_admin_it tests.test_botadmin -v` and `AIMOST_IT=0 python3 -m unittest tests.test_glossary tests.test_openspec_shape -v` — the check must catch: posts gone after a real purge, a login that answers after it, and a requirement without its `Test:` line.
