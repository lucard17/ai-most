## MODIFIED Requirements

### Requirement: `/post delete` is an edge command that forms an admin request
`/post delete <post> [<post>…] "<why>"` SHALL be an `edge` *[command kind](../../../../../../docs/glossary.md#command-kind)* of the *[trigger](../../../../../../docs/glossary.md#trigger)* `post`, open to `owner` and `person`, whose handler forms a `posts-delete` *[admin action](../../../../../../docs/glossary.md#admin-action)* request itself.
The *[origin](../../../../../../docs/glossary.md#origin)* SHALL be the user the callback carried, and the answer to the caller says "recorded", the request's post id and that a *[confirmer](../../../../../../docs/glossary.md#confirmer)* has 15 minutes.
`/post help` and `/post delete help` SHALL show the usage and say who may ask.

**The arguments.** A `<post>` SHALL be a permalink of a post of this server (`…/<team>/pl/<post id>`) or a bare post id; the same post named twice SHALL count once; at most 100 posts.
The last argument SHALL be the reason, in quotes, and SHALL NOT be empty.
A command without a reason, without a post, with more than 100 posts, or with a link to another server SHALL be answered with the usage line and record nothing.

**Who may ask.** The asker SHALL be a member of the channel of every named post.

**A request post left behind.** For a request post in a *[bot](../../../../../../docs/glossary.md#bot)*'s direct message with the *[edge account](../../../../../../docs/glossary.md#edge-account)* (admin spec, "posts-delete takes a finished request post in a *bot*'s direct message with the *edge*") the asker SHALL instead be that *bot*'s *[bot owner](../../../../../../docs/glossary.md#bot-owner)* or the *[edge owner](../../../../../../docs/glossary.md#edge-owner)*.

**Who is answered alike.** A post that does not exist, or whose channel the asker is not a member of, SHALL be refused with the same answer, "post <n> is not found or not visible to you", which names its position in the command and nothing of its content, and record nothing.
A caller who is a *bot* SHALL be refused; a caller whom the `posts-delete` entry of `EDGE_ADMIN_ORIGINS` does not name SHALL be answered that deleting posts is not open to them.
Without the admin plugin the command SHALL answer that deleting posts is not set up on this server.

**What the executor refuses.** A well-formed command the executor refuses SHALL be answered with the reason and leave a `refused` journal line of the asker:
- a post in a direct or group message, except a finished request post in a *bot*'s direct message with the *edge account*;
- a post of the log channel;
- a post of the *[edge](../../../../../../docs/glossary.md#edge)* that is not finished (admin spec, "posts-delete takes the *edge*'s finished posts");
- post deletion through the API switched off on the server.

#### Scenario: an admin asks to delete two posts
- **WHEN** alice, named for `posts-delete` in `EDGE_ADMIN_ORIGINS` and a member of `it-ops`, types `/post delete https://chat.example.org/it/pl/<a> <b> "a password pasted by mistake"`, both posts being in `it-ops`
- **THEN** an ephemeral "recorded — request <id>", a *[request card](../../../../../../docs/glossary.md#request-card)* in the log channel naming alice as the asker and listing both posts with their authors, marked **irreversible**, and nothing deleted yet; after a *confirmer*'s ✅ both posts are gone and the *request card* says "done 2 of 2"
Test: `tests/test_commands.py` (PostDelete.test_the_command_forms_the_request), `tests/test_admin_it.py` (PostDelete.test_deletion_on_a_real_server)

#### Scenario: a post the asker cannot read
- **WHEN** alice names a post of a private channel alice is not a member of, or an id that does not exist
- **THEN** "post 1 is not found or not visible to you", the same words in both cases, no request recorded
Test: `tests/test_commands.py` (PostDelete.test_an_unreadable_post_is_not_described)

#### Scenario: a malformed command
- **WHEN** a caller types `/post delete <id>` with no reason, or `/post delete "why"` with no post, or 101 posts, or a link of another server
- **THEN** the usage line, no request recorded
Test: `tests/test_commands.py` (PostDelete.test_usage)

#### Scenario: a caller the list does not name, or a bot
- **WHEN** bob, not named for `posts-delete`, types a well-formed command, or a *bot* calls it through the slash command endpoint
- **THEN** bob is answered that deleting posts is not open to them, the *bot* that a request comes from a person; no *request card*
Test: `tests/test_commands.py` (PostDelete.test_who_may_ask)

#### Scenario: a request post its bridge left behind
- **WHEN** bob names a served *card* request of his *bot* `bob-ops`, an hour old, in its direct message with the *edge account*, which bob is not a member of
- **THEN** "recorded — request <id>", and after a *confirmer*'s ✅ the post is gone; alice naming the same post gets "post 1 is not found or not visible to you"
Test: `tests/test_commands.py` (PostDelete.test_a_request_post_in_a_bot_dm, PostDelete.test_a_request_post_of_another_owners_bot) — NEW

#### Scenario: a live card of the edge
- **WHEN** alice names a confirmation *[card](../../../../../../docs/glossary.md#card)* of the *edge* whose buttons still wait for a press
- **THEN** "refused" with the reason naming the *card* as one that still waits, a `refused` journal line of alice, no *request card*
Test: `tests/test_commands.py` (PostDelete.test_a_live_card_is_refused) — NEW
