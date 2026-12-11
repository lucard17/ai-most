# Numbered buttons: one line per button, shown next to the buttons: `ask-options-on-card`

## Why

On 11.12 the *[owner](../../../docs/glossary.md#owner)* could not tell what the buttons "1" and "2" of two *[cards](../../../docs/glossary.md#card)* meant, though both passed the check that a numbered button has its meaning on the *card*.
On one, the `context` numbered five points — a summary first — and the buttons "1" and "2" meant points 3 and 4. On the other, the three explaining lines stood at the end of a long `context`, far from the buttons, after a list of facts.
The check asks only that a line starting with the label exists somewhere; it does not ask that the list and the buttons match, nor does the *card* put the meaning where the buttons are.

## What changes

- For a part with bare-label buttons, the explaining lines are one per button, labelled as the buttons and in their order: in the part's `text`, or in the `context` when the question has one part.
  More or fewer labelled lines, or a label out of order, is refused (exit code 4, nothing is posted), and the message says how many buttons and how many lines it found.
- The *card* shows a part's explaining lines in that part's block, right above its buttons, even when they were given in the `context`.

## Impact

- Affected specs: `questions` (the requirement "A button is a short label, the meaning stands in the post text" modified).
- Affected code: `src/aimost/questions.py` (`_check_meaning`, `render`).
- Affected tests: `tests/test_questions.py` (OptionMeaning, Render), `tests/test_post.py`.
- Deployment: a release of the plugin; the *[edge](../../../docs/glossary.md#edge)* draws the *cards* from the same code, so it is updated with the release.
