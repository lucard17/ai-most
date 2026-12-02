## ADDED Requirements

### Requirement: Setup checks and fixes the first-run chain
`aimost setup --check` SHALL verify the first-run chain of the bridge on this machine and print one line per failure,
each naming the command that fixes it: the plugin installed and enabled in Claude Code and at its newest cache
version; each running bridge service started from the same code the plugin cache points at; the role admitted in
`SESSIONS` and listed in `wake.list`; the role's session settings accepting inbound messages (`crossSessionInbound`).
`aimost setup --fix` SHALL perform the idempotent half — rewrite a lagging service unit to the current code line and
restart it, add a missing `wake.list` line — and then print what it MUST NOT do for the person (writing Claude Code
settings, the connection file, the bot token, server-side registration) as the exact commands to run.

#### Scenario: the units lag behind the plugin
- **WHEN** a service unit runs `PYTHONPATH` of an older release than the plugin cache
- **THEN** `--check` names the mismatch and `aimost setup --fix` rewrites the unit and restarts the service, once more
  `--check` passes
Test: `tests/test_setup.py` (a stale unit fixture)

#### Scenario: a wake word nobody ships
- **WHEN** `--check` runs on a machine without the plugin, or enabled but older than its cache
- **THEN** the failure line names the plugin install or update command
Test: `tests/test_setup.py` (a bare-install fixture)

#### Scenario: the session holds inbound messages
- **WHEN** the role's session settings leave inbound messages for a person to review
- **THEN** `--check` says so and names `crossSessionInbound` and the file to set it in; `--fix` does not write there
Test: `tests/test_setup.py` (a settings fixture)

#### Scenario: what fix refuses to do
- **WHEN** the role has no connection or no `wake.list` line
- **THEN** `--fix` adds the `wake.list` line and prints the connection step as the exact command, touching no token
  and no connection file
Test: `tests/test_setup.py`
