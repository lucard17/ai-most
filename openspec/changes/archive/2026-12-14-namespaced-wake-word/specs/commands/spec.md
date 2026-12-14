## MODIFIED Requirements

### Requirement: The plugin ships `/inbox`
The plugin SHALL ship the session command `/inbox` (Claude Code slash command, the plugin's `commands/`): it resolves the role the way the hooks resolve it (`AIMOST_ROLE`, else the session name), runs `aimost inbox unread <role> --ack`, and processes the events in the session.
The dispatcher's wake message to a live session ends with the word `/inbox`, and a closed session is resumed with the command's full name `/ai-most:inbox`; both are guaranteed by the plugin itself, so a bare install answers its first wake instead of erroring on an unknown command.
A turn started by either form SHALL count as a wake-up of the inbox, not as the *[owner](../../../../../../docs/glossary.md#owner)*'s words.

#### Scenario: the first wake on a bare install
- **WHEN** a session woken by the dispatcher types `/inbox` on a machine where only the plugin was installed
- **THEN** the command exists, resolves the session's own role and brings the unread events with one ack
Test: `tests/test_plugin.py` — the shipped `commands/inbox.md` names the command and the exact `aimost inbox unread … --ack` line.

#### Scenario: a background resume on a machine with the plugin alone
- **WHEN** the dispatcher resumes a closed Claude Code session in the background on a machine where `/inbox` exists only as the plugin's command
- **THEN** the session runs the plugin's command and reads its inbox, instead of answering "Unknown command: /inbox"
Test: NEW — `tests/test_adapters.py` (ClaudeAdapter wake line); live: Claude Code 2.1.308 on Windows, 13.12
