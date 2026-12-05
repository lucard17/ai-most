# Tasks — the bridge trusts only what the chat server attests

## 1. Read what the live system does (no code)
- [ ] Read the author of a command post and of a press on a live installation; read whether the edge account may post into the owner's direct message with a role's bot; answer Q1–Q3 and Q6.
- Verify: `AIMOST_IT=1 python3 -m unittest tests.test_edge_it -v` — the author of a command post and a press is printed by a probe added to the test; the answers are written into the design.

## 2. Red tests first
- [ ] `tests/test_link.py`: a command post authored by any bot (an own bot, another bot) with a valid signature and `caller` the owner is not run, is marked done and leaves a `not-routed` record `command-not-from-edge`; one authored by the edge account still runs (`bridge` and `session` kinds).
- [ ] `tests/test_confirm.py`: `request` does not return on a bot-patched `aimost_confirm` naming the owner; it returns on the edge's record naming an allowed user; a typed `yes` or a reaction does not confirm (a button is required), and a `yes` in a thread for another question counts for nothing.
- [ ] `tests/test_waiting.py`: an answer in a bot-patched `aimost_answers` does not reach the inbox; the edge's record does; the owner's typed answer and ✅ reaction do.
- [ ] `tests/test_confirm.py`: `spend` refuses a hand-written mark (no record, a record by a bot, a record of another confirmation, an old record, a server that does not answer) and accepts a mark with a good record once.
- [ ] `tests/test_confirm.py`: `spend` takes `merges` and `commands` from the attested record; a marks file that lists more is not believed; a record whose text hash differs from the post's text, or a press on a post whose author is not the bot of that role, is refused.
- [ ] `tests/test_confirm.py`: a spent record stays spent when the marks file is set back to `used: false` (the consumed-id, Q9).
- [ ] `tests/test_waiting.py`: `aimost_waiting_drop`, `aimost_waiting_snooze`, `aimost_discuss` written by a bot do nothing; the edge's records do.
- [ ] `tests/test_link.py`: a bot-patched property does not reset the loop guard (`owner_touched`).
- [ ] `tests/test_edge.py`: a press leaves the edge-authored record with the pressing user's id taken from the callback; a press by a non-addressee leaves none.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_link tests.test_confirm tests.test_waiting tests.test_edge -v` — the new cases fail on the current code, the existing ones stay green.

## 3. The edge records the press as an attested post
- [ ] The edge writes the press record as a reply of the edge account (design D2) next to the properties it already writes, carrying the text hash, `merges`, `commands` and the role, read from the server at press time; it refuses a press on a post whose author is not the bot of that role.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_edge -v` — green.

## 4. The bridge reads only attested presses
- [ ] One helper returns the attested presses of a post; `confirm.request`, `waiting.on_answers`, the readers in `link.py`, `prefixsuggest`, `looparb`, the loop guard and the plugin grants use it (design D3).
- [ ] `on_command` accepts only the edge account's posts; the edge account's id is a connection setting (Q1).
- [ ] The mark carries the record id; `spend` checks it online, takes `merges` and `commands` from the record and records consumption outside the marks file (design D5, Q9).
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_link tests.test_confirm tests.test_waiting tests.test_hooks -v` — green.

## 5. Documents
- [ ] `SECURITY.md`, the glossary terms, the two backlog lines (written with this proposal).
- [ ] At archive the deltas move into the canon; the version note names the open confirmations of Q7.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.

## 6. Whole suite
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green (two known flaky tests: rerun once).
