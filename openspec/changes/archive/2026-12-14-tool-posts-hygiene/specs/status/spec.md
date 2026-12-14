## MODIFIED Requirements

### Requirement: The agent directory is built from bot profiles
The agent directory SHALL be built from *[bot](../../../../../../docs/glossary.md#bot)* profile descriptions (deleted and disabled *bots* excluded) and published as one pinned post with the mark `<prefix>_agents`, edited in place; a hand-kept list of agents MUST NOT exist.
A directory SHALL be a pinned post with the mark written by the *[edge account](../../../../../../docs/glossary.md#edge-account)* or by a *bot*; a person's post with the mark is not a directory and no publication touches it.
A publication SHALL look for the directory among the channel's pinned posts by its mark, whoever of those wrote it, and SHALL leave at most one pinned directory in the channel: the *edge* unpins the copies of *bots*, and a client refuses to add one next to another account's.
No publication SHALL choose a channel by itself: the channel is always one a setting or the caller names.

#### Scenario: nothing changed
- **WHEN** the directory is published, and no profile changed
- **THEN** nothing is written
Test: `tests/test_agents.py`

## ADDED Requirements

### Requirement: The edge keeps the agent directory
When `EDGE_AGENTS_CHANNEL` names a channel by its id, the *[edge](../../../../../../docs/glossary.md#edge)* SHALL keep the agent directory in it; empty, the default, the *edge* SHALL publish no directory.
The directory SHALL list the *bots* of that channel's team: the active members of the team that are *bots* (`GET /users?in_team=<team id>&active=true`, page by page, `is_bot` set), each with its description.
The *bot owner* of each SHALL be read from `GET /bots` (page by page, `user_id` → `owner_id`); `GET /bots` alone does not say which team a *bot* is in.
A failed publication SHALL be a log line, tried again on the next sweep, and SHALL NOT change the result of any action.

**Whose.** "Whose" SHALL be `@<login>` of the *[bot owner](../../../../../../docs/glossary.md#bot-owner)* (`owner_id`), read from the server.
It SHALL be "shared" when the server records the *edge account* as its `owner_id`, or the *bot*'s login is listed in `EDGE_AGENTS_SHARED`.
The *bots* listed in `EDGE_AGENTS_SERVICE` SHALL be named apart as service *bots*, as a client's `BOT_SERVICE` names them.

**When.** The *edge* SHALL publish after the result of an executed `bot-create`, `bot-enable`, `bot-delete`, `bot-rename` or `bot-prefix-rename`, or of a rollback of one, when the result is `done` or `partial`.
It SHALL also publish on its sweep when its last publication is `EDGE_AGENTS_EVERY_H` hours old; the default SHALL be 6, and 0 SHALL publish only after *bot* actions.
A value that is not a non-negative number SHALL take the default with a log line naming the setting.

**One post.** The directory SHALL be the newest pinned post of the channel with the mark written by the *edge account*, edited in place.
Without one, the *edge* SHALL post and pin it, then delete every older marked post of its own and unpin every other pinned marked post written by a *bot*.
It SHALL NOT delete a post of another account, and SHALL leave a person's marked post alone.
Every post it deletes or unpins SHALL get a *[journal](../../../../../../docs/glossary.md#journal)* line naming the post, its author and what was done.

#### Scenario: a bot is created
- **WHEN** `EDGE_AGENTS_CHANNEL` names `agents` and a *[confirmer](../../../../../../docs/glossary.md#confirmer)* presses ✅ on a `bot-create` of `alice-review` that ends "done"
- **THEN** the directory in `agents` is edited in place and lists @alice-review as alice's, with its description; no second post appears
Test: `tests/test_agents.py` (EdgeDirectory.test_a_bot_action_republishes) — NEW, `tests/test_admin_it.py` (Directory.test_the_edge_keeps_the_directory) — NEW

#### Scenario: a colleague's bot
- **WHEN** `bob-notes` is owned by bob on the server and no client's `BOT_OWNERS` names bob's prefix
- **THEN** its row reads "@bob"; a *bot* owned by the *edge account* reads "shared"
Test: `tests/test_agents.py` (EdgeDirectory.test_whose_comes_from_the_server) — NEW

#### Scenario: two directories pinned by bots
- **WHEN** the *edge* first publishes in a channel where two *bots* each pinned a marked directory
- **THEN** the *edge*'s own directory is posted and pinned, both *bots*' posts are unpinned and stay, and the *journal* has a line for each
Test: `tests/test_agents.py` (EdgeDirectory.test_copies_are_unpinned_not_deleted) — NEW

#### Scenario: no channel set
- **WHEN** `EDGE_AGENTS_CHANNEL` is empty and a *bot* is created
- **THEN** no directory is posted, in `town-square` or anywhere
Test: `tests/test_agents.py` (EdgeDirectory.test_no_channel_no_directory) — NEW

#### Scenario: a profile changed
- **WHEN** a *bot*'s description changes in its profile, and the last publication is 6 hours old
- **THEN** the next sweep edits the directory in place
Test: `tests/test_agents.py` (EdgeDirectory.test_the_sweep_republishes) — NEW

### Requirement: `aimost agents publish` names its channel and never doubles
`aimost agents publish` SHALL take the channel from `--channel`, else from the connection's `AGENTS_CHANNEL`.
Without both it SHALL refuse with exit code 2 and the hint to pass `--channel` or set `AGENTS_CHANNEL`, and write nothing.

**Whose directory it is.** It SHALL look among the channel's pinned posts for the mark, whoever wrote it.
A directory of the *edge account* there SHALL be refused with exit code 2, "the *edge* keeps the directory in ~<channel>"; a directory of another account SHALL be refused with exit code 2, naming that account.
Only the client's own directory SHALL be edited, and without any directory it SHALL create one.
"Whose" on a client SHALL stay the connection's `BOT_OWNERS` rule, as `aimost agents table` shows it.

#### Scenario: no channel
- **WHEN** a session runs `aimost agents publish` with no `--channel` and no `AGENTS_CHANNEL`
- **THEN** exit code 2 with the hint; nothing is posted in `town-square`
Test: `tests/test_agents.py` (Publish.test_no_channel_is_refused) — NEW

#### Scenario: the edge keeps it
- **WHEN** a session publishes into the channel where the *edge*'s directory is pinned
- **THEN** exit code 2, "the *edge* keeps the directory in ~agents"; no post
Test: `tests/test_agents.py` (Publish.test_the_edges_directory_is_not_doubled) — NEW

#### Scenario: another bot's directory
- **WHEN** the session's *bot* is `bob-ops` and the pinned directory of the channel was written by `alice-ops`
- **THEN** exit code 2 naming @alice-ops; no second directory
Test: `tests/test_agents.py` (Publish.test_another_bots_directory_is_not_doubled) — NEW

#### Scenario: a directory pinned earlier
- **WHEN** a session that published into `town-square` before this change runs `aimost agents publish --channel town-square`
- **THEN** its own directory there is edited in place, as before
Test: `tests/test_agents.py` (Publish.test_its_own_directory_is_edited) — NEW
