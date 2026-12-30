## ADDED Requirements

### Requirement: A plugin that does not grant a command can say why
A plugin's grant SHALL be able to answer `confirm.NoGrant(<why>)`, which is false and lets nothing through, and a plugin SHALL be able to register `reg.grant_refusal(fn)`, which answers a reason or None and is asked only when no grant let the command through.
The plugin registry SHALL name the plugin on each reason.

The confirmation guard's refusal of a dangerous command SHALL end with one printable line `plugin <name>: <why>` per reason.
The peer guard's refusal of a command the read-only list does not allow SHALL end the same way.
Each line is at most 300 characters, with control characters removed, signed by the registry with the plugin's own name.
Without a reason the refusal SHALL read as before.

A reason MUST NOT let a command through, and an error in a refusal function SHALL be skipped.

#### Scenario: the step check refuses with a reason
- **WHEN** a scheduled turn runs a deploy command, the plugin `playbooks` answers `NoGrant("the command has a backslash — quote the remote part")`, and no grant lets it through
- **THEN** the command is refused as before, and the refusal ends with `plugin playbooks: the command has a backslash — quote the remote part`
Test: `tests/test_hooks.py` (test_a_grants_refusal_reason_is_printed, test_the_registry_names_the_plugin_of_a_refusal) — NEW

#### Scenario: the peer guard prints the reason of a command it refuses
- **WHEN** a turn started by a peer's post runs `aipb playbook start run-1 0100` and the plugin `playbooks` answers `NoGrant("the command is not of step 0100 of run r1")`
- **THEN** the command is refused and the refusal ends with `plugin playbooks: the command is not of step 0100 of run r1`; with no reason the refusal reads as before
Test: `tests/test_hooks.py` (PeerGuard.test_a_grant_that_does_not_grant_says_why) — NEW

#### Scenario: no reason
- **WHEN** every grant answers None
- **THEN** the refusal text is the same as without the change
Test: `tests/test_hooks.py` (test_no_reason_keeps_the_old_text) — NEW
