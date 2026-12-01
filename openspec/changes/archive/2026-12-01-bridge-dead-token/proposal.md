# A dead role token must not take the connection down

## Why

A production outage on 01.12.2026: four role bots were retired through the admin relay by a person, which revoked their
tokens on the server — but the token files stayed on the owner's machine (the retire ran on the chat server, not there).
The next bridge restart could not bring the connection up at all: the per-connection context asked `/users/me` for every
bot file without a guard, the first dead token (HTTP 401) raised through `Link()` and the connection was declared
"did not come up", retried forever. Nothing was delivered to any role of that connection for 2 h 35 m. A second layer
made it worse: a pass iterates the bots and an exception in one bot's pass aborts the whole pass, so even a transient
failure of one role loses the other roles' events of that pass (they arrive late by `since`, nothing is lost forever).

Dead token files after a retire are easy to leave behind precisely because the admin plugin's `bot-delete` and
`aimost bot rm` executed on another machine clean only the local state of the machine they run on — the result line
("no token file") reads as "nothing left to do".

## What changes

- `linkctx.Ctx.__init__`: a bot whose `/users/me` answers 401/403 (an invalid, revoked or revoked-session token) is
  **skipped** — a warning names the role and the error, the role goes to `ctx.dead`; other roles of the connection come
  up and work. Any other error (network, 5xx) still raises — the connection genuinely is not up and belongs in the
  retry queue. `linkctx.context()` does not rebuild the context every call just because roles were skipped (the wanted
  set is remembered, not the surviving one).
- `Link.once`: a bot's pass failing (any error) is logged and the pass continues with the remaining bots; the full-pass
  bookkeeping ("not delivered" warnings, tick hooks, heartbeat) still runs. The failed bot is retried on the next pass.
- `aimost bot rm` with an admin token, when the local state had nothing to clean (the retire ran where the owner's files
  are not — the edge host, a container): the result names the trap — the owner's machine keeps its own token file and
  `SESSIONS` line, and says to remove them there with `aimost bot rm <role> --forget`.

## Out of scope

Removing token files on a remote machine (the bridge cannot reach the owner's disk); deleting the role's inbox or
`SESSIONS` entries elsewhere; auto-deleting local token files at context-build time (a dead token may be a server
glitch — the warning tells what to do, deleting secrets without being asked does not).
