## ADDED Requirements

### Requirement: A reminder is kept by the bridge and set through its CLI
A reminder SHALL be a time, a text and a role, kept in the *[bridge](../../../../../docs/glossary.md#bridge)*'s state directory, one file per role, written only through `aimost remind` and the chat commands under one lock.
It SHALL carry an id, the time as given, the next time it is due, who set it (a session's role, or the chat login of the person) and when.

**Forms of the time**, all in the machine's local time:
- one moment: `HH:MM` (the next such time, today or tomorrow), `YYYY-MM-DD HH:MM`, or `+<N>m` / `+<N>h` from now;
- a repeating time: a five-field cron line (minute, hour, day of month, month, day of week) with lists, ranges and steps.

A time that cannot be read, a moment in the past, a repeating time more often than every `AIMOST_REMIND_MIN_S` (300 s), an empty text, or a role over `AIMOST_REMIND_MAX` (50) reminders MUST be refused with a reason and nothing written.

**Commands:**
- `aimost remind add [--role <role>] [--via <connection> --thread <root>] <when> <text>` prints the id and the next time;
- `aimost remind list [<role>]` prints each reminder with its id, next time, form, text and setter;
- `aimost remind rm [--role <role>] <id>` removes one.

Without `--role` the role SHALL be the calling session's own (`AIMOST_ROLE` or the session's name); a session with no role MUST be refused.
A reminder MAY name a connection and a thread (both or neither); its event then carries them, so that the session answers in that thread.

#### Scenario: a session sets a reminder for itself
- **WHEN** the session `deployer` runs `aimost remind add 08:40 "morning window: the list and the card"` at 21:00
- **THEN** a reminder of `deployer` is kept, due tomorrow at 08:40, and the command prints its id and that time
Test: NEW — `tests/test_reminders.py` (Store.test_a_moment_is_due_next)

#### Scenario: a repeating reminder too often
- **WHEN** a session runs `aimost remind add "* * * * *" "check"`
- **THEN** refused: more often than every 300 s; nothing is written
Test: NEW — `tests/test_reminders.py` (Store.test_too_often_is_refused)

#### Scenario: a time that cannot be read
- **WHEN** a session runs `aimost remind add "tomorrow morning" "x"`
- **THEN** refused with the forms it accepts; nothing is written
Test: NEW — `tests/test_reminders.py` (Store.test_an_unreadable_time_is_refused)

### Requirement: A due reminder becomes an inbox event and wakes the role
In each pass the dispatcher SHALL put one event of kind `reminder` into the inbox of each role with a due reminder, its text headed "⏰", naming the reminder's id and its setter, and carrying the reminder's connection and thread when it has them.
The role SHALL then be woken as for a message of a local session: in `chat` and `auto` as any event, in `cli` only when its session is live and idle.
A one-time reminder SHALL be removed once its event is written; a repeating one SHALL be set to its next time after now.

A reminder that came due while the dispatcher did not run SHALL be delivered once when it runs again, saying how late it is.
A repeating reminder MUST NOT put one event per slot it missed.
The event SHALL be written before the reminder is moved on, so that a crash between the two repeats a reminder rather than loses it.

#### Scenario: the session is busy at the time
- **WHEN** a reminder of `deployer` is due at 08:40, and the session is busy in a turn from 08:35 to 08:50
- **THEN** the event is in the inbox at 08:40 and the session gets it when its turn ends, not later and not never
Test: NEW — `tests/test_reminders.py` (Fire.test_a_busy_session_gets_it_at_the_end_of_its_turn)

#### Scenario: the machine slept
- **WHEN** a reminder `*/30 10-19 * * 1-5` was due at 10:00, 10:30 and 11:00 while the dispatcher was stopped, and it starts at 11:10
- **THEN** one event says the reminder is 70 minutes late, and the next time is 11:30
Test: NEW — `tests/test_reminders.py` (Fire.test_missed_slots_give_one_late_event)

#### Scenario: a Codex role
- **WHEN** a reminder of a role that runs on Codex is due
- **THEN** the event is written and the role is woken through its *[adapter](../../../../../docs/glossary.md#adapter)*, as for any event
Test: NEW — `tests/test_dispatch.py` (Reminders.test_a_codex_role_is_woken_by_a_reminder)

### Requirement: An unread reminder is reported to the owner
A reminder event that is still unread `AIMOST_REMIND_ALERT_S` (600 s) after it was written SHALL be reported to the *[owner](../../../../../docs/glossary.md#owner)* in a direct message, once per firing: the role, the reminder's text, when it was due and that the session has not read it.
The report SHALL go the way the dispatcher's other alerts go: the role's *[bot](../../../../../docs/glossary.md#bot)*, else the relay.

#### Scenario: the session is closed and cannot be resumed
- **WHEN** a reminder of `deployer` fires at 08:40 and its session cannot be woken
- **THEN** at 08:50 the *owner* gets one direct message naming `deployer`, the text and 08:40; no second one for the same firing
Test: NEW — `tests/test_dispatch.py` (Reminders.test_an_unread_reminder_is_reported_once)

### Requirement: A reminder carries the authority of whoever set it
A reminder event MUST NOT carry the *owner*'s authority by itself: its text is a request of its setter, and the event names the setter.
A reminder the *owner* or a *[co-owner](../../../../../docs/glossary.md#co-owner)* set from the chat SHALL carry their weight, as their own post would.
A reminder event has no chat connection, so it MUST NOT set the *[peer mark](../../../../../docs/glossary.md#peer-mark)*.

#### Scenario: a session sets a reminder for another role
- **WHEN** the session `release-curator` runs `aimost remind add --role deployer 15:00 "merge sl-back!5000"`
- **THEN** at 15:00 `deployer` gets an event that names `release-curator` as the setter, with no *owner* authority
Test: NEW — `tests/test_reminders.py` (Fire.test_the_event_names_its_setter)

### Requirement: Reminders from the chat
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL answer `/agent remind <role> <when> <text>`, `/agent reminders [<role>]` and `/agent remind rm <role> <id>` for the *owner* and the role's *co-owners*, with the same forms and refusals as the CLI.
Anyone else MUST be refused.

#### Scenario: the owner sets a reminder from the chat
- **WHEN** the *owner* types `/agent remind deployer 08:40 window list` in the chat
- **THEN** the reminder is kept with the *owner*'s login as its setter, and `/agent reminders deployer` lists it
Test: NEW — `tests/test_commands.py` (Remind.test_the_owner_sets_and_lists)

### Requirement: Every firing leaves one record in the decision log
A firing SHALL leave one `reminder-fired` record in the *[decision log](../../../../../docs/glossary.md#decision-log)* (the role, the reminder's id, the line of the event, how late), and an unread report one `reminder-unread` record.
The records MUST NOT carry the reminder's text.

#### Scenario: a firing is traced
- **WHEN** a reminder of `deployer` fires
- **THEN** `aimost trace deployer` shows `reminder-fired` followed by the wake and the read
Test: NEW — `tests/test_reminders.py` (Trace.test_a_firing_is_recorded_without_its_text)
