## ADDED Requirements

### Requirement: A retire names the owner's own copies
A retire executed where the owner's local state is not (on the chat server host, in the edge container) cleans nothing
there. When `aimost bot rm <role>` retires the bot and finds nothing to clean locally (no token file, the role not in
`SESSIONS`), its result SHALL name the trap: the owner's machine keeps its own token file and `SESSIONS` line, and says
how to remove them there (`aimost bot rm <role> --forget`). When the local state was cleaned, the result stays as is.

#### Scenario: retired from the edge host
- **WHEN** an operator with an admin token runs `aimost bot rm deploy` on a machine that has no local state for the role
- **THEN** the bot is retired on the chat and the result adds that the owner's own copies may remain and `--forget` on
  the owner's machine removes them
NEW. Test: `tests/test_botadmin.py` (Rm)
