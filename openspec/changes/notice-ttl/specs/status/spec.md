## ADDED Requirements

### Requirement: Owner notices repeat by editing and expire by their term
The *[bridge](../../../../../docs/glossary.md#bridge)*'s own service direct messages to the *[owner](../../../../../docs/glossary.md#owner)* SHALL each be an *[owner notice](../../../../../docs/glossary.md#owner-notice)*: one post per cause, keyed by that cause (`waiting:<session>`, `nobody:<role>`, `registry-unreadable`, `registry-unknown:<role>`, `alert:<role>:<kind>`, `ambiguous:<role>`, `gone:<role>`, `reminder:<role>:<key>`).
The role's own *[bot](../../../../../docs/glossary.md#bot)* SHALL post it when the connection has one; otherwise the connection's relay *bot* SHALL post it with the first line `from session <role> · via relay <bot>`.
The *bridge* SHALL keep the notice state in `<state>/notices.json` (mode 0600): the post and channel, the connection, role, the posting *bot*'s user id, the signature line, the first posting time, the last edit time and the content digest.

**Repeating.** Telling the same cause again with changed text SHALL edit that post (`PUT /posts/{id}/patch`), not send another direct message; the same text SHALL NOT be patched again.
The existing repeat rules SHALL hold: a waiting notice at most every `AIMOST_WAIT_NOTIFY_REPEAT_S` (1800 s), registry alerts only on a change of the file's content, wake-failure alerts after their cooldown, batch notices on new events.

**Term.** A notice SHALL live `AIMOST_NOTICE_TTL_H` hours (24 by default; a value that is not a positive number reads as 24).
The *[dispatcher pass](../../../../../docs/glossary.md#dispatcher-pass)* and the waiting check SHALL sweep notices and delete an expired post with the *bot*'s `DELETE /posts/{id}`.
An alert whose content did not change SHALL NOT be re-posted after its term; a cause that keeps telling on its own rhythm SHALL get a fresh post after the old one's term.
A failed delete SHALL keep the state and be retried after 600 s, one attempt in that pause; an API error of one notice MUST NOT break the pass.

**Closing when the cause passes.** The notice SHALL be deleted when the *bridge* sees the cause gone: the session no longer waits, the registry loads again, the unknown field or its entry leaves the file, the role lives, is woken or reads its inbox, one live session remains, or a successful wake of that kind resets the streak.
An unread *[reminder](../../../../../docs/glossary.md#reminder)*'s notice stays until its term.
A renamed *bot* SHALL still edit and delete its notice by the stored user id.

**Not covered.** This requirement governs only service direct messages the *bridge* sends the *owner* on its own; question discussion threads, confirmation and question *[cards](../../../../../docs/glossary.md#card)*, people's messages, waiting-list *reminders* and digests, and channel posts are not *owner notices*.
The *[edge](../../../../../docs/glossary.md#edge)*'s *[expiry pass](../../../../../docs/glossary.md#expiry-pass)* still never reads direct messages.

#### Scenario: a waiting notice is one post
- **WHEN** a session waits for a permission for more than 120 seconds, the repeat window passes, and then the session stops waiting
- **THEN** the *owner* gets one direct message; the repeat edits that same post with the longer wait; when the wait ends the post is gone
Test: `tests/test_notices.py` (First), `tests/test_activity.py` (WaitingNotice.test_one_post_per_wait_edited_at_the_repeat_and_deleted_when_it_ends) — NEW

#### Scenario: the term removes a notice
- **WHEN** a notice has lived longer than `AIMOST_NOTICE_TTL_H` and another one has not
- **THEN** the sweep deletes only the expired post; a failed delete waits for the retry pause and deletes later; a later tell creates a fresh post
Test: `tests/test_notices.py` (Ttl, Closing) — NEW

#### Scenario: a role's notice repeats and closes
- **WHEN** the registry cannot be read, changes, loads again or carries an unknown field for one role, or a role has nobody to wake its unread events
- **THEN** the *owner* has one notice post per cause, edited on a change or a new batch and deleted when the cause is gone
Test: `tests/test_notices.py` (First.test_relay_signs_the_notice_for_a_role_without_a_bot), `tests/test_dispatch.py` (NoWakeNotice, RegistryNotice) — NEW

## MODIFIED Requirements

### Requirement: A session waiting for a permission is visible to the owner
A session stopped on a permission prompt SHALL be shown as a separate state ✋, and after 120 s — with one *[owner notice](../../../../../docs/glossary.md#owner-notice)* direct message to the *owner*, edited at most every 30 minutes and deleted when the wait ends or by its term.
**The reason.** The notice SHALL name the reason the *bridge* itself knows, most specific first:
- an unconsumed `aimost confirm` record of the role within its TTL — the notice names **that action** as what waits for the *owner*'s approval;
- failing that, a current turn started by another session's message or by an inbox wake-up — the notice says it waits **on a message from another session** (naming the sender when the transcript says it);
- failing that, the CLI's own report — with `permission` in it the transcript's last tool call may be added as a detail, otherwise the report's text;
- failing all, "a person".

The transcript's last tool call MUST NOT be presented as the reason when the *bridge* holds something more specific.
The hint line SHALL point where that reason is answered (the chat for a confirmation, the session's inbox for a message).
A waiting session MUST NOT be shown as "not running"; the notice MUST NOT go to a shared channel.

#### Scenario: the session stopped on a prompt
- **WHEN** the session waits for a permission for more than 120 seconds
- **THEN** the *owner* gets one direct message; the same wait is not reported again; the next repeat edits that post; when the wait ends the post is gone
Test: `tests/test_activity.py` (WaitingNotice), `tests/test_notices.py` (First)

#### Scenario: a confirmation is what waits
- **WHEN** the session has an unconsumed confirmation of the action "merge repo!9" and waits, and its transcript's last tool call is "Bash: check the schedule"
- **THEN** the notice says it waits for the *owner*'s approval of `merge repo!9`, does not mention "check the schedule", and points to the chat for the buttons
NEW. Test: `tests/test_activity.py` (Real.test_waiting_notify_names_the_bridge_reason)

#### Scenario: a message of another session is what waits
- **WHEN** the session's current turn was started by a message of another session, the *bridge* holds no confirmation of it, and the CLI reports "permission"
- **THEN** the notice says it waits on a message from another session and names the sender; the last tool call is not blamed
NEW. Test: `tests/test_activity.py` (Real.test_waiting_notify_names_the_bridge_reason)
