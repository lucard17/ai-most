# `/new-bot`: a role's bot end to end from chat — the requester's agent takes the token once and self-configures

## Why

Today a machine without an admin token gets a role's bot in five visible moves, and two of them are manual work on a
terminal: `aimost bot add` posts the request (that part is already mechanical — the card lands in the admin channel,
any confirmer presses ✅, the edge creates), but after the press **a person** must type `/bot-token <bot>` in chat,
copy the value into `<config>/bots/<conn>/<role>` by hand, and run `aimost bot add --admit`. The maintainer's decision
(01.12, understanding checked with buttons: “correct — the spec and the diagram for /new-bot”): from the requester — a message
and one ✅; the token never appears in a chat post; the requester's agent configures its own machine.

## What changes

- After a confirmed `bot-create` whose origin is a session's request (the same machine that asked), the edge issues the
  bot's token and holds it **once** for the requester — in its own state, mode 0600, expiring with the confirmation
  window; the value is never logged and never posted.
- New subcommand of the admin command, `/admin claim <request post id>`: answers the caller only (the command response, not a chat post)
  with the token, once, and only to the bot that sent that request. After the window or a second claim — refused; the
  person's path `/bot-token` stays as it was.
- `aimost bot add <role>` grows `--wait [--timeout <s>]`: after posting the request it polls that post until the press
  is executed, then claims the token, writes the token file (0600), admits the role to `SESSIONS`, restarts the bridge
  and checks the token answers — the whole of `--admit` folded in. Without `--wait` the behaviour is as today (post and
  exit; a person may still finish by hand).
- The plugin ships `commands/new-bot.md`: `/new-bot <role> — <what it does>` runs that one command and reports the
  outcome in the thread. From the requester: the message and the admins' ✅ — nothing else.

## Interaction (the diagram l17 asked for)

```mermaid
sequenceDiagram
    participant A as requester's agent (aimost CLI)
    participant E as edge
    participant M as admins' chat (card + ✅)
    A->>E: bot-create request (admin plugin, same as today)
    E->>M: dry-run card in the thread
    Note over M: any confirmer presses ✅ (one action, 15 min)
    E->>E: create the bot (two-step, per admin-two-step-bot-create)
    E->>E: issue the token, hold once for the requester (0600, window-bound)
    A->>E: /admin claim #60;request post id#62;
    E-->>A: the token (command response only, never a post, one time)
    A->>A: write the token file (0600), add SESSIONS, restart link+dispatch
    A->>M: report "the bot is live" in the thread
```

Four moves total, two of them visible in chat (the card, the ✅). The admin secret stays on the edge; the token travels
edge → the requester's bot only.

## Impact

- Affected specs: `admin` (a confirmed create holds its token for the requester; the claim command), `commands`
  (the plugin ships `/new-bot`).
- Affected code: `aimost_admin/executor.py` (hold the token after `bot-create`; the `claim` subcommand), `aimost/cli_bot.py`
  (`--wait`, folded `--admit`), `commands/new-bot.md` (new), `docs/admin-relay.md`, `README.md`.
- Depends on `admin-two-step-bot-create` (the create path the token is issued after); no schema changes; other people's
  bots (`--owner`) keep the person's `/bot-token` path untouched.
