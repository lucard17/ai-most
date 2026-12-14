# Design — card-options

## D1. The part keeps labels in `options` and the meanings beside them

An option given with its meaning is split when the spec is read: `options` keeps the labels, `explain` the meanings in the buttons' order ("" for a button without one).
The *[edge](../../../../docs/glossary.md#edge)*, the answers, the press records, the registry and the answer sinks go on seeing labels, so nothing that reads an answer changes.
The split is idempotent and runs in `norm_rec`, so `rec` may name the label of an option given as an object.
On the command line the separator is " :: " with its spaces, so that a label such as `std::move` stays one label.

## D2. The classic list is taken only when it is plainly the buttons'

Bare buttons — a number or a single letter, such as 1, 2) or A — without their own meaning take it from the part's text, or from the question's context when the question has one part.
The lines that count are those starting with a button's label, and every other numbered or lettered list line beside them ("3. Later" next to buttons 1 and 2).
They SHALL be exactly one per button, in one field, consecutive and in the buttons' order, each with text after the label; then they leave the text and become the meanings.
A line counts only as a list item — the label, case as on the button, then ".", ")" or a dash, then a space — so prose such as "A merge is pending" or "1:30 deploy" is not glued to a button.
Anything else is refused with exit code 4 and a hint to give each button its meaning.
The refusal is the asking *bridge*'s only: the *edge* runs the same check with `strict=False` and draws a list that is not plainly the buttons' as it came, because a *bridge* older than the rule accepted it and would show an outdated hint.

The prototype matched loosely and glued a day summary's "1. #232 merged" to button 1, so the strict rule is a decision the maintainer may overturn.
A question of several parts takes no list from the shared context, because one list cannot say which part's buttons it names.
A *card* that mixes bare buttons and words takes no list either.

## D3. A choice is display; the send is the press

On a question of several parts with no sink and no sink's buttons, a press on an option, or a typed answer, writes `aimost_choices` on the *[card](../../../../docs/glossary.md#card)* and redraws it: no record, nothing for the *[bridge](../../../../docs/glossary.md#bridge)*.
"📨 Send answers" is the press that counts: the *edge* records one `answer` record per part, as a single press is recorded today, each with `batch` (one id for the send) and `batch_parts` (the parts it sends).
The presser of 📨 is the one who answers every part; their user id comes from the server's callback, as for any press.
The *edge* serves one 📨 at a time and reads the *card* again before it records, so a second 📨 at the same moment, or a stale one, finds the answers sent and says so.
So each answer still has its own record, written by the *edge* account, and a reader that knows nothing of batches still reads each part as before.

A sink's question keeps press = answer: its plugin may take a press itself and mark a part done, which a pending choice cannot wait for.

## D4. One event for one send

The *bridge* groups the records of a send by `batch` and puts one `answer` event: "answers to ask-…, sent together:" and a line per part, with the demand to retell when a part was typed.
With record posts on, the *edge* posts the records one by one, so the *bridge* may read a send half-written; a record whose `batch_parts` are not all present counts for nothing yet — neither as an answer nor in the question's state — and the next read takes the whole send.
A send that failed half-way leaves records that never complete; the person is told to press again, and the next send has a new id.

## D5. The meanings survive an older edge

The session never talks to the *edge* directly (the *card* request goes through the chat server), so it cannot ask the *edge*'s version before it asks.
Instead the request always carries the meanings twice: in `explain`, and folded into the part's `text` as "<label> — <meaning>" lines, the folded block named in `fold`.
An *edge* older than this change draws `text` and shows the lines there, and its own check of bare labels finds them; a current *edge* removes the fold before it checks and draws the meanings next to the buttons.
The other skew needs nothing: an old *bridge* sends plain labels, and an old *bridge* reading a send tells each part as its own event.
