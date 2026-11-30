# Working hours of a role, and "offline" seen by everyone

## Why
A role with a bot is woken by any post addressed to it, at any hour: a colleague's mention at 23:00 starts a turn on the
owner's laptop. The owner can only switch the role to `cli` or take it out of the wake list — by hand, and then the owner's own
posts do not wake it either.

When the owner's machine is off or the bridge is down, nobody in the chat can tell: the bot's status stays what it was (🔨, or
nothing), no 📬 appears, and the colleague waits. Only the owner can ask `/agent status`; only `/agent ask` says "offline".

## What changes
- **Working hours.** A connection key `HOURS` — for all roles or per role (`HOURS=mon-fri 10-19` · `HOURS=review:mon-fri 10-19;
  deployer:*`), in the owner's local time. Outside the hours a post of anyone but the owner (and the role's co-owners) is
  *held*: it goes into the inbox with 🌙 instead of 📬, it wakes nobody, and it is not handed to a running turn either. When the
  hours open, the held events are delivered and the session is woken as usual. The owner's own posts, answers by button and
  reactions are never held.
- **A quick exception.** `aimost hours <role> off [<duration> | until HH:MM]` and the bridge command `/agent hours <role> off …`
  lift the schedule of one role — by default until the end of the day; `on` restores it at once; `aimost hours` / `/agent hours`
  show the schedule and exceptions. Owner only.
- **Status.** Outside the hours the bot's status is 🌙 "until 10:00"; while an exception holds — 🔓 "no schedule until 23:59". A
  running turn (🔨) and a wait for permission (✋) stay above both.
- **Offline, seen by everyone.** The heartbeat also carries the role's hours: open or not, when they open next, the exception,
  the owner's UTC offset. The edge (on the chat server) checks the heartbeats once a minute. When a bot's heartbeat is older than
  3 minutes, the edge sets the bot's status — ⚫ "bridge offline since 18:40", or 🌙 "until 10:00" if the last heartbeat said the
  hours are closed until later — and answers a person who writes to that bot (direct message, mention, a reply in the bot's
  thread) with an ephemeral post: "@owner's bridge is offline since 18:40 — the post will arrive when the machine is back" (or
  "outside working hours — the role answers from 10:00"). One answer per post. When the bridge is back it rewrites the status
  itself and reads the missed posts as today (`posts?since=`).

## Impact
- Specs: delivery (new "Working hours"), status (heartbeat fields, statuses 🌙 🔓, edge-side offline status), commands
  (`/agent hours`), edge (offline watcher).
- Code: `hours.py` (new: parse, open/next-open, exceptions), `link` (🌙 receipt, held mark on the event), `inbox` (held events
  skipped while the hours are closed, without blocking later owner events), `hooks` (delivery skips held), `dispatch` (no wake
  for held only), `activity.status_sync` (🌙 🔓, forced rewrite after the edge's offline status), `heartbeat` (hours fields),
  `edge` (watcher loop, ephemeral answer, replied ids in the edge's data dir), `cli_hours`, `commands` (`/agent hours`).
- Behaviour change only where `HOURS` is set; without it nothing changes on the bridge. The edge's offline status and answer
  work for every bot with a heartbeat, once the edge is updated.
- Data seen by the chat server: the role's hours (open / next open / exception) and the owner's UTC offset — in the bot's own
  preference, readable by the edge's admin bot only, like the heartbeat today.
