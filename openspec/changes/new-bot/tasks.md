# Tasks

Depends on `admin-two-step-bot-create` (the create path). Order matters: the edge side lands before the CLI waits on it.

## 1. The hold — edge (`src/aimost_admin/executor.py`)
- [x] after `bot-create` reaches `result=done` for a new bot with `target.owner == req.origin`: issue the token, write
      `held/<request id>.json` (0600, `EDGE_ADMIN_HOLD_S` default 900), journal `held` (no value), append the claim hint
      to the result line. Write the hold BEFORE the result prop is patched — a visible `done` must always be claimable.
- [x] hold issue/write failure: journal `held: error`, result stays `done`, the person's `/bot-token` note still shown.
- [x] tests `tests/test_admin.py` (Claim.test_held_once_for_the_requester): value in no journal line and no post.

## 2. `/admin claim` — edge (dispatched in `executor.command`)
- [x] the claim subcommand; checks in the design order (held → caller is the request's poster → window → once);
      delete the file before answering; response = the token in a fenced last line, nothing posted.
- [x] refusal journal lines (request id + caller, never the value); expired: revoke (`POST /users/tokens/revoke`) + remove.
- [x] tests (Claim.test_claim_once_and_author): own claim ok once; foreign caller; a person's call; late call.

## 3. `--wait` — CLI (`src/aimost/cli_bot.py`)
- [x] `--wait [--timeout <s>]` on `add` without an admin token: poll the request post's result prop; on `done` claim via
      `/commands/execute`; token → token file (0600, never printed), then the existing `--admit` tail; exit 1 refused,
      2 expired/timeout — nothing written. Docstring and exit-code table updated; without `--wait` — byte-identical today.
- [x] tests (Requester.test_wait_claims_and_self_configures, .test_wait_expired_writes_nothing): request and in-process
      executor over the fake chat, time via the injectable clock.

## 4. `/new-bot` — plugin (`commands/new-bot.md`, `tests/test_plugin.py`)
- [x] the command file (role + description from the arguments, the exact `aimost bot add … --wait` line, report in thread).
- [x] test: the shipped file names the command and that line.

## 5. Docs
- [x] `docs/admin-relay.md`: the flow diagram (mermaid from the proposal), the hold and the claim, expiry, the person's
      path unchanged.
- [x] `README.md`: bot creation section — from the requester: a message and the ✅.

## 6. Before the PR
- [x] full suite from `tests/` (`python3 -m unittest discover -s . -t .`), `aiw public-check` filtered to the diff,
      English-only, commit with the Co-Authored-By trailer, PR ends with the Generated-with line.
