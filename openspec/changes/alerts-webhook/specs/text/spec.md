## MODIFIED Requirements

### Requirement: A post names its kind and its own expiry
`aimost post --kind status|mr|report|discussion` SHALL write the *[post kind](../../../../../docs/glossary.md#post-kind)* into the post's props as `<prefix>_post_kind`; a post without it is a discussion.
`aimost post --expire <duration>` (`30m`, `36h`, `3d`; above zero) SHALL write `<prefix>_expires_at`, the time of posting plus the duration in ms, which the *[edge](../../../../../docs/glossary.md#edge)*'s *[expiry pass](../../../../../docs/glossary.md#expiry-pass)* reads before any rule of the channel.
A long text posted in parts SHALL carry both props on every part.
The `alerts` plugin writes the same two props on its alert lines (`report`, three days by default); the *expiry pass* reads them the same way.

**Refusals.** Both flags SHALL be for a plain post only: with `--ask`, `--pin`, `--edit`, `--cancel` or `--conclude` the command SHALL exit with an error and post nothing.
A kind outside the four, or a duration that is not one, SHALL be refused the same way, naming what is accepted.

#### Scenario: a merge request announcement
- **WHEN** a role runs `aimost post --kind mr --expire 2h "MR is ready"`
- **THEN** the post carries `<prefix>_post_kind` = `mr` and `<prefix>_expires_at` two hours after the posting
Test: `tests/test_post_expiry.py` (PostFlags.test_kind_and_expire_write_props) — NEW, `tests/test_post.py` (Basics.test_kind_and_expire_go_into_the_props) — NEW; the `alerts` lines: `tests/test_alerts.py` (Route.test_a_firing_alert_goes_to_the_thread_of_its_topic_once)

#### Scenario: a flag where it does not apply
- **WHEN** a role runs `aimost post --kind chat "x"`, `--expire soon`, `--expire 0d`, `--expire 1d --ask …` or `--kind mr --pin …`
- **THEN** each exits with an error and nothing is posted
Test: `tests/test_post_expiry.py` (PostFlags.test_refusals) — NEW
