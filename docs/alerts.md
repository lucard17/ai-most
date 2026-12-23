# alerts — an Alertmanager webhook laid out into chat threads

The optional built-in plugin `alerts` (package `aimost_alerts`) receives an Alertmanager webhook at the *[edge](glossary.md#edge)* and lays each alert out as one line in the thread of its topic: the line is posted by the role's *[bot](glossary.md#bot)*, not by the *[edge account](glossary.md#edge-account)*.
It is a plugin of the *[bridge](glossary.md#bridge)*, not a command: the edge turns it on with `AIMOST_PLUGINS=...,alerts`.

## Enabling

The plugin reads its configuration from the edge's environment; without `EDGE_ALERTS_SECRET` it is off and `POST /alerts` answers 404.

| Variable | Meaning |
| --- | --- |
| `EDGE_ALERTS_SECRET` | the Bearer secret of the webhook (`Authorization: Bearer <secret>`) |
| `EDGE_ALERTS_BOT_TOKEN` | the token of the role's bot that posts the lines (or `EDGE_ALERTS_BOT_TOKEN_FILE`, a file with the token) |
| `EDGE_ALERTS_FILE` | the threads file, e.g. `/edge/alerts-threads.json` |
| `EDGE_ALERTS_ROLE` | optional: the role the bot belongs to, written into the post's `agent` prop |
| `EDGE_ALERTS_STATE` | optional: the state file, default `<edge data dir>/alerts-state.json` |
| `EDGE_ALERTS_TTL_D` | optional: days a posted line lives, default 3 |
| `EDGE_ALERTS_KEEP_D` | optional: days a seen alert is remembered, default 30 |
| `EDGE_ALERTS_DEFAULT_TOPIC` | optional: the topic of an alert without one, default `db-state` |

A secret without a readable bot token, the threads file, or a writable state file — or with an `EDGE_ALERTS_TTL_D`/`EDGE_ALERTS_KEEP_D` that is not a number of days above zero — stops the edge at start: a half-configured webhook must not answer 404 quietly.

The threads file maps a topic to the root post id of its thread:

```json
{"channel": "alerts", "threads": {"db-state": "<root post id>", "network-alerts": "<root post id>"}}
```

The file is re-read on every webhook; the channel is found by its name among the teams of the bot (a public or a private channel the bot is in).

## The webhook

`POST /alerts` with `Authorization: Bearer <EDGE_ALERTS_SECRET>` and the Alertmanager webhook body (`{"status", "alerts": [...]}`; send resolved alerts too — `send_resolved: true`).
For each alert:

- the topic is `labels.ntfy_topic`; empty or not a topic of the threads file — `EDGE_ALERTS_DEFAULT_TOPIC`;
- no thread for the topic — the alert is skipped with a log line and not remembered, so it is posted once the thread appears;
- the line is `alertname · instance · severity — summary` (`description` when there is no summary), whitespace collapsed, at most 190 characters;
- the post is made by the role's bot with the props `<prefix>_post_kind` = `report`, `<prefix>_expires_at` = now + `EDGE_ALERTS_TTL_D` days, and `agent` = `EDGE_ALERTS_ROLE` when it is set; the edge account never posts it.
  The *[expiry pass](glossary.md#expiry-pass)* deletes the posts of bots owned by a person and never the edge account's own; it runs only with `EDGE_POST_EXPIRE=on`, deletes nothing in a channel the edge account is not a member of, and takes a post on the pass after its countdown shows zero (admin spec);
- a firing alert is posted once per `alertname|instance|startsAt`; a resolved one is posted once as `✅ resolved — <line>`; the status of each key lives in the state file;
- a post that fails, or a channel lookup when Mattermost does not answer, answers 502 so Alertmanager retries; alerts already posted are remembered and are not posted again.
  Delivery is at-least-once: a crash between the post and the state write, or a failed state write, can repeat one line on the retry.

The answers: 200 `{"posted": N, "skipped": M}`, 401 — no or a wrong Bearer, 400 — not a webhook body, 404 — the plugin is off, 502 — a post or the channel lookup failed, 503 — half-configured.

## On the Alertmanager side

A receiver with `webhook_configs`: `url` pointing at the edge's `/alerts`, `send_resolved: true`, and `http_config.authorization` carrying the same Bearer secret (e.g. `credentials_file`).
The secret is shared only between the edge's environment and Alertmanager; it is never put into git, and the edge never logs the Authorization header.
