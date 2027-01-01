# Changelog

What changed in each release of ai-most, newest first.
A release is a tag `vX.Y.Z` on `main`; its GitHub release carries the same notes: https://github.com/lucard17/ai-most/releases

## 0.2.42 — 2027-01-01

- A chat post of a bot of the connection or of a bot the owner named in `<config>/peer-bots` no longer makes the turn it starts read-only (#339): the post is still a peer's for delivery and waits for a turn of its own, but it writes no `.peer` mark and raises no `peer` turn label; colleagues' and other bots' posts set the mark as before, a mixed batch stays read-only, and a forwarded event keeps the flag. See `docs/authority.md`.
- The "Waiting for you" panel header icon is the bare compass icon and a plain count (`99+` capped) instead of a `<span>` the App Bar paints as its own white circle with a ring (#338).

## 0.2.41 — 2027-01-01

- A session that compacts itself is handed no messages while it compacts (`quiet-during-compact`, #336): the engine `aia` opens a quiet marker `<aia state>/quiet/<session id>.json` naming the role while it carries out a self-compaction or self-clear, and until the engine closes it the inbox hook passes without delivering or acking and the dispatcher does not wake, nudge or resume the role, recording `wake-skipped` with the reason `quiet` once per unread batch. A `Stop` under the marker still clears the turn marks and ends the chat activity, the wait guard stays silent; another role's marker, an unreadable, impossible or hour-old one (`AIMOST_QUIET_TTL_S`, 3600 s by default) silences nothing, and after the window the events deliver as before. See `docs/glossary.md`, `openspec/changes/quiet-during-compact`.
- The bridge side only: the engine half is the separate `ai-most-agents` repository; no configuration.

## 0.2.40 — 2026-12-30

- A question answered in the terminal or from a panel no longer closes its mirror card as cancelled (#333): the edge takes a third `close` outcome `answered` with `where` (`terminal` or `panel`) and the answer, draws the card with its buttons gone and the line `✅ Ответ дан в терминале: <answer>` (a panel's answer: `✅ Ответ дан в панели: <answer>`), and marks it `aimost_answered`; a press, a dialog submission or a redraw after that is refused as closed, and `--cancel` and orphans stay cancelled. A card that already shows a pressed answer is left as it is; an older edge that refuses the outcome gets the cancelled close with the old reason. See `docs/asks.md`, `openspec/changes/mirror-answered-card`.
- A panel answer (`aimost ask answer --where panel`) is accepted for a question with or without a card: on a question with a card it closes the card as answered in the panel and puts the `answer` event with the owner's weight; a press the edge recorded first still wins as chat's answer. See `SECURITY.md`, `docs/asks.md`, `docs/authority.md`.
- The "Waiting for you" panel plugin counts a card with `aimost_answered` as closed, so a card answered outside chat leaves the panel too (`mattermost-plugin/server/cards.go`, `docs/panel.md`).
- Bridge, edge and the panel plugin of this release together; an older edge keeps the old cancelled line through the bridge's fallback.

## 0.2.39 — 2026-12-30

- The refusal of the peer guard names why a grant did not grant the command (#330): each `NoGrant` reason of the plugins (`plugin <name>: <why>`) is printed under the refusal and on the confirmation-prefix path, as the confirmation guard already does; the guard's own rule is unchanged. See `docs/authority.md`, `openspec/changes/grant-refusal-reason`.
- The read gateway for a role without a bot (#331): a role a connection admits without a bot of its own reads through the connection's gateway bot (`API_GATEWAY`, installation key `API_GATEWAY_KEY`) with a signed role assertion (`X-Aimost-Role`, `X-Aimost-Ts`, `X-Aimost-Sig`, HMAC-SHA256 per the shared contract of `openspec/changes/role-without-bot`): `aimost api GET` under the owner's read rules in `<config>/api-read` (GET only) and `aimost thread` when the dialog database holds a row for the role, the connection and the thread. The role is the one of the recorded Claude Code session (`CLAUDE_CODE_SESSION_ID`, transcript title, session map), never `AIMOST_ROLE`; a role with its own bot is unchanged. Every call that reaches the gateway code appends one line to `<state>/api-gateway.jsonl` (mode 0600) with no token, key or body. `aimost setup --check` names a malformed or unreadable `api-read`, a missing `API_GATEWAY_KEY` and a gateway bot without a token. See `docs/gateway.md`, `docs/authority.md`, `docs/connections.md`.
- Bridge only; no edge change.

## 0.2.38 — 2026-12-30

- A turn no longer ends waiting for the owner's answer without a question card (#328): a Stop hook `wait-guard` of the Claude Code plugin blocks the stop once per turn when the last assistant message says in the first person that the session waits for the owner's answer, word, decision, confirmation, choice or approval (Russian or English), and the role has neither an open ask record addressed to the owner nor a live confirmation card. The reason says: no question, no answer — ask with a card (`/ask` or `aimost post --ask …`; for a role without a bot through the relay) or do not wait. Quoted text and code, a negated or third-person wait, another named actor and the inbox are not read. The hook is silent where the owner sits in the terminal, where the role has no way to ask with a card, for a subagent or a session that is no role, where the bridge is not set up, and at a Stop that hands unread inbox events. See `docs/authority.md`, `docs/asks.md`, `openspec/changes/wait-guard`.
- Why a sink plugin could not confirm an answer is logged (#326): when the bridge asks the sink's plugin `GET /plugins/<id>/answer` and the call is refused, fails, answers non-200 or a body that is not JSON, one line names the plugin, the post and the part; the plugin's own "recorded: false" stays quiet.
- Bridge only; no edge change.

## 0.2.37 — 2026-12-28

- A terminal question is asked only where the owner sits in the session, and an answer in chat wakes a `cli` session (#320, #322, #324): the owner *sits* while less than `AIMOST_ASK_TERMINAL_S` (600 s) has passed since they last typed into the session, and typing mid-turn does not extend it. Where they do not sit, the question dialog is refused, for the label `cli` too, and the refusal shows the way to ask in chat: a card through the relay for a role without a bot (`ASK_MIRROR_VIA`), else the mediator `ASK_RELAY_ROLE_<role>` of its connection or the default one, else a line naming both settings. In `cli` an unread `answer` wakes a live idle session, and so do the owner's words in the thread of a question the role has open (the local question registry, no network). Text a tool typed and listed in `<state>/marks/typed-auto.jsonl` is not the owner's typing: it neither opens the window nor clears a peer mark, and a turn it started is a program's turn for the confirmation guard (Claude Code, and Codex where the turn label `listed` answers `system`). The confirmation guard's hint follows the same place, and a role without a bot gets the way it can ask. New command `aimost ask place <role> [--transcript] [--json]`. See `docs/authority.md`, `docs/asks.md`, `docs/adapters.md`, `openspec/changes/no-self-hang`.
- `aimost connection ls|show|set|unset` reads and changes a connection without opening its file (#321, #322, #323): values are printed only for the listed keys (addresses without credentials), every other key prints `set` or `empty`; a hidden value comes only from a private file or standard input (`--from`), and no refusal repeats an argument. All writers of a connection file share one lock and replace the file by a rename. `set` and `unset` need the owner's button in chat-started and scheduled turns; in a peer's turn only `ls` and `show` pass. `ASK_RELAY_ROLE_<role>` is shown and can be set. See `docs/connections.md`, `openspec/changes/connection-command`.
- Bridge only; no edge change.

## 0.2.36 — 2026-12-26

- A plugin that does not grant a command can say why (#315): a grant may return `confirm.NoGrant("<why>")` (falsy, so older callers read it as no grant) or a plugin may register `reg.grant_refusal(fn)`. The confirm guard adds one line per reason to its refusal, `plugin <name>: <why>`, the name set by the registry, the reason one clean line of at most 300 characters; a refusal without reasons keeps its old text. See `openspec/changes/grant-refusal-reason`, `docs/authority.md`.
- Bridge only; no edge change.

## 0.2.35 — 2026-12-26

- The bridge keeps a dialog database of each role's chat threads (#316, #317): `<state>/dialogs.sqlite` (mode 0600) records, per connection and thread, why the role opened it, the members seen, the messages in and out, open or closed, and the last activity. The inbox records the chat events the link puts (marked `"src": "chat"`), `aimost post` and `--ask` record the outgoing post; a database failure never costs a delivery or a post, and `AIMOST_DIALOGS=0` turns it off. A new command `aimost dialog ls|show|search|log|close|backfill` (`--json`, JSON lines): `log --since-id N` is a cursor for a memory loader, `backfill` fills the past from the inbox files once, `--role`/`--all-roles` only from the owner's plain shell. See `docs/dialogs.md`, `openspec/changes/dialog-db`.
- `aimost post --why "<reason>"`: a post that starts a thread, or is the role's first post in a thread, in an open or private channel now needs a reason, else it exits 2 and posts nothing. Direct and group messages, a reply in a known thread or the running turn's thread, `--edit`, `--cancel`, `--conclude` and `--pin` need none. Roles that open channel threads from scripts must add `--why`.
- Bridge only; no edge change.

## 0.2.34 — 2026-12-26

- A question asked in the terminal gets a mirror card in chat, and one answer closes it everywhere (#310): where the ask guard lets the Claude Code question dialog through, the bridge's own hook writes the question into the registry and posts its mirror card before the dialog opens — into the role's chat thread, else the owner's direct message (`ASK_MIRROR`, `ASK_MIRROR_ROLES`: `auto`, `dm`, `thread`, `channel:<name>`, `off`); a role without a bot gets it from the relay of the connection `ASK_MIRROR_VIA` names, into a thread only where the relay is a member. The registry is the authority and the first recorded answer wins: an answer in the terminal closes the card, a press on the card reaches the session when its dialog returns, and no wake or nudge is typed into an open dialog; an interrupted dialog's card is closed by the next hook or the dispatcher pass. A new command `aimost ask new|ls|show|answer|cancel` (`--json`) serves hooks and local panels; a panel answer (`--where panel`) counts as the owner's word only for a question without a card, and `aimost ask new|answer` are refused inside a harness session. See `docs/asks.md`, `openspec/changes/ask-mirror`.
- An optional Mattermost plugin "Waiting for you" (#187, `mattermost-plugin/`): a button with a counter and a right-hand panel listing the open question and confirmation cards addressed to the viewer from every channel they are a member of, answered with the card's own buttons (the same post action as in the thread, so the edge records who pressed). Built with `mattermost-plugin/build.sh`, uploaded by a system admin, set up with `EdgeAccount` and `PropsPrefix`. The Mattermost mobile app does not load plugin web parts: the panel works in the desktop app and browsers. See `docs/panel.md`, `openspec/changes/questions-panel`.
- Bridge and an optional plugin; no edge change.

## 0.2.33 — 2026-12-26

- A session continued in another live process is no longer a second session of its role (#311): Claude Code can continue a session in a new background process and leave a `continued-in` record in the old transcript. The claude adapter now marks the old live row `superseded_in` when its record points to a live session of the same name; the dispatcher's liveness, status and the two-sessions check skip marked rows, so the current session is woken instead of both being refused. `find()` follows the chain to the role's last session for a resume, stopping at a session of another name; a cycle marks nothing. The nudge addresses the current session by its messaging socket (`uds:<socket>`, a live entry of the session registry), falling back to the name. See `openspec/changes/continued-in-routing`, `docs/adapters.md`.
- A `claude` the bridge starts never inherits `CLAUDE_CODE_DISABLE_AGENT_VIEW` (#312): a role's tab may run with it so that its session cannot move into the background, and a launch, the courier, the model messenger, the agents list or the version query started from that tab would have `claude agents` and `--bg` refused. The bundled claude adapter names the variable in its `DROP_ENV`, and `clean_env` covers the agents list and the version query. See `openspec/changes/agent-view-env`.
- Bridge only; no edge change.

## 0.2.32 — 2026-12-25

- A route rule's channel is looked for among the channels the role's bot is in, in any team it joined (#307): `check_routes` validated `top <channel> -> <role>` and `mention @<login> <channel> -> <role>` against the connection's `TEAM` only, so a rule naming a channel of another team was turned off with a 404 and never fired. A server error keeps the rule on as before; a channel the role's bot is not in turns it off. See `docs/backlog.md` for the `top * -> <role>` idea.
- Service direct messages of the bridge to the owner get a term and are edited in place (#308): an owner notice is one direct message post per cause (a waiting session, nobody to wake a role, an unreadable wake registry or an unknown registry field, a wake-failure streak, two live sessions under one name, a role that could not start, an unread reminder). A repeat edits that post instead of sending a new one, and the bridge deletes it by its own bot when the cause passes. A notice has a term of `AIMOST_NOTICE_TTL_H` hours (24 by default); the dispatcher pass sweeps expired notices and retries a failed delete after 10 minutes. Waiting notices are edited at most every `AIMOST_WAIT_NOTIFY_REPEAT_S` (1800 s); question cards, confirmations, discussions, the waiting list's reminders and digests and channel posts are unchanged (the edge's expiry pass still never reads direct messages). See `docs/notices.md`, `openspec/changes/notice-ttl`.
- Bridge only; no edge change.

## 0.2.31 — 2026-12-25

- A role's owner, co-owners and confirmers may answer its question cards (#304): a press on a question card is taken from its addressees and also from the asking role's owner, co-owners and confirmers without listing them in `--to` — the edge reads their chat ids from the asking bot's heartbeat (`confirmers`), and a missing or stale heartbeat leaves only the addressees; the bridge counts an answer, a decline, a discussion, a question about the card and a sent batch from the same people. An answer from a confirmer keeps the sender role `person` (the list allows the press, not owner weight); confirmation cards and sink questions are unchanged. See `openspec/changes/ask-card-confirmers`, `docs/authority.md`.
- The loop guard stops at 20 agent posts in a row without a person and asks the owner in advance (#305): the default limit is 20 in `AIMOST_LINK_LOOP_LIMIT` and `EDGE_LOOP_LIMIT` (still overridable), and one post short of the limit the bridge asks the edge for the same card in the thread, addressed to the owner and mentioning them, while the thread still goes on. The card comes once per chain; a press before the stop counts as at the stop — `▶️ N more posts` restarts the count and the thread does not stop at the limit, `♾️ no limit in this thread` turns the guard off for the thread, `⏹ stop the thread` stops the thread at the limit as the guard would anyway. Without an answer before the limit the thread stops as before and the card in advance is its card. See `openspec/changes/loop-guard-ahead`.
- Bridge and edge: both take the question-card press rule, and the edge's loop arbiter defaults to 20 too.

## 0.2.30 — 2026-12-24

- `aimost post --file <path>` without text no longer posts an empty message instead of what the author meant (#302). A file goes as the post's text only in the document case (`post.document`): a single `.md`. Any other single file, a second file, or a whitespace-only text argument with files that are not a single document is refused with exit code 2 and a hint — name one `.md` document, pass the text via `-` (stdin), or add `--attach` to post the attachment with an empty body on purpose. An empty or whitespace text argument with files is normalised away for the post's text, and the inbox hook's hint names a file reply as `aimost post --file <doc>.md` (its text) or `aimost post --attach --file <path>` (an attachment). See `openspec/changes/post-file-refusal`.
- Bridge only; no edge change.

## 0.2.29 — 2026-12-23

- An OpenCode V2 adapter ships bundled (#297): a role on OpenCode is woken with `opencode2 run --session <id>` from its session map (`<state>/adapters/opencode-sessions.json`), its liveness is read from the shared service (`/api/session/active`, `/permission`, `/form`), and a live session is nudged via `POST /api/session/{id}/prompt`; the adapter's guard facts are named. The OpenCode side is set up with `aimost setup --opencode` (#298): it writes the hook shim and its `code-root`, renders the bridge plugin `<config>/opencode/plugin/index.js` (the `inbox` hook on a prompt — role, wake events, `/session-mode`; the guards through `execute.before`; urgent mid-turn events as a system block; the turn's end as a follow-up prompt; `AIMOST_ROLE` in the shell), adds the plugin directory to OpenCode's config and copies the skills `inbox`, `remind`, `session-mode`; a JSONC config with comments is refused untouched, a backup precedes every write. See `docs/opencode.md`, `openspec/changes/opencode-adapter`, `openspec/changes/opencode-setup`.
- `aimost post --ask --to <bot>` refuses with a hint saying how a bot or a role is asked (#299): the refusal (exit code 6) names `mention @<bot> in the thread` or `aimost inbox put <role>` (the role looked up in the link state's handles files), keeps the bot's person as `--to <owner>`, and ends "A card `--ask` is for people". See `docs/authority.md` §5, `openspec/changes/ask-to-bot-refusal`.
- The optional built-in plugin `alerts` takes an Alertmanager webhook at `POST /alerts` (Bearer `EDGE_ALERTS_SECRET`) and posts one line per alert into the thread of its topic (`labels.ntfy_topic`, default `db-state`, from the threads file `EDGE_ALERTS_FILE`) as the role's bot, never the edge account: props `post_kind` `report`, `expires_at` now + 3 days (`EDGE_ALERTS_TTL_D`), `agent` from `EDGE_ALERTS_ROLE` when set; one firing alert once per `alertname|instance|startsAt` (state file under the edge data dir), a resolved one once as `✅ resolved — …`; a failed post or channel lookup answers 502 so Alertmanager retries; no secret — off (404). Enable with `AIMOST_PLUGINS=...,alerts`. A plugin route now sees the request headers in `edge.headers`; `docs/alerts.md`, `openspec/changes/alerts-webhook`.
- Bridge and edge: the edge gets the `alerts` plugin and the request headers for a plugin route.

## 0.2.28 — 2026-12-21

- An adapter may declare `DROP_ENV`: names or prefixes of variables the dispatcher never passes to a launch of that adapter's roles, matched in either case, in both `AIMOST_LAUNCH_ENV` rules (`all`, `listed`) and even when `AIMOST_LAUNCH_ENV_KEEP` names them (#295). The bundled `claude` adapter names the proxy variables `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY`, and its courier and model messenger drop them too: a proxy in the dispatcher's unit stays with the adapters that need it (`codex`) and no longer reaches `claude` roles, while the roles of other adapters keep it. See `openspec/changes/claude-launch-env-drop`.
- Bridge only; no edge change.

## 0.2.27 — 2026-12-21

- Harness audit fixes for `codex` and `mcode` (#292): `codex_setup.check` reports a missing or non-executable hook shim and a missing or dead `code-root`; `mcode_setup.refresh_code_root` keeps the mcode shim's `code-root` current from `setup --fix` and the units hook (the wrapper also opens that gate on `mcode/code-root`); `mcode.live` answers `None` when tmux does not answer and `none` when there is no tmux server or session, with `nudge` answering `fault` or `target` accordingly; `mcode_acp.running` probes the lock read-only; `mcode.hint` names `--relaunch on` and `mcode.nudge(..., fallback=True)` answers `fault`; `PROVIDER_ENV` is declared for codex (`OPENAI_`, `LLM_API_KEY`) and mcode (`MINIMAX_`); detached wakes of `WAKE_DETACHED` adapters arm the settle marker; `firstrun._guard_facts` reads bundled adapters only and the Claude-plugin and `crossSessionInbound` checks apply only when a role resolves to the claude adapter. See `openspec/changes/harness-audit-fixes`.
- Packaging and mcode setup hardening (#293): the wheel and sdist carry `bin/aimost-hook` and the skills `mcode_setup` installs, `code_root()` resolves a checkout or an installed package, the installed hook finds the package without `PYTHONPATH`, and the link hint names a working launcher; `mcode_setup` accepts an empty `hooks.json`, rewrites a stale block at its positions with a unique backup suffix, writes nothing when current, checks the login-shell `aimost`, the shim and `code-root`, and its `--relaunch on` hint prints the complete `aimost wake add` command that keeps the entry; the Codex `check` reads a failing `codex features list` as unknown and refuses bare `[hooks]` without `tomllib`. See `openspec/changes/harness-hardening`.
- Bridge only; no edge change.

## 0.2.26 — 2026-12-21

- The bridge reads every Claude Code configuration directory in use (#290): the process's own (`CLAUDE_CONFIG_DIR`, else `~/.claude`), each provider folder's own (`<config home>/providers/<provider>/claude`, existing directories) and the main `~/.claude` (`AIMOST_CLAUDE_CONFIG_DIRS`, `os.pathsep`, replaces the list after the first). A session id found in several resolves to its most recently written transcript and the title cache follows it; `claude agents --json` is asked of each directory with its own `CLAUDE_CONFIG_DIR` and the rows are merged under one deadline, `None` when a query does not answer. A closed launch and a message to a live session (courier, model messenger) carry the session's `CLAUDE_CONFIG_DIR` when its directory is not the main one — for a live role the one whose session registry lists it; a shadowing claude adapter gets none. See `openspec/changes/claude-config-dirs`.
- Bridge only; no edge change.

## 0.2.25 — 2026-12-20

- The global session mode gains `off` (#288): `off` means no global mode is set — `aimost inbox global-mode off` removes `.global-mode`, and a missing, empty, unreadable or unknown file reads as `off`; `cli`, `auto` and `chat` are still written with the time, and `off` and `auto` return every role to its own mode. `aimost inbox global-mode [off|cli|auto|chat] [--json]` prints `value: off, at: null` when unset, and the `auto` line names the time it was set like the other written values; a failed unlink reports an error instead of a traceback. See `openspec/changes/global-session-mode`.
- Bridge only; no edge change.

## 0.2.24 — 2026-12-20

- A role writes its own state in a peer turn (#286): the owner names state commands in `<config>/peer-state` — one command template per line, words as whole-word regular expressions (the first against the command's basename, the rest against its arguments in order, a free tail after them). In a peer turn a shell command matching a template passes the read-only guard as a command of the read-only list does: an assignment before it (`for`/`select`, `read`, `printf -v`), a wrapper, a command with a read rule of its own, a path in a scratch directory, a command word with `$`, a back-tick, a glob or a brace expansion, or a `cd` that may leave the directory unknown does not pass; a command matching `confirm-deny` stays refused, also inside a substitution; a template opens no file-writing tool call. `aimost setup --check` names an unreadable `<config>/peer-state`. See `openspec/changes/peer-state`, `docs/authority.md` §3.
- Bridge only; no edge change.

## 0.2.23 — 2026-12-20

- A Codex role is woken while its session is open (#283): the bundled `codex` adapter probes liveness from the session's thread writer lock and rollout tail (`live`: `idle`/`busy`) and nudges a live window through `codex queue --thread <id> --message <wake prompt>` instead of failing with "active writer"; `codex exec resume` stays detached and judged by the inbox cursor, and a closed session is resumed only with `relaunch = "on"` (the hint names `--relaunch on`). `codex queue` also runs a queued turn while the app-server daemon still holds the lock, so the nudge goes only when the lock is held. See `docs/codex.md` §5, `docs/adapters.md`.
- A global inbox mode over every role (#284): `.global-mode` in the inbox directory (`auto`, the default and a missing file, keeps every role's own mode) and `aimost inbox global-mode [auto|chat|cli] [--json]`; setting it leaves the role mode files untouched, so `auto` returns every role to its own mode. A live background session stays in `chat` under `cli`, and a role's own label still decides where its questions go and whether receipts pass. See `openspec/changes/global-session-mode`.
- `docs/codex.md`: a Codex role reaches its provider through `HTTPS_PROXY`/`HTTP_PROXY`/`NO_PROXY` of its own environment (the dispatcher's for a bridge-woken session, the shell's for a terminal one), and its `--args` need full permissions (`--dangerously-bypass-approvals-and-sandbox`, or `-s danger-full-access` with `-c approval_policy="never"`) for commands that write or reach the network; the live pilot run is recorded under "Not yet verified" (#282).
- Bridge only; no edge change.

## 0.2.22 — 2026-12-19

- An `mcode` role's spend is recorded (#276): at every Stop of an `mcode` session whose directory names a role, the inbox hook writes the turn's token usage to `<state>/mcode-usage.jsonl` (one line per new assistant message, dedupe by message id, incremental offset per session); `aimost mcode-usage report [--role R] [--days N] [--json]` sums it per role and model, and `aimost mcode-usage quota [--json]` reads the M Plan remainder (5-hour and weekly percent, reset times) from the provider. The key is `MINIMAX_SUB_KEY` of `~/.config/minimax/key.env` (`AIMOST_MINIMAX_KEY_FILE` names another file) and never appears in the output. See `docs/mcode.md` §7.
- A closed `mcode` role is woken over the agent-client protocol and its permission requests become chat cards (#277): the dispatcher starts an ACP worker, a permission request goes as a card to the owner and confirmers, and no press within the timeout is a refusal. A live TUI window stays on the user's mode. See `docs/mcode.md` §4–§6, §8.
- A plugin's grant passes its command in a peer turn (#278): a shell command the read-only list refuses is now asked of the plugins' grants (`confirm.GRANTS`); a reason lets it through, no reason leaves the guard as before, and an exception counts as no reason. A command matching `confirm-deny` is refused in a peer turn too, a grant opens no file-writing tool call and no other command of the turn, and a read-only command asks no grant. See `docs/authority.md` §3.
- A plugin declaring `grant` among its kinds loads again (#279): `plugins.KINDS` lists `grant`, so a plugin with `KINDS = ("grant",)` no longer fails with `ValueError: unknown kinds ['grant']`.
- Bridge only; no edge change.

## 0.2.21 — 2026-12-19

- A command in the shell of an `mcode` session finds its role by its directory (#272): `aimost confirm`, `aimost post` and `aimost remind` run in the `mcode` tools' shell look the role up by the `--cwd` of its entry in the wake registry, as the hooks do. `mcode` gives that shell its own tool variables (`__MAVIS_MCODE_TOOLS_*`), so a terminal outside `mcode` still has no role; an `AIMOST_ROLE` or a Claude Code transcript title wins over the directory.
- `aimost setup --mcode` installs the bridge's skills into `mcode`'s user skills directory (#273): `~/.minimax/skills/{inbox,remind,session-mode}/SKILL.md`, so the model sees them. A current file is left alone; `aimost setup --check` fails on a missing or changed skill, and `--remove` takes out only skills that match the shipped ones. A wake typed into a live `mcode` window ends with `/inbox`, which runs the `inbox` skill.
- `docs/mcode.md`: a closed `mcode` session is resumed only when the entry has `--relaunch on` (#274). Without it `relaunch` is `"warn"` and the dispatcher sends its "nobody to wake" message instead of waking the session with `mcode exec`.
- Bridge only; no edge change.

## 0.2.20 — 2026-12-16

- `mcode` (MiniMax Code) is a bundled adapter (#269, #270): `aimost setup --mcode` wires its hooks to the bridge, the dispatcher wakes a role with `mcode exec --session` and nudges a live window, and a hook finds its role by the session's directory — the `--cwd` of the role's entry in the wake registry, or any directory below it (a role at the home directory or at `/` owns only that directory). The guards (peer, confirm, quote) run on `mcode` tools too, `run_code` included. See `docs/mcode.md`.
- Bridge only; no edge change.

## 0.2.19 — 2026-12-16

- `aimost post` refuses what a question card or a pin would silently drop (#265): `--file` with `--ask` (a card carries no text or files — post it as a separate post first), `--pin`, `--attach` or `--plain` with `--ask`, `--attach` with `--pin`, and files to a pin other than one `.md` without a text argument. Exit code 2; before, the file or flag was lost without a word.
- An inbox can be forwarded to a role's own machine (#266): a role marked by `~/.config/aimost/remote/<role>.json` (`cmd`, `timeout_s`, `max_bytes`, `attempts`) has every event written to its inbox sent through `cmd` as JSON and not kept locally. The receiving side takes it with `aimost inbox put-json <role>`: idempotent by event id, never forwards on. A failed forward is refused to the sender (exit 4) and logged without the text in `forward.log`. See `docs/forwarding.md`.
- Bridge only; no edge change.

## 0.2.18 — 2026-12-14

- A turn nobody typed needs a button for a dangerous command (#263): a turn started by a scheduled prompt (CronCreate, `/loop`), a cross-session delivery notice, `claude -p` or any unlisted origin was taken for the owner's own turn, so a command matching `confirm-patterns` ran without a confirmation. Now it needs `AIMOST_CONFIRM=<id>` as in a chat-started turn; `confirm-deny` never runs. Such a turn is not read-only. A role that deploys or merges through `claude -p` now waits for a press.
- The life of a confirmation is a parameter (#263): `aimost confirm --ttl <seconds>` (or `ttl` in the spec) per card, `AIMOST_CONFIRM_TTL_S` (900) by default; each confirmation is checked against its own life, and the card names it. The default wait is at most 15 minutes, a later press arrives as an inbox event. An edge before 0.2.18 draws "15 minutes" and the bridge then holds the confirmation to 15 minutes; a longer life needs the new edge.

## 0.2.17 — 2026-12-14

- The loop guard asks the owner what next instead of a bare "⏸ waiting for a person" (#260): after `AIMOST_LINK_LOOP_LIMIT` (6) agent posts in a row without a person, an edge card in the thread, to the owner and mentioning them — "▶️ 6 more posts" (the count starts again, the stopped posts are handed over), "♾️ no limit in this thread" (this thread only, kept across restarts), "⏹ stop the thread" (until a person writes). The sixth post reaches its addressee with a warning: the next post stops the thread — mention the owner and ask for a word. Bridge only; any edge from 0.2.0 draws the card.

## 0.2.16 — 2026-12-13

- The bridge runs natively on Windows, no WSL (#258): Claude Code and Codex sessions on Windows 10/11 with Python and Git Bash. `aimost setup` registers the services as Task Scheduler tasks at logon (`\aimost\aimost-link`, `\aimost\aimost-dispatch`, no administrator needed), each under a supervisor that restarts it and reads `<config>/service.env` (a proxy, say); logs in `<state>/log/`. A script's `#!` runs under Git Bash, never the WSL bash. On Linux and macOS nothing changes.
- The edge's ⚫ "bridge offline" marker is cleared by a running dispatcher, not only at its start (#256): a periodic look (`AIMOST_STATUS_RECHECK_S`, 300 s) rewrites a marker only when it differs from the bridge's own status.
- A closed Claude Code session is resumed with `/ai-most:inbox` (#257): a bare `/inbox` in `claude --bg --resume` is "Unknown command" on a machine without a personal `/inbox`. Where you keep your own `~/.claude/commands/inbox.md`, the resume now runs the plugin's command.
- Bridge only; no edge change.

## 0.2.15 — 2026-12-13

- Bot posts can expire (#254), off until the edge sets `EDGE_POST_EXPIRE=on`: a bot names a post's kind (`aimost post --kind status|mr|report|discussion`) or gives it a term (`--expire 3d`); a channel admin or the edge owner sets a term per kind with `/post expire rule <kind> <term|off>` (counted from when the rule was set) or switches a channel off. Each pass (`EDGE_POST_EXPIRE_EVERY_H`, 24 h) marks a post due to go with ⏳ and a digit of days left and deletes it only after a pass with 0️⃣; ♾️ keeps a post for good; a 🗑️ from the bot's owner, the edge owner or `EDGE_POST_TRASHERS` takes it after `EDGE_POST_TRASH_GRACE_MIN`. People's posts, pinned posts, direct and group messages, the admin log and a root with a person's reply are never taken; every deleted text goes to the journal. `/post expire --dry-run|--now` for the edge owner and confirmers. `/post purge` lets a system admin or the edge owner delete exactly the listed 🗑️ posts of a channel, people's included, after ✅ on a card. New edge release; run `aimost commands register` again for the `/post` hint.

## 0.2.14 — 2026-12-12

- The GitLab approval event now carries a second line: an approval is not an order to merge — ask the owner what next, and do not merge before the answer unless an explicit standing rule allows it (#252). Bridge only; no edge change.

## 0.2.13 — 2026-12-12

- Tool posts leave no clutter in the chat (#249, #250): `/post delete` takes a finished edge post of a known kind (status line, answered or closed card past `EDGE_CARD_KEEP_MIN` minutes, press record, a directory copy) and a finished request a bot left in its DM with the edge (its bot owner or the edge owner asks); the admin log stays refused. The edge deletes its own status lines `EDGE_STATUS_TTL_H` hours after they end (24 by default) and keeps the agent directory itself in `EDGE_AGENTS_CHANNEL` (republished after a bot action and every `EDGE_AGENTS_EVERY_H` hours, copies by other bots unpinned). `aimost agents publish` now needs `--channel` or `AGENTS_CHANNEL` and refuses where a directory is already kept. Update the edge; set `EDGE_AGENTS_CHANNEL` and add the edge to that channel for a directory.

## 0.2.12 — 2026-12-12

- A bridge and an edge with different post-props prefixes (`AIMOST_PROPS_PREFIX`) no longer fail silently: the edge refuses such a request with one line naming both prefixes and the setting, the bridge prints every edge refusal whole as "the edge refused: <reason>" (no "retry later"), and `aimost setup --check` asks the edge its prefix through the new bot-only `/agent edge` and shows ✓ or ✗ with the fix (#247). Update the edge; no command registration needed.

## 0.2.11 — 2026-12-11

- Question cards: every option carries its meaning — `{"label", "text"}` in a spec or `"label :: meaning"` on the command line — shown one line per button right above the buttons; a classic numbered list moves next to its buttons only when it matches them exactly, otherwise the question is refused with a hint; no bare number before a question (#243).
- Several questions on one card: a press is a choice that can change, "📨 Send answers" sends them all at once and the session gets one event; `aimost post --ask` prints the card as the person will see it (#243). Update the edge.
- `aimost confirm` refuses to post a card for a command that matches `confirm-deny`, naming the pattern and its `# hint:` line; `aimost post --cancel` closes the role's own confirmation card and, after ✅, withdraws the approval; a card closes itself at the end of its 15 minutes (#244). Update the edge.
- The bridge remembers which session is a role (session map), so waking a role no longer searches transcripts (#240).

## 0.2.10 — 2026-12-11

- `/merge <repo>#<N> [<role>]`: the owner, a co-owner or a confirmer allows one merge in the chat, and the typed command is the confirmation itself — no card to press; without a role it goes to the bot that asked in the thread (#233). Update the edge and run `aimost setup` to register the command.
- `/bot rename`: a person renames their own bots from the chat — one bot, all bots under a prefix, or a prefix dropped — with a dry run, notes on doubtful names and a confirmer's press; bot actions have no rollback, the result names the reverse request (#236). Update the edge; allow people with `EDGE_ADMIN_ORIGINS=…;bot-rename=*;bot-prefix-rename=*`.

## 0.2.9 — 2026-12-10

- Reminders kept by the bridge: `aimost remind add|list|rm` and `/agent remind` set a reminder at a time, a date, `+N` minutes or a cron line; the dispatcher wakes the role with a `reminder` event that weighs what its setter's word weighs, and an unread one is reported to the owner (#232).
- The peer guard is stricter: `env -S`, `xargs` into a command that does more than read, process substitutions, here-documents with an unquoted end word and ANSI-C quoting next to them no longer let a command through in a peer-started turn (#232).
- The dispatcher finds a role's closed session from an index of session titles instead of searching every transcript on each pass; on a machine with many transcripts it no longer stops waking (#234).
- A confirmation names a merge request as `repo!N` or `repo#N`, and covers each of its merges once (#229).

## 0.2.8 — 2026-12-10

- A press on a confirmation reaches the session that stopped waiting: the card stays open for 15 minutes, the bridge writes the mark on ✅ and puts an `answer` event that wakes the session (#225).
- A session that asks the owner in the terminal (mode `cli`, or `auto` when the owner typed last) cannot post the owner a question card in chat (#223).
- In a peer-started turn the inbox line says when a colleague's post comes, the peer guard's refusal names the refused part and says a reply passes on its own, and a substitution inside double quotes is checked as a command (#222).

## 0.2.7 — 2026-12-09

- A session that read its last wake is woken again at once: the 120 s wake floor now holds only an unread nudge (#218).
- A Claude Code session whose turn ended is no longer kept busy by its new bookkeeping records (#217, thanks @cicada-pops).

## 0.2.6 — 2026-12-09

- A confirmation without commands counts again: the press record's `block` read back as null (a record kept in the card with `EDGE_PRESS_POSTS=off`) and was compared with [] (#213).
- Test: the large-transcript memory bound measures the growth, not the absolute peak (#215).

## 0.2.5 — 2026-12-08

Fixes seen live in 0.2.4 (#207): the admin status line says the term in minutes and in UTC and no longer wakes a role as a person's post; `bot add` / `admin` without `--via` go through the connection where the asking role has its bot; `setup --check` does not flag missing Codex hooks while no role runs on Codex.

## 0.2.4 — 2026-12-08

- Admin requests come from the role's own bot through /agent admin; the admin bot, EDGE_ADMIN_REQUESTER and EDGE_ADMIN_CMD_TOKEN go (update the edge and the bridges together).
- /post delete: a person named in EDGE_ADMIN_ORIGINS asks the edge to delete posts.
- A card request goes to the bot's direct message with the edge account: no notification leading to a deleted post.
- Codex: aimost setup --codex writes the hooks, turns carry a label, apply_patch is guarded.

## 0.2.3 — 2026-12-08

- The Claude Code daemon of background sessions runs in its own user unit `aimost-claude-daemon.service` under one memory cap, the setting `bg-mem` (default 50% of the machine's memory).
  `aimost wake bg-mem [<size>|<share>%|off]` shows or changes it live, without restarting sessions (#188, #192).
- A daemon already running outside the unit is left alone — no second one is started; `aimost setup --check` names the move, which restarts the background sessions (#194).

## 0.2.2 — 2026-12-08

- The edge setting `EDGE_PRESS_POSTS=off` keeps the record of a press in the card itself (`aimost_presses`) instead of a "🔒 press recorded" post in the thread; the bridge reads records from both places.
  Pin presses keep their post.
  Turn it off only after every bridge of the server runs 0.2.2 (#189, #190).

## 0.2.1 — 2026-12-07

- `aimost post --cancel` closes a question the bot drew itself before 0.2.0 (such a question takes no presses any more) (#186).

Only the bridge changes; the edge stays at 0.2.0.

## 0.2.0 — 2026-12-07

**Breaking — update the bridge and the edge together.**

The owner's word is now accepted only from what the chat server attests, and confirmation and question cards are published by the edge account, not by a session's bot.

- The bridge accepts "yes" only from a record of the edge account, checked online; a confirmation is spent once per command; with the chat unreachable — refusal (#124, #172).
- Cards are published by the edge at the bot's request (`/agent card`); a press counts only on the edge's own card, unedited, on a button the edge signed.
  Both "✅ Confirm" and "❌ Cancel" are honest again (#173, #177).
- "🚫 Decline" on question cards; optional "❓" button (`ASK_BUTTON=on` per connection).
- `aimost setup --check` fails when a bot can edit or delete others' posts.
- A plugin's answer is checked against the question it names (`q`).
- `aimost post --ask` refuses a file path given as the question text (#175), and numbered buttons ("1", "2", "A") whose meaning is not on the card itself — the list goes into `context` of a `.json` spec (#180, #181).
- `aimost confirm --json` prints who pressed, from the edge's record (#182, #183).

**Upgrade**
1. In each connection: `EDGE_ACCOUNT=<login of the edge account>`; then `aimost setup --check`.
2. The edge needs a card key: `EDGE_MASTER` (already set in most installs) or `EDGE_CARD_SECRET`; without one it does not start.
3. Update the edge and the bridge at the same time.
   Cards opened before the update take no presses — agents ask again.

## 0.1.36 — 2026-12-07

- `aimost api <METHOD> /plugins/<id>/<path>`: one call of an allowed plugin's route as the role's bot; plugins allowed by the owner in `<config>/api-plugins` (#169, #170).

## 0.1.35 — 2026-12-07

The guards read their harness facts from the bundled adapter of the harness named on the hook command (--harness): which tools write and which only read, how a session's role is found, who started the turn, and how a refusal looks.
The peer guard now sees every tool: in a turn started by a peer's post, a known read-only tool or one the owner names in <config>/peer-tools passes, a writing tool is checked as before, and anything else — an MCP tool, a subagent — is refused with what to add; setup --check fails for a harness left unguarded (#167, spec #149).
A confirmation covers only the commands its card shows, each once, and a merge only as a sole merge command (#166, spec #162).
aimost inbox known tells a tool whether the bridge knows a role, would resume it closed, and whether its session is live now (#163, #165, specs #159, #164).
Docs: the closed launch and a role that cannot start, drawn (#161).

## 0.1.34 — 2026-12-06

A launch through a harness adapter now passes the owner's environment by a rule the owner chooses — all of it, or only the listed names (AIMOST_LAUNCH_ENV) — so a role started under the background daemon gets the same keys and agent sockets as one started by hand; a role that cannot start is reported at once, and two live sessions of one role are told apart (#158, spec #127, #157).
setup --check no longer counts the admin relay's bot as a role (#154).
Docs: every diagram carries a title, checked by a test (#155), more glossary terms (#156), and the proposal inbox-known, whether the bridge knows a role and would wake it (#159).

## 0.1.33 — 2026-12-06

A session's mode is now an explicit value — auto (the default), chat or cli — set only by the owner: no hook or dispatcher writes it any more, so a session that ran in the background no longer stays in chat after the owner attaches a terminal, and the new /session-mode [cli|chat|auto] sets it from the session's own terminal without a model turn (#152, spec #151).
Docs: how the bridge enforces authority, with the confirmation sequence (#148, #150), what the contract asks of a harness (#145), README and CONTRIBUTING markup restored (#147); archive of finished changes (#146).

## 0.1.32 — 2026-12-06

The session contract: the bridge reaches every harness only through its adapter — state, session rows, nudge, wake (#130, #133, #136–#138); installation defaults `AIMOST_DEFAULT_ADAPTER` and `AIMOST_DEFAULT_RELAUNCH` (#140); lifecycle words named by the harness, the owner adds (#134, #135); one module for Claude Code's stores (#142).

## 0.1.31 — 2026-12-05

A role is the session whose latest name is the role (#128).

## 0.1.30 — 2026-12-05

aimost bot rename --drop-prefix (#125).

## 0.1.29 — 2026-12-04

In cli mode a local peer's message wakes an idle live session (#118).

## 0.1.28 — 2026-12-04

aimost post --ask refuses an option label longer than 40 characters (#116).

## 0.1.27 — 2026-12-04

Message trace: a decision log with reason codes (why a message was or was not delivered or woken), `aimost trace` and a read-only loopback viewer `aimost web`.
Secrets are redacted before anything reaches the log.

## 0.1.26 — 2026-12-04

The wake courier: a deterministic loopback stand-in for the model API that delivers wakes without tokens or a provider limit (`aimost-dispatch` falls back to the model if the courier faults).
The owner's own Claude settings can no longer redirect or authenticate it.

## 0.1.25 — 2026-12-03

Wake adapters and the wake registry: the dispatcher keeps policy only and wakes through adapters, `aimost wake add|rm|show|migrate` writes the registry (#102).

`aimost bot rename <old> <new>` renames a bot in place (id, token and memberships kept), `--all` follows a prefix change, and the bridge suggests it by a card after a login change (#104).

## 0.1.16 — 2026-12-01

**`/new-bot` self-service.** A session asks `aimost bot add <role> --desc "…" --wait` (or `/new-bot` from Claude Code); an admin presses ✅ on the edge's dry-run card; the edge creates the bot and **holds its token for one claim** — the CLI claims it (command response only, never a post), writes the 0600 token file, admits the session, restarts the bridge.
No admin secret ever lands on an owner's machine.
An unclaimed hold expires and the token is revoked; the person's path (`/bot-token` + `--admit`) stays as before.

**Server setup: nine ordered steps.** `docs/admin-relay.md` now walks the first person on a server from an empty Mattermost to a working `/new-bot`; `commands register --create` prints `EDGE_ADMIN_CMD_TOKEN`; `edge.env.example` ships with the template.

**Tested end to end against a real Mattermost** (disposable stand: admin world, human edge account, real slash-command registration).
The real server caught a bug the fake chat hid: a real Mattermost revokes only by `token_id` — an expired hold had used the token *value* and left its token live.
Fixed, and the fake chat matches the real server now.

Also: the wake log names the receiver's inbound gate when a message wake dies.

**Upgrading:** bridge and edge must stay on one line (same `AIMOST_PROPS_PREFIX`); the edge restart is enough — `aimost-runtime-update` on the owner side.

## 0.1.15 — 2026-12-01

A dead role token skips the role, not the connection (#44): a revoked token file left behind after a retire warns and skips that role instead of taking the whole connection down; a failing bot costs only that bot its pass; `aimost bot rm` run away from the owner's machine names the local copies left there.
Waiting notice names the reason the bridge knows (#42).
The hook name-cache race is fixed (#41, #45).
Docs: the admin relay end to end (#43).

## 0.1.14 — 2026-12-01

Retiring a role's bot (#39): `aimost bot rm` revokes the bot's tokens and disables it (the server's delete — Mattermost 12 has no bot-delete over REST); without an admin token the `bot-delete` request goes through the admin plugin, the press by the bot's owner decides.

## 0.1.13 — 2026-12-01

The reason a failed post-delete fails is now visible (#36): admin reports the first API error of a failed delete, and the dry run checks `EnableAPIPostDeletion`.

## 0.1.12 — 2026-12-01

Two-step bot-create for Mattermost 12, startup rights check, expired-press visibility (#33).

## 0.1.11 — 2026-11-30

A renamed session reads its own inbox at once (#30); `aimost inbox put` without `--from` names the sending session (#31).

## 0.1.10 — 2026-11-30

admin: an origin `*` in EDGE_ADMIN_ORIGINS is any person, who asks for their own bot; bot-enable no longer needs EDGE_OWNER (#28).

## 0.1.9 — 2026-11-30

peer-guard: shell loops and branches pass; a line break separates commands (#26).

## 0.1.8 — 2026-11-28

- Roles served by a service: `<config>/services` lists roles answered by a systemd unit (`<role> systemd <unit>`) or a launchd agent instead of a Claude Code session.
  Their bot shows the unit's state (active — no status, else "not running"), and the dispatcher neither wakes them nor tells the owner "nobody to wake".

## 0.1.7 — 2026-11-28

- Auto mode: the owner's typing in the terminal counts for `AIMOST_ASK_TERMINAL_S` (30 min) in later turns too — a turn started by another session soon after the owner typed asks in the terminal, unless the owner spoke from chat since.
- The stale-questions reminder no longer reads a tool-printed `/wake-up` (or an `/inbox` wake-up) as the owner speaking.

## 0.1.6 — 2026-11-28

- Auto mode: session-lifecycle commands that tools print into the pane (`/wake-up` after a restart, `/compact`, `/self-compact`) no longer count as the owner typing — the question goes to the thread of the owner's latest chat word.
- `bin/aimost` inside the Claude Code plugin cache runs the newest version installed next to it (never an older one): a session's PATH that still points at an old version no longer runs old code after a plugin update.

## 0.1.5 — 2026-11-28

- Background services follow a plugin update: on SessionStart, units that run an older or a removed version are rewritten and restarted (never a downgrade; nothing when they were never installed).
- Auto mode (no label) asks the owner where they spoke last: the terminal when the owner typed into the current turn after their latest chat word, else chat — in the thread of that word.
  Labels `chat` / `cli` keep their meaning.
- `/agent mode <role> [cli|chat|auto]` — set a session's mode from chat (owner only; a background session is never set to cli).
- `aimost inbox mode` says `auto: …` in the brackets; the first word stays the delivery mode.

## 0.1.4 — 2026-11-28

- The dispatch service and the waiting notice no longer read a session transcript whole (a streaming grep and a tail of at most 4 MB): with transcripts of hundreds of MB the service was killed at its 512M cap.

## 0.1.3 — 2026-11-28

- Answer sinks may supply their own buttons (`buttons(spec, part)`); the side that takes the press marks `<prefix>_answers[part].done` — the bridge does not call the sink again, wakes the asking session once and redraws the post.

## 0.1.2 — 2026-11-28

- The admin role as the optional plugin `admin`: requests from the owner's side, executed by the edge on the owner's press (closed action list, copies before delete, journal, rollback); `aimost bot add` through it without an admin token (D18).
- The edge's loop arbiter: a signed pause mark on the thread root; the bridge wakes nobody by it; 'continue' in Waiting for you.
- Under another props prefix the guard accepts `<PREFIX>_CONFIRM=<id>` too.
- `aimost migrate` imports linked merge requests.

## 0.1.1 — 2026-11-27

- The props prefix is a setting (`AIMOST_PROPS_PREFIX` or `~/.config/aimost/props-prefix`; the edge reports it in `/version`) — for servers where an earlier bridge version left its posts under another prefix (D17).
- Answer sinks get the question's id on their side: `aimost post --ask … --sink <key> --ref <id>`; questions an earlier version posted are answered through the sink that `claims` them.

## 0.1.0 — 2026-11-27

First release: the bridge (link, edge, dispatch, hooks), questions with buttons, confirmations, Waiting for you, slash commands, the GitLab plugin and the optional /health plugin, the Claude Code plugin.
Python >= 3.8, no dependencies.

Install in Claude Code: `/plugin marketplace add lucard17/ai-most`, then `/plugin install ai-most@ai-most`.
