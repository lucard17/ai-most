## MODIFIED Requirements

### Requirement: Relay bot for sessions without a bot
An admitted session without its own or a shared *bot* SHALL be able to post through the connection's relay *bot* (`RELAY`): only into the *[owner](../../../../../docs/glossary.md#owner)*'s direct message, every post signed "from session <role>" in the first line.
One exception: the *[mirror card](../../../../../docs/glossary.md#mirror-card)* of a terminal question (`questions`) MAY go into the role's chat thread in a channel where the relay is already a member, signed the same way; the relay MUST NOT join a channel for it, and the role need not be admitted to the relay's connection for its mirror.
Otherwise the relay MUST NOT post into a channel or another person's DM (exit code 3), MUST NOT be used by a session that has a *bot* or is not admitted, and a session MUST NOT edit, cancel or reply into another session's relay thread (exit code 3).
The *owner*'s reply, button answer or reaction in a relay thread SHALL reach only the session that started the thread (`props.agent` of the root), with sender role `owner`; a mention of the relay outside its threads reaches nobody.

#### Scenario: a session without a bot asks the owner
- **WHEN** session `probe` has no *bot* and calls `aimost post --ask …`
- **THEN** a question with buttons in the *owner*'s DM from the relay, first line "from session probe"; the *owner*'s press reaches `probe`'s inbox, not another session's
Test: `tests/test_post.py` (Relay), `tests/test_connections.py` (Bots); the bridge side (who gets the answer) — Oracle: `chat-relay.test.sh`

#### Scenario: a mirror into a thread the relay is in
- **WHEN** role `probe` without a *[bot](../../../../../docs/glossary.md#bot)* works in thread `t2` of a channel the relay is a member of, and asks in the terminal
- **THEN** the relay posts the mirror into `t2`, signed `from session probe`; a plain `aimost post` of `probe` into that channel is still refused with exit code 3
Test: `tests/test_mirror.py` (Place) — NEW
