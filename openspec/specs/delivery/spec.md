# delivery Specification

## Purpose
The bridge delivers posts of people and of other agents from Mattermost into the inboxes of agent sessions (Claude Code, Codex) and [wakes](../../../docs/glossary.md#wake) a session when it has something to read: a live one by a message, a closed one by [resuming](../../../docs/glossary.md#resume) the same session.
The bridge runs on the owner's machine and talks to the chat server over outbound connections only.

Terms: **connection** — one chat server with its config (`~/.config/aimost/connections/<name>.env`); **role** — a named agent session (the name set by `/rename`), one bot per role; **owner** — the person the connection belongs to (`OWNER`); **inbox** — the per-role event queue; **event** — one inbox line with `kind`, sender, sender role, `via`, channel, thread, post.

## Requirements

### Requirement: A post reaches the role's inbox
The bridge SHALL put a post into a role's inbox if it is in a direct message with the role's bot, mentions the bot, is in a thread where the bot has posted, or is a top-level post without mentions in a channel the role owns (`CHANNEL_OWNERS=<channel>:<role>`).
A post by another bot MUST be delivered only when it mentions this role's bot directly, and only with sender role `peer`.
The bot's own posts, system posts, webhook posts and progress posts MUST NOT become events.

#### Scenario: a person replies in the bot's thread
- **WHEN** the role's bot has posted in a thread, and a person replies in that thread
- **THEN** the role's inbox gets a `message` event, and the post gets the 📬 reaction
Oracle: `chat-link.test.sh`. Test: `tests/test_link.py` (Rules.test_dm_and_mention, Real.test_dm_mention_thread_and_receipt, Real.test_foreign_bot_only_by_mention_as_peer)

### Requirement: A channel owner gets talk addressed to the role, not talk between people
A mention of the connection owner or `@here` MUST NOT stop a top-level post from reaching the channel's owner role; a post that mentions another person MUST NOT be given to the channel owner role — that is people talking to each other.

#### Scenario: "@owner, can you look?" in the role's channel
- **WHEN** in a channel owned by a role a post mentions only the connection owner
- **THEN** the post is in the channel owner role's inbox
Oracle: `chat-link.test.sh`. Test: `tests/test_link.py` (Rules.test_owned_channel_top_level)

### Requirement: In someone else's thread — only posts that mention the role
In its own thread and in threads of a channel it owns, a role SHALL get every post; in someone else's thread where the role has posted, only posts that mention it (`@role`) — having called the role earlier in that thread is not enough.
A role MUST NOT get every post of every thread it once posted in.
Manual override: `aimost inbox mute|follow <role> <thread>`.

#### Scenario: people talk in a foreign thread
- **WHEN** the role once answered in someone else's thread, and other people keep talking there
- **THEN** their posts do not reach the role's inbox
Test: `tests/test_link.py` (Rules.test_own_thread_in_full_foreign_only_by_mention)

### Requirement: "Not delivered" only where an agent was expected
⚠️ on an owner's post SHALL be set only when the post reached no inbox where an agent was expected — a direct message with a bot, or the top level of a channel a role owns (`CHANNEL_OWNERS`, a `top` route) — and only after a full pass over all bots that ended after the post was seen.
A post without mentions in a thread or in a channel no role owns is people's talk, not a miss.
A mistyped `@name` gets ⚠️ and a "not delivered" reply in the thread, wherever it is.
⚠️ MUST NOT appear on a post delivered by another bot.

#### Scenario: an owner's post reached nobody
- **WHEN** an owner's post in an owned channel reached no inbox, or mentions a non-existent `@name`
- **THEN** the post gets ⚠️; for a typo, "not delivered" in the thread
Oracle: `chat-link.test.sh`. Test: `tests/test_link.py` (Rules.test_where_an_agent_is_expected, Rules.test_unrouted_waits_for_a_full_pass, Real.test_typo_gets_a_warning)

### Requirement: A new post is not lost after a reaction
The bridge SHALL decide whether a post is new by its creation time against the previous pass, not by `update_at`: a reaction by another bot MUST NOT count as an edit.

#### Scenario: two bots in one channel
- **WHEN** the first bot has put 📬 on a post, and the second bot passes the channel
- **THEN** the post mentioning the second bot is in its inbox
Oracle: `chat-link-multibot.test.sh`. Test: `tests/test_link.py` (Real.test_two_bots_one_post)

### Requirement: The bridge survives a restart of the chat server
A connection whose chat server was down when the bridge started SHALL be retried, not dropped until a manual restart.

#### Scenario: the chat server comes up after the bridge
- **WHEN** the chat server is unreachable at bridge start and comes up later
- **THEN** the bridge connects without a restart
Oracle: `chat-link-restart.test.sh`. Test: `tests/test_link.py` (Restart)

### Requirement: Agent loop guard
After `AIMOST_LINK_LOOP_LIMIT` (6) agent posts in a row in a thread without a person, the *[bridge](../../../docs/glossary.md#bridge)* MUST NOT deliver further posts of that thread.
In channels listed in `LOOP_FREE_CHANNELS` the guard MUST NOT apply.

**The *owner*'s *card*.** Once per pause the *bridge* SHALL ask the *[edge](../../../docs/glossary.md#edge)* for a *[card](../../../docs/glossary.md#card)* in the thread, addressed to the *[owner](../../../docs/glossary.md#owner)* and mentioning them, with three buttons:
- "▶️ N more posts" — the count starts again from the press, as after a person's post;
- "♾️ no limit in this thread" — the guard is off for this thread only, kept across restarts of the *bridge*;
- "⏹ stop the thread" — the thread stays paused until a person writes in it.

Only the *owner*'s press as the *edge* recorded it SHALL count; the *edge*'s "✍️ own answer" counts as "N more", its "🚫 Decline" as "stop".
The posts the guard stopped SHALL be handed over on "N more" and on "no limit", not on "stop"; a person's post in the thread ends the pause and drops them.
With the *edge* not answering, the *bridge* SHALL post "⏸ waiting for a person" in the thread, naming the *owner* and saying to write in the thread.

**The warning.** The last post the guard lets through SHALL reach its addressee with a line saying that its next post in the thread stops it, and to mention the *owner* and ask for a word.

Endless *[bot](../../../docs/glossary.md#bot)*-to-*bot* talk MUST NOT wake roles, except in a thread where the *owner* pressed "no limit".

**Between people.** *Bots* of different people are caught by the *edge*, which sees every post (the loop arbiter, `looparb`).
A link is a *bot*'s post after another *bot*'s post addressed to it:
- by `@B`;
- for *bots* of the same *[bot owner](../../../docs/glossary.md#bot-owner)* also when B started the thread, owns the channel (`EDGE_CHANNEL_OWNERS`) or talked there after being mentioned.

A person's post or a *bot* post a person touched breaks the chain.
More than `EDGE_LOOP_LIMIT` (6) links with at least two authors SHALL put a signed mark `<prefix>_loop_pause` on the thread root — no post in the thread; DMs, group messages and `EDGE_LOOP_FREE_CHANNELS` are not read; the text of posts is neither stored nor logged.
A *bridge* MUST NOT wake a role by a *bot* post later than a valid mark (its own button key; renewed within `EDGE_LOOP_MAX_S`) unless a person wrote in the thread after the mark; the mark's *owners* SHALL see a "loop in a thread" line in "Waiting for you" with "continue".
The *edge* SHALL lift the mark on a person's post or on "continue" pressed by an *owner* of the loop's *bots*, renew it every `EDGE_LOOP_RENEW_S`, and remove a mark it did not set.

#### Scenario: bots of two people answer each other
- **WHEN** two *bots* of different people answer each other's mentions for the seventh time in a thread without a person
- **THEN** a mark on the root, no new post in the thread, no role woken by the thread, a "loop in a thread" line for both *owners*
Oracle: `chat-loop-edge.test.sh`. Test: `tests/test_looparb.py` (Chain, Mark, Lifting, *Bridge*)

#### Scenario: bots answer each other
- **WHEN** the seventh *bot* post in a row without a person appears in a thread
- **THEN** no delivery, one *card* for the *owner* in the thread with "▶️ 6 more posts", "♾️ no limit in this thread" and "⏹ stop the thread"
Oracle: `chat-loop-free.test.sh`. Test: `tests/test_link.py` (Rules.test_loop_guard, Rules.test_the_loop_guard_asks_the_owner_with_three_buttons)

#### Scenario: the owner lets the agents go on
- **WHEN** the *owner* presses "▶️ 6 more posts"
- **THEN** the stopped posts reach their roles, and six more agent posts pass before the next *card*; a press by anyone else changes nothing
Test: `tests/test_link.py` (Rules.test_more_counts_again_from_the_press)

#### Scenario: a long working thread
- **WHEN** the *owner* presses "♾️ no limit in this thread" and the *bridge* restarts
- **THEN** every agent post of that thread is delivered, while another thread keeps the guard
Test: `tests/test_link.py` (Rules.test_no_limit_holds_for_this_thread_across_a_restart)

#### Scenario: the owner stops the thread
- **WHEN** the *owner* presses "⏹ stop the thread"
- **THEN** no agent post of the thread is delivered and no new *card* is drawn until a person writes in the thread
Test: `tests/test_link.py` (Rules.test_stop_keeps_the_thread_paused_without_a_new_card, Rules.test_the_edges_own_buttons_decline_stops_own_answer_goes_on)

#### Scenario: the agent is warned
- **WHEN** the sixth agent post in a row reaches a role
- **THEN** its event ends with the warning that the next post stops the thread and names the *owner*
Test: `tests/test_link.py` (Rules.test_the_last_post_let_through_carries_the_warning)

#### Scenario: an agents' work channel
- **WHEN** the same happens in a thread of a channel from `LOOP_FREE_CHANNELS`
- **THEN** all posts are delivered, no "⏸ waiting for a person"
Oracle: `chat-loop-free.test.sh`. Test: `tests/test_link.py` (Rules.test_loop_guard)

### Requirement: Urgent mid-turn, the rest at the end of the turn
The delivery hook SHALL hand over answers to questions, messages and the *[owner](../../../docs/glossary.md#owner)*'s reactions after the next tool call, and source events (e.g. GitLab) and the rest in one batch at the end of the turn.
A peer's post MUST NOT be handed over in the middle of an *owner*'s turn — only a line "N more from peers".
A subagent MUST NOT read the inbox.

A peer's post MUST NOT make an *owner*'s turn read-only: it is handled after the turn, and only the turn that handles it is read-only.

The line "N more from peers" SHALL say what follows from who started the turn:
- in a turn the *owner* started, that the posts are handled in a turn of their own after this one;
- in any other turn (a *[wake](../../../docs/glossary.md#wake)*, another session's message), that the posts come at the end of this turn, and that the turn which reads them is read-only, yet a reply in the thread passes;
- where it cannot be read who started the turn, the *owner*'s text.

#### Scenario: an answer arrives while the session works
- **WHEN** the session is working, and an `answer` arrives in its inbox
- **THEN** it is in the session's context after the next tool call
Test: `tests/test_hooks.py` (InboxHook)

#### Scenario: a peer's post in a turn a wake started
- **WHEN** a *wake* of the dispatcher started a turn of the session for a colleague's post, and the session runs a tool before the end of the turn
- **THEN** the line says the post comes at the end of this turn, and the post is handed at the turn's end
Test: `tests/test_hooks.py` (Trace.test_peer_line_in_a_wake_turn_says_end_of_this_turn, Trace.test_peer_line_in_an_owner_turn_says_a_turn_of_its_own)

#### Scenario: a peer's post in a turn the owner started
- **WHEN** the *owner* typed a task into the terminal, and a colleague's post arrives while the session works on it
- **THEN** the line says the post is handled in a turn of its own, and the post is not handed at this turn's end
Test: `tests/test_hooks.py` (InboxHook)

### Requirement: Working hours of a role
With `HOURS` set for a role, a post put into its inbox outside the hours by anyone but the owner or a co-owner of the role SHALL be held: receipt 🌙 instead of 📬, no wake, and not handed to a running turn, until the hours open (or an exception lifts them); then the held events are delivered in order and the session is woken as usual.
The owner's posts, answers by button and reactions MUST NOT be held, and a held event MUST NOT delay a later owner event.
A bad `HOURS` value MUST NOT hold anything (reported by `aimost setup --check`).

#### Scenario: a colleague at night
- **WHEN** review has `HOURS=mon-fri 10-19`, and a colleague mentions @owner-review on Tuesday at 23:00
- **THEN** the post gets 🌙, review is not woken; at 10:00 on Wednesday the session is woken and reads the post
NEW. Test: `tests/test_hours.py`, `tests/test_link.py`, `tests/test_dispatch.py`

#### Scenario: the owner at night
- **WHEN** the same, and the owner writes to @owner-review at 23:00
- **THEN** 📬 and the session is woken at once; the colleague's held post stays unread until 10:00
NEW. Test: `tests/test_inbox.py`, `tests/test_dispatch.py`

#### Scenario: a running turn at night
- **WHEN** review is in a turn at 23:00 on the owner's task, and a colleague writes to it
- **THEN** the post is not handed to the turn; it waits for 10:00
NEW. Test: `tests/test_hooks.py`

#### Scenario: an urgent evening
- **WHEN** the owner runs `aimost hours review off` (or `/agent hours review off`) at 20:00
- **THEN** until 23:59 review is woken by everyone as without `HOURS`, held posts are delivered now, the bot's status is 🔓 "no schedule until 23:59"; at 00:00 the schedule holds again by itself
NEW. Test: `tests/test_hours.py`, `tests/test_commands.py`

### Requirement: Session mode — chat or cli
A session's mode SHALL be one of three values, written in the role's mode file: `auto` (the default — a missing file reads as `auto`), `chat` (the inbox wakes the session and delivers mid-turn, questions go to chat) or `cli` (cut off from the inbox: woken only by a local peer's message, other events wait for `/inbox` typed by the owner, questions in the terminal).
In `auto` the session SHALL be woken and delivered to as the effective mode derived for it (`chat` if the role is named in the [wake registry](../../../docs/glossary.md#wake-registry), has its own bot or is live in the background, otherwise `cli`), and a blocking question SHALL go where the owner spoke last (authority spec); the effective mode of `chat` and `cli` is the value itself.
Mode derivation needs only the name: when a registry is present but cannot be resolved into entries (a newer `version`, damage), a name a line-level scan of the file recovers in either shape's name syntax keeps its role in `chat` — a half-broken registry MUST NOT silently re-label roles to `cli`, which would change receipts and hook behavior along with waking; a damage so complete that no name is recoverable is indistinguishable from an unlisted role and derives as one, and the visible wake-off reason naming the file is what tells the owner that happened.
A live background session MUST NOT be set to `cli` (nobody reads its terminal): `aimost inbox mode <role> cli` and `/agent mode <role> cli` SHALL refuse it with the same reason, the command line with exit code 3, and a session that is not live is not refused.
The mode SHALL be the owner's choice only: no hook, dispatcher or launch writes the mode file.
A session in `auto` that is live in the background (its adapter's `sessions()` reports it `background` or `role_session`, or the session's own hook runs with `CLAUDE_CODE_SESSION_ATTENDED=0`, as a role started with `--agent`, or under Codex) SHALL have the effective mode `chat` while it is so, with the source `background`; the derivation is recomputed on every read and leaves nothing behind, so the same session attached to a terminal and typed into is not held in `chat` by its past.
An effective mode MUST NOT decide where a question goes: a session in `auto` asks where the owner spoke last (authority spec), whatever its effective mode.
`aimost inbox mode <role> auto|chat|cli` SHALL write the value; `aimost inbox mode <role>` SHALL print the value first and, for `auto`, the effective mode with its source after an arrow — callers that need the effective mode read it from `inbox.mode_of`, not from the printed line.
In `cli` mode the dispatcher MUST NOT wake the session except for an unread local peer event (kind `message` or none, no `via`, not held), and then only a live idle session — it MUST NOT launch, resume or report as an orphan a closed one; the delivery hook MUST NOT deliver on PostToolUse nor block Stop and SHALL show the owner "📬 N new in inbox — /inbox"; `aimost inbox put` SHALL store the event and tell the sender the session answers on `/inbox`; the bridge SHALL react ⌨️ instead of 📬.
The peer guard MUST act in `cli` as in `chat`.

#### Scenario: a session started by hand
- **WHEN** the owner starts `claude`, names the session `foo`, it has no bot and is not named in the wake registry
- **THEN** `aimost inbox mode foo` prints `auto → cli (default)`; chat events do not wake it
Test: `tests/test_inbox.py` (SessionMode)

#### Scenario: a role with a bot in auto
- **WHEN** `foo` has its own bot and its mode is `auto`
- **THEN** `aimost inbox mode foo` prints `auto → chat (own bot; questions where the owner spoke last …)`
Test: `tests/test_inbox.py` (SessionMode)

#### Scenario: another session writes to a cli session
- **WHEN** a session calls `aimost inbox put foo --from hash "…"`, and `foo` is in `cli`
- **THEN** the event is stored, the sender sees "foo is in CLI mode — it is woken if idle and live, otherwise it answers when its owner runs /inbox", exit 0
Test: `tests/test_inbox.py` (SessionMode)

#### Scenario: the registry is broken, the role keeps its shape
- **WHEN** the registry file cannot be resolved into entries and `foo` was named in it
- **THEN** `foo` still derives `chat`, and the wake-off reason reaches the owner the registry requirement says
Test: `tests/test_wake_readers.py` (ModeOf)

#### Scenario: a peer's message wakes an idle cli session
- **WHEN** a session on the same machine puts a message into the inbox of an idle live `cli` session, along with a chat event
- **THEN** the dispatcher wakes it once with "1 new in inbox — /inbox" (the peer events only); the session reads its inbox itself
Test: `tests/test_dispatch.py` (CliPeerWake)

#### Scenario: a chat event does not
- **WHEN** only chat events (with `via`) or other kinds are unread in a `cli` inbox
- **THEN** nobody is woken and the decision log says `mode-cli`
Test: `tests/test_dispatch.py` (CliPeerWake, Trace)

#### Scenario: a closed cli session is left alone
- **WHEN** a peer's message waits for a `cli` session that is not live
- **THEN** nothing is launched or resumed, no direct message goes out, the log has one line an hour and the decision log says `cli-no-live`
Test: `tests/test_dispatch.py` (CliPeerWake)

#### Scenario: a background session is refused cli at the command line
- **WHEN** `aimost inbox mode ops cli` is run while a live background session named `ops` exists
- **THEN** exit code 3 with the reason, and the mode file is not changed; for a closed `ops` the value is written
Test: `tests/test_commands.py` (Mode), `tests/test_inbox.py` (SessionMode)

#### Scenario: a role session in auto
- **WHEN** a live session named `ops` is reported with `role_session` by its adapter and its mode is `auto`
- **THEN** its effective mode is `chat` with the source `background`, and the mode file is not written
Test: `tests/test_dispatch.py` (CliModeRows.test_a_role_session_row_in_auto_writes_no_label)

#### Scenario: a background session the owner attaches to and types into
- **WHEN** a session `ops` in `auto` runs in the background with its own bot, the owner attaches a terminal to it and types a message, and the session asks a blocking question in that turn
- **THEN** the question is asked in the terminal, the mode file of `ops` is unchanged, and `aimost inbox mode ops` prints `auto → chat (background; questions where the owner spoke last …)`
Test: `tests/test_hooks.py` (AskGuardAuto.test_background_session_in_auto_asks_in_the_terminal_when_the_owner_typed), `tests/test_inbox.py` (SessionMode.test_background_fact_resolves_auto_to_chat_and_writes_nothing, SessionMode.test_printed_line_starts_with_the_value)

### Requirement: `/session-mode` answers in the terminal without a model turn
The plugin SHALL ship the command `/session-mode [cli|chat|auto]` for a Claude Code session, handled entirely by the bridge's prompt hook: the hook resolves the role as `/inbox` does (`AIMOST_ROLE`, else the session's name), applies the argument exactly as `aimost inbox mode <role> <arg>` does — the same refusal of `cli` for a live background session, the same mode file — and refuses the prompt with one line for the owner, so the model never sees the prompt and takes no turn.
Without an argument the line SHALL show the mode as `aimost inbox mode <role>` prints it; with an argument it SHALL show the mode before and after (`ops: chat → auto → chat (own bot)`); a session without a role name SHALL get "this session has no name — /rename <role> first" and nothing is written.
Where the bridge is not set up the hook SHALL stay silent and the command file SHALL tell the model to say only that the bridge is not set up here.

#### Scenario: the owner returns a session to auto
- **WHEN** a session named `ops` has the mode `chat` and the owner types `/session-mode auto` in its terminal
- **THEN** the mode file holds `auto`, the terminal shows `ops: chat → auto → chat (own bot; …)`, and the transcript holds no model turn for that prompt
Test: `tests/test_hooks.py` (SessionMode)

#### Scenario: an unknown word
- **WHEN** the owner types `/session-mode on`
- **THEN** the line says the mode is cli, chat or auto, nothing is written, and the model takes no turn
Test: `tests/test_hooks.py` (SessionMode)

#### Scenario: a session without a name
- **WHEN** an unnamed session without `AIMOST_ROLE` gets `/session-mode chat`
- **THEN** the line asks for `/rename` first and no mode file is written for any role
Test: `tests/test_hooks.py` (SessionMode)

### Requirement: Waking an idle or closed session
The dispatcher SHALL wake a live idle session through its adapter's `nudge` (for the bundled `claude` adapter, an inter-session message "N in inbox — /inbox"); leave a busy one alone — a session its adapter reports busy, and for Claude Code that means its turn has not ended and its transcript changed recently, the adapter reporting `idle` for one whose turn ended or whose transcript has been silent for `AIMOST_BUSY_QUIET_S` (120 s); resume a closed role listed in the wake registry with the launch its entry resolves to — the named adapter's command, the installation's default adapter when the entry names none (`AIMOST_DEFAULT_ADAPTER`, `claude` when it is not set; an unlisted role is asked of the same adapter), or the entry's own `cmd` when it carries one — and a closed role is launched only as its entry's `relaunch` allows: `on` resumes as just said; `off` never launches — the unread events wait in the inbox, a live session of the role is still nudged, the log names the leave-alone once an hour (today's rhythm of the `cli` mode note), and the "nobody to wake" telling is not spoken, the owner having chosen this silence; `warn` — what an absent value means, unless the installation's `AIMOST_DEFAULT_RELAUNCH` (`on`, `warn` or `off`) names another; the entry's own value always wins over it — launches nothing and does not keep that silence quiet: the owner is told with the same start hint as the "nobody to wake" DM, on its own stated rhythm — one direct message per batch of new events, never repeated by a timer (the unlisted role's note, not a listed role's timer repeat: a role whose relaunch stands at `warn` inherits the telling, not the 15-minute floor) — so a closed role teaches its owner the knob instead of leaving them to an evening of nothing.
The default is a cost decision: a resume spends the role's model on every stray message, and automation that costs is the owner's explicit promise, never a gift of the system.
The dispatcher MUST NOT wake a session that waits for a person (a permission prompt), and MUST NOT wake one session more often than once in 2 minutes.
The message of an idle wake by the bundled `claude` adapter SHALL be sent by the [courier](../../../docs/glossary.md#courier), not by a model (the requirement "The idle wake is sent through a local courier, not a model"); the model messenger remains the choice `AIMOST_WAKE_COURIER=model` and the fallback of a courier fault, and both are the `claude` adapter's, not the dispatcher's.
Which sessions are live — and which wait for a person — is what the registry and the adapters can tell, every adapter's `live()` the `claude` adapter's included, the dispatcher reading no harness's session list itself: the permission-prompt guard holds where [liveness](../../../docs/glossary.md#liveness) can tell the two apart, and for a role nobody can report on (a fire-and-forget harness, a black-box `cmd`) the wake-rate throttle is the whole bound.
One harness being silent does not gate the rest, and an unanswered query is not a closed session: when a liveness query fails this pass, that harness's roles are left alone this pass — resuming one that is live or waiting for a person is exactly what this requirement forbids, and a transient failure of the query must not gamble with it — while the pass proceeds for the roles whose launch needs no liveness (a `cmd`, an adapter that has none at all).
"Left alone" speaks of the closed launch only: the live-session paths (the message [nudge](../../../docs/glossary.md#nudge), the busy check) read that same liveness answer and, without it, simply have no live list to act on — they behave as today.
Roles of a harness that cannot report liveness ever are the ones treated closed and bound by the throttle.
A launch of a harness without liveness is once per event batch — it is not repeated by timer while the inbox stays unread (the 15-minute floor presumes a harness that can say it ended).

#### Scenario: one harness goes silent, the rest are woken
- **WHEN** the live-session query of one harness does not answer this pass while a `cmd` entry and a fire-and-forget adapter's role both have unread events
- **THEN** that harness's roles wait for the next pass — never resumed blind — while the `cmd` and fire-and-forget wakes go on running; the pass does not abort
Test: `tests/test_dispatch.py` (Policy.test_a_silent_query_leaves_only_that_harness_roles)

#### Scenario: a session ended with unread events
- **WHEN** a session of a harness that can report its end has ended, its inbox has unread events, nothing new arrives (a fire-and-forget role is covered by the once-per-batch rule above, not by this floor)
- **THEN** it is resumed with the entry's adapter command; a repeated resume — not more often than every 15 minutes
Test: `tests/test_dispatch.py` (Wake)

#### Scenario: "busy" after the turn ended
- **WHEN** the `claude` adapter's liveness shows the session busy (`claude agents` says so), but its transcript has been silent for more than 2 minutes or its turn has ended
- **THEN** the session is woken by a message
Test: `tests/test_dispatch.py` (Wake: busy), `tests/test_adapters.py` (Live: busy after the turn), `tests/test_turn_origin.py` (TurnEnded)

#### Scenario: a closed role that refused its [relaunch](../../../docs/glossary.md#relaunch)
- **WHEN** unread events arrive for a listed role whose session has ended, one entry setting `relaunch = "off"`, another leaving the value absent
- **THEN** neither is launched: the `off` role waits in silence (a log line at most once an hour, no DM), the absent one earns the "nobody to wake" DM with the start hint; the same role, live and idle, is nudged by message exactly as any other
Test: `tests/test_dispatch.py` (Policy)

### Requirement: A resumed session is the same session, with the owner's permissions
The dispatcher SHALL hand the owner's session flags (`AIMOST_WAKE_ARGS`, empty by default) to the adapter that builds a closed launch: they are flags for the harness they were written for, so an adapter of a claude-family harness passes them through verbatim, while the bundled `codex` adapter applies none of them and logs the drop once — a foreign flag would kill a fire-and-forget launch whose exit nobody ever sees, the quietest silence this change knows.
For the `claude -p` messenger of an idle wake the flags, and the `--settings` file that `AIMOST_WAKE_SETTINGS` resolves for the role, apply as today — resolved by the bridge's own Claude Code support; the wake then runs on the provider the role's own sessions live on, not on whatever subscription the dispatcher's environment happens to pick.
A resumed session SHALL run in its own directory, under its own name.
The dispatcher MUST NOT start a second copy of a live session — as the adapter says; a harness the adapter cannot report on (fire-and-forget) and a black-box `cmd` entry carry no liveness, the dispatcher has no way to know, and the throttle is the only bound — for such a role an overlapping launch is an accepted consequence of the harness's shape, not a violation of this MUST NOT, and the wake log's cursor verdict is how the owner learns of it.
When there is nothing to wake and the entry does not keep the role closed at `relaunch = "off"` (above), it SHALL tell the owner in a direct message "nobody to wake" with the command to start the role (the adapter's own start hint; `AIMOST_WAKE_HINT`, when set, overrides any adapter hint — the owner's words about starting win, as today), instead of waking into the void.
The one exception is the courier: it never talks to a provider, so its launch carries neither `AIMOST_WAKE_ARGS` nor the role's `--settings` but its own; the sentences above hold for the model messenger (`AIMOST_WAKE_COURIER=model` and the fallback) and for the closed launches.

#### Scenario: the role is not in the wake registry
- **WHEN** a closed role has unread events, and it is not listed
- **THEN** the owner gets "nobody to wake" with the start command in a direct message
Test: `tests/test_dispatch.py` (Wake)

#### Scenario: the role lives on another provider and is idle
- **WHEN** `AIMOST_WAKE_ARGS` carries a provider's `--settings` (or `AIMOST_WAKE_SETTINGS` resolves one for the role) and the dispatcher wakes an idle session by the model messenger (`AIMOST_WAKE_COURIER=model`, or the fallback)
- **THEN** the `claude -p` launch carries those flags, and the wake is not billed to the dispatcher's own subscription
Test: `tests/test_dispatch.py` (Wake.test_idle_wake_is_provider_aware_too)

### Requirement: The wake log records reading, not launching
The wake log SHALL record whether the [inbox cursor](../../../docs/glossary.md#inbox-cursor) moved ("read / NOT read within N s").
The exit code of a wake MUST NOT count as success; the dispatcher MUST NOT retry a failed wake by itself.
When a **message** wake did not land, the log line SHALL name the receiver's inbound-message review (`crossSessionInbound`) as the first suspect and say what clears it (the receiver accepts inbound messages, or runs in the sender's permission mode class): a held inbound message is neither delivered nor refused, and without the hint the operator debugs the transport instead of one setting.
An `adapter` wake checks the cursor the same way and carries the bare line of a resume — a detached fire-and-forget launch has no exit to judge by, and the cursor is the whole verdict.
The same verdict SHALL also be a `wake-verdict` record of the decision log, with the wake's kind and the seconds.

#### Scenario: the wake did not land
- **WHEN** a session was woken, and its inbox cursor did not move within the check window
- **THEN** the log says "NOT read within N s", no retry
Test: `tests/test_dispatch.py` (Wake)

#### Scenario: the receiver holds the wake for review
- **WHEN** a message wake went to a session whose Claude Code settings hold inbound inter-session messages for a person
- **THEN** the "did not land" line names `crossSessionInbound` and how to clear it; resume, adapter and command wakes keep the bare line (there is no inbound message to hold there); no retry
Test: `tests/test_dispatch.py` (Wake)

#### Scenario: the verdict is in the decision log too
- **WHEN** a wake lands, or does not, within the check window
- **THEN** a `wake-verdict` record says `read` or `not-read` with the seconds, and the `not-read` record of a message wake names `crossSessionInbound`
Test: `tests/test_dispatch.py` (Trace.test_wake_verdict_is_recorded)

### Requirement: Shared bots and thread routing
Roles matching a pattern SHALL be able to post with a shared bot (`BOT_SHARED=<pattern>:<bot>`), and a post in a thread of such a bot SHALL go to the role that owns that thread (`THREAD_ROUTE=<bot>=<command>`: the command maps the thread root to a role) without waking the bot's main role.

#### Scenario: a person answers in a thread of a shared bot
- **WHEN** a person posts in a thread started by role `review-x` under the shared bot `review`
- **THEN** the event is in the inbox of `review-x`
Oracle: `chatlib-shared-bot.test.sh`, `chatlib.test.sh`

### Requirement: Relay bot for sessions without a bot
An admitted session without its own or a shared bot SHALL be able to post through the connection's relay bot (`RELAY`): only into the owner's direct message, every post signed "from session <role>" in the first line.
The relay MUST NOT post into a channel or another person's DM (exit code 3), MUST NOT be used by a session that has a bot or is not admitted, and a session MUST NOT edit, cancel or reply into another session's relay thread (exit code 3).
The owner's reply, button answer or reaction in a relay thread SHALL reach only the session that started the thread (`props.agent` of the root), with sender role `owner`; a mention of the relay outside its threads reaches nobody.

#### Scenario: a session without a bot asks the owner
- **WHEN** session `probe` has no bot and calls `aimost post --ask …`
- **THEN** a question with buttons in the owner's DM from the relay, first line "from session probe"; the owner's press reaches `probe`'s inbox, not another session's
Test: `tests/test_post.py` (Relay), `tests/test_connections.py` (Bots); the bridge side (who gets the answer) — Oracle: `chat-relay.test.sh`

### Requirement: Own connection and admission
A session admitted by several connections SHALL post to the default connection when `--via` is not given.
A session that is not admitted or has no bot MUST NOT post (exit code 3).
Admission: `SESSIONS` (names or patterns), `SESSIONS_CWD` (sessions started at or below a directory), and admission plugins (see extensions).

#### Scenario: a role on two servers
- **WHEN** a role is admitted to a personal and a work connection and posts without `--via`
- **THEN** the post goes to the default connection
Oracle: `chatlib-own-connection.test.sh`, `chatlib.test.sh`

### Requirement: Hooks stay silent where there is no chat
Hooks MAY be registered for everyone in a shared project; when the inbox directory does not exist they MUST exit at once, print nothing and write nothing under `$HOME`.

Hooks MUST NOT look up the session through transcripts or create directories for people without the bridge; tests MUST NOT write into the working tree.

#### Scenario: a colleague without the bridge
- **WHEN** the bridge is not installed, and any tool is called
- **THEN** hooks print nothing and create nothing
Test: `tests/test_hooks.py` (NoChat), `tests/test_plugin.py` (Wrapper: no Python start without the bridge)

### Requirement: The hooks of one tool call run in parallel
The hooks of one tool call MAY run at the same time, each in its own process.
A file they share (the role-name cache next to the inboxes) SHALL be written so that one writer cannot make another fail, and a failed cache write MUST NOT fail the hook: the guard still decides, and the tool call is not blocked by the bridge's own bookkeeping.

#### Scenario: a named session calls a tool
- **WHEN** a session has a role name, and its guards run for one tool call at once
- **THEN** each guard gets the role name, none of them fails, and no temporary file is left behind
Test: `tests/test_hooks.py` (RoleName.test_parallel_hooks_of_one_tool_call)

### Requirement: Codex uses the same inboxes
For Codex (hook input with `turn_id`) the role name SHALL come from `AIMOST_ROLE`, and the inbox SHALL be handed over at the start of the turn (UserPromptSubmit) — except in a turn the *owner*'s own prompt started (*[turn label](../../../docs/glossary.md#turn-label)* `owner`), whose events SHALL wait for that turn's `Stop` and be handed there as a continuation, so the model takes them as a request of their own and not as context beside the *owner*'s prompt — after a tool call where the urgent events of the delivery rule apply (PostToolUse), and at its end (Stop).
After a tool call the hook SHALL answer in the shape the probe recorded Codex hands to the model (`hookSpecificOutput.additionalContext`); whether the model acts on it is the model's, so an event handed there SHALL be handed once more at the same turn's `Stop`, under a line saying it came after a tool call; because handing moves the read cursor, the hook SHALL keep the ids it handed after the turn's tool calls, by `turn_id`, and drop a record of another turn unread.
The hook input of a subagent's tool call (`agent_id` in the input) is passed over, as it is on Claude Code.

An agent outside Claude Code SHALL be woken through the *[wake registry](../../../docs/glossary.md#wake-registry)*: by a *[harness adapter](../../../docs/glossary.md#adapter)* that names its harness — the bundled `codex` one — or by its own `cmd` entry (which gets the role, the number of events and a prompt) where the *bridge* ships no *adapter* for the harness.
Where the hook format differs, events MUST NOT be swallowed silently.
A resume that Codex refuses because another process holds the session ("active writer" — an open terminal or app keeps it through `codex app-server`) SHALL be read by the codex *adapter* as a live session: the events stay unread, the dispatcher logs one line naming the session as held, and it does not count as a failed wake.

#### Scenario: the owner's own turn on Codex
- **WHEN** the *owner* types a prompt into a Codex session while a chat event waits in its inbox
- **THEN** the turn's `UserPromptSubmit` hands nothing, the model answers the *owner*, and the turn's `Stop` is blocked with the event, which the model then answers as a request of its own
Test: `tests/test_hooks.py` (CodexInbox.test_the_owners_turn_gets_its_events_at_stop) — NEW

#### Scenario: a Codex turn starts
- **WHEN** a role runs on Codex and starts a turn
- **THEN** unread inbox events are part of the turn's context
Test: `tests/test_hooks.py` (InboxHook: codex, ConfirmGuard: codex), `tests/test_dispatch.py` (OwnCommand)

#### Scenario: the session is open in the terminal or the app
- **WHEN** a Codex role's session is held by an open terminal or the desktop app, and an event for the role arrives
- **THEN** the dispatcher's resume is refused with "active writer", the log names the session as held, the event stays unread, and no wake failure is counted
Test: `tests/test_dispatch.py` (CodexWake.test_an_active_writer_is_a_live_session) — NEW

#### Scenario: an answer arrives while a Codex session works
- **WHEN** a Codex role is working, and an `answer` arrives in its inbox
- **THEN** it is in the session's context after its next tool call, in the shape Codex's `PostToolUse` accepts, a peer's post in an *owner*'s turn is not handed over, and at the same turn's `Stop` the answer is handed once more, marked as a repeat; at the `Stop` of a later turn it is not
Test: `tests/test_hooks.py` (CodexPostToolUse) — NEW

### Requirement: Outbound connections only
The bridge SHALL run on the owner's machine and reach the chat server over outbound connections only (websocket and polling; without a live websocket — polling every tick).
Inbound connections from the chat server to the owner's machine MUST NOT be required.

#### Scenario: no websocket
- **WHEN** the chat server does not serve the websocket
- **THEN** the bridge polls channels every tick and delivers posts
NEW (upstream has no regression).
Test (the websocket path, live): `tests/test_link.py` (Real.test_serve_over_the_websocket)

### Requirement: The owner's reaction is an event
The owner's reaction on a role's post SHALL reach the role as a `reaction` event with meaning: 👍 — yes, ❌ — no, 👀 — seen.

#### Scenario: the owner puts 👍
- **WHEN** the owner puts 👍 on a role's post
- **THEN** the role's inbox gets a `reaction` event "yes"
Oracle: `chat-link.test.sh`. Test: `tests/test_link.py` (Real.test_owner_reaction_is_an_event)

### Requirement: A dead role token skips the role, not the connection
A connection's bot whose token the chat server refuses as invalid (HTTP 401/403 — a revoked or retired bot's token file left behind) SHALL be skipped when the connection comes up: one warning naming the role and the error, the role kept out of the bots, ids and handles, and the remaining roles of the connection come up and deliver as usual.
Any other failure of the probe (network, server error) is not "dead" — it keeps the connection in the retry queue as before.
A pass over the bots SHALL be isolated per bot: a bot's pass that fails is logged and the remaining bots, the "not delivered" warnings, the tick hooks and the heartbeat of that pass still run; the failed bot is retried on the next pass.

#### Scenario: a retired bot's token file stays behind
- **WHEN** the bridge starts with token files of three roles and one of them was revoked on the server
- **THEN** the connection comes up, the two live roles deliver, the log has one warning naming the dead role; the other roles lose nothing
NEW. Test: `tests/test_link.py` (DeadToken), `tests/test_link.py` (Real)

#### Scenario: one role's pass fails mid-connection
- **WHEN** during a pass one bot's channels call raises (the server refused this bot for the moment)
- **THEN** the other bots are passed in the same pass, the pass finishes its bookkeeping, and the failed bot is retried on the next pass
NEW. Test: `tests/test_link.py` (DeadToken)

#### Scenario: the server is down while the context builds
- **WHEN** the probe of any bot fails with a network error or a 5xx (not 401/403)
- **THEN** the connection is not declared up — it stays pending for the retry (the restart-after-server behaviour of "The bridge survives a restart of the chat server" is unchanged)
NEW. Test: `tests/test_link.py` (DeadToken)

### Requirement: A series of refused tokens alerts over a live connection
When the chat server refuses several role tokens of one connection with HTTP 401/403 — at least `AIMOST_401_ALERT_ROLES` distinct roles (default 3) seen in its passes — the bridge SHALL post one alert naming the connection, the roles and the revival steps into the admin channel (`ADMIN_CHANNEL`, default `admin-log`) of the default connection, or of any other live connection when the default is down or is the failing one; the alert repeats no sooner than `AIMOST_401_ALERT_COOLDOWN_S` (default 3600) after the last one.
A connection whose every token is refused at start SHALL fire the same alert on its second consecutive all-refused start (it stays in the retry queue either way; a successful start clears the counter).
Below the threshold the per-role warning of "A dead role token skips the role" stays the whole reaction.

#### Scenario: the server stops accepting every token
- **WHEN** a live connection's passes raise 401 for three of its role bots
- **THEN** one post appears in an admin channel of a connection whose tokens still work, naming the failing connection and that reissuing is required after the flag came back on; further passes of the same episode add no posts

#### Scenario: the bridge cannot start at all
- **WHEN** every token of a connection is refused twice in a row at start
- **THEN** the connection stays pending for retries and one alert reaches a live connection's admin channel

#### Scenario: the failing connection was the default one
- **WHEN** the alert must go out and the default connection's own tokens are refused
- **THEN** the alert is posted over another live connection, not lost
NEW. Test: `tests/test_link.py` (RefusedAlert)

### Requirement: A free session title is not a role
A session whose last title cannot name an inbox (it does not match `NAME_RE`: spaces, non-Latin letters, other punctuation) SHALL be treated as a session without a role: every hook (`inbox`, `ask-guard`, `confirm-guard`, `peer-guard`, `quote-guard`, the GitLab hook) passes it by without output and without an error.
Renaming a role session to such a title MUST NOT keep the previous role; renaming it back to a role name makes it that role again.

#### Scenario: a session is renamed to a title with spaces and Cyrillic
- **WHEN** the bridge is installed and a session's last title is `Release notes — черновик`
- **THEN** its `AskUserQuestion` is not blocked, and the inbox and guard hooks exit 0 with no output

#### Scenario: a role session takes a free title
- **WHEN** a session titled `flags` is renamed to `Release notes — черновик`
- **THEN** it has no role (not `flags`); renamed back to `flags`, it is the `flags` role again
Test: `tests/test_hooks.py` (RoleName.test_a_free_title_is_not_a_role), `tests/test_gitlab.py` (Hook.test_a_free_session_title_is_not_a_role)

### Requirement: A [streak](../../../docs/glossary.md#streak) of the same wake failure alerts the owner once
A single wake failure is ordinary and stays in the log.
When the same kind of wake (`-p`, resume, own command, adapter) fails for the same role `AIMOST_WAKE_ALERT_N` times in a row (5 by default, counted across dispatcher restarts) with no success between, the dispatcher SHALL log an `ALERT` line naming role, kind and streak, and post the owner one direct message from the role's bot; the same kind SHALL NOT re-alert sooner than `AIMOST_WAKE_ALERT_COOLDOWN_S` (3600 s).
A successful wake of that kind SHALL reset the streak.
Failing to post the alert MUST NOT stop the dispatcher.
The kinds include `courier`, the failures of the courier counted even when the model fallback woke the session.
When the role's bot cannot post the alert (the role names no connection, or the post failed), the dispatcher SHALL send it as the relay direct message the registry alerts use, once for that streak; the alert is never left only in `dispatch.log`.
After a change of the installed harness version the alert text of a `courier` streak SHALL name it; the alerts of the other kinds do not, because the courier is the part coupled to the harness's protocol.
Two streaks of one role that reach the threshold in the same pass SHALL give the owner one message, not two; each keeps its `ALERT` line.
A wake an adapter could not build (it failed to load, or raised) is an `adapter` failure; a role the adapter cannot resolve is not a failure — it is the "nobody to wake" case.

#### Scenario: the provider is down for the messenger
- **WHEN** the `-p` wake fails five passes in a row for a role with unread events
- **THEN** an `ALERT` line names the role, `-p` and the streak, and the owner gets one DM from the role's bot
- **AND** the sixth failure adds no message before the cooldown, while a success clears the streak
Test: `tests/test_dispatch.py` (WakeAlert)

#### Scenario: the role's bot cannot speak
- **WHEN** a streak reaches the threshold and the role's last event names no connection
- **THEN** the `ALERT` line is written and the relay direct message carries the alert once, and the next failure inside the cooldown adds none
Test: `tests/test_dispatch.py` (WakeAlert.test_the_relay_carries_an_alert_the_roles_bot_cannot)

#### Scenario: an adapter nobody can load
- **WHEN** a role's entry names an adapter that fails to import, wake attempt after wake attempt
- **THEN** the ALERT line names the kind `adapter` and the one-line reason, and the owner gets one DM
Test: `tests/test_dispatch.py` (Policy.test_a_broken_adapter_feeds_the_streak_and_the_pass_goes_on)

### Requirement: A role that cannot start is reported at once, by its own bot
For an adapter that reports liveness, the dispatcher SHALL ask the adapter's `live` once a settle time after a resume (`AIMOST_WAKE_SETTLE_S`, 60 s by default), on its first pass after that time; an answer `none` with the inbox cursor not moved SHALL make the resume a failure of the role, reported at once — not after a streak.
The report SHALL come from the role's own bot: a reply in the thread of every unread chat post that waits for the role, saying that the role could not start and that its owner is told, and one direct message to the owner naming the role, the post it could not answer and the adapter's hint for starting the role by hand.
A repeated failure SHALL NOT repeat the report until new events arrive for the role; the retries keep their floor of the requirement "Waking an idle or closed session", and the failure counts toward the streak as before.
A role whose session is live at the settle time (idle, busy or waiting for a person), and a liveness query that does not answer, SHALL NOT be reported: the former is starting or working, the latter gives no verdict, and the check window judges it as today.
A role without its own bot reports through the relay's direct message to the owner only.

#### Scenario: the session is stopped at once
- **WHEN** a colleague mentions `ops`, the dispatcher resumes it, and the harness stops the session within seconds
- **THEN** about a minute after the resume the bot of `ops` replies in the colleague's thread that `ops` could not start and its owner is told, and the owner gets one direct message from the same bot with the start hint
Test: `tests/test_dispatch.py` (DeadResume.test_a_resume_that_died_is_reported_in_the_thread_and_to_the_owner)

#### Scenario: no new events, no new report
- **WHEN** the next resume of `ops` fails the same way and no new event has arrived
- **THEN** no new reply and no new direct message is sent
Test: `tests/test_dispatch.py` (DeadResume.test_a_second_failure_without_new_events_reports_nothing)

#### Scenario: the session lives but has not read yet
- **WHEN** at the settle time the adapter says the role is idle, busy or waiting, or the query does not answer
- **THEN** nothing is reported and the check window judges the wake as today
Test: `tests/test_dispatch.py` (DeadResume.test_a_live_session_is_not_reported)

### Requirement: A role with two live sessions is not woken, and its owner is told at once which is which
When an adapter's `sessions()` reports more than one live session named after a role that has unread events, the dispatcher MUST NOT nudge or resume the role: the events SHALL wait in the inbox, and a live session of the role takes them through its own hooks on its next turn.
At the first pass that sees it, the owner SHALL get one direct message from the role's own bot telling the sessions apart, one line each from the adapter's rows: the `session_id`, whether it is in the background or in a terminal, its `cwd`, when it started and when it was last active, as far as the adapter gives them, and which one to keep — the one active last — and that the others are to be stopped; the message repeats only when new events arrive and the role still has more than one session.
The decision log SHALL record `wake-skipped` with the reason `ambiguous`.
A row of `sessions()` MAY carry `session_id`, `started_at` and `last_active_at`; the bundled `claude` adapter gives them.
`aimost setup --check` SHALL list such a role as a failure naming its sessions.
An adapter without `sessions()` cannot tell, and its roles are woken as before.

#### Scenario: a session and its copy
- **WHEN** `sessions()` reports two live rows named `ops` — one in a terminal active a minute ago, one in the background idle for an hour — and a chat message arrives for `ops`
- **THEN** no nudge and no resume is sent, the bot of `ops` sends the owner one direct message with a line per session and the advice to keep the one in the terminal, and the decision log has `wake-skipped` with `ambiguous`
Test: `tests/test_dispatch.py` (Ambiguous.test_two_sessions_are_neither_nudged_nor_resumed_and_the_owner_is_told)

#### Scenario: no new events
- **WHEN** the next pass finds the same two rows and no new events
- **THEN** no second message is sent
Test: `tests/test_dispatch.py` (Ambiguous.test_no_new_events_no_second_message)

#### Scenario: one session again
- **WHEN** one of the two sessions is stopped and a new event arrives
- **THEN** the role is woken as before
Test: `tests/test_dispatch.py` (Ambiguous.test_one_session_again_is_woken_as_before)

### Requirement: Setup checks and fixes the first-run chain
`aimost setup --check` SHALL verify the first-run chain of the bridge on this machine and print one line per failure, each naming the command that fixes it: the plugin installed and enabled in Claude Code and at its newest cache version; each running bridge service started from the same code the plugin cache points at; the role admitted in `SESSIONS` and listed in the wake registry; the role's session settings accepting inbound messages (`crossSessionInbound`).
`--check` SHALL also name it when the registry is written in a shape the running dispatcher cannot read (a migrated file under lagging code — exactly the state the registry requirement refuses to create at write time, which a later unit or cache rollback recreates), with `aimost setup --fix` as the repair.
The comparison has the registry requirement's reference — `install.unit_version` of the dispatch unit against `__version__` — and the shape the running dispatcher cannot read has a fixed floor: the first release whose dispatcher reads a TOML registry, named in the check code as the constant `TOML_REGISTRY_FIRST_RELEASE` (the release that ships this change), not re-derived at run time; where the unit's version is unknown (no unit, launchd, a hand-run dispatcher) `--check` says it cannot tell rather than guessing.
`aimost setup --check` SHALL also say, for every bundled adapter and for every adapter a wake-registry entry names, which of the guards' harness facts it does not name — `WRITE_TOOLS`, `READ_TOOLS`, `role_of`, `turn_origin`, `refuse` — and what that leaves unguarded in plain words (without `WRITE_TOOLS` the peer guard is not enforced for that harness; without `role_of` no session of it is found to be a role and no guard applies; without `READ_TOOLS` a peer turn refuses every tool but the writing ones; without `turn_origin` the guards decide on the marks alone; without `refuse` a refusal has the Claude Code form), MUST NOT print a harness as guarded when its adapter lacks `WRITE_TOOLS` or `role_of`, and MUST exit non-zero for a harness left unguarded, as it does for any other gap.
`aimost setup --fix` SHALL perform the idempotent half — rewrite a lagging service unit to the current code line and restart it, and add a missing wake-registry entry through the same write as `aimost wake add` (the registry keeps exactly one writer) — and then print what it MUST NOT do for the person (writing Claude Code settings, the connection file, the bot token, server-side registration) as the exact commands to run.

#### Scenario: the units lag behind the plugin
- **WHEN** a service unit runs `PYTHONPATH` of an older release than the plugin cache
- **THEN** `--check` names the mismatch and `aimost setup --fix` rewrites the unit and restarts the service, once more `--check` passes
Test: `tests/test_setup.py` (a stale unit fixture)

#### Scenario: a wake word nobody ships
- **WHEN** `--check` runs on a machine without the plugin, or enabled but older than its cache
- **THEN** the failure line names the plugin install or update command
Test: `tests/test_setup.py` (a bare-install fixture)

#### Scenario: the session holds inbound messages
- **WHEN** the role's session settings leave inbound messages for a person to review
- **THEN** `--check` says so and names `crossSessionInbound` and the file to set it in; `--fix` does not write there
Test: `tests/test_setup.py` (a settings fixture)

#### Scenario: what fix refuses to do
- **WHEN** the role has no connection or no wake-registry entry
- **THEN** `--fix` adds the registry entry and prints the connection step as the exact command, touching no token and no connection file
Test: `tests/test_setup.py`

#### Scenario: a harness without the guard's facts
- **WHEN** the wake registry names the adapter `gemini`, which defines none of the five, and `--check` runs
- **THEN** it prints that the peer guard is not enforced for `gemini` sessions and that the guards there decide on the marks alone, and the exit status is non-zero, as for any other gap
Test: `tests/test_setup.py` (GuardCheck.test_an_unguarded_harness_is_named)

#### Scenario: the bundled adapters name their facts
- **WHEN** `--check` runs with the bundled `claude` and `codex` adapters only
- **THEN** it prints no line about unguarded harnesses
Test: `tests/test_setup.py` (GuardCheck.test_bundled_adapters_are_guarded)

### Requirement: Every delivery decision leaves one record in the decision log
The [bridge](../../../docs/glossary.md#bridge) SHALL write one record of the [decision log](../../../docs/glossary.md#decision-log) for every decision it, the inbox, the dispatcher or a delivery hook takes about a post, naming the decision by a reason code, the role, the connection, the post id and thread id where the decision concerns a post, and the inbox line number where an event exists.
The codes are: `routed` (a post reached a role's inbox, with the rule that matched), `not-routed` (with `no-rule`, `muted`, `edge-paused`, `loop-guard`, `unknown-addressee`, `command-not-from-edge` or `press-not-attested` as the reason), `excluded-role` (once per bridge start for a role the connection's `EXCLUDE` names), `event-written` (with the line number and whether the event is held), `held` and `released` (working hours), `peer-deferred` (a peer's post not handed over in an owner's turn), `wake-sent` (the kind, the adapter and the result — `ok`, `failed` or `timeout`), `wake-skipped` (with `mode-cli`, `cli-no-live`, `busy`, `waiting`, `served`, `relaunch-off`, `relaunch-warn`, `nobody`, `adapter-error`, `silent` or `unknown-fields` as the reason), `wake-verdict` (`read` or `not-read` with the seconds) and `read` (the line range an acknowledgement moved the cursor over, and who read).
A post that nobody could have expected to reach a role — talk between people, a bot's post that does not mention the role — SHALL leave no record; a command post refused for its author (`command-not-from-edge`) and a question or confirmation post whose properties claim a press that has no record of the edge (`press-not-attested`, once per post) are not such posts and leave one.
A skipped wake SHALL be recorded once per role and batch of unread events, not once per [dispatcher pass](../../../docs/glossary.md#dispatcher-pass).
A record SHALL carry a schema version, a time and a one-line reason in words, and MUST NOT carry the text of a message beyond a preview of at most 80 characters taken after redaction.

#### Scenario: a post to a role whose mode is cli
- **WHEN** a person mentions the role's bot, and the role's mode is `cli`
- **THEN** the log has a `routed` record with the post id and `mention`, an `event-written` record with the inbox line, and a `wake-skipped` record with `mode-cli` naming the mode's source
- **AND** no `wake-sent` record exists for that line
Test: `tests/test_link.py` (Trace.test_routed_to_a_cli_role), `tests/test_dispatch.py` (Trace.test_cli_role_is_skipped_once_per_batch)

#### Scenario: a post nobody was meant to get
- **WHEN** two people talk in a thread of a channel no role owns, and one post mentions a name that is not in the chat
- **THEN** the talk leaves no record, and the mistyped name leaves a `not-routed` record with `unknown-addressee`
Test: `tests/test_link.py` (Trace.test_people_talk_leaves_nothing, Trace.test_unrouted_owner_post_no_rule_and_unknown_addressee)

#### Scenario: a thread guarded against a loop
- **WHEN** the loop guard stops the seventh agent post in a row of a thread
- **THEN** a `not-routed` record with `loop-guard` names the post and the thread, and a post stopped by the edge's pause mark leaves `edge-paused`
Test: `tests/test_link.py` (Trace.test_loop_guard_and_edge_pause)

#### Scenario: a bot writes a press into its own question
- **WHEN** a session patches its own question post so that its properties claim an answer, and the edge has no record of a press on it
- **THEN** no `answer` event reaches the inbox, and one `not-routed` record `press-not-attested` names the post
Test: `tests/test_waiting.py` (Attested.test_a_bot_patched_answer_does_not_reach_the_inbox, Attested.test_one_report_per_post)

#### Scenario: a post held for the working hours, then released
- **WHEN** a colleague's post arrives outside a role's `HOURS`, and the hours open later
- **THEN** a `held` record names the schedule at the time of the post, and a `released` record at the opening, before the `wake-sent` record
Test: `tests/test_inbox.py` (Trace.test_held_and_released), `tests/test_dispatch.py` (Trace.test_wake_after_release)

#### Scenario: the session reads
- **WHEN** a session acknowledges its unread events
- **THEN** one `read` record names the line range and the reader, written after the cursor moved
Test: `tests/test_inbox.py` (Trace.test_read_follows_the_cursor)

### Requirement: The decision log never costs a delivery
Writing a record SHALL be a bounded local append that does no network call and waits for no lock, and a failure of any kind — an unwritable or full directory, a bad value in a field, a bug in the writer — MUST NOT stop, delay or change a delivery, a wake, an acknowledgement or a hook's answer: the writer swallows it, and names the first failure of an hour on its process's error stream.
The log SHALL be on unless `AIMOST_TRACE=0`.
A record SHALL be one line of at most 4000 bytes written by one system call, so that the bridge, the dispatcher and the sessions' hooks, which are separate processes, append to one file without losing or splicing a line.
A reader MUST skip a line it cannot parse.

#### Scenario: the trace directory is unwritable
- **WHEN** the directory of the log is read-only while a post is delivered and an unread event is acknowledged
- **THEN** the event is in the inbox, the cursor moves, the wake runs as without a log, and one stderr line names the failure
Test: `tests/test_trace.py` (WriterFailure.test_failure_never_reaches_the_caller), `tests/test_link.py` (Trace.test_delivery_survives_a_dead_log)

#### Scenario: three processes append at once
- **WHEN** three processes write a thousand records each into one log
- **THEN** every record is whole and parses, and none is lost
Test: `tests/test_trace.py` (Concurrent.test_appends_do_not_splice)

### Requirement: The decision log is bounded and private
The log SHALL live under the state directory in `trace/`, a directory of mode 0700 with files of mode 0600, as `decisions.jsonl` and at most two rotated files; a writer that finds the current file at or above the cap (2 MiB by default, `AIMOST_TRACE_MAX_BYTES`) rotates it, the oldest rotated file is dropped, and a writer that cannot take the rotation lock without waiting appends and goes on.
Every string of a record SHALL be redacted before it is written: email addresses, credential-shaped words, `key=value` secrets, URLs carrying credentials, private-key blocks, and any value the bridge itself holds as a token or secret; the preview (`AIMOST_TRACE_PREVIEW`, 80 characters by default, `0` for none) is cut after redaction.
No record SHALL carry a launch command line or a wake prompt.

#### Scenario: a post with a secret in its text
- **WHEN** a post whose text holds an email address and a `token=…` pair is delivered
- **THEN** the records hold the preview with `<email>` and `token=<redacted>`, never the original words
Test: `tests/test_trace.py` (Redact)

#### Scenario: the log reaches its cap
- **WHEN** the current file reaches the cap
- **THEN** it becomes the first rotated file, the next record starts a new one, and the total stays within three files of the cap
Test: `tests/test_trace.py` (Rotation)

### Requirement: A [harness adapter](../../../docs/glossary.md#adapter) owns the way its sessions launch
A harness *[adapter](../../../docs/glossary.md#adapter)* is named knowledge of one coding-agent harness.
Given a role name it returns the command that resumes that role's session and the directory to run it in.
Only when the harness can say it, it also tells whether the session is live, which sessions of the harness are live, and how a live idle one is told to read its inbox.

**Capabilities.** The interface names what the *[bridge](../../../docs/glossary.md#bridge)* needs from a harness as capabilities, each one an optional function:
- the state of the role's session (`live`, `sessions`);
- delivery to a live idle session (`nudge`);
- bringing back a closed one (`wake`);
- finding which harness session the role is (`find`);
- the hint of how the *[owner](../../../docs/glossary.md#owner)* starts it by hand (`hint`).

A function an *adapter* does not have is a shape of its harness, never a failure.
Delivery at the end of a turn (the *bridge*'s Stop hook holding the turn while events wait) is likewise a shape: a harness whose hooks cannot hold the stop gets its events at its next turn or by `nudge`.
The dispatcher asks what an *adapter* can do and MUST NOT branch on which harness it is, by name or by any property of one harness: not for *[liveness](../../../docs/glossary.md#liveness)*, not for the nudge, not for the list of sessions.

**A harness with nothing.** A harness with none of state, delivery and bringing back still works.
Its own hooks read the inbox on the role's next turn, and the events are delivered fire-and-forget.
An *adapter* without `wake` answers a closed role as `None` does — "nobody to wake" with the *adapter*'s hint.

**The answers.**
- `live(name)` answers `none`, `idle`, `busy` or `waiting`, or `None` when the query did not answer.
  `idle` is the *adapter*'s word that the session may be told to read its inbox now, so an *adapter* whose harness shows a session busy after its turn ended answers `idle` for it.
- `sessions()` answers the harness's live sessions as a list of rows, or `None` when the query did not answer.
  Each row has `name`, `status` (`idle`, `busy` or `waiting`), `waiting_for`, `cwd`, `background` (nobody reads its terminal) and `role_session` (it was started as an agent role).
  The *bridge* ignores a field it does not know.
- A harness without `sessions` has no *[bot](../../../docs/glossary.md#bot)* status, no waiting *[reminder](../../../docs/glossary.md#reminder)* and no `chat` default for its sessions, which is a shape.
- `nudge(name, text, *, fallback=False)` tells a live idle session to read its inbox.
  It answers `ok`, `target` (the session is not there) or `fault` (the way itself is broken), alone or with a one-line note for the *owner*'s alert.
- After a `fault` the dispatcher calls `nudge` again with `fallback=True` when the *adapter*'s signature accepts that; an *adapter* without `nudge` leaves a live session to its own hooks.

**The nudge.** How a nudge travels is the *adapter*'s own: the contract names no mechanism, and the dispatcher MUST NOT start the courier, a model run or any harness's program to deliver one.
That a nudge worked is harness-neutral: the role's *[inbox cursor](../../../docs/glossary.md#inbox-cursor)* moved, judged by the dispatcher whatever the *adapter* answered.
The streaks, the alerts, the floors and the order of the two tries stay with the dispatcher.

**Only through the functions.** The dispatcher MUST reach a session of any harness, Claude Code included, only through these functions: it MUST NOT read a harness's session list, registry or transcripts itself.
Whatever module discovery finds under a harness's name — a file in the *adapters* directory shadowing the bundled one included — is the one whose functions the dispatcher asks.

**What the session is told.** The dispatcher hands the entry's `model` and `args` and the count of unread events to the *adapter*.
The *adapter* maps them where its harness expects them (each harness names its model flag differently) and composes what the session is told to read — its own *[wake](../../../docs/glossary.md#wake)* word, carried however that harness takes it.
`claude` resumes with the plugin's command by its full name, `/ai-most:inbox`: a bare `/inbox` given as the first prompt of a background resume (`claude --bg --resume`) is not resolved to the plugin's command, and the session answers "Unknown command".
The unread count rides in the words only of *adapters* whose wake word names it.

**Fire-and-forget.** An *adapter* without *liveness* is fire-and-forget: the dispatcher relies on the session reading its inbox, and absence of *liveness* is a shape of a harness, not a failure.
A fire-and-forget launch is started detached: the dispatcher starts the command and does not await it or judge its exit code.
The *inbox cursor* is the whole proof, and no launch timeout applies to it (the short timeout and its verdict stay with black-box `cmd` entries).

**Before the hand-off.** A detached launch reports only what is observable before the hand-off: the *adapter* pre-checks that its harness executable exists.
Its absence is an `adapter` wake failure of that role, named in the log, because enqueuing a transient unit whose process never starts reports success.
After the hand-off the cursor verdict is the whole judge.

**The streak.** The streak counts launch failures, and one new cursor rule:
- for a harness that reports *liveness* today's rule holds: a resume that started and never read its inbox leaves the streak alone (only a failed launch counts);
- for a harness that cannot report *liveness* the cursor is the only evidence, so a detached `adapter` wake whose cursor did not move within the check window counts toward the streak as an `adapter` failure of that role.

**The bundled *adapters*.** The *bridge* SHALL bundle an *adapter* for every harness it ships support for, as the fallback that lets it work without any plugin.
They are `claude` (the session registry and transcripts of Claude Code) and `codex` (the sessions recorded by that CLI, resumed with `codex exec resume`).
The bundled `claude` *adapter* keeps the *bridge*'s own resume, *liveness* and nudge; the nudge is its private implementation, the courier and the model messenger, which work because Claude Code has a cross-session message tool, and no other *adapter* uses them.
It takes on nothing from the life of a session — no work home, no tab, no choice of surface — which belongs to whoever installs an *adapter* of their own under that name.

**Minimal.** The bundled set is minimal and stays minimal: a launch a `cmd` entry can express is expressed by a `cmd` entry.
An *adapter* — bundled or third-party — earns its place only by the answers a `cmd` cannot give: *liveness*, resolution of the role's name, the *adapter*'s own hint.
A launch surface a person chooses (a tab manager, a remote shell) is that person's *adapter*, discovered exactly like any other — the *bridge* ships no surface preferences.

**Resolving the role.** The *adapter* resolves the role to the harness's own session only through what the *bridge* itself recorded, not through the harness's memory.

**The codex map.** The `codex` *adapter* keeps its own map of role to session under the *bridge*'s state directory, and a resume resolves through that map alone.
The map has two writers: an *adapter* resume keeps the entry it resolved through, and a codex session joins the map when it first speaks to the *bridge* through its hook — the hook names the session and the role.
A session that never spoke to the *bridge* has no entry in the map and is no session of that name for the *bridge*.

**The codex directory.** A codex session is recorded in the directory it was started in, and a resume sees it only from that directory, so a codex entry pins it in its `args` (e.g. `-C <dir>`).
A resume with no pinned directory is reported as no session of that name, not as a guess.

**No session in the map.** When the map holds no session for the role, the role is reported the way an unlisted role is — the "nobody to wake" direct message carrying the *adapter*'s hint as the start command — and resuming whatever the harness recorded last would wake somebody else's session.
A role of a fire-and-forget harness is treated as closed — its events wait for its own hooks or for the closed launch.

**Discovery and failure.** *Adapters* are discovered in order: `$AIMOST_ADAPTERS_DIR`, then `~/.config/aimost/adapters/`, then the bundled ones; a third-party *adapter* needs no base class and no version pin.
An *adapter* that fails to load or raises SHALL leave its role unwoken with a one-line reason in the dispatch log and MUST NOT stop the dispatcher or other roles.
The failure counts toward the streak that "A streak of the same wake failure alerts the *owner* once" DMs the *owner* about.

#### Scenario: a harness the bridge never heard of
- **WHEN** a wake entry names an *adapter* importable only from `$AIMOST_ADAPTERS_DIR`
- **THEN** the role is woken by that *adapter*'s command, and no *bridge* code changed for it
Test: `tests/test_adapters.py` (FixtureAdapter)

#### Scenario: a harness with no live-session list
- **WHEN** a `codex` role is closed and gets unread events
- **THEN** the dispatcher runs the resume command once and relies on the inbox read, not on a *liveness* check
Test: `tests/test_adapters.py` (CodexAdapter)

#### Scenario: the harness has a capability the bridge never anticipated
- **WHEN** an *adapter* module carries optional capabilities the dispatcher does not implement (a context budget, a sandbox placement, anything added after this requirement)
- **THEN** the dispatcher uses what it knows and the *adapter* still loads and wakes; a capability becomes dispatcher-visible only when a new requirement names it
Test: `tests/test_adapters.py` (FixtureAdapter)

#### Scenario: no codex session behind the role's name
- **WHEN** a `codex` role is closed and the *adapter*'s map of role to session holds no session for that name — it was never resumed by the *adapter* and never spoke to the *bridge* through its hook — whatever the harness itself recorded
- **THEN** the role is not woken and the *owner*'s "nobody to wake" DM carries the *adapter*'s hint; the harness's most recent session is never resumed in its place
Test: `tests/test_adapters.py` (CodexAdapter)

#### Scenario: a detached launch that started but never read
- **WHEN** a fire-and-forget *adapter*'s wake launched cleanly and the *inbox cursor* stayed put within the check window, attempt after attempt
- **THEN** each such wake is an `adapter` failure of that role toward the streak, while a NOT-read resume of a *liveness* harness (a `claude` resume included) still leaves the streak alone
Test: `tests/test_dispatch.py` (WakeAlert)

#### Scenario: an adapter file shadows the bundled claude adapter
- **WHEN** `$AIMOST_ADAPTERS_DIR` holds a `claude.py` whose `live` answers `busy` for a role while `claude agents` shows it idle
- **THEN** the dispatcher treats the role as busy; and with a `claude.py` that has no `live` the role is treated as closed and fire-and-forget
Test: `tests/test_adapters.py` (Shadow)

#### Scenario: an unlisted role
- **WHEN** a role that is not in the *[wake registry](../../../docs/glossary.md#wake-registry)* has unread events, and the installation names no default *adapter*
- **THEN** its *liveness* is asked of the *adapter* discovery finds under the name `claude`, as for a listed role that names no *adapter*

#### Scenario: the installation's default adapter
- **WHEN** `AIMOST_DEFAULT_ADAPTER=codex` is set, a role `foo` is not in the *wake registry* and has unread events, and a second role `bar` is listed with no *adapter* named
- **THEN** both are asked of the *adapter* discovery finds under the name `codex`, and the "nobody to wake" DM of a closed `foo` carries the `codex` hint, never `claude -n foo`; an entry naming `claude` still uses `claude`
Test: `tests/test_adapters.py` (Shadow)

#### Scenario: the installation's default relaunch
- **WHEN** `AIMOST_DEFAULT_RELAUNCH=on` is set, and unread events arrive for two listed closed roles, one entry with no `relaunch`, the other with `relaunch = "warn"`
- **THEN** the first is resumed and the second is not launched and earns the "nobody to wake" DM with the start hint; with the setting absent the first is not launched either (`warn`); an unlisted role is never launched by this setting
Test: `tests/test_dispatch.py` (Wake) Test: `tests/test_adapters.py` (Shadow)

#### Scenario: five roles, one query
- **WHEN** five roles of the bundled `claude` *adapter* have unread events in one *[dispatcher pass](../../../docs/glossary.md#dispatcher-pass)*
- **THEN** `claude agents --json` is run once, and the answers of `live` and `sessions` of that pass come from that one list
Test: `tests/test_dispatch.py` (Wake)

#### Scenario: the nudge verdicts
- **WHEN** an *adapter*'s `nudge` answers `target`, then `fault`
- **THEN** the first is a failure of kind `-p` and nothing else is run; the second is a failure of kind `courier`, and `nudge(..., fallback=True)` is called when the *adapter* accepts the keyword
Test: `tests/test_dispatch.py` (Courier)

#### Scenario: a harness other than Claude Code has a nudge
- **WHEN** a live idle session of an *adapter* that is not `claude` and has `nudge` has unread events
- **THEN** the dispatcher asks that *adapter*'s `nudge`, starts no courier and runs no `claude`, and judges the nudge by the *inbox cursor*
Test: `tests/test_dispatch.py` (Courier)

#### Scenario: a harness without a nudge
- **WHEN** a live idle session of an *adapter* that has `live` but no `nudge` has unread events
- **THEN** nothing is sent to it and the log says its own hooks deliver
Test: `tests/test_adapters.py` (FixtureAdapter)

#### Scenario: a closed Claude Code session is resumed with the plugin's full command name
- **WHEN** a closed role of the bundled `claude` *adapter* has unread events and its entry allows *[relaunch](../../../docs/glossary.md#relaunch)*
- **THEN** the launch line ends with `/ai-most:inbox`, not with a bare `/inbox`, and a turn started by it counts as a *[wake](../../../docs/glossary.md#wake)*
Test: NEW — `tests/test_adapters.py` (ClaudeAdapter wake line), `tests/test_turn_origin.py` (the namespaced command is a wake)

### Requirement: A launch of an adapter starts in an environment the dispatcher chose
The dispatcher SHALL start every launch of an [adapter](../../../docs/glossary.md#adapter), closed or detached, in one environment built by one rule, chosen by the owner with `AIMOST_LAUNCH_ENV`: `all` (the default) — the dispatcher's whole environment except the provider and credential variables of the adapters in use and the names or prefixes the owner lists in `AIMOST_LAUNCH_ENV_DROP`; `listed` — only the bridge's own variables (`PATH`, `PYTHONPATH`, `AIMOST_*`), the owner's session environment (`HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG`, `LC_*`, `TZ`, `TMPDIR`, `XDG_*`, `SSH_AUTH_SOCK`, `DBUS_SESSION_BUS_ADDRESS`, `DISPLAY`, `WAYLAND_DISPLAY`, `XAUTHORITY` and the proxy variables `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` in either case) and the names or prefixes the owner lists in `AIMOST_LAUNCH_ENV_KEEP`.
In both, `AIMOST_ROLE` names the role, and a provider or credential variable of an adapter in use is never passed, even when a keep list names it.
A name list is separated by commas or spaces, and a name ending in `*` is a prefix.
The default passes everything else because a [harness daemon](../../../docs/glossary.md#harness-daemon) that such a launch starts passes its environment on to every session it hosts later, the owner's own included, and what a session needs differs between machines (an ssh agent, a proxy, a company's certificates, a temporary directory); `listed` is for an owner who wants nothing unlisted to pass.
`docs/adapters.md` SHALL state both rules, the default lists and examples of variables a machine may need to keep.
The provider a role's session runs on SHALL be selected by the role's settings (`--settings`, the file that `AIMOST_WAKE_SETTINGS` resolves for the role, `AIMOST_WAKE_ARGS`), never by process variables of the launch: a harness that hosts the session in a harness daemon does not pass the launching process's gateway variables on to the session.
The entry's own `cmd` keeps the dispatcher's environment with the `AIMOST_WAKE_*` variables (its documented shape), and the launches of the messenger and the courier keep the environments the requirements about them give.
An adapter MAY name its harness's provider and credential variables (`PROVIDER_ENV`, names and prefixes; the bundled `claude` names `ANTHROPIC_*`, `CLAUDE_CODE_USE_*`, `AWS_BEARER_*` and `CLAUDE_CODE_OAUTH_TOKEN`); when the dispatcher's own environment carries such a variable of an adapter in use, it SHALL log once at start the names — never the values — and that launches of adapters do not pass them on.

#### Scenario: a gateway in the dispatcher's unit
- **WHEN** `AIMOST_LAUNCH_ENV` is not set, the dispatcher's environment carries `ANTHROPIC_BASE_URL`, `ANTHROPIC_API_KEY`, `SSH_AUTH_SOCK` and an unrelated unit variable, and a closed `claude` role is resumed
- **THEN** the process the launch starts has neither `ANTHROPIC_*` variable, holds `SSH_AUTH_SOCK`, the unrelated variable and `AIMOST_ROLE` with the role's name, and the start-up log named the two provider variables without their values (the `claude` adapter names them)
Test: `tests/test_dispatch.py` (LaunchEnv.test_a_closed_launch_drops_the_provider_variables_and_keeps_the_rest, LaunchEnv.test_the_start_up_line_names_provider_variables_never_values)

#### Scenario: the owner drops a variable
- **WHEN** `AIMOST_LAUNCH_ENV_DROP` is `DISPLAY, GTK_*` and the dispatcher's environment carries `DISPLAY` and `GTK_MODULES`
- **THEN** the launched process has neither
Test: `tests/test_dispatch.py` (LaunchEnv.test_the_owner_drops_a_variable)

#### Scenario: only the listed variables
- **WHEN** `AIMOST_LAUNCH_ENV` is `listed`, `AIMOST_LAUNCH_ENV_KEEP` is `NODE_EXTRA_CA_CERTS, ANTHROPIC_BASE_URL`, and the dispatcher's environment carries both, `SSH_AUTH_SOCK` and an unrelated variable
- **THEN** the launched process holds `NODE_EXTRA_CA_CERTS` and `SSH_AUTH_SOCK`, and neither the unrelated variable nor `ANTHROPIC_BASE_URL`
Test: `tests/test_dispatch.py` (LaunchEnv.test_only_the_listed_variables)

#### Scenario: the two launch paths agree
- **WHEN** one role is launched by a liveness adapter and another by a fire-and-forget adapter
- **THEN** the two processes' environments are the same mapping except for `AIMOST_ROLE`
Test: `tests/test_dispatch.py` (LaunchEnv.test_closed_and_detached_launches_share_one_environment)

#### Scenario: an own command keeps its environment
- **WHEN** a role's entry carries a `cmd`, `AIMOST_LAUNCH_ENV` is `listed`, and the dispatcher's environment holds a variable outside the list
- **THEN** the command sees that variable and the `AIMOST_WAKE_*` variables
Test: `tests/test_dispatch.py` (LaunchEnv.test_an_own_command_keeps_the_dispatcher_environment)

### Requirement: The memory cap applies to what it bounds
A launch whose command is the session itself (a detached *adapter* unit, a `cmd` entry, the messenger, the courier) SHALL run under the memory cap `AIMOST_WAKE_MEM`.
A launch of an *[adapter](../../../docs/glossary.md#adapter)* that declares `HANDS_OFF = True` — its command only hands the session to a *[harness daemon](../../../docs/glossary.md#harness-daemon)* and exits — SHALL run in a scope of its own, out of the dispatcher's service cgroup, without a memory cap: the scope holds the client and not the session.
Such an *adapter* MAY name the user unit that hosts its *harness daemon* (`DAEMON_UNIT`); where a user systemd exists, the dispatcher SHALL start that unit before the launch when it is not active, so that the sessions live under the unit's cap and not in the scope of whichever launch came first.
The unit failing to start MUST NOT stop the launch; the dispatcher's log SHALL name the failure.
`aimost setup` SHALL install the bundled unit `aimost-claude-daemon.service`, which runs `claude daemon run` under `MemoryMax` = the setting `bg-mem` and `MemorySwapMax=0` and restarts it when it exits; the bundled `claude` *adapter* declares `HANDS_OFF` and names that unit.
The setting `bg-mem` SHALL be read from `AIMOST_BG_MEM`, else the file `<config>/bg-mem`, else `50%`; its value is a size or a share of the machine's memory that systemd takes for `MemoryMax` (`24G`, `40%`) or `off`.
`aimost wake bg-mem <size>` SHALL write the file, render the unit with the new size and apply it to the running unit without restarting it; `off` SHALL remove the unit's file, and the dispatcher SHALL then start no unit (a running one is left as it is).
A value that is neither a size nor `off` SHALL be refused with exit code 64 and change nothing.

#### Scenario: the client of a hands-off launch
- **WHEN** a role of the `claude` *adapter* is resumed where a user systemd exists
- **THEN** the launch runs under `systemd-run --scope` with neither `MemoryMax` nor `MemorySwapMax`
Test: `tests/test_dispatch.py` (Scope.test_a_hands_off_launch_has_no_cap)

#### Scenario: the daemon's unit is started first
- **WHEN** a role of the `claude` *adapter* is resumed and `aimost-claude-daemon.service` is not active
- **THEN** the dispatcher runs `systemctl --user start aimost-claude-daemon.service` before the launch, and the launch follows
Test: NEW `tests/test_dispatch.py` (Scope.test_the_daemon_unit_is_started_before_a_hands_off_launch)

#### Scenario: the unit does not start
- **WHEN** starting `aimost-claude-daemon.service` fails
- **THEN** the role is still resumed and the dispatcher's log carries one line naming the unit
Test: NEW `tests/test_dispatch.py` (Scope.test_a_failed_daemon_unit_does_not_stop_the_wake)

#### Scenario: the unit carries the owner's cap
- **WHEN** `aimost setup` runs with `AIMOST_BG_MEM=32G`
- **THEN** the installed `aimost-claude-daemon.service` carries `MemoryMax=32G` and `MemorySwapMax=0`; without the variable and the file it carries `MemoryMax=50%`
Test: NEW `tests/test_setup.py` (Units.test_the_daemon_unit_carries_the_cap)

#### Scenario: the owner changes the cap
- **WHEN** the unit runs with `50%` and the *[owner](../../../docs/glossary.md#owner)* runs `aimost wake bg-mem 24G`
- **THEN** `<config>/bg-mem` holds `24G`, the unit's file carries `MemoryMax=24G`, `systemctl --user set-property aimost-claude-daemon.service MemoryMax=24G` runs, and the unit is not restarted
Test: NEW `tests/test_dispatch.py` (BgMem.test_a_new_size_applies_without_a_restart)

#### Scenario: the cap is switched off or mistyped
- **WHEN** the *owner* runs `aimost wake bg-mem off`, or `aimost wake bg-mem lots`
- **THEN** with `off` the unit's file is gone and a later resume starts no unit; with `lots` the command exits 64 and nothing changes
Test: NEW `tests/test_dispatch.py` (BgMem.test_off_and_a_bad_value)

#### Scenario: the session is the process
- **WHEN** a role of a fire-and-forget *adapter* is launched, or a `cmd` entry runs
- **THEN** the transient unit or scope carries `MemoryMax=4G` and `MemorySwapMax=0` (or `AIMOST_WAKE_MEM`)
Test: `tests/test_dispatch.py` (Scope.test_a_session_that_is_the_process_keeps_its_cap)

### Requirement: The wake registry belongs to the bridge and is written through its CLI
The entries the dispatcher may wake SHALL live in one registry owned by the bridge at `paths.wake_list()` (`$AIMOST_WAKE_LIST` overrides), holding per entry: `name` (required), `adapter`, `model`, `args`, `cmd`, `relaunch`; `args` and `cmd` are argv arrays, never shell strings; `relaunch` takes `on`, `off` or `warn` (absent = `warn`) and says what a closed role's session gets: `on` resumes it, `off` leaves its events waiting in silence, `warn` launches nothing and does not keep that silence quiet (the waking requirement owns the behavior).
The field is asked only of entries that can be resumed — those whose launch is an adapter reporting liveness; a `cmd` entry and an adapter with no liveness are woken by their very launch, so `relaunch` is never asked of them.
An entry's `cmd` takes the launch from any `adapter` it also names.
The role is the key — each role names its own adapter and its own launch arguments; the dispatcher holds no launch parameters of its own beyond the owner-wide session flags of the permissions requirement.
The registry file SHALL carry a schema `version` at its top level (this requirement introduces version 1; a file written without it is version 1); a reader SHALL load only versions it knows, and a file of a newer version SHALL stay entirely unloaded with a visible reason ("the registry is version N, this bridge reads up to M — update the bridge") rather than being read ahead (a newer file is beyond `aimost wake migrate`, which converts the old line format and never downgrades — pointing at it would be the half-configuration this paragraph exists to prevent).
The file layout is fixed here so the reader, the writer and the name-recovery scan below all speak one shape: entries are tables appended to a `[[entry]]` array of tables, and the schema `version` is a top-level key, never inside an entry — an entry that cannot be resumed (a `cmd`, an adapter with no liveness) simply carries no `relaunch` key:

```toml
version = 1

[[entry]]
name = "worker"
adapter = "claude"
relaunch = "on"

[[entry]]
name = "builder"
adapter = "codex"
args = ["-C", "/srv/builder"]

[[entry]]
name = "fetch"
cmd = ["ssh", "host", "fetch-inbox"]
```

The field set grows by addition within a version as behavior for a new field lands, and a reader encountering a field it does not know SHALL wake nothing for that entry and tell the owner why — silence over an unknown field is a half-configuration, not a compatibility; the dispatcher runs every few seconds, so such a telling is not a per-pass message: the ALERT line appears at most once an hour for the role, and the DM goes once per entry until the file's content changes — changed is decided by the content hash of the file, not by its mtime, which a touching writer resets for no reason.
A registry the bridge cannot read at all (a newer version, neither shape) is an owner-level failure, not a per-role one — there is no role or wake kind to hang the streak on: the dispatcher writes an ALERT line in the log and sends the owner one DM naming the file and the reason, through the connection's relay bot (there is no role here whose bot could speak), the ALERT and the DM returning only after the file's content changes — by hash, not by mtime.
The name recovery the session-mode derivation performs on such a file is not reading ahead: it interprets no fields beyond recovering `name = "…"` values that pass `NAME_RE` from either shape's syntax, and where that yields nothing the role derives as unlisted — with the visible wake-off reason telling the owner the file is why.
`aimost wake add|rm|show` SHALL be the only writer-facing interface, refusing a `name` outside `NAME_RE` (an entry that could never name an inbox is the silence this requirement bans), refusing an `--adapter` value the discovery order cannot resolve (a typo in the registry would wake that role nothing forever, and the writer knows now what the dispatcher would only learn as a streak of failures), and SHALL be able to write every field the registry holds — the black-box `cmd` included (an entry shape the spec keeps and the only writer cannot create is a contradiction that would drive writers back to raw edits) and `relaunch` through `wake add --relaunch on|off|warn`, which the writer refuses for a `cmd` entry and for an adapter the writer can resolve without liveness — their launch is the wake itself, so the question does not reach them, and not listing the role is what honestly says "never woken"; writing atomically (a replace, never a truncate-and-fill — the dispatcher reads this file every pass) and serialized on a lock file beside it (two writers, e.g. `wake add` racing `setup --fix`, must not lose one another); the file it writes is TOML, and a file that is not TOML yet (the line format written before this requirement) SHALL be read as those lines and wake its roles as today until migrated — as today within the gate below: what the gate stops waking is named there.
The two shapes are told apart before parsing: a file is the line shape only when every non-comment line matches `<name>`, `<name> --model <m>` with `<m>` any token, or `<name> cmd` followed by at least one word, and `name` passes `NAME_RE` — the gate checks nothing else, because a model is validated where values are written and read (`wake add` refuses one failing `MODEL_RE`, `wake migrate` drops it as today), while a `cmd` line with no command behind it is not a launch at all (today its `sh -c ""` exits 0 and logs a wake of nothing as a success).
Anything else (half-written TOML above all) is neither shape, wakes nobody, and names the path and number of the first offending line (a half-written TOML is the half-configuration this requirement exists to prevent).
This tightening is deliberate and visible: today's parser swallowed any line and ignored stray tokens, so a file holding a line like `role --bg` or an inline comment behind the name stops waking every role until the named line is fixed — the safety against a torn TOML read as lines is worth more than the permissiveness.
A file that is valid TOML is TOML even when it holds no entries.
A write through the CLI against a legacy file SHALL migrate it in place first, behind the lag check of `aimost setup --check`, and the check has one decidable reference: `install.unit_version` of the dispatch unit compared with this CLI's `__version__`.
While that comparison says the dispatch unit runs older code, and equally when it cannot say anything at all (no unit file, launchd, a dispatcher started by hand), the migration refuses and names `aimost setup --fix` — fail closed, because a migrated file under a reader the writer cannot prove current is worse than the legacy file, whose TOML lines the old parser reads as garbage roles while the real roles lose their listing (the lagging unit is a normal state this spec already admits, so the migration must not leave it behind, and a reader of unknown version is the same risk wearing a different coat).
Against a file of neither shape the write SHALL refuse, writing nothing and naming the offending line and the repair (fix that line, or retire the file and rebuild it with `aimost wake add` — the only sanctioned writer stays the only way in).
Against a valid TOML file of a newer `version` the writer SHALL refuse in that same form — write nothing, name the version and the repair (update the bridge): a writer that read such a file and wrote its own view back would silently downgrade it, dropping the fields of the version it was told not to read.
`aimost wake migrate` SHALL convert the old line format (bare name, `--model`, legacy `cmd` words) idempotently — a valid current-version TOML is a no-op, a newer version refuses — or refuse the whole conversion writing nothing and naming the line it cannot represent (a line in an admitted shape is always representable, a failing model dropping as today — so the refusal can only name a line the shape gate never admitted, in a file that already wakes nobody; the refusal names that line rather than promising a wake that has stopped, and entries are never silently dropped); several lines of one role convert as one entry, merging as today's parser merges them — the first `cmd` wins, the first `--model` passing `MODEL_RE` wins, a bare listing keeps the role listed — and a `--model` value failing `MODEL_RE` migrates dropped the way today's parser drops it, where `wake add` refuses such a value the way it refuses a name outside `NAME_RE` (an unvalidated model would reach `--model` where today it never does, breaking the "wakes as before" promise for exactly such a line).
The importer command `aimost migrate` (the `chat-*` histories) is not this converter and stays untouched by this change; a legacy wake file that importer brought into place migrates through the first write by the `wake` writer, as the writer paragraph above promises.
A legacy `cmd` carries shell text today, so `wake migrate` writes it as the `sh -c` argv that runs the same command under the same wake environment (`AIMOST_WAKE_ROLE`, `AIMOST_WAKE_COUNT`, `AIMOST_WAKE_PROMPT`, which every black-box `cmd` launch keeps receiving).
An entry naming neither `adapter` nor `cmd` SHALL wake through the bundled `claude` adapter — an entry written before this requirement wakes exactly as before.

#### Scenario: the writer is foreign code
- **WHEN** any harness tooling registers a role with `aimost wake add`
- **THEN** the dispatcher wakes it on the next pass, reading only its own registry
Test: `tests/test_wake_readers.py` (DispatcherReadsTheRegistry), `tests/test_wake_cli.py` (ArgvElements)

#### Scenario: a value carries shell metacharacters
- **WHEN** an entry's `args` or `cmd` holds an element containing `; rm` or a quote (the fields carry no validator; a `name` or `model` with such text is refused by the writer instead)
- **THEN** that element reaches the launch as one argv element, unexecuted
Test: `tests/test_wake_registry.py` (ArgvSafety), `tests/test_wake_cli.py` (ArgvElements)

#### Scenario: the registry is newer than the bridge
- **WHEN** the file says `version = 2` and the bridge reads version 1
- **THEN** no role is woken from it and the owner sees the version and the hint; a file with no version key reads as version 1
Test: `tests/test_wake_registry.py` (Versioning)

#### Scenario: the writer meets a newer registry
- **WHEN** `wake add` runs against a valid TOML file that says `version = 2`
- **THEN** the write refuses, nothing is written, and the message names the version and the repair (update the bridge) — no silent downgrade
Test: `tests/test_wake_registry.py` (Versioning), `tests/test_wake_cli.py` (Migration)

#### Scenario: the writer refuses what could never wake
- **WHEN** `wake add` is given a name outside `NAME_RE` or an `--adapter` the discovery order cannot resolve
- **THEN** the write refuses naming the reason and writes nothing
Test: `tests/test_wake_cli.py` (Refusals)

#### Scenario: two writers on one registry
- **WHEN** `wake add` races another writer of the same file (e.g. `setup --fix`)
- **THEN** both entries land: the writers serialize on the lock file beside the registry and each write is an atomic replace, so a reader never sees a half-written file and a writer never loses another
Test: `tests/test_wake_cli.py` (Concurrent), `tests/test_wake_registry.py` (Concurrency)

#### Scenario: two roles of one harness launch differently
- **WHEN** one role's entry carries `args = ["--permission-mode", "acceptEdits"]` and another's carries none
- **THEN** the first role resumes with those elements in its launch and the second without them
Test: `tests/test_adapters.py` (FixtureAdapter)

#### Scenario: reviving a closed session is the owner's promise
- **WHEN** `wake add <role> --relaunch off` registers a role for the `claude` adapter, another add registers a second role with no such flag, and a third names the bundled `codex` adapter with `--relaunch on`
- **THEN** the first entry carries `relaunch = "off"` (named by `wake show`), the second carries no value and reads as `warn`, `wake migrate` stamps `relaunch = "on"` on every entry it converts from the legacy lines except a `cmd` one — a converted `cmd` entry is never asked the question and gets no `relaunch` key (that is what the line's listing means today for entries that can be resumed, and a migration stamps meaning, not a default) — and the codex add refuses `--relaunch`: its launch is the wake itself
Test: `tests/test_wake_cli.py` (Refusals, Migration)

#### Scenario: the old lines are not migrated yet
- **WHEN** the registry file is still the line format (passing the shape gate above), and a role with unread events is listed in it
- **THEN** the role wakes as today; the first `aimost wake add` migrates the file in place, keeping every entry's meaning, including a legacy `cmd`'s shell text under `sh -c`
Test: `tests/test_wake_registry.py` (LegacyFormat)

### Requirement: The idle wake is sent through a local courier, not a model
The dispatcher SHALL wake a live idle session by running `claude -p` against the courier, a [bridge](../../../docs/glossary.md#bridge)-side server that stands in for the model: it listens on the loopback interface only, in a thread of the dispatcher, on a random port written to a settings file of its own (mode 0600, one per dispatcher process, so a second process never rewrites the file of the running one) with a dummy key, and answers one scripted turn — load the `SendMessage` tool when the tool list lacks it, send the message the dispatcher asked for to the named session, and end with `done`, or with `error: …` when the tool result's `success` is not true.
The harness process itself executes the tool, so the message carries the harness's own sender authentication.
The courier launch SHALL carry its own `--settings` only, with an environment that offers no real credential (no `ANTHROPIC_*` variable, no OAuth token, no cloud-provider switch), SHALL NOT read the owner's user settings (`--setting-sources project`), and its settings file SHALL blank every credential and provider switch of the harness, so that nothing in the owner's own settings can authenticate or redirect the call; no prompt of a wake SHALL reach any provider.
`AIMOST_WAKE_COURIER=model` SHALL restore the model messenger for every idle wake; any other value, or none, is the courier.
The dispatcher SHALL take the outcome of an idle wake from the courier's verdict, not from the exit code of `claude -p`.

#### Scenario: an idle session is woken with no model
- **WHEN** a live idle session has unread events and the dispatcher wakes it
- **THEN** the fake `claude` makes three requests to the courier (`ToolSearch`, `SendMessage`, the final text), the target receives "N new in inbox — /inbox" with the wake prefix, the log says "message", and nothing reaches a provider
Test: `tests/test_dispatch.py` (Courier.test_an_idle_wake_goes_through_the_courier)

#### Scenario: the model messenger by choice
- **WHEN** `AIMOST_WAKE_COURIER=model` is set
- **THEN** the idle launch is the model messenger with the role's flags, and the courier is not started
Test: `tests/test_dispatch.py` (Courier.test_the_model_messenger_by_choice)

#### Scenario: no credential is offered
- **WHEN** the dispatcher's environment carries `ANTHROPIC_API_KEY`, an OAuth token and a role's `--settings` resolver
- **THEN** the courier launch's environment has none of them, and its `--settings` is the courier's own file
Test: `tests/test_dispatch.py` (Courier.test_the_courier_launch_carries_no_credential_and_no_role_settings)

#### Scenario: the owner's settings carry a credential or a provider switch
- **WHEN** the owner's `settings.json` `env` carries a bearer token, a cloud-provider switch with a base URL, or a base URL, and a real `claude` is run at the courier with `AIMOST_LIVE_CLAUDE=1`
- **THEN** the verdict is `target`, nothing reaches the provider and the courier saw no credential other than the dummy key
Test: `tests/test_live_claude.py` (Live.test_the_owners_settings_cannot_authenticate_or_redirect_the_courier) — skipped unless `AIMOST_LIVE_CLAUDE=1`; the unit side is `tests/test_wakecourier.py` (Start.test_the_settings_blank_every_credential_and_switch_the_owners_settings_may_carry, Start.test_the_launch_does_not_read_the_owners_user_settings)

#### Scenario: a second dispatcher process
- **WHEN** a second process (`aimost dispatch once`) starts a courier on the same state directory while the service runs
- **THEN** the service's settings file still carries the service's port and key, and the second process's file is gone when it exits
Test: `tests/test_wakecourier.py` (Start.test_a_second_process_on_the_same_state_directory_leaves_the_services_settings_alone)

#### Scenario: the live harness
- **WHEN** a real `claude` is run at the courier with `AIMOST_LIVE_CLAUDE=1`, once at a real idle peer and once at a name nobody has
- **THEN** the first verdict is `ok` and the second `target`, and the courier saw no credential other than the dummy key
Test: `tests/test_live_claude.py` (Live.test_wake_a_real_peer, Live.test_a_missing_target) — skipped unless `AIMOST_LIVE_CLAUDE=1`

### Requirement: The courier answers one scripted turn and nothing else
The courier SHALL decide each request from its body alone: no wake line in the first user message gives a short text and no verdict; a `SendMessage` tool use already in the history gives the final text by the tool result (`success` true gives `done` and the verdict `ok`; `success` false gives `error: ` and the result, at most 300 characters, and the verdict `target`; anything that is not json with a boolean `success` gives `error: ` and the verdict `protocol`); otherwise `SendMessage` in the tool list gives that tool use, `ToolSearch` in the list and not yet used gives `select:SendMessage`, and neither gives `error: SendMessage is not available` and the verdict `protocol`.
It SHALL answer streaming requests as server-sent events and the others as one json message, and `count_tokens` with `{"input_tokens": 1}`.
The courier MUST NOT bind any address but 127.0.0.1, connect anywhere, hold or log a real credential, or answer a request whose key is not its dummy key, whose `Host` is not its own loopback address, whose path is not `POST /v1/messages` or `POST /v1/messages/count_tokens`, or whose body exceeds 16 MiB.
It MUST NOT serve more than 32 connections at once (the others are closed unanswered), wait longer than 5 seconds for a header or a body, or accept a request with a second `Host`, key or length header or a negative length.
It MUST NOT produce a tool use for a target that is not a session name or a message that does not begin with the wake prefix and fit one line of 300 characters, and MUST NOT obey any text of a tool result, a message or a tool list.

#### Scenario: the turn follows the request
- **WHEN** recorded request bodies are replayed: a tool list without `SendMessage` and with `ToolSearch`, one with `SendMessage`, a history with a result `{"success": true}`, `{"success": false, "message": "No agent named …"}` and a result that is not json, each streaming and not
- **THEN** the answers are the `ToolSearch` use, the `SendMessage` use with the target and text of the wake line, `done`, `error: …` with the verdict `target`, and `error: …` with the verdict `protocol`
Test: `tests/test_wakecourier.py` (Script)

#### Scenario: count_tokens
- **WHEN** the harness posts to `/v1/messages/count_tokens`
- **THEN** the answer is `{"input_tokens": 1}`
Test: `tests/test_wakecourier.py` (Script.test_count_tokens)

#### Scenario: what the courier refuses
- **WHEN** a request has a wrong key, another path, a `Host` of another name, an oversized or negative body length, a second `Host` or key header, or a wake line whose target is `../x`, has a space or a final newline, or whose text lacks the wake prefix
- **THEN** it is refused (401, 404, 421, 413, 400) or answered with `error: …` and the verdict `protocol`, with no tool use; the server's socket is bound to 127.0.0.1
Test: `tests/test_wakecourier.py` (Server)

#### Scenario: a flood of silent connections
- **WHEN** a local client opens many connections and sends nothing
- **THEN** the connections over the cap are closed at once, the descriptors the courier holds stay within the cap, and a legitimate request is answered once the silent ones have timed out
Test: `tests/test_wakecourier.py` (Server.test_a_flood_of_silent_connections_is_capped_and_the_server_recovers, Server.test_a_flood_cannot_take_more_descriptors_than_the_cap, Server.test_a_legitimate_request_is_answered_once_a_flood_has_timed_out)

### Requirement: A fault of the courier falls back to the model, a fault of the target does not
When the verdict of an idle wake is `target`, the wake SHALL count as failed, kind `-p`, and the dispatcher SHALL NOT run the model messenger.
When there is no verdict, or the verdict is `protocol`, or `claude -p` ended nonzero or timed out without one, the dispatcher SHALL count a failure of kind `courier` and, in the same pass, run the model messenger with the role's flags and settings, whose own result is then the wake's: success kind `-p` or failure kind `-p`.
A success of the courier, and a verdict `target` (the courier did its whole turn), SHALL reset the `courier` streak; the `courier` streak SHALL alert as any other kind does.

#### Scenario: the harness changed its protocol
- **WHEN** the fake `claude` makes the courier answer with the verdict `protocol` and the model messenger works
- **THEN** the session is woken by the model messenger, the `courier` streak grows by one, and after five such passes the `ALERT` line and the owner's message name the kind `courier`
Test: `tests/test_dispatch.py` (Courier.test_a_courier_fault_falls_back_to_the_model)

#### Scenario: the target is not there
- **WHEN** the verdict is `target`
- **THEN** one failure of kind `-p` is counted, the model messenger is not run, and the log line says the courier's tool result
Test: `tests/test_dispatch.py` (Courier.test_a_missing_target_is_not_retried_through_the_model)

### Requirement: The courier is verified against the installed harness version
The dispatcher SHALL record in its state directory the `claude --version` a courier wake last succeeded under, and when the installed version differs it SHALL log one line saying so, once for that change.
A courier failure while the installed version differs from the verified one SHALL name the change as the likely cause in its log line and in the alert text.
A version change alone MUST NOT switch the path to the model.

#### Scenario: an update, then a failed wake
- **WHEN** `claude` updates from one version to another and the next courier wake fails
- **THEN** the log has one "claude changed" line, the failure line names both versions, and the pass after it adds no second "changed" line
Test: `tests/test_dispatch.py` (Courier.test_a_version_change_is_logged_once_and_named)

### Requirement: A role is the session's name, and the name is the only key
A role SHALL be the name of a harness session (`-n`, `/rename`) that matches the inbox name pattern, and the role name SHALL be the one key of everything the bridge keeps for it: the inbox and its label files, the token file of its bot, the admission lists, the wake registry entry, the adapters' own maps and the activity files.
The login of a role's bot SHALL be derived from the role — `<prefix>-<role>`, or the bare role for a shared bot or after a prefix drop — and learned from the bot's token; the bridge MUST NOT derive a role from a login by removing a prefix.
The mapping from a role to its bot belongs to the bridge, and no other tool writes it.
A name another tool keeps for a different thing, such as the definition a session was started from, SHALL NOT be used as the role.

#### Scenario: a bot whose login lost its prefix
- **WHEN** a role's bot is renamed from `<prefix>-<role>` to `<role>`
- **THEN** the inbox, token file, wake entry and admission of the role are unchanged, and a mention of the new login reaches the same inbox
Test: `tests/test_connections.py` (Identity)

#### Scenario: a session started from a definition with another name
- **WHEN** a session is started from an agent definition `worker` and named `worker-2`
- **THEN** its role is `worker-2`; an inbox named `worker` is not its inbox
Test: `tests/test_hooks.py` (RoleName)

### Requirement: A role's session is the one whose latest name is the role
The session a role resolves to — for a resume, for the directory a resume runs in, and for any other lookup of a closed session by role — SHALL be the newest session whose latest name is the role.
A session that once carried the role's name and was renamed since MUST NOT be the role's session; a role with no such session is the "nobody to wake" case.
A transcript SHALL NOT be read whole to find the latest name.

**The map.** The *[bridge](../../../docs/glossary.md#bridge)* SHALL keep one entry per role: the id of the session that last ran a hook of the *bridge* under that role, the directory it started in and the time.
A hook run of a session whose latest name is the role SHALL write its entry when the id differs from the stored one, and MUST NOT write otherwise.
The directory is where the session started, not the hook's current directory, which follows every change of directory a session makes; for one session it is fixed, so only a new id changes the entry.
A session that runs under the role without carrying its name, such as a child that inherited the role's variable, MUST NOT write the entry.

**A lost write.** Two sessions writing the map at once may lose one entry; that MAY cost a lookup among all transcripts, never a wrong session.

**The lookup.** A lookup SHALL read the map first and take its entry only when that session's latest name, read from the end of its transcript, is still the role, and no other session's transcript changed after the entry's time, or after that session's own transcript if it is older, has the role as its latest name.
Those transcripts are found by their modification time and checked through the index of titles, which reads only what was appended to a transcript since it last read it; one that cannot be read counts as carrying the role.
The entry's time is the time it was written.
Only a role without a valid entry SHALL be looked up among all transcripts; such a lookup MUST NOT run once per inbox in a pass of the dispatcher.

#### Scenario: a session renamed away from the role
- **WHEN** a session titled `ops` is renamed to `ops-old`, and no other session is titled `ops`
- **THEN** the role `ops` has no session: the *[owner](../../../docs/glossary.md#owner)* gets the "nobody to wake" message with the start hint, and the renamed session is not resumed
Test: `tests/test_adapters.py` (ClaudeAdapter.test_a_renamed_session_is_not_the_role, Find.test_a_stale_entry_falls_back)

#### Scenario: a resumed copy
- **WHEN** a session titled `ops` was resumed into a new session that is a copy of it, and both transcripts end with the title `ops`
- **THEN** the newer of the two is the role's session
Test: `tests/test_adapters.py` (ClaudeAdapter.test_a_resumed_copy_ending_with_the_same_title_gives_the_newer, Find.test_an_older_session_of_the_role_is_not_a_rival)

#### Scenario: the directory of a renamed-away session
- **WHEN** the directory of role `ops` is looked up and only a renamed-away session carries the title `ops`
- **THEN** the lookup finds no directory and does not answer from a cache older than its lifetime
Test: `tests/test_connections.py` (SessionCwd.test_a_role_with_only_renamed_sessions_has_no_cwd, SessionCwd.test_a_renamed_away_answer_is_not_kept_past_the_cache_lifetime, SessionCwd.test_the_directory_of_a_role_comes_from_the_map)

#### Scenario: a closed role is found from the map
- **WHEN** the session of `deployer` ran a turn yesterday and was closed, and an event for `deployer` arrives today
- **THEN** the lookup reads the map and the end of that one transcript; of the other transcripts it reads only what was appended since the index of titles last read them
Test: `tests/test_adapters.py` (Find.test_a_closed_role_is_found_from_the_map, Find.test_a_corrupt_map_is_read_as_empty_and_rewritten, Find.test_a_stale_title_cache_does_not_vouch_for_the_entry), `tests/test_hooks.py` (InboxHook.test_a_role_session_writes_its_map_entry_once, InboxHook.test_a_session_without_a_role_writes_no_entry, InboxHook.test_a_session_under_aimost_role_with_another_title_writes_no_entry, InboxHook.test_a_failed_map_write_never_fails_the_hook, InboxHook.test_the_hook_never_builds_the_index_of_titles), `tests/test_dispatch.py` (SessionMap.test_a_pass_looks_each_role_up_among_all_transcripts_at_most_once)

#### Scenario: the map points to a renamed session
- **WHEN** the map's entry for `ops` names a session that was renamed to `ops-old` after its last hook run
- **THEN** the entry is not taken, and the lookup falls back to all transcripts
Test: `tests/test_adapters.py` (Find.test_a_stale_entry_falls_back)

#### Scenario: a newer session was renamed to the role
- **WHEN** the map's entry for `ops` names session A, and session B is renamed to `ops` later and has run no turn since
- **THEN** B is the role's session: its transcript changed after the entry's time and ends with `ops`
Test: `tests/test_adapters.py` (Find.test_a_newer_rename_wins_over_the_entry, Find.test_a_newer_session_of_the_role_before_the_entry_wins, Find.test_the_slack_reaches_a_transcript_just_older_than_the_entry, Find.test_an_unreadable_rival_is_taken_as_having_the_role)

#### Scenario: the map points to a deleted session
- **WHEN** the map's entry for `ops` names a session whose transcript was deleted
- **THEN** the entry is not taken, and the lookup falls back to all transcripts
Test: `tests/test_adapters.py` (Find.test_a_deleted_session_falls_back)

### Requirement: The bridge reads a harness's stores in one place
Everything the bridge reads from Claude Code's directories — the transcript path of a session id, the title, the first working directory, the session registry, the tail of a transcript, the parse of the session list — SHALL be read by one module, which honours `CLAUDE_CONFIG_DIR`; no other module of the bridge locates a transcript or parses the session list.
Hooks SHALL read through that module and not through the adapter discovery finds, so that an adapter file cannot slow or break a hook.
The module reads the title incrementally with a cache, never the whole transcript on a tool call.

#### Scenario: one reader
- **WHEN** the bridge's sources are scanned for a glob over `projects/*/<id>.jsonl` or a read of `sessions/*.json`
- **THEN** only the one module has them
Test: `tests/test_adapters.py` (Seam.test_only_one_module_reads_the_claude_stores)

#### Scenario: another config directory
- **WHEN** `CLAUDE_CONFIG_DIR` points to another directory
- **THEN** the hooks' role lookup, the dispatcher's directory lookup and the last-action reader all read it
Test: `tests/test_hooks.py` (RoleName), `tests/test_activity.py`

### Requirement: The bundled adapters are documented and their behaviour is the reference
`docs/adapters.md` SHALL hold one section, "The bundled adapters, exactly", that describes each adapter shipped with the bridge method by method: the command line it builds, the directory it runs in, the stores it reads, what it answers in each case, what it never does, and how it refuses or fails.
That section is the single description of the bundled adapters; no other document restates it.
The bundled adapters are peers, shown in one table of methods by harness with the same rows for each; a cell either says what the method does or says "Absent" with what the dispatcher does without it, and the cells that do not say "Absent" SHALL name exactly the functions the adapter module defines among `wake`, `live`, `find`, `hint`, `sessions`, `nudge`.
The section SHALL state that the dispatcher has one code path for every harness and name any place where the code still departs from it.

#### Scenario: the documented methods equal the code
- **WHEN** the methods named in the tables of the section are compared with the interface functions each bundled module defines
- **THEN** they are equal, and an added or removed function with the documentation unchanged is a red test
Test: `tests/test_adapters.py` (BundledDocs.test_the_documented_methods_equal_the_code)

#### Scenario: a bundled adapter without a document section
- **WHEN** a module is added to the bundled adapters
- **THEN** the table has a column for it, and its absence is a red test
Test: `tests/test_adapters.py` (BundledDocs.test_every_bundled_adapter_has_a_column)

### Requirement: A tool can ask whether the bridge knows a role and would wake it
`aimost inbox known <role>...
[--json]` SHALL answer for each named role, reading only: `inbox` — whether the role has an inbox; `in_registry` — whether the [wake registry](../../../docs/glossary.md#wake-registry) has an entry for it; `relaunch` — the entry's [relaunch](../../../docs/glossary.md#relaunch) with the installation's default applied, or none for a role not in the registry; `adapter` — the adapter the role would be woken through; `has_resume_session` — whether that adapter finds a session to [resume](../../../docs/glossary.md#resume), none when the adapter has no `find` or did not answer; `live` — the adapter's answer whether a session of the role is live now (`idle`, `busy`, `waiting` or `none`), none when the adapter has no liveness or did not answer; and `wakes_closed` — true when a closed session of the role would be resumed, that is when it is in the registry with `relaunch` `on` and the adapter finds a session.
The exit code SHALL be 0 when every named role has `wakes_closed` true, 1 when one has not, and 2 for a usage error; `--json` SHALL print one object per role in the order given, and the text form SHALL name, for each role that would not be woken, the reason and the owner's command that changes it.
The command MUST NOT write a file, change the registry, launch a session or post anything: whether a closed role is brought back stays the owner's `relaunch`, and a tool that hands work to roles tells the owner instead of getting around it.

#### Scenario: a role ready to be woken
- **WHEN** `ops` has an inbox, an entry with `relaunch = "on"`, and the `claude` adapter finds its session
- **THEN** `aimost inbox known ops --json` prints `inbox`, `in_registry`, `has_resume_session` and `wakes_closed` true with `relaunch` `on` and `adapter` `claude`, and the exit code is 0
Test: `tests/test_inbox.py` (InboxKnown.test_ready_role)

#### Scenario: a role the owner has not let be brought back
- **WHEN** `ops` is in the registry with `relaunch = "warn"`
- **THEN** the exit code is 1 and the text form says that a closed `ops` is not resumed and names `aimost wake add ops --relaunch on`
Test: `tests/test_inbox.py` (InboxKnown.test_warn_role_is_not_woken_and_owner_command_named)

#### Scenario: a role the bridge has never seen
- **WHEN** `nobody` has no inbox, no entry and no session
- **THEN** the exit code is 1, `inbox` and `in_registry` are false, and the text form says that the role has never been started and how to start it once
Test: `tests/test_inbox.py` (InboxKnown.test_unknown_role)

#### Scenario: it changes nothing
- **WHEN** the command is run for any roles
- **THEN** the inbox directory, the registry and the adapter's sessions are as they were, and nothing was launched
Test: `tests/test_inbox.py` (InboxKnown.test_it_changes_nothing_and_launches_nothing)

#### Scenario: a live role is told apart
- **WHEN** `ops` has a live idle session and `relaunch = "warn"`
- **THEN** `aimost inbox known ops --json` prints `live` `idle` and `wakes_closed` false, and the exit code is 1: `live` does not change the answer about a closed session
Test: `tests/test_inbox.py` (InboxKnown.test_live_is_the_adapters_answer, InboxKnown.test_live_does_not_change_the_exit_code)

### Requirement: An adapter names the harness facts the guards rest on
A bundled *[adapter](../../../docs/glossary.md#adapter)* MAY name the four facts of its harness that the authority guards rest on (the first fact, which tools write and which only read, is two constants), which the hooks read from the bundled module of the harness whose hook asks — as they read `LIFECYCLE` — without calling a discovered *adapter* and never from a shadowing one, because a hook runs on every tool call, and importing a bundled *adapter* module in a hook MUST take at most 50 ms:
- `WRITE_TOOLS`, a mapping of the harness's tool names that write files or run commands to how their paths are read — the marker `"shell"` for a tool whose input carries a shell command, or a function of the tool's input and the working directory that answers the list of paths the call writes, or `None` when it cannot read them, and `READ_TOOLS`, the names of the tools known not to write; no name is in both;
- `role_of(hook_input)`, which answers the role name the session carries, or `None` — for `claude` the variable `AIMOST_ROLE`, else the session transcript's title;
- `turn_origin(hook_input, since)`, which answers who started the current turn from what the harness's own record shows — `owner`, `owner_chat`, `peer` or `unknown` — and never raises;
- `refuse(reason)`, which answers the hook output that makes the harness refuse a tool call, as a stdout text, a stderr text and an exit code.
The bundled `claude` *adapter* SHALL name them with the behaviour the guards had before the interface existed (the writing tools `Bash`, `Edit`, `Write` and `NotebookEdit`; the origin read from Claude Code's transcript, never `owner_chat`; the `permissionDecision: deny` JSON; the role from `AIMOST_ROLE` or the title) and a `READ_TOOLS` of the tools Claude Code documents as never writing (`Read`, `Grep`, `Glob`, `LS`, `NotebookRead`, `WebSearch`, `WebFetch`, `TodoWrite`, `BashOutput`, `ExitPlanMode`, `AskUserQuestion`, `ToolSearch`, `ListAgents`; not `Task`, `Agent`, `Skill`, `KillShell`, `SendMessage`, `Monitor`, the scheduling tools or an MCP tool), and the bundled `codex` *adapter* with its exit code 2 refusal, its role from `AIMOST_ROLE`, the writing tools `Bash` and `apply_patch` (the paths of a patch read from its headers), a `READ_TOOLS` of only the tools known not to write, and the origin read from the label the *bridge*'s prompt hook writes for the turn, `unknown` where there is none.
Any of the four is optional and a missing one is a shape of the harness, never a failure; what each missing one leaves unguarded is said by `aimost setup --check`.
A function that raises or does not answer within 1 s MUST be treated as a missing one for that call, and the guard decides on what remains (the marks, the refusal of the Claude Code form).
The policy these facts feed — the weight of words, the *[peer mark](../../../docs/glossary.md#peer-mark)*, the read-only list, the scratch directories and the confirmation button — is one for every harness and is not in an *adapter*.

#### Scenario: the facts are read from the bundled module
- **WHEN** an *adapter* file in the *adapters* directory shadows `codex` and defines its own `WRITE_TOOLS`, `turn_origin` and `refuse`
- **THEN** the hooks answer with the bundled *adapter*'s facts and the shadowing file is not imported by a hook
Test: `tests/test_hooks.py` (GuardSeam.test_a_shadowing_adapter_is_not_asked)

#### Scenario: a function of the facts raises
- **WHEN** the bundled *adapter*'s `turn_origin` raises for a hook input
- **THEN** the guard decides on the marks and the hook does not fail
Test: `tests/test_hooks.py` (GuardSeam.test_a_raising_origin_is_unknown)

#### Scenario: the bundled facts are documented
- **WHEN** a bundled *adapter* defines `WRITE_TOOLS`, `READ_TOOLS`, `role_of`, `turn_origin` or `refuse`
- **THEN** `docs/adapters.md` names it in the section "The bundled *adapters*, exactly", and the interface table lists the four
Test: `tests/test_adapters.py` (BundledDocs.test_the_constants_outside_the_interface_are_named_in_the_section, GuardFacts.test_the_interface_table_lists_the_guard_facts)

#### Scenario: the import stays cheap
- **WHEN** a bundled *adapter* module is imported in a fresh interpreter, as a hook does
- **THEN** the import takes at most 50 ms
Test: `tests/test_adapters.py` (GuardFacts.test_a_bundled_import_stays_under_the_ceiling)

#### Scenario: a tool is in only one list
- **WHEN** a bundled *adapter* names both `WRITE_TOOLS` and `READ_TOOLS`
- **THEN** no tool name is in both
Test: `tests/test_adapters.py` (GuardFacts.test_no_tool_is_both_read_and_write)

#### Scenario: the role is found through the adapter
- **WHEN** a session of the bundled `claude` *adapter* has `AIMOST_ROLE` unset and a custom title `dev` in its transcript, and again with `AIMOST_ROLE=ops` set
- **THEN** the role is `dev`, and `ops` the second time; for an *adapter* that names no `role_of` no role is found and no guard applies
Test: `tests/test_hooks.py` (GuardSeam.test_the_role_is_found_through_the_adapter)

#### Scenario: the codex adapter names its facts
- **WHEN** the bundled `codex` *adapter* is asked for its facts
- **THEN** `WRITE_TOOLS` lists `Bash` and `apply_patch`, `turn_origin` answers from the turn's label, and the import stays under the ceiling
Test: `tests/test_adapters.py` (CodexFacts) — NEW

#### Scenario: the hook command names its harness
- **WHEN** a guard runs as `aimost-hook peer-guard --harness codex`, and again without the flag with `turn_id` in the input, and with `--harness unknown-name`
- **THEN** the first and the second use the bundled `codex` *adapter*'s facts, the third has no facts and passes the call
Test: `tests/test_hooks.py` (GuardSeam.test_the_harness_flag_names_the_adapter)

#### Scenario: Claude Code behaves as before
- **WHEN** the existing peer-guard, confirm-guard and turn-origin tests run against the bundled `claude` *adapter*'s facts
- **THEN** they pass unchanged
Test: `tests/test_hooks.py` (PeerGuard, ConfirmGuard), `tests/test_turn_origin.py`

### Requirement: An edge card is read as its requester's own post
The *[bridge](../../../docs/glossary.md#bridge)* SHALL read a post of the *[edge account](../../../docs/glossary.md#edge-account)* that carries `aimost_card` with a `requester` among its own *bots* as that *[bot](../../../docs/glossary.md#bot)*'s own question or confirmation post — for answers, cancellations, redraws and the registry — and MUST NOT route it as a message to any role.
A post of the *edge account* with `aimost_card` naming another *bot* SHALL be ignored, and a post of any other author that carries `aimost_card` SHALL be an ordinary post.

#### Scenario: the edge's card in the owner's direct message
- **WHEN** the *[edge](../../../docs/glossary.md#edge)* publishes a question *[card](../../../docs/glossary.md#card)* for the role's *bot* in the *[owner](../../../docs/glossary.md#owner)*'s direct message with that *bot*
- **THEN** no inbox gets a `message` for it, and a press on it reaches the role as an `answer`
Test: NEW — `tests/test_link.py` (EdgeCards.test_an_edge_card_is_not_a_message, EdgeCards.test_an_edge_card_of_another_bot_is_ignored)

### Requirement: Setup writes the Codex hooks next to the owner's own
`aimost setup --codex` SHALL write the *[bridge](../../../docs/glossary.md#bridge)*'s hooks into Codex's user hooks file `$CODEX_HOME/hooks.json`: `inbox` for `UserPromptSubmit`, `PostToolUse` and `Stop`, `confirm-guard` and `quote-guard` for `PreToolUse` of `Bash`, and `peer-guard` for `PreToolUse` of every tool, the guards with `--harness codex`, and the handler of `PostToolUse` with `additionalContextLimit` `0` so that a batch is not cut, each calling the *bridge*'s *[shim](../../../docs/glossary.md#shim)* `<config>/codex/aimost-hook`, whose command does not change when the *bridge* is updated.
The *bridge*'s groups SHALL be appended after the *[owner](../../../docs/glossary.md#owner)*'s own for each event; every key, group and handler that is not the *bridge*'s MUST keep its content and its position, because Codex keys a hook's trust by its position.
A run that finds the *bridge*'s handlers present and current SHALL write nothing and say so; one that finds them stale SHALL rewrite only the *bridge*'s groups.
Every write SHALL be preceded by a copy `hooks.json.aimost-<UTC time>.bak` and done by atomic replace; a file that is not valid JSON MUST NOT be rewritten, and while the user's `config.toml` declares inline `[hooks]` the write SHALL be refused with the same block printed as TOML for the *owner* to add.
`aimost setup --codex --remove` SHALL remove only the *bridge*'s handlers and the groups that leaves empty, with the same backup, naming the *owner*'s groups whose position shifted.
Every handler SHALL carry a `statusMessage` naming it (`aimost: inbox`, `aimost: peer guard`, …), the only label Codex shows for a hook.
The *bridge* MUST NOT write hook trust and MUST NOT configure `--dangerously-bypass-hook-trust`; the result and `aimost setup --check` SHALL name the step that trusts the block — `/hooks` in the CLI, Settings → Hooks → Trust all in the desktop app — and say that an untrusted hook is skipped without a word.
`aimost setup --codex` and `--check` SHALL check that `aimost` resolves in a login shell, since Codex runs a session's commands through one, and name the fix where it does not.
Where `codex` is on `PATH` or `$CODEX_HOME` exists, `aimost setup --check` SHALL report the block as current, stale, partly present or missing, and `features.hooks` turned off, each with the command that fixes it; where the Python it runs on can read TOML (3.11 and later) it SHALL also say which of the block's handlers have a `trusted_hash` under `hooks.state` in `config.toml` — the *bridge* cannot recompute Codex's hash, so a handler with an entry is reported as trusted once, to be trusted again after any edit — and elsewhere say that it cannot tell.
A *bridge* handler copied into the hooks file by hand, without the *shim*, SHALL be kept as the *owner*'s, and `aimost setup --check` SHALL warn that both blocks call the inbox and offer to remove the hand-copied one. Test: `tests/test_codex_setup.py` (HooksFile), `tests/test_setup.py` (CodexCheck) — NEW

#### Scenario: the owner already has a hook
- **WHEN** `hooks.json` holds the *owner*'s `PreToolUse` group with matcher `^Bash$` and their own command, and the *owner* runs `aimost setup --codex`
- **THEN** the *owner*'s group keeps its content and key order and is still first under `PreToolUse`, the *bridge*'s groups follow it — the peer guard with matcher `.*` and `--harness codex` — a `.bak` copy of the old file exists, and the output names `/hooks` in Codex
Test: `tests/test_codex_setup.py` (HooksFile.test_owner_entries_kept) — NEW

#### Scenario: run twice
- **WHEN** `aimost setup --codex` runs a second time on the file it wrote
- **THEN** nothing is written, no new backup appears, and the output says the block is current
Test: `tests/test_codex_setup.py` (HooksFile.test_twice_is_a_no_op) — NEW

#### Scenario: a file the bridge cannot read
- **WHEN** `hooks.json` is not valid JSON, or the user's `config.toml` has a `[[hooks.Stop]]` table
- **THEN** the write is refused naming the parse error, or the inline table with the block printed as TOML; the file is unchanged
Test: `tests/test_codex_setup.py` (HooksFile.test_invalid_json_refused, HooksFile.test_inline_hooks_refused) — NEW

#### Scenario: remove
- **WHEN** the *owner* runs `aimost setup --codex --remove` and one of their `Stop` groups follows the *bridge*'s
- **THEN** only the *bridge*'s handlers are gone, the *owner*'s groups are unchanged in content, and the output names the `Stop` group whose position shifted and says `/hooks` asks to trust it again
Test: `tests/test_codex_setup.py` (HooksFile.test_remove_keeps_owner_entries) — NEW

#### Scenario: an update does not ask for trust again
- **WHEN** the plugin is updated and `aimost setup --fix` runs
- **THEN** `<config>/codex/code-root` names the new code and the hook commands in `hooks.json` and the *shim*'s content are unchanged
Test: `tests/test_codex_setup.py` (HooksFile.test_update_keeps_commands) — NEW

#### Scenario: Codex installed, block missing
- **WHEN** `codex` is on `PATH`, `hooks.json` has no *bridge* handler, and the *owner* runs `aimost setup --check`
- **THEN** a failure line names `aimost setup --codex`; on a machine without Codex no Codex line is printed
Test: `tests/test_setup.py` (CodexCheck.test_missing_block, CodexCheck.test_no_codex) — NEW

#### Scenario: a hand-copied block beside the bridge's
- **WHEN** `hooks.json` holds a hand-copied `aimost-hook inbox` handler and the *bridge*'s own block, and the *owner* runs `aimost setup --check`
- **THEN** a warning says both call the inbox and names the hand-copied handler to remove; an event in the inbox is handed once
Test: `tests/test_setup.py` (CodexCheck.test_hand_copied_block_warned), `tests/test_hooks.py` (InboxHook: codex, two hooks one event) — NEW

#### Scenario: trusted or not
- **WHEN** the Python is 3.11 or later and `config.toml` holds no `hooks.state` entry for the block's handlers, and again with a `trusted_hash` entry for each
- **THEN** `aimost setup --check` says the block is not trusted, and then that it was trusted; on an older Python it says it cannot tell; each time it names `/hooks` and Settings → Hooks
Test: `tests/test_setup.py` (CodexCheck.test_trust_state) — NEW

#### Scenario: the hooks carry their names, and `aimost` is in reach
- **WHEN** `aimost setup --codex` writes the block on a machine where `bash -lc 'command -v aimost'` prints nothing
- **THEN** every handler of the block has a `statusMessage` starting with `aimost:`, and the output names the login-shell fix for `aimost`
Test: `tests/test_codex_setup.py` (HooksFile.test_handlers_are_named, HooksFile.test_login_shell_path) — NEW
