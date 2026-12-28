# Harness adapters and the wake registry

An *[adapter](glossary.md#adapter)* is the bridge-side knowledge of one coding-agent harness.
The dispatcher decides when a role must be *[woken](glossary.md#wake)*; the *adapter* says how.
Behaviour is specified in `openspec/specs/delivery`; this page is the author's guide.
Why the interface asks so little of a harness, and what four harnesses offer, is in [harnesses.md](harnesses.md).

## The interface

An *adapter* is a Python module, duck-typed: no base class, no version pin.
It may define:

| Name | Required | What it is |
| ---- | -------- | ---------- |
| `NAME` | no | The *adapter*'s name, informational. The file name (or bundled name) is what is looked up. |
| `MODEL_FLAG` | no | How the harness names its model flag (`--model`, `-m`), informational for the dispatcher. |
| `PROVIDER_ENV` | no | A tuple of the names and name prefixes of the harness's provider and credential variables (the bundled `claude` names `ANTHROPIC_`, `CLAUDE_CODE_USE_`, `AWS_BEARER_` and `CLAUDE_CODE_OAUTH_TOKEN`). The dispatcher never passes a variable named here to a launch (see "The environment of a launch"), and when its environment carries one of an *adapter* in use it logs the names once at start, never the values. The dispatcher knows no harness's variable names itself. |
| `DROP_ENV` | no | A tuple of names and name prefixes of variables the dispatcher never passes to a launch of this *adapter*'s roles, matched in either case, in both rules and against a keep list (see "The environment of a launch"). The bundled `claude` names the proxy variables `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY`: a proxy in the dispatcher's unit is kept there for another harness (`codex` where direct access is refused), while Claude Code reaches its providers without one. The dispatcher knows no harness's variable name itself. |
| `HANDS_OFF` | no | `True` when the *adapter*'s launch command only hands the session to a harness daemon and exits (`claude --bg`). Its launch then runs in a systemd scope of its own without a memory cap, because the scope holds the client and not the session; every other launch runs under `AIMOST_WAKE_MEM`. |
| `DAEMON_UNIT` | no | With `HANDS_OFF`: the user unit that hosts the harness daemon under one memory cap (the bundled `claude` names `aimost-claude-daemon.service`). The dispatcher starts it before a resume when it is installed and not active; a unit that does not start is one line in `dispatch.log`, and the resume goes on. |
| `WAKE_DETACHED` | no | `True` when the *adapter*'s launch runs detached although it has `live` (a turn that can outlast a synchronous launch: the bundled `mcode`, whose wake is the ACP worker, `codex`, whose wake is a whole `codex exec resume` turn, and `opencode`, whose wake is an `opencode run --session` turn through its shared service). The dispatcher starts the launch detached and judges it by the inbox cursor, as for an *adapter* without `live` (`fire_and_forget`), while `live` still tells an open session; the retry floor `AIMOST_RESUME_RETRY_S` (900 s) holds for an unread batch. |
| `wake(name, *, model, args, flags, unread)` | no | Builds the launch of the role's session. An *adapter* without it has a closed role answered as `None` is: the owner gets the "nobody to wake" message with `hint`. |
| `live(name)` | no | *Liveness* of the role's session: `none`, `idle`, `busy` or `waiting`, `None` when the query did not answer. `idle` is the *adapter*'s word that the session can be told to read its inbox now; a harness that shows a session busy after its turn ended answers `idle` for it. The dispatcher asks it of every role's *adapter*, the `claude` *adapter* included, and reads no session list or transcript itself. |
| `sessions()` | no | The harness's live sessions as a list of rows: `name`, `status` (`idle`, `busy` or `waiting`), `waiting_for` (what a waiting session waits for, a string), `cwd`, `background` (nobody reads its terminal) `role_session` (it was started as an agent role) and, when the *adapter* knows them, `session_id`, `started_at`, `last_active_at` (epoch seconds) and `superseded_in` (the id of the live session the conversation was continued in; such a row is a live process that is not current — the adapter lists it, and the dispatcher drops it before counting sessions); `None` when the query did not answer. When it lists two current rows with the role's name, the dispatcher wakes neither and tells the owner which is which, from those fields. The bridge ignores a field it does not know. The bot status, the waiting reminder, the `chat` that a live background or role session in `auto` resolves to and the refusal of `cli` for a background one read these rows and nothing else; an *adapter* without `sessions` has none of them, which is a shape of its harness. |
| `find(name)` | no | The harness session the role resolves to, as a string, or `None`. |
| `hint(name)` | no | The command that starts the role, as a string. |
| `held(name)` | no | The session the *adapter*'s last launch found held by another process (the harness refused to resume a session open elsewhere — of an *adapter* without `live`, or a race of the lock probe), as a string, or `None`. When a launch is not read within the check window, the dispatcher asks it: an answer logs one line naming the session as held, the events stay unread, and no wake failure is counted. |
| `nudge(name, text, *, fallback=False)` | no | Tells a live idle session to read its inbox now; `text` is the line to carry. Answers `"ok"`, `"target"` (the session is not there: the target's fault) or `"fault"` (the *adapter*'s own way is broken), alone or as a pair `(verdict, note)` with a one-line note: for `target` what the target said, for `fault` what the owner should read in the alert. An *adapter* without it leaves a live session to its own hooks. |
| `WRITE_TOOLS` | no | A mapping of the harness's tool names that write files or run commands to how their paths are read: the marker `"shell"` for a tool whose input carries a shell command, or a function `(tool_input, cwd)` that answers the list of paths the call writes, or `None` when it cannot read them. The authority guards read it from the bundled module of the harness whose hook asks, without calling the *adapter* and never from a discovered one. Without it the peer guard is not enforced for that harness, and `aimost setup --check` says so and fails. |
| `READ_TOOLS` | no | The names of the tools known never to write a file, run a command or send anything outside the session; none is also in `WRITE_TOOLS`. In a peer turn they pass, any tool in neither constant is refused unless the owner lists it in `<config>/peer-tools`. Read from the bundled module like `WRITE_TOOLS`. |
| `role_of(hook_input)` | no | The role name the session carries, or `None`. Read from the bundled module like `WRITE_TOOLS`; a harness without it finds no role, so no guard applies to it, and `aimost setup --check` fails for it. |
| `turn_origin(hook_input, since)` | no | Who started the current turn, from what the harness's own record shows: `owner` (the owner's words started it or were typed into it at or after `since`, the time of the peer mark, `0` when there is none), `owner_chat`, `peer` or `unknown`. It never raises. Read from the bundled module like `WRITE_TOOLS`; without it the guards decide on the marks alone. |
| `refuse(reason)` | no | The hook output that makes the harness refuse a tool call: a tuple of stdout text, stderr text and exit code. Read from the bundled module like `WRITE_TOOLS`; without it a refusal has the Claude Code form. |
| `QUESTION_TOOLS` | no | The names of the harness's terminal question dialog. A dialog the ask guard lets through is written into the question registry and gets its *[mirror card](glossary.md#mirror-card)* in chat ([asks](asks.md)); without it the harness has no terminal question to mirror. Read from the bundled module like `WRITE_TOOLS`. |

Anything else a module carries is ignored.

The functions are the bridge's capabilities asked of a harness, not Claude Code's mechanics: the state of the role's session (`live`), delivery to a live idle session (`nudge`), bringing back a closed one (`wake`), finding the session (`find`), the owner's start hint (`hint`).
The dispatcher asks what an *adapter* can do and never which harness it is.
A harness with none of state, delivery and bringing back still works: its own hooks read the inbox on the role's next turn.
How a *[nudge](glossary.md#nudge)* travels is the *adapter*'s business; the bundled `claude` *adapter*'s way, the courier and the model messenger, is private to it and works because Claude Code has a tool that sends a message to another session.
Every function is optional, `wake` included: a harness with no launch of its own needs no more than a hint.

### What the bridge needs from a harness

The bridge asks five things of a harness, each one optional function.
An absent function is the shape of that harness, never a fault, and the dispatcher never asks which harness it is.

| The bridge needs | The function | What the bridge does with the answer | Without it |
| ---------------- | ------------ | ------------------------------------ | ---------- |
| To know whether the role's session is running, and what it does | `live`, and `sessions` for the whole list | `none` allows a closed launch as `relaunch` says, `idle` allows a nudge, `busy` and `waiting` leave the role alone, no answer leaves that harness alone for the pass | The role is treated as closed and fire-and-forget |
| To tell a live idle session to read its inbox | `nudge` | See below | A live session is left alone: its own hooks deliver the events on its next turn |
| To bring a closed session back | `wake` | `(argv, cwd)` is run as `relaunch` allows; `None` is "nobody to wake" | A closed role is never launched; the owner gets the "nobody to wake" message with the hint |
| To know which harness session the role is | `find` | Named to the owner by `aimost wake show` | The bridge claims nothing about it |
| To tell the owner how to start the role by hand | `hint` | The text goes into the "nobody to wake" message | The default text names `aimost wake add <role>` |

A harness with none of these still works: its hooks read the inbox on the role's next turn.

What the dispatcher decides for itself and never asks a harness: when a role is due (the floors `AIMOST_WAKE_MIN_S` and `AIMOST_RESUME_RETRY_S`, the unread count), the failure *[streaks](glossary.md#streak)* and their alerts, the `relaunch` policy, the owner's "nobody to wake" message, and whether a nudge or a wake worked.
That last verdict is the inbox cursor's: the session read its inbox or it did not, and no *adapter*'s `ok` says so.

Two settings name the installation's defaults, read by the dispatcher on every pass:

- `AIMOST_DEFAULT_ADAPTER` is the harness of a role that is not in the registry and of an entry that names no `adapter`; `claude` when it is not set.
  A name that does not load is told once in the dispatch log and `claude` is used.
  The "nobody to wake" hint, the *[liveness](glossary.md#liveness)* and the bot status of such roles are that *adapter*'s.
- `AIMOST_DEFAULT_RELAUNCH` (`on`, `warn` or `off`) is the `relaunch` of an entry that sets none; `warn` when it is not set.
  Any other value is told once in the dispatch log and read as `warn`.
  An entry's own `adapter` and `relaunch` always win; a role that is not in the registry is never launched by it.
  The registry file is not changed by either: a rewrite does not make a default an entry's own value.

The verdicts of `nudge`:

- `ok`: the message was handed over.
  The dispatcher arms the cursor check and logs `read` or `NOT read` by what the cursor did.
- `target`: the session is not there or refused.
  The dispatcher counts a failure of kind `-p` for the role and retries on the next pass; nothing else is run.
- `fault`: the *adapter*'s own way is broken.
  The dispatcher counts a failure of kind `courier`, and, when the signature of `nudge` names the keyword `fallback` (or takes `**kwargs`), calls `nudge(name, text, fallback=True)` in the same pass; the *adapter* then sends by its other way, and an answer other than `ok` is a failure of kind `-p`.
  An *adapter* whose `nudge` has no such keyword is asked once, and the repeat is the next pass.
  The note of a `fault` is added to the owner's alert, so it should say what changed.
- Raising, hanging past the bound (130 s, the fallback being a call of its own) or answering anything else is an `adapter` failure of the role.

The streak keys keep the names `-p` and `courier`; five failures of one kind in a row alert the owner once, the alert of kind `courier` waits for the end of the pass to learn whether the fallback delivered.
A module may carry `UNREAD_HINT = {"key": ..., "text": ...}`: when a message it sent is not read, the log line and the decision log name the gate that may have held it.
The design is `openspec/changes/session-contract/design.md`, the section "What the bridge needs from a harness".

`wake` receives the role `name`, the registry entry's `model` (a string or `None`) and `args` (a list of strings), the owner's `flags`, and `unread`, the number of unread events.
`flags` is a dict of the shape `{"args": [...], "settings": "..."}`: `args` is the owner's `AIMOST_WAKE_ARGS` split into words, `settings` is the role's resolved `--settings` value (empty when none).
An *adapter* applies what its harness understands and may drop the rest.
The *adapter* also composes the text the session is told to read: a command where the harness takes one (`claude` resumes with the plugin's command by its full name, `/ai-most:inbox`), a line naming `unread` where the wake word does.

`wake` returns one of three things:

- `(argv, cwd)`: the command as a list of strings and the directory to run it in.
  Everything is an argv element, never a shell string.
- `None`: there is no session behind that role's name.
  This is the "nobody to wake" case, not a failure; the owner gets a DM carrying `hint(name)`.
- It raises: a failure of this wake.
  The reason goes to the dispatch log in one line and counts as an `adapter` failure toward the role's failure streak.

`live(name)` returns `"none"`, `"idle"`, `"busy"` or `"waiting"`, or `None` when the query did not answer.
`hint(name)` is optional; without it the DM names `aimost wake add <role>`.

The session commands a harness's tools print into the pane (a restart, a compaction) are not the owner typing: a bundled *adapter* names them in its module constant `LIFECYCLE` (an *adapter* without one — `wake-up`, `compact`, `self-compact`), which the hook reads without calling the *adapter*.
A plugin that prints more names them in `<config>/lifecycle`, one command name per line, or in `AIMOST_LIFECYCLE` (space-separated); both add to the harness's list and never replace it.
The authority guards rest on four more facts of a harness: which tools write and which are known not to (`WRITE_TOOLS` and `READ_TOOLS`), how a session's role is found (`role_of`), who started the turn (`turn_origin`) and how a refusal looks (`refuse`).
A hook reads them from the bundled module of the harness named on its command (`aimost-hook peer-guard --harness claude`), as it reads `LIFECYCLE`: a hook runs on every tool call, so it never calls a discovered *adapter*, a shadowing file included, and importing a bundled module takes at most 50 ms (a test holds it).
A function that raises or does not answer within 1 s counts as missing for that call, and the guard decides on what remains: the marks, and the Claude Code form of a refusal.
Each of the four is optional; `aimost setup --check` says in plain words what a missing one leaves unguarded, and fails for a harness without `WRITE_TOOLS` or `role_of`.
The owner adds tools known not to write in `<config>/peer-tools`, one name per line; the file only adds read tools and never lifts a `WRITE_TOOLS` tool.
A detached launch gets the role in `AIMOST_ROLE` from the dispatcher, and the *adapter*'s command must keep it in the environment of the session it starts, because the session's hook names its role by it.
Every call into an *adapter* (`wake`, `live`, `hint`, the import of the module itself, a synchronous launch) is bounded by `AIMOST_WAKE_TIMEOUT_S` (60 s), and `nudge` by 130 s (it may run a model); a call that raises or does not return is an `adapter` failure of that role and stops no one else.
A `hint` that raises or does not return falls back to the default text, and an import that does not return makes the *adapter* unloadable.

## The environment of a launch

Every launch of an *adapter*, closed or detached, starts in one environment built by one rule, which the owner chooses with `AIMOST_LAUNCH_ENV`.
The reason it is a choice: a harness daemon that a launch starts passes its own environment on to every session it hosts later, the owner's own sessions included, so what a session needs differs between machines and cannot be listed in advance.

```mermaid
---
title: Closed launch of the claude adapter
---
flowchart LR
    D[aimost dispatch<br/>service] -->|"all (default): everything<br/>but provider variables<br/>listed: only a named list"| S["scope, no cap<br/>(HANDS_OFF adapter)"]
    S --> C["claude --bg --resume id<br/>client, exits at once"]
    C -->|starts it if absent| H[Claude daemon]
    H --> R["role session<br/>provider from --settings only"]
    D -->|the same rule| U["unit, MemoryMax=4G<br/>(adapter without liveness:<br/>the unit is the session)"]
```

| `AIMOST_LAUNCH_ENV` | What the launch gets |
| ------------------- | -------------------- |
| `all` (the default) | The dispatcher's whole environment, except the provider and credential variables of the *adapters* in use, the names or prefixes in `AIMOST_LAUNCH_ENV_DROP`, and the variables the role's *adapter* names in `DROP_ENV`. |
| `listed` | Only the bridge's own variables (`PATH`, `PYTHONPATH`, `AIMOST_*`), the session list below, and the names or prefixes in `AIMOST_LAUNCH_ENV_KEEP`, except the variables the role's *adapter* names in `DROP_ENV`. |

The session list of `listed`: `HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG`, `LC_*`, `TZ`, `TMPDIR`, `XDG_*`, `SSH_AUTH_SOCK`, `DBUS_SESSION_BUS_ADDRESS`, `DISPLAY`, `WAYLAND_DISPLAY`, `XAUTHORITY`, and `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` in either case.
In both rules `AIMOST_ROLE` names the role.
A list is separated by commas or spaces, and a name ending in `*` is a prefix: `AIMOST_LAUNCH_ENV_DROP="DISPLAY, GTK_*"`.

The provider rule holds in both: a provider or credential variable of an *adapter* in use (its `PROVIDER_ENV`) is never passed, even when `AIMOST_LAUNCH_ENV_KEEP` names it.
The provider a role's session runs on is the role's settings (`--settings`, `AIMOST_WAKE_SETTINGS`, `AIMOST_WAKE_ARGS`), never a process variable.
When the dispatcher's own environment carries such a variable, it logs the names (never the values) once at start.
An *adapter* may also name variables its launches never receive (`DROP_ENV`, names or prefixes, matched in either case).
That rule holds in both modes, beats a keep list, and applies to the roles of that *adapter* alone: the roles of other *adapters* still get those variables.
The bundled `claude` *adapter* names the proxy variables `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY`, because Claude Code reaches its providers directly while the proxy in the dispatcher's unit is there for another harness; the courier and the model messenger of `claude` drop them too.
It also names `CLAUDE_CODE_DISABLE_AGENT_VIEW`: a role's tab may run with it so that its session cannot move into the background, and a `claude` the bridge starts from that tab — a launch, the courier, the messenger, the agents list, the version query — would refuse `claude agents` and `--bg`; `clean_env` of the *adapter* drops it outside the launch rule.
A `cmd` entry of the registry is the owner's own command and keeps the dispatcher's whole environment with the `AIMOST_WAKE_*` variables.

Variables a machine may need to keep under `listed`:

- `TMPDIR` on macOS (the per-user temporary directory; it is in the session list), and any other path variable a tool reads.
- `XAUTHORITY` under X11 (in the session list), without which a graphical tool cannot open a window.
- A company's certificates: `NODE_EXTRA_CA_CERTS`, `SSL_CERT_FILE`, `REQUESTS_CA_BUNDLE`, which `AIMOST_LAUNCH_ENV_KEEP="NODE_EXTRA_CA_CERTS, SSL_CERT_FILE"` keeps.
- A proxy: `HTTP_PROXY`, `HTTPS_PROXY` and `NO_PROXY` are in the session list; a proxy with another name goes into the keep list.
  A `claude` role gets none of the three from the session list (its *adapter*'s `DROP_ENV`), and a `codex` role keeps them; a proxy with another name that the owner keeps reaches a `claude` role too.

Variables an owner may drop under `all`: a display (`DISPLAY`, `WAYLAND_DISPLAY`) for sessions that never open a window, and a toolkit's variables (`GTK_*`, `QT_*`).

## Discovery

`aimost` looks for `<adapter>.py` in three places, in order, and the first hit wins:

1. `$AIMOST_ADAPTERS_DIR`
2. `~/.config/aimost/adapters/`
3. the *adapters* bundled with the bridge

A file in an earlier place shadows a bundled *adapter* of the same name.
A module that fails to import, or that raises when asked to wake, unwakes only its own role.
The dispatcher loop and other roles are not affected.

## The bundled adapters

Four *adapters* ship with the bridge: `claude`, `codex`, `mcode` and `opencode`.
The first three are the harnesses whose hooks the bridge writes itself; for `opencode` the bridge's hooks reach the session through its OpenCode plugin, which `aimost setup --opencode` installs (`docs/opencode.md`).
Every other harness, and every other way to launch a known one, lives outside the bridge, in an *adapter* file of its own; the example below shows the shape.
The bundled set stays minimal on purpose: each bundled *adapter* is a promise to track its harness, and a surface-specific launch is the owner's policy, not the bridge's.

**`claude`** resumes the newest Claude Code session titled with the role name: `claude --bg <owner flags> -n <role> [--settings s] --resume <id> [--model m] /ai-most:inbox`, run from the session's own directory.
The command is given by its full name: Claude Code does not resolve a plugin's command by its short name `/inbox` when it is the first prompt of a background resume, and the session would answer "Unknown command".
It has `live`, from `claude agents --json` (one query for the roles of a pass), so the dispatcher also nudges a live session instead of relaunching it, with its own `nudge`.

**`codex`** resumes a closed session with `codex exec resume <session> <prompt>` detached, with `-m <model>` for the model, and nudges a live idle one through `codex queue`.
It declares `WAKE_DETACHED`: the dispatcher starts the resume detached and judges it by the inbox cursor; it applies neither of the owner's `flags` and logs that drop once.
It has `live`: Codex's thread writer lock (`$CODEX_HOME/thread-writer-locks/<session>.lock`) held means a live session — an open terminal or the desktop app, its `codex app-server` daemon, or a running `codex exec resume`; while it is held, the tail of the session's rollout says `busy` after `task_started` and `idle` after `task_complete` or `turn_aborted`.
A lock file that cannot be opened or a probe that fails for another reason is no answer (`None`), not a closed session.
A resume Codex refuses because the session is open elsewhere ("active writer") is a live session, not a failed wake: the launch keeps Codex's stderr, and its `held` names the session for the dispatcher (a race of the lock probe).
The role resolves to a session only through the *adapter*'s own map of role to session, a JSON file under the bridge's state directory (`adapters/codex-sessions.json`).
A session joins the map in one of two ways:

- It speaks to the bridge for the first time through its hook, and the hook names the session and the role (the role comes from `AIMOST_ROLE`).
  The first session to speak keeps the role.
- A resume the *adapter* launches keeps the entry it resolved through.

A session that never spoke to the bridge has no entry and is no session of that name; the harness's most recent session (`--last`) is never used, it may be a stranger's.
The session directory must be pinned in the entry's `args` (`-C <dir>`); with none pinned the role reports no session.
Where the map holds nothing for the role, the owner gets the "nobody to wake" DM with the start command from `hint`.
The *adapter* checks that the `codex` binary is on `PATH` before launching, and a missing binary is an `adapter` failure of that role.
An entry that should wake a closed session needs `relaunch = "on"`: with `live` the registry's default is `warn`.

**`mcode`** (MiniMax Code) wakes a closed role with a detached worker, `aimost mcode-acp run <role> --unread <n>`, which starts `mcode acp` in the role's directory, resumes the session with `session/load`, sets `permissionMode` `default` (Ask) and the entry's model on that process, and sends the wake text as `session/prompt`; its permission requests become chat *[cards](glossary.md#card)* (`docs/mcode.md` §4, §5, §8).
It declares `WAKE_DETACHED`: the dispatcher starts the worker detached and judges it by the inbox cursor.
Its hooks have Codex's shape, so the hooks treat it as Codex's family.
Its role is found by the session's directory, because mcode runs a hook with a cleaned environment: the `--cwd` of the role's entry in the registry.
The role resolves to a session through the *adapter*'s own map (`adapters/mcode-sessions.json`), joined as for `codex`: the first hook that names the role keeps it.
It has `live` and `nudge` through the terminal multiplexer: where a window carries the role's name, its screen tells busy from idle and the wake is typed into it; `live` also answers `busy` while the role's ACP worker holds its lock; with no window the wake goes through the ACP worker.
The entry carries `--no-ptc`, and `aimost setup --check` warns where it does not.
At every Stop of a session whose directory names a role the inbox hook calls `record_usage`, which appends the turn's token usage from the session's `messages.jsonl` (`docs/mcode.md`, §7); it is not a dispatcher method.

## The bundled adapters, exactly

Four *adapters* ship with the bridge, `claude`, `codex`, `mcode` and `opencode`.
They are peers: reference implementations of the same interface for four harnesses, and the rule for a fifth harness is the same as for these.
This section says what each does, method by method, as the code does it today.
Every value in the examples was produced by calling the *adapter* against a scratch Claude Code directory and a scratch state directory.
"The dispatcher" is `src/aimost/dispatch.py`; "absent" means the module has no such function, which is a shape of that harness and not a fault.

Three things hold for the *adapters*.

- None creates a session from nothing.
  `wake` only resumes a session that already exists, and answers `None` when there is none.
- Only `mcode` types into a terminal window, and only to hand a live idle session its wake text through `nudge`.
  `claude` and `codex` never send keystrokes: a resume is a new process, and a live session is told through its harness.
- A launch happens only in the dispatcher's daemon.
  The *adapter* returns a command and a directory; the dispatcher runs it, inside a memory-capped transient unit when the user's systemd is available.

### One code path for every harness

The contract is that the dispatcher reaches a session of any harness in one way, by capability: `wake` for a launch, `live` for the state, `nudge` for telling a live idle session to read its inbox, `hint` for the owner's message, `find` for the session behind the name.
*Liveness* is an optional capability of a harness: an *adapter* with `live` lets the dispatcher tell idle from busy and resume only a closed session, and an *adapter* without it is fire-and-forget.
For *liveness* the code holds to that: the dispatcher asks `live` of the *adapter* of every role, the bundled `claude` *adapter* and an unlisted role included (it is asked of the *adapter* discovery finds under the name `claude`), so a `claude.py` the owner puts in the *adapters* directory is heard.
A query that answers `None` leaves only that harness's roles alone for the pass.
The list of sessions is the *adapter*'s too, through `sessions`: the dispatcher holds no knowledge of any harness's session list.
The nudge is the *adapter*'s too, through `nudge`: the dispatcher asks it of the *adapter* of every live idle role, holds no courier and runs no harness's program, and an *adapter* without `nudge` leaves its live session to its own hooks.

### The adapters side by side

| Method | `claude` (`src/aimost/adapters/claude.py`) | `codex` (`src/aimost/adapters/codex.py`) | `mcode` (`src/aimost/adapters/mcode.py`) | `opencode` (`src/aimost/adapters/opencode.py`) |
| ------ | ------------------------------------------ | ---------------------------------------- | ----- | ----- |
| Binary | `$AIMOST_CLAUDE_BIN`, by default `claude`. | `$AIMOST_CODEX_BIN`, by default `codex`. | `$AIMOST_MCODE_BIN`, by default `mcode`. | `$AIMOST_OPENCODE_BIN`, by default `opencode2` (the V2 npm shim; on a machine where V1 is installed, `opencode` on `PATH` is the old harness). |
| `MODEL_FLAG` | `--model`. | `-m`. | `--model`. | `-m` (`provider/model`, as `opencode run --model` takes it). |
| `LIFECYCLE` | `wake-up`, `compact`, `self-compact`: the session commands the harness's tools print into the pane, which are not the owner typing (`turn_origin.py` reads the constant of the bundled *adapter* without calling it). | `compact`, `wake-up`, `self-compact`: `compact` is the harness's, the other two are the plugin's, typed into any pane. | `compact`, `wake-up`, `self-compact`: typed into any pane, as for Codex. | Absent: the harness's session commands are not typed into a pane by the bridge; the default list stands. |
| `WRITE_TOOLS` | `Bash` (`"shell"`), `Edit` and `Write` (the path in `file_path`), `NotebookEdit` (the path in `notebook_path`). | `Bash` (`"shell"`) and `apply_patch`: the paths of every `*** Add File:`, `*** Update File:`, `*** Delete File:` and `*** Move to:` header of the patch text in `tool_input["command"]`, resolved against `cwd`; `None` without patch text or without a header with a path (`patch_paths`). | `bash` (`"shell"`), `write` (the path in `path`), `edit` (the path in `file_path`) and `run_code`: programmatic tool calling runs code whose paths cannot be read, so its reader answers `None` and a peer's turn is refused it. The tool names are lower case. | `shell` (`"shell"`), `write` and `edit` (the path in `path`). `execute` and `subagent` are in neither list, so a peer turn is refused them until the owner names them in `peer-tools`. The tool names are lower case. |
| `READ_TOOLS` | `Read`, `Grep`, `Glob`, `LS`, `NotebookRead`, `WebSearch`, `WebFetch`, `TodoWrite`, `BashOutput`, `ExitPlanMode`, `AskUserQuestion`, `ToolSearch`, `ListAgents`. Not `Task`, `Agent`, `Skill`, `KillShell`, `SendMessage`, `Monitor`, the scheduling tools or an MCP tool. | Empty: no Codex tool has been recorded as never writing. | `read`, `glob`, `grep`. | `read`, `glob`, `grep`, `webfetch`, `websearch`, `question`. Not `subagent`, `execute` or `skill` (a skill may run scripts, as on Claude Code). |
| `role_of(hook_input)` | `AIMOST_ROLE`, else the last custom title of the session's transcript. | `AIMOST_ROLE`. | `AIMOST_ROLE`, else the `cwd` of the hook input looked up by directory: the `--cwd` of an `mcode` entry of the wake registry (of two entries on one directory the first keeps it), then `<config>/mcode-roles.json`, which wins on a clash; `None` for no `cwd`, an unknown directory or an unreadable registry. mcode runs a hook with a cleaned environment, so no variable of the bridge reaches it. | `AIMOST_ROLE`, else the role whose session the hook input names by its session id (`session_id`, `sessionID` or `sessionId` of the hook input) in the *adapter*'s map — the shared service runs a session without the role's environment, so no variable of the bridge reaches a hook there. `None` without one. |
| `turn_origin(hook_input, since)` | Reads the tail of the session's transcript: `owner` when the owner typed into the terminal at or after `since`; `unknown` otherwise, and it never answers `owner_chat` (the `.chat` mark is the source for Claude Code). | Reads the turn label `<marks>/<role>.turn` that the bridge's own `UserPromptSubmit` hook writes: for the label whose `turn_id` is the input's, `owner` → `owner`, `chat` → `owner_chat`, `peer` → `peer`; `unknown` for `wake`, no label, a label of another turn or one that cannot be read. | As for Codex: the turn label `<marks>/<role>.turn` of the turn whose `turn_id` is the input's, `owner` → `owner`, `chat` → `owner_chat`, `peer` → `peer`; `unknown` for `wake`, no label, a label of another turn or one that cannot be read. | Reads the turn label `<marks>/<role>.turn` of the turn whose `turn_id` is the input's: `owner` → `owner`, `chat` → `owner_chat`, `peer` → `peer`; `unknown` for `wake`, no label, a label of another turn or one that cannot be read. |
| `refuse(reason)` | The `permissionDecision: deny` JSON on stdout, exit code 0. | The reason on stderr, exit code 2. | The reason on stderr, exit code 2. | The reason on stderr, exit code 2 (the plugin turns it into a thrown error of the tool's `execute.before` hook). |
| Stores read | Every Claude Code configuration directory in use: the process's own (`$CLAUDE_CONFIG_DIR`, else `~/.claude`), each provider folder's own (`<config home>/providers/<provider>/claude`, existing directories) and the main `~/.claude` (`$AIMOST_CLAUDE_CONFIG_DIRS`, `os.pathsep`, replaces the list after the first). The transcripts under `projects/*/<id>.jsonl` (an id found in several: its most recently written copy). `live` runs the harness's own `claude agents --json` once per directory with its own `CLAUDE_CONFIG_DIR` and merges the rows; for a live session it reads the tail of its transcript (the last 64 KiB, cached by path, size and modification time) for a `continued-in` record, for a busy session whose turn ended or that has been quiet the end of its transcript. | The *adapter*'s own map `<state>/adapters/codex-sessions.json` (`$AIMOST_STATE_DIR`, by default `~/.local/state/aimost`), the turn label under `<state>/marks`, the stderr of its last launch `<state>/adapters/codex-wake/<role>.err`, and of Codex's own: the thread writer lock `$CODEX_HOME/thread-writer-locks/<session>.lock` and the tail of the session's rollout under `$CODEX_HOME/sessions` (`CODEX_HOME`, default `~/.codex`). | The *adapter*'s own map `<state>/adapters/mcode-sessions.json`, the turn label under `<state>/marks`, the wake registry and `<config>/mcode-roles.json` for `role_of`, the mcode data directory's session messages (`<dataDir>/v2/sessions/…/messages.jsonl`) for the usage records, the worker's lock `<state>/adapters/mcode-acp/<role>.lock` for `live`, and the terminal multiplexer's windows for `live` and `nudge`. | The *adapter*'s own map `<state>/adapters/opencode-sessions.json`, the turn label under `<state>/marks`, the service discovery file `<state>/opencode/service.json` (`$AIMOST_OPENCODE_STATE_DIR`, else `$XDG_STATE_HOME/opencode`, else `~/.local/state/opencode`; only a loopback `http`/`https` `url` with a `password` is used), and the HTTP API of the shared service with Basic auth `opencode:<password>`. |
| `find(name)` | Reads the map of roles first (`claude_store.session_of`): one entry per role, the session that last ran a bridge hook under that role, the directory it started in and the time the entry was written, in `session-map-<hash of the root>.json` in the state directory (`AIMOST_SESSION_MAP_DIR`). The bridge's `inbox` hook writes the entry on a hook run of a session whose latest title is the role (a child that inherited `AIMOST_ROLE` under another title writes nothing), only when the session id differs from the stored one; it then reads the first lines of the transcript for the start directory, because the hook's own directory follows every `cd`. A hook run of the same session reads one small file and writes nothing, and a failed write never fails the hook; a write lost to a concurrent one costs a lookup among all transcripts, never a wrong session. The entry is taken when its transcript still exists, its latest custom title is still `name` (read through the per-session title cache the hooks keep up to the end) and no other transcript modified after the entry's time or after the entry's own transcript, whichever is earlier, less `AIMOST_SESSION_MAP_SLACK_S` (2 s), has `name` as its latest title; those few transcripts are checked through the index below, which reads only what was appended to each since it last read it (one that cannot be read counts as having the title), and no other transcript is read. A deleted, renamed-away or outdated entry, a corrupt map file (read as empty and replaced by the next write) or a role with no entry falls back to the lookup among all transcripts, done at most once a role in a dispatcher pass: looks the title up in an index of every transcript's latest custom title (`claude_store.titles`), takes the transcript with the newest modification time whose latest title is `name` and answers its file stem, which is the session id: `aaaa-1111`. `None` when no transcript ends with that title. The match is the whole title, so the role `op` does not find a session titled `ops`, and a session renamed away from `name`, or a message quoting the title, does not count. From the session found it follows the chain of `continued-in` records (`claude_store.continued_in`, only the last 64 KiB of a transcript is read, cached by path, size and modification time) to the latest session of the chain, so a closed role resumes the latest conversation; a link whose transcript is gone or whose latest title is not `name`, or a cycle, stops the walk at the last session of the role found so far. The index keeps, per transcript, the size, the modification time, the offset read and the latest title, in memory and in a file per Claude Code root, `title-index-<hash of the root>.json` in the state directory (`AIMOST_TITLE_INDEX_DIR`): a lookup lists the transcripts and reads only the bytes appended since the last read (a transcript that got shorter or was replaced is read from its start), so the tree is read whole once, not once per lookup; the file is rewritten when a title or the set of transcripts changes, else at most every `AIMOST_TITLE_INDEX_SAVE_S` (60 s). | The value of `name` in the map, a session id, or `None`: with `{"b": "sess-1"}` it answers `sess-1` for `b` and `None` for every other name, and `None` when the file is absent or is not a JSON object. A session joins the map through `note_session(role, id)`, which is not part of the interface: the bridge's hook calls it when a Codex session names its role; the first session to speak keeps the role, a second one naming it changes nothing, and it never raises. | The value of `name` in the map, a session id, or `None`; `None` when the file is absent or is not a JSON object. A session joins the map through `note_session(role, id)`, which is not part of the interface: the bridge's hook calls it for the first hook that names the role, a second session naming it changes nothing, and it never raises. | The value of `name` in the map, a session id, or `None`; `None` when the file is absent or is not a JSON object. A session joins the map through `note_session(role, id)`, which is not part of the interface: the agent engine that created the session calls it, and so does the bridge's `inbox` hook on an opencode session's first prompt (the plugin hands the hook the role the session's metadata or title names); the first session to speak keeps the role, a second one naming it changes nothing, and it never raises. The *adapter* reads the map for `find` and `wake`, and writes it only from `note_session`. |
| `wake(name, ...)` | `None` without a session id. Otherwise `(argv, cwd)` with `argv` = `claude --bg <owner flags> -n <role> [--settings <file>] --resume <id> <entry args> [--model <model>] /ai-most:inbox`. With the owner's flags `--permission-mode bypassPermissions`, the settings file `/s.json`, the entry args `--x` and the model `sonnet`: `['claude', '--bg', '--permission-mode', 'bypassPermissions', '-n', 'ops', '--settings', '/s.json', '--resume', 'aaaa-1111', '--x', '--model', 'sonnet', '/ai-most:inbox']`. The last word is the plugin's command by its full name; the unread count does not travel in it. | `None` without a session in the map or without a directory pinned in the entry's `args` (`-C <dir>`, `--cd <dir>` or `--cd=<dir>`); never `codex exec resume --last`. Then it checks the binary is on `PATH` and raises `RuntimeError: the codex binary 'codex' is not on PATH` if not. Otherwise `(argv, cwd)` with `argv` = `/bin/sh -c <keep stderr> aimost-codex-wake <stderr file> codex exec <entry args> [-m <model>] resume <id> <text>` — the small shell wrapper keeps Codex's stderr in the file for `held` and passes it on; the Codex part, with the entry args `-C ~/w --x`, the model `gpt-5` and two unread events, `['codex', 'exec', '-C', '~/w', '--x', '-m', 'gpt-5', 'resume', 'sess-1', 'aimost dispatch → b: 2 new in the inbox. Read them with `aimost inbox unread b --ack` and answer in the thread of each event (`AIMOST_ROLE=b aimost post --via <via> --thread <thread> …`).']`. The count rides in the words. | `None` without a session in the map or without a directory pinned in the entry's `args` (`--cwd <dir>`); never the harness's most recent session. Then it checks the binary is on `PATH` and raises `RuntimeError: the mcode binary 'mcode' is not on PATH` if not. Otherwise `(argv, cwd)` with `argv` = `[<python>, '-m', 'aimost', 'mcode-acp', 'run', <role>, '--unread', <n>]` (with `--model <m>` at the end when the model is named) — the ACP worker, which reads the entry's args itself; with the model `minimax/MiniMax-M3.1-Flash` and two unread events: `[sys.executable, '-m', 'aimost', 'mcode-acp', 'run', 'b', '--unread', '2', '--model', 'minimax/MiniMax-M3.1-Flash']`. | `None` without a session in the map or without a directory pinned in the entry's `args` (`--cwd <dir>` or `--cwd=<dir>`); never the harness's most recent session. Then it checks the binary is on `PATH` and raises `RuntimeError: the opencode binary 'opencode2' is not on PATH` if not. Otherwise `(argv, cwd)` with `argv` = `<opencode> run --session <id> <entry args without --cwd> [-m <model>] <wake prompt>`; an entry `-m`/`--model` is kept and the entry's `model` is not added again. With the entry args `--cwd ~/w --agent role-agent --auto`, the model `opencode/big-pickle` and two unread events: `['opencode2', 'run', '--session', 'ses_1', '--agent', 'role-agent', '--auto', '-m', 'opencode/big-pickle', 'aimost dispatch → b: 2 new in the inbox. Read them with `aimost inbox unread b --ack` and answer in the thread of each event (`AIMOST_ROLE=b aimost post --via <via> --thread <thread> …`).']`. The count rides in the words. |
| Directory of the launch | `session_dir(id)` (`claude.py:27`): the `cwd` of the first of the first 50 lines of the session's transcript that has one and names an existing directory; the home directory (`/home/l17` in the run) without one or without the transcript. `--resume` looks the session up in the project of the current directory. | The pinned directory with `~` expanded: `/home/l17/w` for `-C ~/w`. | The pinned directory with `~` expanded: `/home/l17/w` for `--cwd ~/w`. | The pinned directory with `~` expanded: `/home/l17/w` for `--cwd ~/w`; `run --session` finds the session's own location on the service, the directory is where the process starts. |
| Owner's flags | `AIMOST_WAKE_ARGS` and the role's `--settings` ride in the command. | Dropped; the first drop in a process is logged once: `codex adapter: the owner's session flags (AIMOST_WAKE_ARGS, --settings) are Claude's and are not applied`. | Not applied (`AIMOST_WAKE_ARGS` and `--settings` are Claude's); unlike Codex the drop is not logged. | Dropped; the first drop in a process is logged once: `opencode adapter: the owner's session flags (AIMOST_WAKE_ARGS, --settings) are Claude's and are not applied`. |
| How it is launched | Synchronously, `claude --bg` returns at once and the session goes on in the background with no terminal; the dispatcher judges the exit code within `AIMOST_WAKE_TIMEOUT_S` (60 s), in the environment every *adapter* launch gets (with `AIMOST_ROLE=<role>` and, when the session's configuration directory is not the dispatcher's own, its `CLAUDE_CONFIG_DIR`), in a systemd scope without a memory cap (`HANDS_OFF`); the resumed session is a role by its title, which `-n <role>` keeps. | Detached through `WAKE_DETACHED` (a transient unit with `--working-directory`, or a plain child in a new session), not awaited; the environment is the one every *adapter* launch gets, with `AIMOST_ROLE=<role>`. The proof is the inbox cursor within `AIMOST_WAKE_VERIFY_S` (300 s), and an unread batch is launched again no more often than `AIMOST_RESUME_RETRY_S` (900 s). | Detached through `WAKE_DETACHED` (a transient unit with `--working-directory`, or a plain child in a new session), not awaited; the environment is the one every *adapter* launch gets, with `AIMOST_ROLE=<role>`. The proof is the inbox cursor within `AIMOST_WAKE_VERIFY_S` (300 s), and an unread batch is launched again no more often than `AIMOST_RESUME_RETRY_S` (900 s); the worker runs `mcode acp` and turns its permission requests into chat *[cards](glossary.md#card)* (`docs/mcode.md` §8). | Detached through `WAKE_DETACHED` (a transient unit with `--working-directory`, or a plain child in a new session), not awaited; the environment is the one every *adapter* launch gets, with `AIMOST_ROLE=<role>` (the shared service runs the session itself and does not carry that variable). The proof is the inbox cursor within `AIMOST_WAKE_VERIFY_S` (300 s), and an unread batch is launched again no more often than `AIMOST_RESUME_RETRY_S` (900 s). |
| `live(name)` | Present. Runs `claude agents --json` (20 s) in every configuration directory in use, with that directory's `CLAUDE_CONFIG_DIR`, as one snapshot kept `AIMOST_LIVE_TTL_S` (10 s), so the roles of a pass cost one query per directory; a live entry whose transcript ends with a `continued-in` record naming another live entry of the same name is marked `superseded_in` when that chain ends at a live session of the role (a cycle, a link to another name or to a session that is not live marks nothing), and the entries named `name` that carry a status and are not superseded are reduced: `waiting` if any waits, else `idle` if any is idle, else `busy`; `none` when no entry of that name has a status (a finished background session stays listed without one). With the scratch list, `ops` is `busy`, `old` (no status) is `none`, `w` is `waiting`, an unknown name is `none`. A `busy` session is `idle` when the last meaningful record of its transcript ends a turn or the transcript has not changed for `AIMOST_BUSY_QUIET_S` (120 s): the busy is then background work after the turn. `none` for every name when the binary is not installed; `None` when a query fails, times out or does not print a JSON list. See "Where the state comes from" below. | Present. Probes the session's thread writer lock `$CODEX_HOME/thread-writer-locks/<session>.lock` with a non-blocking shared flock (opened read-only outside Windows, the file is never created): free or gone — `none` (closed); held — the tail of the session's rollout gives `busy` after `task_started`, `idle` after `task_complete` or `turn_aborted`; `None` when the lock cannot be opened or probed, or is held but the rollout is missing or holds no task event. With no session in the map — `none`. | Present. `busy` while an ACP worker holds the role's lock (`<state>/adapters/mcode-acp/<role>.lock`, a non-blocking flock probe); otherwise finds the window of the terminal multiplexer (tmux) named like the role in the session `$AIMOST_MCODE_TMUX_SESSION` (by default `agents`) and reads its screen: `none` with no window; `busy` while the footer says `Esc stop` or `Running`, `Loading` or `Thinking` with a number of seconds; `idle` while the input line (`Ask Mcode to do anything`, or a line starting with `›`) is there; no answer for any other screen or when tmux does not answer. | Present. `none` with no session in the map or when the service answers 404 for it; otherwise asks the service: `waiting` while `GET /api/session/{id}/permission` or `GET /api/session/{id}/form` lists a pending item (what a person has to answer); `busy` while the id is in `GET /api/session/active` (the server reports only `running`); `idle` otherwise. `None` when the discovery file is absent, names no loopback URL with a password, or a query fails or answers HTTP other than 200. |
| `hint(name)` | `` `claude -n ops` in its directory, or `aimost wake add ops --relaunch on` `` | `` `codex` in its directory with `AIMOST_ROLE=builder` set so its hook names the role (it then joins the map this *adapter* resumes by), and `aimost wake add builder --adapter codex --args -C --args <dir> --relaunch on` `` | The one thing that is missing. With no entry: `` `mcode` once in the directory its entry names, and `aimost wake add b --adapter mcode --args --cwd --args <dir> --args --no-ptc` `` and a note that without `--no-ptc` a turn's commands reach the guards as one `run_code` call; with an entry that names a directory and no session: `` `mcode` once in <the directory>, the directory of its entry ``; with an entry without `--cwd`: the same `aimost wake add` command. | `` `aimost wake add <name> --adapter opencode --args --cwd --args <dir> --relaunch on`, and a session of the role in the map this *adapter* resumes by (`<state>/adapters/opencode-sessions.json`): the agent engine writes it when it creates the session, and with `aimost setup --opencode` the bridge's plugin joins a session whose title or metadata role is the role's name `` |
| `sessions()` | Present. The live entries of the same one snapshot as `live` (an entry with no status is a finished background session and is not listed) as rows; an entry marked `superseded_in` carries that field in its row and stays listed — it is a live process, still visible, just not current. With the scratch list, an entry `{name: a, status: waiting, waitingFor: permission, cwd: /w, kind: background, sessionId: x}` is the row `{name: a, status: waiting, waiting_for: permission, cwd: /w, background: true, role_session: false, session_id: x}`; `background` is the entry's `kind` being `background`; `role_session` is true when the session's transcript holds `"agentSetting":"` (a `grep`, once per session, never for a background one). `session_id`, `started_at` (the entry's `startedAt`, which the harness counts in milliseconds, as epoch seconds) and `last_active_at` (the modification time of the session's transcript) are the optional fields of the contract: the waiting reminder names the transcript of a wait by the id, and the message about two sessions under one name tells them apart by all three; a field the harness does not give is left out of the row. `None` when the query did not answer. | Absent: no list of live sessions, so a Codex session has no bot status, no waiting reminder and no `chat` default. | Absent: no list of live sessions, so an mcode session has no bot status, no waiting reminder and no `chat` default. | Absent: no list of live sessions, so an OpenCode session has no bot status, no waiting reminder and no `chat` default. |
| `nudge(name, text, *, fallback=False)` | Present. Addresses the one current live session of the role by its peer socket from the harness's session registry (`uds:<socket>` from `messagingSocketPath` by session id), and falls back to the role's name when no single current session has a socket — a same-named superseded process cannot receive the wake. Sends `text` as a message to the live session by the courier (`wakecourier`, a loopback stand-in for the model API that plays the one scripted turn, no tokens) run as `claude -p` with its own settings in `<state>/wake` (in the session's own `CLAUDE_CONFIG_DIR` when it is not the dispatcher's); the courier's verdict, not the exit code, is the answer: `ok`, `target` with what the tool said (the session is not reachable), or `fault` with a note for the alert (no verdict, a protocol verdict, a launch that did not start) that names the `claude` version change since the courier last worked, when there is one. `fallback=True`, and `AIMOST_WAKE_COURIER=model` directly, run the model messenger: a short `claude -p` on `AIMOST_WAKE_MODEL` (`haiku`) that carries `AIMOST_WAKE_ARGS` and the role's `--settings` and sends the line with its `SendMessage` tool (in the session's own `CLAUDE_CONFIG_DIR` too); a non-zero exit is `target`. It also carries `UNREAD_HINT`, the gate `crossSessionInbound`. All of this works because Claude Code has a cross-session message tool and speaks the Anthropic API, and no other *adapter* uses it. | Present. Runs `codex queue --thread <session> --message <wake prompt>`: the open session, or its `codex app-server` daemon still holding it, runs the prompt as its next turn and the session's own hooks hand the inbox; the prompt is the same wake text `wake` sends (the dispatcher's line names `/inbox`, which Codex has no command for). `ok` when queued; `target` when the role has no session, or Codex answers no rollout for the thread or an invalid thread; `fault` when the binary is missing or `codex queue` fails otherwise. `fallback=True` (the dispatcher's second ask after a `fault`) runs nothing and answers `fault`: the queue is the only way. | Present. Types `text`, white space folded into one line, into the role's window as literal keys and then Enter (`tmux send-keys`); the harness runs it as a turn, and its own hooks hand the inbox. `target` with no window, `fault` when tmux does not take the keys, otherwise `ok`. This is the only place where the bridge types into a pane for a role. | Present. Posts `text` into the role's session with `POST /api/session/{id}/prompt` (`delivery: queue`); the service returns at once and runs the prompt as the next turn. The dispatcher's line names `/inbox`, which OpenCode has no command for, so the prompt is the same wake text `wake` sends. `ok` when the service answered 2xx; `target` when the role has no session or the service answered 404; `fault` when the service is absent, does not answer or refuses otherwise. `fallback=True` (the dispatcher's second ask after a `fault`) runs nothing and answers `fault`: the prompt API is the only way. The body carries `metadata: {"role": <name>}` — the metadata reaches the bridge's plugin in the shared service. |
| `held(name)` | Absent: a resume of a live Claude Code session is judged by `live`. | Present. The session id when the stderr its last launch kept says "active writer" (an open terminal or the desktop app holds the session through `codex app-server`), else `None`; read once, the note is removed, and every launch starts with none. | Absent: it is not known whether mcode refuses a resume of a session an open terminal holds; a live window is told by `live`. | Absent: a session lives on the shared service, there is no writer lock to probe. |
| Refusals and failures | No session titled with the role: `None`, the "nobody to wake" DM. Binary not installed: the launch cannot start (exit code 127), a `resume` failure toward the role's streak. Transcript unreadable or without a usable `cwd`: the launch runs from the home directory and Claude Code itself refuses a session it cannot find there. | No map entry or no pinned directory: `None`, the DM. Binary not on `PATH`: an `adapter` failure of the role, one log line, retried on the next pass. A cursor that does not move after the window: an `adapter` failure; five in a row alert the owner — unless `held` names the session, which is one log line and no failure. | No map entry or no pinned directory: `None`, the DM with the `hint`. Binary not on `PATH`: an `adapter` failure of the role, one log line, retried on the next pass. A cursor that does not move after the window: an `adapter` failure; five in a row alert the owner. | No map entry or no pinned directory: `None`, the "nobody to wake" DM with the `hint`. Binary not on `PATH`: an `adapter` failure of the role, one log line, retried on the next pass. A cursor that does not move after the window: an `adapter` failure; five in a row alert the owner. |

### Where the state comes from

For `claude`, the state of a session is the harness's own: Claude Code keeps a state file per running session under its configuration directory, and `claude agents --json` in that directory aggregates them into a list of entries; the bridge asks every configuration directory in use and merges the lists.
The bridge reads from an entry only `name`, `status` (`idle`, `busy`, `waiting`; a finished background session has none), `sessionId`, `kind` (`background`), `waitingFor` and `cwd` (`dispatch.py:268`, `activity.py:295`).
The bridge itself opens only the `name` and `cwd` of the files in `<config>/sessions/*.json` (`connections.py:180`), for the start directory of a live session, and the `messagingSocketPath` of a live session by its `sessionId` (`claude_store.messaging_socket`) as the address a nudge is sent to.
It does not read a status or a process id from those files and does not check a process id for a session; the fields of the files beyond those two, and how Claude Code decides a session is gone, are not read by any code of the bridge and are not claimed here.
For `codex` the state is Codex's thread writer lock (`$CODEX_HOME/thread-writer-locks/<session>.lock`, probed with a non-blocking flock) and the tail of the session's rollout (`$CODEX_HOME/sessions/…/rollout-*<session>.jsonl`, an append-only JSONL: the last `event_msg` among `task_started`, `task_complete` and `turn_aborted`).
For `mcode` the state of a session is the lock of its ACP worker (`busy` while it is held) and the screen of the role's terminal window, read through the multiplexer (`live`); nothing of mcode's own directory is read.
For `opencode` the state is the harness's own shared background service, asked over loopback HTTP: `GET /api/session/active` says `running`, a pending `GET /api/session/{id}/permission` or open `GET /api/session/{id}/form` is `waiting`, a 404 on the session is `none`, and the discovery file `<state>/opencode/service.json` is the only place the URL and password come from.

### What the dispatcher does with a live Claude Code session today

| State of the session | What happens |
| -------------------- | ------------ |
| `waiting` | Nothing is sent. |
| `busy` | The `claude` *adapter*'s `live` answers `idle` when the transcript's last meaningful record ends a turn, or the transcript has not changed for `AIMOST_BUSY_QUIET_S` (120 s); otherwise nothing is sent. |
| `idle` | A message, not a resume: the courier runs `claude -p` with the bridge's own settings in `<state>/wake`, and the courier's answer is the verdict. A courier fault falls back to a short model run (`AIMOST_WAKE_MODEL`, default `haiku`) that sends the line to the session through its `SendMessage` tool; `AIMOST_WAKE_COURIER=model` chooses that run directly. The text is `aimost dispatch → ops: N new in inbox — /inbox`. |
| `none` | For a role in the registry, `relaunch` decides (see below): `on` runs the command of `wake` and waits for it; `warn` (the default) and `off` do not run it. A role that is not in the registry is never launched: the owner gets the DM described below. |
| no answer | The role is left alone for this pass, the log says so once an hour; other *adapters* and `cmd` entries go on. |

A live session of an *adapter* that is not `claude` is nudged the same way, by that *adapter*'s own `nudge`; with none the dispatcher sends nothing and the harness's own hooks deliver, and an *adapter* with no `live` is never live.

### A role that never had a session

The role has an inbox but no session of its name: for `claude`, no transcript's latest custom title is `<role>`; for `codex`, `mcode` and `opencode`, the role is not in the map or has no pinned directory.
`find` answers `None` and `wake` answers `None`.
The bridge does not create a session; it tells the owner in a DM from the role's bot when the inbox holds a chat event to answer through, and otherwise only in the dispatch log:

> ✋ ops: 3 unread in the inbox, but there is nobody to wake — no session with this name exists. Start it: `claude -n ops` in its directory, or `aimost wake add ops --relaunch on`.

The part after "Start it:" is the *adapter*'s `hint`, verbatim; `AIMOST_WAKE_HINT` replaces it when the owner sets it, and `{role}` in it is replaced by the role name.
A role that is not in the registry is in the same case, with the reason "it is not in the wake list" and the `claude` hint, because an unlisted role is taken to be a Claude Code session.
An entry whose `relaunch` is not `on` never reaches `wake` for a closed session: the DM carries the same hint with the reason that the registry does not let the dispatcher resume it.
Whether an *adapter* could also start a session is an open question, see `openspec/changes/session-contract/design.md`, Q-first-run.

## The registry

The registry is the file of roles the dispatcher may wake.
It lives at `$AIMOST_WAKE_LIST`, by default `wake.list` in the bridge's configuration directory, and it is TOML:

```toml
version = 1

[[entry]]
name = "reviewer"
adapter = "claude"
model = "sonnet"
relaunch = "on"

[[entry]]
name = "builder"
adapter = "codex"
args = ["-C", "/srv/build"]

[[entry]]
name = "pager"
cmd = ["sh", "-c", "notify-send \"$AIMOST_WAKE_PROMPT\""]
```

Fields:

- `name`: the role, matching the bridge's name pattern.
- `adapter`: the *adapter* name; absent means `claude`.
- `model`: passed to the *adapter*, which maps it to its harness's flag.
- `args`: extra launch arguments, passed to `wake` as a list.
- `cmd`: a black-box launch as an argv array, used instead of an *adapter*.
  The wake environment (`AIMOST_WAKE_ROLE`, `AIMOST_WAKE_COUNT`, `AIMOST_WAKE_PROMPT`) is handed to it.
- `relaunch`: `on`, `off` or `warn`; absent means `warn`.
- `version`: top level, written by the CLI; absent means 1. A file of a newer version is not loaded and says so.

An entry with a field the reader does not know is not woken, and the owner is told why.

Write the registry through the CLI, not by hand:

```
aimost wake add <role> [--adapter A] [--model M] [--args X]... [--cmd X]... [--relaunch on|off|warn]
aimost wake rm <role>
aimost wake show [<role>]
aimost wake migrate
```

`--args` and `--cmd` repeat, one element per occurrence, and are never split or shell-parsed: `--args -C --args /srv/build` is the two elements `-C` and `/srv/build`.
The writer refuses, writes nothing, and prints one line on stderr with exit code 2 when:

- the role name is outside the name pattern, or the model fails the model pattern;
- the *adapter* cannot be resolved through the discovery order (a typo would otherwise leave the role unwoken forever);
- `--relaunch` is given for a `cmd` entry or for an *adapter* without `live`, because their launch is the wake itself;
- the file is of a newer `version`, or is neither TOML nor the old line format (the line is named, with the repair).

Writes are atomic replacements under a lock, so two writers do not lose each other.
`aimost wake migrate` converts the old line format (`<name>`, `<name> --model <m>`, `<name> cmd <words>`) in place, idempotently, stamping `relaunch = "on"` on every converted entry except a `cmd` one.
It refuses while the running dispatch unit is older than the CLI or its version cannot be told, because an older reader would read the migrated file as garbage roles; run `aimost setup --fix` first.
The first `wake add` against an old-format file migrates it the same way.

A tool that hands work to roles asks `aimost inbox known` with the role names, and `--json` if it parses the answer, before it starts, instead of reading the bridge's files.
For each role it answers, reading only, whether the role has an inbox and an entry, the entry's `relaunch` with the default applied, the *adapter*, whether the *adapter*'s `find` gives a session to resume, `live`: the *adapter*'s own answer whether a session of the role is live now (`idle`, `busy`, `waiting` or `none`), and `wakes_closed`: true when a closed session would be resumed, that is the entry says `relaunch = "on"` and `find` gives a session.
`live` comes from the *adapter*'s `live` (the text form shows it as `role (live: idle)`) and never changes the exit code: a tool that hands a step to one of several roles prefers one whose session is live, and a closed one it would have to wake is `wakes_closed`'s business.
The exit code is 0 when every role would be woken, 1 when one would not, 2 for a usage error; `--json` prints one list, in the order given, and the text form names for each role the reason and the owner's command that changes it.
A `find` that is missing, raises or does not answer within `AIMOST_WAKE_TIMEOUT_S` gives `has_resume_session` null and `wakes_closed` false.
A `live` that is missing, raises, does not answer within the same time or answers anything else gives `live` null.
The command writes nothing and launches nothing (a note the *adapter*'s `live` would log to `dispatch.log` is muted for this call): whether a closed role is brought back stays the owner's `relaunch`, and the tool only tells the owner which role would not be.

## relaunch

`relaunch` is asked only of entries whose *adapter* has `live`, because only there does the bridge know a session is closed.

- `on`: a closed session is resumed through the *adapter*.
- `off`: it is never launched.
  A live session is still nudged; for a closed one nothing runs, no DM goes out, and the log names the leave-alone once an hour.
- `warn` (the default): nothing is launched; the owner gets one DM with the start hint per batch of new events, never repeated by a timer.

## How a wake travels

The path of an event from the inbox to the verdict "read", by the names in `src/aimost/dispatch.py`.

1. **The loop.** `serve` calls `pass_once` every `AIMOST_DISPATCH_EVERY_S` (5 s).
   A pass lists the inboxes and, for each role, first judges any wake still waiting for its verdict (`verify`), then counts the unread events.
   A role with none is done for the pass.
2. **One role.** `_one` is given the role's unread count and its registry entry.
   It reads the role's `woke` stamp (the event count and the time of the last wake) and does nothing while `AIMOST_WAKE_MIN_S` (120 s) has not passed and the session has not read its inbox since that wake, or while no event is newer than the stamp: a session that read its last wake gets the next event at once.
   A role whose inbox mode is `cli` is woken only for a local peer's message, a reminder, an `answer` or the owner's words in the thread of a question the role has open (read from the local question registry), and only when it is live and idle.
   Words wake only while that question is still open and only in its own thread: words in a DM discussion opened from the *card* (`💬 discuss in DM`) or written after the question closed wait for `/inbox`.
3. ***Liveness*.** `_one` loads the role's *adapter* (the entry's `adapter`, else `AIMOST_DEFAULT_ADAPTER`) and asks its `live` through `_adapter_live`, bounded in time.
   An *adapter* with no `live` makes the role closed; an *adapter* that raised, hung or gave no answer leaves the role alone for the pass.
4. **Three branches** by the answer:
   - `idle`: `_nudge_idle` asks the *adapter*'s `nudge`.
     A `target` or `fault` verdict is a failure counted by `wake_failed`; `ok` stamps `woke` and arms the check.
   - `none` (closed): the entry's `relaunch` decides.
     With `on`, `adapters.attempt` calls the *adapter*'s `wake`, which gives the command and its directory.
     The launch is run by `wake_run` for a harness that reports its end, or by `wake_detached` for one that does not.
     When the user's systemd is available, both run it in a systemd unit of its own: under the memory cap `AIMOST_WAKE_MEM` (4G) where the command is the session, and without a cap for a `HANDS_OFF` *adapter*, whose command only hands the session to the harness daemon and exits.
     The sessions of that daemon are bounded by its own unit instead: `aimost setup` installs `aimost-claude-daemon.service` (`claude daemon run`, `MemoryMax` = the setting `bg-mem`, `MemorySwapMax=0`), and the dispatcher starts it before the launch (`DAEMON_UNIT`).
     The setting `bg-mem` is `AIMOST_BG_MEM`, else the file `<config>/bg-mem`, else `50%` of the machine's memory; a size (`24G`), a share (`40%`) or `off` (no unit, as before).
     `aimost wake bg-mem [<value>]` shows it or sets it, and a new size reaches the running unit at once, so no background session is restarted.
     A daemon that was already running outside the unit stays there until it is moved, and the dispatcher starts no second one next to it: `aimost setup --check` names it with the command, which ends the background sessions it hosts — they come back on their next wake.
     With `warn` or `off` nothing is launched, and `orphan` tells the owner once, or the log says so, as described under `relaunch`.
   - `busy` or `waiting`: nothing is sent; the session's own hooks deliver on its next turn.
5. **The verdict.** `armed` records the time, the inbox cursor and the way the wake went.
   On a later pass `verify` compares the cursor: if it moved, the log says `wake <role> — read within N s` and the streak of that role ends; if not within `AIMOST_WAKE_VERIFY_S` (300 s), it says `NOT read`.
   No *adapter*'s `ok` is that verdict, only the cursor is.
   A resume of an *adapter* with `live` is also judged once earlier, by `settle`: on the first pass `AIMOST_WAKE_SETTLE_S` (60 s) after it, `live` answering `none` with the cursor not moved means the session was stopped at once.
   `_gone` then reports it without waiting for a streak: a reply in the thread of every unread chat post, from the role's own bot, and a DM to the owner with the start hint — once per batch of events.
   `wake_failed` counts the failures of one kind in a row; the fifth (`AIMOST_WAKE_ALERT_N`) sends one alert to the owner, and `wake_ok` clears the count.

```mermaid
---
title: A role that cannot start is reported at once
---
sequenceDiagram
    actor P as Colleague
    participant MM as Mattermost
    participant L as aimost link
    participant I as ops inbox
    participant D as aimost dispatch
    participant A as claude adapter
    participant S as role session
    actor O as Owner
    P->>MM: @ops please look
    MM->>L: post
    L->>I: the post as an event
    D->>I: every pass: unread events?
    I-->>D: 1 unread for ops
    D->>A: ops has no live session: wake(ops)
    A-->>D: the command: claude --bg --resume id
    D->>S: runs it
    S--xS: stopped by the harness within seconds
    Note over D: 60 s later (AIMOST_WAKE_SETTLE_S)
    D->>A: live(ops)
    A-->>D: none, inbox not read
    D->>MM: reply in the post's thread, from the ops bot:<br/>ops could not start, its owner is told
    D->>O: direct message from the ops bot:<br/>role, the post, how to start it by hand
    Note over D: retries every 15 min stay silent<br/>until a new event arrives
```

## Fire-and-forget and liveness

An *adapter* with `live` reports whether the session is alive, so the dispatcher resumes only a closed one and waits for a resume to end; the resume is retried no more often than every 15 minutes.
A *liveness* harness whose resume is not read never counts toward the failure streak; only a failed launch does.
An *adapter* with `live` that declares `WAKE_DETACHED` (the bundled `codex`, `mcode` and `opencode`: a turn can outlast a synchronous launch) has its launch started detached and judged by the inbox cursor like a fire-and-forget one, while `live` still tells an open session and the retry floor `AIMOST_RESUME_RETRY_S` holds for an unread batch.

An *adapter* without `live` is fire-and-forget.
The dispatcher starts the command detached and neither awaits it nor judges its exit code; there is no launch timeout.
A launch whose hand-off times out is not repeated within the same batch, the cursor decides.
The inbox cursor is the whole proof: if it moves within `AIMOST_WAKE_VERIFY_S` (300 s) the wake landed.
A cursor that did not move, judged at the latest when the next launch replaces the pending one, counts as an `adapter` failure of the role, and five such failures in a row (`AIMOST_WAKE_ALERT_N`) make one ALERT line and one DM to the owner.
A read wake ends the streak.
A fire-and-forget role is re-fired only per batch of new events, never by the 15-minute timer.
The only failure a detached launch can report before the hand-off is a missing executable, so an *adapter* checks for its binary and raises.

## A worked example: resume into a tmux tab

The question this page is asked first: "I want the resumed session in a tab I can see."
The bundled `claude` *adapter* resumes into a background session; an *adapter* of your own can choose the surface.
This one resumes the role's Claude Code session into a window of a tmux session.
It reuses the bundled `claude` *adapter* to find the session and its directory, and chooses only the launch.
It has no `live`, so it is fire-and-forget.

Save it as `~/.config/aimost/adapters/tmuxtab.py`:

```python
"""Resume a Claude Code session into a tmux window instead of a background session."""
import os
import shutil

NAME = "tmuxtab"
MODEL_FLAG = "--model"
SESSION = os.environ.get("AIMOST_TMUX_SESSION", "agents")   # the tmux session that holds the tabs


def hint(name):
    return f"`claude -n {name}` in a tab of the tmux session {SESSION!r}, or `aimost wake add {name} --adapter tmuxtab`"


def wake(name, *, model, args, flags, unread):
    if shutil.which("tmux") is None:   # the one failure a detached launch can report: raise, do not return None
        raise RuntimeError("tmux is not on PATH")
    from aimost.adapters import claude   # the bundled adapter already knows where a role's session lives
    sid = claude.find(name)
    if not sid:
        return None                      # no session of that name: the "nobody to wake" DM carries hint()
    resume = ["claude"] + [str(a) for a in flags.get("args") or []] + ["-n", name]   # the owner's permission flags
    if flags.get("settings"):
        resume += ["--settings", str(flags["settings"])]
    resume += ["--resume", sid] + [str(a) for a in args]
    if model:
        resume += [MODEL_FLAG, model]
    resume.append("/ai-most:inbox")
    cwd = claude.session_dir(sid)
    argv = ["tmux", "new-window", "-d", "-t", SESSION + ":", "-n", name, "-c", cwd,
            "-e", f"AIMOST_ROLE={name}"] + resume
    return argv, cwd
```

Register it, then check:

```
aimost wake add reviewer --adapter tmuxtab --model sonnet
aimost wake show reviewer
```

Notes on what it does:

- `flags["args"]` and `--settings` ride in the command exactly as in the bundled `claude` *adapter*, so a resumed session keeps the owner's `AIMOST_WAKE_ARGS` permission flags; `-n <role>` names the session as the bundled *adapter* does.
- `-e AIMOST_ROLE=<name>` puts the role in the new window's environment, so the session's hook names its role; the dispatcher's own environment does not reach a window of a running tmux server.
- The tmux session named by `AIMOST_TMUX_SESSION` (default `agents`) must already exist; otherwise the launch does nothing, the cursor never moves, and the streak alerts.
- A fire-and-forget *adapter* is called again for every new batch of events, and this one opens a window each time; if the role may already sit in a window, make `wake` check that first.

## The seam is tested

The *adapter* seam is proven by a test, not by this page: `FixtureAdapter.test_a_fixture_from_the_adapters_dir_wakes_without_core_changes` in `tests/test_adapters.py` writes an *adapter* file into a directory, points `AIMOST_ADAPTERS_DIR` at it, and wakes a role through it with no change to the bridge.
The neighbouring tests there cover discovery order, a broken *adapter* that unwakes only its role, and the streak feed.
