## ADDED Requirements

### Requirement: Bot posts expire by their term or by a 🗑️
The *[edge](../../../../../docs/glossary.md#edge)*'s *[expiry pass](../../../../../docs/glossary.md#expiry-pass)* SHALL delete a post of a *[bot](../../../../../docs/glossary.md#bot)* owned by a person when its term has ended, or when a 🗑️ of someone who may has stood its grace.
A *bot* owned by a person is a live *bot* whose `owner_id` is a user id; a plugin's *bot* and the *[edge account](../../../../../docs/glossary.md#edge-account)* are not.
The delete SHALL be an ordinary delete with the *edge account*'s rights, not `permanent`.

**The term.** The term SHALL come from the first of:
- the post's own `<prefix>_expires_at` (ms), written by `aimost post --expire`;
- the rule of the post's channel for its *[post kind](../../../../../docs/glossary.md#post-kind)* (`<prefix>_post_kind`, none read as `discussion`), counted from the post's creation;
- the rule of `EDGE_POST_RULES_DEFAULT` for that kind, where the channel has no rule of it.

A rule `off` SHALL mean no term; a post with no term SHALL stay.

**The countdown.** On every post with a term the pass SHALL keep two reactions of the *edge account*: ⏳ (`hourglass_flowing_sand`) and a keycap digit of the whole days left (`zero` … `nine`), taking an old digit off and putting the new one.
In the last day the digit SHALL be `zero`; at ten days or more only ⏳ SHALL stand.
Where the *edge account* is not a member of the channel, the pass SHALL put no reaction there, and its report SHALL name the channel.

**♾️ and 🗑️.** A reaction counts only from the *bot*'s *[bot owner](../../../../../docs/glossary.md#bot-owner)*, the *[edge owner](../../../../../docs/glossary.md#edge-owner)* or a login listed in `EDGE_POST_TRASHERS`; any other SHALL be ignored and named in the report.
- ♾️ (`infinity`) SHALL keep the post for good: the pass SHALL take its countdown off and never delete it by its term.
- 🗑️ (`wastebasket`) SHALL delete the post at the first pass after it has stood `EDGE_POST_TRASH_GRACE_MIN` minutes (720 by default), term or not; taken off before, it deletes nothing.

**Never deleted.** The pass SHALL NOT delete, and SHALL take its countdown off:
- a post of a person, of a plugin's *bot* or of the *edge account*;
- a pinned post;
- a root whose thread has a reply by anyone but the root's own *bot* and the *edge account*.

The pass SHALL NOT read the admin log channel at all.

**The trace.** Every deletion SHALL be a *[journal](../../../../../docs/glossary.md#journal)* line with the post's id, its *bot*, its channel, the source of its term and its whole text.
Every pass SHALL write one *journal* line and one *edge* log line with the counts deleted, failed, countdowns changed, waiting, kept and ignored.
The report of a pass SHALL count the deletions of the last `EDGE_POST_SCAN_DAYS` days from the *journal*.

#### Scenario: a merge request announcement counts down and goes
- **WHEN** a channel has the rule `mr 5d`, a *bot* owned by ann posts with `--kind mr`, and the pass runs a minute later, two days later, four days later and five days later
- **THEN** the post shows ⏳ 4️⃣, then ⏳ 2️⃣, then ⏳ 0️⃣, and then it is gone; a *journal* line holds its text and the source "rule mr 5d"
Test: `tests/test_post_expiry.py` (Rules.test_a_rule_counts_down_and_deletes_at_its_term, Rules.test_ten_days_or_more_is_the_hourglass_alone) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: the post's own term and no term
- **WHEN** a post carries `--expire 1h` in a channel whose rule for its kind is 10 days, and another post of the same *bot* has no kind and no term
- **THEN** the first goes after an hour with the source `--expire`; the second stays and carries no reaction
Test: `tests/test_post_expiry.py` (Rules.test_own_expiry_is_stronger_than_a_rule, Rules.test_no_term_stays_untouched, Rules.test_a_rule_off_overrides_the_edge_default) — NEW

#### Scenario: ♾️ keeps a post
- **WHEN** the *bot owner* puts ♾️ on a post with ⏳ 1️⃣
- **THEN** the next pass takes the ⏳ and the digit off, and the post stays after its term
Test: `tests/test_post_expiry.py` (Reactions.test_infinity_keeps_the_post_and_takes_the_countdown_off) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: 🗑️ after its grace, and from whom
- **WHEN** the *edge owner* puts 🗑️ on a *bot*'s post, and carol, who is neither its *bot owner* nor listed, puts 🗑️ on another
- **THEN** the first goes at the first pass 720 minutes later, not before; the second stays and the report names carol's reaction as ignored
Test: `tests/test_post_expiry.py` (Reactions.test_trash_goes_after_its_grace, Reactions.test_the_grace_is_a_setting, Reactions.test_who_may_mark) — NEW

#### Scenario: what the pass never takes
- **WHEN** a person's post, a post of the *edge account*, a plugin's post, a pinned *bot* post, a *bot*'s root with a reply by carol and a post in the admin log channel all carry 🗑️ and a term that ended
- **THEN** none is deleted, and the report names each reason; a root whose replies are only by its own *bot* and the *edge account* goes with them
Test: `tests/test_post_expiry.py` (Never.test_what_the_pass_never_takes, Never.test_a_root_with_replies_of_its_own_bot_and_the_edge_goes) — NEW

### Requirement: The expiry pass is switched off by default and runs on a schedule
The pass SHALL run only while `EDGE_POST_EXPIRE` is `on`; blank or `off` SHALL keep it off, and any other value SHALL read as off with a log line naming the setting.
With the switch off, the sweep SHALL read no channel and put no reaction, and `/post expire --now` SHALL be refused.
The first sweep after a pass made while the switch was on SHALL only take the *edge account*'s countdowns off, once, and record that.

**A channel switched off.** In a channel switched off by `/post expire channel off` the pass SHALL delete nothing and SHALL take its countdowns off; its rules SHALL be kept for when it is switched on again.

**The schedule.** The sweep SHALL run the pass once every `EDGE_POST_EXPIRE_EVERY_H` hours (24 by default; 0 — only on demand), counted from the time of the last pass the *edge* wrote to its state, so a restart does not run it again.
On the first start, and when the switch has just gone on, the first pass SHALL come one period later.

**How far back.** The pass SHALL read the posts of each channel created in the last `EDGE_POST_SCAN_DAYS` days (30 by default).
A *bot* in no channel SHALL be read as having none, although the server answers its channel list with a body that is not JSON.
Each number SHALL be a non-negative number of the setting, blank taking the default and anything else the default with a log line naming the setting.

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
- **THEN** the post stays and loses its countdown; switched on again, the next pass deletes it
Test: `tests/test_post_expiry.py` (Switches.test_a_channel_switched_off) — NEW

#### Scenario: once a day, counted on disk
- **WHEN** the sweep runs at the start, 23 hours later, after a restart 24 hours later and once more an hour after that
- **THEN** only the pass 24 hours after the start runs; with `EDGE_POST_EXPIRE_EVERY_H=0` none runs; a post older than `EDGE_POST_SCAN_DAYS` is not read
Test: `tests/test_post_expiry.py` (Schedule.test_once_every_period_counted_on_disk, Schedule.test_zero_runs_only_on_demand, Never.test_posts_older_than_the_scan_are_not_read, Never.test_a_bot_in_no_channel_does_not_stop_the_pass) — NEW

### Requirement: An admin purges the posts marked 🗑️ in a channel
`/post purge` SHALL list on a *[card](../../../../../docs/glossary.md#card)* the posts of the channel where it was typed that carry a 🗑️ by anyone, people's posts included, with no grace; the asker's ✅ SHALL delete exactly the posts listed.
It SHALL work whatever `EDGE_POST_EXPIRE` says.
The posts read SHALL be those created in the last `EDGE_POST_SCAN_DAYS` days; at most 100 SHALL be listed, the *card* saying how many more there are.

**The *card*.** The *edge account* SHALL post the *card* in the channel, in the thread where the command was typed, with `<prefix>_purge` {channel, fingerprint, nonce, asker, end of the window}.
It SHALL list each post with its author, its first line and who put the 🗑️, and then the posts not taken with the reason.
Its buttons SHALL be signed with `EDGE_ADMIN_SECRET`; the fingerprint SHALL be the sha256 of the channel and of each listed post's id, last edit and the people who put a 🗑️ on it.

**Never taken.** The purge SHALL NOT take:
- a pinned post;
- a root whose thread has a reply by a person other than the root's author;
- a post of the *edge account*.

The admin log channel and direct and group messages SHALL be refused before any *card*.

**The press.** A press SHALL count only on that *card*, by its asker, within 15 minutes, once, while the asker is still a system admin or the *edge owner*.
At the press the *edge* SHALL read the channel again: a list with another fingerprint SHALL be refused and nothing deleted.
A press after the window, a ❌ or a refused list SHALL delete the *card* and nothing else.

**The trace.** Every deleted post SHALL be a *journal* line with its id, author, who put the 🗑️ and its whole text; the purge SHALL write one line into the admin log channel, "@<asker> purged N post(s) in ~<channel>".
The *card* SHALL be deleted after the press; a *card* nobody pressed SHALL be deleted by the sweep once its window has passed.
`/post delete` SHALL refuse a purge *card* while it waits for a press and take it after its window.

#### Scenario: a system admin clears a channel
- **WHEN** in `~news` bob's post carries carol's 🗑️ and a *bot*'s post carries bob's, and root, a system admin, types `/post purge` and presses ✅
- **THEN** both posts are gone, the *card* is gone, the *journal* holds both texts and the admin log channel says "@root purged 2 post(s) in ~news"; an unmarked post stays
Test: `tests/test_post_expiry.py` (Purge.test_the_card_lists_and_the_press_deletes_exactly_those, Purge.test_declined) — NEW, `tests/test_admin_it.py` (PostExpiry.test_purge_on_a_real_server) — NEW

#### Scenario: what the purge never takes
- **WHEN** a pinned post, bob's root with carol's reply and a post of the *edge account* carry 🗑️, and so do bob's root with bob's own reply and a root with a *bot*'s reply
- **THEN** the *card* names the first three as not taken and the press leaves them; the last two go with their replies
Test: `tests/test_post_expiry.py` (Purge.test_what_is_never_taken, Purge.test_where_it_is_refused_and_nothing_to_do) — NEW

#### Scenario: the list changed after the card
- **WHEN** someone puts a 🗑️ on another post between the *card* and the press
- **THEN** the press is refused as a changed list, nothing is deleted, the *card* is gone
Test: `tests/test_post_expiry.py` (Purge.test_the_list_changed_after_the_card) — NEW

#### Scenario: someone else presses, or too late, or twice
- **WHEN** ann presses root's *card*, or root presses it 16 minutes later, or a second time
- **THEN** each press is refused and nothing is deleted; the late press deletes the *card*; an unpressed *card* goes with the sweep after its window
Test: `tests/test_post_expiry.py` (Purge.test_only_the_asker_presses_once_within_the_window, Purge.test_a_second_press_is_refused, Purge.test_an_unpressed_card_goes_with_the_sweep, Purge.test_post_delete_takes_a_finished_card_only) — NEW
