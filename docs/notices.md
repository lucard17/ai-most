# Owner notices

An [owner notice](glossary.md#owner-notice) is a direct message the [bridge](glossary.md#bridge) sends the [owner](glossary.md#owner) on its own about a standing condition.
The behaviour is specified in `openspec/specs/status/spec.md` (the notice requirement and the waiting requirement) and `openspec/specs/delivery/spec.md` (the dispatcher's notices).

Which messages are owner notices:

| Cause | Key | Posted by |
| ----- | --- | --------- |
| a session waits for a person | `waiting:<session>` | the session's bot, else `WAIT_NOTIFY_AS` |
| nobody can wake a role | `nobody:<role>` | the role's bot, else the relay |
| the wake registry cannot be read | `registry-unreadable` | the relay |
| a registry entry has unknown fields | `registry-unknown:<role>` | the relay |
| a wake-failure streak | `alert:<role>:<kind>` | the role's bot, else the relay |
| two live sessions under one name | `ambiguous:<role>` | the role's bot, else the relay |
| a resumed role could not start | `gone:<role>` | the role's bot, else the relay |
| an unread reminder | `reminder:<role>:<key>` | the role's bot, else the relay |

## One post per cause

One cause is one post: telling it again with changed text edits that post, and the same text is not patched again.
A session waiting for 30 minutes over again updates the same `✋` message with the longer wait instead of leaving a wall of copies.
The repeat rules are the ones of each notice: a waiting notice at most every 30 minutes (`AIMOST_WAIT_NOTIFY_REPEAT_S`, 1800 s), registry alerts only when the file's content changes, a streak alert after its cooldown, batch notices on new events.

A relay-authored notice starts with the usual relay line `from session <role> · via relay <bot>`, as any relay post does.

## When a notice goes

The bridge deletes its own post when it sees the cause pass:

- the session is no longer waiting;
- the wake registry loads again, or the unknown field and its entry leave the file;
- the role lives, is woken, or reads its inbox;
- one live session remains under the role's name;
- a successful wake resets the streak.

A notice whose cause the bridge cannot see pass sooner — an unread reminder, or a role that nobody touched — stays until its term ends.

## The term

`AIMOST_NOTICE_TTL_H` is the term of a notice in hours, 24 by default; a value that is not a positive number reads as 24. The dispatcher sweeps expired notices every pass and deletes the post with the bot that posted it; a failed delete is retried after 10 minutes, and never breaks the pass.

An alert whose content has not changed is not told again after its term.
A cause that keeps telling on its own rhythm — a session still waiting, a new batch of events — gets a fresh post after the old one's term.

The state is `<state>/notices.json` (mode 0600): the post and its direct message channel, the connection, the role, the posting bot's user id, the signature line, the first posting time, the last edit and the content digest.
A bot renamed by its owner keeps its user id, so it still edits and deletes a notice it posted.

## What is not a notice

Question discussion threads, confirmation and question cards, people's own messages, the waiting list's reminders and digests, and channel posts keep their own rules.
The edge's expiry pass still never reads direct messages; an owner notice is deleted by the bridge's own bot, never by the edge.
