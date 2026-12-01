## ADDED Requirements

### Requirement: The plugin ships `/new-bot`
The plugin SHALL ship the session command `/new-bot <role> — <what the agent does>` (Claude Code slash command, the
plugin's `commands/`): it makes the session run `aimost bot add <role> --desc "<what it does>" --wait` — one command from
request to a live bot — and report the outcome in the session's chat thread when it has one. A role that already has a
token file, and a call without a description, SHALL end with the command's refusal, not a new request.

#### Scenario: a session asks for its worker's bot
- **WHEN** a person tells the session `/new-bot janitor — sweeps the worktree` and the admins press ✅
- **THEN** the command exits with the live bot's login and the session reports it; no terminal work for anyone
Test: `tests/test_plugin.py` — the shipped `commands/new-bot.md` names the command and the exact `aimost bot add … --wait` line.
