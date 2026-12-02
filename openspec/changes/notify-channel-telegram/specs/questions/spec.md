## ADDED Requirements

### Requirement: Notify channels do not change the in-chat story
Enabling a `notify` channel MUST NOT add or remove any post in chat: the pinned "Waiting for you" and the reminder
rules of "The bridge reminds about what waits for the owner" stay exactly as they are with channels on. A channel
is an additional pair of eyes, not a rerouting of the question.

#### Scenario: Telegram on, chat unchanged
- **WHEN** a question is asked and the `telegram` channel is enabled on the connection
- **THEN** the ask post, the pin and the chat reminders are identical to the channel-less ones; the only difference
  is the extra Telegram message

NEW. Test: `tests/test_waiting.py` (pin and reminders with a notify channel enabled)
