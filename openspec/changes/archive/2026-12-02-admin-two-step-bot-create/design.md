# Design

**Why two steps, not a human token.** A human admin token on the edge would outlive every other safeguard (the plugin
could do anything that person can); the two-step path uses the same `manage_system` right the rest of the plugin needs,
and Mattermost itself builds bots this way (`mattermost user convert`). Verified against v12.1.0 sources: `createUser`
has no `IsBot` gate (the admin branch `CreateUserAsAdmin`), `convertUserToBot` and `deleteUser` require
`manage_system` and check nothing about the caller being a bot.

**The throwaway account.** `POST /users` demands a valid e-mail and honours the password policy; the account lives
seconds. Password: `secrets.token_urlsafe(24)` plus a complex suffix, generated in `execute`, never written to the
backup or the journal. E-mail: `<login>@bots.<host of ServiceSettings.SiteURL>`, fallback `bots.invalid`; it goes into
`plan["data"]`, so the fingerprint covers it and the confirmation post shows it. `disable_welcome_email: true` — a
welcome mail must not go to a fake address; bots cannot log in anyway (`createBot`'s sibling login path refuses
`IsBot`).

**Fingerprint stability.** `plan()` recomputes the mail on the press (a second dry run) from `GET /config` — the same
answer, so the fingerprint does not drift. A failure of that GET falls back to `bots.invalid` — the press would then
refuse on fingerprint, which is the safe direction.

**Rollback shape.** The undo file gets `{"user": <id>}` until the conversion succeeds, then `{"bot": <id>}`.
`rollback_plan` picks the matching form; `execute_rollback` deletes the user (soft delete — the name stays reserved,
same as a disabled bot) or disables the bot.

**Startup check as a plugin extension.** `check()` is core and knows no plugins. `Registrar.startup(fn)` appends to
`edge.STARTUP_CHECKS` (enabled-anywhere, like `edge_route`); `check()` runs them after its own checks — `serve` and
`aimost edge check` both go through it. The admin plugin registers `GET /config`: 403 means the token cannot do the
job; the edge refuses to start with that sentence.

**Expired press.** The TTL refusal exists but is invisible outside the presser's screen. On the TTL branch, before the
refusal, `expire_confirm()` re-reads the confirmation post, appends "⌛ …" and drops `attachments` (the buttons); the
generic refusal handler keeps the journal line. If Mattermost did not deliver the press at all (client-side), nothing
server-side can answer — the acceptance test checks delivery first (journal line for the press).
