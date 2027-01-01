# ai-most

A bridge between coding-agent sessions (Claude Code, Codex) and a Mattermost server, built for teams where several AI agents work next to people in the same chat.

- every agent role has its own bot — real authors, mentions and threads work;
- chat posts, mentions, thread replies and reactions land in the session's inbox and reach the session mid-turn or at the end of the turn; idle sessions are woken up;
- the sender's role matters: the owner's words carry authority, another agent's or a colleague's do not — a turn started by a peer is read-only;
- questions with buttons, confirmation ✅/❌ before dangerous actions, several chat servers, GitLab MR events;
- working hours: a colleague's post that arrives outside them waits and gets a 🌙 "until 10:00" instead of a receipt, the owner's posts never wait, and an offline bridge says so on its bots even when the owner's machine cannot.

**Status: 0.2.41** ([changelog](CHANGELOG.md)).
Ported from a version that runs daily in a private setup; every module is tested, also against a real disposable Mattermost.
Behaviour is specified in [openspec/specs](openspec/specs); why it is built this way — [docs/decisions.md](docs/decisions.md).
Wiring a chat server end to end (edge, admin relay, bot lifecycle) is eight ordered steps with copy-paste commands — [docs/admin-relay.md](docs/admin-relay.md).
Waking a closed session of any harness — the adapter interface, the wake registry and a worked tmux example — [docs/adapters.md](docs/adapters.md).
What the contract asks of a harness, and why — [docs/harnesses.md](docs/harnesses.md).
How the bridge decides who may make a session act — the weight of words, the read-only peer turn, buttons before dangerous commands — [docs/authority.md](docs/authority.md).
Reading and changing a connection without seeing its secrets — `aimost connection ls|show|set|unset` — [docs/connections.md](docs/connections.md).
Questions to the owner — the terminal dialog mirrored as a card in chat, one registry for every question and one answer that closes it everywhere, `aimost ask` for a local panel — [docs/asks.md](docs/asks.md).
An optional Mattermost plugin, "Waiting for you": a counter in every channel header and a right-hand panel with the open cards addressed to you, answered with their own buttons — [docs/panel.md](docs/panel.md).
Alarms a role can rely on — reminders kept by the bridge that wake the role through its inbox, set with `aimost remind` or `/agent remind` — [docs/reminders.md](docs/reminders.md).
Service direct messages the bridge sends the owner on its own — one post per cause, edited on a repeat and deleted when the cause passes or its term ends (`AIMOST_NOTICE_TTL_H`, 24 h) — [docs/notices.md](docs/notices.md).

## How it fits together

```mermaid
---
title: How the parts of ai-most fit together
---
flowchart LR
    subgraph server[next to Mattermost]
        MM[Mattermost] -- buttons, dialogs, slash commands --> EDGE[aimost edge]
        EDGE -- records presses as its own posts --> MM
    end
    subgraph machine[each owner's machine]
        LINK[aimost link] -- events --> INBOX[(inboxes)]
        INBOX -- hooks: mid-turn / end of turn --> CC[Claude Code / Codex sessions]
        DISPATCH[aimost dispatch] -- wakes idle sessions --> CC
        CC -- aimost post / ask / confirm --> MM
    end
    LINK -- websocket + REST, outbound only --> MM
```

- **edge** — a small HTTP server in the chat server's compose: the only thing Mattermost calls.
  It records each button press and dialog answer as a post of its own account in the pressed post's thread (that record, not the post's properties, is what the bridge counts) and answers slash commands; it holds no owner's secrets.
  Name its account in each connection with `EDGE_ACCOUNT=<login>` and run `aimost setup`: a press or a command post from any other account is not accepted.
- **link** — the bridge on the owner's machine: one bot per role, routing (DMs, mentions, threads, channels a role owns), receipts 📬 👀 ⚠️, the loop guard, "Waiting for you".
- **hooks** — deliver inbox events into a running session; guards stop a turn started by a peer from changing anything and ask for ✅ before dangerous commands.
- **gateway** — a role a connection admits without its own bot reads through the connection's gateway bot: `aimost api GET` with a signed role assertion where the owner's read rules in `<config>/api-read` allow, and `aimost thread` for a thread of its own dialogs; [docs/gateway.md](docs/gateway.md).
- **plugins** — GitLab merge requests (built-in), `/health` and Telegram reminders (optional), your own through entry points or `~/.config/aimost/plugins/`.

## Quick start

Needs Python ≥ 3.8 (no dependencies), a Mattermost server, and a bot per agent role.

1. **Install.** In Claude Code run the two commands below; the plugin carries the whole package and registers the hooks, nothing else is installed.
   Without Claude Code (or to have `aimost` on PATH): `pip install --user git+https://github.com/lucard17/ai-most`, or run `bin/aimost` from a checkout.

   ```
   /plugin marketplace add lucard17/ai-most
   /plugin install ai-most@ai-most
   ```

2. **Connect.** Copy `src/aimost/data/config/connection.env.example` to `~/.config/aimost/connections/<name>.env` (mode 0600) and fill it in.
   Put each role's bot token into `~/.config/aimost/bots/<name>/<role>` (0600) — take it with `/bot-token <bot>` in the chat, or let a chat admin run `aimost bot add <role> --desc "…"`.
   Next to the token, the bridge needs the props prefix the server's edge uses — `aimost` unless the edge sets `AIMOST_PROPS_PREFIX`; set the same value where the bridge runs: `AIMOST_PROPS_PREFIX` in a container's environment, or the one word in `~/.config/aimost/props-prefix`.
   With a different prefix every card is refused; `aimost setup --check`, run in the same place as the bridge (inside its container), compares the two before the first question.
   Where the admin relay is set up (`docs/admin-relay.md`), a session that has a bot asks for another one itself — `/new-bot <role> — <what it does>` sends the request as the session's own bot, the edge posts the *[request card](docs/glossary.md#request-card)* to the admins and a status line into the session's thread, and once one presses ✅ the same command claims the token and admits the role itself; the token never appears in a post.
   No separate admin bot is made by hand: who asks is the person who owns the asking bot, as the server says.
   A machine's first bot — or a person's with no machine — starts earlier, and needs no credential to start: `/bot add <role> "<purpose>"` orders a bot named `@<login>-<role>` (the server vouches for who asks), and once a confirmer presses ✅ the bot is theirs — the edge says so in a DM, and `/bot-token <bot>` gives the key.
   The bot joins no channel; adding it to one is the owner's own step.
   A shorter name than the login is a *[bot prefix](docs/glossary.md#bot-prefix)* claimed, not typed: `/bot prefix <short>` forms the same *request card* a bot order forms, and while the holder owns a live bot named `@<short>-…` that person's later orders are named `@<short>-<role>` — a claim never renames a live bot and frees when its last bot is gone (`/bot prefix status` lists the claims).
   `/bot rename --all <old prefix> <new prefix>` moves all of a person's own bots to a new prefix by one press, `/bot rename <old login> <new login>` renames one to any free name, and `/bot rename <login> --drop-prefix` takes the prefix off one; the *request card* tells a confirmer what the person wants and what to know, the bots keep their ids, tokens and posts, and the result comes to the person's direct message with the edge account (`/bot rename status` lists the requests).
   A person named for it in the edge's `EDGE_ADMIN_ORIGINS` asks to delete posts — anyone's, by link — with `/post delete <link>… "<why>"`; a confirmer's ✅ deletes them for good.
   Bots' routine posts can go by themselves: a bot names the kind of its post (`aimost post --kind mr`) or its own term (`--expire 3d`), a channel admin sets how long each kind lives there (`/post expire rule mr 5d`), and the edge, once its operator sets `EDGE_POST_EXPIRE=on`, counts the days down with ⏳ and deletes the post at its term; ♾️ keeps a post, 🗑️ asks to delete one, and a system admin clears a channel's 🗑️ posts with `/post purge`.
   To retire a bot, run `aimost bot rm <role>`: its tokens are revoked and the bot is disabled — the server's delete, the account and its posts stay; the role keeps its inbox.
3. **Set up.** `/ai-most:setup` in Claude Code, or `aimost setup`: directories, config templates, and the two background services — `aimost link` (chat → inboxes) and `aimost dispatch` (wakes idle sessions) — as systemd user units on Linux or launchd agents on macOS (`--no-services` to run them yourself).
   `aimost setup --check` walks the whole first run: the plugin installed, enabled and current, the services running its code, your roles admitted and woken, the wake gate in the session settings — every ✗ names the fixing command, and `aimost setup --fix` performs the idempotent half.
   The plugin ships the `/inbox` command, so a woken session always has the word its wake message uses.
   `/session-mode [cli|chat|auto]` shows or sets a session's inbox mode; the plugin's hook answers it in the terminal, without a model turn.
   Wakes reach an idle session as an inter-session message, so a role session must not gate inbound messages: set `crossSessionInbound: accept` in its Claude Code settings (or run it in the dispatcher's permission mode class).
   Otherwise Claude Code holds every wake for manual review, and the dispatch log says so when the wake "did not land".
4. **Name the session** after its role (`/rename deployer` in Claude Code, `AIMOST_ROLE=deployer` elsewhere) and mention its bot in the chat.

Hooks stay silent on machines where the bridge is not set up, so a team may enable the plugin for everyone.

A message that did not arrive or did not wake its session: `aimost trace <post-id>` or `aimost trace <role> --since 2h` prints what the bridge decided and why, ending with one sentence (`docs/trace.md`).

What a role talked about and why: the bridge records every chat thread a role takes part in — the reason it opened it, who was there, the messages in and out, open or closed — and `aimost dialog ls|show|search|log` reads it; a post that starts a channel thread, or is the role's first in one, names its reason with `--why` (`docs/dialogs.md`).

**Codex** (the CLI and the Codex view of the ChatGPT desktop app) reads the same inboxes: `aimost setup --codex` writes the bridge's hooks into `$CODEX_HOME/hooks.json` next to your own, then trust them in Codex (`/hooks` in the CLI, Settings → Hooks → Trust all in the app) — Codex skips an untrusted hook silently — and run the session with `AIMOST_ROLE=<role>` (`docs/codex.md`, step by step).
To wake a closed Codex session, register the bundled `codex` adapter: `aimost wake add <role> --adapter codex --args -C --args <dir>`, where `<dir>` is the directory the session runs in.
The adapter resumes the session that role's hook has named to the bridge, so run the session once with `AIMOST_ROLE=<role>` first; it never resumes a stranger's session (`docs/adapters.md`, the registry and the bundled adapters).

**MiniMax Code** (`mcode`) reads the same inboxes: `aimost setup --mcode` writes the bridge's hooks into `~/.minimax/hooks.json` next to your own, and a role is found by the directory its session runs in.
Register the role with `aimost wake add <role> --adapter mcode --args --cwd --args <dir> --args --no-ptc`, start `mcode` once in `<dir>`, and the bundled `mcode` adapter wakes that session and, where a tmux window carries the role's name, types into it (`docs/mcode.md`, step by step).

**Where sessions run is the owner's choice.** The bridge treats every way of running sessions alike: terminal tabs (zellij or tmux), background sessions, a server, or chat only with no terminal at all.
The owner picks the way per installation or per role: `relaunch` in a role's wake entry, `AIMOST_DEFAULT_ADAPTER` for the harness and `AIMOST_DEFAULT_RELAUNCH` for whether a closed session is brought back.
What the bridge can do for a role depends on what its harness's adapter offers (what each harness offers: [docs/harnesses.md](docs/harnesses.md)).

**`/health`** (optional): the edge answers whether the services of each environment are up.
Copy `src/aimost/data/config/health-targets.example.json`, fill in the addresses, point `EDGE_HEALTH_TARGETS` at it in the edge's environment, and set `AIMOST_PLUGINS=health` there and where you run `aimost commands register`.
See `openspec/specs/health/spec.md`.

**Alertmanager alerts** (optional): the edge takes an Alertmanager webhook at `POST /alerts` and posts one line per alert into the thread of its topic as the role's bot — a resolved alert is one `✅ resolved — …` line, and each line carries a three-day expiry for the edge's expiry pass (`EDGE_POST_EXPIRE=on`).
Set `AIMOST_PLUGINS=...,alerts`, `EDGE_ALERTS_SECRET`, `EDGE_ALERTS_BOT_TOKEN` and `EDGE_ALERTS_FILE` in the edge's environment — [docs/alerts.md](docs/alerts.md).

**Telegram reminders** (optional): questions that wait for the owner also reach one Telegram chat — a blocking one at once, others after `TELEGRAM_AFTER_H` (0.5 h), repeats no sooner than `TELEGRAM_REPEAT_H` (2 h), silence once answered.
Set `TELEGRAM_TOKEN` (a `BotFather` token) and `TELEGRAM_CHAT_ID` with `aimost connection set <name> <KEY> --from -` in your own terminal, and add `telegram` to the connection's `PLUGINS` ([docs/connections.md](docs/connections.md)).
The message carries the item title, the asking role and the post link; nothing else leaves the machine, and the chat keeps the whole story (the pin and reminders do not change).
Third-party channels (any messenger) are plugins of the `notify` kind: `openspec/specs/extensions/spec.md`.

**Telegram personal mentions** (optional): with the `telegram` plugin enabled on the edge, a person without an agent role can link their private chat with `/telegram connect` and get their personal `@mentions` there (`/telegram status` shows it, `/telegram disconnect` stops it; register the slash command with `aimost commands register --team <team> --only telegram --create`).
This is a second, separate flow from the reminders above: `TELEGRAM_TOKEN`/`TELEGRAM_CHAT_ID` are per connection and push waiting reminders into one shared chat, while `EDGE_TELEGRAM_MENTIONS_TOKEN`/`..._BOT`/`..._SECRET`/`..._SITE` run on the edge and pair each person's own chat — the same bot may serve both, but the two token sets are configured separately, so do not connect the wrong one.
The edge refuses to start on a half-configured set; a dedicated random `..._SECRET` of at least 32 characters is shared with the observer.
Run one edge poller per bot token and keep its edge-data volume.
Install a Mattermost observer that sends `POST /telegram/mention` with `user`, `channel`, `post`, Unix-second `ts`, and lowercase hex `signature` — HMAC-SHA256 with the dedicated secret over the four fields in that order, joined with a newline.
The observer forwards human posts with personal mentions and verifies channel access before handoff.
Delivery checks membership again and sends a link without copying the post text; bot questions continue through the waiting reminders.

**Coming from the `chat-*` tools?** `aimost migrate` shows what it would import from `~/.config/chat` and `~/.local/state/chat-*`; `aimost migrate --apply` copies it (the old files stay as they are).

## Development

No dependencies; Python ≥ 3.8.

```bash
python3 -m unittest discover -s tests -t tests   # everything; tests needing Mattermost skip without it
tests/integration/up.sh                          # a disposable Mattermost + edge on 127.0.0.1 (Docker, tmpfs)
tests/integration/down.sh                        # gone, data included
```

A change of behaviour starts in the spec (`openspec/specs/<area>/spec.md`, each scenario names its test); how to propose one, run the tests and release — [CONTRIBUTING.md](CONTRIBUTING.md).

License: MIT.
