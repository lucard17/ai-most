## ADDED Requirements

### Requirement: A `/merge` command post confirms that one merge
A confirmation mark written for `/merge` SHALL count only through its command post on the chat server, re-read when the guard spends it.
- The post's author SHALL be the *[edge account](../../../../../../docs/glossary.md#edge-account)*, its signature valid, its caller allowed for the role, and its age at most 15 minutes by the server's time.
- Its `<ref>` SHALL be the mark's only merge request, and the mark SHALL name no `commands`.

The mark SHALL cover only a merge of that merge request, once; any other command under it MUST be refused, as for a confirmation without `commands`.
A mark naming a command post that does not exist, was written by anyone but the *edge account*, or names another merge request MUST be refused as not attested.

#### Scenario: a session widens its mark
- **WHEN** a session edits its `/merge` mark so that `merges` names two merge requests, and runs the merge of the second
- **THEN** refused as not attested: the command post names one
Test: NEW — `tests/test_confirm.py` (MergeCommand.test_a_widened_mark_is_not_attested)

#### Scenario: a deploy under a /merge mark
- **WHEN** a session runs a deploy command with the `AIMOST_CONFIRM=<id>` of a `/merge` mark
- **THEN** refused: the mark covers no command
Test: NEW — `tests/test_hooks.py` (ConfirmGuard.test_a_merge_command_mark_covers_no_command)
