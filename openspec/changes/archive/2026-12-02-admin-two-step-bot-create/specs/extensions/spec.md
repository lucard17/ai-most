## ADDED Requirements

### Requirement: A plugin can require a startup check from the edge
`Registrar.startup(fn)` SHALL register `fn(edge)` — a configuration error line or None — that `Edge.check()` runs after
its own checks, on every `aimost edge serve` / `aimost edge check`; any line stops the edge from listening. The check
runs where the plugin is enabled by name (`AIMOST_PLUGINS`), like an edge route.

#### Scenario: a broken admin plugin stops the edge
- **WHEN** the admin plugin is enabled and its startup check returns a line
- **THEN** `aimost edge check` prints it and exits non-zero; `serve` does not listen
Test: `tests/test_admin.py` (TwoStep.test_startup_check)
