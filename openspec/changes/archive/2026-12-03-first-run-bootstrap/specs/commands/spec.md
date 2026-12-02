## ADDED Requirements

### Requirement: The plugin ships `/inbox`
The plugin SHALL ship the session command `/inbox` (Claude Code slash command, the plugin's `commands/`): it resolves
the role the way the hooks resolve it (`AIMOST_ROLE`, else the session name), runs `aimost inbox unread <role> --ack`,
and processes the events in the session. The dispatcher's wake message ends with the word `/inbox`; that word is
guaranteed by the plugin itself, so a bare install answers its first wake instead of erroring on an unknown command.

#### Scenario: the first wake on a bare install
- **WHEN** a session woken by the dispatcher types `/inbox` on a machine where only the plugin was installed
- **THEN** the command exists, resolves the session's own role and brings the unread events with one ack
Test: `tests/test_plugin.py` — the shipped `commands/inbox.md` names the command and the exact
`aimost inbox unread … --ack` line.
