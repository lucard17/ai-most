## ADDED Requirements

### Requirement: The gateway names only a role of a recorded session
A gateway call SHALL name the role of the calling Claude Code session as the *[bridge](../../../../../docs/glossary.md#bridge)* recorded it: the process carries `CLAUDE_CODE_SESSION_ID`, the latest title of that session's transcript is the role, and the role's entry in the session map holds that session id.
`AIMOST_ROLE` and a command argument MUST NOT name the role of a gateway call.
A call that fails any of these checks SHALL be refused before the network with exit code 3, and the refusal SHALL be written to the gateway audit log.
A harness whose *[adapter](../../../../../docs/glossary.md#adapter)* gives no session id the *bridge* records (Codex, `cmd` wakes) cannot use the gateway until its *adapter* provides one.

#### Scenario: a bare AIMOST_ROLE is not a session
- **WHEN** a process sets `AIMOST_ROLE=ops` without `CLAUDE_CODE_SESSION_ID`
- **THEN** the gateway call exits 3 with a reason and no request is made
Test: NEW `tests/test_gateway.py` (Identity.test_env_alone_names_no_role)

#### Scenario: another session's id or a stale map entry
- **WHEN** the session id is one whose transcript title is another role, or the session map's entry for the role holds another session id
- **THEN** each exits 3 with a reason and no request is made
Test: NEW `tests/test_gateway.py` (Identity.test_another_session_or_a_stale_entry)

#### Scenario: a recorded session passes
- **WHEN** `CLAUDE_CODE_SESSION_ID` is a session whose latest title and session map entry are the role
- **THEN** the gateway call proceeds under that role
Test: NEW `tests/test_gateway.py` (Identity.test_a_recorded_session_passes)
