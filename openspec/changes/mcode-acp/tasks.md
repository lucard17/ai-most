# Tasks — mcode-acp

## 1. The worker and its launch (red first)

- [x] Write the failing tests first: `tests/test_mcode_acp.py` (a fake `mcode` on `AIMOST_MCODE_BIN` logs every request: the worker sends `initialize`, `session/load` with the mapped session, `permissionMode` `default`, the entry's model, the wake text; a failed load or config option ends the run; a held lock keeps a second worker off and makes `live` answer `busy`); `tests/test_adapters.py` (the `mcode` wake command is the worker); `tests/test_dispatch.py` (`WAKE_DETACHED` launches detached, `.woke` `resume`, the cursor verdict feeds the streak).
- [x] `src/aimost/mcode_acp.py` (`run`, the protocol client, the lock, the log and the marker) and `src/aimost/cli_mcode_acp.py` (`aimost mcode-acp run <role> --unread N`).
- [x] `src/aimost/adapters/mcode.py`: `WAKE_DETACHED = True`, `wake` builds the worker command, `live` answers `busy` while a worker holds the lock.
- [x] `src/aimost/adapters/__init__.py` (`Plan.detached`, `fire_and_forget`, `feed_streak`) and `src/aimost/dispatch.py` (the detached branch for a liveness launch, the `resume` mode).

Verify: `PYTHONPATH=tests AIMOST_IT=0 python3 -m unittest tests.test_mcode_acp tests.test_adapters tests.test_dispatch -v` — the check must catch: a wake still calling `mcode exec`, a worker that creates a new session, a mode change that fails silently, a blocking launch.

## 2. The permission card (red first)

- [x] Write the failing tests first: `tests/test_mcode_acp.py` (the options as buttons and an answer mapped to `optionId`; decline, free text and the timeout as `cancelled`; the card cancelled at the timeout; the answer event consumed only when alone; a question of `mcode`; a card that cannot be posted; where the card goes); `tests/test_inbox.py` (`ack_one` moves the cursor over one event only when it is the only visible unread one).
- [x] `src/aimost/mcode_acp.py`: the card spec (`_headline`, `_describe`, `_button_options`), the answer wait and match, `handle_request`, `_eat`.
- [x] `src/aimost/inbox.py`: `Inbox.ack_one(line, reader="service")`.

Verify: `PYTHONPATH=tests AIMOST_IT=0 python3 -m unittest tests.test_mcode_acp tests.test_inbox -v` — the check must catch: a label answered as another option, a free-text answer passed as an option, the answer eaten beside other unread events, an unanswered card left open.

## 3. Documents

- [x] `docs/mcode.md`: §4 (the woken run is Ask, cards are in §8), §5 (the worker resumes with `mcode acp`), §6 (no window: the ACP worker), §8 "Permission requests of a woken turn" (the card, addressees, timeout, the lock and the log, the settings).
- [x] `docs/adapters.md`: the `WAKE_DETACHED` row of the interface, the `mcode` description and `wake`/`live` cells.

Verify: `python3 -m unittest tests.test_adapters tests.test_glossary tests.test_openspec_shape tests.test_prose_lines -v` — the check must catch: a glossary term used without its link, a requirement without its tests, a stale adapter table.

## 4. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — all green.
