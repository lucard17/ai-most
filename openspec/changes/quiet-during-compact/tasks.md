# Tasks — quiet-during-compact

## 1. Red tests first

- [x] `tests/test_quiet.py`: a fresh marker of the role is quiet, another role's is not, no directory, an old or broken marker, the path mirroring `aia.state.state_dir`.
- [x] `tests/test_hooks.py` (`QuietWindow`): a quiet session is handed nothing at `PostToolUse` or `Stop` and nothing is acked; `cli` mode is silent at `Stop` too; another role's or an expired marker does not mute.
- [x] `tests/test_dispatch.py` (`Quiet`): a quiet role is not nudged nor resumed, the unread event stays, `wake-skipped` with the reason `quiet`; a closed quiet role gets no owner notice; after the window it wakes as before; another role's or an expired marker silences nothing.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_quiet.py"` and the new classes of `test_hooks.py` and `test_dispatch.py` — red on the old code (no `quiet` module, the dispatcher nudged a quiet role).

## 2. The quiet module and the wiring

- [x] `src/aimost/quiet.py`: `aia_state_dir` (mirrors the engine's state directory), `quiet_dir`, `ttl`, `is_quiet`.
- [x] `src/aimost/hooks.py`: `inbox_hook` passes before the inbox is read when the role is quiet.
- [x] `src/aimost/dispatch.py`: `_one` skips a quiet role with `_skip(box, "quiet")`.
- [x] `tests/helpers.py`: `AIA_STATE_DIR` isolated for every test.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_dispatch.py"` — green.

## 3. Documents

- [x] `docs/glossary.md`: the quiet window entry, defined in `openspec/specs/delivery/spec.md`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` — green.

## 4. The suite and the change gates

- [x] Run the whole offline suite and the OpenSpec shape and prose gates after the documents.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_openspec_shape.py"` — green.
