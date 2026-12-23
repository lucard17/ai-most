# An Alertmanager webhook laid out into chat threads — `alerts-webhook`

## Why

l17 (23.12): alerts go to Mattermost through an Alertmanager webhook, the layout on the chat side, not by polling.
Today a polling script asks Alertmanager every 15 minutes and posts the raw alert lines into the threads of a channel itself.
The *[edge](../../../docs/glossary.md#edge)* already runs next to the chat server and takes webhooks; a built-in plugin there replaces the polling post, leaves the poll to wake the triage role only, and keeps the line's life under the *edge*'s *[expiry pass](../../../docs/glossary.md#expiry-pass)*.

## What changes

- A new optional built-in plugin `alerts` (package `aimost_alerts`, `AIMOST_PLUGINS=alerts`): `POST /alerts` with `Authorization: Bearer <EDGE_ALERTS_SECRET>` and the Alertmanager webhook body.
  Without `EDGE_ALERTS_SECRET` the plugin is off (404); a secret without a readable `EDGE_ALERTS_BOT_TOKEN` (or `..._BOT_TOKEN_FILE`), `EDGE_ALERTS_FILE` or a writable state file, or with a bad `EDGE_ALERTS_TTL_D`/`EDGE_ALERTS_KEEP_D`, stops the *edge* at start.
- One line per alert goes into the thread of its topic: `labels.ntfy_topic`, empty or not a topic of the threads file → `EDGE_ALERTS_DEFAULT_TOPIC` (`db-state`); the thread is `threads[topic]` of the file `{"channel": "<name>", "threads": {...}}`, the channel is looked up by name among the *[bot](../../../docs/glossary.md#bot)*'s teams; no thread — skip with a log line; a channel lookup Mattermost does not answer is a 502 (retry).
  The line is `alertname · instance · severity — summary` (`description` without one), whitespace collapsed, at most 190 characters.
- The post is made by the role's *bot* (`EDGE_ALERTS_BOT_TOKEN`), never the *edge* account: its posts expire by `<prefix>_expires_at` = now + `EDGE_ALERTS_TTL_D` days (3) with `<prefix>_post_kind` = `report`; `agent` = `EDGE_ALERTS_ROLE` when set.
- One alert is posted once per `alertname|instance|startsAt` (the status kept in `EDGE_ALERTS_STATE`, default `<edge data dir>/alerts-state.json`, records older than `EDGE_ALERTS_KEEP_D` days dropped); a resolved alert once as `✅ resolved — <line>`; a failed post or lookup answers 502 so Alertmanager retries (at-least-once: a crash between post and state write can repeat one line).
- The *edge* keeps the request headers for a plugin route (`edge.headers`, lower-case names; the HTTP layer passes them through `serve_post` / `handle`).
- Out of scope: the Alertmanager receiver and its secret, the threads file's content, the poll's switch to waking the role only (deployment side).

## Impact

- Affected specs: `alerts` (new area, five requirements), `extensions` (the optional built-ins list names `alerts`), `text` (the *[post kind](../../../docs/glossary.md#post-kind)* and expiry props are also written by the `alerts` plugin).
- Affected code: `src/aimost_alerts/__init__.py` and `webhook.py` (new), `src/aimost/edge.py` (`headers`), `src/aimost/plugins.py` (`OPTIONAL`).
- Affected tests: `tests/test_alerts.py` (new), `tests/test_packaging.py` (the wheel ships the package).
- Documents: `docs/alerts.md` (new), `README.md` (one line among the optional plugins).
- Deployment: `AIMOST_PLUGINS` + the `EDGE_ALERTS_*` variables in the *edge*'s environment, a threads file mounted into the *edge*; Alertmanager's `webhook_configs` receiver points at `/alerts` with the Bearer secret and `send_resolved: true`.
