# A series of refused tokens is an outage: the bridge says so over a live connection

## Why

On the company chat (02.12) someone flipped `ServiceSettings.EnableUserAccessTokens` off. On Mattermost 11+ that
not only stops authentication — it takes every access token's session away **for good**: the raw values stay in the
database but never work again, only reissue helps. The bridge noticed nothing outwardly: each role's pass failed
with 401, the log named the bot and retried on the next pass — exactly the per-bot behaviour the dead-role spec
requires — and the outage sat silent in the journal for eight hours. Nobody reads a journal during the night;
a chat post would have been seen in minutes.

The per-role warning is right for one dead bot and wrong for the whole connection dying at once. The series is a
different event and needs an address: the failing connection cannot carry its own news (its tokens are what died),
so the alert goes out of the default connection — or any live one — into its admin channel, and the post names the
revival that is actually needed on 11+ (flag back on **and** reissue).

## What changes

- `Link` tracks a refused-token episode (role → HTTP 401/403 seen in its passes). When the episode reaches
  `AIMOST_401_ALERT_ROLES` (default 3) distinct roles, `alert_refused` posts once per episode (cooldown
  `AIMOST_401_ALERT_COOLDOWN_S`, default 1 h) into the admin channel (`ADMIN_CHANNEL`, default `admin-log`) of the
  default connection, or of any other live connection when the default is down or is the dying one.
- A connection whose every token is refused at start stays in the retry queue as before; the **second** consecutive
  all-refused start fires the same alert (one bad start is a bad moment; two in a row is the outage).
- The alert text carries the revival steps (flag, `mmctl token generate`, token files 0600, restart `aimost-link`).

No behaviour changes below the threshold: single dead tokens stay the per-role warning of the dead-role spec.

## Impact

- Affected specs: `delivery` (one ADDED requirement).
- Affected code: `src/aimost/link.py` (episode fields in `Link`, `check_refused`, `alert_refused`, connect counter).
- Tests: `tests/test_link.py` (`RefusedAlert`).
