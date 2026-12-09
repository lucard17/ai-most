# Tasks — five delivery gaps closed after other bridges

The groups ship alone, in any order (design D7).

## 1. One block per turn, the newest governs (red first)

- [ ] Write the failing tests first: `tests/test_hooks.py` (Block: burst is one block newest governs, later hand-over continues the block, owner governs over a later person, window is capped), `tests/test_inbox.py` (Block: the head line and the "(newest)" marks from `format_event`).
- [ ] The block head in `hooks._format` for two or more people's `message` events or free-text answers; "(newest)" on each sender's newest message; the owner's precedence in the head.
- [ ] The turn record `<marks>/<role>.turn-handed`: written at each hand-over, read for "continues the block handed at HH:MM", removed by `clear_turn_marks`.
- [ ] The coalescing window at PostToolUse: `AIMOST_COALESCE_S` (4) and `AIMOST_COALESCE_MAX_S` (20), read from the environment; Stop never waits.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_hooks tests.test_inbox -v` — the check must catch: a burst handed over in pieces within the window, a head missing on two messages or present on one, a later hand-over in the same turn without "continues", a head carried into the next turn, a person's message presented as governing over the owner's, a Stop that waits, a message held past the cap, and a peer's post handed into an owner's turn.

## 2. ✍️ and ⏳ receipts (red first)

- [ ] Write the failing tests first: `tests/test_hooks.py` (Receipts: mid-turn hand-over is writing hand, waiting post gets hourglass then eyes, held and cli posts get neither), `tests/test_activity.py` (a receipt removed).
- [ ] `activity`: remove the bot's own reaction (`DELETE /users/me/posts/{post}/reactions/{emoji}`), in the background like `react`.
- [ ] The delivery hook: ✍️ instead of 👀 on posts handed over at PostToolUse; ⏳ once per post on unread posts it does not hand over in this turn, recorded in `<marks>/<role>.waiting-rx`, Codex roles in a turn their owner's prompt started included; 👀 at a boundary removes the bot's ⏳.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_hooks tests.test_activity tests.test_link -v` — the check must catch: 👀 on a post handed mid-turn, a ⏳ left after 👀, a second ⏳ on the same post, ⏳ on a post held by the hours or in `cli` mode, and a failing reaction call that breaks the hand-over.

## 3. Tracked waits (red first)

- [ ] Write the failing tests first: `tests/test_post.py` (Waits: flag records, phrase records a wait, two mentions only hint, `--remind` bounds, `--no-wait`, `--wait-done`, `--open-waits`), `tests/test_waits.py` (Remind: the schedule grows, the owner from the third, silence after the maximum age; Close: awaited post closes, new wait replaces; the `wait-due` event).
- [ ] A new `src/aimost/waits.py`: the store `<state>/waits/<role>.jsonl`, record, replace per thread, close, list, due.
- [ ] `cli_post`/`post`: `--awaiting`, `--remind`, `--no-wait`, `--wait-done`, `--open-waits`; the wait phrase on the last non-empty line, built-in patterns plus `<config>/wait-patterns`; exit code 2 out of bounds.
- [ ] `link`: a tick hook for the reminders and the `wait-due` event; the awaited one's post in the thread closes the wait.
- [ ] `waiting`: a wait on the owner is a line in the section "Waits" of "Waiting for you", gone when the wait closes.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_waits tests.test_post tests.test_link -v` — the check must catch: a wait recorded from a phrase with two mentions or the role's own bot, a `--remind` out of bounds that posts, a reminder off the schedule or after the maximum age, the owner mentioned before the third, a reminder after the awaited one posted or after `--wait-done`, two open waits in one thread, and a reminder without the `wait-due` event.

## 4. Told failures (red first)

- [ ] Probe a live Claude Code: the turn-failure hook's name (`StopFailure`), its input fields and the error kinds it names; record them in `design.md` D5.
- [ ] Write the failing tests first: `tests/test_dispatch.py` (FailureLine: not-read is told and closed, permanent class parks the kind, adapter class, a failed post does not stop the pass), `tests/test_hooks.py` (TurnFailure: usage limit in a woken turn, terminal turn is not told).
- [ ] The launch classifier: exit code, the adapter's classification, built-in patterns over the last `AIMOST_WAKE_STDERR_LINES` (20) lines of the launch's stderr kept next to the log, the cursor verdict (`not-read`), else `unknown`.
- [ ] The line: the thread of the newest unread event with a post, from the role's bot or through the relay; one per role and thread per episode, edited on later failures, closed on success; the episode state next to `wake-failures.json`.
- [ ] `AIMOST_FAILURE_DETAIL=class|line|dm` (default `class`): the masker of tokens and paths for `line` and `dm`.
- [ ] The park of `usage-limit`, `auth`, `context-full`, `not-found` and `adapter` until a new event, a changed entry, `AIMOST_WAKE_PARK_S` or the named reset.
- [ ] The turn-failure hook body: a chat turn or a woken one, never a terminal turn; the thread from the activity file or the wake record; the retry statement from the unread count.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_dispatch tests.test_hooks -v` — the check must catch: stderr text in a posted line under the default `class`, an unmasked token under `line` or `dm`, error text in the thread under `dm`, a second line in the same thread for one episode, a line not closed by the success, a parked kind attempted before its release, a transient class parked, a terminal turn told in the chat, and a failed post that stops the dispatcher.

## 5. The resume line (red first)

- [ ] Probe: a bot patches the header of its direct-message channel with the owner (`PATCH /channels/{id}/patch`), and the server's header length limit; record them in `design.md` D6.
- [ ] Write the failing tests first: `tests/test_adapters.py` (`resume_hint` of `claude` and `codex`: the wake flags under `AIMOST_RESUME_FLAGS=on`, none under `off`, never a bypass flag), `tests/test_link.py` (ResumeHeader: line kept and replaced, channels only by opt-in, removed without a session, too long left untouched).
- [ ] The optional `resume_hint(role)` in the adapter seam and the two bundled adapters.
- [ ] A link tick hook: the managed "▶ resume:" line, written on change only, at most every `AIMOST_RESUME_HEADER_S`; `RESUME_HEADER=dm|channels|off`.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_adapters tests.test_link -v` — the check must catch: a changed byte of the header outside the managed line, a patch when nothing changed, a bypass flag in the line, a channel header written without the opt-in, and a header over the limit that is patched.

## 6. Over the disposable Mattermost, and the spec gates

- [ ] `tests/test_link.py` (Real, ✍️ and ⏳ on real posts).
- [ ] Spec gates green after each delta is applied.

Verify: `AIMOST_IT=1 python3 -m unittest tests.test_link -v` and `AIMOST_IT=0 python3 -m unittest tests.test_glossary tests.test_openspec_shape tests.test_prose_lines -v` — the check must catch: a receipt missing on a real post, and a requirement without its `Test:` line.

## 7. Documents

- [ ] `docs/harnesses.md`: the one block, the ✍️ and ⏳ receipts and the Codex owner's turn; the resume line next to each adapter.
- [ ] `README.md`: the link line's receipts gain ✍️ and ⏳; tracked waits among the features.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
