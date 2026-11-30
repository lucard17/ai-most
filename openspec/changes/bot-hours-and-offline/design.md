# Design

## HOURS
`HOURS=<schedule>` or `HOURS=<role>:<schedule>;<role>:<schedule>;…` (a line without `role:` is the default for the other
roles). `<schedule>` — comma-separated windows `<days> <from>-<to>`: days `mon`…`sun`, ranges `mon-fri`, lists `sat,sun`
(within a window use `+`: `sat+sun 12-16`), hours `10`, `10:30`; `*` — always open; a window may cross midnight
(`22-02`). Local time of the owner's machine. A bad value — the key is ignored with one line in the bridge log and in
`aimost setup --check` (fail open: a typo must not silence a role).

## Held events
An inbox event carries `held: true` when the link put it outside the hours and its author is not the owner or a co-owner of the
role. Delivery (hooks, `aimost inbox unread`) skips held events while the role's hours are closed and hands them, in order, once
they open — the cursor is not a plain line any more: the inbox keeps the set of handed held events (`<role>.held`) so that a
later owner event is handed at once and the held ones before it stay unread. Opening = schedule open, or an exception active.

## Exceptions
`<state>/hours/<role>.json` = `{"until": <ms>, "by": "cli" | "chat"}`. `off` without a term — until 23:59 local today;
`off 6h`, `off 90m`, `off until 09:00` (next such time). `on` removes the file. An expired file is ignored and removed by the
next reader.

## Status precedence
🔨 running > ✋ waiting > 🔓 exception > 🌙 closed > ⚫ not running > none. `status_sync` writes on change; after the bridge
was offline (its own last heartbeat older than 3 minutes at start, or the bot's status text starts with the edge's ⚫/🌙 offline
marker) it rewrites the status once, whatever its cache says.

## Heartbeat
New fields: `hours` = `{"open": bool, "next_open": ms | null, "until": ms | null}` (`until` — exception end), `tz` — owner's
UTC offset in minutes. Absent `hours` — always open.

## Edge watcher
Every 60 s (`EDGE_OFFLINE_EVERY_S`): bots with a heartbeat (the bot directory the edge already builds for `/agent who`). Stale =
`seen` older than 180 s. For a stale bot:
- status: `hours.open == false` and `next_open` in the future → 🌙 "until HH:MM" (owner's time, `tz`); else ⚫ "bridge offline
  since HH:MM";
- posts since `seen` in the bot's channels (`/users/<bot>/teams/<team>/channels`, direct channels included): a post by a person
  (not a bot) that is a direct message to the bot, mentions `@<bot>`, or replies in a thread whose root is the bot's → one
  ephemeral post to its author in that channel and thread. Replied post ids — `<EDGE_DATA>/offline-replied.json`, trimmed to
  7 days.
The edge never removes a status it did not set (it compares the text marker), and stops for a bot as soon as its heartbeat is
fresh.
