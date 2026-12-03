# Design: five delivery gaps closed after other bridges

## Prior art

- uranix/claude-mattermost-bridge (MIT, HEAD `55f88b0`): approvals by reaction ✅ / ❌ / ⏩ with the argument that buttons make the chat server call the bridge's URL while reactions arrive over the already open websocket; receipts :eyes: "started the turn" and :writing_hand: "entered the running turn"; a cost line under a reply; the reaction :no_entry_sign: that interrupts a turn.
- tijszwinkels/mattermost-agent-bridge (MIT, HEAD `583cdbe`) with tijszwinkels/agent-harness (MIT, HEAD `6683a0e`): posts held during a turn and handed over as one turn with the head "[N posts arrived while you were working — the newest governs]", kept across restarts in `held_posts.json` (README, "Messages that arrive while the agent is working"); the end-of-turn directive `<state kind="awaiting" on="…" note="…" nag="45m"/>` stripped from the post, with a "⏰ bridge nag" after the deadline and an operator mention at twice it, bounds 15 min to 4 h; a turn failure that names the backend, the class (quota, rate limit, auth, context overflow) and that no retry follows, with one masked stderr line (`backend_errors.py`, `redaction.py`); the resume command in the channel purpose (`src/mm_bridge/resume_header.py:27-40`, `config.py:165-182`).

What is taken is the user-facing behaviour; the mechanics follow this repo's shape — sessions post themselves through the CLI, the delivery hook hands events over mid-turn, the dispatcher wakes, and nothing bypasses permissions.

## Decisions

### D1. The reaction is read by the waiting `aimost confirm`, not by the bridge

`confirm.request` already polls the confirmation post (`GET /posts/{id}`, every `AIMOST_CONFIRM_EVERY_S`) until an allowed press appears in `props.<prefix>_confirm`; the same answer carries `metadata.reactions` with each reaction's `user_id`, `emoji_name` and `create_at`.
Chosen: the wait loop reads both, so the one process that writes the confirmation record stays the only writer, and a confirmation works with the bridge stopped.
Rejected: the bridge's websocket writing the record — a second writer of the record, and a confirmation that depends on a running bridge.
Rejected: the [edge](../../../docs/glossary.md#edge) — the chat server calls it for buttons, dialogs and slash commands, never for reactions.

### D2. What counts as the press, and why it is not weaker

`white_check_mark` (✅) is the ✅ Confirm press and `x` (❌) the ❌ Cancel press; no other emoji counts, `+1` and `heavy_check_mark` included.
A reaction counts only when its `user_id` is one the button accepts ("Who confirms", and `--to` when given), it was made after the post and before the deadline, and it is on the confirmation post itself.
The first of the reactions and the button press, by time, decides; a later one changes nothing.
The reaction's author is attested by the chat server from the reacting user's own session, as the button callback's user is; the bridge trusts no client-sent field in either case.
On a reaction the role's bot, the post's author, rewrites the post as the edge does after a press — the text the presser saw, the outcome with "(by reaction)", no buttons — and writes `props.<prefix>_confirm` with `how: "reaction"`, so a stale client's later press is refused by the edge as already answered.

### D3. Reactions on a confirmation post are not events

Today the owner's 👍 on any role post reaches the role as a `reaction` event "yes / agreed" (`link.MEANING`); on a confirmation post that would read as a "yes" the guard does not accept.
Chosen: no reaction on a post carrying `props.<prefix>_confirm_request` becomes an event; when an allowed person puts a yes-meaning emoji other than ✅ there, the role's bot answers once in the thread "Only ✅ or the button confirms".

### D4. The block and "the newest governs"

Every hand-over (PostToolUse, Stop, the Codex UserPromptSubmit, `aimost inbox unread --ack`) that carries two or more `message` events, or free-text answers, of people opens with one line: "N messages arrived while you were working — where they conflict, the newest governs; the owner's word governs over anyone else's."
Inside the block the order stays the arrival order; the newest message of each sender is marked "(newest)".
A later hand-over in the same turn opens with "continues the block handed at HH:MM", read from a turn record `<marks>/<role>.turn-handed` (times and threads of this turn's hand-overs), removed with the other turn marks at the end of the turn.
Button answers stay outside the rule: each answers its own question.
Rejected: holding every post until the end of the turn, as agent-harness does — it gives up the mid-turn hand-over Claude Code supports.
Rejected: the bridge dropping an older message it judges overridden — conflict is a judgement of content, which the session makes, not the bridge.

### D5. The coalescing window

At PostToolUse the hook hands over nothing while the newest unread `message` is younger than `AIMOST_COALESCE_S` (8 s) and the oldest unread is younger than `AIMOST_COALESCE_MAX_S` (30 s); the next tool call or the end of the turn hands them over together.
Stop never waits: the end of a turn hands over what is there.
The inbox is one cursor, so the window holds the whole batch, button answers included; the delay is bounded by the cap.

### D6. Receipts — who puts which, and when

📬, ⌨️, 🌙 and ⚠️ stay as they are, put by the bridge at delivery.
✍️ (`writing_hand`) is put by the delivery hook on each post it hands over at PostToolUse — the post entered the running turn; such a post gets no 👀.
⏳ (`hourglass_flowing_sand`) is put by the delivery hook at PostToolUse on each unread post it does not hand over in this turn — a kind outside the urgent kinds, a peer's post in an owner's turn, any post of a Codex role (its PostToolUse hands nothing over) — once per post, recorded in `<marks>/<role>.waiting-rx`.
👀 is put as today on a post read at a turn's boundary (the end of the turn, a wake, `/inbox`), and the bot's ⏳ on it is removed.
Only the hook knows that a turn is running at the moment; the bridge's own view (`claude agents`, the activity file) lags and covers chat turns only.

### D7. Tracked waits — the flag, and the phrase

`aimost post --awaiting <who> [--remind <duration>]` records a wait in `<state>/waits/<role>.jsonl`: id, role, who (a login of a [person](../../../docs/glossary.md#person) or a bot, or `owner`), connection, channel, thread, the post, the post's last line as the note, the time and the deadline.
The deadline is `--remind` or `AIMOST_WAIT_REMIND` (2 h), between 15 min and 7 days; one open wait per role and thread, a new one replaces it.
A post without `--awaiting` whose last non-empty line matches a wait phrase (built-in English patterns such as "waiting for", "waiting on", "I'll wait", plus `<config>/wait-patterns`) and mentions exactly one `@login` other than the role's own bot records the wait by itself, and the CLI's output says so with the command to close it; `--no-wait` skips that; a phrase with no mention or with several prints a hint and records nothing.
The bridge's tick reminds: at the deadline a post in the thread mentioning the awaited one, and a `wait-due` event in the role's inbox; at twice the deadline one more post that also mentions the owner; nothing after that, the wait stays open in `aimost post --open-waits`.
The wait closes on the awaited one's post in the thread after the wait began, on `aimost post --wait-done <id|thread>`, or on a new wait in the same thread.
Rejected: a directive in the post text stripped by the bridge, as agent-harness does — sessions post through the CLI here, a flag is its native form, and a directive that fails to be stripped lands in the chat.
Rejected: reading the wait from the transcript at Stop — the transcript is harness-specific.

### D8. The failure line — classes, retry, place

The class is one of a closed list: `usage-limit`, `rate-limit`, `auth`, `context-full`, `not-found`, `timeout`, `not-read`, `adapter`, `unknown`.
`wake_run` keeps the last 20 lines of the launch's stderr in memory next to the log, and the class comes from the exit code (124 `timeout`, 127 `not-found`), the cursor check (`not-read`), the adapter's own classification where the `wake-adapters` adapter offers one, then the built-in patterns; anything else is `unknown`.
The retry statement is what the dispatcher will do: `rate-limit`, `timeout`, `not-read` and `unknown` — the time of the next attempt by the existing rules; `usage-limit`, `auth`, `context-full`, `not-found` and `adapter` — "no retry until <the fix>": the dispatcher parks that kind for the role until a new event arrives, the role's wake entry changes, `AIMOST_WAKE_PARK_S` (3600 s) pass, or a reset time the harness named passes.
Rejected: retrying every class and saying so — launches that cannot succeed, and a line that tells the person nothing.
The line goes into the thread of the newest unread event that has a post, from the role's bot, or into the owner's direct message through the relay when the role has no bot; one line per role and thread per episode, edited by later failures (attempts, next time) and closed by "✅ <role> woke at HH:MM".
No stderr text reaches the chat; the log keeps it.
A turn that ends on an error is told the same way when the harness reports it — for Claude Code the `StopFailure` hook, whose name and input fields the first task of its group probes — and only for a chat turn (the activity file names its thread); the retry statement then says whether unread events remain for the dispatcher to wake the role again.
The owner's streak alert of the canon stays as it is.

### D9. The resume line

The adapter offers an optional `resume_hint(role)` returning the argv and the directory of the command that continues the role's session in a terminal, or nothing; `claude` gives `claude --resume <session id>` in the session's directory, `codex` gives `codex resume <id>` in the session's directory.
The line carries no wake flags and never a permission bypass flag.
The bridge's tick keeps one line starting "▶ resume:" in the header of the direct-message channel between the owner and the role's bot, replacing only that line and only on change, at most every `AIMOST_RESUME_HEADER_S` (600 s); the line is removed when the adapter names no session; a header that would pass the server's length limit is left untouched and the log says so.
`RESUME_HEADER=dm|channels|off` on the connection, default `dm`; `channels` adds the channels the role owns (`CHANNEL_OWNERS`), whose members then see the owner's directory path.
Threads have no header in Mattermost; a post per thread was rejected as noise that goes stale in every thread.

### D10. Order and independence

| Group | Item | Ships alone | Needs |
| --- | --- | --- | --- |
| 1 | Approval by reaction | yes | — |
| 2 | One block, the newest governs | yes | — |
| 3 | ✍️ and ⏳ receipts | yes | — |
| 4 | Tracked waits | yes | — |
| 5 | Told failures | yes, after `wake-adapters` is implemented | the `adapter` kind and the adapter's classification |
| 6 | The resume line | yes, after `wake-adapters` is implemented | the adapters package and `resume_hint` |

Groups 1–4 are independent of each other and of `wake-adapters`; each probe sits in the group that needs it, so no group waits for another's probe.

## Risks

- A reaction is easier to put by mistake than a press, on a phone above all; only ✅ on the confirmation post itself counts, by the people the button accepts, within its 15 minutes, for one action.
- "The newest governs" is an instruction to the session, not a mechanism; a session can still act on an older message.
- The coalescing window delays a mid-turn answer by up to the cap.
- Two more receipts are two more API calls per post and more reactions under it.
- A wait phrase is matched as text: "not waiting for @ann any more" records a wait, which the CLI's output names with the command to close it.
- Failure classes read from stderr drift with harness versions and fall to `unknown`.
- A parked wake kind waits up to an hour after the owner fixed the cause outside the bridge (a new login), unless a new event arrives.
- The resume line puts a session id and a directory into a channel header; the default keeps it in the owner's direct messages.

## Open questions for the maintainer

- Q1. Should a reaction confirm only for the connection owner, while co-owners and the role's confirmers keep only the button?
- Q2. Should a 👍 on a confirmation post get the one-line hint "Only ✅ or the button confirms", or silence?
- Q3. Are 8 s for the coalescing window and 30 s for its cap right?
- Q4. Should a Codex role's posts get ⏳ on every post during a turn, given its turn takes nothing mid-turn?
- Q5. Should a wait on the owner also be a line in "Waiting for you"?
- Q6. Are 2 h by default and 15 min to 7 days right for a wait's deadline?
- Q7. Should parked failure classes stop retries (D8), or should every class keep today's retries and only the line change?
- Q8. Should the failure line carry one masked stderr line, as agent-harness does, or the class only?
- Q9. Should the resume line carry the owner's wake flags (`AIMOST_WAKE_ARGS`, a provider's settings) without bypass flags, so the terminal resumes on the same provider?
- Q10. Should owned channels be able to show the resume line at all (`RESUME_HEADER=channels`), or only the owner's direct messages?
