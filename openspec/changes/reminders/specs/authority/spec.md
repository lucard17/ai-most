## ADDED Requirements

### Requirement: A peer turn may set a reminder for its own role only
In a peer-started turn the peer guard SHALL let through `aimost remind list` and `aimost remind add` without `--role` or with the session's own role.
It MUST refuse `aimost remind rm` and `aimost remind add --role <another role>`: removing an alarm or setting one for another role is an action, not a reply.

#### Scenario: a session promises a colleague to come back
- **WHEN** in a turn a colleague's post started, the session runs `aimost remind add 15:00 "answer the release thread"`
- **THEN** it goes through, and `aimost remind rm <id>` in the same turn is refused
Test: NEW — `tests/test_hooks.py` (PeerGuard.test_a_reminder_for_its_own_role_passes)
