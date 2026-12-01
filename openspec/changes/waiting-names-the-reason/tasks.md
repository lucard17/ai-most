# Tasks

- [x] Red first: a pending confirmation and a peer-started turn must not be reported as "waiting for permission —
      <last command>" (`tests/test_activity.py`, Real.test_waiting_notify_names_the_bridge_reason).
- [x] `activity.waiting_reason(name, sid, waiting_for, now)` → `(reason, detail)` — confirm record
      (`marks_dir/<role>/*.json`, `used` false, `at` within `confirm.TTL_S`) → turn origin peer/wake
      (`turn_origin`, sender from the `from-name` of the cross-session record) → `permission` + `last_action` →
      the CLI text → "a person".
- [x] `waiting_notify` composes the text from `waiting_reason`; the hint line matches the reason; unchanged when the
      bridge holds nothing.
