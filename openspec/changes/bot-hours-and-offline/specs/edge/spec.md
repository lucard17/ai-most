## ADDED Requirements

### Requirement: The edge watches bridge heartbeats
The edge SHALL check the heartbeats of the bots once a minute and, for a stale one, set the status and answer posts as the
status spec says; it SHALL keep the answered post ids in its data directory so that a post is answered once, and stop for a
bot as soon as its heartbeat is fresh. Without `EDGE_BOT_TOKEN` (admin) the watcher is off.

#### Scenario: one answer per post
- **WHEN** a bot is offline, and a colleague's post to it was answered at 18:45
- **THEN** at 18:46 and later the same post gets no second answer, also after an edge restart
NEW. Test: `tests/test_edge.py` (Offline)
