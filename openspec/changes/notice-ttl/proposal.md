# Service direct messages of the bridge to the owner get a term: `notice-ttl`

## Why

The *[bridge](../../../docs/glossary.md#bridge)* itself sends the *[owner](../../../docs/glossary.md#owner)* direct messages about a standing condition: a session waiting for a person, nobody to wake a role, the *[wake registry](../../../docs/glossary.md#wake-registry)* unreadable or carrying unknown fields, a *[streak](../../../docs/glossary.md#streak)* of wake failures, two live sessions under one name, a role that could not start, an unread *[reminder](../../../docs/glossary.md#reminder)*.
Each repeat sent a new direct message, so a session waiting for 30 minutes over again left a chat of `✋` notices, and once said a notice never went away.
The *[edge](../../../docs/glossary.md#edge)*'s *[expiry pass](../../../docs/glossary.md#expiry-pass)* never reads direct messages, so nothing removed them.

## What changes

- An *[owner notice](../../../docs/glossary.md#owner-notice)* is one direct message post per cause, keyed by that cause: a waiting session, a role nobody can wake, an unreadable registry, an unknown registry field of one role, a wake-failure streak of one kind, two live sessions of a role, a role that could not start, an unread *reminder*.
- Repeating the same cause edits that post (`PUT /posts/{id}/patch`) instead of sending a new one; the same text is not patched again.
- The *bridge* keeps the notice state in `<state>/notices.json` (mode 0600): the post and its channel, the connection, role, posting *bot*'s user id and signature line, when the notice was first posted, last edited and last delete attempt.
- The notice is deleted (`DELETE /posts/{id}`) by its own *bot* when the cause passes: a wait ends, the registry loads again or the field is gone, the role lives, wakes, reads its inbox or has one session again, a wake streak resets by a success; the states the *bridge* cannot observe sooner stay until their term ends.
- A notice has a term `AIMOST_NOTICE_TTL_H` hours (24 by default; a value that is not a positive number reads as 24).
  The *[dispatcher pass](../../../docs/glossary.md#dispatcher-pass)* sweeps expired notices and retries a failed delete after 10 minutes, at most one attempt in that pause.
  A failed delete never breaks the pass; the state stays for the retry.
- A notice is posted by the role's own *[bot](../../../docs/glossary.md#bot)*, or by the connection's relay *bot* with the same signed first line as the relay's other posts (`from session <role> · via relay <bot>`); the stored *bot* user id lets a renamed *bot* still edit and delete its post.
- Waiting notices are edited at the existing repeat interval (`AIMOST_WAIT_NOTIFY_REPEAT_S`, 1800 s); the registry, streak and ambiguous-session notices are edited on their existing causes and rules, not per pass.
- Untouched: discussions in a question's thread, confirmation and question *[cards](../../../docs/glossary.md#card)*, people's posts, question *reminders* and digests of the waiting list, and channel posts (the *edge*'s *expiry pass* remains the only *owner* of channel terms).

## Impact

- Affected specs: `status` (one requirement added, the waiting requirement modified); `delivery` (the skip-resume "nobody to wake" requirement, the streak-alert, the cannot-start and the two-sessions requirements modified).
- `admin` has no delta: its *expiry pass* still never reads direct messages; the *bridge* deletes its own *owner notices*, as the new `status` requirement states.
- Affected code: new `src/aimost/notices.py`; `src/aimost/activity.py` (`waiting_notify`); `src/aimost/dispatch.py` (`_dm_owner`, `_alert_owner`, `orphan`, `_gone`, `_ambiguous`, registry alerts, the pass sweep and closing notices whose role is quiet).
- Affected tests: new `tests/test_notices.py`, `tests/noticeworld.py`; `tests/test_activity.py` (WaitingNotice, the waiting integration tests); `tests/test_dispatch.py` (FakeNotices, NoWakeNotice, RegistryNotice and the owner-message expectations).
- Documents: new `docs/notices.md`, the glossary entry, a line in `README.md`.
- Deployment: a new *bridge* release; no server change, no migration (the state file is created empty on the first notice and expires on its own).

## Out of scope

- The *edge*'s *expiry pass* in channels keeps its rules and never reads direct messages.
- Question discussions, confirmation and question *cards*, and the waiting-list *reminders* and digests are not *owner notices*.
