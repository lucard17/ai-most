## ADDED Requirements

### Requirement: The owner's word comes only from what the chat server attests
The bridge SHALL accept a confirmation, an answer, a command or any other word as the [owner](../../../../../docs/glossary.md#owner)'s only when the chat server attests who gave it: a post authored by the owner's human account, a reaction by the owner's account, or a post authored by the edge account that relays a button press.
The owner SHALL be identified by the account id the connection remembers, never by a login string; a [bot](../../../../../docs/glossary.md#bot) SHALL be any account the server flags as a bot or that the connection lists among its bots.
The bridge MUST NOT take as proof the properties of a post a bot authored, a signature made with a secret the session can read, a file in the state directory, or the session's own inbox.
A bot's post, edit or file is never evidence of the owner.

#### Scenario: a bot patches its own confirmation
- **WHEN** a session edits its confirmation post so that the recorded press names the owner's user id
- **THEN** the confirmation does not count and nothing is spent
Test: NEW (`tests/test_confirm.py`, red first)

A confirmation of a dangerous action SHALL count only through the edge's record of a button press; a typed `yes` or a reaction MUST NOT confirm it, and a `yes` said for another question counts for nothing.
A typed answer or a reaction counts as the owner's word only for a question that allows free text or a reaction.

#### Scenario: the owner answers
- **WHEN** the owner presses a button, types an answer to a question that allows text, or reacts where the post asks for a reaction
- **THEN** the answer counts as the owner's, through the edge's record, the owner's post or the owner's reaction

#### Scenario: a typed yes does not confirm
- **WHEN** the owner types `yes` in the thread of a confirmation
- **THEN** the confirmation does not count; only the button does
Test: NEW (`tests/test_confirm.py`, red first) Test: NEW (`tests/test_waiting.py`, `tests/test_confirm.py`)

### Requirement: A confirmation mark names its attested record
A confirmation mark SHALL carry the id of the attested record that granted it, and spending the mark SHALL check that record against the chat server: its author is the edge account or the owner's account, the pressing user is allowed, the confirmation id matches, it is at most 15 minutes old, and it is not already spent in a store the session cannot reset.
The actions it covers (`merges`, `commands`) SHALL be taken from the record, which the edge built from the post it read on the server at press time, and a press on a post whose author is not the bot of that role MUST be refused.
A mark without a record, with a record that does not check, or while the server cannot be reached MUST be refused.

#### Scenario: a spent confirmation set back to unused
- **WHEN** a confirmation was spent and the session rewrites its marks file with `used: false`
- **THEN** the spend is refused: the record is already consumed
Test: NEW (`tests/test_confirm.py`, red first)

#### Scenario: a hand-written mark
- **WHEN** a session writes `<state>/marks/<role>/<id>.json` by hand and runs a command under that id
- **THEN** the spend is refused and the mark is not used up
Test: NEW (`tests/test_confirm.py`, red first)

### Requirement: The threat model — a role session is trusted but steerable
The project SHALL treat a role session as trusted and steerable by text it was fed.
The hooks, the confirmations and the sender weights guard against a session's mistakes and against injected text, such as a peer's post or a page the session read; they do not guard against a session that sets out to defeat its own machine.
A session runs as the same operating-system user as the bridge, so it can read the bridge's configuration, write the state directory, skip a hook by changing its own settings, and write its own inbox.
What the previous requirements close is acting as the owner through the chat without the owner's account or the edge's token.
An owner who needs more SHALL run the bridge and its state as a separate operating-system user that the session cannot read or write; the project does not provide that.
The rule holds only if the edge account's token is not readable by the session's operating-system user; where the bridge and the edge run on one machine under one user, it defends against injected text and a session not trying to defeat it, not against a session that reads the edge's token.
The threat model SHALL be summarised in `SECURITY.md`, and no other document may contradict it.

#### Scenario: a reader asks what is promised
- **WHEN** a reader looks for the attacker the hooks are built against
- **THEN** the spec names injected text and mistakes, and says plainly that a session set on defeating its own machine is not covered while it shares the bridge's user
Test: NEW (`tests/test_glossary.py` keeps the links to this requirement honest; the wording is read, not run)
