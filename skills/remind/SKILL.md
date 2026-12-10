---
name: remind
description: Set, list or remove a reminder kept by the ai-most bridge — at its time the dispatcher puts an event into the role's inbox and wakes the session. Use for any duty of a role at a time ("at 08:40 check the window", "every 30 min in working hours"), instead of the harness's own alarm tool.
---

A reminder is kept by the bridge, not by this session: it outlives restarts and compactions, waits in the inbox while
the session is busy, and the owner is told when it stays unread. A harness's own alarm (`CronCreate` and the like)
dies with the session — do not use it for a role's duties.

Find the command: `aimost` on PATH, else the `bin/aimost` script of the ai-most plugin directory.

## Set

    aimost remind add <when> "<text>"

`<when>`, in the machine's local time:
- `08:40` — the next 08:40 (today, or tomorrow when it has passed);
- `2026-12-11 08:40` — that moment;
- `+30m`, `+2h` — from now;
- `"*/30 10-19 * * 1-5"` — a cron line (minute hour day month weekday; lists, ranges, steps; 0 and 7 are Sunday),
  quoted, repeating, no more often than every 5 minutes.

The command prints the id and the next time. Write the text as the instruction you will need then: at the time it
comes back to you as an event "⏰ <text>".

Options: `--via <connection> --thread <root>` (both) — the event carries that thread, answer there; `--role <role>` —
a reminder for another role (it weighs as your message to that role).

## List and remove

    aimost remind list [<role>]
    aimost remind rm <id>

## In a turn a colleague started

You may list reminders and add one for your own role (it fires in a read-only turn, as the colleague's word). Removing
one, `--role` or any other option but `--via`/`--thread`, or setting any variable in the command (`X=… aimost remind`,
`env …`), `$` or a back-tick anywhere, or an unquoted `[ * ? { ~` is refused (quote the time and the text) by the peer guard — tell the colleague the owner does
that.
