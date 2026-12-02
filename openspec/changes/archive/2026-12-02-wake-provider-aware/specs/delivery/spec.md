## MODIFIED Requirements

### Requirement: A resumed session is the same session, with the owner's permissions
Every launch the dispatcher makes for a role — the `claude -p` messenger of an idle wake and the `--bg --resume` of a
closed one — SHALL carry the owner's permission and provider flags for sessions (`AIMOST_WAKE_ARGS`, empty by default)
and, when `AIMOST_WAKE_SETTINGS` names a command that resolves a settings file for that role, that `--settings` file;
the wake then runs on the provider the role's own sessions live on, not on whatever subscription the dispatcher's
environment happens to pick. A resumed session SHALL run in its own directory, under its own name. The dispatcher MUST
NOT start a second copy of a live session; when there is nothing to resume, it SHALL tell the owner in a direct message
"nobody to wake" with the command to start the role (`AIMOST_WAKE_HINT`, configurable), instead of waking into the void.

#### Scenario: the role lives on another provider and is idle
- **WHEN** `AIMOST_WAKE_ARGS` carries a provider's `--settings` (or `AIMOST_WAKE_SETTINGS` resolves one for the role)
  and the dispatcher wakes an idle session by message
- **THEN** the `claude -p` launch carries those flags, and the wake is not billed to the dispatcher's own subscription
Test: `tests/test_dispatch.py` (Wake.test_idle_wake_is_provider_aware_too)
