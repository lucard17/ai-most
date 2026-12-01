## ADDED Requirements

### Requirement: A dead role token skips the role, not the connection
A connection's bot whose token the chat server refuses as invalid (HTTP 401/403 — a revoked or retired bot's token file
left behind) SHALL be skipped when the connection comes up: one warning naming the role and the error, the role kept out
of the bots, ids and handles, and the remaining roles of the connection come up and deliver as usual. Any other failure
of the probe (network, server error) is not "dead" — it keeps the connection in the retry queue as before. A pass over
the bots SHALL be isolated per bot: a bot's pass that fails is logged and the remaining bots, the "not delivered"
warnings, the tick hooks and the heartbeat of that pass still run; the failed bot is retried on the next pass.

#### Scenario: a retired bot's token file stays behind
- **WHEN** the bridge starts with token files of three roles and one of them was revoked on the server
- **THEN** the connection comes up, the two live roles deliver, the log has one warning naming the dead role; the other
  roles lose nothing
NEW. Test: `tests/test_link.py` (DeadToken), `tests/test_link.py` (Real)

#### Scenario: one role's pass fails mid-connection
- **WHEN** during a pass one bot's channels call raises (the server refused this bot for the moment)
- **THEN** the other bots are passed in the same pass, the pass finishes its bookkeeping, and the failed bot is retried
  on the next pass
NEW. Test: `tests/test_link.py` (DeadToken)

#### Scenario: the server is down while the context builds
- **WHEN** the probe of any bot fails with a network error or a 5xx (not 401/403)
- **THEN** the connection is not declared up — it stays pending for the retry (the restart-after-server behaviour of
  "The bridge survives a restart of the chat server" is unchanged)
NEW. Test: `tests/test_link.py` (DeadToken)
