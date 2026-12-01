## MODIFIED Requirements

### Requirement: The wake log records reading, not launching
The wake log SHALL record whether the inbox cursor moved ("read / NOT read within N s"). The exit code of a wake MUST NOT
count as success; the dispatcher MUST NOT retry a failed wake by itself. When a **message** wake did not land, the log
line SHALL name the receiver's inbound-message review (`crossSessionInbound`) as the first suspect and say what clears
it (the receiver accepts inbound messages, or runs in the sender's permission mode class): a held inbound message is
neither delivered nor refused, and without the hint the operator debugs the transport instead of one setting.

#### Scenario: the wake did not land
- **WHEN** a session was woken, and its inbox cursor did not move within the check window
- **THEN** the log says "NOT read within N s", no retry
Test: `tests/test_dispatch.py` (Wake)

#### Scenario: the receiver holds the wake for review
- **WHEN** a message wake went to a session whose Claude Code settings hold inbound inter-session messages for a person
- **THEN** the "did not land" line names `crossSessionInbound` and how to clear it; resume and command wakes keep the
  bare line (there is no inbound message to hold there); no retry
NEW. Test: `tests/test_dispatch.py` (Wake)
