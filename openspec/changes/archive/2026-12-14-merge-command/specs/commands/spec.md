## ADDED Requirements

### Requirement: `/merge` allows one merge request to a role
`/merge <ref> [<role>]` SHALL be a `bridge` command: its handler on the *[owner](../../../../../../docs/glossary.md#owner)*'s *[bridge](../../../../../../docs/glossary.md#bridge)* writes a confirmation mark, not an inbox `command` event.
`<ref>` SHALL be `<repo>!<N>` or `<repo>#<N>`, the two forms naming the same merge request.

**Which role.** With `<role>` the *[edge](../../../../../../docs/glossary.md#edge)* SHALL address the command post to a *[bot](../../../../../../docs/glossary.md#bot)* of that role the caller may confirm for: one the caller owns, or one whose *bridge* names the caller among the role's *confirmers* in its heartbeat.
The caller's own *bot* of the role SHALL come first, since a heartbeat is the *bot*'s own word; in a thread where another's *bot* of that role asked, a caller it does not list SHALL be refused.
A caller who may confirm for no *bot* of the role SHALL be refused at once.

Without `<role>` the *edge* SHALL take the *bot* that asked where the command is typed, in this order, and address the post to it — never to the caller's freshest *bot*:
- the thread root's *bot*: its post, or a *[card](../../../../../../docs/glossary.md#card)* it requested;
- else the one role *bot* that posted in the thread, a *card*'s requester included; two or more name none;
- else, in a direct message between the caller and a *bot*, that *bot*.

When none is found, or the chat server cannot be read, a command without `<role>` SHALL be answered with the usage and write nothing.

**What the *bridge* does.** When it takes the command post, it SHALL check that the caller is the *owner*, a *[co-owner](../../../../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../../../../docs/glossary.md#confirmer)* of the role and that the merge request is open.
It SHALL then write the role's confirmation mark — `merges` the one merge request, no `commands`, its record the command post — and put one `answer` event into the role's inbox, naming the merge request and the caller and saying to merge it with `AIMOST_CONFIRM=<id>`.

**Refusals, nothing written:**
- by the *edge* at once, in the answer only the caller sees: a `<ref>` of neither form, no role and no *bot* found as above, or a named role with no *bot* the caller may confirm for;
- by the *bridge*, in the thread of the command post: a caller who is not the *owner*, a *co-owner* or a *confirmer* of the role, or a merge request that is merged or closed;
- a command post older than 15 minutes when the *bridge* takes it, also in the thread; a `/merge` MUST NOT take the "still needed?"
  path of an old command — a merge needs a fresh word.

#### Scenario: the owner allows a merge in the session's thread
- **WHEN** in the thread where the *bot* of `ai-most` asked "merge #230?", the *owner* types `/merge ai-most#230`
- **THEN** `ai-most` gets one `answer` event saying "merge ai-most#230 allowed by @<*owner*'s login> with /merge — run it with `AIMOST_CONFIRM=<id>`", and `AIMOST_CONFIRM=<id> gh pr merge 230 -R o/ai-most` passes the guard once
Test: NEW — `tests/test_link.py` (MergeCommand.test_the_owner_allows_one_merge)

#### Scenario: a colleague types /merge
- **WHEN** a person who is not the *owner*, a *co-owner* or a *confirmer* of `ai-most` types `/merge ai-most#230` in the thread where its *bot* asked
- **THEN** refused by the *bridge* in the command post's thread; no mark and no event
- **AND** `/merge ai-most#230 ai-most` from the same person is refused by the *edge* at once, and no command post is written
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
