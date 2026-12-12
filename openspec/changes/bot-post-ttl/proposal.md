# Bot posts that do not pile up in the chat: `bot-post-ttl`

Prototype branch `proto/bot-post-ttl` (from `proto/bot-onboarding`, with `main` merged in for tool-posts-hygiene) —
draft code, no spec deltas and no tests yet. Round 2 follows the owner's decisions of 12 December: rules per channel,
the kind named by the bot, a countdown reaction, ♾️ to keep a post.

## In plain words

A bot says what kind of post it writes: a status line, an MR announcement, a report or a discussion.
A channel's admin sets how long each kind lives in that channel; without a rule a post stays.
The edge puts ⏳ and the days left on each post with a term, and deletes it when the term ends.
Whoever may keep the post puts ♾️ on it, and it stays for good.

Example: in a channel with the rule `mr 5d`, a role posts "MR is ready for review" with `--kind mr`.
The next night the post shows ⏳ 4️⃣, then 3️⃣, and so on; on the sixth night it is gone.
The bot's owner puts ♾️ on the next announcement — its ⏳ disappears and it stays.
A discussion post of the same bot carries no ⏳ and is never touched.

## Why

Status lines, announcements and one-off reports of bots stay in channels forever and bury the conversation.
tool-posts-hygiene cleans the edge's own posts only; the bots' posts have no way out except a person's `/post delete`
behind a confirmer's card, which is too heavy for routine clutter.

## What changes

- **The kind of a post.**
  `aimost post --kind status|mr|report|discussion` writes `<prefix>_post_kind` into the post's props.
  No kind is `discussion`.
- **Rules of a channel.**
  `/post expire rule <kind> <3d|12h|30m|off>` sets in the current channel how long bot posts of that kind live.
  `/post expire rules` shows them, with the edge's defaults (`EDGE_POST_RULES_DEFAULT`, e.g. `status=1d,mr=3d`; empty
  by default).
  A rule is set by the channel's admins (`scheme_admin` of their membership) and the edge owner; anyone else is refused.
  The edge keeps the rules in its state (`post-rules.json`); every change is a journal line.
- **A post's own term.**
  `aimost post --expire <30m|36h|1d>` writes `<prefix>_expires_at` (ms) and is stronger than a rule.
  A plain post only — not `--ask`, `--pin`, `--edit`; a question keeps its own `--ttl <hours>`.
- **The countdown.**
  On each post with a term the edge puts ⏳ and a keycap digit of the whole days left, renewed on every pass: it takes
  the old digit off and puts the new one.
  - under one day left — 0️⃣ (the post goes at one of the next passes);
  - ten days or more — ⏳ alone.

  The edge has to be a member of the channel; where it is not, the pass puts no countdown and its report names the
  channel.
- **♾️ keeps a post for good.**
  A person cannot take off the edge's own reaction, so keeping is a reaction of their own: ♾️ (`:infinity:`, not 📌,
  which reads as the chat's pin).
  It counts from the bot's owner, the edge owner or a login in `EDGE_POST_TRASHERS`; the edge then takes its ⏳ and digit
  off. Anyone else's ♾️ is ignored, and the dry run says so.
- **🗑️ marks a post for deletion**, as in round 1: from the same people; it must still stand at the pass and be
  `EDGE_POST_TRASH_GRACE_MIN` minutes old (720).
- **One pass.**
  The sweep runs it every `EDGE_POST_EXPIRE_EVERY_H` hours (24; 0 — only on demand), counted from the last pass on disk.
  It reads the channels of the bots owned by people, `EDGE_POST_SCAN_D` days back (30), and deletes with the edge
  account's rights (not permanent).
  `EDGE_POST_DAY_S` (86400) is the length of a day for rules and the countdown; a stand sets it to 60 to show a whole
  countdown in minutes.
- **Never deleted:**
  - a person's post, and the edge account's own post;
  - a pinned post;
  - a post of the admin log channel;
  - a root whose thread has a reply by a person — the server deletes a root together with its replies.
- **Dry run and the pass on demand.**
  `/post expire --dry-run` lists each post with the source of its term (`rule mr 5d`, `--expire`, 🗑️) and the days left:
  what would go now, what is not yet due, what ♾️ keeps, which reactions do not count, what is never deleted.
  It deletes nothing and puts no reaction. `/post expire --now` runs the pass.
  Both are for the edge owner and the admin confirmers, since the list shows posts of channels the caller may not be in.
- **A trace.**
  Every deletion is a journal line with the post's text and the source of its term; each pass is one journal line and
  one edge log line with the counts; the report shows the deletions of the last 7 days.

## Open questions for the owner

1. **Defaults by kind.** `EDGE_POST_RULES_DEFAULT` is empty, so nothing goes until a channel admin sets a rule.
   Should the edge ship defaults — a status line 1 day, a report 7 days? An MR announcement "until merged plus N days"
   needs the bridge to know the merge; for now it is a plain number of days.
2. **Reaction noise in big channels.** Every post with a term carries two reactions of the edge, and each pass changes
   one of them, which the chat shows as an edit. Is that acceptable in busy channels, or should the countdown start only
   in the last N days?
3. **Load of the pass.** It reads every bot channel 30 days back each night and the thread of every candidate root.
   Fine for a small server; on a big one the bridge could report posts with a term to the edge instead.
4. **A bot's thread.** A root whose replies are all by bots goes with them, even when a reply has no term. Keep, or skip
   such a root?
5. **Who may keep and delete.** The bot's owner, the edge owner, `EDGE_POST_TRASHERS`. Should a channel admin count too,
   as for the rules?

## Out of scope

- The edge's own posts: tool-posts-hygiene keeps them.
- Deleting a person's post: `/post delete`, behind a confirmer.
