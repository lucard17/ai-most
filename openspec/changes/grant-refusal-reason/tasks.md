# Tasks — grant-refusal-reason

## 1. Red tests first

- [x] `tests/test_hooks.py`: a reason printed (NoGrant and grant_refusal, CLI mode and a peer turn too, the confirmation prefix included), no reason keeps the text, the registry names the plugin.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_hooks.py" -k reason` — red on the old code.

## 2. Code

- [x] `src/aimost/confirm.py`, `src/aimost/plugins.py`, `src/aimost/hooks.py` (`confirm_guard`, `peer_guard`).
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_hooks.py"` — green.

## 3. Documents

- [x] `docs/authority.md`: a line on a plugin's reason.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` — green.

## 4. The suite and the change gates

- [x] Run the whole offline suite and the OpenSpec shape gate.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests` — green.
