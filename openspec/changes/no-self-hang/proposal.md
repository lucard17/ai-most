# A role does not open a terminal question where the owner does not sit: `no-self-hang`

## Why

A role session woken by its inbox, a *[reminder](../../../docs/glossary.md#reminder)* or another session sometimes opens the terminal question dialog while nobody sits at the terminal.
For a role without its own *[bot](../../../docs/glossary.md#bot)* the ask guard passes the dialog today, so the session hangs until someone looks at the pane; on 26.12 roles lost hours this way.
The *[owner](../../../docs/glossary.md#owner)* decided on 26.12: a role's question always goes to chat, and the terminal dialog stays only where the *owner* sits in the session; on 23:40 the same day the *owner* set "sits" to 10 minutes after the last typed input.
A companion project closes a dialog left open and needs the same "sits" answer, so the *[bridge](../../../docs/glossary.md#bridge)* must give it as a command.

## What changes

- The *owner* sits in a session while less than `AIMOST_ASK_TERMINAL_S` has passed since they last typed into it; the default becomes 600 s (it was 1800 s), and a long turn no longer extends it.
- Typing a tool did into the pane does not count: the lifecycle commands as today, and free text listed in `<state>/marks/typed-auto.jsonl` by whoever typed it.
- A role without a *bot*: the ask guard refuses the terminal question dialog where the *owner* does not sit, whatever the role's mode label.
  The refusal shows the way to ask in chat:
  - first a *[card](../../../docs/glossary.md#card)* through the relay of `ASK_MIRROR_VIA` when the relay can post for the role (`aimost post --via <relay connection> --to <owner> --ask …`); the relay signs it with the role's name and the press comes to the role's inbox;
  - else, with `ASK_RELAY_ROLE_<role>` set, `aimost inbox put <mediator> …`, saying that the mediator's answer is information, not a permission.
- A role with a *bot* and the label `cli` asks in the terminal only where the *owner* sits; elsewhere the dialog is refused with the way to ask in chat, and a question *card* to the *owner* passes.
- An unread `answer` wakes a live idle session also in `cli`: without it the question would go to chat and its answer would lie unread.
  The *owner*'s words in the thread of an open question wake it too.
- Text a tool typed and listed no longer clears the *[peer mark](../../../docs/glossary.md#peer-mark)*.
- Where the *owner* sits, the dialog opens as today, with its *[mirror card](../../../docs/glossary.md#mirror-card)*.
- New `aimost ask place <role> [--transcript <path>] --json`: whether the *owner* sits in the role's session, with the times it is decided by.

## Impact

- Affected specs: `authority` (the window of "A session with a *bot* asks the *owner* in chat"; a new requirement for a role without a *bot*; typing marks; the label `cli`; "A *card* to the *owner* is refused where the terminal is the place to ask"), `delivery` (waking in `cli`), `questions` (`aimost ask place`; a scenario of the *mirror card*), `extensions` (the command-line contract).
  Four of these requirements are modified on top of `ask-mirror`, so `ask-mirror` is archived first.
- Affected code: `src/aimost/hooks.py` (`ask_guard`, `card_guard`), `src/aimost/dispatch.py` (an answer wakes a `cli` session), `src/aimost/inbox.py` (`ask_place`, the window), `src/aimost/turn_origin.py` (typing marks), `src/aimost/cli_ask.py` (`place`).
- Affected tests: `tests/test_hooks.py` (AskGuard, AskGuardAuto, a new AskGuardNoBot), `tests/test_dispatch.py` (CliPeerWake), `tests/test_mirror.py` (the world types as the *owner* first), `tests/test_turn_origin.py` (typing marks), `tests/test_ask_cli.py` (Place, Contract).
- Documents: `docs/authority.md` (the window, a role without a *bot*, typing marks), `docs/asks.md` (`aimost ask place`, the label `cli`), `docs/adapters.md` and `docs/trace.md` (what wakes a `cli` session), the connection settings document (`ASK_RELAY_ROLE_<role>`).
- Deployment: a new *bridge* release; no server change.
  A role in a container has no terminal *owner*, so after the update its dialogs are refused; its silence and waits are the existing *[owner notices](../../../docs/glossary.md#owner-notice)* of the dispatcher — checked live in a container once.

## Out of scope

- Closing a dialog that is already open, and pressing keys in a pane: the *bridge* never types into an open dialog.
