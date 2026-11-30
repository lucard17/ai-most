## 1. Hours on the bridge
- [ ] 1.1 `hours.py`: parse `HOURS`, `is_open(role, now)`, `next_open`, exceptions; tests
- [ ] 1.2 link: held mark + 🌙 receipt outside the hours for non-owner authors; tests
- [ ] 1.3 inbox/hooks: held events skipped while closed, owner events not blocked; tests
- [ ] 1.4 dispatch: no wake for held-only; wake when hours open; tests
- [ ] 1.5 `aimost hours`, `/agent hours`; tests
- [ ] 1.6 status 🌙 🔓 and precedence; heartbeat `hours`, `tz`; forced rewrite after offline; tests
## 2. Edge
- [ ] 2.1 watcher: stale bots → status ⚫ / 🌙; tests
- [ ] 2.2 ephemeral answer, one per post; tests; integration on the disposable Mattermost
## 3. Docs
- [ ] 3.1 README, connection.env.example (`HOURS`), specs merged on archive
