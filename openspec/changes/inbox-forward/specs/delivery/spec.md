## ADDED Requirements

### Requirement: A remote role's events are forwarded, not kept
When `<config>/remote/<role>.json` exists, every write into that role's inbox SHALL be sent through its `cmd` and MUST NOT be written to this machine's inbox.
`cmd` MUST be taken only from that file, run without a shell, and receive the event only as JSON on standard input; nothing of an event MAY enter the command line.
The send MUST end within `timeout_s`, MUST refuse an event over `max_bytes` without running `cmd`, and MUST try at most `attempts` times with the same event `id`.

**Failure.** A send the far side did not take MUST NOT be silent: the writer gets an `InboxError` (the command, exit code 4), and one line without the text goes to `forward.log`.
A config that cannot be read or is not valid MUST refuse the same way, and never fall back to a local inbox.
The chat link notes a refused forward in its log and goes on.

**The far side.** `aimost inbox put-json <role>` SHALL read one event from standard input, check its fields and types, and write it into the local inbox; it MUST NOT forward, and an `id` it has already taken MUST be accepted and not stored again.

#### Scenario: a peer session writes to a remote role
- **WHEN** a session runs `aimost inbox put builder "hello"` and `builder` is remote
- **THEN** the far inbox of `builder` gets one event with the text, the sender and an `id`, and this machine has no inbox files of `builder`

#### Scenario: the far side is unreachable
- **WHEN** `cmd` fails or runs past `timeout_s`
- **THEN** `aimost inbox put` exits with code 4 and says the role is remote and nothing was delivered or kept, and `forward.log` has a line with no text

#### Scenario: the answer is lost after the event was taken
- **WHEN** the first attempt stored the event on the far side and then failed, and the second attempt sends it again
- **THEN** the far inbox holds the event once

#### Scenario: a role that is not remote
- **WHEN** a session writes to a role without a file in `remote/`
- **THEN** the event is written to the local inbox as before, with no `id`
Test: NEW — `tests/test_forward.py` (Forwarding, OtherRolesAsBefore, EveryWritePoint)
