# Liveness and nudge for `codex`: a live idle session is woken through `codex queue`

## Why

A Codex role open in a terminal or the desktop app never got a *[wake](../../../docs/glossary.md#wake)*: the dispatcher launched `codex exec resume`, Codex refused it with "active writer", and the event waited for the *[owner](../../../docs/glossary.md#owner)*'s next typed turn.
Codex holds a thread writer lock (`$CODEX_HOME/thread-writer-locks/<session>.lock`) while any process writes the session, and the tail of the session's rollout says whether a turn runs.
`codex queue --thread <session> --message <text>` gives the open session a message that it runs as its next turn.
The `codex` *[adapter](../../../docs/glossary.md#adapter)* reads that lock as its *[liveness](../../../docs/glossary.md#liveness)* and queues the wake prompt as its *[nudge](../../../docs/glossary.md#nudge)*, as the `claude` courier and the `mcode` terminal window do.

## What changes

- The `codex` *adapter* has `live`: Codex's thread writer lock is probed with a non-blocking shared flock (opened read-only outside Windows, the file is never created) — free or gone is `none`, held is a live session whose rollout tail says `busy` after `task_started` and `idle` after `task_complete` or `turn_aborted`; `None` when the lock cannot be probed or, held, the rollout cannot tell.
- A live idle session is nudged with `codex queue --thread <session> --message <wake prompt>`: the open session, or its `codex app-server` daemon still holding it, runs the prompt as its next turn, and the session's own hooks hand the inbox.
- The *adapter* declares `WAKE_DETACHED`: `codex exec resume` is started detached and judged by the *[inbox cursor](../../../docs/glossary.md#inbox-cursor)*, and an unread batch is launched again no more often than `AIMOST_RESUME_RETRY_S` (900 s).
- With *liveness* the *[relaunch](../../../docs/glossary.md#relaunch)* policy applies to Codex entries: a closed session is resumed only with `relaunch = "on"` (the default `warn` sends the *owner* the start hint); `hint` names `--relaunch on`.

## Impact

- Affected specs: `delivery` ("Codex uses the same inboxes" modified).
- Affected code: `src/aimost/adapters/codex.py` (`live`, `nudge`, `WAKE_DETACHED`, `hint`).
- Affected tests: `tests/test_adapters.py` (CodexAdapter: *liveness*, nudge), `tests/test_dispatch.py` (CodexWake: an idle live session is nudged through its queue, a busy one is left alone).
- Affected documents: `docs/adapters.md` (the bundled `codex` *adapter*), `docs/codex.md` §5.
- Deployment: a Codex role in the *[wake registry](../../../docs/glossary.md#wake-registry)* needs `relaunch = "on"` for a closed session to be resumed; an existing Codex entry gets it with `aimost wake add … --relaunch on`.
- Out of scope: `sessions()` for Codex (*[bot](../../../docs/glossary.md#bot)* status, waiting *[reminder](../../../docs/glossary.md#reminder)*, `chat` default); a `codex` app-server client; a nudge of a session whose writer lock is free.
