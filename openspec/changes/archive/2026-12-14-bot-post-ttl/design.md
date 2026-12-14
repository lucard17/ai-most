# Design: bot posts that do not pile up in the chat

## Decisions

### D1. The pass reads the channels every `EDGE_POST_EXPIRE_EVERY_H` hours, in the edge's sweep
The *[edge](../../../../docs/glossary.md#edge)* already runs a sweep every `EDGE_INVITE_SWEEP_S` seconds; the *[expiry pass](../../../../docs/glossary.md#expiry-pass)* is one more step of it, due once every `EDGE_POST_EXPIRE_EVERY_H` hours counted from the last pass written to its state, so a restart does not run it again.
The pass reads the channels of every *[bot](../../../../docs/glossary.md#bot)* a person owns (`GET /users/{id}/channels`), `EDGE_POST_SCAN_DAYS` back, and the thread of each root it might delete.
The *[bridge](../../../../docs/glossary.md#bridge)* telling the *edge* which posts carry a term would spare the reading, but it needs a new channel between them and covers no post a *bot* wrote before.
The first pass after a start comes one period later, so a fresh *edge* never deletes at once.
Mattermost 12.1 answers the channel list of a *bot* in no channel with status 200 and a body that is not JSON (`[` followed by an error object); the pass reads that as no channel, so one such *bot* does not stop it.

### D2. The term comes from the post or from its channel's rule
A post's own `--expire` is stronger than a rule, because the *bot* knows best how long its own notice matters.
A rule is per channel and per *[post kind](../../../../docs/glossary.md#post-kind)*, because the same status line is noise in one channel and the record in another; the *edge* keeps the rules in its state, not in channel props a *bot* could change.
`EDGE_POST_RULES_DEFAULT` lets an operator set a server-wide default; it is empty, so nothing goes until someone chose it.

### D3. Reactions carry the countdown, the keep and the delete
A person reads the term where the post is: ⏳ and a keycap digit of the whole days left, renewed by each pass.
A person cannot take off the *edge*'s reaction, so keeping is a reaction of their own, ♾️; 📌 is not used, because it reads as the chat's own pin.
🗑️ asks for a deletion; it must still stand when the pass comes and be `EDGE_POST_TRASH_GRACE_MIN` minutes old, so a slip of the hand is undone by taking the reaction off.
Only the *[bot owner](../../../../docs/glossary.md#bot-owner)*, the *[edge owner](../../../../docs/glossary.md#edge-owner)* and the user ids of `EDGE_POST_TRASHERS` count — ids, as `EDGE_ADMIN_CONFIRMERS`, so a renamed login changes nothing; anyone else's reaction is named in the dry run as ignored.
♾️ and 🗑️ together keep the post: keeping is the safer of the two.

### D4. A thread with another author's reply stays
The server deletes a root together with its replies.
The pass deletes a root only when every reply is by its own *bot* or the *[edge account](../../../../docs/glossary.md#edge-account)* — the parts of a long post and the *edge*'s notes — so it never takes anyone else's words with it.
A reply is a post of its own: another *bot*'s reply in such a thread goes by that *bot*'s own term.

### D5. Off by default, and off cleanly
`EDGE_POST_EXPIRE` is off until an operator switches it on; with it off the sweep reads nothing, and `/post expire --now` is refused while the dry run still shows what a pass would do.
A switch that goes off after passes left countdowns would leave stale ⏳ on many posts: the first sweep after it takes them off, once, and records that.
A channel switched off with `/post expire channel off` keeps its rules; the pass takes its countdowns off there and deletes nothing in it.

### D6. The purge is the asker's own card in the channel
`/post purge` is an explicit admin act, so it needs no grace and no switch, and it takes people's posts too: the system admin sees the list before pressing.
The *[card](../../../../docs/glossary.md#card)* goes where the command was typed and is pressed by the asker only, within the 15 minutes of every confirmation, once; it is signed with `EDGE_ADMIN_SECRET` like a *[request card](../../../../docs/glossary.md#request-card)*.
At the press the *edge* reads the channel again and refuses when the list's fingerprint changed — a 🗑️ added or taken off, a post edited, a reply written or edited in a listed thread — so ✅ deletes exactly what the asker saw.
The *card* is deleted after the press, and by the sweep when nobody pressed; the trace is the *[journal](../../../../docs/glossary.md#journal)* with each post's text and one line in the admin log channel.
"A person's reply" means a reply by a person other than the root's author: their own replies go with their own post.

### D7. Read again before each delete, and keep the replies' texts
Between the reading and a delete minutes can pass in a big channel; both the pass and the purge read each post, its reactions and its thread again right before its delete and skip it with "skipped: changed" when its reason to go no longer holds.
The server deletes a root with its replies, so the *journal* line of a root keeps the texts of those replies too.

### D8. A rule never reaches back, and a term needs one pass with ⏳
A rule keeps the time it was set, a default the time the *edge* first saw it, and a term by a rule counts from the later of that and the post's creation: a new rule never sweeps away a channel's history at once.
A term deletes a post only when it already carries the *edge*'s ⏳ 0️⃣, so everyone has seen the last day of the countdown for at least one pass, a shortened rule included; where the *edge account* is not a member, no ⏳ can stand, and nothing goes there.

### D9. A pass on demand runs apart from the request
The *edge* serves one request at a time, and a pass reads every *bot* channel; `/post expire --now` and `--dry-run` start the pass in a thread of its own, answer "Started" and post the report into the caller's direct message with the *edge account*, as the *edge* already tells a person of a confirmed *bot*.
One lock keeps the sweep's pass and a pass on demand from running together; an error on one channel is a line of the report, and the pass is recorded even then, so the sweep does not repeat a full pass every few minutes.

### D10. Deleting is an ordinary delete with the edge's rights
Both the pass and the purge delete as the *edge account* without `permanent`, so the server keeps its own record and no `EnableAPIPostDeletion` is needed; the text of each post is in the *journal* in any case.

### D11. Time is the clock, not a setting
The prototype had `EDGE_POST_DAY_S` to shorten a day on a stand; the release drops it, and the tests inject the clock the executor already reads (`Admin.clock`).
