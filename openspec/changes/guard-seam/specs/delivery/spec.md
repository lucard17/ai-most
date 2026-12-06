## ADDED Requirements

### Requirement: An adapter names the harness facts the guards rest on
A bundled [adapter](../../../../../docs/glossary.md#adapter) MAY name the three facts of its harness that the authority guards rest on, which the hooks read from the bundled module of the harness whose hook asks — as they read `LIFECYCLE` — without calling a discovered adapter and never from a shadowing one, because a hook runs on every tool call:
- `WRITE_TOOLS`, a mapping of the harness's tool names that write files or run commands to how their paths are read — the marker `"shell"` for a tool whose input carries a shell command, or a function of the tool's input and the working directory that answers the list of paths the call writes, or `None` when it cannot read them;
- `turn_origin(hook_input, since)`, which answers who started the current turn from what the harness's own record shows — `owner`, `owner_chat`, `peer` or `unknown` — and never raises;
- `refuse(reason)`, which answers the hook output that makes the harness refuse a tool call, as a stdout text, a stderr text and an exit code.
The bundled `claude` adapter SHALL name them with the behaviour the guards had before the interface existed (the tools `Bash`, `Edit`, `Write` and `NotebookEdit`; the origin read from Claude Code's transcript; the `permissionDecision: deny` JSON), and the bundled `codex` adapter with its exit code 2 refusal and `unknown` for every turn until a turn source exists.
Any of the three is optional and a missing one is a shape of the harness, never a failure; what each missing one leaves unguarded is said by `aimost setup --check`.
A function that raises or does not answer in time MUST be treated as a missing one for that call, and the guard decides on what remains (the marks, the refusal of the Claude Code form).
The policy these facts feed — the weight of words, the peer mark, the read-only list, the scratch directories and the confirmation button — is one for every harness and is not in an adapter.

#### Scenario: the facts are read from the bundled module
- **WHEN** an adapter file in the adapters directory shadows `codex` and defines its own `WRITE_TOOLS`, `turn_origin` and `refuse`
- **THEN** the hooks answer with the bundled adapter's facts and the shadowing file is not imported by a hook
Test: `tests/test_hooks.py` (GuardSeam.test_a_shadowing_adapter_is_not_asked) — NEW

#### Scenario: a function of the facts raises
- **WHEN** the bundled adapter's `turn_origin` raises for a hook input
- **THEN** the guard decides on the marks and the hook does not fail
Test: `tests/test_hooks.py` (GuardSeam.test_a_raising_origin_is_unknown) — NEW

#### Scenario: the bundled facts are documented
- **WHEN** a bundled adapter defines `WRITE_TOOLS`, `turn_origin` or `refuse`
- **THEN** `docs/adapters.md` names it in the section "The bundled adapters, exactly", and the interface table lists the three
Test: `tests/test_adapters.py` (BundledDocs.test_the_constants_outside_the_interface_are_named_in_the_section, GuardFacts.test_the_interface_table_lists_the_guard_facts) — NEW

#### Scenario: Claude Code behaves as before
- **WHEN** the existing peer-guard, confirm-guard and turn-origin tests run against the bundled `claude` adapter's facts
- **THEN** they pass unchanged
Test: `tests/test_hooks.py` (PeerGuard, ConfirmGuard), `tests/test_turn_origin.py`

## MODIFIED Requirements

### Requirement: Setup checks and fixes the first-run chain
`aimost setup --check` SHALL verify the first-run chain of the bridge on this machine and print one line per failure, each naming the command that fixes it: the plugin installed and enabled in Claude Code and at its newest cache version; each running bridge service started from the same code the plugin cache points at; the role admitted in `SESSIONS` and listed in the wake registry; the role's session settings accepting inbound messages (`crossSessionInbound`).
`--check` SHALL also name it when the registry is written in a shape the running dispatcher cannot read (a migrated file under lagging code — exactly the state the registry requirement refuses to create at write time, which a later unit or cache rollback recreates), with `aimost setup --fix` as the repair.
The comparison has the registry requirement's reference — `install.unit_version` of the dispatch unit against `__version__` — and the shape the running dispatcher cannot read has a fixed floor: the first release whose dispatcher reads a TOML registry, named in the check code as the constant `TOML_REGISTRY_FIRST_RELEASE` (the release that ships this change), not re-derived at run time; where the unit's version is unknown (no unit, launchd, a hand-run dispatcher) `--check` says it cannot tell rather than guessing.
`aimost setup --check` SHALL also say, for every bundled adapter and for every adapter a wake-registry entry names, which of the guards' harness facts it does not name — `WRITE_TOOLS`, `turn_origin`, `refuse` — and what that leaves unguarded in plain words (without `WRITE_TOOLS` the peer guard is not enforced for that harness; without `turn_origin` the guards decide on the marks alone; without `refuse` a refusal has the Claude Code form), and MUST NOT print a harness as guarded when its adapter lacks `WRITE_TOOLS`.
`aimost setup --fix` SHALL perform the idempotent half — rewrite a lagging service unit to the current code line and restart it, and add a missing wake-registry entry through the same write as `aimost wake add` (the registry keeps exactly one writer) — and then print what it MUST NOT do for the person (writing Claude Code settings, the connection file, the bot token, server-side registration) as the exact commands to run.

#### Scenario: the units lag behind the plugin
- **WHEN** a service unit runs `PYTHONPATH` of an older release than the plugin cache
- **THEN** `--check` names the mismatch and `aimost setup --fix` rewrites the unit and restarts the service, once more `--check` passes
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
- **WHEN** the role has no connection or no wake-registry entry
- **THEN** `--fix` adds the registry entry and prints the connection step as the exact command, touching no token and no connection file
Test: `tests/test_setup.py`

#### Scenario: a harness without the guard's facts
- **WHEN** the wake registry names the adapter `gemini`, which defines none of `WRITE_TOOLS`, `turn_origin` and `refuse`, and `--check` runs
- **THEN** it prints that the peer guard is not enforced for `gemini` sessions and that the guards there decide on the marks alone, and the exit status is the one of any other gap
Test: `tests/test_setup.py` (GuardCheck.test_an_unguarded_harness_is_named) — NEW

#### Scenario: the bundled adapters name their facts
- **WHEN** `--check` runs with the bundled `claude` and `codex` adapters only
- **THEN** it prints no line about unguarded harnesses
Test: `tests/test_setup.py` (GuardCheck.test_bundled_adapters_are_guarded) — NEW
