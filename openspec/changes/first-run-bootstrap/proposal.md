# First run: the plugin ships `/inbox`, `aimost setup --check/--fix` carries the rest

## Why

A person adopting the plugin today hit two walls within minutes.

1. **"Unknown skill inbox" on the first wake.** The dispatcher wakes an idle session with a message ending
   "`/inbox`", and the README tells a person to "run `/inbox`" — but `/inbox` is not part of the plugin (only
   `commands/setup.md` ships with it). It lives in one person's private harness; on a bare plugin install the very
   first wake errors out and the whole promise ("chat wakes your session") dies at the first sentence.
2. **No single command carries a machine from clone to a waking session.** `aimost setup --check` verifies connections,
   tokens and services, but a first-run machine also needs a row of one-line settings nobody checks in one place: the
   plugin installed and enabled in Claude Code, the session named after its role, the role admitted in `SESSIONS`, the
   role listed in `wake.list`, the role session accepting inbound messages (`crossSessionInbound`, see
   `wake-inbound-gate`), and the services' code line matching the plugin cache version — on one machine the systemd
   units silently lagged three releases behind the plugin (0.1.8 while the bridge spoke 0.1.15) exactly because no
   check compared them.

## What changes (planned)

- The plugin ships `commands/inbox.md`: `/inbox` reads this session's own inbox — role resolved from `AIMOST_ROLE` or
  the session name (the same rule the hooks use), then `aimost inbox unread <role> --ack`, process, answer.
- `aimost setup --check` gains first-run checks: plugin installed/enabled and at the newest cache version, the running
  units' `PYTHONPATH` equals the current plugin code line, this role admitted (`SESSIONS`) and woken (`wake.list`),
  role-session settings accept inbound messages; each failure line names the fixing command.
- `aimost setup --fix`: the idempotent half — (re)install/refresh the service units to the current code line, add the
  role to `wake.list`; then prints the manual residue (connection, bot tokens, button confirms) as exact commands.
- README quickstart becomes that path: install plugin → `aimost setup` → `--fix` → name the session → first post.
- Spec delta: a new requirement in `delivery` ("The setup command checks and fixes the first-run chain") with scenarios
  per check; the wake prompt keeps the `/inbox` word, now guaranteed by the plugin.

## Out of scope

Creating Mattermost accounts, bots or slash commands (the admin relay flow already covers that); editing a person's
Claude Code settings (crossSessionInbound is checked and named, never written); Windows services.
