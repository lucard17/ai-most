## ADDED Requirements

### Requirement: A props prefix mismatch is named
A post sent to the *[edge](../../../../../docs/glossary.md#edge)* as a *[card](../../../../../docs/glossary.md#card)* request or an admin request may carry no key under the *edge*'s own props prefix but the same key under another prefix — `aimost_card_request` or `aimost_admin` where `chat_card_request` or `chat_admin` is read.
The *edge* SHALL refuse such a post with one line naming both prefixes and the setting that fixes it.
The line SHALL read `props prefix mismatch — the request carries <their key>, this edge reads <its key>: set AIMOST_PROPS_PREFIX=<its prefix> for the bridge (or <its prefix> in <config>/props-prefix)`, and SHALL fit in 200 characters.
Another prefix is a word that the prefix rule of "One props prefix per chat server" accepts, other than the *edge*'s own.

The refusal SHALL reach the requesting *[bot](../../../../../docs/glossary.md#bot)* the way every refusal of the request does — as the answer of the command it called — and SHALL NOT be posted where people read.
The *edge* SHALL do nothing else with the post: it is not marked served, no *card* is drawn and no admin step is taken.
A post that carries the *edge*'s own key SHALL be served as before, whatever other keys it carries.

#### Scenario: a bridge without the server's prefix asks for a card
- **WHEN** the *edge* runs with prefix `chat`, and a *bot* calls `/agent card` with a request post whose props carry `aimost_card_request`
- **THEN** the answer is `refused: props prefix mismatch — the request carries aimost_card_request, this edge reads chat_card_request: set AIMOST_PROPS_PREFIX=chat for the bridge (or chat in <config>/props-prefix)`, no *card* appears, and the same request sent again under `chat_card_request` within its 60 seconds is served
Test: `tests/test_edge.py` (EdgeCards.test_a_request_under_another_prefix_is_named) — NEW

#### Scenario: an admin request under another prefix
- **WHEN** the *edge* runs with prefix `chat`, and a *bot* sends an admin request whose props carry `aimost_admin`
- **THEN** the answer is the admin refusal with the same line naming `aimost_admin` and `chat_admin`, and no *card* goes to the admins
Test: `tests/test_admin.py` (Refusals.test_an_admin_request_under_another_prefix_is_named) — NEW

#### Scenario: a post that is no request at all
- **WHEN** a *bot* calls `/agent card` with a post that carries no `<prefix>_card_request` key under any prefix
- **THEN** the answer is `refused: the post is not a card request`, as before
Test: `tests/test_edge.py` (EdgeCards.test_a_request_under_another_prefix_is_named) — NEW

### Requirement: The setup check compares the props prefixes
`aimost setup --check` SHALL, for every connection whose *[edge account](../../../../../docs/glossary.md#edge-account)* resolves, call `/agent edge` with the first *bot* whose token answers, in that *bot*'s direct message with the *edge account*, and print one line about the props prefix.
The *[bridge](../../../../../docs/glossary.md#bridge)*'s side is the prefix of the process that runs the check; a *bridge* in a container is checked by running the check inside the container.

The line SHALL be one of:
- `✓ <connection>: props prefix <p> — the edge's and this machine's agree`;
- `✗ <connection>: props prefix — this machine writes <mine>_*, the edge reads <theirs>_*: set AIMOST_PROPS_PREFIX=<theirs> where the bridge runs (or <theirs> in <config>/props-prefix), then restart the bridge services`, and the check exits non-zero;
- a warning, marked `!`: `<connection>: the edge's props prefix not read (<why>) — an edge older than this bridge, or not answering`, which does not make the check fail.

#### Scenario: a container started without the prefix
- **WHEN** the *edge* answers `edge 0.2.12 prefix chat`, and the check runs where `AIMOST_PROPS_PREFIX` is not set
- **THEN** the ✗ line names `aimost_*`, `chat_*` and `AIMOST_PROPS_PREFIX=chat`, and the exit code is not 0
Test: `tests/test_setup.py` (EdgeAccount.test_the_props_prefix_is_compared) — NEW

#### Scenario: the prefixes agree
- **WHEN** the *edge* answers `prefix chat`, and the check runs with `AIMOST_PROPS_PREFIX=chat`
- **THEN** the ✓ line, and the props prefix adds no failure
Test: `tests/test_setup.py` (EdgeAccount.test_the_props_prefix_is_compared) — NEW

#### Scenario: an older edge
- **WHEN** the *edge* answers "Unknown subcommand `edge`"
- **THEN** the warning line, and the props prefix adds no failure
Test: `tests/test_setup.py` (EdgeAccount.test_the_props_prefix_is_compared) — NEW
