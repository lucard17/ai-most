# Bot posts that do not pile up in the chat: `bot-post-ttl`

Prototype branch `proto/bot-post-ttl` (from `proto/bot-onboarding`, with `main` merged in for tool-posts-hygiene) —
draft code, no spec deltas and no tests yet.

## In plain words

A bot's post can say when it should go, and a person can mark a bot's post with 🗑️.
Once a day the edge deletes what is due and writes down each deletion.
People's posts and pinned posts are never touched.

Example: a role posts "CI is green on the branch" with `--expire 1d`; the next day the line is gone.
A person puts 🗑️ on a bot's stale announcement; if the 🗑️ is still there 12 hours later, the next pass deletes it.
Someone who does not own that bot puts 🗑️ on it — nothing happens.

## Why

Status lines, announcements and one-off reports of bots stay in channels forever and bury the conversation.
tool-posts-hygiene cleans the edge's own posts only; the bots' posts have no way out except a person's `/post delete`
behind a confirmer's card, which is too heavy for routine clutter.

## What changes

- **An expiry at posting.**
  `aimost post --expire <30m|36h|1d> "<text>"` writes `<prefix>_expires_at` (ms) into the post's props, and into every
  part of a long post.
  A plain post only — not `--ask`, `--pin`, `--edit`; a question keeps its own `--ttl <hours>`, which is the question's life, not the post's.
- **🗑️ marks a bot post.**
  It counts when put by the bot's owner (`owner_id` on the server), the edge owner, or a login in `EDGE_POST_TRASHERS`.
  It must still stand at the pass and be at least `EDGE_POST_TRASH_GRACE_MIN` minutes old (720 by default), so a
  mistaken 🗑️ is taken back by removing it.
  Anyone else's 🗑️ is ignored, and the dry run says so.
- **One pass.**
  The edge's sweep runs it every `EDGE_POST_EXPIRE_EVERY_H` hours (24; 0 — only on demand), counted from the last pass
  on disk so a restart does not run it again.
  It reads the channels of the bots owned by people, `EDGE_POST_SCAN_D` days back (30), and deletes with the edge
  account's rights, as tool-posts-hygiene deletes a status line (not permanent).
- **Never deleted:**
  - a person's post, and the edge account's own post (its hygiene keeps those);
  - a pinned post;
  - a post of the admin log channel;
  - a root whose thread has a reply by a person — the server deletes a root together with its replies.
- **Dry run and the pass on demand.**
  `/post expire --dry-run` lists what would go now, what is not yet due, which 🗑️ do not count and what is never
  deleted, each with its reason; nothing is deleted.
  `/post expire --now` runs the pass.
  Both — the edge owner and the admin confirmers only, since the list shows posts of channels the caller may not be in.
- **A trace.**
  Every deletion is a journal line with the post's text; each pass is one journal line and one edge log line with the
  counts; the report shows the deletions of the last 7 days.

## Open questions for the owner

1. **Defaults by kind.** The prototype has none: a post goes only with `--expire` or 🗑️.
   Which kinds should get an expiry by themselves, and for how long — a status line (1 day?), an MR announcement (until
   merged plus a few days?), a report?
2. **Who may 🗑️.** The bot's owner, the edge owner and a list. Should a channel admin count too?
3. **Grace period.** 12 hours by default. Shorter, longer, or none for the edge owner?
4. **A bot's thread.** A root whose replies are all by bots goes with them, even when a reply has no expiry. Keep, or
   skip such a root?
5. **Where the report goes.** The pass by the sweep writes only the log and the journal. Should it also post one line
   into the admin log channel?
6. **Scale.** The pass reads every bot channel back 30 days each night. Fine for a small server; on a big one the
   bridge could tell the edge about each post with an expiry instead. Needed now?

## Out of scope

- The edge's own posts: tool-posts-hygiene keeps them.
- Deleting a person's post: `/post delete`, behind a confirmer.
