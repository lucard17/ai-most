## ADDED Requirements

### Requirement: Every question is in the registry
The question registry `<state>/asks/<role>.jsonl` SHALL hold every question a session asks the *[owner](../../../../../docs/glossary.md#owner)*: a *[card](../../../../../docs/glossary.md#card)* posted with `aimost post --ask` (`asked: chat`), a question of the terminal dialog (`asked: terminal`) and a question written with `aimost ask new --local` (`asked: local`).
A record SHALL keep the question as asked (`spec` with its parts, titles, texts, options and the recommended option), so that a reader draws it without the *card*; `post` SHALL be null for a question without a *card*.
A terminal question SHALL also keep the session id and the dialog's tool-use id.

**The accepted answer.** An answered question SHALL keep `where` (`chat`, `terminal` or `panel`), `answer` (text per part), `by` and `answered_at`.
Reconciliation with the server MUST NOT change a record that has `where`: the answer accepted first stays the answer.

#### Scenario: a question without a bot
- **WHEN** a session without any *[bot](../../../../../docs/glossary.md#bot)* asks "Deploy now?"
  with options "yes" and "later" in the terminal dialog
- **THEN** its registry gets an open record with `asked: terminal`, the session and tool ids, the spec with both options and `post: null`
Test: `tests/test_mirror.py` (Registry) — NEW

#### Scenario: an answered record is not reopened
- **WHEN** a question was answered in the terminal and its *card* in chat shows `⏹ Question cancelled`
- **THEN** the *bridge*'s reconciliation keeps `state: answered`, `where: terminal`
Test: `tests/test_mirror.py` (Registry) — NEW

### Requirement: A question asked in the terminal gets a mirror card
Where the ask guard lets the terminal question dialog through for a role session, the *[bridge](../../../../../docs/glossary.md#bridge)*'s hook SHALL write the question into the registry and post its *[mirror card](../../../../../docs/glossary.md#mirror-card)* before the dialog opens.
The mirror SHALL carry the dialog's questions as parts: the header as the title, the question as the text, each option's label and description as the option and its meaning; a multiple-choice question SHALL take a free-text answer with its options listed in the text.
The *card*'s context line SHALL say `asked in the terminal of session <role>`.
A subagent's dialog SHALL NOT be mirrored.

**Place.** With no setting, the mirror SHALL go into the role's chat thread — the thread of the role's latest inbox event that came from chat with a thread — and without one into the *owner*'s direct message.
The connection keys `ASK_MIRROR` (all roles) and `ASK_MIRROR_ROLES` (`<role pattern>=<place>,…`, the first match wins) SHALL override it with `auto`, `dm`, `thread`, `channel:<name>` or `off`; a bad value reads as `auto` and is logged.

**Poster.** A role with its own *bot* SHALL post the mirror with it.
A role without one SHALL post it through the relay *bot* of the connection named by `ASK_MIRROR_VIA` (default: the default connection), signed with the role's name, by the same rule of place, as the `delivery` relay requirement allows.
A role that no connection can reach SHALL get the registry record only (`mirror: no-connection`).

**Failure.** A mirror that cannot be posted within `AIMOST_MIRROR_TIMEOUT_S` (5 s) or is refused SHALL NOT stop the dialog: the record keeps the reason in `mirror`.

#### Scenario: a session in cli asks in the terminal
- **WHEN** session `ops` with a *bot*, label `cli`, no chat thread, calls the terminal dialog "Restart the worker?"
  with options "now" and "tonight"
- **THEN** the dialog opens, and the *owner*'s direct message with the `ops` *bot* holds a *card* "Restart the worker?"
  with buttons "now" and "tonight" and the line `asked in the terminal of session ops`
Test: `tests/test_mirror.py` (Post) — NEW

#### Scenario: the role works in a thread
- **WHEN** the latest chat event in `ops`'s inbox came from thread `t1` in a channel, and `ops` asks in the terminal
- **THEN** the mirror is posted into `t1`, addressed to the *owner*
Test: `tests/test_mirror.py` (Place) — NEW

#### Scenario: a role without a bot, the relay outside the channel
- **WHEN** role `probe` without a *bot* works in thread `t2` of a channel the relay is not a member of, and asks in the terminal
- **THEN** the relay posts the mirror into the *owner*'s direct message, signed `from session probe`, with a link to `t2`; the relay does not join the channel
Test: `tests/test_mirror.py` (Place) — NEW

#### Scenario: the edge is down
- **WHEN** the *card* request is not answered within the timeout
- **THEN** the dialog opens, and the record has `post: null` and `mirror: edge-down`
Test: `tests/test_mirror.py` (Post) — NEW

### Requirement: One answer closes the question everywhere
An answer SHALL be accepted under a lock on the role's registry, and the first recorded answer SHALL win; a later answer SHALL get `already` with the first one's `where`, `by` and `answer`.
For a question with a *card*, an answer outside chat SHALL first read the *card* and count the answers the *[edge](../../../../../docs/glossary.md#edge)* attests: an attested answer was first, and the record takes it as `where: chat`.

**Terminal.** The hook after the dialog SHALL record the dialog's answer as `where: terminal` and close the *card* with the *edge*'s cancel request, reason `answered in the terminal: <answer>`; no `answer` event SHALL be put, the session already holds it.
A dialog that ends without an answer SHALL have its mirror cancelled at the end of the turn: "the terminal question was closed without an answer".

**Chat.** A press on a *mirror card* SHALL be recorded as any *card*'s answer and reach the role as an `answer` event that names the dialog (`mirror: <tool-use id>`).
A relay mirror's answer SHALL reach the role whose registry holds that ask id as a terminal question, whether or not the relay's connection admits the role.

**Panel.** An answer with `where: panel` SHALL be accepted only for a question without a *card*, and put an `answer` event with the *owner*'s weight into the role's inbox.

#### Scenario: the terminal answers first
- **WHEN** the *owner* picks "tonight" in the terminal dialog of a question with a *mirror card*
- **THEN** the record is `answered`, `where: terminal`, the *card* reads `⏹ Question cancelled: answered in the terminal: tonight`, and a later press on it is refused by the *edge*
Test: `tests/test_mirror.py` (Answer) — NEW

#### Scenario: chat answers first
- **WHEN** the *owner* presses "now" on the *mirror card*, and then the dialog is answered in the terminal
- **THEN** the role gets one `answer` event naming the dialog; the terminal answer gets `already` with `where: chat`, `answer: now`, and nothing else changes
Test: `tests/test_mirror.py` (Answer) — NEW

#### Scenario: a press reaches the edge before the bridge records it
- **WHEN** the *edge* attests a press, the *bridge* has not run its pass yet, and the terminal answer comes
- **THEN** the terminal answer reads the *card*, records `where: chat` with the press, and returns `already`
Test: `tests/test_mirror.py` (Answer) — NEW

#### Scenario: the dialog is dismissed
- **WHEN** the *owner* interrupts the dialog and the turn ends
- **THEN** the *mirror card* is cancelled with "the terminal question was closed without an answer"
Test: `tests/test_mirror.py` (Dismissed) — NEW

### Requirement: The `aimost ask` command
`aimost ask` SHALL serve hooks and a local panel with five subcommands, each printing a JSON object under `--json` and a line of text without it:
- `new --role <role> (--spec <file> | --dialog <file> | "<question>" "<option>"…) [--local] [--session <id> --tool <id>]` writes the record and posts a *card* as the mirror rules decide (`--local`: none); prints `q`, `post`, `link`, `mirror`, `state`;
- `ls [--open] [--role <role>]` lists every role's questions with `q`, `role`, `asked`, `title`, `spec`, `to`, `at`, `ttl`, `blocking`, `state`, `post`, `link`, `mirror`, `session`, `tool`, `where`, `answer`, `by`; a question with a *card* takes its state from the server;
- `show <q>` gives one question with the same fields;
- `answer <q> (--option <n> | --text "<text>") [--part <n>] --where terminal|panel` answers by the one-answer rule; prints `result` (`accepted`, `already`, `refused`) with `where`, `by`, `answer` and, when refused, `why` and the *card*'s `link`; exits 0, 1 for `already`, 2 for `refused`;
- `cancel <q> "<why>"` cancels as `aimost post --cancel`, and for a question without a *card* writes the record only.

The command SHALL NOT take the answerer's login: `by` is the *owner* of the role's connection, or the operating-system user without one.

#### Scenario: a panel lists and answers
- **WHEN** a panel runs `aimost ask ls --open --json` and then `aimost ask answer ask-1 --option 2 --where panel --json` for a question without a *card*
- **THEN** the list holds `ask-1` with its options; the answer prints `{"result": "accepted", "where": "panel", …}` and the role's inbox gets the `answer` event
Test: `tests/test_ask_cli.py` — NEW

#### Scenario: a panel tries a carded question
- **WHEN** a panel answers a question that has a *card* in chat
- **THEN** exit 2, `result: refused`, with the *card*'s link; the *card* and the record do not change
Test: `tests/test_ask_cli.py` — NEW
