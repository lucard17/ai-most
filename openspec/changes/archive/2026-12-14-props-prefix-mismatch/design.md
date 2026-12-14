# Design: a props prefix mismatch is named, not silent

## Decisions

### D1. The refusal goes back as the command's answer
A *[bot](../../../../docs/glossary.md#bot)* asks the *[edge](../../../../docs/glossary.md#edge)* for a *[card](../../../../docs/glossary.md#card)* by calling `/agent card <id>` through the chat server's command API, and the *edge* answers `refused: <reason>` (`src/aimost/edgecards.py:266-272`) as an ephemeral command response (`src/aimost/edge.py:449`).
The *[bridge](../../../../docs/glossary.md#bridge)* already reads that answer (`src/aimost/cardreq.py:67-72`), so the mismatch line needs no new channel: it is the reason of the refusal.
A post into the requesting *bot*'s thread is not used: a post where people read notifies them, which is why the request itself moved out of their sight (archive `2026-12-09-card-request-out-of-sight`), and the person is not the one who can fix the *bridge*'s environment — the session that ran the command is.
The admin request answers the same way (`src/aimost_admin/executor.py:2049-2051`, read by `src/aimost_admin/request.py` `refusal`), so both *edge* requests get the line by one rule.

### D2. A foreign key is recognised by its shape
A prefix is `[a-z][a-z0-9]{0,15}` and carries no underscore (`src/aimost/names.py:29-31`), so a props key `<p>_card_request` or `<p>_admin` with such a `<p>` other than the *edge*'s own is a request written under another prefix.
The check runs where the *edge* refuses `the post is not a card request` today (`src/aimost/edgecards.py:290-292`), before `serve_once` (`edgecards.py:296`), so the request is not marked served and nothing else is done with it.
A post that carries the *edge*'s own key is served as before, whatever else it carries.

### D3. The edge says its prefix through a bot-only command
The *edge* reports its prefix at `GET /version` (`src/aimost/edge.py:507-508`), but the *bridge* is not meant to reach the *edge*: `aimost setup --check` warns when it can (`src/aimost/cli_setup.py:92-104`, `132`).
What a *bot* can always do is call an `/agent` subcommand through the chat server with its own token, in its direct message with the *[edge account](../../../../docs/glossary.md#edge-account)*, as *card* requests do (`src/aimost/cardreq.py:43-64`); the answer is ephemeral and posts nothing.
So `/agent edge` answers `edge <version> prefix <prefix>` from the running process, the same values as `GET /version`.
A field the *edge* writes on its account at start would be a second record that outlives the process, and the props of the *edge*'s recent posts exist only once a *card* has worked — the very case that fails.
An *edge* older than this change answers `Unknown subcommand` (`src/aimost/commands.py:241-244`), which the check reports as a warning and does not fail on.

### D4. The check compares the prefix of the process that runs it
`names.PREFIX` is read once per process from `AIMOST_PROPS_PREFIX` or `<config>/props-prefix` (`src/aimost/names.py:20-28`), so `aimost setup --check` sees the prefix of the environment it runs in.
For a *bridge* in a container the check must run inside that container; the ✗ line names "this machine" and the documents say where to run it.
The line comes after the *edge account* line (`src/aimost/cli_setup.py:232`) and uses the same first answering *bot* token.

### D5. A refusal is the edge's word, not silence
`the edge did not answer — nothing to press; retry later` stays for a command that failed or an answer without a *card*; a `refused: <reason>` answer becomes `the edge refused: <reason>`.
Retrying a refusal changes nothing, and the reason is the only place the fix is named.
The exit code stays 3, so no caller that branches on it changes.

The reason is printed whole: today the *bridge* keeps the first 200 characters of the answer, `refused: ` included (`src/aimost/cardreq.py:71`), and a mismatch line with two 16-character prefixes runs to about 224. The reason is one line the *edge* wrote, and the *edge* is trusted for every word of a *card* already, so the cut guards against nothing; dropping it adds no number and needs no setting.

## Risks
- A check run on the host for a *bridge* that runs in a container compares the host's prefix; the documents name the container as the place to run it.
- A post that carries both prefixes' keys is served under the *edge*'s own; such a post is written by no version.
