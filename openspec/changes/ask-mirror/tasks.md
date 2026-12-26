# Tasks — ask-mirror

## 1. Red tests first

- [x] `tests/test_mirror.py` (Registry, Post, Place, Answer, Dismissed): the record of a terminal question with and without a bot; the mirror card's parts, context line and place (`auto` with and without a chat thread, `dm`, `thread`, `channel:<name>`, `off`, per role); the relay mirror in a thread it is a member of and the direct message with a link otherwise; the timeout and the edge down; terminal first, chat first, the press attested before the bridge's pass; orphans cancelled by the next hook and the dispatcher pass; a late card adopted; one part pressed owns the question; the thread of another server or too old; the event of a returned dialog dropped and no nudge into an open dialog; an answered record kept through reconciliation.
- [x] `tests/test_ask_cli.py` (and PanelWeight): `new`, `ls`, `show`, `answer`, `cancel` with `--json`; exit codes; a panel answer accepted without a card and refused with one; `--where terminal` refused by the command; the `answer` event with the owner's weight; no `--by`.
- [x] `tests/test_hooks.py`: AskCommandGuard (`ask new` and `ask answer` refused in a role session's shell, `ls`, `show`, `cancel` pass); AskGuard refusal text names the mirror.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_mirror.py"` and `-p "test_ask_cli.py"` — red on the old code (no `mirror` module, no `aimost ask`).

## 2. Registry, mirror and the command

- [x] `src/aimost/askstore.py`: the new fields, a registry lock, the answer record; `post.open_asks` and the bridge's reconciliation keep a record that has `where`.
- [x] `src/aimost/mirror.py`: the dialog to a spec, the place (`ASK_MIRROR`, `ASK_MIRROR_ROLES`, `ASK_MIRROR_VIA`, the role's chat thread), the poster (own bot or relay), the timeout, the one-answer path and closing through the edge's cancel request.
- [x] `src/aimost/post.py`: `aimost post --ask` writes `asked: chat` and `spec`; the relay's mirror exception (a channel thread where it is a member).
- [x] `src/aimost/waiting.py`: a mirror's answer event names the dialog; a relay mirror's answer reaches its role by the registry.
- [x] `src/aimost/dispatch.py`: no wake or nudge into a session with an open terminal question; the pass cancels orphans of gone sessions and adopts late cards; `src/aimost/inbox.py`: the event of a returned dialog is dropped.
- [x] `src/aimost/cli_ask.py` and `src/aimost/cli.py`: the `aimost ask` command.
- [x] `src/aimost/hooks.py` and `hooks/hooks.json`: the ask hook posts the mirror where it lets the dialog through; a PostToolUse hook on the dialog records the terminal answer; the next hook of the session cancels an orphaned mirror; the shell guard on `aimost ask new|answer`; the new card-refusal text.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_mirror.py"`, `-p "test_ask_cli.py"` and `-p "test_hooks.py"` — green.

## 3. Documents

- [x] `docs/asks.md`: where a question goes, the mirror and its place, the registry, one answer, `aimost ask` for panels, the settings.
- [x] `SECURITY.md`: the two local exceptions to "the owner's word comes only from the chat server" (the terminal dialog, a panel answer without a card) and the shell guard on `aimost ask`.
- [x] `docs/glossary.md`: the *mirror card* entry; `README.md`: a line and the link to `docs/asks.md`; `docs/backlog.md`: the edge's own "answered in the terminal" outcome.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` — green.

## 4. The suite and the change gates

- [x] Run the whole offline suite and the OpenSpec shape and prose gates after the documents.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_openspec_shape.py"` — green.
