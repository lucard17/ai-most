# The `-p` messenger wake is provider-aware, like the resume wake

## Why

Roles whose sessions were started on another provider (`--settings <provider>.json`) went deaf while their Anthropic
subscription was at its weekly limit: the dispatcher's idle-session wake launches a short `claude -p` messenger, and
that branch passed neither `AIMOST_WAKE_ARGS` nor the per-role `AIMOST_WAKE_SETTINGS` file — unlike the `--bg --resume`
branch, which already passes both. The wake then billed the subscription the role deliberately avoids, failed with
"weekly limit reached", and the role sat idle with events in its inbox (mp-harness report, 02.12: every chat role deaf
from 10:20; the fix had to land before the limit reset on 03.12).

## What changes

The settings lookup runs before both branches; the `-p` messenger argv gains `AIMOST_WAKE_ARGS` and the resolved
`--settings`, in the same shape as the resume argv. The delivery spec wording moves from "a resumed session runs under
the owner's permission flags" to "every launch the dispatcher makes runs under them".

## Deploy note (learned on the live machine, 02.12)

Passing the settings file is necessary but not sufficient when the provider's `apiKeyHelper` resolves the
billing project from the working directory: the messenger runs in the dispatcher's own wake directory, outside any
project root, so the helper must be told the project — e.g. `EXT_AI_PROJECT=mp` in the dispatch unit alongside
`AIMOST_WAKE_ARGS=--settings <provider>.json`. A unit env without it reproduces the deafness in a new form
("apiKeyHelper failed" instead of "weekly limit reached").

## Impact

- Affected spec: `delivery` (MODIFIED: "A resumed session is the same session, with the owner's permissions").
- Affected code: `src/aimost/dispatch.py`; test: `tests/test_dispatch.py` (Wake.test_idle_wake_is_provider_aware_too,
  red before the fix).
- No new env variables; deployments that already set `AIMOST_WAKE_ARGS`/`AIMOST_WAKE_SETTINGS` get the fix for free.
