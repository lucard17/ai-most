# Design: mirror cards of terminal questions and one registry for every question

## Decisions

### D1. The registry holds every question, with or without a card

The question registry `<state>/asks/<role>.jsonl` stays append-only, folded by ask id, and gains fields:

| Field | Meaning |
| --- | --- |
| `asked` | `chat` (a session's `aimost post --ask`), `terminal` (the terminal dialog, mirrored), `local` (`aimost ask new --local`) |
| `spec` | the question as asked: `parts` with `title`, `text`, `options`, `rec`, `multi`; a panel draws it without the *[card](../../../docs/glossary.md#card)* |
| `session`, `tool` | the session id and the dialog's tool-use id of a terminal question; a panel checks that the open dialog is this one |
| `where`, `answer`, `by`, `answered_at` | the accepted answer: `chat`, `terminal` or `panel`; per part `{"<n>": "<text>"}`; who; when |
| `mirror` | the mirror's place as resolved (`dm`, `thread`, `channel:<name>`) or why there is none (`off`, `no-connection`, `edge-down`, `no-thread`) |

`post` is null for a question without a *card*; the ask id `q` is sent with the *card* request even when no *card* came back in time (D2).
Answering and closing take a file lock on the role's registry (`oslock`), so two places that answer at once are ordered.
Reconciliation with the server (`post.open_asks` and the *[bridge](../../../docs/glossary.md#bridge)*) never turns a record that has `where` into another state: an answered question stays answered, whatever its *card* shows.

### D2. The hooks post the mirror and close it

The *bridge*'s PreToolUse hook on the question dialog (`ask-guard`) already decides whether the dialog may open.
Where it lets the dialog through for a session that has a role name, it now also writes the question into the registry (`asked: terminal`) and posts its mirror, then lets the dialog open.
This change mirrors the Claude Code dialog (`AskUserQuestion`); a harness whose *[adapter](../../../docs/glossary.md#adapter)* names no question dialog has no terminal question to mirror.
A subagent's dialog (`agent_id` in the input) is neither guarded nor mirrored, as now.

The dialog's questions become the *card*'s parts: `header` → the part's title, `question` → its text, each option's `label` and `description` → the option and its meaning.
Every part of a mirror takes a free-text answer, as the dialog's "Other" does.
A `multiSelect` question becomes a part marked `multi` whose answer is typed as option numbers, `1,3`, which the answer maps back to the labels; its options are listed in its text, because the *[edge](../../../docs/glossary.md#edge)* has no multi-choice button.
The *card*'s context line says `asked in the terminal of session <role> — a press here reaches the session when its dialog closes`.

The hook gives the *card* request at most `AIMOST_MIRROR_TIMEOUT_S` seconds (5 by default); a failure never stops the dialog, and the record keeps the reason in `mirror`.
A *card* the *edge* draws after the timeout is found by its `q` on the next *bridge* pass: an open record adopts it (`post` set), an answered or cancelled one has it cancelled with the same reason as D4.

A new PostToolUse hook on the question dialog reads the dialog's answers from the tool response and calls the answer path with `where: terminal` (D4).
When the result is `already`, the hook returns context to the session: `answered first in <where>: <answer> — act on that answer, not on the dialog's`.

**Orphans.** A mirror can outlive its dialog: the *owner* interrupts it (no PostToolUse and no Stop), another hook denies the dialog after the mirror was posted, or the session dies.
The session's next own hook — UserPromptSubmit, Stop, PostToolUseFailure, or a PreToolUse of the main agent, never a hook with `agent_id` — cancels its open terminal questions whose dialog is not the one now running, with "the terminal question was closed without an answer".
The *[dispatcher pass](../../../docs/glossary.md#dispatcher-pass)* cancels open terminal questions whose session is gone (the *adapter* reports no live session for the role), with the same reason.

### D3. Where the mirror goes

| Session | Place | Posted by |
| --- | --- | --- |
| has its own *[bot](../../../docs/glossary.md#bot)* | `ASK_MIRROR_ROLES` entry for the role, else `ASK_MIRROR`, else `auto` | the role's *bot* |
| no own *bot*, the connection named by `ASK_MIRROR_VIA` has a relay | the same rule; a channel thread only where the relay is a member of the channel, else the *[owner](../../../docs/glossary.md#owner)*'s direct message with a link to the thread | the relay *bot*, signed `from session <role> · via relay <bot>`, the role's name on the *card* |
| neither | none: `mirror: no-connection`, the registry only | — |

The role's chat thread is the thread of the role's latest inbox event that came from chat with a thread, when that event came through the posting connection and is younger than `AIMOST_MIRROR_THREAD_H` hours (24 by default).
A thread of another server, or an older one, is not the role's chat thread: the mirror goes to the direct message with a link to it.

The places:
- `auto` — the role's chat thread, else the direct message;
- `dm` — the direct message of the *owner* with the posting *bot*;
- `thread` — the role's chat thread only; without one, no mirror (`mirror: no-thread`, the registry only);
- `channel:<name>` — a new thread in that channel of the connection's team, addressed `--to <owner>`;
- `off` — no mirror, the registry record only.

`ASK_MIRROR` takes one place for all roles; `ASK_MIRROR_ROLES` is `<role pattern>=<place>,…` (`review-*=thread,ops=channel:ops-room`), and its first matching pattern wins; a bad value reads as `auto` and is logged.

`ASK_MIRROR_VIA` (default: the default connection) names the connection whose relay posts mirrors for sessions without a *bot*.
A relay mirror does not need the role admitted to that connection: it goes only where the table above says, signed, and only as a mirror the hook itself asks for.
That is the *owner*'s decision to mirror every agent without a *bot* through one shared relay; the relay's connection admits nothing else for such a role.
The relay's rule "only into the *owner*'s direct message" gets one exception: a *[mirror card](../../../docs/glossary.md#mirror-card)* into the role's chat thread in a channel where the relay is already a member; the relay never joins a channel for it.
The `delivery` requirement on the relay says so; every other relay post keeps the old rule.
A relay mirror's press reaches the role because the registry of that role holds the ask id with `asked: terminal`; the *bridge* delivers an answer of a *card* it did not admit the asker for only on that proof.

### D4. One answer, first one wins

`answer(role, q, parts, where)` under the registry lock:

1. A record with `where` already — `already`, with that `where`, `by` and `answer`.
2. The question has a *card*: the *bridge* reads the post and counts the answers the *edge* attests (`attest`), not the post's own claim.
   An attested answer of any part — chat came first and owns the whole question: the record becomes `where: chat` with the pressed parts, the result is `already`, and the parts not pressed yet wait on the *card*.
3. `where: panel` on a question with a *card* — `refused`, with the *card*'s link: a *card* is answered only on the *card* (authority).
4. The *card* is closed through the *edge*'s existing cancel request with the reason `answered in the <where>: <answer>`; the *edge* refuses a fully answered *card* — that is step 2 a moment late, and the result is `already`.
5. The record is written: `state: answered`, `where`, `answer`, `by`, `answered_at`; the result is `accepted`.
   For `where: panel` the role gets an `answer` event in its inbox with the *owner*'s weight; for `where: terminal` the session already holds the answer, and no event is put.

`where: terminal` is given only by the PostToolUse hook, through the module, never through the command: the command takes `--where panel` only.
`by` is the *owner* of the role's connection, or the user of the operating system without one; the command takes no login from its caller.

### D5. A press in chat while the dialog is open

A press on a mirror *card* is recorded as today, and the role gets an `answer` event that names the dialog (`mirror: <tool-use id>`).
The session is blocked in the dialog, so the event waits: the dispatcher does not type a wake into a session that has an open terminal question, and no *[nudge](../../../docs/glossary.md#nudge)* goes into its pane, because typed text would land in the dialog's "Other".
A local panel may type the answer into the dialog (its own project); without one the dialog stays open until the *owner* answers it in the terminal, as the *card*'s context line says.

When the dialog then returns, its PostToolUse gets `already` and tells the session the chat answer (D2).
The inbox hook drops an `answer` event whose `mirror` names a dialog that has already returned, and only for the parts that dialog's PostToolUse context already gave: the session must not act twice.
That context also names the parts still waiting on the *card*; a later press on one of them comes as a usual `answer` event.
The inbox hook knows the dialog returned from its own PostToolUse input (`tool_use_id`), not from the registry, because the two PostToolUse hooks run in parallel.

### D6. The command

`aimost ask` is one command with subcommands; all print a JSON object with `--json`, and a line of text without it.

- `aimost ask new --role <role> (--spec <file.json> | --dialog <file.json> | "<question>" "<option>"…) [--local] [--session <id> --tool <id>]` — writes the record and posts the *card* as D3 decides; `--local` posts nothing.
  Prints `{q, post, link, mirror, state}`.
- `aimost ask ls [--open] [--role <role>]` — every role's questions, newest last: `q, role, asked, title, spec, to, at, ttl, blocking, state, post, link, mirror, session, tool, where, answer, by`.
  A question with a *card* takes its state from the server, as the waiting list does, so a question closed in chat shows closed at once.
- `aimost ask show <q>` — one question, the same fields.
- `aimost ask answer <q> (--option <n> | --text "<text>") [--part <n>] --where panel` — D4; prints `{result: accepted|already|refused, where, by, answer, link?, why?}`; exit 0, 1 for `already`, 2 for `refused`.
- `aimost ask cancel <q> "<why>"` — as `aimost post --cancel`, and for a question without a *card* it only writes the record.

`aimost post --ask` stays as it is and now also writes `asked: chat` and `spec`.

### D7. What the authority rules become

- The rule "the *owner*'s word comes only from what the chat server attests" gains its two local exceptions in the canon: the *owner*'s answer in the terminal dialog, and a panel's answer to a question without a *card*.
  Both weigh as the *owner* typing in the terminal already does; `SECURITY.md` names them.
- The ask guard's refusal of the session's own `aimost post --ask` to the *owner* where the terminal is the place stays, with a new reason: the *bridge* posts the question's mirror itself, and a second *card* would split the answers.
- `aimost ask new` and `aimost ask answer` in a role session's shell tool are refused by the same guard, with the reason that hooks and the panel call them; `ls`, `show` and `cancel` pass.
  A subagent's call is refused too, unlike the question dialog, which a subagent may open: a subagent runs on the same steerable text as its session.
  This guards against a session steered by injected text into answering its own question; it does not stop a hostile process of the same user, which the threat model leaves out.
- A panel answer is the *owner*'s word only for a question without a *card*; with a *card* it is refused.
- `aimost confirm` has no mirror and no answer outside its *card*.

### D8. The edge

The mirror is closed with the *edge*'s existing `close`/`cancelled` request, so the *card* reads `⏹ Question cancelled: answered in the terminal: <answer>`.
No *edge* release is needed; an outcome of its own (`✅ answered in the terminal`) is a line in `docs/backlog.md`.

## Risks

- A hook that posts a *card* adds a network round trip before the dialog opens; the timeout bounds it, and a failure only leaves the mirror out.
- Two windows remain between a press and the record: the press is attested on the server, and the terminal answer reads the server in step 2 and is refused by the *edge* in step 4 — the registry ends with the press either way.
- Without a panel a chat press does not end the dialog; the *card* says so, and the *owner* still answers in the terminal.
