# Tasks — peer guard spares earlier subagents

## 1. The guard reads the subagent's start
- [ ] `peer_guard` passes a call with `agent_id` whose transcript `<session>/subagents/agent-<id>.jsonl` starts before
      the mark's time; no transcript, no timestamp or a bad id — refused as before.
- Verify: `python3 -m unittest tests.test_hooks.PeerGuard -v` (subagent started before / after the peer post).

## 2. The mark keeps the first peer post's time
- [ ] `write_turn_marks` adds the names of a later peer batch to an existing `<role>.peer` and keeps its mtime.
- Verify: `python3 -m unittest tests.test_inbox.PeerTurn -v` (a later peer batch keeps the mark time).
