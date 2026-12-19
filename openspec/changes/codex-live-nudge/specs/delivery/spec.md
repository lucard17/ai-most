## MODIFIED Requirements

### Requirement: Codex uses the same inboxes
For Codex (hook input with `turn_id`) the role name SHALL come from `AIMOST_ROLE`, and the inbox SHALL be handed over at the start of the turn (UserPromptSubmit), after a tool call where the urgent events of the delivery rule apply (PostToolUse), and at its end (Stop).
In a turn the *[owner](../../../../../docs/glossary.md#owner)*'s own prompt started (*[turn label](../../../../../docs/glossary.md#turn-label)* `owner`), the events SHALL wait for that turn's `Stop` and be handed there as a continuation, so the model takes them as a request of their own and not as context beside the *owner*'s prompt.
The hook input of a subagent's tool call (`agent_id` in the input) is passed over, as it is on Claude Code.

After a tool call the hook SHALL answer in the shape the probe recorded Codex hands to the model (`hookSpecificOutput.additionalContext`).
Whether the model acts on it is the model's, so an event handed there SHALL be handed once more at the same turn's `Stop`, under a line saying it came after a tool call.
Because handing moves the read cursor, the hook SHALL keep the ids it handed after the turn's tool calls, by `turn_id`, and drop a record of another turn unread.

An agent outside Claude Code SHALL be woken through the *[wake registry](../../../../../docs/glossary.md#wake-registry)*: by a *[harness adapter](../../../../../docs/glossary.md#adapter)* that names its harness — the bundled `codex` one — or by its own `cmd` entry (which gets the role, the number of events and a prompt) where the *[bridge](../../../../../docs/glossary.md#bridge)* ships no *adapter* for the harness.
Where the hook format differs, events MUST NOT be swallowed silently.
A resume that Codex refuses because another process holds the session ("active writer") SHALL be read by the codex *adapter* as a live session: the events stay unread, the dispatcher logs one line naming the session as held, and it does not count as a failed wake.

While any process holds a Codex session — an open terminal or the desktop app, its `codex app-server` daemon, or a running `codex exec resume` — the codex *adapter* SHALL read the session's thread writer lock (`$CODEX_HOME/thread-writer-locks/<session>.lock`) with a non-blocking shared flock probe, without creating the file.
A free or absent lock SHALL answer `none`; a held one is a live session, and the tail of the session's rollout SHALL answer `busy` after `task_started` and `idle` after `task_complete` or `turn_aborted`.
A held lock whose rollout is missing or holds no task event SHALL be no answer, leaving the role alone for the pass.
A lock file that cannot be read or a probe that fails for another reason SHALL be no answer as well.

A live idle session SHALL be nudged by queueing the wake prompt into it: `codex queue --thread <session> --message <wake prompt>`, the wake text being the one the *adapter*'s `wake` sends.
The open session, or its `codex app-server` daemon still holding it, runs the prompt as its next turn, and the session's own hooks hand the inbox.
A live busy session MUST NOT be nudged: its hooks hand the events at its next `Stop` or after a tool call.
A wake launch of the codex *adapter* SHALL declare `WAKE_DETACHED`: `codex exec resume` is started detached and judged by the *[inbox cursor](../../../../../docs/glossary.md#inbox-cursor)*, and a closed session is resumed only when the entry's `relaunch` is `on`.

The nudge of a Codex session SHALL answer `ok` when `codex queue` exits 0, `target` when the role has no session, or Codex answers no rollout or an invalid thread for it, and `fault` when the binary is missing or the command fails otherwise.
Its `fallback` keyword SHALL be accepted, and a fallback ask SHALL run nothing and answer `fault`, the queue being the only way.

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

#### Scenario: a live idle session is nudged through its queue
- **WHEN** a Codex role's thread writer lock is held and the rollout's last task event is `task_complete`, and an event for the role arrives
- **THEN** the dispatcher queues the wake prompt with `codex queue --thread <session> --message …`, does not resume the session, and the *inbox cursor* moving is the verdict of the nudge
Test: `tests/test_dispatch.py` (CodexWake.test_a_live_idle_codex_session_is_nudged_through_its_queue) — NEW, `tests/test_adapters.py` (CodexAdapter.test_nudge_queues_the_wake_prompt_into_the_session) — NEW

#### Scenario: a live busy session is left alone
- **WHEN** a Codex role's thread writer lock is held and the rollout's last task event is `task_started`, and an event for the role arrives
- **THEN** nothing is queued and nothing is resumed; the session's own hooks hand the inbox
Test: `tests/test_dispatch.py` (CodexWake.test_a_live_busy_codex_session_is_left_to_its_hooks) — NEW

#### Scenario: liveness of a closed session
- **WHEN** no process holds the session's thread writer lock (the file is absent or free), and an event for the role arrives
- **THEN** `live` answers `none`: with `relaunch = "on"` the session is resumed by `codex exec resume`, and without it the *owner* gets the start hint
Test: `tests/test_adapters.py` (CodexAdapter.test_live_none_when_no_process_holds_the_writer_lock) — NEW

#### Scenario: an answer arrives while a Codex session works
- **WHEN** a Codex role is working, and an `answer` arrives in its inbox
- **THEN** it is in the session's context after its next tool call, in the shape Codex's `PostToolUse` accepts, a peer's post in an *owner*'s turn is not handed over, and at the same turn's `Stop` the answer is handed once more, marked as a repeat; at the `Stop` of a later turn it is not
Test: `tests/test_hooks.py` (CodexPostToolUse) — NEW
