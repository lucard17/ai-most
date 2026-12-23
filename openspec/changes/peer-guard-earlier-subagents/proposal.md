# The peer guard spares subagents the owner's turn started earlier

## Why

A role that keeps work in background subagents (a reviewer runs a review, a fix, a publication while it stays free for the next button) loses that work to the peer guard.
A peer's post sets the *[peer mark](../../../docs/glossary.md#peer-mark)*, and the guard refuses every writing call of the session — the subagents launched on the *[owner](../../../docs/glossary.md#owner)*'s word a minute earlier included.
In a day of a review *[bot](../../../docs/glossary.md#bot)* 9 background subagents got 2–6 refusals each: reviews ran without their tests, a fix was left uncommitted, a publication did not close its threads.

A subagent does not read the inbox (`delivery`), so the peer's post reaches it only through the session: a message the session sends it (`SendMessage` appends to the subagent's own transcript), a continuation, a queued command.
As long as nothing of that kind reached the subagent after the *peer mark*, nothing the peer wrote can steer it, and the refusal protects nothing while it contradicts "a peer's post MUST NOT make an *owner*'s turn read-only".
Once the session has sent it anything after the *peer mark*, the subagent may carry the peer's words and is refused like the session itself.

## What changes

- The peer guard lets a subagent's call through when both hold:
  - its transcript `<session>/subagents/agent-<agent_id>.jsonl` next to the session's starts before the *peer mark*;
  - the transcript has no entry at or after the time of the *peer mark* that did not come from the subagent's own tool loop.
- The subagent's own tool loop is its replies, the results of its own tool calls and the harness's bookkeeping.
  A user entry that is not only tool results, a queued command, or an entry without a time ends the exemption.
- No transcript or no start time — the guard holds as before.
  The session's own calls and subagents started after the *peer mark* stay read-only.
- The *peer mark* keeps the time of the FIRST peer post of the read-only period: a later peer batch adds its names and does not move the time, so a subagent the peer turn itself launched cannot slip in under a newer post.

## Impact

- Affected specs: `authority` (A peer-started turn is read-only).
- Affected code: `src/aimost/hooks.py` (`peer_guard`), `src/aimost/inbox.py` (`write_turn_marks`).
- Affected docs: `docs/authority.md` (section 3, a peer-started turn).
- Tests: `tests/test_hooks.py` (PeerGuard: a subagent started before or after the peer post, a subagent that hears from the session after it), `tests/test_inbox.py` (PeerTurn: a later peer batch keeps the mark time).
