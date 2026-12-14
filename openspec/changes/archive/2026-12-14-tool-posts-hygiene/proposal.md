# The tools of ai-most leave no clutter in the chat: `tool-posts-hygiene`

## In plain words

The *[edge](../../../../docs/glossary.md#edge)* and the clients of ai-most write service posts into ordinary channels: a status line for each admin request, the *[cards](../../../../docs/glossary.md#card)* of questions and confirmations, the agent directory.
Today none of the *edge*'s posts can be deleted by anyone through ai-most, a status line stays forever, and the directory goes into `town-square` unasked and doubles when a second *[bot](../../../../docs/glossary.md#bot)* publishes it.
After this change the audit is the admin log channel and the *edge*'s *[journal](../../../../docs/glossary.md#journal)*, nothing else.
Example: a status line "🛠 bot-create — done 1 of 1" disappears by itself a day after the outcome; an answered question *card* from last week goes with `/post delete`; a live confirmation *card* is still refused.
The *edge* keeps the directory itself, as one post in the channel its settings name, and rewrites it when a *bot* is created, renamed, enabled or retired.

## Why

On a real server the *edge*'s status lines piled up in the threads of the sessions, and `/post delete` refused every one of them with "the audit is not deleted", although the outcome of each request stays on its *[request card](../../../../docs/glossary.md#request-card)* in the log channel and in the *journal*.
The directory was pinned in `town-square` by a client that was given no channel, and a run by a second *bot* added a second pinned copy, because a client finds the directory by its own author.
Its "Whose" column comes from one machine's `BOT_OWNERS`, so the *bots* of colleagues read "shared".

## What changes

- The audit is the admin log channel and the *journal*; `posts-delete` refuses only those posts of the *edge* outside the log channel that something still reads.
  A status line still in its window, a *card* that still waits for a press or whose press the *[bridge](../../../../docs/glossary.md#bridge)* may still check (`EDGE_CARD_KEEP_MIN`, 15 by default), the records of such a *card*'s presses, and the directory the *edge* keeps stay refused.
  A finished status line, a finished *card* and its press records are deleted with the usual *[confirmer](../../../../docs/glossary.md#confirmer)*'s ✅.
- `posts-delete` also takes a request post a *bot* left in its direct message with the *[edge account](../../../../docs/glossary.md#edge-account)* when its *bridge* failed to delete it: a *card* request or an admin request that was served or is past the 60 seconds it could be served within.
  The asker is the *bot*'s *[bot owner](../../../../docs/glossary.md#bot-owner)* or the *[edge owner](../../../../docs/glossary.md#edge-owner)*, a *confirmer* presses as usual; any other post of such a direct message, and every direct message of a person, stays refused.
- The *edge* deletes its own status line `EDGE_STATUS_TTL_H` hours after the request's outcome (24 by default, 0 keeps it), on its existing sweep; only lines it recorded itself, read back before the delete.
- The *edge* keeps the agent directory when `EDGE_AGENTS_CHANNEL` names a channel (empty by default: the *edge* publishes nothing).
  It rewrites one post in place after every executed *bot* action and every `EDGE_AGENTS_EVERY_H` hours (6 by default), finds the post by its mark and pin, unpins the copies *bots* pinned there, and takes "Whose" from the *bot owner* the server records.
- `aimost agents publish` takes its channel from `--channel` or the connection's `AGENTS_CHANNEL` and refuses with exit code 2 when neither is given.
  It refuses as well when the *edge* keeps the directory in that channel, or when another account's directory is pinned there; it never writes a second one.

## Impact

- Affected specs: `admin` ("A copy before, a check after, a rollback" modified, three requirements added), `commands` ("`/post delete` is an *edge* command that forms an admin request" modified), `status` ("The agent directory is built from *bot* profiles" modified, two requirements added).
- Affected code: `src/aimost_admin/executor.py` (the deletion check, the status file and its sweep, the directory after a *bot* action), `src/aimost/agents.py` (the directory found by mark, `owner_id` from the server, the *edge*'s publication), `src/aimost/cli_agents.py` (the channel, the refusals), `src/aimost/edge.py` (the settings), `src/aimost/edgecmds.py` (`/post delete` for a request post in a *bot*'s direct message).
- Affected tests: `tests/test_admin.py`, `tests/test_admin_it.py`, `tests/test_agents.py`, `tests/test_commands.py`.
- Deployment: a new *edge*; a server that wants the directory sets `EDGE_AGENTS_CHANNEL`, a client that publishes by hand sets `AGENTS_CHANNEL` or passes `--channel`.
  A directory a client pinned earlier stays where it is until the *edge* keeps that channel, or its *bot* deletes it.
