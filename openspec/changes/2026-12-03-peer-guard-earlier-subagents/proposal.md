# The peer guard spares subagents the owner's turn started earlier

## Why

A role that keeps work in background subagents (a reviewer runs a review, a fix, a publication while it stays free
for the next button) loses that work to the peer guard. A peer's post sets the `<role>.peer` mark, and the guard
refuses every writing call of the session — the subagents launched on the owner's word a minute earlier included. In a
day of a review bot 9 background subagents got 2–6 refusals each: reviews ran without their tests, a fix was left
uncommitted, a publication did not close its threads. Nothing the peer wrote can reach such a subagent: a subagent
does not read the inbox (`delivery`), so the refusal protects nothing and contradicts "a peer's post MUST NOT make an
owner's turn read-only".

## What changes

- The peer guard lets a subagent's call through when the subagent started before the peer mark: its start is the first
  timestamp of `<session>/subagents/agent-<agent_id>.jsonl` next to the session's transcript. No such transcript or no
  timestamp — the guard holds as before. The session's own calls and subagents started after the mark stay read-only.
- The mark keeps the time of the FIRST peer post of the read-only period: a later peer batch adds its names and does
  not move the time, so a subagent the peer turn itself launched cannot slip in under a newer post.

## Impact

- Affected specs: `authority` (A peer-started turn is read-only).
- Affected code: `src/aimost/hooks.py` (`peer_guard`), `src/aimost/inbox.py` (`write_turn_marks`).
- Tests: `tests/test_hooks.py` (PeerGuard: a subagent started before / after the peer post),
  `tests/test_inbox.py` (PeerTurn: a later peer batch keeps the mark time).
