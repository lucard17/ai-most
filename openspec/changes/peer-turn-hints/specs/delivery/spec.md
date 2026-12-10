## MODIFIED Requirements

### Requirement: Urgent mid-turn, the rest at the end of the turn
The delivery hook SHALL hand over answers to questions, messages and the *[owner](../../../../../docs/glossary.md#owner)*'s reactions after the next tool call, and source events (e.g. GitLab) and the rest in one batch at the end of the turn.
A peer's post MUST NOT be handed over in the middle of an *owner*'s turn — only a line "N more from peers".
A subagent MUST NOT read the inbox.

A peer's post MUST NOT make an *owner*'s turn read-only: it is handled after the turn, and only the turn that handles it is read-only.

The line "N more from peers" SHALL say what follows from the turn's *[origin](../../../../../docs/glossary.md#origin)*:
- in a turn the *owner* started, that the posts are handled in a turn of their own after this one;
- in any other turn (a *[wake](../../../../../docs/glossary.md#wake)*, another session's message), that the posts come at the end of this turn, and that the turn which reads them is read-only, a reply in the thread included;
- where the origin cannot be read, the *owner*'s text.

#### Scenario: an answer arrives while the session works
- **WHEN** the session is working, and an `answer` arrives in its inbox
- **THEN** it is in the session's context after the next tool call
Test: `tests/test_hooks.py` (InboxHook)

#### Scenario: a peer's post in a turn a wake started
- **WHEN** the *dispatcher* woke the session for a colleague's post, and the session runs a tool before the end of the turn
- **THEN** the line says the post comes at the end of this turn, and the post is handed at the turn's end
Test: NEW — `tests/test_hooks.py` (InboxHook.test_peer_line_in_a_wake_turn_says_end_of_this_turn)

#### Scenario: a peer's post in a turn the owner started
- **WHEN** the *owner* typed a task into the terminal, and a colleague's post arrives while the session works on it
- **THEN** the line says the post is handled in a turn of its own, and the post is not handed at this turn's end
Test: `tests/test_hooks.py` (InboxHook)
