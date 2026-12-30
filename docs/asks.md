# Questions to the owner

A session asks the *[owner](glossary.md#owner)* in one of two places: in chat with a question *[card](glossary.md#card)*, or in the terminal question dialog.
Every such question is written into the question registry, a question asked in the terminal gets a *[mirror card](glossary.md#mirror-card)* in chat, and one answer closes the question everywhere.
The behaviour is specified in `openspec/specs/questions/spec.md` and `openspec/specs/authority/spec.md`.

Example: session `ops` is in `cli` mode, the *owner* typed into it a minute ago, and it opens the terminal dialog "Restart the worker?"
with options "now" and "tonight".
The dialog opens at once, and the *owner*'s direct message with the `ops` *[bot](glossary.md#bot)* holds a *card* with the same question, the buttons "now" and "tonight", and the line `asked in the terminal of session ops — a press here reaches the session when its dialog closes`.
The *owner* picks "tonight" in the terminal; the *card* reads `✅ Ответ дан в терминале: tonight`, and a later press on it is refused as on a closed *card*.

## Where a question goes

The ask guard decides where the *owner* is asked (`docs/authority.md`): in the terminal only where the *owner* sits in the session, which means they typed into it less than `AIMOST_ASK_TERMINAL_S` seconds ago.
There a session labelled `cli` asks in the terminal, one labelled `chat` in chat, and one in `auto` where the *owner* spoke last; a role without a *bot* asks in the terminal whatever its label.
Where the *owner* does not sit, the dialog is refused, for the label `cli` too, and the refusal shows the way to ask in chat.
The answer to such a *card* wakes an idle live session even in `cli`, and so do the *owner*'s words in the thread of the open question.
Where the terminal is the place, the session asks with the terminal dialog and ends its turn; its own `aimost post --ask` to the *owner* is refused there, because the *[bridge](glossary.md#bridge)* posts the question's mirror itself and a second *card* would split the answers.
A question to other people (`--to` without the *owner*) goes as a *card* as before.
A session that ends its turn waiting for the *owner*'s answer without an open question card is stopped once per turn by the `wait-guard` Stop hook (`docs/authority.md`, section 5): no question, no answer — ask with a card or do not wait; where the owner sits in the terminal, or the role has no way to ask with a card, the hook is silent.

## The mirror and its place

The *bridge*'s hook on the question dialog writes the question into the registry and posts its mirror before the dialog opens.
A subagent's dialog is not mirrored.
The dialog's questions become the *card*'s parts: the header is the title, the question is the text, and each option's label and description are the button and its meaning.
Every part takes a free-text answer, as the dialog's "Other" does.
A multiple-choice question lists its options in its text and takes its answer as option numbers, `1,3`, which the *bridge* maps back to the labels.

The poster:
- a role with its own *bot* posts the mirror with it, through the connection where it has that *bot* (the role's own connection first);
- a role without one gets its mirror from the relay *bot* of the connection that `ASK_MIRROR_VIA` names — a key read from the default connection, the default connection itself when unset — signed with the role's name; the role need not be admitted to that connection;
- a role no connection can reach gets the registry record only (`mirror: no-connection`).

The role's chat thread is the thread of its latest inbox event that came from chat, through the posting connection, younger than `AIMOST_MIRROR_THREAD_H` hours.
An older thread, or one of another server, is linked from the direct message instead.

The places (`ASK_MIRROR`, `ASK_MIRROR_ROLES`):

| Place | Where the mirror goes |
| ----- | --------------------- |
| `auto` (default) | The role's chat thread, else the *owner*'s direct message. |
| `dm` | The *owner*'s direct message with the posting *bot*. |
| `thread` | The role's chat thread only; without one, no mirror (`mirror: no-thread`). |
| `channel:<name>` | A new thread in that channel of the connection's team, addressed to the *owner*. |
| `off` | No mirror; the registry record only. |

The relay posts into a channel thread only where it is already a member, and never joins a channel for it; otherwise its mirror goes into the *owner*'s direct message with a link to the thread.
Every other relay post keeps the old rule: only the *owner*'s direct message.

The *card* request gets at most `AIMOST_MIRROR_TIMEOUT_S` seconds.
A failure never stops the dialog: the record keeps the reason in `mirror` (`edge-down`, `refused: <why>`).
A *card* the *[edge](glossary.md#edge)* draws after the timeout is found by its ask id on the next *[dispatcher pass](glossary.md#dispatcher-pass)*: an open question adopts it, an answered one has it closed as answered, a cancelled one as cancelled.

## The registry

The registry is `<state>/asks/<role>.jsonl`, one record per question:

| Field | Meaning |
| ----- | ------- |
| `asked` | `chat` (`aimost post --ask`), `terminal` (the terminal dialog) or `local` (`aimost ask new --local`). |
| `spec` | The question as asked: its parts with titles, texts, options, meanings, the recommended option and `multi`. |
| `post` | The *card*'s post id; null for a question without a *card*. |
| `session`, `tool` | The session id and the dialog's tool-use id of a terminal question. |
| `mirror` | The mirror's place, or why there is none. |
| `where`, `answer`, `by`, `answered_at` | The accepted answer: `chat`, `terminal` or `panel`; the text per part; who; when. |

Reconciliation with the server never changes a record that has `where`: the answer accepted first stays the answer.

## One answer

An answer is accepted under a lock on the role's registry, and the first recorded answer wins; a later one gets `already` with the first one's place, author and text.
An answer outside chat first reads the *card* and counts the presses the *edge* attests: an attested press of any part means chat came first and owns the whole question, and its parts not pressed yet wait on the *card*.

- **The terminal.** The hook after the dialog records the answer as `where: terminal` and closes the *card* with the *edge*'s answered request: the *card* reads `✅ Ответ дан в терминале: <answer>` (a panel's answer reads `в панели`), its buttons are gone, and a later press or dialog submission is refused as on a closed *card*; no `answer` event is put, because the session already holds it.
  When chat answered first, the hook tells the session `answered first in chat: <answer> — act on that answer, not on the dialog's`, and names the parts still waiting on the *card*.
- **Chat.** A press on the mirror is recorded as on any *card* and reaches the role as an `answer` event that names the dialog (`mirror: <tool-use id>`).
  While the dialog is open, the dispatcher types no wake and no *[nudge](glossary.md#nudge)* into the session's pane: typed text would land in the dialog's "Other".
  Once the dialog has returned, its event is dropped unread for the parts the dialog's hook already told the session.
- **A panel.** `aimost ask answer --where panel` is accepted for a question with or without a *card*.
  For a question with a *card* it closes the *card* as answered in the panel (`✅ Ответ дан в панели: <answer>`, buttons gone, a later press refused) and puts an `answer` event with the *owner*'s weight into the role's inbox.

A dialog that ends without an answer — the *owner* interrupts it, another hook denies it, or its session dies — leaves an orphan.
The session's next own hook (a new prompt, the end of the turn, a failed dialog, the next tool call of the main agent) cancels it with "the terminal question was closed without an answer"; a subagent's hook never does.
The *dispatcher pass* closes a dialog whose session is gone, whose result stands in the session's transcript (an interrupt leaves one there while the session stays idle), or that is older than `AIMOST_MIRROR_DIALOG_MAX_H` hours.
A dialog counts as open until one of these happens, even when chat or a panel answered its question meanwhile: until then nothing is typed into the session's pane.

## `aimost ask` for panels

`aimost ask` serves the hooks and a local panel; every subcommand prints a JSON object with `--json`.

```
aimost ask new --role <role> (--spec <file.json> | --dialog <file.json> | "<question>" "<option>"…) [--local] [--session <id> --tool <id>]
aimost ask ls [--open] [--role <role>]
aimost ask show <q>
aimost ask answer <q> (--option <n> | --text "<text>") [--part <n>] --where panel
aimost ask cancel <q> "<why>"
aimost ask place <role> [--transcript <path>]
```

`new` prints `q`, `post`, `link`, `mirror` and `state`; `--local` posts nothing.
`ls` and `show` give `q`, `role`, `asked`, `title`, `spec`, `to`, `at`, `ttl`, `blocking`, `state`, `post`, `link`, `mirror`, `session`, `tool`, `where`, `answer` and `by`; a question with a *card* takes its state from the server.
`answer` prints `result` (`accepted`, `already` or `refused`) with `where`, `by`, `answer` and, when refused, `why` and the *card*'s `link`; it exits 0, 1 for `already` and 2 for `refused`.
The command takes `--where panel` only and no answerer's login: `by` is the *owner* of the role's connection, or the operating-system user without one.
`cancel` closes the *card* as `aimost post --cancel` does; for a question without a *card* it only writes the record.

`aimost ask place` says whether the *owner* sits in the role's session and where the ask guard sends its question now:

```
{"role": "ops", "sits": true, "place": "terminal", "typed_at": 1766790000, "chat_at": 1766789000, "via": "", "thread": "", "window_s": 600}
```

`sits` rests on the time of the last typing alone, so a closed or crashed session stops "sitting" when the window ends.
`place` is `terminal` or `chat`; for `chat`, `via` and `thread` name the connection and the thread, and an empty `thread` is the direct message.
An empty `via` with `chat` means that no *bot* and no relay posts for the role.
`typed_at` and `chat_at` are Unix seconds, 0 when there was none.
Without `--transcript` it reads the Claude Code session of the role's name; without such a session, and for a Codex session, `sits` is false.
It exits 0 with the answer and 2 for a role name that is not valid; it only reads files and makes no network call.
A tool that finds no `aimost`, or gets another exit code, takes it as "does not sit".

In a role session's shell, `aimost ask new` and `aimost ask answer` are refused, a subagent's too: the hooks and the panel call them, not the session.
The ask guard refuses them by the command's text on Claude Code, and the command itself refuses them wherever an agent harness marks its shell (`CLAUDECODE`, the `mcode` tools' variables, Codex's `CODEX_SANDBOX`, `CODEX_SANDBOX_NETWORK_DISABLED` or `CODEX_THREAD_ID`).
Both guard against steered text, not against a process of the same operating-system user.
`aimost ask new` without `--tool` writes a local question (`asked: local`), even when it posts a *card*: only a dialog's question is ever closed as an orphan.
For a role that no connection admits and that has no *bot* of its own, `aimost ask new` without `--local` is refused: a press on its card could not reach it.
`aimost ask ls`, `aimost ask show`, `aimost ask cancel` and `aimost ask place` pass.
A confirmation (`aimost confirm`) has no mirror and no answer outside its *card*.

## Settings

| Setting | Where | Default | Meaning |
| ------- | ----- | ------- | ------- |
| `ASK_MIRROR` | A connection key | `auto` | The mirror's place for every role of that connection; a bad value reads as `auto` and is logged. |
| `ASK_MIRROR_ROLES` | A connection key | — | `<role pattern>=<place>,…`, for example `review-*=thread,ops=channel:ops-room`; the first match wins. |
| `ASK_MIRROR_VIA` | A key of the default connection | the default connection | The connection whose relay posts the mirrors of roles without a *bot*. |
| `ASK_RELAY_ROLE_<role>` | A key of the role's own connection, else of the default connection | — | The mediator: the role that takes the questions of a role without a *bot* and without a relay. |
| `AIMOST_ASK_TERMINAL_S` | The environment | 600 | Seconds after their last typing during which the *owner* sits in a session; a value that is not a positive number reads as the default. |
| `AIMOST_MIRROR_TIMEOUT_S` | The environment | 5 | Seconds the hook gives the *card* request. |
| `AIMOST_MIRROR_THREAD_H` | The environment | 24 | How old the role's chat thread may be and still take the mirror. |
| `AIMOST_MIRROR_DIALOG_MAX_H` | The environment | 12 | After this many hours an open dialog with no trace of its end is closed as an orphan. |
