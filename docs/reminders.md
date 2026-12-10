# Reminders

A [reminder](glossary.md#reminder) is a time and a text for one role, kept by the [bridge](glossary.md#bridge).
When it is due, the dispatcher puts one event of kind `reminder` into the role's inbox and wakes the role, the same way it wakes it for a message of another session.
The behaviour is specified in `openspec/changes/reminders/specs/reminders/spec.md` (after its archive: `openspec/specs/reminders/spec.md`).

Example: at 21:00 the role `deployer` runs `aimost remind add 08:40 "morning window: the list and the card"`.
The command prints the id and `next 2026-12-11 08:40 Fri`.
At 08:40 the session gets an event "⏰ morning window: the list and the card (reminder a1b2c3, set by deployer)", and the reminder is gone.

## Why not the harness's own alarm

An alarm a harness keeps inside the session (Claude Code's `CronCreate`) lives and dies with that session.
It can miss its time while the session is busy, fire late, or stay silent after a restart, and nobody sees that it did.
A harness without such a tool (Codex) has no alarm at all.

The dispatcher runs whether the session sleeps or not.
A reminder it keeps outlives restarts and compactions, waits in the inbox while the session is busy, wakes a session of any harness, and leaves a record whether it was read.
So a role's duties at a time are set with `aimost remind`, never with the harness's own alarm.

## The forms of the time

All times are the machine's local time.

| Form | Meaning |
| ---- | ------- |
| `08:40` | The next 08:40: today if it has not passed, else tomorrow. |
| `2026-12-11 08:40` | That moment; one in the past is refused. |
| `+30m`, `+2h` | That long from now. |
| `"*/30 10-19 * * 1-5"` | A five-field cron line: minute, hour, day of month, month, day of week. |

A cron line takes lists (`9,17`), ranges (`10-19`) and steps (`*/30`, `8-18/5`).
The day of week is 0-7, where both 0 and 7 are Sunday; when both day fields are restricted, either one matches.
A cron line repeats; the other forms fire once and are then removed.
When the clocks go back, the slots of the repeated hour are skipped the second time round, not doubled.

## The commands

```
aimost remind add [--role <role>] [--via <connection> --thread <root>] <when> <text>
aimost remind list [<role>]
aimost remind rm [--role <role>] <id>
```

Without `--role` the role is the calling session's own (`AIMOST_ROLE` or the session's name); a session with no role is refused.
`--via` and `--thread` go together: the event then carries them, and the session answers in that thread.
A reminder set from the chat always carries the connection and a thread: the thread it was typed in, else the command post itself.

In the chat, the owner and the role's co-owners use:

```
/agent remind <role> <when> <text>
/agent remind rm <role> <id>
/agent reminders [<role>]
```

A co-owner names the role by its bot's username (`/agent remind owner-deployer 08:40 …`), because the edge looks up only the caller's own bots by the short name.
Anyone else is refused by the bridge.

What is refused, with a reason and nothing written: a time that cannot be read, a moment in the past or further ahead than `AIMOST_REMIND_HORIZON_S` (ten years), a cron line that repeats more often than every `AIMOST_REMIND_MIN_S` (300 s), an empty text, and a role that already has `AIMOST_REMIND_MAX` (50) reminders.

## Who set it, and what it weighs

A reminder weighs what the word of whoever set it weighs; the weight is fixed when it is set.

| Set by | The turn it starts |
| ------ | ------------------ |
| The role itself | The role's own note: no mark. |
| Another session (`--role`) | As that session's message: no mark and no owner authority. |
| A session in a turn a colleague's post started | Read-only, as the colleague's post: the event names the colleague, the peer guard holds. |
| The owner or a co-owner, from the chat | As their chat message: a dangerous command needs a button. |

In a turn a colleague's post started, a session may list reminders and add one for its own role.
Removing one, any option but `--via` and `--thread` (so `--role` and its abbreviations), or any variable the command sets (`AIMOST_ROLE=`, `AIMOST_MARKS_DIR=`, `env …`) is refused by the peer guard (`docs/authority.md`): a variable could change whose reminder it is or what it weighs.
So is a command with `$` or a back-tick anywhere, an unquoted `[`, `*`, `?`, `{` or `~`, and `xargs aimost remind`: the shell would make words the guard cannot see, an option among them.
Quote the time and the text, and word them without `$` and back-ticks, as in `aimost remind add 15:00 "answer the release thread"`.

## Delivery

Each dispatcher pass first puts the due reminders into their inboxes; the same pass then wakes the roles.
A session in `chat` or `auto` mode is woken as for any event; one in `cli` mode is woken only when it is live and idle.
A busy session gets the event at the end of its turn.

The event is written before the reminder moves on, so a crash between the two repeats a reminder rather than loses it.
Slots missed while the dispatcher was not running give one event that says how late it is, never one per slot.

An event still unread `AIMOST_REMIND_ALERT_S` (600 s) after it was written is told to the owner in a direct message, once per firing: from the role's bot, else through the relay.
A report that did not go out is tried again after `AIMOST_REMIND_RETRY_S`, and one pass sends at most `AIMOST_REMIND_REPORTS_PER_PASS`, the rest in the next passes.
A stored record that cannot be read is set aside and logged; a store file that cannot be read is reported and never overwritten.

## The decision log

A firing writes `reminder-fired` (the role, the id, the inbox line, how late) and an unread report writes `reminder-unread`.
Neither carries the reminder's text, and the `event-written` record of a reminder has no preview.
`aimost trace <role>` shows the firing followed by the wake and the read (`docs/trace.md`).

## Settings

`AIMOST_REMIND_MAX` (50) bounds the reminders of one role.
`AIMOST_REMIND_MIN_S` (300) is the shortest step of a repeating reminder.
`AIMOST_REMIND_ALERT_S` (600) is how long an event may stay unread before the owner is told.
`AIMOST_REMIND_RETRY_S` (60) is how soon an unread report that did not go out is tried again.
`AIMOST_REMIND_REPORTS_PER_PASS` (5) bounds the unread reports one dispatcher pass sends.
`AIMOST_REMIND_HORIZON_S` (ten years) is how far ahead a moment may be.
The store is `<state>/reminders/<role>.json`, written under a lock by the commands and the dispatcher only.
