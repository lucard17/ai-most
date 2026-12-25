## MODIFIED Requirements

### Requirement: A resumed session is the same session, with the owner's permissions
The dispatcher SHALL hand the *[owner](../../../../../docs/glossary.md#owner)*'s session flags (`AIMOST_WAKE_ARGS`, empty by default) to the *[adapter](../../../../../docs/glossary.md#adapter)* that builds a closed launch.
An *adapter* of a claude-family harness SHALL pass them through verbatim; the bundled `codex` *adapter* SHALL apply none and log the drop once (a foreign flag would kill a fire-and-forget launch whose exit nobody sees).
For the `claude -p` messenger of an idle wake the flags, and the `--settings` file that `AIMOST_WAKE_SETTINGS` resolves for the role, SHALL apply as today.
The wake then runs on the provider the role's own sessions live on, not on the subscription of the dispatcher's environment.

A resumed session SHALL run in its own directory, under its own name.
The dispatcher MUST NOT start a second copy of a live session the *adapter* reports.
A harness the *adapter* cannot report on (fire-and-forget) and a black-box `cmd` entry carry no *[liveness](../../../../../docs/glossary.md#liveness)*; the throttle is the only bound there.
For such a role an overlapping launch is an accepted consequence of the harness's shape, and the wake log's cursor verdict tells the *owner* about it.

When there is nothing to wake and the entry does not keep the role closed at `relaunch = "off"`, the dispatcher SHALL send the *owner* an *[owner notice](../../../../../docs/glossary.md#owner-notice)* "nobody to wake" with the command to start the role instead of waking into the void.
The start command is the *adapter*'s own hint; `AIMOST_WAKE_HINT`, when set, overrides any *adapter* hint.
The notice SHALL be one post per role, edited on a new batch of unread events and closed when the role lives, wakes or reads its inbox.

The courier never talks to a provider: its launch carries neither `AIMOST_WAKE_ARGS` nor the role's `--settings` but its own.
The sentences above hold for the model messenger (`AIMOST_WAKE_COURIER=model` and the fallback) and for the closed launches.

#### Scenario: the role is not in the wake registry
- **WHEN** a closed role has unread events, and it is not listed
- **THEN** the *owner* gets "nobody to wake" with the start command as an *owner notice*; a new batch edits that post and reading the inbox closes it
Test: `tests/test_dispatch.py` (Wake, NoWakeNotice)

#### Scenario: the role lives on another provider and is idle
- **WHEN** `AIMOST_WAKE_ARGS` carries a provider's `--settings` (or `AIMOST_WAKE_SETTINGS` resolves one for the role) and the dispatcher wakes an idle session by the model messenger (`AIMOST_WAKE_COURIER=model`, or the fallback)
- **THEN** the `claude -p` launch carries those flags, and the wake is not billed to the dispatcher's own subscription
Test: `tests/test_dispatch.py` (Wake.test_idle_wake_is_provider_aware_too)

### Requirement: A *[streak](../../../../../docs/glossary.md#streak)* of the same wake failure alerts the owner once
A single wake failure is ordinary and stays in the log.
When the same kind of wake (`-p`, resume, own command, *adapter*) fails for the same role `AIMOST_WAKE_ALERT_N` times in a row (5 by default, counted across dispatcher restarts) with no success between, the dispatcher SHALL log an `ALERT` line naming role, kind and streak.
It SHALL also post the *owner* one *[owner notice](../../../../../docs/glossary.md#owner-notice)* from the role's *[bot](../../../../../docs/glossary.md#bot)*, one post per role and kind (`alert:<role>:<kind>`).
An alert that tells again edits that post, and a successful wake of that kind SHALL reset the streak and close it.

The same kind SHALL NOT re-alert sooner than `AIMOST_WAKE_ALERT_COOLDOWN_S` (3600 s).

Failing to post the alert MUST NOT stop the dispatcher.
The kinds include `courier`; its failures count even when the model fallback woke the session.
When the role's *bot* cannot post the alert (the role names no connection, or the post failed), the dispatcher SHALL send it as the relay *owner notice* the registry alerts use, under the same key, once for that streak.
The alert is never left only in `dispatch.log`.

After a change of the installed harness version the alert text of a `courier` streak SHALL name it.
The alerts of the other kinds do not, because the courier is the part coupled to the harness's protocol.
Two streaks of one role that reach the threshold in the same pass SHALL give the *owner* one notice, not two; each keeps its `ALERT` line.
A wake an *adapter* could not build (it failed to load, or raised) is an `adapter` failure; a role the *adapter* cannot resolve is not a failure — it is the "nobody to wake" case.

#### Scenario: the provider is down for the messenger
- **WHEN** the `-p` wake fails five passes in a row for a role with unread events
- **THEN** an `ALERT` line names the role, `-p` and the streak, and the *owner* gets one *owner notice* from the role's *bot*
- **AND** the sixth failure adds no message before the cooldown, while a success clears the streak
Test: `tests/test_dispatch.py` (WakeAlert)

#### Scenario: the role's bot cannot speak
- **WHEN** a streak reaches the threshold and the role's last event names no connection
- **THEN** the `ALERT` line is written and the relay *owner notice* carries the alert once, and the next failure inside the cooldown adds none
Test: `tests/test_dispatch.py` (WakeAlert.test_the_relay_carries_an_alert_the_roles_bot_cannot)

#### Scenario: an adapter nobody can load
- **WHEN** a role's entry names an *adapter* that fails to import, wake attempt after wake attempt
- **THEN** the ALERT line names the kind `adapter` and the one-line reason, and the *owner* gets one *owner notice*
Test: `tests/test_dispatch.py` (Policy.test_a_broken_adapter_feeds_the_streak_and_the_pass_goes_on)

### Requirement: A role that cannot start is reported at once, by its own bot
For an *adapter* that reports *liveness*, the dispatcher SHALL ask the *adapter*'s `live` once a settle time after a resume (`AIMOST_WAKE_SETTLE_S`, 60 s by default), on its first pass after that time.
An answer `none` with the *[inbox cursor](../../../../../docs/glossary.md#inbox-cursor)* not moved SHALL make the resume a failure of the role, reported at once — not after a streak.

The report SHALL come from the role's own *bot*.
It SHALL reply in the thread of every unread chat post that waits for the role, saying that the role could not start and that its *owner* is told.
It SHALL also send the *owner* one *[owner notice](../../../../../docs/glossary.md#owner-notice)* naming the role, the post it could not answer and the *adapter*'s hint for starting the role by hand.
A repeated failure edits that notice; a role that reads its inbox or answers as live at the settle check closes it.

A repeated failure SHALL NOT repeat the report until new events arrive for the role; then it edits the same notice.
The retries keep their floor of the requirement "Waking an idle or closed session", and the failure counts toward the streak as before.
A role whose session is live at the settle time (idle, busy or waiting for a person) SHALL NOT be reported; it is starting or working.
A *liveness* query that does not answer SHALL NOT be reported either: it gives no verdict, and the check window judges it as today.

A role without its own *bot* reports through the relay's *owner notice* only.

#### Scenario: the session is stopped at once
- **WHEN** a colleague mentions `ops`, the dispatcher resumes it, and the harness stops the session within seconds
- **THEN** about a minute after the resume the *bot* of `ops` replies in the colleague's thread that `ops` could not start and its *owner* is told, and the *owner* gets one *owner notice* from the same *bot* with the start hint
Test: `tests/test_dispatch.py` (DeadResume.test_a_resume_that_died_is_reported_in_the_thread_and_to_the_owner)

#### Scenario: no new events, no new report
- **WHEN** the next resume of `ops` fails the same way and no new event has arrived
- **THEN** no new reply and no second notice is sent
Test: `tests/test_dispatch.py` (DeadResume.test_a_second_failure_without_new_events_reports_nothing)

#### Scenario: the session lives but has not read yet
- **WHEN** at the settle time the *adapter* says the role is idle, busy or waiting, or the query does not answer
- **THEN** nothing is reported and the check window judges the wake as today
Test: `tests/test_dispatch.py` (DeadResume.test_a_live_session_is_not_reported)

### Requirement: A role with two live sessions is not woken, and its owner is told at once which is which
When an *adapter*'s `sessions()` reports more than one live session named after a role that has unread events, the dispatcher MUST NOT nudge or resume the role.
The events SHALL wait in the inbox, and a live session of the role takes them through its own hooks on its next turn.

At the first pass that sees it, the *owner* SHALL get one *[owner notice](../../../../../docs/glossary.md#owner-notice)* from the role's own *bot* telling the sessions apart.
It SHALL give one line per session from the *adapter*'s rows: `session_id`, background or terminal, `cwd`, when it started and when it was last active, as far as the *adapter* gives them.
It SHALL name the session to keep — the one active last — and say that the others are to be stopped.
The notice is edited only when new events arrive and the role still has more than one session; it is closed when one session remains or the inbox is empty.

The *[decision log](../../../../../docs/glossary.md#decision-log)* SHALL record `wake-skipped` with the reason `ambiguous`.
A row of `sessions()` MAY carry `session_id`, `started_at` and `last_active_at`; the bundled `claude` *adapter* gives them.
`aimost setup --check` SHALL list such a role as a failure naming its sessions.
An *adapter* without `sessions()` cannot tell, and its roles are woken as before.

#### Scenario: a session and its copy
- **WHEN** `sessions()` reports two live rows named `ops` — one in a terminal active a minute ago, one in the background idle for an hour — and a chat message arrives for `ops`
- **THEN** no nudge and no resume is sent, the *bot* of `ops` sends the *owner* one *owner notice* with a line per session and the advice to keep the one in the terminal, and the *decision log* has `wake-skipped` with `ambiguous`
Test: `tests/test_dispatch.py` (Ambiguous.test_two_sessions_are_neither_nudged_nor_resumed_and_the_owner_is_told)

#### Scenario: no new events
- **WHEN** the next pass finds the same two rows and no new events
- **THEN** no second notice is sent
Test: `tests/test_dispatch.py` (Ambiguous.test_no_new_events_no_second_message)

#### Scenario: one session again
- **WHEN** one of the two sessions is stopped and a new event arrives
- **THEN** the role is woken as before and the notice is gone
Test: `tests/test_dispatch.py` (Ambiguous.test_one_session_again_is_woken_as_before)
