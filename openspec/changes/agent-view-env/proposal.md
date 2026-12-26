# A claude the bridge starts never inherits the agent-view switch: `agent-view-env`

## Why

An *[owner](../../../docs/glossary.md#owner)* may start a role's terminal tab with `CLAUDE_CODE_DISABLE_AGENT_VIEW=1`, so that the session there cannot move itself into the background (`/background`).
Everything the *[bridge](../../../docs/glossary.md#bridge)* runs from that tab — hooks, the session's `aimost` commands — inherits the variable, and a `claude` the *bridge* starts then refuses `claude agents` and `claude --bg`: the agents list reads as unanswered, and a resume fails.

## What changes

- The bundled `claude` *[adapter](../../../docs/glossary.md#adapter)* adds `CLAUDE_CODE_DISABLE_AGENT_VIEW` to the variables it never receives (`DROP_ENV`).
- Every `claude` the *bridge* starts goes without it: a launch of a role, the courier, the model messenger, the agents list and the version query.

## Impact

- Affected specs: `delivery` (one requirement added).
- Affected code: `src/aimost/adapters/claude.py` (`DROP_ENV`, `clean_env`, the version query), `src/aimost/claude_store.py` (the agents list).
- Affected tests: new `tests/test_agent_view_env.py`; `tests/test_dispatch.py` (LaunchEnv).
- Documents: a line in `docs/adapters.md`.
- Deployment: a new *bridge* release; no server change.
