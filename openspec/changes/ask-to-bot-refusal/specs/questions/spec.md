## ADDED Requirements

### Requirement: A bot addressee is refused — a bot is asked in its thread

An addressee of `--ask` that the server flags as a *[bot](../../../../../docs/glossary.md#bot)* MUST be refused with exit code 6 and nothing posted: buttons are pressed by a person, so a *[card](../../../../../docs/glossary.md#card)* to a *bot* would hang unanswered.
The hint SHALL say how a *bot* or a role is asked: mention `@<login>` in the thread, or `aimost inbox put <role>` when the link state's handles files map the *bot*'s login to a role (the connection's own `<conn>.handles.json` first).
The hint SHALL end by saying a *card* `--ask` is for people, and SHALL keep the *bot*'s person as `--to <owner-login>` when the server names one.

#### Scenario: a session asks a role bot with a card
- **WHEN** a session runs `aimost post --ask` with `--to l17-mp-harness`, the login of a *bot*, and the link state maps it to the role `mp-harness`
- **THEN** exit code 6 and nothing is posted; the hint names `@l17-mp-harness`, a mention in the thread, `aimost inbox put mp-harness`, its person as `--to <login>`, and that a *card* `--ask` is for people
Test: `tests/test_textcheck.py` (Logins.test_a_bot_addressee_is_refused_with_the_thread_hint, Logins.test_the_login_case_does_not_matter, Logins.test_a_bot_and_a_person_together_refuse_only_the_bot, Logins.test_a_bot_without_a_person_has_no_person_hint), `tests/test_post.py` (Asks.test_bot_addressee_and_non_member)

#### Scenario: the role of a bot is unknown or in another connection's handles file
- **WHEN** no handles file maps the *bot*'s login to a role, or only another connection's file does, or the file is unreadable
- **THEN** exit code 6; the hint still says to mention the *bot* in the thread, adds `aimost inbox put <role>` when any handles file knows the role, and omits it otherwise
Test: `tests/test_textcheck.py` (Logins.test_a_bot_without_a_known_role_omits_the_inbox, Logins.test_a_bot_of_another_connection_finds_its_role, Logins.test_a_broken_handles_file_does_not_break_the_refusal)

#### Scenario: a person as addressee passes
- **WHEN** the addressee of `--to` is a person, not a *bot*
- **THEN** the addressee check passes
Test: `tests/test_textcheck.py` (Logins.test_a_person_addressee_passes)
