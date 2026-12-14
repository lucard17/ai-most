# A confirmation never asks for the impossible and can be closed: `confirm-deny-and-close`

## Why

`<config>/confirm-deny` names commands that never run from a chat-started turn, and the guard refuses them.
Yet `aimost confirm` posts a confirmation *[card](../../../../docs/glossary.md#card)* whose `commands` hold such a command, so the *[owner](../../../../docs/glossary.md#owner)* is asked to approve what cannot run, and a ✅ ends in a refusal.
The deny file also has no place to say what to do instead, so the refusal leaves the session guessing.

A confirmation *card* cannot be closed by the session either.
The *[edge](../../../../docs/glossary.md#edge)* can close one ("⏹ cancelled: <why>", "⌛ expired without an answer"), but no client sends the request: `aimost post --cancel` takes only questions, and nothing closes a *card* when its 15 minutes are over.
So a *card* whose action the session dropped, or whose life ran out, keeps live buttons, and the canon's "an expired confirmation SHALL be closed by a request of kind `close`" is kept by nobody.

## What changes

- `aimost confirm` refuses with exit code 4, before anything is posted, when an entry of `commands` matches a `confirm-deny` pattern; the refusal names the entry, the pattern and the pattern's hint.
- A deny file may give a pattern a hint: a comment line `# hint: <text>` right above it.
  Other comment lines stay free text, so the files in use keep their meaning; `confirm-patterns` takes no hints.
  The guard's own refusal of a denied command names the hint too.
- `aimost post --cancel <confirmation id|post id> "<why>"` closes the role's own confirmation *card* in place with "⏹ cancelled: <why>"; the `ask-` form for questions stays as it is.
  After ✅ it withdraws the confirmation: the mark stops passing and the *card* gets "⏹ withdrawn: <why>"; an action that already ran is not withdrawn, and the command says so.
- At the end of a confirmation's life, 15 minutes from its post, its *card* is closed as "⌛ expired without an answer".
  `aimost confirm` does it when its wait reaches that end (the default wait does); otherwise the *[bridge](../../../../docs/glossary.md#bridge)* does it on its next pass.
- The session keeps a record of each confirmation from the post of its *card*, and a told press or a close settles it instead of removing it, so `--cancel <id>` names a ❌ the *bridge* already told.
- The *edge* marks a closed confirmation *card*, and a press on it is answered "closed" with no record; a waiting `aimost confirm` whose *card* was closed stops with exit code 2.

## Impact

- Affected specs: `authority` (four requirements added, "A press on a confirmation reaches the session" modified), `edge` (one requirement added).
- Affected code: `src/aimost/confirm.py` (deny hints, the record of a confirmation kept from its post, the check of `commands`, the close at the end of the wait, the stop on a closed *card*, the *bridge*'s expiry), `src/aimost/cli_confirm.py`, `src/aimost/post.py` and `src/aimost/cli_post.py` (`--cancel` of a confirmation), `src/aimost/hooks.py` (the hint in the guard's refusal), `src/aimost/link.py` (the expiry on the *bridge*'s pass), `src/aimost/edgecards.py` (the closed mark, the refused press).
- Affected tests: `tests/test_confirm.py`, `tests/test_post.py`, `tests/test_hooks.py`, `tests/test_link.py`, `tests/test_edge.py`.
- Deployment: a release of the plugin, a restart of the *bridge* and a new *edge*; an older *edge* closes the *card* but does not refuse a press on it, which the *bridge* then does not count.
