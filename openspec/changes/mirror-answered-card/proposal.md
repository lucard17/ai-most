# A question answered outside chat closes its card as answered: mirror-answered-card

## Why

When the *[owner](../../../docs/glossary.md#owner)* answers a question in the terminal dialog or from a panel, the *[bridge](../../../docs/glossary.md#bridge)* closes the question's *[mirror card](../../../docs/glossary.md#mirror-card)* with the *[edge](../../../docs/glossary.md#edge)*'s cancel request.
The *[card](../../../docs/glossary.md#card)* then reads `⏹ Question cancelled: answered in the terminal: <answer>` — the mark of a question withdrawn without an answer — and the *owner* sees a question they did answer as cancelled.
A *card* answered elsewhere is closed, not cancelled: it should show the answer.

## What changes

- The *[edge](../../../docs/glossary.md#edge)*'s `close` request takes a third outcome, `answered`, with `where` (`terminal` or `panel`) and the answer as `why`.
  A question *card* closed this way starts with `✅ Ответ дан в терминале: <answer>` (a panel's answer: `✅ Ответ дан в панели: <answer>`), loses its buttons and gets `aimost_answered` = {`where`, `answer`, `by`, `at`}.
- `questions.answered_patch` builds that patch beside `cancelled_patch`; the *[edge](../../../docs/glossary.md#edge)* refuses `answered` on a confirmation *[card](../../../docs/glossary.md#card)*, without `where` or without an answer, leaves a *[card](../../../docs/glossary.md#card)* that already shows a pressed answer as it is, and a redraw or a second close of an answered *[card](../../../docs/glossary.md#card)* changes nothing.
- The *[bridge](../../../docs/glossary.md#bridge)* closes an answered *card* — the terminal answer, a panel's answer, a late *card* found after the timeout, a *card* whose close failed — with the `answered` outcome; `--cancel` and orphans stay `cancelled`.
  An *edge* older than this change refuses `answered`; the *bridge* then sends the cancelled close with the old reason, so the *card* closes as it did before.
- A press or dialog submission on an answered *card* is refused as on a closed *card*: `⏹ This question is closed: answered in the <where>: <answer> — the press is not taken`.
- `askstore.ask_state` reads an `aimost_answered` mark as `answered`; the "Waiting for you" panel plugin counts the mark as closed too.
- The *owner* allowed a panel answer (`aimost ask answer --where panel`) to a question that has a *card* (*card* ask-70d1e985): it is accepted, closes the *card* as answered in the panel (`✅ Ответ дан в панели: <answer>`) and puts the `answer` event with the *owner*'s weight; an attested press read first still makes chat the *owner*.

## Out of scope

- A panel answer to a confirmation: a confirmation has no mirror and is pressed only on its *card*, as before.

## Impact

- Affected specs: `questions` (three requirements modified), `edge` (one requirement added), `authority` (two ask-mirror requirements updated: the panel rule renamed to "A panel answer is the *owner*'s word", and "The *owner*'s word comes only from what the chat server attests").
- Affected code: `src/aimost/questions.py` (`answered_patch`), `src/aimost/edge.py` (`answered_text`), `src/aimost/edgecards.py` (`_change`, `press`, `dialog`), `src/aimost/mirror.py` (`_close`, `answer`, `_adopt`, `_reclose`), `src/aimost/askstore.py` (`ask_state`); `mattermost-plugin/server/cards.go` (`cardRules.open`).
- Affected tests: `tests/test_mirror.py`, `tests/test_edge.py`, `tests/test_questions.py`, `tests/test_askstore.py`, `tests/test_ask_cli.py`; `mattermost-plugin/server/waiting_test.go`.
- Documents: `docs/asks.md`, `docs/panel.md`, `docs/backlog.md`, `docs/glossary.md`, `SECURITY.md`.
- Deployment: a new *[bridge](../../../docs/glossary.md#bridge)* release, the *[edge](../../../docs/glossary.md#edge)* and the panel plugin of that release; an older *[edge](../../../docs/glossary.md#edge)* refuses the `answered` outcome and the *[bridge](../../../docs/glossary.md#bridge)* falls back to the cancelled close with the old reason.
