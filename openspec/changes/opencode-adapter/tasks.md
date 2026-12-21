# Tasks — opencode-adapter

## 1. The adapter module (red first)

- [x] Write failing tests first: `tests/test_adapters.py` (`OpenCodeApi` loopback stand-in for the service, `OpenCode` cases: interface constants, map first-wins and `role_of` by session id, turn label and `refuse`, guard tool lists, `wake` argv/cwd anchors and model handling, nobody without entry or `--cwd`, missing binary streak, owner flags dropped and logged once, `live` states and no-answer, non-loopback discovery refused, `nudge` body/verdicts/fallback).
- [x] `src/aimost/adapters/opencode.py`: `NAME`, `MODEL_FLAG`, `PROVIDER_ENV`, `WAKE_DETACHED`, `WRITE_TOOLS`, `READ_TOOLS`, `role_of`, `turn_origin`, `refuse`, `note_session`, `find`, `hint`, `live`, `nudge`, `wake`; service discovery and Basic auth over loopback only; `opencode2` by default.
- [x] `src/aimost/adapters/__init__.py`: `opencode` added to `BUNDLED`.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k OpenCode -v` — the check catches a wake without the pinned directory or with `--cwd` leaked into `run`, a proxy-like non-loopback service URL used, a `waiting` session read as idle, a nudge without the wake prompt or with the wrong delivery, and a map that overwrites the role.

## 2. Documents

- [x] `docs/opencode.md` (new): the binary and the service, a role and its session, the wake registry entry, wake/liveness/nudge, the guards' facts and what is not part of the change; `docs/adapters.md`: the `opencode` column of "The bundled adapters, exactly"; `docs/harnesses.md`: bundled note and the V2 target of the opencode column.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k "OpenspecShape or Glossary or ProseLines" -v` and `-k BundledDocs -k GuardFacts`

## 3. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
