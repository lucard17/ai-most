## MODIFIED Requirements

### Requirement: A question asked in the terminal gets a mirror card
Where the ask guard lets the terminal question dialog through for a role session, the *[bridge](../../../../../docs/glossary.md#bridge)*'s hook SHALL write the question into the registry and post its *[mirror card](../../../../../docs/glossary.md#mirror-card)* before the dialog opens.

**Content.** The mirror SHALL carry the dialog's questions as parts: the header as the title, the question as the text, each option's label and description as the option and its meaning.
Every part SHALL take a free-text answer, as the dialog's "Other" does; a multiple-choice question SHALL take its answer as option numbers (`1,3`), mapped back to the labels, with its options listed in the text.
The *[card](../../../../../docs/glossary.md#card)*'s context line SHALL say `asked in the terminal of session <role> — a press here reaches the session when its dialog closes`.

**Scope.** A subagent's dialog SHALL NOT be mirrored.
This change mirrors the Claude Code dialog; a harness whose *[adapter](../../../../../docs/glossary.md#adapter)* names no question dialog has nothing to mirror.

**Place.** The role's chat thread is the thread of the role's latest inbox event that came from chat with a thread, through the posting connection, younger than `AIMOST_MIRROR_THREAD_H` hours (24).
With no setting (`auto`), the mirror SHALL go into the role's chat thread, and without one into the *[owner](../../../../../docs/glossary.md#owner)*'s direct message, with a link to an older or other-server thread when there is one.
The connection keys `ASK_MIRROR` (all roles) and `ASK_MIRROR_ROLES` (`<role pattern>=<place>,…`, the first match wins) SHALL override it:
- `dm` — the direct message;
- `thread` — the role's chat thread only, else no mirror (`mirror: no-thread`);
- `channel:<name>` — a new thread in that channel, addressed to the *owner*;
- `off` — no mirror.

A bad value reads as `auto` and is logged.

**Poster.** A role with its own *[bot](../../../../../docs/glossary.md#bot)* SHALL post the mirror with it.
A role without one SHALL post it through the relay *bot* of the connection named by `ASK_MIRROR_VIA` (default: the default connection), signed with the role's name, by the same rule of place, as the `delivery` relay requirement allows.
A role that no connection can reach SHALL get the registry record only (`mirror: no-connection`).

**Failure.** A mirror that cannot be posted within `AIMOST_MIRROR_TIMEOUT_S` (5 s) or is refused SHALL NOT stop the dialog: the record keeps the reason in `mirror`.
A *card* drawn after the timeout SHALL be found by its ask id on the next *bridge* pass: an open record adopts it, an answered one has it closed as answered, a cancelled one as cancelled.

#### Scenario: a session in cli asks in the terminal
- **WHEN** the *owner* typed into session `ops` a minute ago, and `ops`, with a *bot*, label `cli` and no chat thread, calls the terminal dialog "Restart the worker?"
  with options "now" and "tonight"
- **THEN** the dialog opens, and the *owner*'s direct message with the `ops` *bot* holds a *card* "Restart the worker?"
  with buttons "now" and "tonight" and the line `asked in the terminal of session ops`
Test: `tests/test_mirror.py` (Post) — NEW

#### Scenario: the role works in a thread
- **WHEN** the latest chat event in `ops`'s inbox came from thread `t1` in a channel, and `ops` asks in the terminal
- **THEN** the mirror is posted into `t1`, addressed to the *owner*
Test: `tests/test_mirror.py` (Place) — NEW

#### Scenario: the thread is on another server
- **WHEN** `ops`'s latest chat event came from thread `t3` on connection `b`, and its *bot* posts through connection `a`
- **THEN** the mirror goes to the *owner*'s direct message on `a` with a link to `t3`
Test: `tests/test_mirror.py` (Place) — NEW

#### Scenario: a role without a bot, the relay outside the channel
- **WHEN** role `probe` without a *bot* works in thread `t2` of a channel the relay is not a member of, and asks in the terminal
- **THEN** the relay posts the mirror into the *owner*'s direct message, signed `from session probe`, with a link to `t2`; the relay does not join the channel
Test: `tests/test_mirror.py` (Place) — NEW

#### Scenario: the edge is down
- **WHEN** the *card* request is not answered within the timeout
- **THEN** the dialog opens, and the record has `post: null` and `mirror: edge-down`; a *card* the *[edge](../../../../../docs/glossary.md#edge)* draws a minute later is adopted by the record on the next pass
Test: `tests/test_mirror.py` (Post) — NEW

### Requirement: One answer closes the question everywhere
An answer SHALL be accepted under a lock on the role's registry, and the first recorded answer SHALL win; a later answer SHALL get `already` with the first one's `where`, `by` and `answer`.
For a question with a *card*, an answer outside chat SHALL first read the *card* and count the answers the *[edge](../../../../../docs/glossary.md#edge)* attests: an attested answer was first, and the record takes it as `where: chat`.

An attested answer of any part SHALL make chat the *owner* of the whole question; its parts not pressed yet wait on the *card*.

**Terminal.** Only the hook after the dialog SHALL record an answer as `where: terminal`, never the command; it closes the *card* with the *edge*'s answered request, the answer as its reason, and puts no `answer` event, as the session already holds it.
The *edge* SHALL draw the closed *card* with its buttons gone and the line `✅ Ответ дан в терминале: <answer>` (a panel's answer: `✅ Ответ дан в панели: <answer>`); a later press on it or a dialog submission SHALL be refused as on a closed *card*.
When the hook gets `already`, it SHALL tell the session the first answer: `answered first in <where>: <answer> — act on that answer, not on the dialog's`.

**Orphans.** A mirror whose dialog ended without an answer — interrupted, denied by another hook, or its session gone — SHALL be cancelled with "the terminal question was closed without an answer": by the session's next own hook (a hook with `agent_id` never cancels), and by the *[dispatcher pass](../../../../../docs/glossary.md#dispatcher-pass)* for a session that no longer lives.

**Chat.** A press on a *mirror card* SHALL be recorded as any *card*'s answer and reach the role as an `answer` event that names the dialog (`mirror: <tool-use id>`).
While the dialog is open, the dispatcher SHALL NOT type a wake or a *[nudge](../../../../../docs/glossary.md#nudge)* into that session's pane; the dialog stays open until it is answered in the terminal or a panel types the answer into it.
Once its dialog has returned, the inbox hook SHALL drop such an event only for the parts that dialog's hook already told the session; that hook SHALL also name the parts still waiting on the *card*, and a later press on one of them comes as a usual `answer` event.
A relay mirror's answer SHALL reach the role whose registry holds that ask id as a terminal question, whether or not the relay's connection admits the role.

**Panel.** An answer with `where: panel` SHALL be accepted only for a question without a *card*, and put an `answer` event with the *owner*'s weight into the role's inbox.

#### Scenario: the terminal answers first
- **WHEN** the *owner* picks "tonight" in the terminal dialog of a question with a *mirror card*
- **THEN** the record is `answered`, `where: terminal`, the *card* reads `✅ Ответ дан в терминале: tonight` with no buttons and the mark `aimost_answered`, and a later press on it is refused by the *edge*
Test: `tests/test_mirror.py` (Answer) — NEW

#### Scenario: chat answers first
- **WHEN** the *owner* presses "now" on the *mirror card*, and then the dialog is answered in the terminal
- **THEN** nothing is typed into the session's pane while the dialog is open; the terminal answer gets `already` with `where: chat`, `answer: now`, the session is told to act on "now", and the `answer` event is dropped unread
Test: `tests/test_mirror.py` (Answer) — NEW

#### Scenario: a press reaches the edge before the bridge records it
- **WHEN** the *edge* attests a press, the *bridge* has not run its pass yet, and the terminal answer comes
- **THEN** the terminal answer reads the *card*, records `where: chat` with the press, and returns `already`
Test: `tests/test_mirror.py` (Answer) — NEW

#### Scenario: a subagent works while the dialog is open
- **WHEN** a background subagent of the session runs a tool while the main dialog is open
- **THEN** its hooks leave the *mirror card* open
Test: `tests/test_mirror.py` (Dismissed) — NEW

#### Scenario: one part pressed on a two-part card
- **WHEN** the *owner* presses part 1 of a two-part *mirror card*, and then answers both parts in the terminal
- **THEN** the terminal answer gets `already` with `where: chat` and part 1's answer, and the session is told part 2 still waits on the *card*; a later press on part 2 reaches the session as a usual `answer` event
Test: `tests/test_mirror.py` (Answer) — NEW

#### Scenario: the dialog is dismissed
- **WHEN** the *owner* interrupts the dialog, and later types a new prompt into the session
- **THEN** the *mirror card* is cancelled with "the terminal question was closed without an answer"; had the session died instead, the next *dispatcher pass* would cancel it
Test: `tests/test_mirror.py` (Dismissed) — NEW
