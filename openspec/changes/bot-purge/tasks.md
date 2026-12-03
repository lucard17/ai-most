# Tasks — purging a role's bot

## 0. Probe the server before any code (answers design Q1–Q3, Q5–Q8)

- [ ] Against the disposable Mattermost of `tests/integration/` (local mode on, `EnableAPIUserDeletion` set through `mmctl --local config set`): create a bot, post three posts with its token (one in a channel it then leaves, one in an archived channel), count them with the edge's token by the read of Q8, call `DELETE /users/{id}?permanent=true` with the edge's token; record whether the call accepts a bot account or needs `POST /bots/{id}/convert_to_user` first, whether the posts survive (Q1), how a surviving post shows its author (Q3, only if they survive), which read counted all three before the delete (Q8), and whether a new bot of the same login can be created at once.
- [ ] On the same server: put a bot into a team, its `town-square`, a public, a private and an archived channel; remove it from the team with the edge's token (`DELETE /teams/{id}/members/{id}`); record whether every channel membership went with the team, the team's and each channel's member count and list afterwards, whether the team member row is gone or only marked (Q7), and the system messages left in each channel (Q6); then, with the team kept, remove the bot from the archived channel and from `town-square` one by one and record the answers (`api.channel.remove.default.app_error` expected for `town-square`), and repeat the team removal in a group-constrained team where the edition allows it (Q5).
- [ ] Record the answers in `design.md` (Q1–Q3, Q5–Q8 closed) before group 2 starts; the answer to Q1 picks the dry run's posts line of D9 ("deleted with the account" or "stay"), it does not stop the purge; group 1 does not wait for it.

Verify: `AIMOST_IT=1 python3 -m unittest tests.test_admin_it.BotPurgeProbe tests.test_admin_it.MembershipProbe -v` — the check must catch: a recorded case for the posts that the server does not take (the probe asserts the three posts are gone or readable after the delete exactly as recorded), a post count that misses the post in the left or the archived channel, a login that cannot be re-created after the purge, and a team removal that leaves a channel membership or a member count unchanged.

## 1. Memberships out with the retire (red first; does not wait for Q1)

- [ ] Write the failing tests first: `tests/test_admin.py` (BotDelete: retire removes memberships, retired bot with memberships, refused membership named, resume, retire and rollback with the memberships, already retired; Refusals.test_api_paths for a team member delete outside the bot actions), `tests/test_botadmin.py` (Rm.test_removes_memberships, Rm.test_retired_bot_memberships).
- [ ] Path list: `DELETE /teams/{id}/members/{id}` for `bot-delete` and `bot-purge` only, the channel member delete opened to them, `GET /users/{id}/teams` and `GET /users/{id}/teams/{id}/channels` (`include_deleted`) for reading; `POST /teams/{id}/members` and the channel member add for `rollback:bot-delete`.
- [ ] One membership step shared by `bot-delete`, `bot-purge` and `botadmin.rm`: read the teams and channels, leave each team, remove each channel membership still read, check each by reading again, "removed" / "not there", a refusal named with the server's error id and not retried.
- [ ] `plan` of `bot-delete`: the memberships per team (public by name, archived marked, private as a count); "already retired — memberships only" when the bot is disabled and memberships remain, "already retired" when none remain; the ids into the copy.
- [ ] `execute` of `bot-delete`: tokens, disable, memberships; "done k of n" counts the memberships.
- [ ] `rollback:bot-delete`: enable, the teams and public channels back from the copy, the private channels named "ask a member of that channel".
- [ ] `botadmin.rm`: the same step after the disable, also for a bot already retired; the result names the counts and the refusals; exit code 0 with a refusal.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_admin tests.test_botadmin -v` — the check must catch: a retire that leaves a team or channel membership the server allows to remove, a private channel's name in the confirmation post, a retired bot with memberships refused as "already retired", a second run that sends a removal for a membership already gone, a refused membership that fails the retire or is retried in a loop, a team member delete sent by any other action, a post deleted or edited, and a rollback that adds the bot to a private channel.

## 2. The executor action `bot-purge` (red first)

- [ ] Write the failing tests first: `tests/test_admin.py` (BotPurge: posts deleted, posts stay, post count unknown, removes memberships, refusals, user deletion off, no rollback, already gone; AnyPerson.test_purge_own_and_foreign; Refusals.test_api_paths for a permanent user delete and the post count read outside the purge).
- [ ] Add `bot-purge` to `ACTIONS` and `ACTIONS_HELP`; `validate` takes `{"username"}` only, as for `bot-delete`.
- [ ] `plan`: the ownership and origin checks of `bot-delete` (a retired bot allowed), the live tokens, the post count read from the server with the verdict recorded by group 0 ("deleted with the account" / "stay", "count unknown" when the read fails), the "deleted / stays" lines, the refusal while `EnableAPIUserDeletion` is off or the note when it cannot be read.
- [ ] Path list: `DELETE /users/{id}` with `permanent` only for `bot-purge`; the tokens read and revoke paths, the post count read of Q8 and `GET /config` opened to it; `path_ok` allows `permanent=true` on users only for this action.
- [ ] `execute`: write the profile copy (no copy, no delete), revoke the tokens and re-check, the membership step of group 1 (a refusal does not stop the delete), delete permanently, read again — `done` only on 404.
- [ ] `post_text` says **irreversible** for `bot-purge`, repeats the post count and its verdict, and says what the copy can do; `rollback_plan` refuses it; the press counts only by the bot's owner.
- [ ] `request.bot_request` builds the `bot-purge` request.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_admin -v` — the check must catch: a purge of a foreign bot or a person reaching a write, a `permanent=true` user delete sent by any other action, a rollback of a purge that is not refused, a `done` while the user id still answers, a delete that ran before the copy was written, a dry run or confirmation post without the post count, its verdict or the word irreversible, "Posts: 0" for a count that could not be read, and a post delete sent by the edge itself.

## 3. The CLI `aimost bot rm <role> --purge` (red first)

- [ ] Write the failing tests first: `tests/test_botadmin.py` (Purge: dry run writes nothing, with an admin token, forget waits for the server, live role refused), `tests/test_admin.py` (Requester.test_bot_rm_purge_asks).
- [ ] Parse `--purge` and `--apply` in `cli_bot._rm`; `--apply` without `--purge` and `--purge` with `--shared` follow the retire's rules; update the module docstring and exit codes (8 — the role is live).
- [ ] Without `--apply`: print the plan from the server's answers (with an admin token the post count and its verdict as in group 2) and the local tails, say the purge is irreversible, write and send nothing.
- [ ] With an admin token: `botadmin.purge` — the checks of `rm`, the live-role refusal, the server half in the order of the executor, then the local tails.
- [ ] Without one: send the request; `--purge --forget --apply` asks the chat with another working token of the connection and refuses while the login is listed or the chat cannot be asked.
- [ ] The live-role check: the bridge's live-session view and `services.states()`; refuse when the view does not answer; a harness without liveness is named, not refused.
- [ ] The result names `aimost agents publish`, and names `--purge --forget --apply` on the owner's machine when nothing was cleaned here.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_botadmin tests.test_admin -v` — the check must catch: a dry run that touches a file or sends an API write, a `--forget` that removes the inbox while the chat still lists the bot, and a purge of a live role (or with a silent live-session view) that writes anything.

## 4. The local tails: order, idempotency, neighbours (red first)

- [ ] Write the failing tests first: `tests/test_botadmin.py` (PurgeTails: resume and twice, neighbour untouched).
- [ ] `botadmin.purge_tails`: the ordered list of the spec, each step "removed" / "not there"; the wake entry through the registry writer of the `wake-adapters` change (`aimost wake rm`); keys removed from the shared JSON files by atomic replace.
- [ ] Name, do not touch: the `services` line, the `HOURS` entry, plugin state.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_botadmin -v` — the check must catch: a step that fails on a second run, a run stopped midway that does not resume, a changed byte in another role's files or keys, and a wake entry removed by a write that bypasses the registry writer.

## 5. Status and directory afterwards

- [ ] Write `tests/test_commands.py` (StatusWho.test_purged_bot_absent) and `tests/test_agents.py` (Table.test_purged_bot_absent) against a fake server where the purged user answers 404 and is absent from the lists.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_commands tests.test_agents -v` — the check must catch: a purged bot listed by `/agent who`, an `/agent status <role>` answer other than "No bot for role", and a directory row for it.

## 6. Over the disposable Mattermost, and the spec gates

- [ ] `tests/test_admin_it.py` (BotPurge.test_purge_posts_as_planned, BotDelete.test_memberships_on_a_real_server) and `tests/test_botadmin.py` (Real) for the admin-token purge.
- [ ] Remove `("openspec/specs/status/spec.md", "The owner retires a role's bot")` and `("openspec/specs/admin/spec.md", "Retiring a bot revokes its tokens first")` from `CANON_UNKEPT` in `tests/test_openspec_shape.py` when the delta is archived (the modified requirements now carry `Test:`).
- [ ] `docs/admin-relay.md`: the one-time `EnableAPIUserDeletion` step for servers that allow `bot-purge`.

Verify: `AIMOST_IT=1 python3 -m unittest tests.test_admin_it tests.test_botadmin -v` and `AIMOST_IT=0 python3 -m unittest tests.test_glossary tests.test_openspec_shape -v` — the check must catch: posts after a real purge that differ from the dry run's verdict, a login that answers after it, a member count that keeps a retired bot, and a requirement without its `Test:` line.
