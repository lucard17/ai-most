# Design: mirror cards of terminal questions and one registry for every question

## Decisions

### D1. The registry holds every question, with or without a card

The question registry `<state>/asks/<role>.jsonl` stays append-only, folded by ask id, and gains fields:

| Field | Meaning |
| --- | --- |
| `asked` | `chat` (a session's `aimost post --ask`), `terminal` (the terminal dialog, mirrored), `local` (`aimost ask new --local`) |
| `spec` | the question as asked: `parts` with `title`, `text`, `options`, `rec`; a panel draws it without the *[card](../../../docs/glossary.md#card)* |
| `session`, `tool` | the session id and the dialog's tool-use id of a terminal question; a panel checks that the open dialog is this one |
| `where`, `answer`, `by`, `answered_at` | the accepted answer: `chat`, `terminal` or `panel`; per part `{"<n>": "<text>"}`; who; when |
| `mirror` | the mirror's place as resolved (`dm`, `thread`, `channel:<name>`) or why there is none (`off`, `no-connection`, `edge-down`) |

`post` is null for a question without a *card*.
Answering and closing take a file lock on the role's registry (`oslock`), so two places that answer at once are ordered.
Reconciliation with the server (`post.open_asks` and the *[bridge](../../../docs/glossary.md#bridge)*) never turns a record that has `where` into another state: an answered question stays answered, whatever its *card* shows.

### D2. The hooks post the mirror and close it

The *bridge*'s PreToolUse hook on the question dialog (`ask-guard`) already decides whether the dialog may open.
Where it lets the dialog through for a session that has a role name, it now also writes the question into the registry (`asked: terminal`) and posts its mirror, then lets the dialog open.
A subagent's dialog (`agent_id` in the input) is neither guarded nor mirrored, as now.

The dialog's questions become the *card*'s parts: `header` → the part's title, `question` → its text, each option's `label` and `description` → the option and its meaning.
A `multiSelect` question becomes a part whose *card* takes a free-text answer, with the options listed in its text; the *edge* has no multi-choice button.
The *card*'s context line says `asked in the terminal of session <role>`.

A failure to post the mirror never stops the dialog: the record keeps `mirror: edge-down` (or the error), and the question is still in the registry for a panel.
The hook gives the *card* request at most `AIMOST_MIRROR_TIMEOUT_S` seconds (5 by default).

A new PostToolUse hook on the question dialog reads the dialog's answers from the tool response and calls the answer path with `where: terminal` (D4).
A dialog that ends without a PostToolUse (the *owner* interrupted it) leaves its mirror open until the Stop hook of that turn: Stop closes the session's open terminal questions whose dialog did not answer, as `cancelled` with "the terminal question was closed without an answer".

### D3. Where the mirror goes

| Session | Place | Posted by |
| --- | --- | --- |
| has its own *[bot](../../../docs/glossary.md#bot)* | `ASK_MIRROR_ROLES` entry for the role, else `ASK_MIRROR`, else `auto` | the role's *bot* |
| no own *bot*, the connection named by `ASK_MIRROR_VIA` has a relay | the same table; a channel thread only where the relay is a member of the channel, else the *[owner](../../../docs/glossary.md#owner)*'s direct message with a link to the thread | the relay *bot*, signed `from session <role> · via relay <bot>`, the role's name on the *card* |
| neither | none: `mirror: no-connection`, the registry only | — |

`auto` is the role's chat thread when it has one, else `dm`: the role's chat thread is the thread of the latest inbox event of the role that came from chat with a thread (the session works on a matter there).
`dm` is the direct message of the *owner* with the posting *bot*.
`thread` is the role's chat thread, else the direct message; unlike `auto` it is meant for a role whose every question belongs to its thread.
`channel:<name>` is a new thread in that channel of the connection's team, addressed `--to <owner>`.
`off` posts nothing and keeps the registry record.
`ASK_MIRROR` takes `auto`, `dm`, `thread`, `channel:<name>` or `off`; `ASK_MIRROR_ROLES` is `<role pattern>=<place>,…` (`review-*=thread,ops=channel:ops-room`); the first matching pattern wins; a bad value reads as `auto` and is logged.

`ASK_MIRROR_VIA` (default: the default connection) names the connection whose relay posts mirrors for sessions without a *bot*.
A relay mirror does not need the role admitted to that connection: it goes only where the table above says, signed, and only as a mirror the hook itself asks for.
The relay's rule "only into the *owner*'s direct message" gets one exception: a *[mirror card](../../../docs/glossary.md#mirror-card)* into the role's chat thread in a channel where the relay is already a member; the relay never joins a channel for it.
The `delivery` requirement on the relay says so; every other relay post keeps the old rule.
A relay mirror's press reaches the role because the registry of that role holds the ask id with `asked: terminal`; the *bridge* delivers an answer of a *card* it did not admit the asker for only on that proof.

### D4. One answer, first one wins

`answer(role, q, parts, where)` under the registry lock:

1. A record with `where` already — `already`, with that `where`, `by` and `answer`.
2. The question has a *card*: the *bridge* reads the post and counts the answers the *[edge](../../../docs/glossary.md#edge)* attests (`attest`), not the post's own claim.
   An attested answer of any part — the press came first: the record becomes `where: chat` with that answer, the result is `already`.
3. `where: panel` on a question with a *card* — `refused`, with the *card*'s link: a *card* is answered only on the *card* (authority).
4. The *card* is closed through the *edge*'s existing cancel request with the reason `answered in the <where>: <answer>`; the *edge* refuses a fully answered *card* — that is step 2 a moment late, and the result is `already`.
5. The record is written: `state: answered`, `where`, `answer`, `by`, `answered_at`; the result is `accepted`.
   For `where: panel` the role gets an `answer` event in its inbox with the *owner*'s weight; for `where: terminal` the session already holds the answer, and no event is put.

`by` for `terminal` is the *owner* of the role's connection (or the user of the operating system without one): the dialog is the terminal's.
`by` for `panel` is the same; the command takes no login from its caller.

The answer of a *mirror card* pressed in chat goes as today: the *bridge* records it, the role gets the `answer` event, and the event names the dialog (`mirror: <tool>`), so that a panel types it into the dialog still open and the session does not act on it twice.
The PostToolUse of that dialog then gets `already` and changes nothing.

### D5. The command

`aimost ask` is one command with subcommands; all print a JSON object with `--json`, and a line of text without it.

- `aimost ask new --role <role> (--spec <file.json> | --dialog <file.json> | "<question>" "<option>"…) [--local] [--session <id> --tool <id>]` — writes the record and posts the *card* as D3 decides; `--local` posts nothing.
  Prints `{q, post, link, mirror, state}`.
- `aimost ask ls [--open] [--role <role>]` — every role's questions, newest last: `q, role, asked, title, spec, to, at, ttl, blocking, state, post, link, mirror, session, tool, where, answer, by`.
  A question with a *card* takes its state from the server, as the waiting list does, so a question closed in chat shows closed at once.
- `aimost ask show <q>` — one question, the same fields.
- `aimost ask answer <q> (--option <n> | --text "<text>") [--part <n>] --where terminal|panel` — D4; prints `{result: accepted|already|refused, where, by, answer, link?, why?}`; exit 0, 1 for `already`, 2 for `refused`.
- `aimost ask cancel <q> "<why>"` — as `aimost post --cancel`, and for a question without a *card* it only writes the record.

`aimost post --ask` stays as it is and now also writes `asked: chat` and `spec`.

### D6. What the authority rules become

- The ask guard's refusal of the session's own `aimost post --ask` to the *owner* where the terminal is the place stays, with a new reason: the *bridge* posts the question's mirror itself, and a second *card* would split the answers.
- `aimost ask new` and `aimost ask answer` in a role session's shell tool are refused by the same guard, with the reason that hooks and the panel call them; `ls`, `show` and `cancel` pass.
  This guards against a session steered by injected text into answering its own question; it does not stop a hostile process of the same user, which the threat model leaves out.
- A panel answer is the *owner*'s word only for a question without a *card*; with a *card* it is refused.
  A later change may lift that once sessions run as another operating-system user than the panel.
- `aimost confirm` has no mirror and no answer outside its *card*.

### D7. The edge

The mirror is closed with the *edge*'s existing `close`/`cancelled` request, so the *card* reads `⏹ Question cancelled: answered in the terminal: <answer>`.
No *edge* release is needed; an outcome of its own (`✅ answered in the terminal`) is a line in `docs/backlog.md`.

## Risks

- A hook that posts a *card* adds a network round trip before the dialog opens; the timeout bounds it, and a failure only leaves the mirror out.
- Two windows remain between a press and the record: the press is attested on the server, and the terminal answer reads the server in step 2 and is refused by the *edge* in step 4 — the registry ends with the press either way.
- A free-text answer typed on a *card* of a `multiSelect` question reaches the session as text; the panel types the text into the dialog's "Other".
