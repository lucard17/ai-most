# Waiting for the owner reaches the phone: a notify channel and a built-in Telegram one

## Why

Questions to the owner and their reminders live in one place today: the pinned "Waiting for you" post and reminder
posts in the owner's direct message (questions spec). Away from the keyboard the owner does not see any of it — and
a question is exactly the event that stops a session.

An evaluated alternative was a Mattermost plugin that dms people over Telegram on every mention. It was rejected
for where it puts the logic: on the server the only signal is a raw mention, so such a plugin re-derives "who
should be woken" from post bodies — waking people for bot posts (including the bridge's own questions, which then
arrive twice), and rebuilding a second outbox with its own retry, retention and access bookkeeping, duplicating
what the bridge already keeps. The waiting state is computed by the bridge; the second channel belongs next to it.

## What changes

- A new extension point `notify`: on each bridge pass a notify channel is offered the current list of open
  questions to the owner — the same folded ask state the "Waiting for you" pin is built from, with title, asking
  role, post link and the blocking flag. The bridge computes the list; the channel decides what to send and keeps
  its own send history. A failing channel never touches the others or the in-chat pin.
- A built-in optional plugin `telegram` (like `health` and `admin`: ships with the core, off until listed in
  `PLUGINS`/`AIMOST_PLUGINS`). It sends plain-text `sendMessage` over HTTPS using `TELEGRAM_TOKEN` and
  `TELEGRAM_CHAT_ID` from the connection environment: a blocking item is sent at once, others after
  `TELEGRAM_AFTER_H` (0.5 h), repeats no sooner than `TELEGRAM_REPEAT_H` (2 h); answered and cancelled items are
  silence. The message carries the item title, the asking role and the post link — never a question body, never a
  value from the environment; the token never appears in logs.
- In-chat behaviour does not change when channels are enabled: no reminder posts are added to or removed from the
  owner's direct message because a channel exists.

## Impact

- Affected specs: `extensions` (new extension point, new optional built-in), `questions` (in-chat story is stable
  when channels are on).
- Affected code: `src/aimost/plugins.py` (`KINDS`, `OPTIONAL`), `src/aimost/waiting.py` (offer the due list per
  pass), new `src/aimost_telegram/` package.
- Tests: `tests/test_telegram.py` (NEW), `tests/test_waiting.py` (offering), `tests/test_plugins.py` (kind listed).
