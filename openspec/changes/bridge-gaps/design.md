# Design: four delivery gaps closed after other bridges

## Prior art

- uranix/claude-mattermost-bridge (MIT, HEAD `55f88b0`): approvals by reaction ✅ / ❌ / ⏩ (not taken: here a confirmation counts only through the *[edge](../../../docs/glossary.md#edge)*'s record of a press); receipts :eyes: "started the turn" and :writing_hand: "entered the running turn"; a cost line under a reply; the reaction :no_entry_sign: that interrupts a turn.
- tijszwinkels/mattermost-agent-bridge (MIT, HEAD `583cdbe`) with tijszwinkels/agent-harness (MIT, HEAD `6683a0e`): posts held during a turn and handed over as one turn with the head "[N posts arrived while you were working — the newest governs]", kept across restarts in `held_posts.json` (README, "Messages that arrive while the agent is working"); the end-of-turn directive `<state kind="awaiting" on="…" note="…" nag="45m"/>` stripped from the post, with a "⏰ *bridge* nag" after the deadline and an operator mention at twice it, bounds 15 min to 4 h; a turn failure that names the backend, the class (quota, rate limit, auth, context overflow) and that no retry follows, with one masked stderr line (`backend_errors.py`, `redaction.py`); the resume command in the channel purpose (`src/mm_bridge/resume_header.py:27-40`, `config.py:165-182`).

What is taken is the user-facing behaviour; the mechanics follow this repo's shape — sessions post themselves through the CLI, the delivery hook hands events over mid-turn, the *[bridge](../../../docs/glossary.md#bridge)* delivers, the dispatcher wakes, and nothing bypasses permissions.

## Decisions

Every number below — a window, a cap, a deadline, a bound, a period, a count — is a setting of the *bridge*'s environment with the default named next to it; none is fixed in code (the maintainer, 09.12).

### D1. The block and "the newest governs"

Every hand-over (PostToolUse, Stop, the Codex UserPromptSubmit, `aimost inbox unread --ack`) that carries two or more `message` events, or free-text answers, of people opens with one line that names their number, the rule "where they conflict, the newest governs", and that the *[owner](../../../docs/glossary.md#owner)*'s word governs over anyone else's: "N messages arrived while you were working — where they conflict, the newest governs; the *owner*'s word governs over anyone else's."
Inside the block the order stays the arrival order; the newest message of each sender is marked "(newest)".
A later hand-over in the same turn opens with "continues the block handed at HH:MM", read from a turn record `<marks>/<role>.turn-handed` (times and threads of this turn's hand-overs), removed with the other turn marks at the end of the turn.
Button answers stay outside the rule: each answers its own question.
Rejected: holding every post until the end of the turn, as agent-harness does — it gives up the mid-turn hand-over Claude Code supports.
Rejected: the *bridge* dropping an older message it judges overridden — conflict is a judgement of content, which the session makes, not the *bridge*.

### D2. The coalescing window

At PostToolUse the hook hands over nothing while the newest unread `message` is younger than `AIMOST_COALESCE_S` (4 s) and the oldest unread is younger than `AIMOST_COALESCE_MAX_S` (20 s); the next tool call or the end of the turn hands them over together.
Stop never waits: the end of a turn hands over what is there.
The inbox is one cursor, so the window holds the whole batch, button answers included; the delay is bounded by the cap.

### D3. Receipts — who puts which, and when

📬, ⌨️, 🌙 and ⚠️ stay as they are, put by the *bridge* at delivery.
✍️ (`writing_hand`) is put by the delivery hook on each post it hands over at PostToolUse — the post entered the running turn; such a post gets no 👀.
⏳ (`hourglass_flowing_sand`) is put by the delivery hook at PostToolUse on each unread post it does not hand over in this turn — a kind outside the urgent kinds, a peer's post in an *owner*'s turn, a post to a Codex role during a turn the *owner*'s own prompt started (its events wait for that turn's `Stop`) — once per post, recorded in `<marks>/<role>.waiting-rx`.
👀 is put as today on a post read at a turn's boundary (the end of the turn, a wake, `/inbox`), and the *bot*'s ⏳ on it is removed.
Only the hook knows that a turn is running at the moment; the *bridge*'s own view (`claude agents`, the activity file) lags and covers chat turns only.

### D4. Tracked waits — the flag, and the phrase

`aimost post --awaiting <who> [--remind <duration>]` records a wait in `<state>/waits/<role>.jsonl`: id, role, who (a login of a *[person](../../../docs/glossary.md#person)* or a *bot*, or `owner`), connection, channel, thread, the post, the post's last line as the note, the time and the deadline.
The reminders follow growing pauses, `AIMOST_WAIT_REMINDERS` (`15m,30m,2h`), then every `AIMOST_WAIT_REPEAT` (24 h), until the wait is `AIMOST_WAIT_MAX_AGE` (7 days) old; `--remind` replaces the first pause (the maintainer, 09.12); one open wait per role and thread, a new one replaces it.
A post without `--awaiting` whose last non-empty line matches a wait phrase (built-in English patterns such as "waiting for", "waiting on", "I'll wait", plus `<config>/wait-patterns`) and mentions exactly one `@login` other than the role's own *bot* records the wait by itself, and the CLI's output says so with the command to close it; `--no-wait` skips that; a phrase with no mention or with several prints a hint and records nothing.
The *bridge*'s tick reminds at each point of the schedule: a post in the thread mentioning the awaited one, and a `wait-due` event in the role's inbox; from the reminder `AIMOST_WAIT_OWNER_FROM` (3) on, the post also mentions the *owner*; past the maximum age nothing more, the wait stays open in `aimost post --open-waits`.
A wait on the *owner* is also one line in "Waiting for you", in its own section "Waits", until the wait closes (the maintainer, 09.12).
The wait closes on the awaited one's post in the thread after the wait began, on `aimost post --wait-done <id|thread>`, or on a new wait in the same thread.
Rejected: a directive in the post text stripped by the *bridge*, as agent-harness does — sessions post through the CLI here, a flag is its native form, and a directive that fails to be stripped lands in the chat.
Rejected: reading the wait from the transcript at Stop — the transcript is harness-specific.

### D5. The failure line — classes, retry, place

The class is one of a closed list: `usage-limit`, `rate-limit`, `auth`, `context-full`, `not-found`, `timeout`, `not-read`, `adapter`, `unknown`.
A wake is a launch in the background (`claude --bg`, or the *adapter*'s own command), so the launch tells only what fails before the turn starts: the class comes from the launch's exit code (124 `timeout`, 127 `not-found`), the *adapter*'s own classification where it offers one (`adapter` for a wake it could not build), then built-in patterns over the last `AIMOST_WAKE_STDERR_LINES` (20) lines of the launch's stderr kept next to the log (`auth`, `rate-limit`); a launch whose turn read nothing is `not-read` by the cursor verdict the dispatcher already keeps; anything else is `unknown`.
What kills the turn inside the session — a usage limit, a full context — the launch never sees: the session's own turn-failure hook tells it (below) and names the class the harness reports.
The retry statement is what the dispatcher will do: `rate-limit`, `timeout`, `not-read` and `unknown` — the time of the next attempt by the existing rules; `usage-limit`, `auth`, `context-full`, `not-found` and `adapter` — "no retry until <the fix>": the dispatcher parks that kind for the role until a new event arrives, the role's wake entry changes, `AIMOST_WAKE_PARK_S` (3600 s) pass, or a reset time the harness named passes.
Rejected: retrying every class and saying so — launches that cannot succeed, and a line that tells the person nothing (the maintainer chose the park, 09.12).
The line goes into the thread of the newest unread event that has a post, from the role's *[bot](../../../docs/glossary.md#bot)*, or into the *owner*'s direct message through the relay when the role has no *bot*; one line per role and thread per episode, edited by later failures (attempts, next time) and closed by "✅ <role> woke at HH:MM".
How much of the error reaches the chat is the setting `AIMOST_FAILURE_DETAIL`: `class` by default — no stderr text, masked or not, the log keeps it; `line` adds one masked line in the thread; `dm` keeps the thread to the class and sends the masked line to the *owner*'s direct message (the maintainer, 09.12).
A turn that ends on an error is told the same way when the harness reports it — for Claude Code the `StopFailure` hook, whose name and input fields the first task of its group probes — for a chat turn and for a turn a wake started (the activity file and the wake record name the thread), never for a turn the *owner* typed in the terminal; the retry statement then says whether unread events remain for the dispatcher to wake the role again.
The *owner*'s streak alert of the canon stays as it is.

### D6. The resume line

The *[adapter](../../../docs/glossary.md#adapter)* offers an optional `resume_hint(role)` returning the argv and the directory of the command that continues the role's session in a terminal, or nothing; `claude` gives `claude --resume <session id>` in the session's directory, `codex` gives `codex resume <id>` in the session's directory.
With `AIMOST_RESUME_FLAGS=on` (the default) the line carries the role's wake flags — the model, the provider's settings, `AIMOST_WAKE_ARGS` — so the terminal resumes on the same model and provider; `off` leaves the bare resume command; a permission bypass flag is dropped in either case (the maintainer, 09.12).
The *bridge*'s tick keeps one line starting "▶ resume:" in the header of the direct-message channel between the *owner* and the role's *bot*, replacing only that line and only on change, at most every `AIMOST_RESUME_HEADER_S` (600 s); the line is removed when the *adapter* names no session; a header that would pass the server's length limit is left untouched and the log says so.
`RESUME_HEADER=dm|channels|off` on the connection, default `dm`; `channels` adds the channels the role owns (`CHANNEL_OWNERS`), whose members then see the *owner*'s directory path.
Threads have no header in Mattermost; a post per thread was rejected as noise that goes stale in every thread.

### D7. Order and independence

| Group | Item | Ships alone | Needs |
| --- | --- | --- | --- |
| 1 | One block, the newest governs | yes | — |
| 2 | ✍️ and ⏳ receipts | yes | — |
| 3 | Tracked waits | yes | — |
| 4 | Told failures | yes | the *adapters*' failure streak, merged with `wake-adapters` |
| 5 | The resume line | yes | the *adapters* package, merged with `wake-adapters`, and a new `resume_hint` |

The groups are independent of each other; each probe sits in the group that needs it, so no group waits for another's probe.

## Risks

- "The newest governs" is an instruction to the session, not a mechanism; a session can still act on an older message.
- The coalescing window delays a mid-turn answer by up to the cap.
- Two more receipts are two more API calls per post and more reactions under it.
- A wait phrase is matched as text: "not waiting for @ann any more" records a wait, which the CLI's output names with the command to close it.
- Failure classes read from a launch's stderr and from the harness's turn-failure hook drift with harness versions and fall to `unknown`.
- A parked wake kind waits up to an hour after the *owner* fixed the cause outside the *bridge* (a new login), unless a new event arrives.
- The resume line puts a session id and a directory into a channel header; the default keeps it in the *owner*'s direct messages.

## Open questions for the maintainer

- Q1. Should owned channels be able to show the resume line at all (`RESUME_HEADER=channels`), or only the *owner*'s direct messages?
