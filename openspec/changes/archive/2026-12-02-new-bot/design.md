# Design: the hold, the claim, the wait

## The hold (edge, admin executor)

- Where: `bot-create` executed `result=done` for a NEW bot whose `target.owner == req.origin` (a self-request; `--owner`
  requests never reach here — their owner is another person). `bot-enable` never holds (a re-enabled bot's token was
  revoked with the old one; `/bot-token` rotates).
- The executor calls `POST /users/<bot id>/tokens` (same rights as the rest of its writes), writes
  `<EDGE_ADMIN_STATE>/held/<request post id>.json` {bot, bid, token, at} with mode 0600 (like `backup/` files),
  journals `held` with the request id and the bot — never the value — and appends to the request post's result line:
  “token held for the requester, once — claim it: /admin claim <post id>” (the value is not in the post).
- Failure to issue or write the hold does not undo the created bot: the journal says `held: error …`, and the person's
  `/bot-token` path still works.

## The claim (edge, admin plugin command)

- A subcommand of the same admin command: `/admin claim <request post id>` (dispatched in `executor.command` before the
  post-id branch; the hold window is `EDGE_ADMIN_HOLD_S`, default = the confirmation window). It answers like
  `/bot-token`: the response text is visible only to the caller (via `/commands/execute` — the requester's bot reads it
  from the API response; nothing is posted).
- Checks, in order; every refusal is a journal line naming the request and the caller, never the value:
  1. a hold exists for that request id — else "nothing is held for that request";
  2. the caller's user id == the user who POSTED the request post — else "only the requester's bot may claim";
     (a person typing the command in chat is just another caller: refused);
  3. `now - at <= EDGE_ADMIN_HOLD_S` (default = the confirmation window, 900 s) — else "expired";
  4. not yet claimed.
- On success: the file is deleted first, then the token is returned in the response text, last line, in a fenced block
  (the only place the value exists outside the two 0600 files). The journal records `claimed` with the request id.
- Expired and never claimed: the next claim, or the next admin-command tick, revokes the token
  (`POST /users/tokens/revoke`, value in body only) and removes the file.

## The wait (CLI, `aimost bot add … --wait [--timeout <s>]`)

- After `request.send` returns the request post id: poll `GET /posts/<id>` for the result prop (`P("admin_result")`)
  every few seconds up to `--timeout` (default `confirm.TTL_S`). A refusal/expiry on the post → exit 1/2, nothing local
  is touched.
- On `result=done`: `/commands/execute` with `/admin claim <request post id>` by the same admin-role bot that posted the request;
  the token from the response goes straight into `bots/<conn>/<role>` (0600) — not to stdout, not to the log. Then the
  existing `--admit` tail: SESSIONS line, bridge restart, `/users/me` check with the new token.
- If the claim says "expired": exit 2 and say so — the person can still `/bot-token`; nothing half-written.
- Without `--wait` the printed “after the press: …” tail stays exactly as today (the person's path is untouched).

## `/new-bot` (plugin command)

`commands/new-bot.md` — instructions to the session, not code: take `<role>` and the description from the arguments
(refuse an empty one — the card shows it), run `aimost bot add <role> --desc "<…>" --wait`, post the outcome in the
current thread. The refusal cases (role already has a token, description missing) print the CLI's own error.

## Why not the alternatives

- `/bot-token` into the agent's chat (the old way): the value lives in a post's history — rejected by the maintainer
  (“the token must not land in the chat”).
- The bridge picking the token up for every machine (the first retell): each machine's admin bot claims for its own
  requests — no central writer, no cross-machine reach, and it matches the maintainer's “the agent goes and gets the
  token itself”.
- A synchronous confirm-style one-shot post instead of the admin request: the admin plugin already carries the closed
  list, origins, fingerprints, journal and rollback — the flow rides on it, not around it.
