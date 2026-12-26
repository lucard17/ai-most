# Design: a continued session is marked and skipped, not hidden

## Decisions

### D1. Mark the old row, do not hide it

The old process is a real live process: it has a terminal or a background daemon, it runs hooks, and the *[owner](../../../docs/glossary.md#owner)* can still see and stop it.
Hiding it from `sessions()` would make the *[bridge](../../../docs/glossary.md#bridge)* disagree with `claude agents --json` and leave the *owner* no way to find the stale process in its lists.
The row therefore stays in the *[adapter](../../../docs/glossary.md#adapter)*'s `sessions()` with `superseded_in` set to the id of the live session that continued it.
The consumers that count live sessions drop the marked rows in one place each: `sessions_of` for the *adapter* rows the dispatcher reads, and `dispatch.live` for the raw agent list the *adapter*'s `live()` and other callers pass.
Everything built on those two accessors — the ambiguous-session check, the *[bot](../../../docs/glossary.md#bot)* status, the waiting *[reminder](../../../docs/glossary.md#reminder)*, `setup --check` and the `cli` refusal — counts one session per role without a filter of its own.

### D2. Only a live target of the same name supersedes the old session

The *[liveness](../../../docs/glossary.md#liveness)* of the target is what decides: while the new session is live, the old one holds a stale conversation and is superseded; once the new session is gone, the old row is the session of the role and behaves as before.
The target SHALL carry the role's name too: a continuation into a session of another name says nothing about which live session of the role is current, so the old row stays current.
A chain of marks SHALL end at a live session of the role; a cycle marks nothing, so both rows stay live and the ambiguous-session rule sees both and tells the *[owner](../../../docs/glossary.md#owner)* instead of hiding a process.

### D3. The tail read is bounded and cached by path, size and modification time

Transcripts grow to hundreds of megabytes, so only the last 64 KiB (`CONTINUED_TAIL`) is read, and the last `continued-in` record there decides; a record further back is not seen.
A live transcript grows and its record appears later, so the cache is keyed by the transcript path, its size and its modification time (`st_mtime_ns`), not by session id alone: an appended record is read on the next pass, an untouched transcript costs one `stat`.
When the title index reads only appended bytes after a dispatcher restart or `forget()`, it knows nothing of an earlier record and caches nothing, so `continued_in()` reads the tail on demand instead of keeping an empty answer.
The reader lives in `claude_store` with the other reads of Claude Code's directories; the *adapter* calls it.

### D4. `find` follows the chain to the latest session whatever is live

A resume needs an id whose transcript exists, whether or not the session is live now.
`find(name)` takes the session found by the existing lookup (map of roles, then the newest transcript with that title) and walks its `continued-in` links as long as each target has a transcript, answering the last one: a role whose conversation was continued in a background process and later closed resumes the latest conversation.
A link is followed only when its target transcript exists and its latest title is the role's name; a cycle, a missing transcript or another title stops the walk at the last session of the role found so far.

### D5. Who gets the wake

A nudge used to carry the role's name only: with two live sessions of that name, a bare name can reach the stale process or make Claude Code ask for a `name [ref]` token the courier cannot know.
The *adapter* therefore addresses the one current live session by its explicit peer socket, `uds:<socket>`, read from the session registry (`sessions/*.json`, `messagingSocketPath` by `sessionId`) — a local address Claude Code's `SendMessage` accepts without a listing.
The socket comes from the newest `updatedAt` record of that session whose process is alive and, on Linux, whose `procStart` matches `/proc/<pid>/stat`: a record left by a killed process is skipped, so a resumed session is not addressed at a dead socket.
When there is no single current session with a known socket, the nudge falls back to the role's name as before; the courier accepts both a session name and a `uds:` address of a safe path alphabet (no quotes, semicolons or whitespace, since the model messenger quotes it inside its prompt).
A dead socket fails the send as a `target` refusal; the dispatcher counts it and tells the *owner* by the streak as any other failed nudge.

### D6. What stays out

Other *adapters* carry no `continued-in` record, so their rows are never marked and the generic filtering costs them nothing.
The dispatcher does not stop, message or otherwise act on a superseded process; it only reads the mark and skips the row.
