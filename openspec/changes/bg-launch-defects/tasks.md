# Tasks — closed launches of a daemon-hosted harness

## 1. One environment for adapter launches, red first

- [ ] Tests first, red on the shipped code: a closed adapter launch's environment holds no `ANTHROPIC_*`, `CLAUDE_CODE_USE_*`, OAuth token or unit variable outside the allowlist, and holds `AIMOST_ROLE`; the detached launch's environment is the same mapping; a `cmd` entry still gets the whole environment plus `AIMOST_WAKE_*`.
- [ ] One builder (`_detached_env` renamed for both paths) used by `wake_run` for an adapter launch; `wake_run` keeps its `env` parameter for the `cmd` and messenger callers.
- [ ] The shared constant of the courier's strip list, used by the start-up line: one `dispatch.log` line at dispatcher start naming the provider and credential variable names its environment carries (names, never values), silent when there are none.
- [ ] `docs/adapters.md`: the environment of a launch, in one paragraph, and the rule that a provider is the role's settings.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_dispatch.LaunchEnv tests.test_wakecourier -v` — the check must catch:

- a gateway variable in the dispatcher's environment reaching the `claude --bg` argv's process environment.
- the closed path lacking `AIMOST_ROLE` that the detached path has.
- a `cmd` entry losing its environment by accident (it keeps it).
- a start-up line that prints a value.

## 2. A verdict on a resume that died, red first

- [ ] Tests first, red on the shipped code: a `resume` whose cursor did not move and whose adapter says `none` at the end of the window is logged "gone" and counts toward the streak; five in a row alert once (the existing threshold and cooldown); `live` saying `idle`, `busy` or `waiting`, or not answering, leaves the streak alone as today; a cursor that moved ends the streak.
- [ ] In `verify`, the not-read branch of a `resume` launch asks the adapter's `live` once (bounded like every adapter call) and feeds `wake_failed(name, "resume", …)` on `none`.
- [ ] `trace`: the `wake-verdict` record of such a launch says `gone` besides `not-read`.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_dispatch.Policy tests.test_dispatch.WakeAlert tests.test_dispatch.Trace -v` — the check must catch:

- a role whose resumed session is stopped at once never alerting.
- a live, idle role that merely has not read yet being counted as a failure.
- the liveness query failing being counted as a gone session.

## 3. The scope of a hands-off launch, red first

- [ ] Tests first, red on the shipped code: a launch of an adapter with `HANDS_OFF = True` runs under `systemd-run --scope` with neither `MemoryMax` nor `MemorySwapMax`; every other launch keeps `AIMOST_WAKE_MEM`.
- [ ] `HANDS_OFF` read like `MODEL_FLAG` (optional, informational otherwise); `claude` sets it; `wake_run` takes a `capped` flag from the plan.
- [ ] The module docstring's sentence about the scope corrected, `docs/adapters.md` names `HANDS_OFF`.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_dispatch.Scope tests.test_adapters -v` — the check must catch:

- the cap staying on the client of a hands-off launch.
- the cap vanishing from the codex adapter's unit or from a `cmd` entry.

## 4. Close-out

- [ ] Full suite, then the hand-off note to the session tooling is sent by the maintainer.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` and `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines`.
