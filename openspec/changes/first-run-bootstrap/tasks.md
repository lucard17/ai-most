# Tasks — first-run-bootstrap

- [ ] `commands/inbox.md`: `/inbox` — resolve the role (AIMOST_ROLE or session name, the hooks' rule), `aimost inbox
      unread <role> --ack`, process events; the plugin guarantees the word the dispatcher's wake message uses
- [ ] `setup --check`: plugin installed+enabled and at the newest cache version; unit `PYTHONPATH` equals the current
      plugin code line; the role admitted (`SESSIONS`) and listed in `wake.list`; role sessions accept inbound
      messages (`crossSessionInbound`) — each failure names the fixing command
- [ ] `setup --fix`: idempotent units/refresh to the current code line, wake.list add; then print the manual residue
      as exact commands (connection, tokens, commands register)
- [ ] README quickstart rewritten to: plugin install → `aimost setup` → `--fix` → name the session → first post
- [ ] delivery spec delta: requirement "The setup command checks and fixes the first-run chain" + scenarios (NEW)
- [ ] tests: check/fix on fixtures (a stale unit, a missing wake.list line, a bare install with no /inbox)
