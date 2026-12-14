# Reminders kept by the bridge wake a role at a time: `reminders`

## Why

A role that must act at a time — the morning deploy window, a check every half hour — sets an alarm in its own harness, and in Claude Code that is `CronCreate`.
Such an alarm lives inside the session, and it fails in ways the *[owner](../../../../docs/glossary.md#owner)* does not see.
On 01.12 two one-shot alarms of a role did not fire at all and a deploy window was missed; an alarm for 15:56 came at 16:26, because its slots passed while the session was busy; an alarm meant to outlive a restart stayed silent in the live session.
A harness without such a tool (Codex) has no alarm at all.

The *[bridge](../../../../docs/glossary.md#bridge)* already runs a service that never sleeps with the session: the dispatcher, which puts events into inboxes and wakes the sessions that should read them.
An alarm kept there and delivered as an inbox event outlives restarts and compactions, waits in the inbox while the session is busy instead of being skipped, wakes a session of any harness the same way, and leaves a record whether it was read.

## What changes

- A new capability `reminders`: a *[reminder](../../../../docs/glossary.md#reminder)* is a time and a text for one role, kept in the *bridge*'s state and set through its CLI, never by hand.
  The time is one moment (`08:40`, `2026-12-11 08:40`, `+30m`) or a five-field cron line (`*/30 10-19 * * 1-5`), in the machine's local time.
- `aimost remind add [--role <role>] [--via <connection> --thread <root>] <when> <text>`, `aimost remind list [<role>]`, `aimost remind rm [--role <role>] <id>`; without `--role` the role is the calling session's own.
  A *reminder* with a thread carries it into its event, so the session answers in that thread, as for a chat event.
  A skill `/remind` tells an agent the forms; nothing else is needed to use it.
- When a *reminder* is due, the dispatcher puts one event of kind `reminder` into the role's inbox and wakes the role as for a message of a local session.
  A one-time *reminder* is then removed; a repeating one is set to its next time.
  A *reminder* missed while the dispatcher was down is delivered once on its return, saying how late it is — never one event per missed slot.
- A *reminder* event that stays unread for `AIMOST_REMIND_ALERT_S` (600 s) is reported to the *owner* in a direct message, once per firing.
- The event names its setter and weighs what the setter's word weighs, fixed when it is set: the role's own note, another session's message, a colleague's post (a *reminder* set in a turn a colleague started fires read-only), or the *owner*'s chat post (`/agent remind`: a dangerous action needs a button, as after their message).
- In the chat: `/agent remind <role> <when> <text>`, `/agent reminders [<role>]` and `/agent remind rm <role> <id>`, for the *owner* and the role's *[co-owners](../../../../docs/glossary.md#co-owner)*.
- In a turn a colleague's post started, a session may list *reminders* and add one for its own role, which carries the colleague's weight; removing one, adding one for another role, or naming the role through `AIMOST_ROLE` is refused.
- Limits as settings: at most `AIMOST_REMIND_MAX` (50) *reminders* per role, and a repeating one no more often than every `AIMOST_REMIND_MIN_S` (300 s).
- Every firing leaves a `reminder-fired` record in the *[decision log](../../../../docs/glossary.md#decision-log)*, and the unread alert a `reminder-unread` one.

## Impact

- Affected specs: new `reminders`; `authority` (one requirement added: what a peer turn may do with *reminders*).
- Affected code: new `src/aimost/reminders.py` (the store, the time forms, the next time), `src/aimost/inbox.py` (the turn marks of a *reminder* by its weight, no preview in the log), `src/aimost/cli.py` (`aimost remind`), `src/aimost/dispatch.py` (the due check in each pass, the unread alert), `src/aimost/commands.py` (`/agent remind`, `/agent reminders`), `src/aimost/hooks.py` (the peer guard's rule for `aimost remind`), `src/aimost/trace.py` (the two codes), a skill `skills/remind/SKILL.md`.
- Affected tests: new `tests/test_reminders.py`; `tests/test_dispatch.py`, `tests/test_commands.py`, `tests/test_hooks.py` (PeerGuard).
- Deployment: a release of the plugin and a restart of the dispatcher; the *[edge](../../../../docs/glossary.md#edge)* is unchanged.
- Out of scope: checking that the action a *reminder* asks for was done — a *reminder* guarantees that the role is told and woken, not that it acts.
