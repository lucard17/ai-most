# A question answered outside chat closes its card as answered: mirror-answered-card

## Why

When the *[owner](../../../docs/glossary.md#owner)* answers a question in the terminal dialog or from a panel, the *[bridge](../../../docs/glossary.md#bridge)* closes the question's *[mirror card](../../../docs/glossary.md#mirror-card)* with the *[edge](../../../docs/glossary.md#edge)*'s cancel request.
The *[card](../../../docs/glossary.md#card)* then reads `⏹ Question cancelled: answered in the terminal: <answer>` — the mark of a question withdrawn without an answer — and the *owner* sees a question they did answer as cancelled.
A *card* answered elsewhere is closed, not cancelled: it should show the answer.

## What changes

- The *[edge](../../../docs/glossary.md#edge)*'s `close` request takes a third outcome, `answered`, with `where` (`terminal` or `panel`) and the answer as `why`.
  A question *card* closed this way starts with `✅ Ответ дан в терминале: <answer>` (a panel's answer: `✅ Ответ дан в панели: <answer>`), loses its buttons and gets `aimost_answered` = {`where`, `answer`, `by`, `at`}.
- `questions.answered_patch` builds that patch beside `cancelled_patch`; the *[edge](../../../docs/glossary.md#edge)* refuses `answered` on a confirmation *card* and without `where`, and a redraw or a second close of an answered *card* changes nothing.
- The *[bridge](../../../docs/glossary.md#bridge)* closes an answered *card* — the terminal answer, a panel's answer, a late *card* found after the timeout, a *card* whose close failed — with the `answered` outcome; `--cancel` and orphans stay `cancelled`.
- A press or dialog submission on an answered *card* is refused as on a closed *card*: `⏹ This question is closed: answered in the <where>: <answer> — the press is not taken`.
- `askstore.ask_state` reads an `aimost_answered` mark as `answered`.

## Out of scope

- A panel answer to a question that has a *[card](../../../docs/glossary.md#card)*: it is refused with the *[card](../../../docs/glossary.md#card)*'s link as before; the `panel` wording is in place for the day that rule changes.

## Impact

- Affected specs: `questions` (two requirements modified), `edge` (one requirement added).
- Affected code: `src/aimost/questions.py` (`answered_patch`), `src/aimost/edge.py` (`answered_text`), `src/aimost/edgecards.py` (`_change`, `press`, `dialog`), `src/aimost/mirror.py` (`_close`, `answer`, `_adopt`, `_reclose`), `src/aimost/askstore.py` (`ask_state`).
- Affected tests: `tests/test_mirror.py`, `tests/test_edge.py`, `tests/test_questions.py`, `tests/test_askstore.py`.
- Documents: `docs/asks.md`.
- Deployment: a new *[bridge](../../../docs/glossary.md#bridge)* release and the *[edge](../../../docs/glossary.md#edge)* of that release together; an older *[edge](../../../docs/glossary.md#edge)* refuses the `answered` outcome and the *[bridge](../../../docs/glossary.md#bridge)* asks again on its next pass.
