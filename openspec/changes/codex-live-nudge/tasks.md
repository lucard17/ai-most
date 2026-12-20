# Tasks — codex-live-nudge

## 1. Liveness and nudge in the codex adapter (red first)

- [x] Write the failing tests first: `tests/test_adapters.py` (CodexAdapter: `live` from the writer lock and the rollout tail, `nudge` through `codex queue` with its `ok`/`target`/`fault` answers), `tests/test_dispatch.py` (CodexWake: a live idle session is nudged through its queue, a live busy one is left alone).
- [x] `src/aimost/adapters/codex.py`: `live`, `nudge`, `WAKE_DETACHED`, `hint` names `--relaunch on`.
- [x] `tests/test_adapters.py`, `tests/test_dispatch.py`: the codex entries carry `relaunch = "on"`; the fire-and-forget floor test uses an adapter without `live`.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p test_adapters.py -v` and `-p test_dispatch.py` — the check must catch: a lock probe that creates the lock file or opens it for writing, a rollout read without the writer lock, a vanished rollout crashing `live`, a fallback ask running `codex queue` twice, a nudge that resumes a closed session, a wake of a closed Codex session past `relaunch`.

## 2. Documents

- [x] `docs/adapters.md`: the bundled `codex` adapter (liveness, nudge, launch, stores read, where the state comes from).
- [x] `docs/codex.md` §5: a session open in the terminal or the app is nudged, not resumed; `--relaunch on`; «Not yet verified» with the live run of 19 December 2026.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p test_adapters.py -k BundledDocs -v` and `python3 -m unittest tests.test_glossary tests.test_openspec_shape` — the check must catch: a documented method missing from the table, a term used without its link, a requirement without its test.

## 3. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
