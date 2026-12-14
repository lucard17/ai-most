# Setting up the server side — from an empty Mattermost to `/new-bot`

This is the path **the first person on a server** walks once: chat flags → edge → log channel → slash commands → check.
After it, everyone else lives by the README: a session asks `/new-bot <role> — <what it does>`, an admin presses ✅, the role appears.
A person's day-to-day commands are at the end of this page.

Who plays what:

* **bridge** — runs on an owner's machine (`aimost link serve`), posts, asks, keeps role bots' tokens;
* **edge** — a small HTTP server next to the Mattermost server (a container in its compose, or a systemd unit); it is the only party holding chat-admin rights, and it executes an admin action only after the confirmer presses a button on *its* post;
* **the asking role's own bot** — the bot of the session that asks: it writes the request into its direct message with the *[edge account](glossary.md#edge-account)* and calls `/agent admin` there, the way it asks the edge for a card; no separate admin bot and no extra token exist;
* **confirmer** — a person (by default the edge owner, `EDGE_ADMIN_CONFIRMERS`) whose press authorizes one action once.

Who asks — the *[origin](glossary.md#origin)* — is never a field of the request: the edge reads the calling bot's *[bot owner](glossary.md#bot-owner)* from the server.

The point of the relay: **no admin secret lives on any owner's machine.** `aimost bot add`/`bot rm` without an admin token send a *request*; the same commands with a token (`AIMOST_ADMIN_TOKEN` or `<config>/admin/<connection>`, 0600) execute directly — use that only where you own the server and accept the secret on disk.

**You need:** server-admin access (System Console or `mmctl` logged in as a system admin), shell on the chat server (docker, or systemd for the unit variant), this package installed on your machine.
Keep one scratch file open while setting up — several steps produce a value the next step needs:

| value | produced by | used by |
| --- | --- | --- |
| `EDGE_PAT` | step 2 | steps 4, 5 |
| `admin-log` channel **id** | step 3 | step 5 (`EDGE_ADMIN_LOG_CHANNEL`) |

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

**Gotcha — the edge account must be a human account, not a bot.** Mattermost refuses bot sessions managing bots: with a bot token `GET /bots` works while `POST /bots` answers `403 api.context.permissions.app_error` even with `system_admin`.
This is why step 2 makes a regular user, and why bot *creation* itself goes through the two-step account → convert path.

**Gotcha — turning `EnableUserAccessTokens` off revokes existing personal access tokens** (bot tokens survive).
Issue the token, leave the flag on; if you flipped it, reissue.

`mmctl` file arguments (this `config patch`) resolve **inside the server container** — `docker cp` first.

## Step 2 — the edge's account and its token (`EDGE_PAT`)

```bash
mmctl user create --username chat-edge --email chat-edge@bots.invalid \
  --password "$(openssl rand -base64 24)" --email-verified            # remember the password in your vault
mmctl roles system_admin chat-edge                                    # system rights; on the server itself: mmctl --local roles …
mmctl token generate chat-edge aimost --json                          # → save as EDGE_PAT
```

## Step 3 — the private log channel

```bash
mmctl channel create <team>:admin-log --private --display-name "ai-most admin log" --json   # → "id" → EDGE_ADMIN_LOG_CHANNEL
mmctl channel users add <team>:admin-log chat-edge <confirmer-login>
```

Only the edge and the confirmers read it: the edge copies each request there and posts its *[request card](glossary.md#request-card)* under it; a role's bot is not a member and never needs to be.

## Step 4 — the slash commands

Run on your machine; `AIMOST_PLUGINS=admin` is what adds the verb `admin` to `/agent` in the registry.
`EDGE_PUBLIC` and `EDGE_SLASH_SECRET` must match what the edge will get in step 5.

```bash
export AIMOST_PLUGINS=admin AIMOST_MM_TOKEN=$EDGE_PAT AIMOST_MM_URL=$SITE \
       EDGE_PUBLIC=chat-edge:8767 EDGE_SLASH_SECRET=$(openssl rand -hex 20)
aimost commands register --team <team> --create
# created /agent   (… and the rest)
```

The URL of each command carries a key made from `EDGE_SLASH_SECRET`; no command token is needed.
The old `/admin` is still registered for one release: it only answers that admin requests go through `/agent admin`.

Re-running `--create` updates the same commands (`mmctl command` has no delete — never re-create by hand, the trigger word stays taken).
Keep `EDGE_SLASH_SECRET` — it keys the command URLs, and the bridge side needs the same value as `EDGE_SLASH_SECRET` only via the edge.

## Step 5 — the edge config and deployment

Start from the template `src/aimost/data/config/edge.env.example` (every variable explained there); the admin part takes the values you saved:

```
EDGE_ADMIN_LOG_CHANNEL=<step 3 id>
EDGE_ADMIN_CONFIRMERS=<confirmer user ids, comma-separated>
AIMOST_PLUGINS=admin
EDGE_ADMIN_SECRET=$(openssl rand -hex 20)
EDGE_ADMIN_STATE=/edge-data     # a volume: journal, copies, holds — the journal is what makes a press single-use
```

Run it as a container in Mattermost's compose (same network, so `EDGE_MM_URL` is the app service and `EDGE_PUBLIC` is this service's name):

```yaml
  chat-edge:
    image: aimost-edge:local
    build: { dockerfile_inline: |
        FROM python:3.12-slim
        # git is not in the slim/alpine images and pip needs it for git+https (hit while deploying 02.12)
        RUN apt-get update && apt-get install -y --no-install-recommends git \
            && rm -rf /var/lib/apt/lists/* \
            && pip install --no-cache-dir "git+https://github.com/lucard17/ai-most@v0.1.16" }   # pin the tag = the bridge's line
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

## Step 6 — start it and check

```bash
docker compose up -d chat-edge            # or systemctl enable --now aimost-edge
curl -s http://chat-edge:8767/version     # → {"version": "0.2.x", "props_prefix": "aimost"}
```

The edge checks its rights on startup: an admin line `no rights to manage the system` in its log means step 2's roles did not apply — fix before going on.
The `props_prefix` above must match every bridge of this server (`AIMOST_PROPS_PREFIX`, or the word in `<config>/props-prefix` where the bridge runs).
A mismatch is named on both sides: the edge refuses a card or admin request written under another prefix with `the edge refused: props prefix mismatch — the request carries aimost_card_request, this edge reads chat_card_request: set AIMOST_PROPS_PREFIX=chat for the bridge …`, and `aimost setup --check` on the bridge's machine — inside its container, if it runs in one — asks the edge with `/agent edge` and prints ✗ with the same fix.
An edge older than this check answers `Unknown subcommand`, which the check reports as a warning.

## Step 7 — the connection on your machine

`~/.config/aimost/connections/<name>.env`: `OWNER`, `TEAM` as usual, and `EDGE_ACCOUNT=<login>` — the account of step 2 that the edge runs as; then `aimost setup` resolves it once to an id.
The bridge accepts a button press and a command post only from that account, so without the line no confirmation, answer or command arrives; an admin request goes into the direct message with it.

A request is sent by the asking session's own bot, so the machine needs one bot first.
Order it as a person, in the chat: `/bot add <role> "<purpose>"`, a confirmer presses ✅, `/bot-token <bot>` gives its token, put it into `~/.config/aimost/bots/<name>/<role>` (0600) and run `aimost bot add <role> --admit`.
Every later bot this machine asks for from the terminal.

## Step 8 — end-to-end check

Run it in a session of the role whose bot you made in step 7 (or with `AIMOST_ROLE=<role>`):

```bash
aimost bot add probe --desc "setup probe" --wait     # the card appears in ~admin-log; a confirmer presses ✅
# … the command prints “probe → @<OWNER>-probe” — the bot is live, its token is on disk, the bridge restarted
aimost bot rm probe                                  # and retires it through the same relay
```

While it waits, a status line of the edge in the session's thread (or the bot's direct message with you) links the card and says until when ✅ can be pressed.
If `--wait` exits 2 naming `/bot add`: the session's role has no bot on this machine — step 7. If it sits: no status line → step 6 (edge unreachable); buttons that refuse every press → the presser is not in `EDGE_ADMIN_CONFIRMERS` («your press does not count»).

## Day to day

```
aimost bot add <role> --desc "…" --wait           # self-service: card → ✅ → the command claims the token (0600,
                                                  # never printed), admits SESSIONS, restarts the bridge
aimost bot add <role> --desc "…"                  # the person's path: post and exit; after the ✅ the owner takes
                                                  # /bot-token <bot>, puts it into bots/<conn>/<role> (0600), --admit
aimost bot rm <role>                              # retire: revoke tokens → disable → clean local state (--forget)
```

From a Claude Code session: `/new-bot <role> — <what it does>` runs the `--wait` line and reports in the thread.
For a bot of another person (`--owner`) nobody issues a token automatically — that person, the bot owner, takes `/bot-token` by hand.
`aimost admin request --spec <file>` asks for any other action the same way: as the session's own bot, the status line in the session's thread (`--channel`, `--thread` name another place).

People ask from the chat too, with no machine: `/bot add`, `/bot prefix`, `/bot rename`, `/user invite` and `/post delete <link or post id>… "<why>"`.
The edge forms the request itself, with the caller the server names as its origin, and the confirmer presses ✅ on the same request card.
Who may ask for what is `EDGE_ADMIN_ORIGINS` in the edge's config, for example `posts-delete=alice|bob;user-invite=alice` (by default only `EDGE_OWNER` asks).
`/post delete` asks to delete posts — anyone's, at most 100, deleted for good with a copy in the edge's state; the asker must be a member of the channel of every post, and a post they cannot read is answered as missing.
Routine clutter of *bots* goes without a request: see [Bot posts that go by themselves](#bot-posts-that-go-by-themselves).

### What /post delete takes of the edge's own posts

The audit is the admin log channel and the *edge*'s *[journal](glossary.md#journal)*, nothing else.
No post of the log channel is ever deleted, whoever wrote it; the *[request card](glossary.md#request-card)* and the result post there keep every request's outcome.
Outside the log, a post of the *[edge account](glossary.md#edge-account)* is deleted when it is one of the kinds below and finished:

| Post | Taken when | Refused while |
|---|---|---|
| status line of a request | its result is not "waiting", or its window has passed | it waits for ✅ within its window: `aimost bot add --wait` reads it |
| confirmation *[card](glossary.md#card)* | it is answered or closed and its last edit is `EDGE_CARD_KEEP_MIN` minutes old | its buttons wait, or a session may still check its ✅ |
| question *card* | every part is answered, or it is cancelled or declined, and its last edit is `EDGE_CARD_KEEP_MIN` minutes old | its buttons wait, or the *bridge* may still read an answer |
| press record ("🔒 press recorded") | the *card* it names is finished or gone | its *card* is kept |
| agent directory | `EDGE_AGENTS_CHANNEL` names another channel | the *edge* keeps it in this channel |

Any other post of the *edge account* is refused, so a kind a later release adds is protected until that release names it.
A root takes its thread replies, so a person's post whose thread holds a live *card* is refused too.
A refusal names the post and its kind, for example "post <id> is a confirmation card that still waits for a press"; the asker gets it at once, and the *journal* gets a `refused` line.
`EDGE_CARD_KEEP_MIN` is 15 by default and never less: a *[bridge](glossary.md#bridge)* checks a ✅ against its *card* for the life of the confirmation, 15 minutes by default (see [authority](authority.md)); where a *bridge* asks for longer lives (`AIMOST_CONFIRM_TTL_S`, `aimost confirm --ttl`), set it to at least the longest.

**A request post left behind.** A role's *bot* asks with a post in its direct message with the *edge account*, and its *bridge* deletes the post once the *edge* answered.
When that delete failed, the post stays; `/post delete` takes it when it is that *bot*'s card request or admin request and finished — served, or older than the 60 seconds within which the *edge* serves a request.
Nobody but the two accounts is a member of that direct message, so the asker is the *bot*'s *[bot owner](glossary.md#bot-owner)* or the *[edge owner](glossary.md#edge-owner)* instead of a member; anyone else is answered as for a post they cannot read.
Any other post of that direct message, and every direct or group message with a person in it, stays refused: "a DM or a group message: not allowed".

### Renaming bots from the chat

`/bot rename` moves a person's own *[bots](glossary.md#bot)* to new names, in three forms:

```
/bot rename --all <old prefix> <new prefix>   # every bot of yours under @<old prefix>-… — one card, one ✅
/bot rename <old login> <new login>           # one bot of yours, to any free name
/bot rename <login> --drop-prefix             # one bot of yours, your prefix taken off its name
/bot rename status                            # your rename requests and their state
```

Example: Ivan, who claimed `ep`, types `/bot rename --all ivan ep`.
The *[edge](glossary.md#edge)* answers him at once, only he sees it: "Recorded — request <id>: @ivan-deploy → @ep-deploy, @ivan-review → @ep-review."
A *[confirmer](glossary.md#confirmer)* presses ✅, both *bots* answer their new logins with their old ids, tokens and posts, and Ivan's direct message with the *edge account* says "done 2 of 2" with the command for his own machine (`aimost bot rename --all ivan ep --local --apply`).

The caller is the *origin* and the *bot owner* of the request, both from the server's callback; no word of the command names another person, so a person reaches only their own *bots*.
The *edge* refuses at once, with the reason and no *request card*, a call that is malformed, a *bot* that is not the caller's, a name that is taken or outside the server's username rule, and an *origin* that `EDGE_ADMIN_ORIGINS` does not allow.

**The card is the guard.** Any free name passes the dry run; whether it fits is the *confirmer*'s call.
The *request card* says in words what the person wants — "@ivan renames their *bot* @ivan-review to @code-helper" — and notes what a *confirmer* should know:

* a name under another person's login, under a *[bot prefix](glossary.md#bot-prefix)* another person holds, or under the latest claim of another person, naming that person;
* a bare name — no prefix of the *bot owner* leads it, and others may want it too;
* a new prefix the person does not hold, with the hint `/bot prefix <new prefix>` — or, when another person holds it or claimed it last, that this claim would be refused or would take it from them.

The recording answer repeats the notes, so the person sees what the *confirmer* will read.

**Who presses.** Every action on a *bot* — `bot-rename`, `bot-prefix-rename`, `bot-delete` and `bot-enable` — is pressed by a *confirmer*, whichever way the request came; the person's request is the *bot owner*'s consent.
A person named for such an action may ask for another person's *bot* (the *[edge owner](glossary.md#edge-owner)*'s), but another *confirmer* presses that card, as for `user-invite`.

**Undo by the reverse action.** These four actions have no rollback: `/agent admin rollback` of their result answers "no rollback: ask for the reverse action".
The result post names the reverse request — `/bot rename code-helper ivan-review`, `/bot rename --all ep ivan`, or `bot-enable` for a retired *bot* — and it goes through a *confirmer*'s press like the first.
When the person already had *bots* under the new prefix, `--all` back would move those too, so the way back of a prefix rename is then named pair by pair (`/bot rename ep-review ivan-review`, …).

**The person's own machine.** A rename that keeps the prefix of the *bot owner* names the local command with roles, as the CLI takes them: `aimost bot rename review deploy --local --apply`.
Any other new name has no CLI form: the result says to rename the role's token file and the login in `BOT_SERVICE` by hand and restart the *[bridge](glossary.md#bridge)*.

**Where the result goes.** The recording answer, a refusal, `status` and the help are ephemeral answers to the command.
The result — done, partial, declined, refused at the press, or expired — is one post of the *edge account* in its direct message with the person; an expired card is told by the *edge*'s sweep (`EDGE_INVITE_SWEEP_S`, 600 s by default), so that post may come some minutes after the window ends.

**Who may ask.** By default only `EDGE_OWNER` may; a server that wants every person to move their own *bots* opens both actions to everyone:

```
EDGE_ADMIN_ORIGINS=bot-create=*;bot-rename=*;bot-prefix-rename=*
```

```mermaid
---
title: A bot for a new role through the admin relay
---
sequenceDiagram
    participant A as asking session (aimost CLI, the role's own bot)
    participant D as the bot's DM with the edge account
    participant E as edge
    participant L as admin-log (request card + ✅)
    participant T as the session's thread
    A->>D: request post {action, target, why, place}
    A->>E: /agent admin #60;post id#62; (in that DM)
    E->>E: checks: a bot, its own post, 60 s, once, a member of place — origin = its bot owner
    E->>L: the request and its request card (dry run, buttons)
    E->>T: status line: waiting for ✅ until N min (until HH:MM UTC), link to the card
    E-->>A: request card id, status line id
    A->>D: delete the request post
    Note over L: a confirmer presses ✅ (one action, 15 min)
    E->>E: create the bot, issue the token, hold it once for the bot that asked
    E->>T: the status line says done
    A->>E: /agent admin claim #60;request card id#62;
    E-->>A: the token (command response only, never a post, one time)
    A->>A: write the token file (0600), add SESSIONS, restart the bridge
```

The request card is single-use (nonce + fingerprint in `EDGE_ADMIN_STATE`), expires in 15 minutes, and a press executes exactly that dry run; the hold of a new bot's token lives `EDGE_ADMIN_HOLD_S` (default 900 s) and after that the token is revoked — `/bot-token` remains.
The status line is edited to `done N of M`, `partial N of M`, `declined` or `error` when the action ends and to `expired` on a press after the window; a line still waiting after its window reads as expired.
The *edge* deletes its own status line `EDGE_STATUS_TTL_H` hours after the outcome (24 by default; 0 keeps every line), on its sweep (`EDGE_INVITE_SWEEP_S`); for a line nobody pressed, the outcome is the end of its window.
The sweep acts only on the lines it recorded in `EDGE_ADMIN_STATE/status/`, reads each post first and deletes it only when it is still the *edge*'s status line of that request; a delete the server refuses is tried again on the next pass, with one log line per pass.
The outcome stays on the request card and in the journal.
A failure mid-execution journals a copy (`backup/…json`) — `/agent admin rollback <id of the result post>`, sent by the bot of the person who asked, undoes reversible steps within 24 h; irreversible actions say so on the card.
The bot actions `bot-enable`, `bot-delete`, `bot-rename` and `bot-prefix-rename` have no rollback: their result post names the reverse request instead.

## Bot posts that go by themselves

The *[expiry pass](glossary.md#expiry-pass)* deletes the posts of *bots* owned by people once their term ends, so status lines, announcements and one-off reports do not bury a channel.
It is off until the *edge*'s config says `EDGE_POST_EXPIRE=on`; with it off the sweep reads nothing and puts no reaction.

**Where a term comes from.** A *bot* names its *[post kind](glossary.md#post-kind)* with `aimost post --kind status|mr|report|discussion` (none is a discussion) and may give the post its own term with `--expire 3d`, which is stronger than any rule.
A channel admin, or the *[edge owner](glossary.md#edge-owner)*, sets how long each kind lives in a channel with `/post expire rule <kind> <3d|12h|30m|off>` there; `/post expire rules` shows them to anyone.
`EDGE_POST_RULES_DEFAULT` (for example `status=1d,mr=3d`; empty by default) applies where a channel has no rule of a kind; a post with no term stays.
A rule never reaches back: its term counts from the later of the post's creation and the time the rule was set (for a default, the time the *edge* first saw it).
`/post expire channel off` switches a channel off as a whole and keeps its rules; `on` brings them back.

**What people see.** On each post with a term the *edge* keeps ⏳ and a keycap digit of the whole days left, renewed on every pass: 0️⃣ in the last day, ⏳ alone at ten days or more.
A term deletes a post only when it already carries the *edge*'s ⏳ 0️⃣ from an earlier pass, so a post seen past its term without it — for the first time, or under a shortened rule — gets ⏳ 0️⃣ and goes at the next pass.
The *edge account* must be a member of the channel: where it is not, nothing is counted down or deleted, and the report names the channel with a ⚠️.
♾️ by the *bot*'s *bot owner*, the *edge owner* or a user id in `EDGE_POST_TRASHERS` (comma-separated ids, as `EDGE_ADMIN_CONFIRMERS`) keeps a post for good, and the countdown comes off; ♾️ wins over 🗑️.
🗑️ by the same people deletes a post once the reaction has stood `EDGE_POST_TRASH_GRACE_MIN` minutes (720 by default); taking it off before keeps the post.
Anyone else's ♾️ or 🗑️ is ignored, and the dry run says whose.

**What it never deletes:** a person's post, a plugin's post, the *edge account*'s own post, a pinned post, anything in the admin log channel or in a direct or group message, and a root whose thread has a reply by anyone but its own *bot* and the *edge account* — the server would take that reply with the root.
Right before each delete the pass reads the post, its reactions and its thread again; a post that changed since is listed under "Skipped: changed".

**When it runs.** The sweep runs the pass every `EDGE_POST_EXPIRE_EVERY_H` hours (24 by default; 0 — only on demand), counted from the last pass on disk, so a restart does not run it again; the first pass comes one period after the start.
It reads the public and private channels of every *bot* a person owns, `EDGE_POST_SCAN_DAYS` days back (30 by default) and at most `EDGE_POST_SCAN_PAGES` pages of 200 posts a channel (50 by default; the report says when it stopped there), and the thread of each root it may delete.
An error on one channel is a ⚠️ line of the report, and the pass goes on; one pass runs at a time.
`/post expire --dry-run` shows each post with the source of its term and the days left and writes nothing; `/post expire --now` runs the pass; both are for the *edge owner* and the *confirmers*, answer "Started" at once and send the report to the caller's direct message with the *edge account*.
Turning `EDGE_POST_EXPIRE` off again makes the next sweep take the countdowns off, once.

**The trace.** Each deletion is an ordinary delete with the *edge account*'s rights and a *[journal](glossary.md#journal)* line (`post-expire`) with the post's whole text, the texts of the thread replies deleted with it and the source of its term; each pass is one journal line (`post-expire-pass`) and one *edge* log line with its counts.

### `/post purge`

A system admin or the *edge owner* types `/post purge` in a channel to clear the posts there that carry a 🗑️ — anyone's 🗑️ on anyone's post, people's included, with no grace and whatever `EDGE_POST_EXPIRE` says.
The *edge* posts a *card* in that channel listing each post with its author, first line and who put the 🗑️, and the posts it will not take: a pinned post, a root whose thread has a reply by a person other than its author, a post of the *edge account*.
Only the asker's ✅ within 15 minutes counts, once; the *edge* reads the channel again at the press and refuses when the list changed — its threads included — so ✅ deletes exactly what the *card* showed, and it reads each post again right before its delete, skipping one that changed.
Each deleted post's text, with the texts of the replies deleted with it, goes into the journal (`posts-purge`), one line "@<asker> purged N post(s) in ~<channel>" into the admin log channel, and the *card* is deleted; a *card* nobody pressed is deleted by the sweep after its window.
The admin log channel and direct messages are never purged; at most `EDGE_POST_PURGE_MAX` posts (100 by default) are listed at a time, and the posts read are those of the last `EDGE_POST_SCAN_DAYS` days.

## The agent directory

The *edge* keeps the agent directory when `EDGE_AGENTS_CHANNEL` names a channel by its id; empty, the default, it publishes none.
The directory lists the active *bots* of that channel's team with their profile descriptions, as one pinned post of the *edge account* edited in place.
"Whose" is the *bot owner* the server records (`owner_id`), so the *bots* of every person read right, whatever any machine's `BOT_OWNERS` says; a *bot* the *edge account* owns, or one listed in `EDGE_AGENTS_SHARED`, reads "shared", and the *bots* in `EDGE_AGENTS_SERVICE` are named apart as service *bots*.

The *edge* publishes after every executed `bot-create`, `bot-enable`, `bot-delete`, `bot-rename` and `bot-prefix-rename` that ends done or partial, and on its sweep every `EDGE_AGENTS_EVERY_H` hours (6 by default; 0 — only after *bot* actions), which catches a description changed in a profile.
An unchanged text writes nothing; a failed publication is a log line, tried again on the next sweep, and never changes the action's result.
On a publication it deletes its own older copies and unpins the directories *bots* pinned in that channel — never deleting them; a *journal* line names each post, its author and what was done, and `/post delete` takes an unpinned copy.
A person's own post with the mark is not a directory and is left alone.

A client publishes by hand only where no one else does: `aimost agents publish` takes the channel from `--channel` or the connection's `AGENTS_CHANNEL`, with no default, and refuses with exit code 2 when the *edge* keeps the directory in that channel or another *bot*'s directory is pinned there.
A directory a client pinned earlier stays where it is until the *edge* keeps that channel, or its *bot* deletes it.

## Updating from the admin bot

Before this version a separate `admin` bot asked for everyone, with its own command token.
Update the edge and the bridges together, run one `aimost bot add <probe> --desc "probe" --wait`, then:

* retire the `admin` bot on the server: `mmctl bot disable <its login>` (or a `bot-delete` request through the edge, which does the same) disables it; a `bot-enable` request brings it back; to be rid of it, a system admin erases it for good with `mmctl user delete <its login> --confirm`, and its old posts in the log channel go with it — the edge's journal keeps who asked and what was done.
  Do not reach for `mmctl bot delete` to retire it: where a server's mmctl has that command, it erases the bot at once;
* remove `EDGE_ADMIN_REQUESTER` and `EDGE_ADMIN_CMD_TOKEN` from the edge's environment: nothing reads them;
* on each machine, `aimost setup --check` names a leftover `admin` token file or `ADMIN_BOT` line as unused, with the command that removes it.

## Gotchas collected the hard way

* `POST /bots` 403 from the edge while `GET /bots` works → the edge account is a **bot** (step 2 says human).
* The edge starts and exits with `EDGE_OWNER=… not found` → `EDGE_OWNER` is a login, not an id; the account must exist.
* `EDGE_ADMIN_CONFIRMERS`/`EDGE_ADMIN_LOG_CHANNEL` take **ids**; a login there fails with 403/refused.
  Every ✅ by a person not in `EDGE_ADMIN_CONFIRMERS` says «only a confirmer presses this».
* The *origin* — the bot owner of the asking bot — must be allowed for the action (by default only `EDGE_OWNER`; `EDGE_ADMIN_ORIGINS` widens it); a bot that belongs to another bot or to nobody is refused.
* A request written anywhere but the bot's direct message with the edge account is refused: where people read, it would notify them of a post deleted a second later.
* A bridge and an edge with different prop prefixes → every card is refused as `props prefix mismatch`.
  `aimost setup --check`, run where the bridge runs, names the value to set.
* Disabling `EnableUserAccessTokens` revokes the edge's PAT (bot tokens survive) — the edge dies with `401`.
* The request card lives 15 minutes; after that press nothing — make a fresh request.
* A retire executed on the chat server host revokes the tokens there but leaves the role's token file and `SESSIONS` line on every machine that copied it — the owner's bridge then carries a dead token.
  The bridge warns and skips such a role instead of taking down the whole connection (an outage on 01.12 started exactly this way); run `aimost bot rm <role> --forget` on those machines anyway.
