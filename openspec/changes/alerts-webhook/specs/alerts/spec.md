## ADDED Requirements

### Requirement: The alerts webhook is off unless enabled and configured
The plugin SHALL be an optional built-in (`AIMOST_PLUGINS=alerts` for the *[edge](../../../../../docs/glossary.md#edge)*, or `PLUGINS=alerts` on a connection) and off otherwise.
Without `EDGE_ALERTS_SECRET` in the *edge*'s environment it SHALL be off: `POST /alerts` answers 404 and the *edge* starts.

With the secret set, the *edge* SHALL need `EDGE_ALERTS_BOT_TOKEN` (or `EDGE_ALERTS_BOT_TOKEN_FILE`, a readable file with the token), `EDGE_ALERTS_FILE` and a writable state file; the numbers of days (`EDGE_ALERTS_TTL_D`, `EDGE_ALERTS_KEEP_D`) SHALL be finite and above zero, an empty value taking the default.
The startup check SHALL return the reason and the *edge* SHALL NOT start when one is missing or wrong, and a request in that state answers 503.

#### Scenario: no secret
- **WHEN** `AIMOST_PLUGINS` names `alerts` and `EDGE_ALERTS_SECRET` is empty
- **THEN** the startup check is silent, `POST /alerts` answers 404, nothing is posted
Test: `tests/test_alerts.py` (AuthAndSwitch.test_no_secret_means_off)

#### Scenario: a half-configured plugin
- **WHEN** `EDGE_ALERTS_SECRET` is set but `EDGE_ALERTS_FILE` is missing, the token comes from an unreadable file, the state file's folder is not writable, or `EDGE_ALERTS_TTL_D`/`EDGE_ALERTS_KEEP_D` is not a finite number of days above zero
- **THEN** the startup check names the variable, the *edge* does not start (`Edge.check` returns the reason), and a request answers 503
Test: `tests/test_alerts.py` (AuthAndSwitch.test_half_configured_plugin_stops_the_edge, AuthAndSwitch.test_the_token_can_come_from_a_file)

#### Scenario: the plugin ships optional
- **WHEN** `aimost plugins` runs and `AIMOST_PLUGINS` is not set
- **THEN** `alerts` is listed as a built-in (optional) and is not enabled
Test: `tests/test_alerts.py` (AuthAndSwitch.test_the_plugin_ships_optional_and_off_until_listed)

### Requirement: The webhook checks its Bearer secret and reads the Alertmanager body
`POST /alerts` (a route registered with `reg.edge_route`) SHALL take `Authorization: Bearer <EDGE_ALERTS_SECRET>`; the request headers reach the route in `edge.headers` (lower-case names).
A missing or wrong header MUST answer 401 and post nothing.
A body without an `alerts` list SHALL answer 400; an empty list answers 200 with nothing posted, and an element that is not an object is skipped.

#### Scenario: a wrong Bearer
- **WHEN** `POST /alerts` comes without the header, with another token, or with another scheme
- **THEN** 401 and nothing is posted
Test: `tests/test_alerts.py` (AuthAndSwitch.test_wrong_or_missing_bearer_is_refused, AuthAndSwitch.test_the_route_gets_the_request_headers, AuthAndSwitch.test_a_direct_handle_does_not_see_the_last_requests_headers, AuthAndSwitch.test_the_http_layer_passes_the_bearer_header)

#### Scenario: a body that is not an Alertmanager webhook
- **WHEN** the body has no `alerts` list, or an empty one, or an element that is not an object
- **THEN** 400 for the first; 200 for the empty list; the non-object element is skipped
Test: `tests/test_alerts.py` (AuthAndSwitch.test_a_bad_body_is_400_and_an_empty_list_is_200)

### Requirement: An alert goes to the thread of its topic
The topic SHALL be `labels.ntfy_topic`; empty or not a topic of the threads file — `EDGE_ALERTS_DEFAULT_TOPIC` (`db-state`).
The thread SHALL be `threads[topic]` of `EDGE_ALERTS_FILE` (`{"channel": "<name>", "threads": {"<topic>": "<root post id>"}}`), re-read on every request; the channel SHALL be looked up by its name among the teams of the *[bot](../../../../../docs/glossary.md#bot)* (a public or a private channel it is in).
No thread for the topic, no such channel, or no readable threads file — the alerts are skipped with a log line and not remembered, and the answer is 200. A channel lookup that fails (Mattermost did not answer) is not a skip: the answer SHALL be 502 and the alerts are not remembered.
The line SHALL be `alertname · instance · severity — summary` (`description` when there is no summary), whitespace collapsed, at most 190 characters; over — cut and ending with `…`.

#### Scenario: a firing alert into its topic's thread
- **WHEN** a firing alert with `ntfy_topic` `network-alerts` arrives and the threads file maps it to a root post
- **THEN** one line is posted into that thread: `DiskFull · db1 · critical — disk 95% used`
Test: `tests/test_alerts.py` (Route.test_a_firing_alert_goes_to_the_thread_of_its_topic_once)

#### Scenario: a topic without a thread
- **WHEN** the alert's topic has no root in the threads file, or the threads file is missing or broken, or the *bot* is not in the channel
- **THEN** nothing is posted, a log line names the reason, the alert is not remembered and the answer is 200
Test: `tests/test_alerts.py` (Route.test_a_missing_thread_is_skipped_and_not_remembered, Route.test_a_missing_threads_file_skips_everything, Route.test_a_broken_threads_file_is_skipped, Route.test_a_channel_the_bot_is_not_in_posts_nothing)

#### Scenario: Mattermost does not answer the channel lookup
- **WHEN** the lookup of the *bot*'s teams fails
- **THEN** 502, nothing posted, nothing remembered, and the retry posts the alert once
Test: `tests/test_alerts.py` (Route.test_a_channel_lookup_failure_answers_502_and_is_retried)

#### Scenario: an unknown or empty topic, a long summary
- **WHEN** `ntfy_topic` is empty or not a topic of the threads file, or the summary carries newlines, runs of spaces and over 190 characters
- **THEN** the topic falls to the default topic (a setting), and the line is one line of collapsed whitespace, at most 190 characters, ending with `…`
Test: `tests/test_alerts.py` (Route.test_an_unknown_or_empty_topic_falls_to_the_default_topic, Route.test_the_default_topic_is_a_setting, Route.test_the_line_is_collapsed_and_shortened)

### Requirement: The line is posted by the role's bot with an expiry
The line SHALL be posted by the role's *bot* (`EDGE_ALERTS_BOT_TOKEN`), never by the *[edge account](../../../../../docs/glossary.md#edge-account)*: the *[expiry pass](../../../../../docs/glossary.md#expiry-pass)* deletes other *bots*' posts and never the *edge account*'s own.
The post's props SHALL carry `<prefix>_post_kind` = `report`, `<prefix>_expires_at` = now + `EDGE_ALERTS_TTL_D` days (3), and `agent` = `EDGE_ALERTS_ROLE` when that is set.
The logs MUST NOT carry the secret or the *bot* token.

#### Scenario: the post of a firing alert
- **WHEN** a firing alert is posted
- **THEN** the post's author token is the *bot*'s, its props carry `post_kind` `report`, `expires_at` about three days ahead and `agent` equal to the role; without `EDGE_ALERTS_ROLE` no `agent` prop is set; `EDGE_ALERTS_TTL_D` moves the expiry; no log line carries the secret or the token
Test: `tests/test_alerts.py` (Route.test_a_firing_alert_goes_to_the_thread_of_its_topic_once, Route.test_without_the_role_no_agent_prop, Route.test_the_ttl_is_a_setting, Route.test_the_logs_carry_no_secret_or_token)

### Requirement: One alert is posted once; resolved is a separate line once
An alert SHALL be posted once per `alertname|instance|startsAt`; its status is its own `status`, else the group's; the status seen for the key SHALL be kept in `EDGE_ALERTS_STATE` (default `<edge data dir>/alerts-state.json`), records older than `EDGE_ALERTS_KEEP_D` days (30) dropped when the state is written.
A repeated firing alert MUST NOT be posted again; a resolved alert SHALL be posted once as `✅ resolved — <line>`, and a repeated resolved one MUST NOT be posted again.
A post that fails SHALL answer 502 so Alertmanager retries; it MUST NOT be remembered, while alerts already posted stay remembered.
Delivery is at-least-once: a crash between the post and the state write can repeat one line on the retry.

#### Scenario: repeated firing and the resolved line
- **WHEN** the same firing alert arrives twice and then as resolved twice
- **THEN** one firing line and one `✅ resolved — …` line in the thread; the state file holds the key's status
Test: `tests/test_alerts.py` (Route.test_a_firing_alert_goes_to_the_thread_of_its_topic_once, Route.test_resolved_is_posted_once_as_a_short_line, Route.test_the_state_keeps_the_next_process_from_posting_again, Route.test_status_falls_back_to_the_group_status)

#### Scenario: a failed post, a partial batch
- **WHEN** the chat server refuses the post, or one post of a batch fails
- **THEN** the answer is 502, the failed alert is not remembered, the posted ones are, and the retry posts only the failed one
Test: `tests/test_alerts.py` (Route.test_a_failed_post_answers_502_and_is_retried, Route.test_a_partial_batch_failure_is_retried_without_duplicates)

#### Scenario: old records are dropped
- **WHEN** the state file holds a record older than `EDGE_ALERTS_KEEP_D` days and a new alert is posted
- **THEN** the old record is gone from the state file written
Test: `tests/test_alerts.py` (Route.test_old_state_records_are_dropped)
