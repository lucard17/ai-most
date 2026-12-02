# Tasks — personal Telegram mentions

## 1. The edge accepts a signed mention and pairs a chat
- [x] Observer handoff: `POST /telegram/mention` with `user`, `channel`, `post`, `ts`, `signature`; reject a bad
      id/type/time window (400) and a bad HMAC (403), dedup by `(user, post)`, enqueue only for a linked subscriber.
- [x] Pairing: `/telegram connect` mints a one-time `t.me/<bot>?start=<code>` (five minutes, single use), the poll
      worker accepts `/start <code>` in a private chat, `status`/`disconnect` report and unlink.
- [x] Startup `check`: a half-configured set (any of TOKEN/BOT/SITE without the full https set + ≥32-char SECRET)
      stops the edge; unset stays off; secret-only staging starts normally.
- Verify: `python3 -m unittest tests.test_telegram_mentions -v` (TelegramMentions: signed handoff, pairing link
  expiry/reuse/disconnect, startup refusal) — green on the shipped code.

## 2. Delivery re-checks access and survives restarts
- [x] Outbox persists across restarts; on send, re-check the user is alive and human, still a channel member, the
      post lives in that channel, and the chat is still linked; send a generic notice + `_redirect/pl/<post>` only.
- [x] Backoff on transient Telegram errors honouring `retry_after` (capped); a 403 (recipient blocked the bot)
      unlinks the chat and drains its pending rows.
- [ ] Verify on a live Mattermost + Telegram test server with two subscribers, both directions of unsubscription.
- Verify: `python3 -m unittest tests.test_telegram_mentions -v` (revoked membership at delivery, retry/dedup,
  poll-cursor wraparound). The live two-subscriber run is the open item and blocks close-out.

## 3. Command registry print mode names a real team id
- [x] `aimost commands register` without `--create` resolves the team id when `AIMOST_MM_TOKEN` + a url are set and
      says on stderr when the printed value is only the team name.
- Verify: `python3 -m unittest tests.test_commands -v` (RegisterCli).
