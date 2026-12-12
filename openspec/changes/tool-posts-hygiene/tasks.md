# Tasks — tool-posts-hygiene

## 1. Red tests first
- [ ] `tests/test_admin.py` (EdgePosts): a finished status line, an answered or closed confirmation card past `EDGE_CARD_KEEP_MIN`, a finished question card and their press records are planned; a live card, a fresh answer, a waiting line in its window, a root whose thread holds a live card, the kept directory and an edge post of an unknown kind are refused with their kind; the log channel stays refused for every author; `EDGE_CARD_KEEP_MIN=5` reads as 15.
- [ ] `tests/test_admin.py` (RequestResidue): a served card request and an admin request past 60 seconds in a bot's DM with the edge are planned for the bot owner and the edge owner; a fresh unserved one is refused; another post of that DM, an edge post there, and a person's DM stay refused.
- [ ] `tests/test_admin.py` (StatusExpiry): a line goes `EDGE_STATUS_TTL_H` after its outcome; an unpressed line counts from its window; a 500 keeps the record and writes one log line per pass; a record pointing at another author's post or a post without the status is dropped, nothing deleted; an older record without `ended` reads the post; `0` keeps every line; a bad value takes 24 with a log line.
- [ ] `tests/test_agents.py` (EdgeDirectory): no channel — no post; a bot action with `done` republishes in place; "Whose" from `owner_id`, "shared" for the edge account and `EDGE_AGENTS_SHARED`, service bots apart; bots' marked copies unpinned with journal lines, never deleted; a person's marked post untouched; the sweep republishes after `EDGE_AGENTS_EVERY_H`, not before; a failed publication does not change the action's result.
- [ ] `tests/test_agents.py` (Publish): no `--channel` and no `AGENTS_CHANNEL` — exit 2, no post; the edge's directory or another account's — exit 2 naming it; its own directory is edited in place.
- [ ] `tests/test_commands.py` (PostDelete): a request post in a bot's DM is accepted from its bot owner without channel membership and answered as not visible to anyone else; a live card of the edge is answered with the reason and a `refused` journal line.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k EdgePosts -k RequestResidue -k StatusExpiry -k EdgeDirectory -k Publish -k PostDelete` — the new tests fail on main.

## 2. The deletion check
- [ ] `executor.py` (`plan`, `posts-delete`): the log channel refused for every author; an edge post outside it classified (status line, confirmation card, question card, press record, directory) and refused unless finished; `EDGE_CARD_KEEP_MIN` read with its floor; a post of a DM between the edge account and a bot taken when it is that bot's finished request post and the origin is the bot owner or the edge owner.
- [ ] `edgecmds.py` (`post_delete`): for such a post the bot owner check in place of channel membership, with the same "not found or not visible" answer.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k EdgePosts -k RequestResidue -k PostDelete` — green.

## 3. The status line expires
- [ ] `executor.py`: `_status_post` records `until`, `status_end` records `ended`; `sweep_once` runs the status pass after the renames: read the post, check author, status and card, delete, drop the record; one log line per pass; `EDGE_STATUS_TTL_H` read with its default.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k StatusExpiry` — green.

## 4. The edge keeps the directory
- [ ] `agents.py`: the directory found by mark among the pinned posts of the edge account and of bots, a person's marked post ignored; the team's bots from `GET /users?in_team=<team id>&active=true` (`is_bot`), their `owner_id` from `GET /bots`, `EDGE_AGENTS_SHARED` and `EDGE_AGENTS_SERVICE`; the edge's publication with its unpins, deletes of its own older copies and journal lines.
- [ ] `executor.py`: the publication after a `done` or `partial` result of a bot action or its rollback, and on the sweep after `EDGE_AGENTS_EVERY_H`; a failure is a log line.
- [ ] `cli_agents.py`: the channel from `--channel` or `AGENTS_CHANNEL`, no default; the refusals with exit code 2; the help text without `town-square`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k EdgeDirectory -k Publish` — green.

## 5. Over a real server
- [ ] `tests/test_admin_it.py` (PostDelete.test_edge_residue_on_a_real_server, Directory.test_the_edge_keeps_the_directory): a finished status line and an answered card deleted by `/post delete`; a `bot-create` republishes the directory in place.
- Verify: `AIMOST_IT=1 python3 -m unittest tests.test_admin_it` — green; then `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green.

## 6. Documents
- [ ] `docs/admin-relay.md`: what the audit is, which edge posts `/post delete` takes and which it refuses; a request post left in a bot's DM with the edge and who may ask for it; the status line's expiry and `EDGE_STATUS_TTL_H`; `EDGE_CARD_KEEP_MIN`; the directory and `EDGE_AGENTS_CHANNEL`, `EDGE_AGENTS_EVERY_H`, `EDGE_AGENTS_SHARED`, `EDGE_AGENTS_SERVICE`; the line "the edge runs no timer" replaced.
- [ ] `src/aimost/data/config/edge.env.example`: the six new settings (`EDGE_STATUS_TTL_H`, `EDGE_CARD_KEEP_MIN`, `EDGE_AGENTS_CHANNEL`, `EDGE_AGENTS_EVERY_H`, `EDGE_AGENTS_SHARED`, `EDGE_AGENTS_SERVICE`) with their defaults; `src/aimost/data/config/connection.env.example`: `AGENTS_CHANNEL`.
- [ ] `docs/authority.md`: a deleted card fails the bridge's check of a ✅; why `EDGE_CARD_KEEP_MIN` never goes under the confirmation's life.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
