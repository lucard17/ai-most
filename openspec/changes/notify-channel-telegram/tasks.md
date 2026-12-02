# Tasks

- [ ] 1. `notify` in `KINDS`; `aimost_telegram` in `OPTIONAL`; `aimost plugins` lists both states
- [ ] 2. `waiting.py`: build the open-questions list once per pass from the folded ask state and offer it to every
      enabled notify channel; a raising channel is logged (no payload) and skipped
- [ ] 3. `src/aimost_telegram/`: sendMessage over HTTPS (stdlib only), state file of sent items, thresholds
      `TELEGRAM_AFTER_H`/`TELEGRAM_REPEAT_H`, blocking at once, silence on answered/cancelled
- [ ] 4. Text and secrecy: title + role + link + 🔴 only; token and environment values never in logs or state
- [ ] 5. Regression: `tests/test_telegram.py` (send-once, repeat window, blocking at once, answered silence,
      failure retry), `tests/test_waiting.py` (pin and reminders unchanged with a channel on, a broken channel
      does not stop the others), `tests/test_plugins.py` (kind listed)
- [ ] 6. README/connections docs: enabling `telegram`, the two required keys, the two thresholds
