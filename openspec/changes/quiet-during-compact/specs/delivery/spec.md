## ADDED Requirements

### Requirement: A quiet session is not handed messages while it compacts itself
While the engine's *[quiet window](../../../../../docs/glossary.md#quiet-window)* of a role is open, the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL hand the role no messages.
The inbox hook SHALL pass on every event without delivering, acking or a Stop decision, so the events stay unread for the next turn after the window.
A *[dispatcher pass](../../../../../docs/glossary.md#dispatcher-pass)* SHALL not nudge, resume or wake the role, and SHALL record `wake-skipped` with the reason `quiet` once per unread batch.

The *quiet window* is a fresh marker `<aia state>/quiet/<session id>.json` in the engine's state directory, whose `title` is the role's name.
The state directory is `$AIA_STATE_DIR`, else `$XDG_RUNTIME_DIR/ai-most-agents` when the runtime directory exists, else `$XDG_STATE_HOME/ai-most-agents`, else `~/.local/state/ai-most-agents`.
The engine opens the marker and closes it itself; a marker older than `AIMOST_QUIET_TTL_S` (3600 s by default) SHALL be ignored.
A marker of another role, a marker that cannot be read or a state directory that does not exist MUST silence nothing.

#### Scenario: a post arrives while the session compacts itself
- **WHEN** the role has a fresh quiet marker, a post puts an event into its inbox and the session is idle
- **THEN** the dispatcher wakes nobody and records `wake-skipped` with the reason `quiet`, the inbox hook passes on every event without acking, and after the marker is gone the next pass or turn delivers the event as before
Test: `tests/test_dispatch.py` (Quiet), `tests/test_hooks.py` (QuietWindow), `tests/test_quiet.py`

#### Scenario: a closed quiet role
- **WHEN** the role has a fresh quiet marker and its session is closed
- **THEN** the dispatcher resumes nothing and sends no *[owner notice](../../../../../docs/glossary.md#owner-notice)* until the window is over
Test: `tests/test_dispatch.py` (Quiet.test_a_closed_quiet_role_is_not_resumed_and_the_owner_is_not_told)

#### Scenario: a marker of another role or an old one
- **WHEN** a fresh quiet marker names another role, or the role's marker is older than the term
- **THEN** the role is nudged and its hook delivers as before
Test: `tests/test_dispatch.py` (Quiet), `tests/test_hooks.py` (QuietWindow), `tests/test_quiet.py`
