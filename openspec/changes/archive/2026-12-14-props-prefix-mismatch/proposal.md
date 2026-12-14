# A props prefix mismatch is named, not silent: `props-prefix-mismatch`

## In plain words

Every post property ai-most writes starts with one prefix — `aimost` unless `AIMOST_PROPS_PREFIX` says otherwise — and the *[bridge](../../../../docs/glossary.md#bridge)* and the *[edge](../../../../docs/glossary.md#edge)* of one chat server must use the same one.
When they differ, the *edge* does not recognise a *[bot](../../../../docs/glossary.md#bot)*'s request, refuses it with `the post is not a card request`, and the *bot*'s *[cards](../../../../docs/glossary.md#card)* never appear; the *bridge* prints `the edge did not answer — nothing to press; retry later (refused: the post is not a card request)`.
The "did not answer" and "retry later" are false — the *edge* answered, and a retry changes nothing — and the reason names neither prefix nor the setting, so the reader has nowhere to look.
After this change the *edge* names both prefixes and the setting in its refusal, the *bridge* prints that line as the *edge*'s own, and `aimost setup --check` compares the two prefixes before anything is asked.
Example: a *bridge* in a container without `AIMOST_PROPS_PREFIX=chat` asks a question → it prints `the edge refused: props prefix mismatch — the request carries aimost_card_request, this edge reads chat_card_request: set AIMOST_PROPS_PREFIX=chat for the bridge …` → the same container's `aimost setup --check` prints that line as a ✗ before the first question.

## Why

On 11 December a *bot*'s *bridge* ran in a container started without `AIMOST_PROPS_PREFIX=chat`, so it wrote `aimost_*` props while the server's *edge* reads `chat_*`.
Every *card* request was refused as `not a card request`, the *bridge* said the *edge* did not answer and to retry later, and nobody saw why until the code was read.
The *edge* already reports its prefix at `GET /version`, but a *bridge* cannot reach the *edge* directly — only through the chat server.

## What changes

- The *edge* refuses a *card* request or an admin request whose props carry another prefix's key (`aimost_card_request` where `chat_card_request` is read) with one line naming both prefixes and `AIMOST_PROPS_PREFIX`; it does nothing else with the post.
- A new `/agent edge` command, open to *bots* only, answers the *edge*'s version and props prefix.
- `aimost setup --check` calls `/agent edge` with a *bot* of each connection and prints one line: ✓ when the prefixes agree, ✗ with the fix when they differ, a warning when the *edge* did not say.
- `aimost post --ask`, `aimost confirm` and every other caller of the *edge*'s *cards* print a refusal as `the edge refused: <reason>` with the whole reason, in place of `the edge did not answer — nothing to press; retry later (<the first 200 characters>)`; the exit code stays 3.
- The setup instructions name `AIMOST_PROPS_PREFIX` next to the *bot* token, for a *bridge* that runs in a container or anywhere the user's shell environment does not reach.

## Impact

- Affected specs: `edge` (ADDED "A props prefix mismatch is named"), `commands` (ADDED "`/agent edge` tells a *bot* the *edge*'s version and props prefix"), `authority` (MODIFIED "A confirmation is asked through the *edge*'s *card*").
- Affected code: `src/aimost/edgecards.py` (`_serve`), `src/aimost_admin/executor.py` (the request check), `src/aimost/edgecmds.py` (`/agent edge`), `src/aimost/cardreq.py` (`_answer`), `src/aimost/cli_setup.py` (`check`).
- Tests: `tests/test_edge.py`, `tests/test_admin.py`, `tests/test_commands.py`, `tests/test_cardreq.py`, `tests/test_setup.py`.
- Documents: `README.md` (Quick start, step 2), `docs/admin-relay.md` (step 6), `docs/commands.md`.
- Deployment: the *edge* and the *bridges* are updated in any order; an *edge* older than this change answers `/agent edge` with `Unknown subcommand`, which the check reports as a warning, not ✗.
