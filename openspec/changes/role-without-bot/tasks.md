# Tasks — role-without-bot

## 1. Red tests first
- [x] `tests/test_gateway.py`: a read rule allows a GET through the gateway bot and the assertion headers; no rule, another role, another path, a write method and a missing gateway setting are refused before the network; a role with its own bot uses its own token.
- [x] `tests/test_gateway.py`: the matching and pieces of `api-read`, the signed string and its headers, the key never printed, one audit line per call and none with secrets, a thread of the role's own dialogs read through the gateway.
- [x] `tests/test_gateway.py`: the identity — a bare `AIMOST_ROLE`, another session's id and a stale session map entry refuse; a recorded session passes.
- [x] `tests/test_setup.py`: a malformed line and an unreadable `api-read` are named; `tests/test_connection_command.py`: `API_GATEWAY` is shown, `API_GATEWAY_KEY` is hidden and set only with `--from`.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_gateway.py"` — red on the old code.

## 2. The gateway core
- [x] `src/aimost/gateway.py`: the read rules of `api-read`, the identity check (session id, transcript title, session map), the assertion headers and HMAC, the audit line in `<state>/api-gateway.jsonl`.
- [x] `src/aimost/cli_api.py`: the gateway branch for a role without a bot on `GET`; every other method and every refusal stays exit 3; the role with a bot is unchanged.
- [x] `src/aimost/cli_thread.py`: a thread of the role's own dialogs read through the gateway bot; another thread refused.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_gateway.py"` and the same with `-p "test_api.py"` — green.

## 3. Connection keys and the check
- [x] `src/aimost/connections.py`: `API_GATEWAY` in the shown keys, `API_GATEWAY_KEY` in the known hidden keys; `src/aimost/cli_connection.py` reads the same lists.
- [x] `src/aimost/firstrun.py`: `aimost setup --check` names a malformed `api-read` line, an unreadable `api-read`, and a gateway bot without a token.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_setup.py"` and `-p "test_connection_command.py"` — green.

## 4. Documents
- [x] `docs/gateway.md`: the gateway bot and its key, the read rules with examples, the identity check and its limits, the audit line, the plugin contract; what stage 1 does not do.
- [x] `docs/authority.md`: a role without a bot reads through the gateway; the role comes from a recorded session, not from `AIMOST_ROLE`.
- [x] `README.md`: one line about the read gateway with the link.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary` — green.

## 5. The suite and the change gates
- [x] Run the whole offline suite and the OpenSpec shape and prose gates.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests` — green.
