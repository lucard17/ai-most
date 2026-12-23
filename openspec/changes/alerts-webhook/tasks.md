# Tasks — alerts-webhook

## 1. The plugin and its route (red first)

- [x] Write failing tests first: `tests/test_alerts.py` (`Route`: a firing alert into the topic's thread once, default topic and its setting, `resolved` once, missing thread not remembered, missing or broken file, channel not found, lookup failure 502 and retry, line collapsed and shortened, failed post 502 and partial batch retry, state persists across processes and is pruned, status fallback, no `agent` without the role, TTL setting, no secret or token in the logs; `AuthAndSwitch`: Bearer, off without the secret, half-configured stops the edge (`Edge.check`), token from a file, unreadable token file, state not writable, body checks, the route gets the request headers (through `handle` and the HTTP layer), the optional switch).
- [x] `src/aimost/edge.py`: the request headers in `edge.headers` (lower-case names), passed by `serve_post` and `handle` and the HTTP layer; `handle` without headers clears them.
- [x] `src/aimost/plugins.py`: `aimost_alerts` among `OPTIONAL`; the `edge_route` docstring names `edge.headers`.
- [x] `src/aimost_alerts/__init__.py` and `src/aimost_alerts/webhook.py`: settings and the startup check, the Bearer check, the threads file and channel lookup by the bot's teams, the line, the bot's post with its props, the state file, the answers.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p test_alerts.py -v` — a duplicate firing post, a resolved post twice, a post by the edge account, a missing TTL prop or a 200 on a failed post fails the run.

## 2. The change's spec and packaging

- [x] `openspec/changes/alerts-webhook/specs/alerts/spec.md`, `specs/extensions/spec.md` (the optional built-ins list) and `specs/text/spec.md` (the expiry props are also written by the `alerts` plugin).
- [x] `tests/test_packaging.py`: the wheel ships `aimost_alerts`.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p test_packaging.py` and `-k OpenspecShape -k Glossary -k FirstUse -k Italics -k ProseLines -v`

## 3. Documents

- [x] `docs/alerts.md` (the operator's guide: variables, threads file, the webhook, Alertmanager side, the expiry pass being `EDGE_POST_EXPIRE=on`); `README.md` (a line among the optional plugins).

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k OpenspecShape -k Glossary -k FirstUse -k Italics -k ProseLines -v`

## 4. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
