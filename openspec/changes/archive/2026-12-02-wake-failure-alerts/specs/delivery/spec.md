## ADDED Requirements

### Requirement: A streak of the same wake failure alerts the owner once
A single wake failure is ordinary and stays in the log. When the same kind of wake (`-p`, resume, own command) fails
for the same role `AIMOST_WAKE_ALERT_N` times in a row (5 by default, counted across dispatcher restarts) with no
success between, the dispatcher SHALL log an `ALERT` line naming role, kind and streak, and post the owner one direct
message from the role's bot; the same kind SHALL NOT re-alert sooner than `AIMOST_WAKE_ALERT_COOLDOWN_S` (3600 s).
A successful wake of that kind SHALL reset the streak. Failing to post the alert MUST NOT stop the dispatcher.

#### Scenario: the provider is down for the messenger
- **WHEN** the `-p` wake fails five passes in a row for a role with unread events
- **THEN** an `ALERT` line names the role, `-p` and the streak, and the owner gets one DM from the role's bot
- **AND** the sixth failure adds no message before the cooldown, while a success clears the streak
Test: `tests/test_dispatch.py` (WakeAlert)
