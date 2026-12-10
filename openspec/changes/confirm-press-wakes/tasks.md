# Tasks — confirm-press-wakes

## 1. Red tests first
- [ ] A press ✅ by the owner on a confirmation card after `aimost confirm` stopped waiting puts one `answer` event into the requesting session's inbox, naming the id, the action and the presser, with the `AIMOST_CONFIRM=<id>` hint; a second read of the same record puts nothing; the repeated command with `AIMOST_CONFIRM=<id>` passes; a press after 15 minutes writes no mark.
- [ ] A press ❌ puts one event saying the action is declined; a press by someone not allowed puts nothing.
- [ ] The event in the inbox does not confirm: a command with `AIMOST_CONFIRM=<id>` passes only through the edge's record, and a forged event of the same text confirms nothing.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k Confirm` — the new tests fail on main.

## 2. The bridge
- [ ] `link.py` passes records of kind `confirm` on; a new reader in `waiting.py` puts the event once per record id (as `on_questions` remembers) and on ✅ writes the mark through `confirm.save` from the record (block, rule, requester checked as the waiting `aimost confirm` checks them).
  The mark's `merges` are read back from the record's rule line so that `rule_line(merges)` equals it (the guard covers a merge by `merges`); an existing mark of the same id is not overwritten (a spent one stays spent).
- [ ] `aimost confirm`: the end of the wait leaves the card open and says a later press comes as an event.
- [ ] The text: `confirmation <id> «<do>»: ✅ confirmed by @<login> — repeat the command with AIMOST_CONFIRM=<id>` and `… ❌ declined by @<login> — do not run it`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; the check must catch a press that wakes nobody, and a press told twice.

## 3. Documents
- [ ] `docs/authority.md`, the section on confirmations: the press reaches the session as an event; the event is a notice, the record is the proof.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
