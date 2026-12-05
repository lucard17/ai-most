## ADDED Requirements

### Requirement: A launch of an adapter starts in an environment the dispatcher chose
The dispatcher SHALL start every launch of an [adapter](../../../../../docs/glossary.md#adapter), closed or detached, in the same environment: the dispatcher's `PATH`, `PYTHONPATH`, `HOME`, `LANG`, its `AIMOST_*` and `XDG_*` variables, and `AIMOST_ROLE` naming the role — and no other variable of the dispatcher's own environment.
The provider a role's session runs on SHALL be selected by the role's settings (`--settings`, the file that `AIMOST_WAKE_SETTINGS` resolves for the role, `AIMOST_WAKE_ARGS`), never by process variables of the launch: a harness that hosts the session in a daemon builds the session's environment itself and does not pass the launching process's gateway variables on.
The entry's own `cmd` keeps the dispatcher's environment with the `AIMOST_WAKE_*` variables (its documented shape), and the launches of the messenger and the courier keep the environments the requirements about them give.
When the dispatcher's own environment carries a provider or credential variable (`ANTHROPIC_*`, `CLAUDE_CODE_USE_*`, `AWS_BEARER_*`, `CLAUDE_CODE_OAUTH_TOKEN`), it SHALL log once at start the names — never the values — and that launches of adapters do not pass them on.

#### Scenario: a gateway in the dispatcher's unit
- **WHEN** the dispatcher's environment carries `ANTHROPIC_BASE_URL`, `ANTHROPIC_API_KEY` and an unrelated unit variable, and a closed `claude` role is resumed
- **THEN** the process the launch starts has none of the three, holds `AIMOST_ROLE` with the role's name and the dispatcher's `PATH`, and the start-up log named the first two variables without their values
Test: `tests/test_dispatch.py` (LaunchEnv.test_a_closed_launch_gets_the_allowlist_not_the_unit_environment)

#### Scenario: the two launch paths agree
- **WHEN** one role is launched by a liveness adapter and another by a fire-and-forget adapter
- **THEN** the two processes' environments are the same mapping except for `AIMOST_ROLE`
Test: `tests/test_dispatch.py` (LaunchEnv.test_closed_and_detached_launches_share_one_environment)

#### Scenario: an own command keeps its environment
- **WHEN** a role's entry carries a `cmd` and the dispatcher's environment holds a variable outside the allowlist
- **THEN** the command sees that variable and the `AIMOST_WAKE_*` variables
Test: `tests/test_dispatch.py` (LaunchEnv.test_an_own_command_keeps_the_dispatcher_environment)

### Requirement: A resumed session that is gone at the check is a failure of the role
For an adapter that reports liveness, a resume whose inbox cursor did not move within the check window SHALL be a `resume` failure of the role, counted toward the streak of the requirement "A streak of the same wake failure alerts the owner once", when the adapter's `live` answers `none` for the role at that moment; the log line SHALL say the session is gone.
A resume whose session is live (idle, busy or waiting for a person) at that moment, and a liveness query that does not answer, SHALL leave the streak alone: the former is a held message or a long turn, the latter gives no verdict.
A resume that read its inbox ends the streak as before.

#### Scenario: the session is stopped at once
- **WHEN** a closed role is resumed, the harness stops the session within seconds, and its cursor does not move within the check window
- **THEN** the log says "NOT read" and that the session is gone, the streak of kind `resume` grows by one, and after five in a row the owner gets one alert
Test: `tests/test_dispatch.py` (Policy.test_a_resume_that_died_feeds_the_streak)

#### Scenario: the session lives but has not read
- **WHEN** the cursor did not move within the window and the adapter says the role is idle, busy or waiting, or the query does not answer
- **THEN** the log says "NOT read" and the streak does not change
Test: `tests/test_dispatch.py` (Policy.test_a_live_resume_that_has_not_read_leaves_the_streak)

### Requirement: The memory cap applies to what it bounds
A launch whose command is the session itself (a detached adapter unit, a `cmd` entry, the messenger, the courier) SHALL run under the memory cap `AIMOST_WAKE_MEM`.
A launch of an adapter that declares `HANDS_OFF = True` — its command only hands the session to a daemon and exits — SHALL run in a scope of its own, out of the dispatcher's service cgroup, without a memory cap: the scope holds the client and not the session, so a cap claimed there would bound nothing or, where the client started the daemon, bound unrelated sessions together.
The bundled `claude` adapter declares it.

#### Scenario: the client of a hands-off launch
- **WHEN** a role of the `claude` adapter is resumed where a user systemd exists
- **THEN** the launch runs under `systemd-run --scope` with neither `MemoryMax` nor `MemorySwapMax`
Test: `tests/test_dispatch.py` (Scope.test_a_hands_off_launch_has_no_cap)

#### Scenario: the session is the process
- **WHEN** a role of a fire-and-forget adapter is launched, or a `cmd` entry runs
- **THEN** the transient unit or scope carries `MemoryMax=4G` and `MemorySwapMax=0` (or `AIMOST_WAKE_MEM`)
Test: `tests/test_dispatch.py` (Scope.test_a_session_that_is_the_process_keeps_its_cap)
