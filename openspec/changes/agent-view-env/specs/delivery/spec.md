## ADDED Requirements

### Requirement: A claude the bridge starts never inherits the agent-view switch
Every `claude` process the *[bridge](../../../../../docs/glossary.md#bridge)* starts SHALL run without `CLAUDE_CODE_DISABLE_AGENT_VIEW`, whatever environment the caller has.
That covers a launch of a role, the courier, the model messenger, the agents list (`claude agents --json`) and the version query (`claude --version`).
The bundled `claude` *[adapter](../../../../../docs/glossary.md#adapter)* SHALL name the variable in its `DROP_ENV`, so that the launch rule drops it in both `all` and `listed`.

#### Scenario: a hook runs in a tab without the background
- **WHEN** a role's tab runs with `CLAUDE_CODE_DISABLE_AGENT_VIEW=1`, and the *bridge* lists the agents, queries the version and resumes a closed role from there
- **THEN** none of those `claude` processes has the variable, and the rest of the environment is kept
Test: `tests/test_agent_view_env.py` (AgentViewEnv), `tests/test_dispatch.py` (LaunchEnv.test_a_closed_launch_drops_the_agent_view_switch) — NEW
