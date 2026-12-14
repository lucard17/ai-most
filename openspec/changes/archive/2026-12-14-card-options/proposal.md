# An option carries its meaning on the card: `card-options`

## Why

A button carries a short label, and its meaning stood somewhere else: in the question's context, as a numbered list the *[owner](../../../../docs/glossary.md#owner)* had to match to the buttons by eye.
On a *[card](../../../../docs/glossary.md#card)* with "1", "2", "3" and a day summary above it ("1. #232 merged"), the list the buttons point to and an unrelated numbered line read the same.
A question of several parts was numbered "1. …", "2. …" too, so the number of a question read as an option number.
And a *card* of several questions sent each press to the session at once: a slip on the first question could not be taken back, and the session got one event per part, acting before the rest was answered.
A prototype of these *cards* was tried on a live server and approved on 11.12.

## What changes

- **An option is a label with its meaning.** In a `.json` spec an option may be `{"label": "✅ Merge", "text": "merge the spec, code starts"}`, on the command line `"✅ Merge :: merge the spec"`; a plain string still works.
  The label is the button (at most 40 characters, as now); the meaning has no limit and may hold markdown.
- **The *card* shows one line per button, right above the buttons, in their order:** the label in bold, then the meaning, ⭐ on the recommended one.
- **No bare number before a question.** One part shows the question alone; several show "Question 2 of 3: …"; the post body lists several questions with bullets.
- **An answered part** shows the chosen label with its meaning and who pressed.
- **The classic shape** — bare buttons "1", "2", "3" and a numbered list in the text — has its list lines moved next to their buttons, but only when the list is exactly one line per button, consecutive and in order, with nothing else numbered beside it.
  Otherwise the question is refused (exit code 4, nothing posted), with a hint to give each button its meaning.
- **Several questions are answered together.** A press is a choice, not an answer: the chosen button shows ✅, the others stay, and the choice can change, a typed answer included.
  "📨 Send answers" appears once every part has a choice, and nothing reaches the session before it is pressed; then all answers arrive as one `answer` event.
  A single question stays as it is: a press is the answer.
- **The agent sees what it sent:** `aimost post --ask` prints, after the link, the *card* as the person will see it.
- **An *[edge](../../../../docs/glossary.md#edge)* older than the meanings still shows them:** the *[bridge](../../../../docs/glossary.md#bridge)* folds the meaning lines into each part's text, and a current *edge* takes them out again.

## Impact

- Affected specs: `questions` (the requirements "A button is a short label, the meaning stands in the post text" and "A question *card* is published by the *edge*" are modified; three requirements are added), `edge` ("The *edge* records presses next to the server" is modified).
- Affected code: `src/aimost/questions.py` (options with meanings, the strict list, the *card*'s layout, choices, the preview, the fold), `src/aimost/edgecards.py` (a choice, "📨 Send answers"), `src/aimost/waiting.py` (one event per send), `src/aimost/post.py` (the fold, the preview), `src/aimost/textcheck.py`, `src/aimost/hooks.py` and `src/aimost/cli_post.py` (hints and help).
- Affected tests: `tests/test_questions.py`, `tests/test_edge.py`, `tests/test_waiting.py`, `tests/test_post.py`, `tests/test_hooks.py`.
- Callers: a question with bare numbered buttons whose list is not exactly theirs, accepted before, is now refused by the asking *bridge* with the hint; a question of several parts with bare buttons takes no list from the shared context.
  The *edge* does not refuse it: a question of an older *bridge* is drawn as it came.
- Deployment: a release of the plugin, a restart of the *bridge* and of the *edge*.
  Either may run first: an old *edge* shows the folded meanings in the text and keeps press = answer; a new *edge* behind an old *bridge* draws its numbered lists as before, without the strict refusal, records a send as one record per part, and the old *bridge* tells each part as before.
