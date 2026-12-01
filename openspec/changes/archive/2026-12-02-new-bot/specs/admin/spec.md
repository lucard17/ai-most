## MODIFIED Requirements

### Requirement: Role bots through the edge
Without an admin token, `aimost bot add` SHALL ask for `bot-create` (owner — `--owner` or the connection's `OWNER`) or, with
`--enable`, for `bot-enable`; for a person's bot (`--owner`) nobody issues a token — they take it with `/bot-token`, put it
into the token file (0600) and run `aimost bot add <role> --admit`. `--enable --owner` SHALL be refused. With `--wait`
the same command SHALL, after posting the request, poll the edge's confirmation post until the edge marks it executed or refused
(`--timeout`, default the confirmation window); on an executed own `bot-create` it SHALL claim the held token, write the
token file (0600), admit the role to `SESSIONS`, restart the bridge and answer with the checked bot's login; on a refusal
or an expiry nothing is written. Without `--wait` the command SHALL post the request and exit as before.

#### Scenario: the role's bot is disabled
- **WHEN** `aimost bot add <role> --enable` and the confirmer presses
- **THEN** its live tokens are revoked first, the bot is enabled; then `/bot-token` and `--admit`

#### Scenario: one command end to end
- **WHEN** `aimost bot add janitor --desc "…" --wait`, the confirmer presses ✅, and the requester claims
- **THEN** the token file exists 0600, the role is in `SESSIONS`, the bridge restarted, the token answers `/users/me`
Test: `tests/test_admin.py` (Flow.test_bot_create_and_enable, Requester.test_bot_add_without_an_admin_token_asks,
Requester.test_wait_claims_and_self_configures, Requester.test_wait_expired_writes_nothing), `tests/test_botadmin.py`

## ADDED Requirements

### Requirement: A confirmed self-create holds its token for the requester once
After a confirmed `bot-create` that creates a new bot whose owner is the request's origin (a self-request; not `--owner`),
the edge SHALL issue the bot's token and hold it once for the requester in its own state (0600): the value SHALL appear in
no journal line and in no chat post. The holder SHALL be delivered only by the `/admin claim` command, only to the bot that
sent that request post, only once, and only within the confirmation window; a second claim, a foreign caller or a late one
SHALL be refused with a journal line naming the request, never the value. When the window passes unclaimed the held token
SHALL be revoked and removed; `/bot-token` stays the person's way afterwards.

#### Scenario: the requester claims its token
- **WHEN** a `bot-create` request from the `admin` bot was confirmed and that bot calls `/admin claim <request post id>`
- **THEN** the command response (visible to that caller only) carries the token once; a second claim is refused

#### Scenario: a person cannot claim
- **WHEN** a human types the claim command, or the caller is not the requester's bot
- **THEN** a refusal in the response text; the token stays held, no post appears

#### Scenario: nobody claims in time
- **WHEN** the confirmation window passes after a confirmed create with no claim
- **THEN** the held token is revoked and removed; a later claim says "expired", `/bot-token` still works
Test: `tests/test_admin.py` (Claim.test_held_once_for_the_requester, Claim.test_claim_once_and_author)
