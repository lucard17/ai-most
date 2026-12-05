## MODIFIED Requirements

### Requirement: A peer-started turn is read-only
While the "peer turn" mark is set, the hook SHALL let through in Bash only commands from the read-only list, and file
writes, Edit and Write only into the scratch directories (`/tmp` or `AIMOST_PEER_TMP`, and `PEER_WRITABLE` — `AIMOST_PEER_WRITABLE` and
`<config>/peer-writable`, relative paths resolved against a
`cd` in the chain or the session directory). Writing and network commands on a peer's post MUST NOT run without a one-time
owner confirmation (`AIMOST_CONFIRM=<id>`). A subagent that started before the mark SHALL keep its rights: it was
launched by an earlier turn and does not read the inbox; its start is the first timestamp of its transcript
`<session>/subagents/agent-<id>.jsonl`, and without one the guard holds. The mark SHALL keep the time of the first peer
post until it is cleared.

#### Scenario: a peer asks to push
- **WHEN** the turn was started by a peer's post, and the session calls `git push`
- **THEN** refused with a hint to `aimost confirm`
Test: `tests/test_hooks.py` (PeerGuard); oracle `chat-peer-guard.test.sh`

#### Scenario: a loop or a branch of reading commands
- **WHEN** in a peer turn the session runs `for b in 1 2; do git log -1 $b; done` (or `while`/`until`/`if`/`{ … }`/`!`)
- **THEN** it goes through: shell grammar words are not commands, the commands inside are checked as usual; a writing
  command inside the loop is refused
Test: `tests/test_hooks.py` (PeerGuard: shell loops and branches)

#### Scenario: a background subagent from the owner's turn
- **WHEN** the owner's turn launched a subagent, then a peer's post set the mark, and the subagent commits or edits
- **THEN** it goes through; a subagent started after the mark, one without a transcript, and the session itself are
  refused as before
Test: NEW `tests/test_hooks.py` (PeerGuard: subagent started before / after the peer post)

#### Scenario: a second peer batch in the same read-only period
- **WHEN** the mark is set and another peer's post is handed out
- **THEN** the mark names both peers and keeps the time of the first post
Test: NEW `tests/test_inbox.py` (PeerTurn: a later peer batch keeps the mark time)
