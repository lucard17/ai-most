# MiniMax Code (mcode) sessions with the bridge

How to run a MiniMax Code session as a role: the terminal program `mcode`, signed in to a MiniMax plan.
What is written here about `mcode` itself was run on a disposable stand on 16 December 2026 with `mcode` 0.8.8; a step that was not run says so.

## 1. Set up the hooks

```sh
aimost setup --mcode
```

It writes the *[bridge](glossary.md#bridge)*'s hooks into the user hooks file of `mcode`, `~/.minimax/hooks.json`, with the top-level switch `"enabled": true` that `mcode` needs to read the file at all:

| Event | Hook | Matcher |
| ----- | ---- | ------- |
| `UserPromptSubmit` | `inbox` — labels the turn, hands the inbox to a wake's turn | — |
| `PreToolUse` | `confirm-guard` and `quote-guard` | `bash\|run_code` |
| `PreToolUse` | `peer-guard` | none (every tool) |
| `PostToolUse` | `inbox` — urgent events after a tool call | — |
| `Stop` | `inbox` — the rest at the end of the turn | — |

Every handler carries `--harness mcode`, so the guards read the mcode *[adapter](glossary.md#adapter)*'s facts, a `name` (`aimost: inbox`, `aimost: peer guard`, …) and a `timeout` of 10 seconds, the most `mcode` allows.
`mcode` names its tools in lower case (`bash`, `write`, `edit`, `read`, `run_code`), and the guards that look at a shell command recognise the shell by what the *adapter* marks, not by the name `Bash`.
The confirmation guard also reads the script of `run_code`; a confirmation covers a command, not a script, so the refusal tells the session to run that command through the shell tool.

The handlers call a *[shim](glossary.md#shim)* of their own, `~/.config/aimost/mcode/aimost-hook`, whose content never changes; it runs the code named in the `code-root` next to it.
It is not the *shim* of Codex: the plugin's start-of-session hook points Codex's `code-root` at the released code, which would leave mcode's hooks on code that has no `mcode` *adapter*.
`mcode` runs a hook of its user file without asking for trust, so there is no trust step.

Your own hooks in the file are kept in their place: the *bridge*'s groups are appended after yours.
Before every write the old file is copied to `hooks.json.aimost-<UTC time>.bak`; a file that is not valid JSON is never rewritten.
A second run that finds the block current writes nothing and says so; a changed block is taken out and its groups are appended again after yours, so a group of yours that follows the old block moves up.
`aimost setup --mcode --remove` takes out only the *bridge*'s handlers and its skill files that match the shipped ones; a file that differs from them, or whose shipped file is gone, is left as it is and named, and the run exits non-zero.
Only a file with your own switch off is refused: `"enabled": false`, or groups of yours with no `"enabled": true` (`mcode` reads them only with the switch on, so they are dormant now).
`setup` does not write it, says why, and `--remove` leaves the key as it is.
A file with no key and none of your groups gets `"enabled": true`.

`aimost setup --mcode` also copies the *bridge*'s skills into mcode's user skills directory, `~/.minimax/skills/<name>/SKILL.md`: `inbox`, `remind` and `session-mode`.
mcode offers a skill to the model by its `description`, and a prompt that starts with `/inbox` runs the `inbox` skill.
A wake sent into a live window ends with the word `/inbox`, and the model loads the skill from its `description`.
A skill file that is current is left alone; a changed or unreadable one is written again, and a run that writes nothing says so.

## 2. Check

`aimost setup --check` reports the block wherever `mcode` is on `PATH` or `~/.minimax` exists: current, stale, partly there or missing, each with `aimost setup --mcode` as the fix.
A missing block is no fault while no role of the wake list runs on `mcode` (and `AIMOST_DEFAULT_ADAPTER` is not `mcode`): the check says the hooks are not needed yet.
It also fails when the *shim*'s `code-root` names code that has no `bin/aimost-hook`, or when a skill of the *bridge* is missing or differs from the shipped one — with `aimost setup --mcode` as the fix.

It warns, without failing, for an `mcode` entry without `--no-ptc` or without `--cwd`, and for two entries on one directory.

## 3. The role's entry

A hook of `mcode` runs with a cleaned environment: no variable of the *bridge*, `AIMOST_ROLE` included, reaches it.
The one thing its input carries is the session's `cwd`, so a role's directory is its identity for the hooks.
Register the role before its session starts:

```sh
aimost wake add <role> --adapter mcode --relaunch on --args --cwd --args <dir> --args --no-ptc
```

- `--relaunch on` lets the dispatcher resume a closed session of the role with the ACP worker (§5).
  An `mcode` entry without it has `relaunch = "warn"`: a closed role is not woken and the dispatcher sends its "nobody to wake" message instead.
- `--cwd <dir>` is the directory the session runs in.
  The *adapter* takes the role of a hook from the `--cwd` of the entry of this *adapter* whose directory is the hook's own or the nearest one above it (a role at the home directory or at `/` owns only that directory); of two entries on one directory the first keeps it.
  A hand-kept map `~/.config/aimost/mcode-roles.json` (`{"<dir>": "<role>"}`) may add or override a directory, and wins on a clash.
  A directory that names no role, and has none above it, leaves the session without one, and every guard passes it, as it passes any session that is not a role.
- `--no-ptc` turns programmatic tool calling off.
  With it on, a turn's commands reach the guards as one `run_code` call, whose paths cannot be read, and the peer guard refuses that call whole.
- The model goes through `--args --model --args <model>`: the registry's `--model` field does not accept a name with a slash.

In the shell of the session — the one its command tools run in — the *bridge*'s commands (`aimost confirm`, `aimost post`, `aimost remind`) find the role by the same directory.
`mcode` gives that shell its own tool variables (`__MAVIS_MCODE_TOOLS_*`), and a terminal outside `mcode` — not started from its shell — carries none, so a plain shell in a role's directory has no role.
An `AIMOST_ROLE` or a title of a Claude Code transcript wins over the directory.

## 4. Permission modes

`--permission` is the harness's own gate, in front of the *bridge*'s guards (`mcode` has a third value, `off`, that was not tried):

| Mode | What `mcode` does | What is left to the guards |
| ---- | ----------------- | -------------------------- |
| `smart` | Asks for each command it does not know. | The guards still refuse in the turns they are written for. |
| `full` | Asks nothing. | The guards are the only gate, as with Claude Code's bypass mode; an `aimost confirm` *[card](glossary.md#card)* still holds a dangerous command in a turn the *owner*'s chat message started. |

A live terminal window runs on the permission mode of your own `mcode` configuration (`~/.minimax/config.yaml`); the entry's `--permission` is not passed to `mcode acp`.
A woken turn of a closed role — the ACP worker (§5) — sets its own `permissionMode` to `default` (Ask) on its `mcode acp` process through `session/set_config_option`, leaving the user's configuration untouched.
`AIMOST_MCODE_ACP_PERMISSION` names another value for the woken run; its permission requests are asked as chat *[cards](glossary.md#card)* (§8).
The *bridge* itself neither raises nor lowers the mode of a live window: the terminal runs on the mode the *[owner](glossary.md#owner)* configured there.

## 5. Starting the session

The *bridge* never creates a session from nothing.
Start `mcode` once in the entry's directory (the terminal program, or `mcode exec "hello"`): its first hook names the session to the *bridge*, and the *adapter* wakes exactly that session later with a detached worker, `aimost mcode-acp run <role> --unread <n>`, where the entry's `relaunch` is `on` (§3).
The worker starts `mcode acp` in the role's directory, passing the entry's `--no-ptc` and append-system-prompt arguments, and sends `initialize`, `session/load` with that session (never `session/new`), `session/set_config_option` for `permissionMode` (§4) and for `model` when the entry names one, then `session/prompt` with the wake text.
A failed `session/load` or a refused config option ends the worker with a non-zero exit code and a line in `<state>/adapters/mcode-acp/<role>.log`; the wake is judged by the inbox cursor (`AIMOST_WAKE_VERIFY_S`), and an unread batch is launched again no more often than `AIMOST_RESUME_RETRY_S` (900 s).
While the worker runs it holds the role's lock, `<state>/adapters/mcode-acp/<role>.lock`: the *adapter*'s `live` answers `busy` meanwhile, and a second worker of the same role starts no `mcode` process.
The first session to name a role keeps it; the id is kept in `<state>/adapters/mcode-sessions.json`.
Without a session or without a `--cwd` the dispatcher's "nobody to wake" message names what is missing.

## 6. A live window

Where a window of tmux carries the role's name, in the tmux session named by `AIMOST_MCODE_TMUX_SESSION` (by default `agents`), the *adapter* reads its screen.
A footer that offers to stop a running turn means busy; a free input line means idle.
An idle window gets the wake text typed into it, and the harness runs it as a turn whose own hooks hand the inbox; with no window the wake goes through the ACP worker (§5), where the entry's `relaunch` is `on` (§3).
This is the only place where the *bridge* types into a pane for a role.

## 7. Usage and the plan's remainder

Every Stop of a session whose directory names a role reads the session's `messages.jsonl` from the offset of its previous read and appends one line per assistant message to `<state>/mcode-usage.jsonl`: `at`, `role`, `model`, `session`, `turn`, `message`, `fresh`, `cached`, `cache_write`, `out`.
A message already in the file is not written twice; a line without its closing newline waits for the next read; a session whose directory names no role records nothing.
The Stop hook of the inbox does this — nothing is switched on beyond `aimost setup --mcode`.

```sh
aimost mcode-usage report [--role R] [--days N] [--json]
aimost mcode-usage quota [--json]
```

`report` sums the usage file per role and model: turns (distinct turn ids), `fresh`, `cached` and `out` tokens; a broken line is skipped and a missing file is an empty report.
`quota` asks the provider's endpoint for the plan's remainder: per model the remaining percent of the 5-hour window and of the week, and the time to each reset; `--json` prints its `model_remains` array.
The key is `MINIMAX_SUB_KEY` in `~/.config/minimax/key.env` (`AIMOST_MINIMAX_KEY_FILE` names another file); it goes as `Authorization: Bearer` and never appears in the output.
The endpoint is `https://api.minimax.io/v1/token_plan/remains` (`AIMOST_MINIMAX_QUOTA_URL` overrides it); on this plan its `*_total_count` fields are zero and only the percents are meaningful.

## 8. Permission requests of a woken turn

A woken turn runs in Ask (§4): when `mcode acp` sends `session/request_permission`, the worker asks it as a question *card* of the role's bot (`post.Poster.ask`).
The *card*'s buttons are the request's options in their order, labelled by the option's `name` (made unique and clipped to 40 characters), with the meaning of the option's kind next to each; the first `allow_once` option is recommended.
A pressed button answers `mcode` with the option's `optionId` (`selected`); the *card*'s title names the role, the tool's title and the command or path, and its text shows the tool's name and kind with the input clipped (a write's `content` to 600 characters).

- The addressees are the *owner* and the role's *[confirmers](glossary.md#confirmer)* (`OWNER` and `CO_OWNERS` of the connection, and its `CONFIRMERS`).
- The *card* goes into the thread of the role's last unread chat event that names a connection, else the thread of the *owner*'s latest chat word (`<marks>/<role>.owner-at`), else the *owner*'s direct message.
- `mcode`'s own question — a request whose `kind` is `other`, or whose option ids begin with `questionnaire:` — is asked as that question: the question is the title, its options the buttons, no option is recommended.
- The *owner*'s decline, a free-text answer, an answer that matches no button, and no press within `AIMOST_MCODE_ACP_PERM_TIMEOUT_S` (900 s) answer `cancelled`; on the timeout the worker closes the *card* (`Poster.cancel`), and the *card*'s own deadline (`ttl`, the timeout in hours) closes it if the worker is gone.
- The worker consumes the answer event in the role's inbox only when it is the inbox's single visible unread event (`Inbox.ack_one`); with any other event unread the answer stays for the session's own read.
- A *card* that cannot be posted (no bot, the *[edge](glossary.md#edge)* not answering) answers `cancelled` with one line in the worker's log, and the turn goes on.
- A request that carries fewer than two options, or an option with an empty `optionId`, is answered `cancelled` with one line in the worker's log; no *card* is asked.

The worker's log is `<state>/adapters/mcode-acp/<role>.log`; its marker `<state>/adapters/mcode-acp/<role>.json` (`{"pid", "at"}`) exists while it runs.
`AIMOST_MCODE_ACP_PERMISSION` (§4), `AIMOST_MCODE_ACP_PERM_TIMEOUT_S` and `AIMOST_MCODE_ACP_POLL_S` (1 s, how often the worker looks for the answer) are the settings.
