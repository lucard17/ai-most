# A streak of the same wake failure reaches the owner once

## Why

On 02.12 every chat role of the mp bridge sat deaf for six hours: the `-p` wake failed on a provider limit and the
dispatcher logged `claude -p failed, retry on the next pass` — 519 identical lines by the time a human noticed. The
retry itself is right (transient failures are normal), but a repeating identical failure is a defect, and today the
only path from that defect to a person is a person complaining in chat. The bridge's own rule for the analogous case
is the refused-token alert (delivery spec, 02.12): episodes dedup, one chat post, cooldown. The dispatcher has no
such insurance.

## What changes

The dispatcher counts consecutive failures per role and wake kind (`-p`, `--resume`, own command) in a state file
beside the log, so a restart does not erase the streak. At `AIMOST_WAKE_ALERT_N` (default 5) failures in a row it
posts the owner one DM from the role's bot (the same channel `orphan` uses) and logs an `ALERT` line; the same
kind re-alerts at earliest after `AIMOST_WAKE_ALERT_COOLDOWN_S` (3600 s). A success resets that kind's streak.
A failed alert MUST NOT stop the dispatcher.

This is the first slice of the "edge observability" backlog item, cut at the failure that actually went unnoticed
today; a broader status surface waits for a second demonstrated need.

## Impact

- Affected spec: `delivery` (ADDED: one requirement).
- Affected code: `src/aimost/dispatch.py`; tests: `tests/test_dispatch.py` (WakeAlert).
- State file `wake-failures.json` in the dispatcher's log directory (0600 dir, values carry no secrets).
