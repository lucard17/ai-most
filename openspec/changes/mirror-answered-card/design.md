# Design — mirror-answered-card

## Context

A question answered in the terminal closes its *[mirror card](../../../docs/glossary.md#mirror-card)* through the *[edge](../../../docs/glossary.md#edge)*'s `close` request (`mirror.py`: `answer`, `_reclose`, `_adopt`).
Until now the *[bridge](../../../docs/glossary.md#bridge)* sent `outcome: cancelled` with the reason `answered in the terminal: <answer>`, so the *card* was drawn as `⏹ Question cancelled: answered in the terminal: <answer>`.
The *[edge](../../../docs/glossary.md#edge)* already owns the *[card](../../../docs/glossary.md#card)*'s text and marks (`questions.cancelled_patch`), and the *[bridge](../../../docs/glossary.md#bridge)* only asks.

## Decisions

### D1. A third outcome: `answered`
`close` takes `outcome: answered` beside `expired` and `cancelled`, with `where` (`terminal` or `panel`) and the answer in `why`.
It is valid only for a question *card*: a confirmation *card* is not answered in the terminal, and an `answered` close without `where` is refused.
The outcome names what happened: the question was answered, only elsewhere than by a press.

### D2. The card's text and mark
`questions.answered_patch(post, where, answer, by, at)` builds the patch beside `cancelled_patch`: buttons removed, items and given answers kept, the message starting `✅ Ответ дан в терминале: <answer>` (or `✅ Ответ дан в панели: <answer>`), the properties mark `aimost_answered` = {`where`, `answer`, `by`, `at`}.
The *[owner](../../../docs/glossary.md#owner)* asked for exactly this wording; the refusal text of a press stays English as the other ephemeral texts.
`askstore.ask_state` reads that mark as `answered`; a second close, a redraw and any press or dialog submission treat the *card* as closed.
A *card* that already shows a pressed answer (`aimost_answers`) is left as it is: chat answered a part first, and the *[bridge](../../../docs/glossary.md#bridge)*'s second read takes chat as the *owner* — the race noted in the backlog is closed for a press already on the *card*; the moment between the *[edge](../../../docs/glossary.md#edge)*'s press record and its `aimost_answers` write stays as narrow as before.
The "Waiting for you" panel plugin reads `aimost_answered` as closed too (`cardRules.open`), so the *card* leaves the panel wherever it was answered.

### D3. What the bridge does
`mirror._close` takes the outcome and `where`; `answer` closes the *card* with `answered`; a late *card* for an answered record, and a *card* whose earlier close failed, are closed the same way; `--cancel` and orphans stay `cancelled`.
The *[bridge](../../../docs/glossary.md#bridge)* sends the answer as `why` and does not compose the line itself; the wording stays with the *[edge](../../../docs/glossary.md#edge)*, as for every other *card* text.

### D4. An older edge
An *edge* older than this change refuses `outcome: answered`: the *[bridge](../../../docs/glossary.md#bridge)* then sends the old cancelled close with the reason `answered in the <where>: <answer>`, as before this change, so the *card* never stays open with its buttons where a press would count.
Any refused `answered` close takes that fallback — for a newer *edge* a refusal (an edited *card*, an empty answer) makes the cancelled close refused too and only logs it; a failure to reach the *edge* keeps `closed: false` and the next *[dispatcher pass](../../../docs/glossary.md#dispatcher-pass)* asks again.

### D5. A panel answers a carded question too
The *[owner](../../../docs/glossary.md#owner)* allowed a panel answer (`aimost ask answer --where panel`) to a question that has a *[card](../../../docs/glossary.md#card)* (30.12, *card* `ask-70d1e985`).
It closes the *card* as answered with `where: panel` (`✅ Ответ дан в панели: <answer>`) and puts the `answer` event with the *owner*'s weight, as it did for a question without a *card*; a press the *[edge](../../../docs/glossary.md#edge)* recorded before the close still makes chat the *owner*.

## Alternatives

- **Keep `cancelled` and rely on the reason text.** The *card* still shows the cancel mark; the *owner* cannot tell an answered question from a withdrawn one at a glance.
- **Edit the *card* from the *bridge*.** A *[bot](../../../docs/glossary.md#bot)*'s edit loses the *edge*'s own write guard (`edit_at`) and leaves a *card* the *edge* redraws on the next press; the *edge* owns its *cards*.
- **A separate redraw request.** No gain: `close` already carries an outcome and writes the closed text in the same write as the mark.

## Risks

- A reader of `aimost_cancelled` on question *cards* (a dashboard) now sees `aimost_answered` too: the pin and the panel plugin read the mark; a foreign reader should read both.
- The *card* grows a Russian line among English ones; it is the wording the *owner* asked for.
