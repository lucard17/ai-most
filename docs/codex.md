# Codex sessions with the bridge

How to run a Codex session as a role: the Codex CLI and the Codex view of the ChatGPT desktop app.
What is written here about Codex itself was run on a disposable stand on 8 December 2026 with Codex 0.174.0 (CLI and the desktop app's `0.174.0-alpha` build); a step that was not run says so.

## 1. Set up the hooks

```sh
aimost setup --codex
```

It writes the *[bridge](glossary.md#bridge)*'s hooks into Codex's user hooks file, `$CODEX_HOME/hooks.json` (default `~/.codex/hooks.json`):

| Event | Hook | Matcher |
| ----- | ---- | ------- |
| `UserPromptSubmit` | `inbox` — labels the turn, hands the inbox to a wake's turn | — |
| `PreToolUse` | `confirm-guard` and `quote-guard` | `^Bash$` |
| `PreToolUse` | `peer-guard` | `.*` (every tool) |
| `PostToolUse` | `inbox` — urgent events after a tool call, `additionalContextLimit` `0` | `.*` |
| `Stop` | `inbox` — the rest at the end of the turn | — |

Every handler carries `--harness codex`, so the guards read the codex *[adapter](glossary.md#adapter)*'s facts, and a `statusMessage` naming it (`aimost: inbox`, `aimost: peer guard`, …), the only label Codex shows for a hook: the desktop app lists them as "Hook 1", "Hook 2".

The handlers call a *[shim](glossary.md#shim)*, `~/.config/aimost/codex/aimost-hook`, whose content never changes; it runs the code named in `code-root` next to it.
`aimost setup --fix` and the plugin's start-of-session hook point `code-root` at a new version after an update, so the hook commands, and Codex's trust in them, stay as they are.

Your own hooks in the file are kept in their place: the *bridge*'s groups are appended after yours, because Codex keys a hook's trust by its position, and a group inserted before yours would make Codex ask you to trust yours again.
Before every write the old file is copied to `hooks.json.aimost-<UTC time>.bak`; a file that is not valid JSON is never rewritten.
A second run that finds the block current writes nothing and says so; a changed block is rewritten in its own positions.
When your `config.toml` declares hooks inline (`[[hooks.<Event>]]`), nothing is written, since Codex warns about a layer with both forms, and the command prints the same block as TOML for you to add there.

`aimost setup --codex` also checks that `aimost` resolves in a login shell.
Codex runs a session's commands through a login shell — the user's default shell unless told otherwise — which rebuilds `PATH` from the profile: a `PATH` set only in the environment of the Codex process does not reach the session, and its `aimost post` fails with `aimost: command not found`.
The shell checked is the user's login shell: `$SHELL`, else the account's shell; on Windows `bash`, Git Bash's; a shell that is not a POSIX one (`csh`, `nologin`) or cannot be run falls back to `bash`; `AIMOST_LOGIN_SHELL` names another one to check.
On macOS that shell is `zsh`, whose profile is `~/.zprofile`, not `~/.bash_profile` — a `PATH` added to the bash profile never reaches a session there.
Where `<shell> -lc 'command -v aimost'` prints nothing, the command names the fix, for example `ln -s <plugin>/bin/aimost ~/.local/bin/aimost`.

### Reaching the provider through a proxy

Codex talks to its provider through the standard proxy variables of its own environment: `HTTPS_PROXY`, `HTTP_PROXY` and `NO_PROXY` — set the upper-case names, the ones Codex reads.
`codex doctor` reports the variables it sees and whether the provider's WebSocket and HTTP endpoints answer through them (`respect system proxy` stays off: the variables are the switch).
A session woken by the *bridge* inherits the environment of the dispatcher; a session you start in a terminal takes the shell's.
Where Codex's provider is out of direct reach, put the variables there: the dispatcher service's environment for woken sessions, the shell profile or a wrapper around `codex` in `PATH` for terminal sessions.

## 2. Trust the hooks — nothing runs until you do

A hook you have not trusted is skipped **silently** in `codex exec` and in the desktop app: no prompt, no error, the session simply never sees its inbox.
Only the interactive CLI asks at start ("Hooks need review … new or changed" → "Trust all and continue").
The *bridge* never writes trust for you and never passes `--dangerously-bypass-hook-trust`.

- **Codex CLI**: type `/hooks` in an interactive session and trust the *bridge*'s hooks.
- **ChatGPT desktop app, Codex view**: Settings → Hooks ("User config, All projects") → **Trust all**, and check that the switch of every hook is on.

Trust is tied to each handler: any edit of a handler — its command, its timeout, even its `statusMessage` — makes that handler alone untrusted again, silently.
A change of the file a command runs keeps the trust, which is what the *shim* relies on.
The app writes its trust into `$CODEX_HOME/config.toml` (`hooks.state`), the file the CLI reads, so one `CODEX_HOME` needs trusting once.

## 3. Check

`aimost setup --check` reports the Codex block wherever `codex` is on `PATH` or `$CODEX_HOME` exists: current, stale, partly there or missing, each with `aimost setup --codex` as the fix.
A missing block is no fault while no role of the wake list runs on Codex (and `AIMOST_DEFAULT_ADAPTER` is not `codex`): the check says the hooks are not needed yet.
On Python 3.11 and later it reads `hooks.state` and says which of the block's handlers have no trust entry; on an older Python it says it cannot tell.
A trust entry is read as trusted once: the *bridge* cannot recompute Codex's hash, so after an edit trust the block again.
It also fails when `codex features list` shows `hooks` off (`codex features enable hooks`) or `aimost` is out of a login shell's reach.

A bridge block copied by hand from an older README (it runs `aimost-hook` without the *shim*) is kept as yours, and the check warns that both blocks call the inbox and names the hand-copied handlers to remove.
An event is still handed once while both run: the inbox is read through one cursor under a lock.

## 4. The role

Start the session with `AIMOST_ROLE=<role>` in its environment, the role being one whose bot the connection admits (`aimost bot add <role> --admit`).
The first hook of that session names its session id to the *bridge*; the bundled `codex` *adapter* resumes exactly that session later and never another one.

## 5. Waking a session

```sh
aimost wake add <role> --adapter codex --args -C --args <dir> --relaunch on
```

`<dir>` is the directory the session runs in.
On an event for a closed role the dispatcher runs `codex exec <args> resume <session id> "<wake prompt>"`; the session reads its inbox through its `UserPromptSubmit` hook and answers in the thread.
Codex's own flags go into `--args`, one per occurrence (for example `--args -s --args workspace-write`).
`relaunch = "on"` is needed for a closed session to be resumed: the adapter has liveness, so the registry's default `warn` only sends the owner the start hint.

### What the session's commands may do

`codex exec` runs with approval `on-request` and a sandbox (read-only unless told otherwise): a command that writes a file or reaches the network fails as needing approval, and a non-interactive run has nobody to ask — a role that has to post an answer or edit a file does nothing.
Pass the permissions in the entry's `--args`: `--dangerously-bypass-approvals-and-sandbox`, or `-s danger-full-access` with `-c approval_policy="never"` — for a woken role they do what `--dangerously-skip-permissions` does for a Claude role.
An interactive session asks the person in the terminal instead.
The example entry with full permissions: `aimost wake add <role> --adapter codex --args -C --args <dir> --args --dangerously-bypass-approvals-and-sandbox`.

### A session open in the terminal or the app is nudged, not resumed

Codex 0.174 runs an interactive session through a background `codex app-server` that stays after you close the terminal or the app for about a minute and keeps the session to itself.
While it runs (or while a `codex exec resume` turn does), the thread's writer lock `$CODEX_HOME/thread-writer-locks/<session>.lock` is held.
The codex *adapter* probes that lock: held means a live session, and the tail of the session's rollout (`$CODEX_HOME/sessions/…/rollout-*<session>.jsonl`) says whether a turn runs — `task_started` is `busy`, `task_complete` or `turn_aborted` is `idle`.
An idle live session is nudged with `codex queue --thread <session id> --message <wake prompt>`: the open session, or its daemon, runs the prompt as its next turn, and the session's own hooks hand the inbox.
A busy session is left alone: its hooks hand the events at its next `Stop` or after a tool call.
A closed one (the lock is free or gone) is resumed as above.
The dispatcher's resume refused with "active writer" — a race of the lock probe — is still read as a live session: the event stays unread, `dispatch.log` names the session as held, and no wake failure is counted.

Measured on 19 December 2026 (CLI 0.174.0, daemon 0.179.0, Linux): after closing the terminal the lock stayed held for 52 s, and a queued message in that time ran as a turn; a message queued with no lock waits in Codex's queue and is delivered at the next open of the session — which is why the nudge is sent only to a session whose lock is held.

## How a Codex turn is guarded

Codex has no transcript the *bridge* reads, so the *bridge*'s own `UserPromptSubmit` hook writes a *[turn label](glossary.md#turn-label)* for every turn, `<state>/marks/<role>.turn`, keyed by the turn's `turn_id`:

- `wake` — the dispatcher's wake prompt for this role;
- `owner` — any other prompt: you typed it, at the start of a turn or into a running one (Codex submits a typed message after the turn's next tool call, under the same `turn_id`);
- `listed` — a text a tool typed and listed in `<state>/marks/typed-auto.jsonl`: not your prompt, and a label the turn already has (`owner`, `peer`, `chat`) stays;
- `chat` and `peer` — a wake's turn raised by the events it was handed: your chat message, or a peer's post.

A label only goes up within a turn, except that your typed prompt takes the rest of the turn for you and clears the *[peer mark](glossary.md#peer-mark)*.
A continuation after the hook blocked `Stop` fires no `UserPromptSubmit` and keeps its `turn_id`, so it keeps its label.
The codex *adapter* answers the guards from the label of the current `turn_id`: `owner`, `owner_chat` (from `chat`), `peer`, or `system` (from `listed`); for `wake`, no label, or a label of another turn it answers `unknown`, and the marks decide as for any harness.

File edits reach the guards as `apply_patch`, with the patch text in `tool_input.command`.
In a peer's turn the peer guard reads the paths of every `Add File`, `Update File`, `Delete File` and `Move to` header, resolved against the session's directory, and lets the patch through only when all of them are inside the *[scratch directories](glossary.md#scratch-directory)*; a patch whose paths it cannot read is refused.
A model without Codex's native patch tool sends the same patch as a shell command (`apply_patch <<'PATCH' … PATCH`), which the guard reads as any other shell command.

## When the inbox reaches the session

| The turn | `UserPromptSubmit` | after a tool call (`PostToolUse`) | `Stop` |
| -------- | ------------------ | --------------------------------- | ------ |
| a wake's or a peer's | the unread events | the urgent ones (answers, messages, reactions) | the rest, as a continuation |
| yours | nothing | the urgent ones, no peer's post | the waiting events, as a continuation; a peer's post only as one line saying it waits |

In a turn you started, Codex answered your prompt and left the events handed beside it alone (the desktop app, `gpt-6.2-sol`), so they wait for the turn's `Stop`, where the *bridge* blocks the stop and Codex continues with them as a request of their own.
After a tool call the events go out as `hookSpecificOutput.additionalContext`; whether the model acts on that context depends on the model (a local open-weight model did, `gpt-6.2-sol` did not mention it), so an event handed there is handed once more at the same turn's `Stop`, under a line saying it came after a tool call and may already be done.
A subagent's tool call (`agent_id` in the input) is passed over.

## Removing the hooks

```sh
aimost setup --codex --remove
```

Only the *bridge*'s handlers go, with the same backup; your groups that followed them move up, and the command names them, because Codex asks to trust a moved group again.

## The probe — run it on a new Codex release

What the setup and the hooks rely on was recorded by a probe on the stand: `tests/probe/codex-hooks.sh` runs `codex exec` and `codex exec resume` in the stand's container (`tests/integration/codex`) with a recording hook, and `tests/test_codex_probe.py` checks the records (`AIMOST_CODEX_PROBE=1 AIMOST_CODEX_PROBE_REC=<probe.jsonl>`).
The questions that need the interactive CLI or your own trust are a manual checklist in the script's header.
Run both again on a new Codex release: a change of the hook input, the trust key or the patch format would break the guards quietly, and the *turn label* fails closed to the marks.

## The CLI and the desktop app together

Seen with the Linux preview of the app (`0.174.0-alpha.17`, in a container) and the CLI 0.174.0; the macOS and Windows apps were not tried.
On macOS the CLI 0.142 resumed a session from another process: `codex exec resume` wrote its turn into the same session (27 November 2026); ai-most's setup and hooks were not tried there.

On one `CODEX_HOME` they share the login, the settings, the hooks with their trust, and the history of sessions.
They do not share a live session: one side at a time holds it.
While the app runs it holds its own sessions — even idle ones — and `codex exec resume` of one of them fails with "active writer"; with the app closed, the CLI resumes it, and the app shows the CLI's turns in that session after it starts again — one session can be carried on from both, one at a time.
The app reads its list of sessions when it starts: a session begun in the CLI shows up in the app after the app is restarted.

## Not yet verified

- The setup command, the *turn label*, the patch guard and the repeat at `Stop` on a live Codex: they are covered by the test suite against the hook inputs the probe recorded.
  On a live CLI 0.174.0 (19 December 2026, Linux): the hooks trusted in `/hooks` ran in `codex exec`, the first prompt put the session into the map, a peer event woke it by `codex exec resume`, the wake's turn carried the `wake` label, and with `--dangerously-bypass-approvals-and-sandbox` the session ran `aimost inbox put` and the answer arrived.
  The thread writer lock and the rollout tail as liveness, and `codex queue` as the nudge of an idle open session, were also exercised on that CLI (with its daemon 0.179.0); the patch guard (`apply_patch`) and the repeat at `Stop` were not exercised live.
- A session open in the desktop app receiving a chat event without you typing: the adapter's `live` should see the app's writer lock and `codex queue` should hand the turn to it; not tried on the app.
- The writer lock probe on Windows: it was measured on Linux only, where the lock is a POSIX `flock`; whether Codex's lock is seen there is not verified (an unseen lock leaves the session `none`, and the "active writer" race still keeps the event).
- `.*` reaching an MCP tool and web search, and the hooks inside Codex's own sandbox: the probe has not called them yet.
