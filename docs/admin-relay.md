# Setting up the server side — from an empty Mattermost to `/new-bot`

This is the path **the first person on a server** walks once: chat flags → edge → admin bot → slash command → check.
After it, everyone else lives by the README: a session asks `/new-bot <role> — <what it does>`, an admin presses ✅,
the role appears. A person's day-to-day commands are at the end of this page.

Who plays what:

* **bridge** — runs on an owner's machine (`aimost link serve`), posts, asks, keeps role bots' tokens;
* **edge** — a small HTTP server next to the Mattermost server (a container in its compose, or a systemd unit); it is
  the only party holding chat-admin rights, and it executes an admin action only after the confirmer presses a button
  on *its* post;
* **admin role bot** — posts requests and the slash call into a private log channel;
* **confirmer** — a person (by default the edge owner, `EDGE_ADMIN_CONFIRMERS`) whose press authorizes one action once.

The point of the relay: **no admin secret lives on any owner's machine.** `aimost bot add`/`bot rm` without an admin
token send a *request*; the same commands with a token (`AIMOST_ADMIN_TOKEN` or `<config>/admin/<connection>`, 0600)
execute directly — use that only where you own the server and accept the secret on disk.

**You need:** server-admin access (System Console or `mmctl` logged in as a system admin), shell on the chat server
(docker, or systemd for the unit variant), this package installed on your machine. Keep one scratch file open while
setting up — several steps produce a value the next step needs:

| value | produced by | used by |
| --- | --- | --- |
| `EDGE_PAT` | step 2 | steps 5, 6 |
| admin bot's **user id** | step 3 | step 6 (`EDGE_ADMIN_REQUESTER`) |
| admin bot's **token** | step 3 | your machine (`~/.config/aimost/bots/<conn>/admin`) |
| `admin-log` channel **id** | step 4 | step 6 (`EDGE_ADMIN_LOG_CHANNEL`) |
| `EDGE_ADMIN_CMD_TOKEN` | step 5 | step 6 |

## Step 1 — server settings

```bash
cat > patch.json <<'EOF'
{"ServiceSettings": {
  "EnableBotAccountCreation": true,
  "EnableUserAccessTokens": true,
  "AllowedUntrustedInternalConnections": "chat-edge"
}}
EOF
docker cp patch.json <mattermost-container>:/tmp/patch.json
mmctl config patch /tmp/patch.json && mmctl config reload
```

| Setting | Why |
| --- | --- |
| `EnableBotAccountCreation = true` | the relay creates bots |
| `EnableUserAccessTokens = true` | the edge signs in with a **personal** access token (step 2) |
| `AllowedUntrustedInternalConnections` includes the edge's hostname | slash commands and button presses are server → edge calls inside the compose network |

Registration should be closed (or invite-only): with the PAT flag on, any *registered* account can mint PATs.

**Gotcha — the edge account must be a human account, not a bot.** Mattermost refuses bot sessions managing bots: with
a bot token `GET /bots` works while `POST /bots` answers `403 api.context.permissions.app_error` even with
`system_admin`. This is why step 2 makes a regular user, and why bot *creation* itself goes through the two-step
account → convert path.

**Gotcha — turning `EnableUserAccessTokens` off revokes existing personal access tokens** (bot tokens survive).
Issue the token, leave the flag on; if you flipped it, reissue.

`mmctl` file arguments (this `config patch`) resolve **inside the server container** — `docker cp` first.

## Step 2 — the edge's account and its token (`EDGE_PAT`)

```bash
mmctl user create --username chat-edge --email chat-edge@bots.invalid \
  --password "$(openssl rand -base64 24)" --email-verified --json     # remember the password in your vault
# system roles: mmctl has no command for it, the API does (any host that can reach the server):
curl -s -X PUT "$SITE/api/v4/users/$(mmctl user search chat-edge --json | jq -r '.[0].id')/roles" \
  -H "Authorization: Bearer $ADMIN_PAT" -H 'Content-Type: application/json' \
  -d '{"roles": "system_user system_admin"}'
mmctl token generate chat-edge aimost --json                          # → save as EDGE_PAT
```

(`$EDGE_PAT_ADMIN` — any admin token you have at hand, e.g. an existing sysadmin's PAT; the roles call just needs
admin rights.)

## Step 3 — the admin role's bot (chicken and egg: this one bot you make by hand)

Name it `<OWNER>-admin` — the default naming `aimost bot add` uses for your role bots; nothing depends on the name
itself.

```bash
mmctl bot create <OWNER>-admin --display-name "ai-most admin" --json
# → "user_id": save as EDGE_ADMIN_REQUESTER
mmctl token generate <OWNER>-admin aimost --json
# → the token: on YOUR machine, `~/.config/aimost/bots/<connection>/admin`, mode 0600 — the file name is the role
```

## Step 4 — the private log channel

```bash
mmctl channel create <team>:admin-log --private --display-name "ai-most admin log" --json   # → "id" → EDGE_ADMIN_LOG_CHANNEL
mmctl channel users add <team>:admin-log <OWNER>-admin chat-edge <confirmer-login>
```

## Step 5 — the slash commands

Run on your machine; `AIMOST_PLUGINS=admin` is what makes the `/admin` command exist in the registry at all.
`EDGE_PUBLIC` and `EDGE_SLASH_SECRET` must match what the edge will get in step 6.

```bash
export AIMOST_PLUGINS=admin AIMOST_MM_TOKEN=$EDGE_PAT AIMOST_MM_URL=$SITE \
       EDGE_PUBLIC=chat-edge:8767 EDGE_SLASH_SECRET=$(openssl rand -hex 20)
aimost commands register --team <team> --create
# created /admin
# EDGE_ADMIN_CMD_TOKEN=AbCdEf…          ← save for step 6
```

Re-running `--create` updates the same commands (`mmctl command` has no delete — never re-create by hand, the trigger
word stays taken). Keep `EDGE_SLASH_SECRET` — it keys the command URLs, and the bridge side needs the same value as
`EDGE_SLASH_SECRET` only via the edge.

## Step 6 — the edge config and deployment

Start from the template `src/aimost/data/config/edge.env.example` (every variable explained there); the admin part
takes the values you saved:

    EDGE_ADMIN_CMD_TOKEN=<step 5>   EDGE_ADMIN_REQUESTER=<step 3 id>   EDGE_ADMIN_LOG_CHANNEL=<step 4 id>
    EDGE_ADMIN_CONFIRMERS=<confirmer user ids, comma-separated>
    AIMOST_PLUGINS=admin            EDGE_ADMIN_SECRET=$(openssl rand -hex 20)
    EDGE_ADMIN_STATE=/edge-data     # a volume: journal, copies, holds — the journal is what makes a press single-use

Run it as a container in Mattermost's compose (same network, so `EDGE_MM_URL` is the app service and `EDGE_PUBLIC`
is this service's name):

```yaml
  chat-edge:
    image: aimost-edge:local
    build: { dockerfile_inline: |
        FROM python:3.12-slim
        RUN pip install --no-cache-dir "git+https://github.com/lucard17/ai-most@v0.1.15" }   # pin the tag = the bridge's line
    command: ["python", "-m", "aimost", "edge", "serve"]
    env_file: [/etc/aimost-edge/edge.env]
    volumes: [edge-data:/edge-data]
    restart: unless-stopped
```

Or, without docker, a system unit on the chat server (pip-install the same line):

```ini
# /etc/systemd/system/aimost-edge.service
[Service]
EnvironmentFile=/etc/aimost-edge/edge.env
ExecStart=/usr/bin/python3 -m aimost edge serve
User=aimost-edge
Restart=always
```

## Step 7 — start it and check

```bash
docker compose up -d chat-edge            # or systemctl enable --now aimost-edge
curl -s http://chat-edge:8767/version     # → {"version": "0.1.x", "prefix": "aimost", …}
```

The edge checks its rights on startup: an admin line `no rights to manage the system` in its log means step 2's
roles did not apply — fix before going on. A bridge and an edge from different code lines speak different prop
prefixes and questions simply never answer — the `prefix` above must match the bridges (`AIMOST_PROPS_PREFIX`).

## Step 8 — the connection on your machine

`~/.config/aimost/connections/<name>.env`: `OWNER`, `TEAM` as usual; `ADMIN_BOT` (default `admin` — the step-3 token
file name) and `ADMIN_CHANNEL` (default `admin-log`) only if you chose other names.

## Step 9 — end-to-end check

```bash
aimost bot add probe --desc "setup probe" --wait     # the card appears in ~admin-log; a confirmer presses ✅
# … the command prints “probe → @<OWNER>-probe” — the bot is live, its token is on disk, the bridge restarted
aimost bot rm probe                                  # and retires it through the same relay
```

If `--wait` sits: the card without buttons → step 7 (edge unreachable); buttons that refuse every press → the presser
is not in `EDGE_ADMIN_CONFIRMERS` («your press does not count»).

## Day to day

```
aimost bot add <role> --desc "…" --wait           # self-service: card → ✅ → the command claims the token (0600,
                                                  # never printed), admits SESSIONS, restarts the bridge
aimost bot add <role> --desc "…"                  # the person's path: post and exit; after the ✅ the owner takes
                                                  # /bot-token <bot>, puts it into bots/<conn>/<role> (0600), --admit
aimost bot rm <role>                              # retire: revoke tokens → disable → clean local state (--forget)
```

From a Claude Code session: `/new-bot <role> — <what it does>` runs the `--wait` line and reports in the thread.
For a bot of another person (`--owner`) nobody issues a token automatically — that owner takes `/bot-token` by hand.

```mermaid
sequenceDiagram
    participant A as requester's agent (aimost CLI)
    participant E as edge
    participant M as admins' chat (card + ✅)
    A->>E: bot-create request (admin plugin)
    E->>M: dry-run card in the thread
    Note over M: any confirmer presses ✅ (one action, 15 min)
    E->>E: create the bot, issue the token, hold it once for the requester (0600, window-bound)
    A->>E: /admin claim #60;request post id#62;
    E-->>A: the token (command response only, never a post, one time)
    A->>A: write the token file (0600), add SESSIONS, restart the bridge
    A->>M: report "the bot is live" in the thread
```

The confirmation post is single-use (nonce + fingerprint in `EDGE_ADMIN_STATE`), expires in 15 minutes, and a press
executes exactly that dry run; the hold of a new bot's token lives `EDGE_ADMIN_HOLD_S` (default 900 s) and after that
the token is revoked — `/bot-token` remains. A failure mid-execution journals a copy (`backup/…json`) —
`/admin rollback <id of the result post>` within 24 h undoes reversible steps; irreversible actions
(`ADMIN_IRREVERSIBLE`) say so on the button post.

## Gotchas collected the hard way

* `POST /bots` 403 from the edge while `GET /bots` works → the edge account is a **bot** (step 2 says human).
* The edge starts and exits with `EDGE_OWNER=… not found` → `EDGE_OWNER` is a login, not an id; the account must exist.
* `EDGE_ADMIN_CONFIRMERS`/`EDGE_ADMIN_REQUESTER`/`EDGE_ADMIN_LOG_CHANNEL` take **ids**; a login there fails with
  403/refused. Every ✅ by a person not in `EDGE_ADMIN_CONFIRMERS` says «only a confirmer presses this».
* The request `origin` must be allowed for the action (`bot-create` is for the connection owner only;
  `EDGE_ADMIN_ORIGINS` widens it).
* A bridge and an edge from different code lines → different prop prefixes; questions never answer. Compare
  `GET /version` with the bridge.
* Disabling `EnableUserAccessTokens` revokes the edge's PAT (bot tokens survive) — the edge dies with `401`.
* The admin button post lives 15 minutes; after that press nothing — make a fresh request.
* A retire executed on the chat server host revokes the tokens there but leaves the role's token file and `SESSIONS`
  line on every machine that copied it — the owner's bridge then carries a dead token. The bridge warns and skips
  such a role instead of taking down the whole connection (an outage on 01.12 started exactly this way); run
  `aimost bot rm <role> --forget` on those machines anyway.
