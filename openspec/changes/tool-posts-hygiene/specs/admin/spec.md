## MODIFIED Requirements

### Requirement: A copy before, a check after, a rollback
Before writing, the *[edge](../../../../../docs/glossary.md#edge)* SHALL save what changes into its state (`EDGE_ADMIN_STATE`); deleting posts — the copy first, no copy — no delete, permanently afterwards, no rollback ("irreversible").
The audit is the admin log channel and the *edge*'s *[journal](../../../../../docs/glossary.md#journal)*: a post of the log channel is never deleted, and a post of the *[edge account](../../../../../docs/glossary.md#edge-account)* elsewhere only as "posts-delete takes the *edge*'s finished posts" allows.
After writing it SHALL check by reading again and record `done` / `partial N of M` / `error` in the post, the journal and the log channel.
A rollback SHALL go the same way, within 24 h, once, never into a private channel, and remove only what the *edge* added (a person's own categories and channels stay).

A failure midway SHALL still record the result and the rollback data of what was done; without the `started` journal line nothing starts.
A failed delete SHALL carry the first API error (status, error id, message; the status alone when the body is not JSON) into the `partial` line and the *edge* log.
The dry run of a permanent delete SHALL be refused while `ServiceSettings.EnableAPIPostDeletion` is off (the server would answer 501 to every delete), and SHALL say so in the confirmation post when the setting could not be read.

Test: `tests/test_admin.py` (DeletionRefusal)

#### Scenario: delete 3 posts
- **WHEN** a request to delete a root (with a reply) and another post, the *confirmer* presses
- **THEN** the post says **irreversible** before the press; the copy of 3 posts is in the state; all 3 are gone; "done 3 of 3"
Test: `tests/test_admin.py` (Flow, Refusals.test_rollback_limits, Refusals.test_audit_posts_are_not_deleted)

#### Scenario: a post of the log channel
- **WHEN** a request names a post of the admin log channel, by any author
- **THEN** refused in the dry run, "post <id> is in the admin log: the audit is not deleted"
Test: `tests/test_admin.py` (Refusals.test_audit_posts_are_not_deleted)

## ADDED Requirements

### Requirement: posts-delete takes the edge's finished posts
Outside the admin log channel, `posts-delete` SHALL take a post of the *edge account* only when it is one of the kinds below and finished; any other post of the *edge account* SHALL be refused.
The check SHALL cover every post the request takes, the thread replies of a root included, in the dry run and again at the press.

**What is finished.**
- A status line (`<prefix>_admin_status`): its result is not `waiting`, or the end of its window (`until`) has passed.
- A confirmation *[card](../../../../../docs/glossary.md#card)*: it carries an answer (`<prefix>_confirm`) or `aimost_closed`, and its last edit by the *edge* is at least `EDGE_CARD_KEEP_MIN` minutes old.
- A question *card*: every part is answered, or it is cancelled or declined, and its last edit by the *edge* is at least `EDGE_CARD_KEEP_MIN` minutes old.
- A press record (`<prefix>_press`): the *card* it names is finished or gone.
- The agent directory (`aimost_agents`): `EDGE_AGENTS_CHANNEL` does not name its channel.

**The setting.** `EDGE_CARD_KEEP_MIN` SHALL default to 15; a value under 15 SHALL read as 15, because a *[bridge](../../../../../docs/glossary.md#bridge)* checks a ✅ against its *card* for 15 minutes.
A value that is not a number SHALL take the default with a log line naming the setting.
The last edit SHALL be the post's `edit_at`, or its `create_at` when it was never edited.

**The refusal.** A refused post SHALL be named by its id and its kind, with what still reads it, for example "post <id> is a confirmation *card* that still waits for a press".
The request SHALL record nothing else, as for every refusal of the dry run.

#### Scenario: a finished status line and an answered question card
- **WHEN** alice asks `/post delete` for a status line that says "done 1 of 1" and for a question *card* answered two hours ago, both in `it-ops`, and a *[confirmer](../../../../../docs/glossary.md#confirmer)* presses ✅
- **THEN** both posts and the *card*'s press records in its thread are gone, "done N of N"; the *[request card](../../../../../docs/glossary.md#request-card)* and the *journal* still hold the request's outcome
Test: `tests/test_admin.py` (EdgePosts.test_finished_edge_posts_are_deleted) — NEW, `tests/test_admin_it.py` (PostDelete.test_edge_residue_on_a_real_server) — NEW

#### Scenario: a live card
- **WHEN** a request names a confirmation *card* with its buttons still on, or a person's root whose thread holds one
- **THEN** refused in the dry run, naming the *card* as one that still waits for a press; nothing is posted
Test: `tests/test_admin.py` (EdgePosts.test_a_live_card_is_refused) — NEW

#### Scenario: a fresh answer
- **WHEN** a request names a confirmation *card* pressed ✅ five minutes ago
- **THEN** refused, naming the *card* as one a session may still check; the same request after `EDGE_CARD_KEEP_MIN` is planned
Test: `tests/test_admin.py` (EdgePosts.test_a_fresh_answer_is_kept) — NEW

#### Scenario: a status line in its window
- **WHEN** a request names a status line that says "waiting for ✅" and whose window ends in ten minutes
- **THEN** refused, naming it as a status line a session may still read; after the window it is planned
Test: `tests/test_admin.py` (EdgePosts.test_a_waiting_status_line_is_kept) — NEW

#### Scenario: a post of the edge of an unknown kind
- **WHEN** a request names a post of the *edge account* outside the log channel that carries none of the kinds above
- **THEN** refused, naming it as a post of the *edge* this release does not know to be finished
Test: `tests/test_admin.py` (EdgePosts.test_an_unknown_edge_post_is_refused) — NEW

### Requirement: A status line expires after its outcome
The *edge* SHALL delete its own status line `EDGE_STATUS_TTL_H` hours after the request's outcome, on its sweep (`EDGE_INVITE_SWEEP_S`); `EDGE_STATUS_TTL_H` SHALL default to 24, and 0 SHALL keep every line.
The outcome's time SHALL be when `status_end` edited the line; for a line still `waiting`, the end of its window.
The outcome SHALL stay on the *request card* and in the *journal*, which the deletion does not touch.

**Only its own lines.** The sweep SHALL act only on the lines recorded in the *edge*'s state (`status/<request id>.json`) and MUST NOT list a channel.
Before the delete it SHALL read the post: a post that is gone, not written by the *edge account*, without `<prefix>_admin_status` or naming another *request card* SHALL drop the record and SHALL NOT be deleted.
The delete SHALL be an ordinary delete of the *edge*'s own post, not `permanent`.
A record of an older release without the outcome's time SHALL take the post's `edit_at` when the line has left `waiting`, and its `until` otherwise.

**When the delete fails.** A failed delete SHALL keep the record for the next pass and change nothing else.
Each pass SHALL write at most one log line about status lines, with the count not deleted and the first error.
A value of `EDGE_STATUS_TTL_H` that is not a non-negative number SHALL take the default with a log line naming the setting.

#### Scenario: a line a day after its outcome
- **WHEN** a status line was edited to "done 1 of 1" 24 hours and 5 minutes ago and the sweep runs
- **THEN** the line is gone, its record is removed, the *request card* still says done
Test: `tests/test_admin.py` (StatusExpiry.test_a_line_goes_a_day_after_its_outcome) — NEW

#### Scenario: a request nobody pressed
- **WHEN** a status line still says "waiting for ✅" and its window ended 25 hours ago
- **THEN** the sweep deletes it
Test: `tests/test_admin.py` (StatusExpiry.test_an_unpressed_line_counts_from_its_window) — NEW

#### Scenario: the server refuses the delete
- **WHEN** the server answers 500 to the delete
- **THEN** the line and its record stay, one log line names the count and the error, and the next pass tries again
Test: `tests/test_admin.py` (StatusExpiry.test_a_failed_delete_is_tried_again) — NEW

#### Scenario: a record that points at another post
- **WHEN** the record's post is a post of another author, or carries no status
- **THEN** nothing is deleted and the record is dropped
Test: `tests/test_admin.py` (StatusExpiry.test_only_its_own_lines) — NEW

#### Scenario: kept forever
- **WHEN** `EDGE_STATUS_TTL_H=0`
- **THEN** no status line is deleted, whatever its age
Test: `tests/test_admin.py` (StatusExpiry.test_zero_keeps_the_lines) — NEW
