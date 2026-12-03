# Five delivery gaps other bridges close: approval by reaction, one block per turn, tracked waits, told failures, the resume line

## Why

Other public bridges between a coding agent and Mattermost solved five things the [bridge](../../../docs/glossary.md#bridge) still leaves to the [owner](../../../docs/glossary.md#owner)'s patience.
On a phone, a confirmation needs a button press, while a reaction is what the hand reaches first; `aimost confirm` already waits for the press while the turn goes on, so a reaction that counts as the same press costs little.
Posts that arrive while a session works reach it piecemeal: one after the next tool call, the next one later, and two contradicting requests are carried out one after the other.
A person who wrote during a turn sees 📬 and then 👀, and cannot tell "the agent took this into the work it is doing" from "this waits until the agent finishes".
A reply that ends with "waiting for @ann to confirm the schema" is a promise in prose: nothing reminds anyone, and the stale-question reminder knows only button questions, with no deadline.
A wake that fails, and a turn that dies on a usage limit, are visible only in the dispatcher's log: the person who wrote sees silence.
And the step from the chat back to the terminal — which session, in which directory — has to be looked up by hand.

## What changes

- **Approval by reaction.** ✅ on a confirmation post by someone allowed to press it counts as the ✅ Confirm press, ❌ as the ❌ Cancel press, while `aimost confirm` waits; the confirmation record, its 15 minutes and its single use are the press's own.
  Nothing else confirms: no 👍, no text, no reaction on another post, no reaction after the post expired.
  The reaction on a confirmation post is consumed as the press and does not also reach the inbox as a `reaction` event.
- **One block per turn, the newest governs.** A hand-over of two or more people's messages opens with one line naming their count and the rule "where they conflict, the newest governs"; a later hand-over in the same turn says which earlier hand-over it continues; a peer's or another person's message never governs over the owner's.
  Mid-turn, the hand-over waits a few seconds after the newest message, so a burst of posts arrives as one block.
- **Two new receipts.** ✍️ on a post handed into the running turn (after a tool call); ⏳ on a post that arrived during a turn and waits for its end; 👀 keeps meaning "read", and replaces ⏳ when the post is read.
- **Tracked waits.** `aimost post --awaiting <who> [--remind <duration>]` records a wait on a person or an agent in the reply's thread; a reply whose last line says it waits and mentions exactly one `@login` records the wait by itself.
  At the deadline the bridge reminds the awaited one in the thread and puts a `wait-due` event into the role's inbox; at twice the deadline it reminds once more, mentioning the owner; the awaited one's post in the thread closes the wait.
- **Told failures.** A failed wake and a chat turn that ends on an error post one line in the thread of the post that waits: which role, which class of failure out of a closed list, and whether and when a retry follows; later failures of the same episode edit that line, a success closes it.
  The stderr text stays in the log.
- **The resume line.** The header of the direct-message channel between the owner and the role's bot keeps one line with the command that continues the role's session in a terminal, as its harness adapter builds it; channels the role owns carry it only when the connection opts in.

## Impact

- Affected specs: `authority` (the press by reaction added; "Dangerous actions in a chat-started turn need a button" modified), `delivery` (the one block and the coalescing window, told failures and the resume line added; "The owner's reaction is an event" modified), `status` ("Receipts by reactions" modified), `questions` (tracked waits added).
- Affected code: `src/aimost/confirm.py` (the reaction read in the wait loop), `src/aimost/link.py` (the reaction on a confirmation post is not an event; the wait tick; the header line), `src/aimost/hooks.py` and `src/aimost/inbox.py` (the block header, the coalescing window, the turn's hand-over record, ⏳ and ✍️), `src/aimost/receipts.py` and `src/aimost/activity.py` (a receipt removed), `src/aimost/post.py` and `src/aimost/cli_post.py` (`--awaiting`, `--remind`, `--no-wait`, `--wait-done`, `--open-waits`), a new `src/aimost/waits.py`, `src/aimost/dispatch.py` (the failure class and the thread line), `tests/test_confirm.py`, `tests/test_link.py`, `tests/test_hooks.py`, `tests/test_inbox.py`, `tests/test_post.py`, a new `tests/test_waits.py`, `tests/test_dispatch.py`.
- Depends on the `wake-adapters` change for the last two items only: the failure line names the `adapter` kind and builds on its failure streak, and the resume line comes from the [adapter](../../../docs/glossary.md#adapter); the first three items ship without it (`design.md`, "Order and independence").
- Out of scope: permissions bypassed for good, an HTTP API without authentication, reading a terminal's screen, a session or a fork per thread, the cost line under a reply, and a reaction that stops a running turn.
