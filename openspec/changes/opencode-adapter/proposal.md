# OpenCode V2 as a bundled adapter: `opencode-adapter`

## Why

OpenCode V2 (2.6.6) is a coding-agent harness whose shared background service owns sessions and speaks a loopback HTTP API; it is the next harness l17's sessions run on.
The *[bridge](../../../docs/glossary.md#bridge)* bundles the `claude`, `codex` and `mcode` *[adapters](../../../docs/glossary.md#adapter)*; without an `opencode` one a role on it has no wake, no *[liveness](../../../docs/glossary.md#liveness)* and no nudge.
A live probe of V2 in an isolated profile settled the facts the *adapter* rests on; they are recorded in `docs/opencode.md` under "What the probe recorded".

## What changes

- `src/aimost/adapters/opencode.py` becomes a bundled *adapter* (in `adapters.BUNDLED`).
  Its role map is `<state>/adapters/opencode-sessions.json` in the *bridge*'s state directory, a plain JSON object `{role: "ses_..."}`: the *adapter* reads it, and `note_session(role, id)` writes it first-wins.
  The service is found through `opencode/service.json` in OpenCode's state directory (`url`, `password`), used only for a loopback `http`/`https` URL and never printed; the binary is `opencode2` (`$AIMOST_OPENCODE_BIN`).
- `wake` resumes the mapped session with `opencode2 run --session <id> <entry args without --cwd> [-m <model>] <wake prompt>` from the entry's pinned `--cwd`, started detached (`WAKE_DETACHED`) and judged by the *[inbox cursor](../../../docs/glossary.md#inbox-cursor)*.
- `live` asks the service: `none` for no map entry or a 404 session, `waiting` for a pending permission or form of the session, `busy` while it is in `/api/session/active`, `idle` otherwise, `None` when the service is absent or does not answer.
- `nudge` posts the wake prompt to `POST /api/session/{id}/prompt` (`delivery: queue`) and maps 2xx to `ok`, 404 to `target`, anything else to `fault`; `fallback=True` answers `fault`.
- The guards' facts are named: `WRITE_TOOLS` (`shell`, `write`, `edit`), `READ_TOOLS` (`read`, `glob`, `grep`, `webfetch`, `websearch`, `question`; `skill`, `execute` and `subagent` are refused in a peer turn), `role_of` (env or the map by session id), `turn_origin` (the *[turn label](../../../docs/glossary.md#turn-label)*), `refuse` (stderr, exit code 2).
- No `sessions()` and no `held()`: the service has no list of live sessions and no writer lock.
- Out of scope: `aimost setup --opencode`, the OpenCode plugin that carries the *bridge*'s hooks and guards, skills and the agent-engine side (ai-most-agents).

## Impact

- Affected specs: `delivery` (one requirement added).
- Affected code: `src/aimost/adapters/opencode.py` (new), `src/aimost/adapters/__init__.py` (`BUNDLED`).
- Affected tests: `tests/test_adapters.py` (`OpenCode`, `OpenCodeApi`).
- Documents: `docs/opencode.md` (new), `docs/adapters.md` (the `opencode` column of "The bundled *adapters*, exactly"), `docs/harnesses.md` (bundled note and the V2 target).
- Deployment: none; `aimost setup --check` checks the `opencode` *adapter*'s guard facts like every bundled *adapter*'s and names any missing one.
