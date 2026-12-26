# A question asked in the terminal gets a mirror card in chat; one registry answers all places: `ask-mirror`

## Why

A session asks the *[owner](../../../docs/glossary.md#owner)* in one place: in chat with a question *[card](../../../docs/glossary.md#card)*, or in the terminal dialog.
A terminal question waits for the *owner* to come to that terminal, and the *owner* away from the machine only gets a `✋` notice that the session waits.
A session without a *[bot](../../../docs/glossary.md#bot)* has no *card* at all, and a local panel that lists the open questions has no registry to read them from: the question registry is written only by `aimost post --ask`.

## What changes

- Every question a session asks in the terminal dialog is written into the question registry, and, where the session can reach chat, gets a *[mirror card](../../../docs/glossary.md#mirror-card)*: the same question as a *card* in chat.
  The *[bridge](../../../docs/glossary.md#bridge)*'s own hooks on the question dialog post the mirror before the dialog opens and close it after the dialog is answered.
- The mirror goes, by default, into the chat thread where the role works on its matter, and without one to the direct message of the *owner* with the role's own *bot*.
  Connection keys choose the place for all roles and per role: `ASK_MIRROR` (`auto`, `dm`, `thread`, `channel:<name>`, `off`) and `ASK_MIRROR_ROLES`.
- A session without its own *bot* gets its mirror from the connection's relay *bot*, signed with the role's name, by the same rule of place; into a channel thread only where the relay is a member, else the *owner*'s direct message with a link to the thread; the connection is named by `ASK_MIRROR_VIA` (default: the default connection).
  The role need not be admitted to that connection for its mirror: one shared relay mirrors every agent without a *bot*, by the *owner*'s decision.
  A session no connection can reach is written into the registry only.
- One answer closes the question everywhere; the registry is the authority, and the first recorded answer wins:
  - an answer in the terminal closes the *mirror card* in chat ("answered in the terminal: …");
  - a press on the *mirror card* is recorded as today and comes to the session as an `answer` event; the dialog still open in the terminal is the local panel's to fill;
  - a late second answer is refused with the first one (where, who, what).
- A new command `aimost ask` for hooks and a local panel: `new`, `ls`, `show`, `answer --where panel`, `cancel`; all print JSON with `--json`; a terminal answer is recorded only by the hook.
- An answer from a local panel counts as the *owner*'s word only for a question without a *card*, the same weight as the *owner* typing in the terminal; a question with a *card* is answered only on the *card*.
- The authority rule "a *card* to the *owner* is refused where the terminal is the place to ask" changes: such a question is asked in the terminal and its *card* in chat is the mirror the *bridge* posts itself.
  A session's own `aimost post --ask` to the *owner* there stays refused, because it would be a second *card* for the same question.
- In a role session's shell tool, `aimost ask new` and `aimost ask answer` are refused: the hooks and the panel call them, not the session.

## Impact

- Affected specs: `extensions` (the command-line contract for other tools gains `aimost ask`); `delivery` (the relay requirement modified: a *mirror card* into a channel thread where the relay is a member); `questions` (requirements added: the mirror, the registry for every question, `aimost ask`, one answer closes everywhere); `authority` (the card-in-the-terminal requirement modified; requirements added: a panel answer weighs as the *owner*'s only without a *card*, the session's shell may not answer its own question).
- Affected code: new `src/aimost/cli_ask.py`, `src/aimost/mirror.py`; `src/aimost/askstore.py` (new fields, a lock, the answer record); `src/aimost/hooks.py` (the ask hook posts and closes mirrors; the shell guard on `aimost ask`); `src/aimost/post.py` (the cancel path used for closing, reconciliation keeps a recorded answer); `src/aimost/waiting.py` (an answer event of a mirror names its dialog); `src/aimost/cli.py` (the command); `hooks/hooks.json` (PostToolUse on the question dialog).
- Affected tests: new `tests/test_ask_cli.py`, `tests/test_mirror.py`; `tests/test_hooks.py` (AskGuard, the shell guard).
- Documents: new `docs/asks.md`; `docs/glossary.md` (*mirror card*); `README.md` (a line and a link).
- Deployment: a new *bridge* release; no server change; the *[edge](../../../docs/glossary.md#edge)* closes a mirror with its existing cancel outcome.

## Out of scope

- The local panel and typing the answer into an open terminal dialog belong to the panel's own project; this change gives them the command.
- `aimost confirm` stays a *card* pressed in chat only: a confirmation has no mirror and no terminal or panel answer.
