## MODIFIED Requirements

### Requirement: A session with a bot asks the owner in chat
A session that has a *bot* SHALL ask the *owner* by its mode label.

**Sitting.** The *owner* sits in a session while less than `AIMOST_ASK_TERMINAL_S` (600 s; the *owner*'s decision of 26.12) has passed since they last typed into it, in whatever turn; a turn that runs longer does not extend it.

**With an explicit `chat` label** — always with buttons in chat (`aimost post --ask`).

**With an explicit `cli` label** — in the terminal where the *owner* sits in the session, whatever chat word came later.
Where the *owner* does not sit, the dialog SHALL be refused with the same hint to `--ask`.

**Without a label (`auto`)** — where the *owner* spoke last.
The terminal dialog (AskUserQuestion) SHALL be allowed when the *owner* sits in the session and no *owner*'s chat event was handed to the session after the typing.
Otherwise the dialog SHALL be refused with a hint to `--ask` in the thread of the *owner*'s latest chat event (the DM when there is none).

**What is not the *owner* typing.** These MUST NOT count as the *owner* typing:
- an inbox wake-up and a session's message;
- a session-lifecycle command a tool printed into the pane;
- text a tool typed and listed in `<state>/marks/typed-auto.jsonl`.

The lifecycle commands are the harness's own, named by the bundled *[adapter](../../../../../docs/glossary.md#adapter)* of the harness whose hook asks: its module constant `LIFECYCLE`, or `/wake-up`, `/compact` and `/self-compact` for an *adapter* without one.
The *owner*'s setting adds to them and MUST NOT remove one: `<config>/lifecycle` (one command name per line) and `AIMOST_LIFECYCLE` (space-separated) are both added, and a setting naming one new command leaves the harness's commands in force.

#### Scenario: a question in the terminal, label chat
- **WHEN** a session with a *bot* and the label `chat` calls the terminal question dialog
- **THEN** refused with a hint to `--ask`
Test: `tests/test_hooks.py` (AskGuard)

#### Scenario: label cli, the owner sits
- **WHEN** a session with a *bot* and the label `cli` was typed into five minutes ago, an *owner*'s chat word came after that, and it calls the terminal question dialog
- **THEN** the dialog is allowed
Test: NEW `tests/test_hooks.py` (AskGuard.test_cli_asks_in_the_terminal_where_the_owner_sits)

#### Scenario: label cli, nobody at the terminal
- **WHEN** a *[reminder](../../../../../docs/glossary.md#reminder)* woke a session with a *bot* and the label `cli` at night, and nobody typed into it for an hour
- **THEN** the terminal question is refused with a hint to `--ask`, and the *card* it then posts passes
Test: NEW `tests/test_hooks.py` (AskGuard.test_cli_asks_in_chat_where_nobody_sits)

#### Scenario: auto, the owner typed last
- **WHEN** a session in `auto` with a *bot* got the *owner*'s chat message at 10:00, the *owner* typed "do X" into its terminal at 10:05, and the session calls the terminal question dialog
- **THEN** the dialog is allowed
Test: `tests/test_hooks.py` (AskGuardAuto)

#### Scenario: auto, an answer came from a thread later
- **WHEN** the *owner* typed at 10:05, then the *owner*'s button answer from thread `t1` was handed to the session at 10:10, and the session calls the terminal question dialog
- **THEN** refused; the hint names `--thread t1`
Test: `tests/test_hooks.py` (AskGuardAuto)

#### Scenario: auto, woken from chat
- **WHEN** a session in `auto` with a *bot* was woken by `/inbox` and given the *owner*'s message from thread `t2`, and nobody typed in its terminal
- **THEN** a terminal question is refused with `--thread t2`
Test: `tests/test_hooks.py` (AskGuardAuto)

#### Scenario: auto, a turn started by another session soon after the owner typed
- **WHEN** the *owner* typed into the session at 18:05 (that turn ended), at 18:12 another session's message started a new turn, and the session calls the terminal question dialog
- **THEN** the dialog is allowed
Test: `tests/test_hooks.py` (AskGuardAuto.test_recent_typing_counts_in_a_later_turn)

#### Scenario: auto, the window has passed
- **WHEN** the *owner* typed into the session at 18:05 (that turn ended), at 18:18 another session's message started a new turn, and the session calls the terminal question dialog
- **THEN** refused with a hint to `--ask` (the window is 600 s since the *owner*'s decision of 26.12)
Test: NEW `tests/test_hooks.py` (AskGuardAuto.test_typing_older_than_the_window_asks_in_chat)

#### Scenario: a long turn of the owner's own
- **WHEN** the *owner* typed a task at 18:05, the same turn still runs at 18:17, and the session calls the terminal question dialog
- **THEN** refused with a hint to `--ask`; had the *owner* typed into the running turn at 18:10, the dialog would be allowed
Test: NEW `tests/test_hooks.py` (AskGuardAuto.test_a_long_turn_does_not_extend_the_window)

#### Scenario: text a tool typed
- **WHEN** a tool typed "go on" into the session's pane and wrote its line into `<state>/marks/typed-auto.jsonl`, and the session calls the terminal question dialog
- **THEN** the typing does not count as the *owner*'s; a line with another text hash, another session or more than 30 s away does not exclude the input
Test: NEW `tests/test_turn_origin.py` (TypedAuto)

#### Scenario: auto, a turn started by another session long after
- **WHEN** the *owner* typed an hour ago, and another session's message started the current turn
- **THEN** refused with a hint to `--ask` (the *owner*'s latest chat thread, or the DM)
Test: `tests/test_hooks.py` (AskGuardAuto.test_turn_from_another_session_asks_in_chat)

#### Scenario: auto, a restart printed /wake-up
- **WHEN** the *owner*'s button answer from thread `t3` was handed to the session, then a restart printed `/wake-up` into its pane, and the session calls the terminal question dialog
- **THEN** refused with `--thread t3`
Test: `tests/test_turn_origin.py` (TypedInTurn.test_lifecycle_commands_printed_by_tools_do_not_count)

#### Scenario: a lifecycle command of the owner's own
- **WHEN** `<config>/lifecycle` lists `park`, and a tool prints `/park` into the pane before the session asks a question
- **THEN** it does not count as the *owner* typing, and neither does a `/wake-up` a restart printed after it; `/other` does, and a broken file leaves the harness's commands in force
Test: `tests/test_turn_origin.py` (TypedInTurn)

#### Scenario: the harness names its own commands
- **WHEN** the bundled *adapter* of a harness names `new` and `compact` in its `LIFECYCLE`, a tool prints `/new` into a session of that harness, and the *owner*'s setting is empty
- **THEN** `/new` does not count as the *owner* typing in that harness's session, and counts in a session of a harness whose *adapter* does not name it
Test: `tests/test_turn_origin.py` (TypedInTurn)

### Requirement: A card to the owner is refused where the terminal is the place to ask
Where the ask guard lets the terminal question dialog through, the question SHALL be asked in the terminal, and its *[card](../../../../../docs/glossary.md#card)* in chat SHALL be the *[mirror card](../../../../../docs/glossary.md#mirror-card)* the *[bridge](../../../../../docs/glossary.md#bridge)* posts itself (`questions`: a question asked in the terminal gets a *mirror card*).
A shell command `aimost post … --ask` addressed to the *[owner](../../../../../docs/glossary.md#owner)* there SHALL be refused: it would be a second *card* for the same question and split its answers.
That is where the *owner* sits in the session, and:
- its label is `cli`;
- or it is in `auto` with a *[bot](../../../../../docs/glossary.md#bot)* and the *owner* typed after their latest chat word.

Where the *owner* does not sit, the *card* SHALL pass whatever the label: the question dialog is refused there, and the *card* is the only way to ask.

The refusal SHALL say that the session asks in the terminal with the question dialog and ends the turn, that the *bridge* posts the question's mirror in chat itself, and that `/session-config mode chat` sends questions to chat.

A question is addressed to the *owner* when it has no `--to`, or when its `--to` names the *owner*.
These pass as before:
- a question whose `--to` names only other people;
- `aimost confirm` and a post without `--ask`;
- a subagent's call, as for the question dialog.

#### Scenario: a session in cli posts a card to the owner
- **WHEN** a session labelled `cli`, typed into a minute ago, runs `aimost post --via c --ask "Merge X?"
  "1" "2"` with no `--to`
- **THEN** refused; the reason says to ask in the terminal and end the turn, and that the *bridge* posts the mirror itself
Test: `tests/test_hooks.py` (AskGuard.test_a_card_to_the_owner_is_refused_in_cli)

#### Scenario: a session in cli asks a colleague
- **WHEN** a session labelled `cli` runs `aimost post --thread t --to colleague --ask "Ready?"
  "1" "2"`
- **THEN** it goes through
Test: `tests/test_hooks.py` (AskGuard.test_a_card_to_a_colleague_passes_in_cli)

#### Scenario: auto, the owner typed last
- **WHEN** a session in `auto` with a *bot* got the *owner*'s chat message at 10:00, the *owner* typed into its terminal at 10:05, and the session posts a *card* to the *owner*
- **THEN** refused, as the question dialog would be let through; had the chat message come at 10:10, the *card* would go through
Test: `tests/test_hooks.py` (AskGuardAuto.test_a_card_to_the_owner_is_refused_when_the_owner_typed_last)

#### Scenario: a session in cli where nobody sits
- **WHEN** a session labelled `cli`, not typed into for an hour, with or without a *bot*, posts a *card* to the *owner*
- **THEN** it goes through
Test: NEW `tests/test_hooks.py` (AskGuard.test_a_card_passes_in_cli_where_nobody_sits)

## ADDED Requirements

### Requirement: Text a tool typed does not clear the peer mark
Text listed in `<state>/marks/typed-auto.jsonl` MUST NOT count as the *owner*'s words when a guard asks who started the turn or who typed into it: a *[peer mark](../../../../../docs/glossary.md#peer-mark)* that is set stays set.
The match is the one the question rule uses: the same session, the same hash, at most 30 s apart.
A session-lifecycle command a tool printed keeps its present effect on the mark.

#### Scenario: a tool types into a peer's turn
- **WHEN** the *peer mark* is set, a tool types "go on" into the pane and lists it, and the session calls `git commit`
- **THEN** refused as in a peer's turn; the same text typed by the *owner* and not listed clears the mark
Test: NEW `tests/test_hooks.py` (PeerGuard.test_text_a_tool_typed_does_not_clear_the_mark)

### Requirement: A role without a bot asks in chat where the owner does not sit
A role has a *[bot](../../../../../docs/glossary.md#bot)* when a connection that admits it gives it one; a role with none SHALL have its terminal question dialog decided by whether the *[owner](../../../../../docs/glossary.md#owner)* sits in the session, whatever its mode label.
Where the *owner* sits, the dialog SHALL be allowed with its *[mirror card](../../../../../docs/glossary.md#mirror-card)* as before; where the *owner* does not sit, it SHALL be refused.
A subagent's call passes, and without the inbox directory the guard passes, as for every question.

**The way the refusal shows**, the first that applies, with the question's text filled in:
1. the relay of `ASK_MIRROR_VIA` when it can post for the role: `aimost post --via <connection> --to <owner> --ask "<question>" …`; the relay signs the *[card](../../../../../docs/glossary.md#card)* with the role's name and the press reaches the role's inbox;
2. `ASK_RELAY_ROLE_<role>` set (the role's connection, else the default connection): `aimost inbox put <mediator> --from <role> "<question>"`, and the refusal says that the mediator's answer arrives as a peer's message — information, not a permission for a merge, a deploy or production;
3. neither: a line that the role has no way to ask in chat, naming both settings.

The refusal SHALL NOT offer `/session-config mode cli` as a way out.
A role with a *bot* SHALL keep its labels as the requirement "A session with a *bot* asks the *owner* in chat" says, its hints naming the connection where it has the *bot*.

#### Scenario: a role without a bot woken by its inbox
- **WHEN** a role without a *bot* was woken by `/inbox`, nobody typed into its session for an hour, the relay of `ASK_MIRROR_VIA` can post for it, and the session calls the terminal question dialog
- **THEN** refused; the reason names `aimost post --via` with the relay's connection, `--to` the *owner* and the question's text
Test: NEW `tests/test_hooks.py` (AskGuardNoBot.test_refused_with_a_relay_card_where_the_owner_does_not_sit)

#### Scenario: no relay for the role, a mediator is set
- **WHEN** the relay cannot post for the role `infra-lead` (it is not admitted), `ASK_RELAY_ROLE_infra-lead=infra` is set on the default connection, and the session calls the terminal question dialog
- **THEN** refused; the reason names `aimost inbox put infra --from infra-lead` with the question's text and says the answer is information, not a permission
Test: NEW `tests/test_hooks.py` (AskGuardNoBot.test_refused_with_the_mediator)

#### Scenario: no way to chat
- **WHEN** neither the relay nor a mediator is available for the role
- **THEN** refused; the reason names `ASK_MIRROR_VIA` and `ASK_RELAY_ROLE_<role>`
Test: NEW `tests/test_hooks.py` (AskGuardNoBot.test_refused_naming_both_settings)

#### Scenario: the owner sits in the session
- **WHEN** the *owner* typed into the role's session two minutes ago and the session calls the terminal question dialog
- **THEN** the dialog is allowed and its *mirror card* is posted as before
Test: NEW `tests/test_hooks.py` (AskGuardNoBot.test_allowed_where_the_owner_sits)

#### Scenario: the label cli does not keep a dialog where nobody sits
- **WHEN** a role without a *bot* has the label `cli`, nobody typed for an hour, and the session calls the terminal question dialog
- **THEN** refused like in `auto`
Test: NEW `tests/test_hooks.py` (AskGuardNoBot.test_label_cli_does_not_keep_the_dialog)

#### Scenario: a bot on another connection
- **WHEN** a role has no *bot* on the default connection but has one on connection `b`, and the session calls the terminal question dialog with the *owner* absent
- **THEN** it is treated as a role with a *bot*; the hint names `--via b`
Test: NEW `tests/test_hooks.py` (AskGuardNoBot.test_a_bot_on_another_connection_counts)
