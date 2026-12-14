## ADDED Requirements

### Requirement: Bot posts expire by their term or by a 🗑️
The *[edge](../../../../../../docs/glossary.md#edge)*'s *[expiry pass](../../../../../../docs/glossary.md#expiry-pass)* SHALL delete a post of a *[bot](../../../../../../docs/glossary.md#bot)* owned by a person when its term has ended, or when a 🗑️ of someone who may has stood its grace.
A *bot* owned by a person is a live *bot* whose `owner_id` is a user id; a plugin's *bot* and the *[edge account](../../../../../../docs/glossary.md#edge-account)* are not.
The delete SHALL be an ordinary delete with the *edge account*'s rights, not `permanent`.

**Where the pass looks.** The pass SHALL read only the public and private channels the *bots* are in; it SHALL NOT read a direct or group message, nor the admin log channel.
In a channel whose member the *edge account* is not, the pass SHALL delete nothing and put no reaction, and its report SHALL name the channel with a ⚠️ line.

**The term.** The term SHALL come from the first of:
- the post's own `<prefix>_expires_at` (ms), written by `aimost post --expire`;
- the rule of the post's channel for its *[post kind](../../../../../../docs/glossary.md#post-kind)* (`<prefix>_post_kind`, none read as `discussion`);
- the rule of `EDGE_POST_RULES_DEFAULT` for that kind, where the channel has no rule of it.

A rule `off` SHALL mean no term; a post with no term SHALL stay.

**A rule never reaches back.** The *edge* SHALL keep with each channel rule the time it was set, and with each default rule the time the *edge* first saw it.
A term by a rule SHALL count from the later of the post's creation and that time, so a new or shortened rule never takes a post that was already overdue under it.

**The countdown.** On every post with a term the pass SHALL keep two reactions of the *edge account*: ⏳ (`hourglass_flowing_sand`) and a keycap digit of the whole days left (`zero` … `nine`), taking an old digit off and putting the new one.
In the last day, and past the term, the digit SHALL be `zero`; at ten days or more only ⏳ SHALL stand.
A term SHALL delete a post only when the post already carries the *edge account*'s ⏳ and 0️⃣ from an earlier pass: a post the pass sees past its term without them — for the first time, or under a shortened rule — SHALL get ⏳ 0️⃣ and go at the next pass.

**♾️ and 🗑️.** A reaction counts only from the *bot*'s *[bot owner](../../../../../../docs/glossary.md#bot-owner)*, the *[edge owner](../../../../../../docs/glossary.md#edge-owner)* or a user id listed in `EDGE_POST_TRASHERS` (comma-separated, as `EDGE_ADMIN_CONFIRMERS`); any other SHALL be ignored and named in the report.
- ♾️ (`infinity`) SHALL keep the post for good: the pass SHALL take its countdown off and never delete it.
- 🗑️ (`wastebasket`) SHALL delete the post at the first pass after it has stood `EDGE_POST_TRASH_GRACE_MIN` minutes (720 by default), term or not; taken off before, it deletes nothing.
- ♾️ and 🗑️ on the same post SHALL keep it: ♾️ wins.

**Never deleted.** The pass SHALL NOT delete, and SHALL take its countdown off:
- a post of a person, of a plugin's *bot* or of the *edge account*;
- a pinned post;
- a root whose thread has a reply by anyone but the root's own *bot* and the *edge account*.

**Read again before the delete.** Right before each delete the pass SHALL read the post, its reactions and, for a root, its thread again.
A post that has been pinned, got a ♾️ that counts or a reply by anyone else, or lost the 🗑️ it was to go by SHALL NOT be deleted; the report SHALL list it under "Skipped: changed" with the reason.

**The trace.** Every deletion SHALL be a *[journal](../../../../../../docs/glossary.md#journal)* line with the post's id, its *bot*, its channel, the source of its term, its whole text and, for a root, the id, author and whole text of every thread reply the server deletes with it.
Every pass SHALL write one *journal* line and one *edge* log line with the counts deleted, failed, skipped, countdowns changed, waiting, kept and ignored.
The report of a pass SHALL count the deletions of the last `EDGE_POST_SCAN_DAYS` days from the *journal*.

#### Scenario: a merge request announcement counts down and goes
- **WHEN** a channel has the rule `mr 5d`, a *bot* owned by ann posts with `--kind mr`, and the pass runs a minute later, two days later, four days later and five days later
- **THEN** the post shows ⏳ 4️⃣, then ⏳ 2️⃣, then ⏳ 0️⃣, and then it is gone; a *journal* line holds its text and the source "rule mr 5d"
Test: `tests/test_post_expiry.py` (Rules.test_a_rule_counts_down_and_deletes_at_its_term, Rules.test_ten_days_or_more_is_the_hourglass_alone) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: the post's own term and no term
- **WHEN** a post carries `--expire 1h` in a channel whose rule for its kind is 10 days, the pass marked it within that hour, and another post of the same *bot* has no kind and no term
- **THEN** the first goes at the first pass after that hour, with the source `--expire`; the second stays and carries no reaction
Test: `tests/test_post_expiry.py` (Rules.test_own_expiry_is_stronger_than_a_rule, Rules.test_no_term_stays_untouched, Rules.test_a_rule_off_overrides_the_edge_default) — NEW

#### Scenario: a rule set over old posts
- **WHEN** a *bot*'s announcement is ten days old and a channel admin sets `mr 3d` now
- **THEN** the next pass shows ⏳ 2️⃣ on it and deletes nothing; the post goes three days after the rule was set
Test: `tests/test_post_expiry.py` (Rules.test_a_rule_never_reaches_back) — NEW

#### Scenario: at least one pass with ⏳ 0️⃣
- **WHEN** the pass first sees a post whose own term ended a day ago, or a post with ⏳ alone or ⏳ 7️⃣ whose rule was shortened from `mr 10d` to `mr 1h` two hours ago
- **THEN** it puts ⏳ 0️⃣ and deletes nothing; the next pass deletes it
Test: `tests/test_post_expiry.py` (Rules.test_a_term_deletes_only_after_a_pass_with_the_hourglass, Rules.test_a_shortened_rule_shows_zero_for_one_pass_first) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: ♾️ keeps a post
- **WHEN** the *bot owner* puts ♾️ on a post with ⏳ 1️⃣, and on another post that also carries a 🗑️ past its grace
- **THEN** the next pass takes the ⏳ and the digit off the first, and both posts stay
Test: `tests/test_post_expiry.py` (Reactions.test_infinity_keeps_the_post_and_takes_the_countdown_off, Reactions.test_infinity_wins_over_the_wastebasket) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: 🗑️ after its grace, and from whom
- **WHEN** the *edge owner* puts 🗑️ on a *bot*'s post, and carol, who is neither its *bot owner* nor listed, puts 🗑️ on another
- **THEN** the first goes at the first pass 720 minutes later, not before; the second stays and the report names carol's reaction as ignored
Test: `tests/test_post_expiry.py` (Reactions.test_trash_goes_after_its_grace, Reactions.test_the_grace_is_a_setting, Reactions.test_who_may_mark) — NEW

#### Scenario: what the pass never takes
- **WHEN** a person's post, a post of the *edge account*, a plugin's post, a pinned *bot* post and a *bot*'s root with a reply by carol carry 🗑️ and a term that ended, and so do a *bot*'s posts in the admin log channel and in a group message
- **THEN** none is deleted; the report names the reason for each of the first five and does not mention the last two, which the pass never reads; a root whose replies are only by its own *bot* and the *edge account* goes with them, and the *journal* line holds the replies' texts
Test: `tests/test_post_expiry.py` (Never.test_what_the_pass_never_takes, Never.test_a_root_with_replies_of_its_own_bot_and_the_edge_goes) — NEW

#### Scenario: a channel the edge account is not in
- **WHEN** a *bot*'s post past its term and with a 🗑️ past its grace lies in a channel without the *edge account*
- **THEN** it stays, and the report says with a ⚠️ that nothing is counted down or deleted there
Test: `tests/test_post_expiry.py` (Never.test_not_a_member_nothing_goes) — NEW

#### Scenario: something changed after the scan
- **WHEN** between the pass's reading and its delete the post gets a ♾️, is pinned, gets carol's reply, or loses the 🗑️ it was to go by
- **THEN** it is not deleted and the report lists it under "Skipped: changed" with the reason
Test: `tests/test_post_expiry.py` (Recheck.test_infinity_after_the_scan, Recheck.test_pinned_after_the_scan, Recheck.test_a_reply_after_the_scan, Recheck.test_the_wastebasket_taken_off) — NEW

### Requirement: The expiry pass is switched off by default and runs on a schedule
The pass SHALL run only while `EDGE_POST_EXPIRE` is `on`; blank or `off` SHALL keep it off, and any other value SHALL read as off with a log line naming the setting.
With the switch off, the sweep SHALL read no channel and put no reaction, and `/post expire --now` SHALL be refused.
When the switch is off and the last pass was made with it on, the next sweep SHALL make one pass that only takes the *edge account*'s countdowns off, and record it; later sweeps SHALL read nothing.

**A channel switched off.** In a channel switched off by `/post expire channel off` the pass SHALL delete nothing and SHALL take its countdowns off; its rules SHALL be kept for when it is switched on again.

**The schedule.** The sweep SHALL run the pass once every `EDGE_POST_EXPIRE_EVERY_H` hours (24 by default; 0 — only on demand), counted from the time of the last pass the *edge* wrote to its state, so a restart does not run it again.
On the first start, and when the switch has just gone on, the first pass SHALL come one period later.
Only one pass SHALL run at a time: a sweep that finds a pass running SHALL skip, and `/post expire` SHALL answer that one is running.

**How far back.** The pass SHALL read the posts of each channel created in the last `EDGE_POST_SCAN_DAYS` days (30 by default), at most `EDGE_POST_SCAN_PAGES` pages of 200 posts (50 by default), each post once.
A channel cut short by the page limit SHALL be named in the report with a ⚠️ line.
A *bot* in no channel SHALL be read as having none, although the server answers its channel list with a body that is not JSON.
Each number SHALL be a non-negative number of the setting, blank taking the default and anything else the default with a log line naming the setting.

**A channel that fails.** An error of the server on one channel SHALL be a ⚠️ line of the report naming the channel, and the pass SHALL go on with the others.
A pass that cannot start, because the server's list of *bots* or the *edge owner* cannot be read, SHALL do nothing and be reported with a ⚠️ line.
In both cases the pass SHALL record its time, with what it could not read, so the sweep waits a full period before the next.

#### Scenario: a server that never switched it on
- **WHEN** `EDGE_POST_EXPIRE` is not set and a *bot*'s post carries a term that ended
- **THEN** the post stays, no reaction is put and the sweep reads no channel; `EDGE_POST_EXPIRE=yes` reads as off with a log line
Test: `tests/test_post_expiry.py` (Switches.test_off_by_default_no_pass_no_reactions, Switches.test_a_value_that_is_neither_is_off_with_a_line) — NEW

#### Scenario: switched off after a pass
- **WHEN** a pass left ⏳ 1️⃣ on a post and the operator sets `EDGE_POST_EXPIRE=off`
- **THEN** the next sweep takes the ⏳ and the digit off and deletes nothing; the sweeps after it read no channel
Test: `tests/test_post_expiry.py` (Switches.test_switching_off_takes_the_countdowns_off_once) — NEW

#### Scenario: a channel switched off
- **WHEN** a channel is switched off and a post there has a term that ended and a 🗑️ of its *bot owner*
- **THEN** the post stays and loses its countdown; switched on again, the next pass deletes it by its 🗑️
Test: `tests/test_post_expiry.py` (Switches.test_a_channel_switched_off) — NEW

#### Scenario: once a day, counted on disk
- **WHEN** the sweep runs at the start, 23 hours later, after a restart 24 hours later, an hour after that and 48 hours after the start, over a post whose term ends a minute after the start
- **THEN** the pass 24 hours after the start puts ⏳ 0️⃣ and the pass 48 hours after deletes the post; with `EDGE_POST_EXPIRE_EVERY_H=0` none runs; a post older than `EDGE_POST_SCAN_DAYS` is not read
Test: `tests/test_post_expiry.py` (Schedule.test_once_every_period_counted_on_disk, Schedule.test_zero_runs_only_on_demand, Never.test_posts_older_than_the_scan_are_not_read, Never.test_a_bot_in_no_channel_does_not_stop_the_pass) — NEW

#### Scenario: one channel fails, a long channel, two passes at once
- **WHEN** reading one channel's posts answers 500, another channel has more posts than `EDGE_POST_SCAN_PAGES` pages, and a sweep comes while `--now` runs
- **THEN** the report names the first as not read and the second as cut short, the posts of the other channels go as usual and the pass's time is recorded with the failed channel; the sweep runs no second pass
Test: `tests/test_post_expiry.py` (Never.test_a_channel_that_fails_is_a_line_and_the_pass_goes_on, Never.test_the_page_limit_is_a_setting_and_said, Recheck.test_one_pass_at_a_time, Rules.test_a_pass_that_cannot_start_is_recorded) — NEW

### Requirement: An admin purges the posts marked 🗑️ in a channel
`/post purge` SHALL list on a *[card](../../../../../../docs/glossary.md#card)* the posts of the channel where it was typed that carry a 🗑️ by anyone, people's posts included, with no grace; the asker's ✅ SHALL delete exactly the posts listed.
It SHALL work whatever `EDGE_POST_EXPIRE` says.
The posts read SHALL be those created in the last `EDGE_POST_SCAN_DAYS` days; at most `EDGE_POST_PURGE_MAX` (100 by default) SHALL be listed, the *card* saying how many more there are.

**The *card*.** The *edge account* SHALL post the *card* in the channel, in the thread where the command was typed, with `<prefix>_purge` {channel, fingerprint, nonce, asker, end of the window}.
It SHALL list each post with its author, its first line and who put the 🗑️, and then the posts not taken with the reason; it SHALL name its window in minutes from the confirmation window the *edge* uses.
Its buttons SHALL be signed with `EDGE_ADMIN_SECRET`.
The fingerprint SHALL be the sha256 of the channel and, for each listed post, its id, its last edit, the people who put a 🗑️ on it and the id and last update of each reply in its thread.

**Never taken.** The purge SHALL NOT take:
- a pinned post;
- a root whose thread has a reply by a person other than the root's author;
- a post of the *edge account*.

The admin log channel and direct and group messages SHALL be refused before any *card*.

**The press.** A press SHALL count only on that *card*, by its asker, within the confirmation window (15 minutes), once, while the asker is still a system admin or the *edge owner*.
At the press the *edge* SHALL read the channel again: a list with another fingerprint SHALL be refused and nothing deleted.
Right before each delete it SHALL read the post, its reactions and its thread again: a post since pinned, without a 🗑️, or with a new reply by a person other than its author SHALL NOT be deleted and SHALL be a *journal* line "skipped: changed".
A press after the window, a ❌ or a refused list SHALL delete the *card* and nothing else.

**The trace.** Every deleted post SHALL be a *journal* line with its id, author, who put the 🗑️, its whole text and the id, author and whole text of every thread reply the server deletes with it.
The purge SHALL write one line into the admin log channel, "@<asker> purged N post(s) in ~<channel>", with the number skipped when there is one.
The *card* SHALL be deleted after the press; a *card* nobody pressed SHALL be deleted by the sweep once its window has passed.
`/post delete` SHALL refuse a purge *card* while it waits for a press and take it after its window.

#### Scenario: a system admin clears a channel
- **WHEN** in `~news` bob's post carries carol's 🗑️ and a *bot*'s post carries bob's, and root, a system admin, types `/post purge` and presses ✅
- **THEN** both posts are gone, the *card* is gone, the *journal* holds both texts and the admin log channel says "@root purged 2 post(s) in ~news"; an unmarked post stays
Test: `tests/test_post_expiry.py` (Purge.test_the_card_lists_and_the_press_deletes_exactly_those, Purge.test_declined, PurgeChecks.test_the_limit_and_the_window_come_from_settings) — NEW, `tests/test_admin_it.py` (PostExpiry.test_purge_on_a_real_server) — NEW

#### Scenario: what the purge never takes
- **WHEN** a pinned post, bob's root with carol's reply and a post of the *edge account* carry 🗑️, and so do bob's root with bob's own reply and a root with a *bot*'s reply
- **THEN** the *card* names the first three as not taken and the press leaves them; the last two go with their replies, whose texts are in the *journal*
Test: `tests/test_post_expiry.py` (Purge.test_what_is_never_taken, Purge.test_where_it_is_refused_and_nothing_to_do, PurgeChecks.test_the_replies_taken_with_a_root_are_in_the_journal) — NEW

#### Scenario: the list changed after the card
- **WHEN** someone puts a 🗑️ on another post, or a reply appears in a listed root's thread, between the *card* and the press
- **THEN** the press is refused as a changed list, nothing is deleted, the *card* is gone
Test: `tests/test_post_expiry.py` (Purge.test_the_list_changed_after_the_card, PurgeChecks.test_a_reply_after_the_card_changes_the_list) — NEW

#### Scenario: a post changed right before its delete
- **WHEN** a listed post loses its 🗑️ after the press read the channel and before its delete
- **THEN** that post stays with a *journal* line "skipped: changed", the others go, and the answer says one was skipped
Test: `tests/test_post_expiry.py` (PurgeChecks.test_each_post_is_read_again_before_its_delete) — NEW

#### Scenario: someone else presses, or too late, or twice
- **WHEN** ann presses root's *card*, or root presses it 16 minutes later, or a second time
- **THEN** each press is refused and nothing is deleted; the late press deletes the *card*; an unpressed *card* goes with the sweep after its window
Test: `tests/test_post_expiry.py` (Purge.test_only_the_asker_presses_once_within_the_window, Purge.test_a_second_press_is_refused, Purge.test_an_unpressed_card_goes_with_the_sweep, Purge.test_post_delete_takes_a_finished_card_only) — NEW
