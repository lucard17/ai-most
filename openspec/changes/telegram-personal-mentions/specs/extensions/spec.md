## ADDED Requirements

### Requirement: Opt-in personal Telegram mentions

The Telegram extension SHALL permit any active human Mattermost user to link or unlink a private Telegram chat
without an agent role. A pairing link SHALL expire after five minutes and SHALL be redeemable at most once.
The edge SHALL accept authenticated personal mention events and SHALL forward only a generic message and post URL
to a subscribed recipient whose channel access is still valid. The observer SHALL omit bot and webhook posts.
Pending deliveries SHALL survive edge restarts and respect temporary Telegram errors and HTTP 429 retry delays.

#### Scenario: An employee with no agent is mentioned

- **WHEN** an employee connects their Telegram chat and another human personally mentions them in a channel they can read
- **THEN** the linked Telegram chat receives one notification with a Mattermost post link
- **AND** other subscribers receive no notification for that recipient's event

#### Scenario: A delivery is retried or becomes ineligible

- **WHEN** Telegram temporarily rejects delivery
- **THEN** the pending notification remains in the outbox until retry or expiry
- **AND** an unlinked recipient or one who has lost access receives no pending notification
