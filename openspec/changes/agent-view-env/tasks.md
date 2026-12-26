# Tasks — agent-view-env

## 1. Red tests first

- [x] `tests/test_agent_view_env.py` (AgentViewEnv): `clean_env`, the courier launch, the agents list and the version query go without the variable; `tests/test_dispatch.py` (LaunchEnv): a closed launch drops it.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_agent_view_env.py"` — red on the old code.

## 2. Code

- [x] `src/aimost/adapters/claude.py`: the variable in `DROP_ENV`, `clean_env`, the version query; `src/aimost/claude_store.py`: the agents list.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_agent_view_env.py"` — green.

## 3. Documents

- [x] `docs/adapters.md`: the variable among the ones the `claude` adapter never passes, and why.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` — green.

## 4. The suite and the change gates

- [x] Run the whole offline suite and the OpenSpec shape gate.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests` — green.
