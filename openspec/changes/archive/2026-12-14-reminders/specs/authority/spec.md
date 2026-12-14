## ADDED Requirements

### Requirement: A peer turn may set a reminder for its own role only
In a peer-started turn the peer guard SHALL let through `aimost remind list` and `aimost remind add` without `--role`, and such a *[reminder](../../../../../../docs/glossary.md#reminder)* carries the colleague's weight (the `reminders` spec).
It MUST refuse `aimost remind rm`, `aimost remind add` with `--role` in any spelling, and any `aimost remind` that sets a variable in the command (the role, the weight and the limits are read from the environment): removing an alarm or setting one for another role is an action, not a reply.
It MUST also refuse an `aimost remind` whose words the shell would still change — a `$`, a back-tick, a word starting with `[`, `*`, `?`, `{` or `~` — or that `xargs` feeds; a *reminder* text with such a character is refused too, and the session words it plainly.

#### Scenario: a session promises a colleague to come back
- **WHEN** in a turn a colleague's post started, the session runs `aimost remind add 15:00 "answer the release thread"`
- **THEN** it goes through, and `aimost remind rm <id>` and `AIMOST_ROLE=other aimost remind add 15:00 x` in the same turn are refused
Test: `tests/test_hooks.py` (PeerGuard.test_a_reminder_for_its_own_role_passes)
