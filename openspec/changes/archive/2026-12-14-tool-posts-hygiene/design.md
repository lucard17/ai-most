# Design: the tools of ai-most leave no clutter in the chat

## What the code does today

- `posts-delete` refuses in its dry run any post of the log channel or written by the *[edge account](../../../../docs/glossary.md#edge-account)*, wherever it lies: "post … is in the admin log or by the *edge*: the audit is not deleted" (`src/aimost_admin/executor.py:703-704`).
  A root post takes its thread replies into the request (`src/aimost_admin/executor.py:697-700`), so a person's root whose thread holds a *[card](../../../../docs/glossary.md#card)* is refused too.
  A post in a direct or group message is refused (`src/aimost_admin/executor.py:708-709`); `system-messages-delete` refuses the log channel (`src/aimost_admin/executor.py:729-730`).
- The *[edge](../../../../docs/glossary.md#edge)* writes four kinds of posts outside the log channel and outside direct messages:
  - the status line of a relayed admin request (`<prefix>_admin_status` = {*card*, result, until}, `src/aimost_admin/executor.py:2118-2136`), recorded in `<EDGE_ADMIN_STATE>/status/<request id>.json` with the post id, the action, the *[request card](../../../../docs/glossary.md#request-card)* and its link;
  - a *card* of a question or a confirmation (`<prefix>_card`, `src/aimost/edgecards.py:353-359`);
  - a press record, a reply in the *card*'s thread (`<prefix>_press`, `src/aimost/edge.py:372-375`), unless `EDGE_PRESS_POSTS=off` keeps it in the *card*;
  - nothing else: the announcements of a *[bot](../../../../docs/glossary.md#bot)*, of a rename and of a prefix claim, and the signed command posts, go to direct messages (`src/aimost_admin/executor.py:2280-2281`, `:2353`, `:2370`, `src/aimost/commands.py:307-309`).
- The status line is edited to its outcome by `status_end` (`src/aimost_admin/executor.py:2138-2156`); the status file stays forever, and the time of the outcome is written nowhere.
  A relayed request that nobody presses keeps "waiting for ✅" after its window: the *edge* runs no timer for it (`docs/admin-relay.md:257`).
  `aimost bot add --wait` polls the line until it leaves `waiting` (`src/aimost/cli_bot.py:285-300`, `src/aimost_admin/request.py:178-183`).
- The *[bridge](../../../../docs/glossary.md#bridge)*'s check of a ✅ reads the confirmation *card* and its press record from the server each time the mark is spent, within the confirmation's life of 15 minutes from the record (`src/aimost/confirm.py:396-437`, `TTL_S` at `:54`).
  A *card* that is gone fails the check as "not attested": the guard stays closed, but a session loses a ✅ it was given.
  The *bridge* also reads a *card* for a press it missed (`late_presses`) and for its own close at the end of the life.
- The *edge*'s sweep runs `sweep_once` every `EDGE_INVITE_SWEEP_S` seconds, 600 by default (`src/aimost_admin/executor.py:1741-1756`, `:2684-2700`); it already expires renames there.
- The directory: `aimost agents publish` takes `town-square` when no `--channel` is given (`src/aimost/cli_agents.py:34`).
  `agents.publish` looks among the channel's pinned posts for one with the mark `<prefix>_agents` written by its own *bot* (`src/aimost/agents.py:77-93`); a second *bot* finds none of its own and pins a second copy.
  "Whose" comes from the connection's `BOT_OWNERS` prefixes, otherwise "shared" (`src/aimost/agents.py:39-49`), so one machine's file decides for the whole chat.

## Decisions

### D1. The audit is the log channel and the journal
The outcome of a request lives in three places: its *request card* and result post in the log channel, its *[journal](../../../../docs/glossary.md#journal)* lines, and the status line in the asker's thread.
The first two are the audit; the status line is a notice to the asker and repeats what they hold.
So the log channel stays wholly refused, and so does every post a request takes from it; outside it, an *edge* post is refused only while something reads it (D2).
The *edge* never deletes a post of the log channel itself either.

### D2. Which edge posts outside the log stay refused
An *edge* post outside the log channel is deletable when it is one of the kinds below and finished; any other *edge* post stays refused, so a kind added later is protected until a change names it.

| Post | Refused while | Why |
|---|---|---|
| status line | its result is `waiting` and its window (`until`) has not passed | `aimost bot add --wait` polls it (`src/aimost/cli_bot.py:288`) |
| confirmation *card* | it has neither an answer (`<prefix>_confirm`) nor `<prefix>_closed`, or its last edit is younger than `EDGE_CARD_KEEP_MIN` | its buttons wait; after a ✅ the *bridge* reads it for the confirmation's life (`src/aimost/confirm.py:409-418`) |
| question *card* | a part has no answer and it is neither cancelled nor declined, or its last edit is younger than `EDGE_CARD_KEEP_MIN` | its buttons wait; the *bridge* reads it for an answer it missed and for "❓" (`src/aimost/link.py:826-831`) |
| press record | the *card* it names is refused | it is the proof the *bridge* checks (`src/aimost/attest.py:164-169`) |
| directory | `EDGE_AGENTS_CHANNEL` names its channel | the *edge* would write it again at once (D6) |

`EDGE_CARD_KEEP_MIN` is 15 by default and never less: below the confirmation's life, a deletion could take a ✅ from a session that is about to spend it.
The last edit is the post's `edit_at`, the *edge*'s own write that finished the *card*; a *card* the *edge* never wrote again reads its `create_at`.
The refusal names the post by its id, as every refusal of the dry run does, and its kind, for example "post <id> is a confirmation *card* that still waits for a press": a thread reply the request took has no place in the command.
The check runs in the dry run and again at the press, through the fingerprint, as for every target.

### D2a. A request post left in a bot's direct message with the edge
A *bot* asks for a *card* or an *admin action* with a post in its direct message with the *edge account* (`<prefix>_card_request`, `src/aimost/edgecards.py:290`; `<prefix>_admin`, `src/aimost_admin/executor.py:2047`), and its *bridge* deletes the post once the *edge* answered (`src/aimost/cardreq.py:44`, `src/aimost_admin/request.py:112`).
When the *bridge* fails there, the post stays, and `posts-delete` refuses it as a post of a direct message (`src/aimost_admin/executor.py:708-709`).
Such a post is deletable when the direct message is between the *edge account* and a *bot*, the post is written by that *bot*, carries one of the two request properties, and is finished.
**Finished.** It was served (the *edge*'s served list, `src/aimost/edgecards.py:343-350`) or it is older than the 60 seconds within which the *edge* serves a request (`REQUEST_MAX_AGE_MS`, `src/aimost/edgecards.py:45`, `src/aimost_admin/executor.py:103`).
The age alone is enough: a request past it can never be served, whether it was served, refused or never sent; the served list only lets a served one go sooner, and it is kept a day.
**Who asks.** Nobody but the two accounts is a member of that direct message, so the membership check of `/post delete` cannot apply.
In its place the asker is the *bot owner* of that *bot* (`owner_id`) or the *[edge owner](../../../../docs/glossary.md#edge-owner)*, named for `posts-delete` in `EDGE_ADMIN_ORIGINS` as for every post; anyone else gets "not found or not visible to you", the same words as for a post they cannot read.
A *confirmer* presses as usual, and the copy comes first, as for every deletion.
**What stays refused.** Any other post of that direct message — a *bot*'s ordinary post, a post of the *edge account* — and every direct or group message with a person in it stay refused, with the reason "a DM or a group message: not allowed".

### D3. The status line expires from its outcome
`status_end` writes the time of the outcome (`ended`) and the window's end (`until`) into the status file; a new line also records `until` when it is posted.
The outcome of a line still `waiting` is the end of its window: nobody can press after it, and the line reads as expired.
The sweep deletes a line `EDGE_STATUS_TTL_H` hours after its outcome, so the delete comes at most one sweep interval later.
A status file of an older release has no `ended`: the sweep reads its post once, and a line that left `waiting` takes its `edit_at` as the outcome.

### D4. The sweep touches only what the edge recorded
The sweep walks `status/` and nothing else: it never lists a channel.
Before the delete it reads the post: it must be written by the *edge account*, carry `<prefix>_admin_status` and name the *request card* of the file; a post that does not, or is already gone, drops the file and is not deleted.
The delete is an ordinary `DELETE /posts/{id}` of the *edge*'s own post, not `permanent`, so the server's `EnableAPIPostDeletion` does not matter.
A failed delete keeps the file for the next pass; each pass writes one log line with the count and the first error, so a server that refuses for a day writes a line per pass, not per post.
The *journal* gets no line: the outcome it recorded is the audit, and the status line was a copy of it.

### D5. Every number is a setting
`EDGE_STATUS_TTL_H` is hours, 24 by default, 0 keeps the lines forever; `EDGE_CARD_KEEP_MIN` is minutes, 15 by default, values under 15 read as 15; `EDGE_AGENTS_EVERY_H` is hours, 6 by default, 0 publishes only after *bot* actions.
A value that is not a non-negative number takes the default, with a log line naming the setting, as `EDGE_INVITE_SWEEP_S` does (`src/aimost_admin/executor.py:2667-2681`).

### D6. The edge keeps the directory
`EDGE_AGENTS_CHANNEL` is a channel id, as `EDGE_ADMIN_LOG_CHANNEL` is; empty — the default — means the *edge* publishes no directory, so no server gets one in a channel it did not choose.
The directory lists the *bots* of that channel's team: its active members with `is_bot`, from `GET /users?in_team=<team id>&active=true` page by page, as the client reads them today (`src/aimost/agents.py:26-36`), with each *bot*'s description.
The *bot owners* come from `GET /bots` page by page (`user_id` → `owner_id`), which lists every *bot* of the server and says nothing of teams.
**Whose.** "Whose" is `@<login>` of the *[bot owner](../../../../docs/glossary.md#bot-owner)* (`owner_id`), read from the server.
It is "shared" when `owner_id` is the *edge account* or the *bot*'s login is in `EDGE_AGENTS_SHARED`, and the *bots* in `EDGE_AGENTS_SERVICE` are listed apart as service *bots*, as `BOT_SERVICE` lists them on a client.
**When.** The *edge* publishes after the result of an executed `bot-create`, `bot-enable`, `bot-delete`, `bot-rename` or `bot-prefix-rename`, and of their rollbacks, with result `done` or `partial`; and on the sweep, when its last publication is `EDGE_AGENTS_EVERY_H` hours old, which catches a description changed in a profile and a *bot* made outside the *edge*.
A failed publication is a log line and is tried again on the next sweep; it never changes the result of the action.
**One post.** A directory is a pinned post with the mark written by the *edge account* or by a *bot*; a person's marked post is not one, and nothing touches it.
The *edge*'s directory is the newest pinned post of the channel with the mark `<prefix>_agents` written by the *edge account*; it is edited in place, and an unchanged text writes nothing.
Without one, the *edge* posts and pins it; then it deletes every older marked post of its own and unpins every other pinned post of the channel with the mark written by a *bot*, with a *journal* line per post naming its id, its author and what was done.
It does not delete another account's post: a deletion of someone else's post is an *[admin action](../../../../docs/glossary.md#admin-action)* that a *[confirmer](../../../../docs/glossary.md#confirmer)* presses, and `/post delete` takes the unpinned copy that way.
The text is what the profiles already show every member of the team, so the *edge* has no private-text check; `PRIVATE_GUARD` stays a client's check.

### D7. A client's publication is a fallback that never doubles
`aimost agents publish` takes the channel from `--channel`, else from the connection's `AGENTS_CHANNEL`; without both it refuses with exit code 2 and the hint to name one.
It looks among the channel's pinned posts for the mark, whoever wrote it.
A directory of the *edge account* there is refused with exit code 2: "the *edge* keeps the directory in ~<channel>".
A directory of another account is refused with exit code 2, naming that account; only the client's own is edited, and without any it creates one.
`aimost agents table` and the client's publication keep the "Whose" of `BOT_OWNERS`: a role's *bot* cannot read the `owner_id` of other *bots*.
A directory pinned earlier in `town-square` stays: this change moves no post, and the *edge* removes a copy only in the channel it keeps.

## Risks
- A *bridge* that is down longer than `EDGE_CARD_KEEP_MIN` when a ❌ or an answer is pressed may find the *card* deleted when it comes back; the session then never hears the press.
  Deleting a *card* takes a *confirmer*'s ✅ on the request, so it is a person's choice, and the default keeps a *card* for the whole life of its confirmation.
- `aimost bot add --wait` that polls a line deleted by a person after its outcome gets 404 and exits 3, "the request stands"; the outcome is in the *bot*'s direct message and in the log channel.
- The *edge* unpins the marked copies other *bots* pinned in its channel; a *bot* whose session publishes there again is refused by its own client (D7), so the copies are not pinned again.
