# Tasks — admin-requests-by-role-bots

## 1. The edge serves `/agent admin` (red first)

- [x] Write the failing tests first: `tests/test_admin.py` (Requester.test_form_and_send, Refusals.test_origin_is_the_bots_owner, Refusals.test_old_command_names_the_new_one, Refusals.test_claim_only_by_the_asking_bot, Flow.test_status_line_in_the_thread).
- [x] `edgecmds.py`: the verb `admin` of `/agent` (and `admin claim`) with the checks of a card request, the call from the caller's direct message with the edge account and the caller a member of `place`; `executor`: the *origin* from the calling bot's bot owner, the request and the request card posted by the edge into the log channel, the status line with its `until` in the request's thread, edited at the end.
- [x] `/admin` answers with the line naming `/agent admin`; `EDGE_ADMIN_REQUESTER` and `EDGE_ADMIN_CMD_TOKEN` are not read; `edge.env.example` drops them.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_admin` — the check must catch: a client-sent `origin` believed, a request served from a post another account wrote, a stale or served-twice post, a claim by another bot, a status line without the end of its window or not edited when the action ends, and `/admin` executing anything.

## 2. The bridge asks as the role's bot (red first)

- [x] Write the failing tests first: `tests/test_botadmin.py`, `tests/test_admin.py` (Requester.test_wait_claims_and_self_configures, Requester.test_wait_expired_writes_nothing), `tests/test_setup.py` (AdminLeftover), `tests/test_admin.py` (Requester.test_no_bot_names_bot_add).
- [x] `aimost_admin/request.py`, `cli_bot.py`, `cli_admin.py`, `prefixsuggest.py`, `botadmin.py`: the role's own bot writes the request with its `place` into its direct message with the edge account and calls `/agent admin` there; `--wait` reads the status line; the claim through `/agent admin claim`; the bot deletes its request post after the edge's answer; no `ADMIN_BOT`.
- [x] `firstrun.py`: no special case for the admin bot; the leftover warning.
- [x] Without a bot of the asking role: exit 2 naming `/bot add` in the chat.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_botadmin -k test_admin -k test_setup` and `AIMOST_IT=1 python3 -m unittest tests.test_admin_it` on the disposable stand — the check must catch: a request posted by any bot but the role's, a `--wait` that reads the log channel, a token file written after a refusal, and a check silent about a leftover admin token.

## 3. Rollout

- [x] The integration stand (`tests/integration/up.sh`, `edge-up.sh`) without the admin bot.
- [x] Edge and bridge of the owner's server updated together; one `bot add --wait` end to end; then the `admin` bot on that server retired with `bot-delete` (Q1), and the two settings removed from the edge's environment.
- [ ] 24 hours after the retirement, with no rollback, the server's system admin erases the `admin` account with `mmctl user delete` (Q1); its old posts in the log channel go with it.

Verify: `AIMOST_IT=1 python3 -m unittest tests.test_admin_it` on the stand without the admin bot, then on the owner's server `aimost bot add <probe role> --desc "probe" --wait` — the check must catch: a stand that still needs the admin bot, and a request on the server that reaches no request card or no status line.

## 4. Documents

- [x] `docs/admin-relay.md`: step 3 (the admin bot made by hand) goes; the flow and its diagram show the role's bot, `/agent admin`, the status line.
- [x] `README.md` (the setup steps that name the admin bot), `docs/glossary.md` (`origin`: the bot owner of the calling bot; `request card`).
- [x] Run `python3 -I bin/reformat-prose --check openspec docs README.md`.

Verify: `python3 -m unittest tests.test_glossary tests.test_openspec_shape tests.test_prose_lines` — the check must catch: a broken link, a requirement without its test line, prose that is not one sentence per line.
