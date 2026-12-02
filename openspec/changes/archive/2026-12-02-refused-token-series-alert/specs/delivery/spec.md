## ADDED Requirements

### Requirement: A series of refused tokens alerts over a live connection
When the chat server refuses several role tokens of one connection with HTTP 401/403 — at least
`AIMOST_401_ALERT_ROLES` distinct roles (default 3) seen in its passes — the bridge SHALL post one alert naming the
connection, the roles and the revival steps into the admin channel (`ADMIN_CHANNEL`, default `admin-log`) of the
default connection, or of any other live connection when the default is down or is the failing one; the alert
repeats no sooner than `AIMOST_401_ALERT_COOLDOWN_S` (default 3600) after the last one. A connection whose every
token is refused at start SHALL fire the same alert on its second consecutive all-refused start (it stays in the
retry queue either way; a successful start clears the counter). Below the threshold the per-role warning of
"A dead role token skips the role" stays the whole reaction.

#### Scenario: the server stops accepting every token
- **WHEN** a live connection's passes raise 401 for three of its role bots
- **THEN** one post appears in an admin channel of a connection whose tokens still work, naming the failing
  connection and that reissuing is required after the flag came back on; further passes of the same episode
  add no posts

#### Scenario: the bridge cannot start at all
- **WHEN** every token of a connection is refused twice in a row at start
- **THEN** the connection stays pending for retries and one alert reaches a live connection's admin channel

#### Scenario: the failing connection was the default one
- **WHEN** the alert must go out and the default connection's own tokens are refused
- **THEN** the alert is posted over another live connection, not lost

NEW. Test: `tests/test_link.py` (RefusedAlert)
