## ADDED Requirements

### Requirement: `/merge` allows one merge request to a role
`/merge <ref> [<role>]` SHALL be a `bridge` command: its handler on the *[owner](../../../../../docs/glossary.md#owner)*'s *[bridge](../../../../../docs/glossary.md#bridge)* writes a confirmation mark, not an inbox `command` event.
`<ref>` SHALL be `<repo>!<N>` or `<repo>#<N>`, the two forms naming the same merge request.

**Which role.** With `<role>` the *[edge](../../../../../docs/glossary.md#edge)* SHALL address the command post to that role's *[bot](../../../../../docs/glossary.md#bot)*.
Without it the role SHALL be the one whose *bot* asked in the thread where the command is typed (the thread's root is that *bot*'s post or a *[card](../../../../../docs/glossary.md#card)* it requested), and the *edge* SHALL address the post to that *bot* — never to the caller's freshest *bot*.
Outside such a thread a command without `<role>` SHALL be answered with the usage and write nothing.

**What the *bridge* does.** When it takes the command post, it SHALL check that the caller is the *owner*, a *[co-owner](../../../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../../../docs/glossary.md#confirmer)* of the role and that the merge request is open.
It SHALL then write the role's confirmation mark — `merges` the one merge request, no `commands`, its record the command post — and put one `answer` event into the role's inbox, naming the merge request and the caller and saying to merge it with `AIMOST_CONFIRM=<id>`.

**Refusals, nothing written:**
- by the *edge* at once, in the answer only the caller sees: a `<ref>` of neither form, or no role and no thread;
- by the *bridge*, in the thread of the command post: a caller who is not the *owner*, a *co-owner* or a *confirmer* of the role, or a merge request that is merged or closed;
- a command post older than 15 minutes when the *bridge* takes it, also in the thread; a `/merge` MUST NOT take the "still needed?"
  path of an old command — a merge needs a fresh word.

#### Scenario: the owner allows a merge in the session's thread
- **WHEN** in the thread where the *bot* of `ai-most` asked "merge #230?", the *owner* types `/merge ai-most#230`
- **THEN** `ai-most` gets one `answer` event saying "merge ai-most#230 allowed by @<*owner*'s login> with /merge — run it with `AIMOST_CONFIRM=<id>`", and `AIMOST_CONFIRM=<id> gh pr merge 230 -R o/ai-most` passes the guard once
Test: NEW — `tests/test_link.py` (MergeCommand.test_the_owner_allows_one_merge)

#### Scenario: a colleague types /merge
- **WHEN** a person who is not the *owner*, a *co-owner* or a *confirmer* of `ai-most` types `/merge ai-most#230 ai-most`
- **THEN** refused by the *bridge* in the command post's thread; no mark and no event
Test: NEW — `tests/test_link.py` (MergeCommand.test_a_colleague_is_refused)

#### Scenario: an old /merge
- **WHEN** the *bridge* was offline, and takes a `/merge` command post 20 minutes old
- **THEN** refused in the thread, "a /merge older than 15 minutes — type it again"; no "still needed?"
  buttons, no mark
Test: NEW — `tests/test_link.py` (MergeCommand.test_an_old_merge_is_refused_without_buttons)

#### Scenario: no role and no thread
- **WHEN** the *owner* types `/merge ai-most#230` in a channel, outside any thread of a role's *bot*
- **THEN** the usage line, naming `<role>`; nothing written
Test: NEW — `tests/test_commands.py` (Merge.test_a_command_without_a_role_outside_a_thread)
