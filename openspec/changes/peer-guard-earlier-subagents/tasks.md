# Tasks — peer-guard-earlier-subagents

## 1. The guard reads the subagent's start and what it heard since

- [ ] `peer_guard` passes a call with `agent_id` whose transcript `<session>/subagents/agent-<id>.jsonl` starts before the mark's time and has no entry at or after it from outside the subagent's own tool loop.
- [ ] A user entry that is not only tool results, a `queued_command` attachment, or an entry without a time after the mark ends the exemption; no transcript, no start time or a bad id — refused as before.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k PeerGuard -v` — the check must catch: a subagent started after the post that passes, and a subagent started before it that passes after the session sent it a message, a meta message, a queued command or an entry without a time.

## 2. The mark keeps the first peer post's time

- [ ] `write_turn_marks` adds the names of a later peer batch to an existing `<role>.peer` and keeps its mtime.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k PeerTurn -v` — the check must catch a later peer batch that moves the mark's time.

## 3. Documents

- [ ] `docs/authority.md`, section 3: a subagent launched before the mark keeps its rights until the session sends it anything.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_prose_lines -k test_glossary -k test_openspec_shape` and a read of section 3 against the requirement.
