# Tasks — continued-in-routing

## 1. Red tests first

- [x] `tests/test_adapters.py` (ContinuedIn): a live row continued in a live session is marked `superseded_in` and `live()` reads the current session; a target that is not live leaves the row unmarked; `find` follows the chain when both are closed and through a longer chain, keeps the found session on a cycle or a broken link; the last record in the tail decides, a record outside the tail is not read, the tail is read again after the transcript grows.
- [x] `tests/test_dispatch.py` (ContinuedIn): a superseded live row is not ambiguous and the current session is nudged; a closed role resumes the latest session of the chain; a continuation that is not live keeps two live sessions ambiguous as before.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_adapters.py" -k ContinuedIn` and the same for `test_dispatch.py` — red on the old code.

## 2. The tail reader, the adapter and the dispatcher

- [x] `src/aimost/claude_store.py`: `CONTINUED_TAIL` (64 KiB), `continued_in(path)` reading only the tail and caching by path, size and modification time; `forget()` drops the cache too.
- [x] `src/aimost/adapters/claude.py`: `_mark_superseded` marks live rows whose `continued-in` target is live; `agents()` applies it to copies of the snapshot; `sessions()` carries `superseded_in` on the row; `live()` reads the current row; `find()` follows the chain with cycle and broken-link fallback.
- [x] `src/aimost/dispatch.py` (`live` drops `superseded_in` rows) and `src/aimost/adapters/__init__.py` (`sessions_of` drops `superseded_in` rows).
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_adapters.py"` and `-p "test_dispatch.py"` — green.

## 3. Documents

- [x] `docs/adapters.md`: the `sessions()` interface row names `superseded_in`; the `claude` rows for stores read, `find`, `live` and `sessions()` describe the tail read, the mark and the chain.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` and `-p "test_adapters.py" -k BundledDocs` — green.

## 4. The suite and the change gates

- [x] Run the whole offline suite and the OpenSpec shape and prose gates after the documents.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_openspec_shape.py"` — green.

## 5. Review follow-up on the draft pull request

- [x] `claude_store._note_continued`: an index that read only appended bytes after a restart or `forget()` caches nothing when it knows no earlier record; `continued_in()` reads the tail instead.
  Regression test `ContinuedIn.test_the_tail_survives_forget_and_an_append`.
- [x] Nudge target: `claude` addresses the one current live session by its peer socket (`uds:<socket>` from `messagingSocketPath` in the session registry) and falls back to the role's name; `wakecourier._valid` accepts a `uds:` target.
  Tests `ContinuedIn.test_the_nudge_targets_the_current_sessions_socket`, `test_the_courier_addresses_the_current_sessions_socket`, `test_without_a_registry_socket_the_role_name_is_the_target`.
- [x] `_mark_superseded`: only a live target of the same name whose chain ends at a live session of the role is marked; a cycle marks nothing and stays ambiguous.
  Tests `ContinuedIn.test_a_target_of_another_name_is_not_marked`, `test_a_cycle_marks_nothing`, dispatch `test_a_cycle_of_continuations_marks_nothing_and_stays_ambiguous`.
- [x] `find`: stops when the target's latest title is not the role's name; `title_since` parses a line for both markers in one pass.
  Tests `ContinuedIn.test_find_stops_at_a_session_of_another_name`, `test_find_stops_when_a_later_link_has_another_name`, `test_a_continued_in_record_that_mentions_a_custom_title_is_still_read`.
- [x] The marked snapshot is cached with the `agents()` snapshot instead of recomputed on every call.
- [x] Documents, design and delta updated for the target address, same-name and cycle rules, the title check and the restart cache.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; `test_openspec_shape.py`, `test_glossary.py`, `test_prose_lines.py` — green.

## 6. Second review follow-up

- [x] `claude_store.messaging_socket`: skip a registry record whose pid is dead or whose `procStart` does not match `/proc/<pid>/stat`, take the newest `updatedAt` among the live ones.
  Tests `ContinuedIn.test_a_dead_registry_record_does_not_supply_the_socket`, `ContinuedIn.test_the_newest_live_record_wins_and_a_reused_pid_is_skipped`.
- [x] `wakecourier._valid`: a `uds:` address is accepted only over a safe path alphabet — no quotes, semicolons or whitespace.
  Test `tests/test_wakecourier.py` (Script.test_a_uds_address_is_a_target_and_quotes_are_refused).
- [x] Live check on an ephemeral Claude Code session: the courier's `claude -p` `SendMessage` to its `uds:<socket>` returned `ok` and the wake line is in the session's transcript (logged in the report to mp-harness).
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; `test_openspec_shape.py`, `test_glossary.py`, `test_prose_lines.py` — green.
