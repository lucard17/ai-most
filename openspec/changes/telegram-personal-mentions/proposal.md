# Personal Mattermost mentions over Telegram

## Why

The existing Telegram notify channel delivers the waiting questions of a connection's owner only. A person with no
agent role who is personally mentioned in a channel gets nothing — and away from the keyboard the mention is missed
exactly like a waiting question was before the notify channel existed.

## What changes

- The `telegram` extension gains opt-in personal mentions: `/telegram connect|status|disconnect` callable by a
  `person` at the edge; a one-time pairing link (five minutes, single use) binds the caller's private Telegram chat
  to their Mattermost user. No agent role is required.
- A new edge route `/telegram/mention` accepts HMAC-signed events (recipient, channel, post, timestamp) handed off
  by a Mattermost-side observer. Delivery goes only to a subscribed recipient whose channel access is still valid,
  is re-checked at send time, carries only a generic notice and the post link, and persists through edge restarts in
  an outbox respecting Telegram retry delays.
- A half-configured mention set stops `edge serve` at startup (an entirely unset set stays off; the observer secret
  may be staged first). The observer's own contract lives in the README.

## Impact

- Affected specs: `extensions` (personal mentions, the startup check), `commands` (the register print mode resolves
  the team id).
- Affected code: `src/aimost_telegram/` (`mentions.py`, shared `transport.py`), `src/aimost/edge.py` (edge workers),
  `src/aimost/plugins.py` (`edge_worker`), `src/aimost/cli_commands.py` (print mode), README.
- Tests: `tests/test_telegram_mentions.py` (NEW), `tests/test_commands.py` (Registry, RegisterCli).

## Out of scope

- The Mattermost-side observer is a deployment component, not shipped code: this change specifies the signed handoff
  it must produce (fields, order, secret) and the edge's checks, while the observer itself is installed per README.
