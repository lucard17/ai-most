# Bot posts that do not pile up in the chat: `bot-post-ttl`

## In plain words

A *[bot](../../../../docs/glossary.md#bot)* says what kind of post it writes: a status line, a merge request announcement, a report or a discussion — its *[post kind](../../../../docs/glossary.md#post-kind)*.
A channel's admin sets how long each kind lives in that channel; without a rule a post stays.
The *[edge](../../../../docs/glossary.md#edge)* puts ⏳ and the days left on each post with a term, and its *[expiry pass](../../../../docs/glossary.md#expiry-pass)* deletes the post when the term ends.
Whoever may keep the post puts ♾️ on it, and it stays for good; the same people put 🗑️ on a post they want gone, and it goes after a grace period.
The whole mechanism is off until the *edge*'s admin switches it on, and a channel can be switched off as a whole.
Separately, a system admin types `/post purge` in a channel and, after their own ✅, the posts there that carry a 🗑️ — people's posts too — are deleted at once.

Example: in a channel with the rule `mr 5d`, a role posts "MR is ready for review" with `--kind mr`.
From the next pass the post shows ⏳ 4️⃣, a day later 3️⃣, and so on; the first pass five days after the posting deletes it, and its text stays in the *edge*'s *[journal](../../../../docs/glossary.md#journal)*.
The *[bot owner](../../../../docs/glossary.md#bot-owner)* puts ♾️ on the next announcement: its ⏳ disappears and it stays.
A discussion post of the same *bot* carries no ⏳ and is never touched.

## Why

Status lines, announcements and one-off reports of *bots* stay in channels forever and bury the conversation.
The *edge* cleans only its own posts; the *bots*' posts have no way out but a person's `/post delete` behind a *[confirmer](../../../../docs/glossary.md#confirmer)*'s *[request card](../../../../docs/glossary.md#request-card)*, which is too heavy for routine clutter.
A channel that collected many marked posts has no single action to clear them.

## What changes

- **The kind and the own term of a post.** `aimost post --kind status|mr|report|discussion` writes `<prefix>_post_kind` into the post's props; no kind is a discussion.
  `aimost post --expire <30m|12h|3d>` writes `<prefix>_expires_at`, which is stronger than any rule.
  Both are for a plain post only.
- **The rules of a channel.** `/post expire rule <kind> <duration|off>` sets how long the *bots*' posts of that kind live in the current channel; `/post expire rules` shows them.
  `/post expire channel off|on` switches the channel off as a whole, keeping its rules.
  A channel admin and the *[edge owner](../../../../docs/glossary.md#edge-owner)* set them; `EDGE_POST_RULES_DEFAULT` gives the rules where a channel has none, empty by default.
  A rule never reaches back: it counts from the later of the post's creation and the time it was set.
- **The countdown, ♾️ and 🗑️.** The pass puts ⏳ and a keycap digit of the whole days left on each post with a term and renews them: 0️⃣ in the last day, ⏳ alone at ten days or more.
  A term deletes a post only after it carried ⏳ through at least one pass; where the *[edge account](../../../../docs/glossary.md#edge-account)* is not in the channel, nothing goes.
  ♾️ by the *bot owner*, the *edge owner* or a user id in `EDGE_POST_TRASHERS` keeps the post for good, and the *edge* takes its countdown off; ♾️ wins over 🗑️.
  🗑️ by the same people deletes the post once it has stood `EDGE_POST_TRASH_GRACE_MIN` minutes, 720 by default.
- **What the pass never deletes:** a person's post, the *edge account*'s own post, a pinned post, anything in the admin log channel or in a direct or group message, and a root whose thread has a reply by anyone but its own *bot* and the *edge account*.
  Each post is read again right before its delete; one that changed is skipped.
- **The pass and its switches.** `EDGE_POST_EXPIRE=on` switches the pass on; it is off by default, and the first sweep after it goes off takes the *edge*'s countdowns off.
  The sweep runs the pass every `EDGE_POST_EXPIRE_EVERY_H` hours (24; 0 — only on demand), counted from the last pass on disk, and the pass reads `EDGE_POST_SCAN_DAYS` days back (30).
  `/post expire --dry-run` shows what the pass would do and why, writing nothing; `/post expire --now` runs it; both are for the *edge owner* and the *confirmers*, run apart from the request and send the report to the caller's direct message with the *edge account*.
  Every deletion is a *journal* line with the post's text and the texts of the replies deleted with it, and every pass one *journal* line and one log line with its counts.
- **`/post purge`.** A system admin or the *edge owner* types it in a channel; the *edge* posts a *[card](../../../../docs/glossary.md#card)* there listing every post that carries a 🗑️, with its author, first line and who put the 🗑️, and the posts it will not take.
  The asker's ✅ within 15 minutes deletes exactly the posts listed, if the channel still gives the same list, its threads included; the *card* goes after the press or after its window.
  Each deleted post's text is a *journal* line, and one line goes into the admin log channel.
  It does not depend on `EDGE_POST_EXPIRE`.

## Out of scope

- The *edge*'s own posts are left to its own hygiene and to `/post delete`; neither the pass nor the purge takes them.

## Impact

- Affected specs: `admin` (three requirements added), `commands` (two requirements added), `text` (one requirement added).
- Affected code: `src/aimost/cli_post.py` and `src/aimost/post.py` (`--kind`, `--expire`), `src/aimost/edgecmds.py` (`/post expire`, `/post purge`), `src/aimost_admin/postexpire.py` and `src/aimost_admin/postpurge.py` (new), `src/aimost_admin/executor.py` (the allowed paths, the sweep, the press of a purge *card*, the purge *card* as a post of the *edge*).
- Affected tests: `tests/test_post_expiry.py` (new), `tests/test_commands.py`, `tests/test_admin_it.py`, `tests/test_post.py`, `tests/fakechat.py` (reactions).
- Deployment: a new *edge* release.
  Nothing changes on a server until its operator sets `EDGE_POST_EXPIRE=on`; `/post purge` works at once where the admin plugin is set up.
  The *edge account* has to be a member of a channel for the countdown there; the dry run names the channels where it is not.
  A *[bridge](../../../../docs/glossary.md#bridge)* needs the new release only to write `--kind` and `--expire`.
