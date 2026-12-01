## MODIFIED Requirements

### Requirement: A session waiting for a permission is visible to the owner
A session stopped on a permission prompt SHALL be shown as a separate state ✋, and after 120 s — with one direct message
to the owner (repeated at most every 30 minutes). The notice SHALL name the reason the bridge itself knows, most
specific first: an unconsumed `aimost confirm` record of the role within its TTL — the notice names **that action** as
what waits for the owner's approval; failing that, a current turn started by another session's message or by an inbox
wake-up — the notice says it waits **on a message from another session** (naming the sender when the transcript says
it); failing that the CLI's own report — with `permission` in it the transcript's last tool call may be added as a
detail, otherwise the report's text; failing all, "a person". The transcript's last tool call MUST NOT be presented as
the reason when the bridge holds something more specific, and the hint line SHALL point where that reason is answered
(the chat for a confirmation, the session's inbox for a message). A waiting session MUST NOT be shown as "not running";
the notice MUST NOT go to a shared channel.

#### Scenario: the session stopped on a prompt
- **WHEN** the session waits for a permission for more than 120 seconds
- **THEN** the owner gets one direct message; the same wait is not reported again
Test: `tests/test_activity.py`

#### Scenario: a confirmation is what waits
- **WHEN** the session has an unconsumed confirmation of the action "merge repo!9" and waits, and its transcript's
  last tool call is "Bash: check the schedule"
- **THEN** the notice says it waits for the owner's approval of `merge repo!9`, does not mention "check the schedule",
  and points to the chat for the buttons
NEW. Test: `tests/test_activity.py` (Real.test_waiting_notify_names_the_bridge_reason)

#### Scenario: a message of another session is what waits
- **WHEN** the session's current turn was started by a message of another session, the bridge holds no confirmation of
  it, and the CLI reports "permission"
- **THEN** the notice says it waits on a message from another session and names the sender; the last tool call is not
  blamed
NEW. Test: `tests/test_activity.py` (Real.test_waiting_notify_names_the_bridge_reason)
