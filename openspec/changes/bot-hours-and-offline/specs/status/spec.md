## ADDED Requirements

### Requirement: Hours are visible in the bot's status
Outside a role's hours its bot's status SHALL be 🌙 "until <next opening>", during an exception — 🔓 "no schedule until <end>".
🔨 and ✋ SHALL stay above both. The bridge SHALL rewrite the status once after it was offline, whatever its cache says (the
edge may have set it meanwhile).

#### Scenario: evening
- **WHEN** review has `HOURS=mon-fri 10-19`, no turn runs, it is Friday 20:00
- **THEN** @owner-review shows 🌙 "until Mon 10:00"
NEW. Test: `tests/test_activity.py`

### Requirement: Offline is visible to everyone
When a bot's heartbeat is older than 3 minutes the edge SHALL set the bot's status — 🌙 "until <time>" if the last heartbeat
said the hours are closed until later, else ⚫ "bridge offline since <time>" (the owner's local time) — and SHALL answer a
person who writes to the bot (direct message, mention, a reply in the bot's thread) with one ephemeral post naming the
same. The post MUST still reach the inbox when the bridge is back. The edge MUST NOT touch a status it did not set.

#### Scenario: the laptop is off
- **WHEN** the owner's laptop is off since 18:40, and a colleague writes to @owner-deployer in a direct message
- **THEN** the bot shows ⚫ "bridge offline since 18:40"; the colleague sees an ephemeral "@owner's bridge is offline since
  18:40 — the post will arrive when the machine is back"; after the laptop is on, the post is in the deployer inbox and the
  status is the bridge's again
NEW. Test: `tests/test_edge.py` (Offline), `tests/test_edge_it.py`

#### Scenario: the laptop is off at night
- **WHEN** the same at 23:00, and the last heartbeat said the hours open at 10:00
- **THEN** 🌙 "until 10:00" and the ephemeral "outside working hours — the role answers from 10:00"
NEW. Test: `tests/test_edge.py` (Offline)

## MODIFIED Requirements

### Requirement: Bridge heartbeat
The bridge SHALL write a heartbeat at least once a minute into a place the edge can read without the owner's machine: the
preference `aimost_heartbeat/state` of each role bot, written with that bot's own token (a bot may not patch its own user
props, but may write its own preferences; the edge's admin bot reads them, other people cannot), a JSON value with `seen`
— time, `state` — running / idle / waiting / not running, `role`, unread count, last turn time, `hours` — open, next opening,
exception end — and `tz`, the owner's UTC offset. A missing heartbeat MUST NOT change the bots' visible status by itself; the
edge interprets its age.

#### Scenario: the machine goes to sleep
- **WHEN** the bridge stops at 14:00
- **THEN** `seen` stays 14:00; the edge reports "bridge offline since 14:00" from 14:03 on
Test: `test_commands.StatusWho`, `test_commands.Heartbeat`, `test_link.Real.test_heartbeat`, `test_edge_it.RealEdge.test_slash_commands_through_mattermost`
