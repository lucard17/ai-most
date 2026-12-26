# Design: a continued session is marked and skipped, not hidden

## Decisions

### D1. Mark the old row, do not hide it

The old process is a real live process: it has a terminal or a background daemon, it runs hooks, and the *[owner](../../../docs/glossary.md#owner)* can still see and stop it.
Hiding it from `sessions()` would make the *[bridge](../../../docs/glossary.md#bridge)* disagree with `claude agents --json` and leave the *owner* no way to find the stale process in its lists.
The row therefore stays in the *[adapter](../../../docs/glossary.md#adapter)*'s `sessions()` with `superseded_in` set to the id of the live session that continued it.
The consumers that count live sessions drop the marked rows in one place each: `sessions_of` for the *adapter* rows the dispatcher reads, and `dispatch.live` for the raw agent list the *adapter*'s `live()` and other callers pass.
Everything built on those two accessors — the ambiguous-session check, the *[bot](../../../docs/glossary.md#bot)* status, the waiting *[reminder](../../../docs/glossary.md#reminder)*, `setup --check` and the `cli` refusal — counts one session per role without a filter of its own.

### D2. Only a live target supersedes the old session

The *[liveness](../../../docs/glossary.md#liveness)* of the target is what decides: while the new session is live, the old one holds a stale conversation and is superseded; once the new session is gone, the old row is the session of the role and behaves as before.
This is one rule with the other side: a `continued-in` record naming a closed session leaves the old row unmarked.

### D3. The tail read is bounded and cached by path, size and modification time

Transcripts grow to hundreds of megabytes, so only the last 64 KiB (`CONTINUED_TAIL`) is read, and the last `continued-in` record there decides; a record further back is not seen.
A live transcript grows and its record appears later, so the cache is keyed by the transcript path, its size and its modification time (`st_mtime_ns`), not by session id alone: an appended record is read on the next pass, an untouched transcript costs one `stat`.
The reader lives in `claude_store` with the other reads of Claude Code's directories; the *adapter* calls it.

### D4. `find` follows the chain to the latest session whatever is live

A resume needs an id whose transcript exists, whether or not the session is live now.
`find(name)` takes the session found by the existing lookup (map of roles, then the newest transcript with that title) and walks its `continued-in` links as long as each target has a transcript, answering the last one: a role whose conversation was continued in a background process and later closed resumes the latest conversation.
A cycle, or a link whose target transcript is gone, stops the walk and answers the session found first — the behaviour before this change.

### D5. What stays out

Other *adapters* carry no `continued-in` record, so their rows are never marked and the generic filtering costs them nothing.
The dispatcher does not stop, message or otherwise act on a superseded process; it only reads the mark and skips the row.
