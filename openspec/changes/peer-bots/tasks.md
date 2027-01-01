# Tasks — peer-bots

## 1. Code and tests

- [x] `src/aimost/link.py`: `trusted_bot(uid)` and the `trusted_bot` mark on the event (`handle_post`, `release_held`).
- [x] `src/aimost/inbox.py`: `trusted_bots()`, `is_peer_trigger`, `write_turn_marks` on the trigger.
- [x] `src/aimost/hooks.py`: `raise_label` on the trigger; the peer line's wording; `src/aimost/cli_inbox.py`: `put-json` keeps the flag.
- [x] Tests: `test_inbox.py` (PeerBots), `test_link.py`, `test_hooks.py` (PeerGuard), `test_forward.py`, `test_reminders.py`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green.

## 2. Documents

- [x] `docs/authority.md` §2 and §3 (landed with the code fix, #339).
- [x] none: no new glossary term — the allowlist is named by its file `<config>/peer-bots`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` — green.

## 3. The canon

- [x] Authority spec deltas: a peer-started turn (trusted bot), a Codex turn carries its source (no raise).
- [x] Delivery spec delta: urgent mid-turn (the peer line, a trusted bot's post is not read-only).
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_openspec_shape.py"` — green.
