# Design — role-without-bot

## Context

`aimost api` resolves the role of the calling session and calls an allowed plugin's route as that role's *[bot](../../../docs/glossary.md#bot)* (`cli_api.py`).
A role admitted by a connection but having no *bot* there is refused at that step, though `ASK_MIRROR_VIA` and `ASK_RELAY_ROLE_<role>` already treat such a role as a normal member of the *[bridge](../../../docs/glossary.md#bridge)*.
`aimost thread` reads with the role's *bot* token too, so a role without a *bot* cannot read a thread either.
The *[owner](../../../docs/glossary.md#owner)* asked for a read gateway: a role without a *bot* should read what is available to it — plugin data, its own threads — without getting a *bot* and without inheriting anyone's rights.
The ai-playbooks side of the same proposal is its change `role-without-bot`: the plugin accepts the assertion, checks that the role is a party to the object, hides secrets and refuses writes.

## Decisions

### D1. A gateway bot of the connection, named by the owner
The connection names the gateway *bot* with the key `API_GATEWAY` (a role whose *bot* token is in the connection's *bots* like any other).
It is neither the relay nor the *[edge](../../../docs/glossary.md#edge)* account nor a role's *bot*, so nothing of theirs is inherited; the chat server gives it the ordinary rights of a *bot* account.
The installation key is the connection key `API_GATEWAY_KEY`, hidden in `aimost connection show` and set only with `--from`.
A connection that names no gateway *bot* or has no key refuses every gateway call before the network.
The same *bot* account and key are named in the settings of each plugin that accepts the assertion; the *bridge* never sends the key itself, only an HMAC of the request.

### D2. Only a session the bridge recorded names a role
`AIMOST_ROLE` is a plain environment variable and an argument is worse; neither names a role for the gateway.
The role of a gateway call is taken from the Claude Code session the process runs in:
- the process carries `CLAUDE_CODE_SESSION_ID`;
- the latest title of that session's transcript is the role (the same lookup `aimost post` uses);
- the role's entry in the session map (`session-map-*.json`, written by the *bridge*'s hooks) holds that session id.

A call that fails any of these is refused before the network (exit 3) and leaves an audit line.
A harness whose *[adapter](../../../docs/glossary.md#adapter)* gives no session id (Codex, `cmd` wakes) cannot use the gateway yet; that is a limit of stage 1, not a hole.

### D3. The owner's read rules: `<config>/api-read`
One rule per line: `<role> <plugin> <path>`; blank lines and lines starting with `#` are ignored.
The plugin id must also be a line of `<config>/api-plugins`, as for any `aimost api` call.
The path is compared with the request path without its query: it matches when equal to the rule's path, or starting with the rule's path followed by `/`; a rule path that ends in `/` matches every path that starts with it.
A malformed line allows nothing and is named by `aimost setup --check`; a missing file allows nothing.
Rules give `GET` only; a write method, with or without a rule, is refused before the network.
The ai-playbooks `GET /api/v1/health` route is objectless (the plugin's *bot* state and the site URL): the *[owner](../../../docs/glossary.md#owner)* may list it like any path, and the assertion opens nothing beyond what the route already shows.

### D4. The assertion is signed by the bridge
The call carries `X-Aimost-Role`, `X-Aimost-Ts` and `X-Aimost-Sig`; the formula and the plugin's acceptance rules are the shared contract in the proposal.
The *bridge* builds the headers at the last moment, over the exact path, query and body it sends, and never prints the key.
Only a call the read rules allowed carries the headers; an ordinary *bot* call carries none.

### D5. Object rules stay with the plugin
The assertion says who calls; what that role may see is the plugin's own decision, checked against its data — for ai-playbooks a role sees a run when it is a party to it (`who:`, `Curator:`, `by:` of a standing agreement, grant role, starter or requester).
An object the role is not a party to answers 404, not 403; secret values stay masked by the plugin as before.
The *bridge* cannot check what it does not hold, so it does not pretend to: its check is the read rules, the identity and the audit.

### D6. Chat reads: a thread of the role's own dialogs
`aimost thread <id>` of a role without a *bot* reads with the gateway *bot* token when the *[dialog database](../../../docs/glossary.md#dialog-database)* holds a `role_dialogs` row for that role, connection and thread; otherwise it refuses before the network.
The *dialog database* records the threads a role took part in, including those its inbox events came from, so the rule reads "a thread the role already knows".
The gateway *bot* has to be a member of the channel for the chat server to answer; the *owner* adds it where botless roles need thread reads.
For a role with its own *bot* nothing changes: it reads with its own token and no assertion.

### D7. One audit line per gateway call
The *bridge* appends a JSON line to `<state>/api-gateway.jsonl` (mode 0600) for every call that reached the gateway code: time, role, session id, connection, method, path, and the status code or the refusal reason.
A refusal before the identity check (no session id, unknown title) is written with the role that was claimed, if any, and the reason.
The plugin logs its side (role, object, decision) in its own log; the shared contract names both.

### D8. Stage 2 is a separate change
Writes with the assertion, marks and run requests, an `actor_role` and `carrier` in the journal, and delivery to a role without a *bot* (how it learns that its step is ready) are stage 2: another change, designed after stage 1 works on the chat side.
*Owner* decisions stay press-only: an asserted role never stands for a person's press.

## Alternatives

- **A *bot* per role.** It solves the read and the write at once, but it is exactly what the proposal separates: a *bot* account per bossless role costs the *owner* admin work and gives each role the posting rights of a *bot*.
- **Reusing the relay or the *edge* *bot*.** Their rights and their signature in chat are not the role's: the relay posts only to the *owner*'s direct message by design, the *edge*'s account is the *owner*'s own voice.
  Mixing a read gateway into them would blur who says what.
- **Copying plugin data to a local file.** It goes stale, needs a writer and doubles the places secrets live.
- **Trusting `AIMOST_ROLE` with a shared token.** Any process under the *owner*'s user could then read as any role; the recorded-session check costs little more and keeps the audit honest.

## Risks

- The check stays inside the *owner*'s user on one machine: a process that knows a live session id and can read that session's transcript could pass for it.
  That is the *owner*'s own trust boundary, not a defence against a hostile local user.
- The gateway *bot* token lives in the connection's *bots* on the *owner*'s machine; a leaked token reads channels the *bot* is a member of.
  The *owner* keeps the *bot* out of channels it does not need.
- The installation key is shared by the *bridge* and every accepting plugin; rotating it means changing both sides and restarting the *bridge*.
- A 60-second window assumes the chat server's clock and the *owner*'s machine stay within it; a larger skew must be fixed by time sync, not by widening the window.
- The read rules are static strings: a plugin that moves a route breaks the rule silently (the plugin answers 404), which the audit shows.
