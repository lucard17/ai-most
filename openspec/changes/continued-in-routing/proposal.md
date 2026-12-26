# A session continued in another live one is superseded, not a second live session

## Why

Claude Code can continue a conversation in another process: an interactive session moved to the background, or a `--resume` that creates a new session id.
The old process stays in `claude agents --json` under the role's name while the new one is live too.
For the *[bridge](../../../docs/glossary.md#bridge)* that looks like two live sessions of one role: the dispatcher wakes neither as ambiguous, tells the *[owner](../../../docs/glossary.md#owner)* about two sessions, and a closed resume brings back the old conversation instead of the latest one.
The old process holds a stale conversation, so an event sent there is lost for the role.

## What changes

- The bundled `claude` *[adapter](../../../docs/glossary.md#adapter)* marks a live row `superseded_in` with the session id that continued it when the tail of its transcript (the last 64 KiB) holds a `continued-in` record naming another live session of the same name whose chain ends at a live session of the role.
- The marked row stays in `sessions()` with its mark; a target that is not live, of another name, or a cycle marks nothing and the old row stays current.
- `live()`, `dispatch.live` and `dispatch.status`, and the rows the dispatcher gets through `sessions_of`, count only current live sessions: one current session is woken as usual, a superseded row does not make a role ambiguous, and two current sessions still do.
- `find(name)` follows the `continued-in` chain to the latest session whether or not any session is live, so a closed role resumes the latest conversation; a link whose transcript is gone or whose title is not the role's name, or a cycle, stops at the last session of the role found so far.
- A nudge addresses the one current live session by its peer socket from the session registry (`uds:<socket>`), taken from the newest record of a live process, falling back to the role's name when no single current session has a socket, so a same-named superseded process cannot receive the wake.
- The tail answer is cached by transcript path, size and modification time, so a record appended to a live transcript is seen.
- Documents: `docs/adapters.md` (the interface row `sessions()`, and the `claude` rows for stores read, `find`, `live` and `sessions()`).

## Impact

- Affected specs: `delivery` — one requirement added; the requirement "A role with two live sessions is not woken, and its *owner* is told at once which is which" modified.
- Affected code: `src/aimost/claude_store.py` (`continued_in`, `messaging_socket`); `src/aimost/adapters/claude.py` (`_mark_superseded`, `agents`, `sessions`, `find`, `live`, `_nudge_target`, `nudge`); `src/aimost/wakecourier.py` (`_valid`); `src/aimost/dispatch.py` (`live`); `src/aimost/adapters/__init__.py` (`sessions_of`).
- Affected tests: `tests/test_adapters.py` (ContinuedIn), `tests/test_dispatch.py` (ContinuedIn).
- Deployment: a new *bridge* release; no server change, no migration.

## Out of scope

- Other harnesses carry no `continued-in` record and keep their rows as they are.
- Stopping the superseded process: the *owner* stops it as before; the *bridge* only lists it marked and does not act on it.
