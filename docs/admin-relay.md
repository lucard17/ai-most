# Admin relay — the full procedure for one connection

Who plays what:

* **bridge** — runs on an owner's machine (`aimost link serve`), posts, asks, keeps role bots' tokens;
* **edge** — a small HTTP server next to the Mattermost server (a container in its compose); it is the only party
  holding chat-admin rights, and it executes an admin action only after the confirmer presses a button on *its* post;
* **admin role bot** — posts requests and the slash call into a private log channel;
* **confirmer** — a person (by default the edge owner, `EDGE_ADMIN_CONFIRMERS`) whose press authorizes one action once.

The point of the relay: no admin secret lives on any owner's machine. `aimost bot add`/`bot rm` without an admin token
send a **request**; the same commands with a token (`AIMOST_ADMIN_TOKEN` or `<config>/admin/<connection>`, 0600)
execute locally — use that only where you own the server and accept the secret on disk.

## Part 1 — Mattermost server prerequisites

| Setting | Why | Where |
| --- | --- | --- |
| `ServiceSettings.EnableBotAccountCreation = true` | the relay creates bots via `POST /bots` | System Console |
| `ServiceSettings.EnableUserAccessTokens = true` | the edge signs in with a **personal** access token (see below) | System Console |
| registration closed (or an invite scheme) | PAT creation is open to registered accounts once the flag is on | System Console |
| `ServiceSettings.AllowedUntrustedInternalConnections` includes the edge's hostname | slash commands and button presses are server → edge calls inside the compose network | `config.json` / env |

**Gotcha — the edge account must be a human account, not a bot.** Mattermost refuses bot sessions managing bots: with a
bot token `GET /bots` works, `POST /bots` answers `403 api.context.permissions.app_error` even when the bot carries
`system_admin`. Create a regular user (e.g. `chat-edge`), grant it `system_user system_admin`, and issue its token:

```
mmctl user create --username chat-edge --email chat-edge@bots.invalid --password '<random>' --email-verified
# grant the system role (mmctl has no command for it; the API does):
#   PUT /api/v4/users/<id>/roles  {"roles": "system_user system_admin"}
mmctl token generate chat-edge aimost --json        # full-scope PAT
```

**Gotcha — turning `EnableUserAccessTokens` off revokes existing personal access tokens** (bot tokens survive). Issue
the edge token, leave the flag on. If you flipped it off and back on, reissue the token.

`mmctl` file arguments (e.g. `config patch <file>`) are resolved **inside the server container** — `docker cp` the file
in first. And `mmctl command` has no `delete` subcommand — use `command modify` (or archive).

## Part 2 — the edge

Run the edge from the **same code line as the bridge** (post-prop names carry a prefix — `AIMOST_PROPS_PREFIX`,
default `aimost`; an old bridge may use `chat` — the bridge and the edge of one server must agree, see `GET /version`).

Environment (full list in the `edge.py` module docstring); the admin part:

    EDGE_MM_URL          Mattermost as the edge sees it (http://app:8065 in compose)
    EDGE_BOT_TOKEN       token of the edge's (human, system_admin) account — Part 1
    EDGE_LISTEN          default 0.0.0.0:8767
    EDGE_PUBLIC          the edge as Mattermost sees it (chat-edge:8767) — goes into button/URLs
    EDGE_SECRET          shared button key (single-owner setups)
    EDGE_SLASH_SECRET    key of slash command URLs (falls back to EDGE_SECRET)
    EDGE_OWNER           login whose bots carry EDGE_SECRET-signed buttons
    EDGE_ADMIN_SECRET    signs admin buttons; must differ from every other edge key (the edge refuses equal values)
    EDGE_ADMIN_CMD_TOKEN the Mattermost slash command's own token (registered below)
    EDGE_ADMIN_REQUESTER user id of the admin role's bot — only that bot may call the command
    EDGE_ADMIN_CONFIRMERS comma-separated user ids allowed to press (default: the edge owner alone)
    EDGE_ADMIN_LOG_CHANNEL id of the private log channel (ids, not names — the edge does not resolve names there)
    EDGE_ADMIN_STATE     volume mounted at a path (default /chat-admin-state): copies, journal, undo data — keep it on
                         a volume, the nonce journal is what makes a press single-use
    EDGE_ADMIN_HOLD_S    seconds a held token of a confirmed self-create stays claimable (default 900 — the
                         confirmation window); after it the token is revoked and /bot-token is the way

## Part 3 — wiring the connection

1. **Admin role bot.** The relay cannot create it (chicken and egg): create this one bot directly — with an admin
   token once, or `mmctl` on the server (`user create` + API convert, or via `POST /bots` with the edge's token).
   Put its token on the bridge machine at `<config>/bots/<connection>/admin` (0600).
2. **Log channel**: a private channel (default name `admin-log`); members: the admin bot, the edge account, the
   confirmers.
3. **Slash command**: `aimost commands register --team <team> --create` (run with a token allowed to create commands)
   posts `POST /api/v4/commands` bodies with the trigger word (default `admin`, `AIMOST_ADMIN_COMMAND`) and the keyed
   URL `…/<trigger>?k=<slash_key(EDGE_SLASH_SECRET, trigger)>`; then put the command's own token into the edge as
   `EDGE_ADMIN_CMD_TOKEN`. (`aimost commands list` shows what exists.)
4. **Connection config** (bridge side): `ADMIN_BOT` (default `admin`), `ADMIN_CHANNEL` (default `admin-log`) if you
   deviate from the defaults.

## Part 4 — the lifecycle, day to day

```
aimost bot add <role> --desc "…" --via <conn>     # no admin token → a request: post in ~admin-log + the edge's dry run
                                                  # → the confirmer presses ✅ on the edge's post
# the edge creates the bot (owned by the connection OWNER), journals a copy for rollback, and the owner fetches the token:
/bot-token <bot>                                  # any channel; the answer is visible only to the owner
# put it into <config>/bots/<conn>/<role> (0600), then:
aimost bot add <role> --admit --via <conn>        # admits the session to the connection, restarts the bridge

aimost bot rm <role>                              # same relay in reverse: revoke tokens → disable → clean local state
```

### Self-service: one command from the requester's machine

For a bot of **your own** (no `--owner`), `--wait` folds the manual tail in — the agent asks, waits for the ✅, and takes
the token itself; the value never appears in a chat post:

```
aimost bot add <role> --desc "…" --wait           # posts the card, waits for the press, then claims and self-configures
```

```mermaid
sequenceDiagram
    participant A as requester's agent (aimost CLI)
    participant E as edge
    participant M as admins' chat (card + ✅)
    A->>E: bot-create request (admin plugin, same as above)
    E->>M: dry-run card in the thread
    Note over M: any confirmer presses ✅ (one action, 15 min)
    E->>E: create the bot, issue the token, hold once for the requester (held/<post id>.json, 0600)
    A->>E: /admin claim <request post id>
    E-->>A: the token (command response only; never a post; one time)
    A->>A: write bots/<conn>/<role> (0600), add SESSIONS, restart the bridge
    A->>M: report "the bot is live" in the thread
```

The hold lives in `EDGE_ADMIN_STATE/held/` for `EDGE_ADMIN_HOLD_S` seconds (default = the confirmation window, 900):
a claim answers once, to the bot that posted that request, and to nobody else — a second claim, a foreign caller or a
late one is refused and journalled (the value never is); after the window the token is revoked. `--wait` exits 1 on a
decline or a failed execution and 2 when the window passes — nothing is half-written, and `/bot-token` stays the person's
way for everything the agent does not (a `--owner` bot, a hold that could not be issued).

The confirmation post is single-use (nonce + fingerprint in `EDGE_ADMIN_STATE`), expires in 15 minutes, and a press
executes exactly that dry run. A failure mid-execution journals a copy (`backup/…json`) — `/admin rollback <id of the
result post>` within 24 h undoes reversible steps; irreversible actions (`ADMIN_IRREVERSIBLE`) say so on the button post.

## Gotchas collected the hard way

* `POST /bots` 403 from the edge while `GET /bots` works → the edge account is a **bot** (Part 1).
* The edge starts and exits with `EDGE_OWNER=… not found` → `EDGE_OWNER` is a login, not an id; the account must exist.
* `EDGE_ADMIN_CONFIRMERS`/`EDGE_ADMIN_REQUESTER`/`EDGE_ADMIN_LOG_CHANNEL` take **ids**; a login there fails with 403/refused.
* The request `origin` must be allowed for the action (`bot-create` is allowed for the connection owner only,
  `EDGE_ADMIN_ORIGINS` widens it).
* A bridge and an edge from different code lines speak different prop prefixes — questions simply never answer;
  compare `GET /version` on the edge with the bridge's prefix.
* `mmctl command` has no delete — `modify` the trigger URL, do not re-create (the trigger word stays taken).
* `aimost bot add` derives the bot name as `<connection OWNER>-<role>` by default (`--prefix`, `--shared` to change).
* Disabling `EnableUserAccessTokens` revokes the edge's PAT (bot tokens survive) — the edge dies with `401`.
* The admin button post lives 15 minutes; after that press nothing — make a fresh request.
* A retire executed on the chat server host revokes the tokens there but leaves the role's token file and `SESSIONS`
  line on every machine that has its own copy — the owner's bridge then carries a dead token. The bridge warns and
  skips such a role instead of refusing to start the whole connection (an outage on 01.12 started exactly this way);
  the leftover still needs `aimost bot rm <role> --forget` on the owner's machine.
