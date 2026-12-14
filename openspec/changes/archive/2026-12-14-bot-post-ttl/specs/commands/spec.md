## ADDED Requirements

### Requirement: `/post expire` sets a channel's rules and runs the pass
`/post expire` SHALL be an `edge` *[command kind](../../../../../../docs/glossary.md#command-kind)* of the *[trigger](../../../../../../docs/glossary.md#trigger)* `post`, open to `owner` and `person`; a *[bot](../../../../../../docs/glossary.md#bot)* SHALL be refused.
Without the admin plugin it SHALL answer that post expiry is not set up on this server.
`/post expire` and `/post expire help` SHALL show the usage.

**The rules and the switch of a channel.** In the channel where it is typed:
- `/post expire rule <kind> <duration|off>` SHALL set how long the *bots*' posts of that *[post kind](../../../../../../docs/glossary.md#post-kind)* live there (`status`, `mr`, `report`, `discussion`; a duration like `30m`, `12h`, `3d`);
- `/post expire channel off|on` SHALL switch the channel off as a whole, or on again, keeping its rules;
- `/post expire rules` SHALL show the rules of each kind with their source (the channel, or `EDGE_POST_RULES_DEFAULT`), whether the channel is off, and whether the *[expiry pass](../../../../../../docs/glossary.md#expiry-pass)* is off on the *[edge](../../../../../../docs/glossary.md#edge)*.

A rule and the switch SHALL be set only by a channel admin (`scheme_admin` of the caller's membership) or the *[edge owner](../../../../../../docs/glossary.md#edge-owner)*; anyone else SHALL be refused and nothing kept.
The *edge* SHALL keep them in its state while the pass is off, and every change SHALL be a *[journal](../../../../../../docs/glossary.md#journal)* line naming who, the channel and what.
Anyone may read the rules.

**The pass on demand.** `/post expire --dry-run` SHALL report what a pass would do now, writing nothing: each post with the source of its term and the days left, what would go, what waits, what ♾️ keeps, which reactions are ignored and what is never deleted.
`/post expire --now` SHALL run the pass; it SHALL be refused while `EDGE_POST_EXPIRE` is off.
Both SHALL run apart from the slash command's request: the command SHALL answer at once that it started, and the report SHALL come as a post into the caller's direct message with the *[edge account](../../../../../../docs/glossary.md#edge-account)*.

**Who may run it.** Both SHALL be open only to the *edge owner* and the *[confirmers](../../../../../../docs/glossary.md#confirmer)*, because the report names posts of channels the caller may not be in.
A command of any other shape SHALL be answered with the usage line and change nothing.

#### Scenario: a channel admin sets a rule
- **WHEN** bob, a channel admin of `~news`, types `/post expire rule mr 3d` there, and carol, not one, types the same
- **THEN** bob gets "Rule set" and the rules with `mr` — goes after 3d, and a *journal* line; carol is refused and nothing changes; carol may read `/post expire rules`
Test: `tests/test_post_expiry.py` (ExpireCommand.test_rules_are_set_by_channel_admins_and_the_edge_owner, ExpireCommand.test_the_channel_switch, ExpireCommand.test_usage) — NEW

#### Scenario: the pass on demand
- **WHEN** bob types `/post expire --now`, then ann, the *edge owner*, types `--dry-run` and `--now`
- **THEN** bob is refused; each of ann's commands answers "Started" at once, the dry run's report in her direct message with the *edge account* deletes nothing, and the pass's report there says "deleted" once the post carried ⏳ from an earlier pass
Test: `tests/test_post_expiry.py` (ExpireCommand.test_the_pass_runs_off_the_request_and_reports_by_dm, ExpireCommand.test_the_command_does_not_wait_for_the_pass, ExpireCommand.test_a_bot_is_refused) — NEW, `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server) — NEW

#### Scenario: the pass is off on the edge
- **WHEN** `EDGE_POST_EXPIRE` is off and ann types `/post expire --now`, `rules` and `rule mr 3d`
- **THEN** `--now` is refused naming the setting, `rules` and the dry run's report say the pass is off, and the rule is kept
Test: `tests/test_post_expiry.py` (ExpireCommand.test_off_on_the_edge) — NEW

### Requirement: `/post purge` is open to system admins and the edge owner
`/post purge` SHALL be an `edge` *command kind* of the *trigger* `post`, typed with no arguments in the channel to purge; it forms the purge of the admin spec, "An admin purges the posts marked 🗑️ in a channel".
The caller SHALL be a system admin of the server (`system_admin` in the caller's roles) or the *edge owner*; anyone else SHALL be answered that a purge is for them, and a *bot* SHALL be refused.
Without the admin plugin it SHALL answer that purging is not set up on this server; `/post purge help` SHALL say what it does and who may.
The answer SHALL say how many posts the *[card](../../../../../../docs/glossary.md#card)* lists and that nothing is deleted until the caller's ✅, or that nothing here carries a 🗑️ that may go.

#### Scenario: who may purge
- **WHEN** bob, neither a system admin nor the *edge owner*, types `/post purge`, and so does a *bot*, and then ann, the *edge owner*
- **THEN** bob and the *bot* are refused with no *card*; ann gets the *card* listing the marked post
Test: `tests/test_post_expiry.py` (Purge.test_who_may_purge) — NEW, `tests/test_admin_it.py` (PostExpiry.test_purge_on_a_real_server) — NEW
