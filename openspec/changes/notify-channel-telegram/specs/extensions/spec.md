## ADDED Requirements

### Requirement: The notify extension point carries the waiting list out of chat
Plugins of kind `notify` SHALL be loaded and, on each bridge pass, offered the current open questions to the owner
— the same folded ask state the "Waiting for you" pin is built from — each with the item title, the asking role,
the link to the post and the blocking flag. The bridge computes the list; the channel decides what to send and
keeps its own send state. A channel that raises or fails MUST NOT stop the other channels, the pin or the in-chat
reminders; its failure is logged without the payload.

#### Scenario: a broken channel
- **WHEN** a notify channel raises while sending
- **THEN** the pin, the in-chat reminders and every other channel behave as before; the log line names the channel
  and nothing of the message or environment

NEW. Test: `tests/test_waiting.py` (offer), `tests/test_plugins.py` (kind listed)

### Requirement: Telegram ships as an optional built-in channel
The plugin `telegram` SHALL ship with the core in the optional set — off until listed in `PLUGINS`/`AIMOST_PLUGINS`
— and needs `TELEGRAM_TOKEN` and `TELEGRAM_CHAT_ID` in the connection environment. It sends plain-text messages to
that one chat over HTTPS: a blocking item is sent at once, a non-blocking one after `TELEGRAM_AFTER_H` (default
0.5 h) since the ask, and a still-open item is not re-sent sooner than `TELEGRAM_REPEAT_H` (default 2 h); an
answered or cancelled item sends nothing more. A message carries the item title, the asking role and the post link
— never a question body, never a value from the connection environment; the token MUST NOT appear in logs.
Transport or Telegram API failures retry on later passes without stopping the bridge.

#### Scenario: a blocking question while away
- **WHEN** a `--blocking` question to the owner stays open with the `telegram` channel enabled
- **THEN** one Telegram message arrives with the title, the role, the link and 🔴; the next one for the same item
  comes not sooner than the repeat interval

#### Scenario: the answer lands first
- **WHEN** the item is answered before any send
- **THEN** the channel sends nothing for it

NEW. Test: `tests/test_telegram.py`
