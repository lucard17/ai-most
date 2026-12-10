# Tasks — reminders

## 1. The store and the time (red first)
- [ ] `tests/test_reminders.py` (Store): each time form, the next time of a cron line across days, months and weekdays, the refusals (unreadable, past, too often, empty text, over the limit), the lock under two writers, the role from `AIMOST_ROLE` or the session name.
- [ ] `src/aimost/reminders.py`: the store `<state>/reminders/<role>.json`, `parse(when, now)`, `next_after(rec, now)`; a five-field cron reader of its own (no dependency).
- [ ] `aimost remind add|list|rm` in the CLI; settings `AIMOST_REMIND_MAX`, `AIMOST_REMIND_MIN_S`, `AIMOST_REMIND_ALERT_S` documented in the module.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_reminders -v` — the check must catch a cron line that skips a day of the week, a `HH:MM` already past today that is not moved to tomorrow, and two writers that lose a reminder.

## 2. The dispatcher fires them (red first)
- [ ] `tests/test_reminders.py` (Fire, Trace) and `tests/test_dispatch.py` (Reminders): a due reminder writes one event and wakes the role; a busy session gets it at the end of its turn; missed slots give one late event; a one-time reminder is removed; the event names its setter; a Codex role is woken; the unread report once per firing; the two trace codes without the text.
- [ ] `tests/test_reminders.py` (Weight): the four weights — own note, another session, set in a peer turn (fires with the peer mark: read-only), the owner from the chat (fires as their chat message: the confirmation guard holds); the `event-written` record of a reminder has no preview.
- [ ] The weight is stored with the reminder at `add` (the setting role's peer mark read then; `/agent remind` records the owner's login) and written into the event's fields.
- [ ] `inbox.py` and `hooks.py`: the turn marks follow a `reminder` event by its weight — `is_peer` and `write_turn_marks` set the peer mark for a reminder set in a peer turn and the `.chat` mark for one of the owner from the chat, with or without a connection; the Codex turn label (`raise_label`) the same; `Inbox.put` writes no preview for a `reminder`.
- [ ] `dispatch.py`: `_peer_lines` (the local events a `cli` session is woken for) takes `reminder` events too, with or without a connection; the hook's cli line no longer says the inbox never wakes it.
- [ ] `dispatch.py`: the due check at the start of each pass, the event written before the store moves on, the wake as for a local session's message (a `cli` session only when live and idle), the unread report through `_alert_owner`.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_reminders tests.test_dispatch` — green; the check must catch a reminder lost by a crash between the event and the store, one event per missed slot, and a second report for one firing.

## 3. The chat and the peer guard (red first)
- [ ] `tests/test_commands.py` (Remind): `/agent remind`, `/agent reminders`, `/agent remind rm` for the owner and a co-owner; refused for anyone else.
- [ ] `tests/test_hooks.py` (PeerGuard): in a peer turn `aimost remind list` and `add` for the own role pass, `rm` and `add --role <other>` are refused.
- [ ] `commands.py` and the peer guard's rule for `aimost remind`: `list` and `add` without `--role` pass; `rm`, `--role`, and an `AIMOST_ROLE=` assignment before or through `env` are refused (the rule sees the raw command, not only the arguments).
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green.

## 4. Documents
- [ ] `docs/reminders.md`: what a reminder is, the forms, the commands, how it is delivered and reported, why it replaces a harness's own alarms; linked from `README.md`.
- [x] `docs/glossary.md`: the term *reminder* (with the spec, so that the spec links it).
- [ ] `skills/remind/SKILL.md`: the skill `/remind` — the forms and the three commands, and that a harness's own alarm tool is not to be used for a role's duties.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines tests.test_plugin` — green.
