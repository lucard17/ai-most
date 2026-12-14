# Design: a confirmation never asks for the impossible and can be closed

## What the code does today

- The guard refuses a denied command in a chat-started turn: `src/aimost/hooks.py:601-604` matches the whole command against `confirm.patterns("deny")`.
- The deny file is read by `src/aimost/confirm.py:90-101`: every line that starts with `#` is dropped, so a comment carries nothing to the refusal.
- `aimost confirm` checks only the form of the description (`src/aimost/cli_confirm.py:64-66`, `src/aimost/confirm_spec.py`), and `confirm.request` (`src/aimost/confirm.py:591`) posts without looking at `confirm-deny`.
  So a *[card](../../../../docs/glossary.md#card)* can list a command no press will ever let through.
- The *[edge](../../../../docs/glossary.md#edge)* closes a confirmation *card* on a request of kind `close` (`src/aimost/edgecards.py:457-467`): it empties the buttons and adds "⌛ expired without an answer" or "⏹ cancelled: <why>", but leaves no mark in the properties.
- No client sends that request for a confirmation: the only sender of kind `close` is the cancel of a question (`src/aimost/post.py:444`), and `post.cancel` refuses any post that is not an `aimost post --ask` question (`src/aimost/post.py:428`).
- The end of the wait does not close the *card* (`src/aimost/confirm.py:674-697`), as the change `confirm-press-wakes` decided on 10.12, and nothing closes it later.
  The canon line "An expired confirmation SHALL be closed by a request of kind `close`" (`openspec/specs/authority/spec.md:325`) has no code and no test behind it.
- A press on a closed *card* is checked only for an earlier press (`src/aimost/edgecards.py:548`), so the *edge* would record it and append "✅ confirmed".
  It still does not count, by accident: the record's buttons and text differ from what was sent, so `judge` says "changed" (`src/aimost/confirm.py:699-712`) and the hook's check of the text fails (`src/aimost/confirm.py:328`).
- Where a confirmation id lives: it is eight hex digits (`src/aimost/confirm.py:54`).
  After ✅ the session's mark is `<marks>/<role>/<id>.json` (`src/aimost/confirm.py:116-128`).
  After a wait that ended without a press, what the *card* waits for is `<marks>/<role>/pending/<id>.json` (`src/aimost/confirm.py:724-740`), with the post id, the connection and the time of the post; it is kept up to seven days (`PENDING_KEEP_S`).
  While `aimost confirm` still waits, neither file exists; the post id is in its "waiting for ✅ (id …, post …)" line.
  Once a press is told, the pending file is removed (`src/aimost/confirm.py:682`, `:771`, `:783`), so after ❌ the session keeps nothing about the confirmation.

## Decisions

### D1. A hint is the comment line right above its pattern
A line `# hint: <text>` gives a hint to the first pattern line after it, when no blank line stands between them; other comment lines may stand between.
Every other comment line is free text, as now, so a file written before this change means what it meant.
The only file that changes its meaning is one with a comment that starts with exactly `# hint:`, which is unlikely and harmless: that text then shows in a refusal.
The hint is one line, at most 300 characters, and belongs to the *[owner](../../../../docs/glossary.md#owner)*'s file, which the guard already trusts.
A built-in pattern has no hint, and a user line equal to a built-in one gives it the user's hint.
Only `confirm-deny` takes hints (the *owner*'s word of 11.12): a pattern of `confirm-patterns` is met by a confirmation, and its refusal already says how to ask for one.

### D2. `commands` are checked, `steps` are not
`commands` are exactly what runs: the guard compares the command after the prefix with them as a whole, so a match in `commands` is a command the press cannot let through.
`steps` are words: `confirm_spec.check` already refuses a step that looks like a command (`src/aimost/confirm_spec.py:85-88`).
A deny pattern on prose would refuse an honest step such as "drop the old rows from the report table" while catching nothing that can run.
`merges` are not checked either: the merge commands are covered by `merges` and never matched against `confirm-deny`.

### D3. The deny check does not ask about the turn
The guard applies `confirm-deny` only in a chat-started turn, and `aimost confirm` cannot see the turn.
It refuses in any turn: a confirmation exists to let a command through that guard, and outside a chat-started turn no confirmation is needed, so a *card* for a denied command never helps.
The check is the *[bridge](../../../../docs/glossary.md#bridge)*'s, not the *edge*'s: the deny file is on the *owner*'s machine, and the check catches a session's mistake, as the threat model says.

### D4. The card closes at the end of its life, not at the end of the wait
On 10.12 the *owner* decided that a short wait must not close the *card*, so that a later press still reaches the session.
This change keeps that and closes the *card* when the confirmation's life, 15 minutes from its post, is over, since no press after that lets a command through.
`aimost confirm` closes it itself when its wait reaches that end; its default wait is the life, measured from the post.
For a shorter wait the *bridge* closes it on its pass, as it cancels a question at its deadline (`src/aimost/waiting.py:557-585`, run from `TICK_HOOKS`, `src/aimost/link.py:81`).
The *bridge* reads the presses on the *card* first: a pressed *card* is not closed, and its press is told as before.
When the *edge* does not answer a close, whoever sent it leaves the record with no outcome, and the *bridge*'s next pass tries again, within the record's seven days.
This covers `aimost confirm`'s own close at the end of the default wait: it says the *bridge* closes the *card* later, and nothing is lost.
A press after the end of the life can still reach a *card* that was not closed in time, because the *bridge* or the *edge* was down; it is told as too old, as today.
A press on a closed *card* gets no record (D6), so no event.

### D5. `--cancel` takes a confirmation id or the card's post id
An eight-hex-digit target is a confirmation id and is found through the session's record (D7).
A target of another shape is a post id, and the post decides: a confirmation *card* of the *[edge account](../../../../docs/glossary.md#edge-account)* whose `requester` is the role's *[bot](../../../../docs/glossary.md#bot)* is closed, a question goes the old way.
After ✅ the cancel withdraws the confirmation (the *owner*'s word of 11.12): a session that dropped its action must not keep a live "yes" for 15 minutes.
The local mark is withdrawn first, so the guard refuses at once, even with the *edge* down; then the *edge* closes the *card*, keeping "✅ confirmed" and adding "⏹ withdrawn: <why>".
The guard's server check (`confirm.verify`) also refuses a mark whose *card* carries `aimost_closed`, so a copy of the mark from before the withdrawal does not pass either.
A spent mark (every listed command or merge has run) cannot be withdrawn: the command says the action already ran and changes nothing.
For several `commands` of which some ran, the rest is withdrawn and the ran ones are named; withdrawing only what has not happened is the same rule as for a spent mark, applied per command.
A ❌ is refused with its presser named: there is nothing to withdraw.
The close is written into the record as its outcome, so the *bridge* does not try to close the *card* again, and a second `--cancel` names it.

### D6. The edge marks a closed confirmation and refuses a press on it
The close writes `aimost_closed` = {outcome, why, by, at} into the *card*'s properties, in the same write that empties the buttons.
A press on a *card* with that mark gets "⏹ This confirmation is closed: <why> — the press is not taken" and no record.
The *bridge*'s check of the text stays, so an older *edge* that records such a press still does not make it count.
A waiting `aimost confirm` reads the *card* with the thread it already reads for presses; on the mark it stops with exit code 2 naming the outcome and writes the close into the record.

### D7. The pending file becomes the session's record of a confirmation
Today the pending file is written only when the wait ends and is removed once a press is told, so `--cancel <id>` could not tell a declined confirmation from an unknown one, nor find one still waited for.
The same file, `<marks>/<role>/pending/<id>.json`, is now written when the *card* is posted, with the end of the wait, and settled instead of removed: it gets the answer and who pressed, or the close.
The *bridge*'s readers act only on a record with no outcome whose wait has ended, which keeps the rule "one press, one event" that the removal kept before.
The record is kept seven days (`PENDING_KEEP_S`), as the pending file is now.
A record of an older release has no end of the wait and no outcome; it reads as one whose wait has ended, which is what it was.

## Risks
- A hint is shown to a session as the *owner*'s words; the file is the *owner*'s, and the threat model already trusts files the session could edit.
- A *bridge* that is down for the end of a life leaves a *card* open until it comes back; a press meanwhile is recorded and told as too old, as today.
