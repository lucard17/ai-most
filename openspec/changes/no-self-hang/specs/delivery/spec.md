## MODIFIED Requirements

### Requirement: Session mode — chat or cli
A session's mode SHALL be one of three values, written in the role's mode file:
- `auto`, the default; a missing file reads as `auto`;
- `chat`: the inbox wakes the session and delivers mid-turn, questions go to chat (a role without a *bot* asks in the terminal while the *owner* sits, authority spec);
- `cli`: cut off from the inbox, woken only by a local peer's message, a *[reminder](../../../../../docs/glossary.md#reminder)*, an `answer` or the *owner*'s words beside an open question; other events wait for `/inbox` typed by the *[owner](../../../../../docs/glossary.md#owner)*; questions in the terminal where the *owner* sits, else in chat (authority spec).

**The effective mode.** For `chat` and `cli` it is the value itself.
In `auto` the session SHALL be woken and delivered to as the mode derived for it: `chat` if the role is named in the *[wake registry](../../../../../docs/glossary.md#wake-registry)*, has its own *[bot](../../../../../docs/glossary.md#bot)* or is live in the background, otherwise `cli`.
An effective mode MUST NOT decide where a question goes: that is the authority spec's rule.

**A broken registry.** Mode derivation needs only the name.
When a registry is present but cannot be resolved into entries (a newer `version`, damage), a name a line-level scan of the file recovers in either shape's name syntax keeps its role in `chat`.
A half-broken registry MUST NOT silently re-label roles to `cli`, which would change receipts and hook behavior along with waking.
A damage so complete that no name is recoverable derives as an unlisted role, and the visible wake-off reason naming the file tells the *owner* that happened.

**A live background session** MUST NOT be set to `cli` (nobody reads its terminal): `aimost inbox mode <role> cli` and `/agent mode <role> cli` SHALL refuse it with the same reason, the command line with exit code 3. A session that is not live is not refused.

A session in `auto` that is live in the background SHALL have the effective mode `chat` while it is so, with the source `background`.
It is so when its *[adapter](../../../../../docs/glossary.md#adapter)*'s `sessions()` reports it `background` or `role_session`, or when its own hook runs with `CLAUDE_CODE_SESSION_ATTENDED=0`, as a role started with `--agent`, or under Codex.
The derivation is recomputed on every read and leaves nothing behind, so the same session attached to a terminal and typed into is not held in `chat` by its past.

**Writing and reading the mode.** The mode SHALL be the *owner*'s choice only: no hook, dispatcher or launch writes the mode file.
`aimost inbox mode <role> auto|chat|cli` SHALL write the value; `aimost inbox mode <role>` SHALL print the value first and, for `auto`, the effective mode with its source after an arrow.
Callers that need the effective mode read it from `inbox.mode_of`, not from the printed line.

**Waking in `cli`.** The dispatcher MUST NOT wake the session except for these unread events, not held:
- a local peer event: kind `message` or none, no `via`;
- a *reminder*;
- an `answer`, with or without `via`, that the dialog has not already told the session: a question sent to chat because nobody sat at the terminal would otherwise get an answer nobody reads;
- a `message` or a `question` of the *owner* in the thread of a question the role has open: a person often answers with words instead of a button.
  The *bridge* looks this up in its own question registry, without the network.

It then wakes only a live idle session, and MUST NOT launch, resume or report as an orphan a closed one.

**Delivery in `cli`.** The delivery hook MUST NOT deliver on PostToolUse nor block Stop and SHALL show the *owner* "📬 N new in inbox — /inbox".
`aimost inbox put` SHALL store the event and tell the sender the session answers on `/inbox`; the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL react ⌨️ instead of 📬.
The peer guard MUST act in `cli` as in `chat`.

#### Scenario: a session started by hand
- **WHEN** the *owner* starts `claude`, names the session `foo`, it has no *bot* and is not named in the *wake registry*
- **THEN** `aimost inbox mode foo` prints `auto → cli (default)`; chat events do not wake it
Test: `tests/test_inbox.py` (SessionMode)

#### Scenario: a role with a bot in auto
- **WHEN** `foo` has its own *bot* and its mode is `auto`
- **THEN** `aimost inbox mode foo` prints `auto → chat (own bot; questions where the owner spoke last …)`
Test: `tests/test_inbox.py` (SessionMode)

#### Scenario: another session writes to a cli session
- **WHEN** a session calls `aimost inbox put foo --from hash "…"`, and `foo` is in `cli`
- **THEN** the event is stored, the sender sees "foo is in CLI mode — it is woken if idle and live, otherwise it answers when its *owner* runs /inbox", exit 0
Test: `tests/test_inbox.py` (SessionMode)

#### Scenario: the registry is broken, the role keeps its shape
- **WHEN** the registry file cannot be resolved into entries and `foo` was named in it
- **THEN** `foo` still derives `chat`, and the wake-off reason reaches the *owner* the registry requirement says
Test: `tests/test_wake_readers.py` (ModeOf)

#### Scenario: a peer's message wakes an idle cli session
- **WHEN** a session on the same machine puts a message into the inbox of an idle live `cli` session, along with a chat event
- **THEN** the dispatcher wakes it once with "1 new in inbox — /inbox" (the peer events only); the session reads its inbox itself
Test: `tests/test_dispatch.py` (CliPeerWake)

#### Scenario: a chat event does not
- **WHEN** only chat events (with `via`) or other kinds, except an `answer`, a *reminder* and the *owner*'s words beside an open question, are unread in a `cli` inbox
- **THEN** nobody is woken and the *[decision log](../../../../../docs/glossary.md#decision-log)* says `mode-cli`
Test: `tests/test_dispatch.py` (CliPeerWake, Trace)

#### Scenario: an answer wakes an idle cli session
- **WHEN** an idle live `cli` session asked by a *[card](../../../../../docs/glossary.md#card)* because the *owner* did not sit in it, and the *owner* presses an option
- **THEN** the dispatcher wakes the session once and it reads the answer from its inbox; a chat message in another thread wakes nobody
Test: NEW `tests/test_dispatch.py` (CliPeerWake.test_an_answer_wakes_an_idle_cli_session)

#### Scenario: the owner answers with words
- **WHEN** an idle live `cli` session has an open question, and the *owner* writes in its thread instead of pressing a button; then a colleague writes there, and the *owner* writes in another thread
- **THEN** the *owner*'s words in the thread of the question wake the session once; the other two wake nobody
Test: NEW `tests/test_dispatch.py` (CliPeerWake.test_the_owners_words_beside_an_open_question_wake)

#### Scenario: a closed cli session is left alone
- **WHEN** a peer's message waits for a `cli` session that is not live
- **THEN** nothing is launched or resumed, no direct message goes out, the log has one line an hour and the *decision log* says `cli-no-live`
Test: `tests/test_dispatch.py` (CliPeerWake)

#### Scenario: a background session is refused cli at the command line
- **WHEN** `aimost inbox mode ops cli` is run while a live background session named `ops` exists
- **THEN** exit code 3 with the reason, and the mode file is not changed; for a closed `ops` the value is written
Test: `tests/test_commands.py` (Mode), `tests/test_inbox.py` (SessionMode)

#### Scenario: a role session in auto
- **WHEN** a live session named `ops` is reported with `role_session` by its *adapter* and its mode is `auto`
- **THEN** its effective mode is `chat` with the source `background`, and the mode file is not written
Test: `tests/test_dispatch.py` (CliModeRows.test_a_role_session_row_in_auto_writes_no_label)

#### Scenario: a background session the owner attaches to and types into
- **WHEN** a session `ops` in `auto` runs in the background with its own *bot*, the *owner* attaches a terminal to it and types a message, and the session asks a blocking question in that turn
- **THEN** the question is asked in the terminal, the mode file of `ops` is unchanged, and `aimost inbox mode ops` prints `auto → chat (background; questions where the owner spoke last …)`
Test: `tests/test_hooks.py` (AskGuardAuto.test_background_session_in_auto_asks_in_the_terminal_when_the_owner_typed), `tests/test_inbox.py` (SessionMode.test_background_fact_resolves_auto_to_chat_and_writes_nothing, SessionMode.test_printed_line_starts_with_the_value)
