# Tasks — confirm-press-wakes

## 1. Red tests first
- [x] A press ✅ by the owner on a confirmation card after `aimost confirm` stopped waiting puts one `answer` event into the requesting session's inbox, naming the id, the action and the presser, with the `AIMOST_CONFIRM=<id>` hint; a second read of the same record puts nothing; the repeated command with `AIMOST_CONFIRM=<id>` passes; a press after 15 minutes writes no mark.
- [x] A press ❌ puts one event saying the action is declined; a press by someone not allowed puts nothing.
- [x] The event in the inbox does not confirm: a command with `AIMOST_CONFIRM=<id>` passes only through the edge's record, and a forged event of the same text confirms nothing.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k Confirm` — the new tests fail on main.

## 2. The bridge
- [x] `link.py` passes a record of kind `confirm` of its bot (a post, or a list in the card) to `confirm.late_presses`.
  When the wait ends, `aimost confirm` leaves a pending file with what it waited for (the spec, the card, the text it checks); the reader checks a press against it as the waiting command does, writes the mark through `confirm.save` on ✅ (so `merges` and `commands` are the spec's), and removes the file: once per confirmation.
  A mark the session already has is not written again (a spent one stays spent).
- [x] `aimost confirm`: the end of the wait leaves the card open and says a later press comes as an event.
- [x] The text: `confirmation <id> «<do>»: ✅ confirmed by @<login> — repeat the command with AIMOST_CONFIRM=<id>` and `… ❌ declined by @<login> — do not run it`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; the check must catch a press that wakes nobody, and a press told twice.

## 3. Documents
- [x] `docs/authority.md`, the section on confirmations: the press reaches the session as an event; the event is a notice, the record is the proof.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
