## ADDED Requirements

### Requirement: `/merge` allows one merge request to a role
`/merge <ref> [<role>]` SHALL be a `session` command, open to the *[owner](../../../../../docs/glossary.md#owner)*, the role's *[co-owners](../../../../../docs/glossary.md#co-owner)* and its *[confirmers](../../../../../docs/glossary.md#confirmer)*.
`<ref>` SHALL be `<repo>!<N>` or `<repo>#<N>`, the two forms naming the same merge request.
Without `<role>` the role SHALL be the one whose *[bot](../../../../../docs/glossary.md#bot)* asked in the thread where the command is typed (the thread's root is that *bot*'s post or a *[card](../../../../../docs/glossary.md#card)* it requested); outside such a thread a command without `<role>` SHALL be answered with the usage and write nothing.

When the *[bridge](../../../../../docs/glossary.md#bridge)* takes the command post, it SHALL write the role's confirmation mark — `merges` the one merge request, no `commands`, its record the command post — and put one `answer` event into the role's inbox.
The event SHALL name the merge request and the caller, and say to merge it with `AIMOST_CONFIRM=<id>`.

**Refused, nothing written:**
- a caller who is not the *owner*, a *co-owner* or a *confirmer* of the role;
- a `<ref>` that is not of either form, or a merge request that is merged or closed;
- a command post older than 15 minutes when the *bridge* takes it.

#### Scenario: the owner allows a merge in the session's thread
- **WHEN** in the thread where the *bot* of `ai-most` asked "merge #230?", the *owner* types `/merge ai-most#230`
- **THEN** `ai-most` gets one `answer` event saying "merge ai-most#230 allowed by @<*owner*'s login> with /merge — run it with `AIMOST_CONFIRM=<id>`", and `AIMOST_CONFIRM=<id> gh pr merge 230 -R o/ai-most` passes the guard once
Test: NEW — `tests/test_link.py` (MergeCommand.test_the_owner_allows_one_merge)

#### Scenario: a colleague types /merge
- **WHEN** a person who is not the *owner*, a *co-owner* or a *confirmer* of `ai-most` types `/merge ai-most#230 ai-most`
- **THEN** refused; no mark and no event
Test: NEW — `tests/test_link.py` (MergeCommand.test_a_colleague_is_refused)

#### Scenario: no role and no thread
- **WHEN** the *owner* types `/merge ai-most#230` in a channel, outside any thread of a role's *bot*
- **THEN** the usage line, naming `<role>`; nothing written
Test: NEW — `tests/test_commands.py` (Merge.test_a_command_without_a_role_outside_a_thread)
