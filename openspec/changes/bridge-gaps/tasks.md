# Tasks — five delivery gaps closed after other bridges

Groups 1–4 ship alone in any order; groups 5 and 6 ship after the `wake-adapters` implementation is merged (design D10).

## 1. Approval by reaction (red first)

- [ ] Probe on the disposable Mattermost of `tests/integration/`: `GET /posts/{id}` with the role bot's token lists another user's reaction in `metadata.reactions` with `user_id`, `emoji_name` and `create_at`; record the answer in `design.md` D1.
- [ ] Write the failing tests first: `tests/test_confirm.py` (Reaction: owner check mark confirms, cross declines, nothing weaker confirms, text is not a press), `tests/test_edge.py` (test_confirm_press_after_reaction_is_refused), `tests/test_link.py` (Rules.test_reaction_on_a_confirmation_is_not_an_event).
- [ ] `confirm.request`: read `metadata.reactions` in the wait loop; count `white_check_mark` and `x` by an allowed user id (and `--to`) made after the post and before the deadline; the earliest of the press and the counted reactions decides; on a reaction patch the post with `confirm_done` plus "(by reaction)", no attachments, and `props.<prefix>_confirm` with `how: "reaction"`.
- [ ] `edge.handle_action`, kind `confirm`: refuse a press on a post whose props already hold the answer for that id.
- [ ] `link.on_reactions`: no event for a reaction on a post carrying `props.<prefix>_confirm_request`; one thread answer "Only ✅ or the button confirms" for an allowed person's other yes-meaning emoji there, once per confirmation.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_confirm tests.test_edge tests.test_link -v` — the check must catch: a 👍, a `heavy_check_mark`, a reaction on the root, a reaction by an outsider or after the deadline that writes a record; a reaction that does not write the same record as a press; a press that overturns an earlier reaction; a reaction on a confirmation that reaches the inbox as "yes".

## 2. One block per turn, the newest governs (red first)

- [ ] Write the failing tests first: `tests/test_hooks.py` (Block: burst is one block newest governs, later hand-over continues the block, owner governs over a later person, window is capped), `tests/test_inbox.py` (Block: the head line and the "(newest)" marks from `format_event`).
- [ ] The block head in `hooks._format` for two or more people's `message` events or free-text answers; "(newest)" on each sender's newest message; the owner's precedence in the head.
- [ ] The turn record `<marks>/<role>.turn-handed`: written at each hand-over, read for "continues the block handed at HH:MM", removed by `clear_turn_marks`.
- [ ] The coalescing window at PostToolUse: `AIMOST_COALESCE_S` (8) and `AIMOST_COALESCE_MAX_S` (30); Stop never waits.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_hooks tests.test_inbox -v` — the check must catch: a burst handed over in pieces within the window, a head missing on two messages or present on one, a later hand-over in the same turn without "continues", a head carried into the next turn, a person's message presented as governing over the owner's, a Stop that waits, a message held past the cap, and a peer's post handed into an owner's turn.

## 3. ✍️ and ⏳ receipts (red first)

- [ ] Write the failing tests first: `tests/test_hooks.py` (Receipts: mid-turn hand-over is writing hand, waiting post gets hourglass then eyes, held and cli posts get neither), `tests/test_activity.py` (a receipt removed).
- [ ] `activity`: remove the bot's own reaction (`DELETE /users/me/posts/{post}/reactions/{emoji}`), in the background like `react`.
- [ ] The delivery hook: ✍️ instead of 👀 on posts handed over at PostToolUse; ⏳ once per post on unread posts it does not hand over in this turn, recorded in `<marks>/<role>.waiting-rx`, Codex roles included; 👀 at a boundary removes the bot's ⏳.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_hooks tests.test_activity tests.test_link -v` — the check must catch: 👀 on a post handed mid-turn, a ⏳ left after 👀, a second ⏳ on the same post, ⏳ on a post held by the hours or in `cli` mode, and a failing reaction call that breaks the hand-over.

## 4. Tracked waits (red first)

- [ ] Write the failing tests first: `tests/test_post.py` (Waits: flag records, phrase records a wait, two mentions only hint, deadline bounds, `--no-wait`, `--wait-done`, `--open-waits`), `tests/test_waits.py` (Remind: deadline then twice then silence; Close: awaited post closes, new wait replaces; the `wait-due` event).
- [ ] A new `src/aimost/waits.py`: the store `<state>/waits/<role>.jsonl`, record, replace per thread, close, list, due.
- [ ] `cli_post`/`post`: `--awaiting`, `--remind`, `--no-wait`, `--wait-done`, `--open-waits`; the wait phrase on the last non-empty line, built-in patterns plus `<config>/wait-patterns`; exit code 2 out of bounds.
- [ ] `link`: a tick hook for the reminders and the `wait-due` event; the awaited one's post in the thread closes the wait.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_waits tests.test_post tests.test_link -v` — the check must catch: a wait recorded from a phrase with two mentions or the role's own bot, a deadline out of bounds that posts, a third reminder, a reminder after the awaited one posted or after `--wait-done`, two open waits in one thread, and a reminder without the `wait-due` event.

## 5. Told failures — needs `wake-adapters` (red first)

- [ ] Probe a live Claude Code: the turn-failure hook's name (`StopFailure`), its input fields and the error kinds it names; record them in `design.md` D8.
- [ ] Write the failing tests first: `tests/test_dispatch.py` (FailureLine: rate limit is told and closed, permanent class parks the kind, adapter class, a failed post does not stop the pass), `tests/test_hooks.py` (TurnFailure: usage limit in a chat turn, terminal turn is not told).
- [ ] `wake_run`: keep the last 20 stderr lines in memory next to the log; the classifier — exit code, cursor check, the adapter's classification, built-in patterns, else `unknown`.
- [ ] The line: the thread of the newest unread event with a post, from the role's bot or through the relay; one per role and thread per episode, edited on later failures, closed on success; the episode state next to `wake-failures.json`.
- [ ] The park of `usage-limit`, `auth`, `context-full`, `not-found` and `adapter` until a new event, a changed entry, `AIMOST_WAKE_PARK_S` or the named reset.
- [ ] The turn-failure hook body: a chat turn only, the turn's thread from the activity file, the retry statement from the unread count.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_dispatch tests.test_hooks -v` — the check must catch: stderr text in a posted line, a second line in the same thread for one episode, a line not closed by the success, a parked kind attempted before its release, a transient class parked, a terminal turn told in the chat, and a failed post that stops the dispatcher.

## 6. The resume line — needs `wake-adapters` (red first)

- [ ] Probe: a bot patches the header of its direct-message channel with the owner (`PATCH /channels/{id}/patch`), and the server's header length limit; record them in `design.md` D9.
- [ ] Write the failing tests first: `tests/test_adapters.py` (`resume_hint` of `claude` and `codex`, never a bypass flag), `tests/test_link.py` (ResumeHeader: line kept and replaced, channels only by opt-in, removed without a session, too long left untouched).
- [ ] The optional `resume_hint(role)` in the adapter seam and the two bundled adapters.
- [ ] A link tick hook: the managed "▶ resume:" line, written on change only, at most every `AIMOST_RESUME_HEADER_S`; `RESUME_HEADER=dm|channels|off`.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_adapters tests.test_link -v` — the check must catch: a changed byte of the header outside the managed line, a patch when nothing changed, a bypass flag in the line, a channel header written without the opt-in, and a header over the limit that is patched.

## 7. Over the disposable Mattermost, and the spec gates

- [ ] `tests/test_confirm.py` (RealServer, a ✅ by the owner and a 👍 on a real confirmation post) and `tests/test_link.py` (Real, ✍️ and ⏳ on real posts).
- [ ] Spec gates green after each delta is applied.

Verify: `AIMOST_IT=1 python3 -m unittest tests.test_confirm tests.test_link -v` and `AIMOST_IT=0 python3 -m unittest tests.test_glossary tests.test_openspec_shape tests.test_prose_lines -v` — the check must catch: a real ✅ that writes no record, a real 👍 that writes one, a receipt missing on a real post, and a requirement without its `Test:` line.
