# Tasks — claude-launch-env-drop

## 1. An adapter names the variables its launches never get (red first)

- [x] Write failing tests first: `tests/test_dispatch.py` (`LaunchEnv.test_the_claude_adapter_drops_the_dispatchers_proxy`, `LaunchEnv.test_the_drop_is_the_adapters_own_and_holds_under_a_keep_list`, `LaunchEnv.test_a_shadowing_claude_adapter_without_drop_env_keeps_the_proxy`, `LaunchEnv.test_an_adapter_that_fails_to_load_drops_nothing`, `Courier.test_the_courier_and_the_model_messenger_drop_the_dispatchers_proxy`), `tests/test_wakecourier.py` (`Start.test_the_launch_environment_drops_the_proxy_the_claude_adapter_names`).
- [x] `src/aimost/dispatch.py`: `_adapter_drop_env(name, known)` reads the role adapter's `DROP_ENV`; `launch_env` drops matching names (either case) in both rules after the provider rule; its docstring names the rule.
- [x] `src/aimost/adapters/claude.py`: `DROP_ENV = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY")`; `_model_nudge` drops them.
  `src/aimost/wakecourier.py`: imports `DROP_ENV` from the bundled `claude` adapter and `launch_env` drops them.
- [x] `tests/fakes.py`, `tests/test_dispatch.py`: the fake `claude -p` logs proxy variables to `penv`; proxy variables are isolated in the fake session environment.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k LaunchEnv -k Courier -k test_wakecourier -v` — the check catches a proxy passed to a `claude` role in either rule or restored by a keep list, a proxy taken from a `codex` role, and a proxy inherited by the courier or the model messenger.

## 2. Documents

- [x] `docs/adapters.md`: the interface table row `DROP_ENV`; both launch-environment rules and the paragraph on the adapter's own list; the proxy example.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k "OpenspecShape or Glossary or ProseLines" -v`

## 3. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
