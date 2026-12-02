# ai-most

A bridge between Claude Code sessions and a Mattermost server, built for teams where several AI agents work next to people
in the same chat.

- every agent role has its own bot — real authors, mentions and threads work;
- chat posts, mentions, thread replies and reactions land in the session's inbox and reach the session mid-turn or at
  the end of the turn; idle sessions are woken up;
- the sender's role matters: the owner's words carry authority, another agent's or a colleague's do not — a turn started
  by a peer is read-only;
- questions with buttons, confirmation ✅/❌ before dangerous actions, several chat servers, GitLab MR events;
- working hours: a colleague's post that arrives outside them waits and gets a 🌙 "until 10:00" instead of a receipt,
  the owner's posts never wait, and an offline bridge says so on its bots even when the owner's machine cannot.

**Status: 0.1.24.** Ported from a version that runs daily in a private setup; every module is tested,
also against a real disposable Mattermost. Behaviour is specified in [openspec/specs](openspec/specs); why it is built
this way — [docs/decisions.md](docs/decisions.md). Wiring a chat server end to end (edge, admin relay, bot lifecycle)
is nine ordered steps with copy-paste commands — [docs/admin-relay.md](docs/admin-relay.md).

## How it fits together

```mermaid
flowchart LR
    subgraph server[next to Mattermost]
        MM[Mattermost] -- buttons, dialogs, slash commands --> EDGE[aimost edge]
        EDGE -- marks answers in post props --> MM
    end
    subgraph machine[each owner's machine]
        LINK[aimost link] -- events --> INBOX[(inboxes)]
        INBOX -- hooks: mid-turn / end of turn --> CC[Claude Code / Codex sessions]
        DISPATCH[aimost dispatch] -- wakes idle sessions --> CC
        CC -- aimost post / ask / confirm --> MM
    end
    LINK -- websocket + REST, outbound only --> MM
```

- **edge** — a small HTTP server in the chat server's compose: the only thing Mattermost calls. It records button
  presses and dialog answers in the post itself and answers slash commands; it holds no owner's secrets.
- **link** — the bridge on the owner's machine: one bot per role, routing (DMs, mentions, threads, channels a role
  owns), receipts 📬 👀 ⚠️, the loop guard, "Waiting for you".
- **hooks** — deliver inbox events into a running session; guards stop a turn started by a peer from changing anything
  and ask for ✅ before dangerous commands.
- **plugins** — GitLab merge requests (built-in), `/health` and Telegram reminders (optional), your own through
  entry points or `~/.config/aimost/plugins/`.

## Quick start

Needs Python ≥ 3.8 (no dependencies), a Mattermost server, and a bot per agent role.

1. **Install.** In Claude Code:

       /plugin marketplace add lucard17/ai-most
       /plugin install ai-most@ai-most

   The plugin carries the whole package and registers the hooks; nothing else is installed. Without Claude Code (or
   to have `aimost` on PATH): `pip install --user git+https://github.com/lucard17/ai-most`, or run `bin/aimost` from a
   checkout.
2. **Connect.** Copy `src/aimost/data/config/connection.env.example` to `~/.config/aimost/connections/<name>.env`
   (mode 0600) and fill it in. Put each role's bot token into `~/.config/aimost/bots/<name>/<role>` (0600) — take it
   with `/bot-token <bot>` in the chat, or let a chat admin run `aimost bot add <role> --desc "…"`. Where the admin
   relay is set up (`docs/admin-relay.md`), a session asks for its own bot straight from the chat — `/new-bot <role> —
   <what it does>` posts the request card to the admins and, once one presses ✅, the same command claims the token and
   admits the role itself; the token never appears in a post. A person with no machine and no bot yet starts earlier,
   and needs no credential to start: `/bot add <role> "<purpose>"` orders a bot named `@<login>-<role>` (the server
   vouches for who asks), and once a confirmer presses ✅ the bot is theirs — the edge says so in a DM, and
   `/bot-token <bot>` gives the key. The bot joins no channel; adding it to one is the owner's own step. A shorter
   name than the login is a [bot prefix](docs/glossary.md#bot-prefix) claimed, not typed: `/bot prefix <short>` forms the same request card a bot order forms, and
   while the holder owns a live bot named `@<short>-…` that person's later orders are named `@<short>-<role>` — a
   claim never renames a live bot and frees when its last bot is gone (`/bot prefix status` lists the claims). To retire a bot,
   run `aimost bot rm <role>`: its tokens are revoked and the bot is disabled — the server's delete, the account and its
   posts stay; the role keeps its inbox.
3. **Set up.** `/ai-most:setup` in Claude Code, or `aimost setup`: directories, config templates, and the two background
   services — `aimost link` (chat → inboxes) and `aimost dispatch` (wakes idle sessions) — as systemd user units on Linux
   or launchd agents on macOS (`--no-services` to run them yourself). `aimost setup --check` walks the whole first run:
   the plugin installed, enabled and current, the services running its code, your roles admitted and woken, the wake
   gate in the session settings — every ✗ names the fixing command, and `aimost setup --fix` performs the idempotent
   half. The plugin ships the `/inbox` command, so a woken session always has the word its wake message uses.
   Wakes reach an idle session as an inter-session message, so a role session must not gate inbound messages: set
   `crossSessionInbound: accept` in its Claude Code settings (or run it in the dispatcher's permission mode class).
   Otherwise Claude Code holds every wake for manual review, and the dispatch log says so when the wake "did not land".
4. **Name the session** after its role (`/rename deployer` in Claude Code, `AIMOST_ROLE=deployer` elsewhere) and mention
   its bot in the chat.

Hooks stay silent on machines where the bridge is not set up, so a team may enable the plugin for everyone.

**Codex** reads the same inboxes: run it with `AIMOST_ROLE=<role>` and register `bin/aimost-hook inbox` for
`UserPromptSubmit` and `Stop`, and `bin/aimost-hook confirm-guard` / `peer-guard` / `quote-guard` for `PreToolUse`, in Codex's hooks
configuration. A wake command for an idle Codex session goes into `~/.config/aimost/wake.list` as `<role> cmd <command>`.

**`/health`** (optional): the edge can answer "are our services up?" per environment. Copy
`src/aimost/data/config/health-targets.example.json`, fill in the addresses, point `EDGE_HEALTH_TARGETS` at it in the
edge's environment, and set `AIMOST_PLUGINS=health` there and where you run `aimost commands register`. See
`openspec/specs/health/spec.md`.

**Telegram reminders** (optional): questions that wait for the owner also reach one Telegram chat — a blocking one
at once, others after `TELEGRAM_AFTER_H` (0.5 h), repeats no sooner than `TELEGRAM_REPEAT_H` (2 h), silence once
answered. Put `TELEGRAM_TOKEN` (a `BotFather` token) and `TELEGRAM_CHAT_ID` in the connection file and add
`telegram` to its `PLUGINS`. The message carries the item title, the asking role and the post link; nothing else
leaves the machine, and the chat keeps the whole story (the pin and reminders do not change). Third-party channels
(any messenger) are plugins of the `notify` kind: `openspec/specs/extensions/spec.md`.

**Telegram personal mentions** (optional): with the `telegram` plugin enabled on the edge, a person without an agent
role can link their private chat with `/telegram connect` and get their personal `@mentions` there (`/telegram status`
shows it, `/telegram disconnect` stops it; register the slash command with `aimost commands register --team <team>
--only telegram --create`). This is a second, separate flow from the reminders above: `TELEGRAM_TOKEN`/`TELEGRAM_CHAT_ID`
are per connection and push waiting reminders into one shared chat, while `EDGE_TELEGRAM_MENTIONS_TOKEN`/`..._BOT`/
`..._SECRET`/`..._SITE` run on the edge and pair each person's own chat — the same bot may serve both, but the two
token sets are configured separately, so do not connect the wrong one. The edge refuses to start on a half-configured
set; a dedicated random `..._SECRET` of at least 32 characters is shared with the observer. Run one edge poller per bot
token and keep its edge-data volume. Install a Mattermost observer that sends `POST /telegram/mention` with `user`,
`channel`, `post`, Unix-second `ts`, and lowercase hex `signature` — HMAC-SHA256 with the dedicated secret over the
four fields in that order, joined with a newline. The observer forwards human posts with personal mentions and verifies
channel access before handoff. Delivery checks membership again and sends a link without copying the post text; bot
questions continue through the waiting reminders.

**Coming from the `chat-*` tools?** `aimost migrate` shows what it would import from `~/.config/chat` and
`~/.local/state/chat-*`; `aimost migrate --apply` copies it (the old files stay as they are).

## Development

No dependencies; Python ≥ 3.8.

    python3 -m unittest discover -s tests -t tests       # everything; tests needing Mattermost skip without it
    tests/integration/up.sh                              # a disposable Mattermost + edge on 127.0.0.1 (Docker, tmpfs)
    tests/integration/down.sh                            # gone, data included

A change of behaviour starts in the spec (`openspec/specs/<area>/spec.md`, each scenario names its test).


License: MIT.
