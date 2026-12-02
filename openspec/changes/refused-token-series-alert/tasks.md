# Tasks

- [x] 1. Episode tracking in the pass: 401/403 per role collected on the `Link`
- [x] 2. `check_refused`: at threshold, post once per episode with cooldown
- [x] 3. `alert_refused`: default connection first, then any live one; admin channel; revival steps in the text
- [x] 4. All-refused at start: second consecutive attempt fires the alert; success clears the counter
- [x] 5. Regression: `tests/test_link.py` (RefusedAlert) — once-per-episode, below-threshold silence, connect
      counter, a dying default connection is skipped for alerting
