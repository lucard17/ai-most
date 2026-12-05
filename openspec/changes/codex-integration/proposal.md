# Codex sessions get their hooks from setup, a turn source of their own, and a sandboxed default

## In plain words

Today an owner makes Codex read the chat by pasting a paragraph of the README into Codex's settings, and Codex then runs the safety checks blind: it cannot tell who started a turn, and it does not know its file-editing tool.
After this change `aimost setup --codex` installs the hooks, tells each turn who started it, stops a peer's turn from patching files, and starts a Codex role in a sandbox that still reaches the chat; a Codex session can also be named with `/rename`, and that name is its role.
Example: a colleague's chat post wakes the Codex role `builder`, and the model asks `apply_patch` to edit `src/app.py` — today the patch goes through, after this change it is refused; when the owner then types in the terminal, the turn is the owner's and the same patch is allowed.
Example of a name: the owner types `/rename ops` in a Codex session, and from then on the role is `ops`; when the session is closed and a post arrives for `ops`, the bridge finds `ops` in Codex's name list, takes its id and resumes `codex exec resume <id>`.

## Why

A Codex session reads the same inboxes as a Claude Code session, but only after the [owner](../../../docs/glossary.md#owner) copies a paragraph of the README into Codex's hooks configuration by hand.
Codex skips a hook until the owner trusts it, so a hand-copied block that was never trusted fails silently, the same half-configured first impression as a broken start.
The guards were written against Claude Code's transcript: for Codex the [bridge](../../../docs/glossary.md#bridge) cannot tell who started a turn, so the peer guard rests on marks alone — a mark set by a peer's post stays until a Stop with an empty inbox, and the owner's own prompt typed in the terminal does not clear it.
Codex edits files with `apply_patch`, a tool name the peer guard does not know, so a turn started by a peer's post can write any file today.
Codex runs commands in a sandbox whose defaults block the network and writes outside the workspace, so a sandboxed role cannot answer in the chat, and nothing in the bridge says which approval and sandbox settings a role should run under.
The maintainer's plan for Codex is hooks and resume first, then the app server; the resume is already in main — the bundled `codex` [adapter](../../../docs/glossary.md#adapter) with its map of role to session — and this change is the hooks stage.

## What changes

- A probe on a real Codex comes first: a documented, re-runnable procedure records what the hook input carries (the session id included), what a `Stop` answer `{"decision": "block"}` does, the `PostToolUse` and `apply_patch` formats, hook trust, and what the sandbox lets `aimost` do; its answers are written into `design.md` before any code.
- `aimost setup --codex` writes the bridge's hooks into Codex's user hooks file `$CODEX_HOME/hooks.json`: appended after the owner's own entries, never changing or reordering them, with a backup before every write, idempotent, and removable by `aimost setup --codex --remove`.
  The hooks call a stable shim under the bridge's config directory, so a plugin update does not change the hook commands and does not ask the owner to trust them again.
  `aimost setup --check` reports the Codex block — missing, stale, or half there — and names `/hooks` in Codex as the step that trusts it; the bridge never writes hook trust and never configures `--dangerously-bypass-hook-trust`.
- The bridge's own `UserPromptSubmit` hook labels every Codex turn by its source — the owner, the owner's chat message, or a peer — keyed by the turn's `turn_id`.
  A prompt that is neither the dispatcher's wake prompt nor the bridge's own Stop continuation is the owner's: it clears the peer mark, and a peer's post is never handed into it.
  The peer guard and the confirmation guard decide on the label of the current turn and fall back on the marks only when the turn carries no label.
- The peer guard covers Codex's `apply_patch`: in a peer turn a patch that touches a file outside the scratch directories is refused.
- A Codex session gets urgent events mid-turn on `PostToolUse` through `hookSpecificOutput.additionalContext`, as a Claude Code session does, instead of waiting for the end of the turn.
- `aimost setup --codex` also writes the bridge's Codex profile `$CODEX_HOME/aimost.config.toml` — `approval_policy = "never"` with `sandbox_mode = "workspace-write"`, which the guards complete — and, in the working directory each codex role pins with `-C`, a rules file `<dir>/.codex/rules/aimost.rules` that lets the session's own `aimost` commands reach the chat from the sandbox, with that directory marked trusted in `config.toml` (backup first, removable); the user's `$CODEX_HOME/rules` is never written.
  A role starts with `codex -p aimost`; the `codex` adapter's `hint` and the role's wake entry carry the profile — also for an installation whose `AIMOST_DEFAULT_ADAPTER` is `codex`, whose unlisted roles get that hint — and the bridge never writes `danger-full-access` or the sandbox bypass anywhere; `--check` names a role whose session runs outside the sandbox.
- A Codex session's role is its session name, as for Claude Code, given at any time and winning over `AIMOST_ROLE` once it exists; a launching tool gives it by typing `/rename <role>` into the session's pane, and for a session without a pane the bridge's first hook event appends the name to Codex's `session_index.jsonl`; the `codex` adapter finds a session by its name and resumes it by id.

## Impact

- Builds on the requirements the archived change `wake-adapters` put into main (the `codex` adapter, its map of role to session written by the first hook event, the session id read from the hook input, the resume by `codex exec resume`) and on `session-contract`, whose interface is capabilities of an adapter per harness: after this change the `codex` adapter has `find`, `hint` and `wake`, as today (`find` and `wake` learn the session name), and no `live`, `sessions` or `nudge` — Codex has no message tool and its state is not researched (`session-contract`: Q-nudge-without-a-message-tool, Q-codex-state), so its hooks read the inbox in the turn, and mid-turn on `PostToolUse`, not through a nudge.
  This change touches the adapter's `hint`, and its `find` and `wake` for the session name; it modifies none of the adapter requirement's text, which `session-contract` rewrites — the name rule is a requirement of its own that holds over the sentence "a resume resolves through the map alone".
- Affected specs: `delivery` (setup writes the Codex hooks; urgent events mid-turn for Codex; a Codex session's role is its session name; the adapter finds by name and resumes by id; the requirement "Codex uses the same inboxes" modified), `authority` (the Codex turn source; the peer guard over `apply_patch`; the sandboxed default for Codex roles).
- Affected code: `src/aimost/hooks.py` (the turn label; the role name from the session index; `PostToolUse` delivery, today a pass for Codex at `hooks.py:178`; `apply_patch` in the peer guard), `src/aimost/inbox.py` (the label next to the turn marks), new `src/aimost/codex_setup.py`, `src/aimost/cli_setup.py`, `src/aimost/firstrun.py`, new `src/aimost/codex_name.py` (the session index: lookup, append), `src/aimost/adapters/codex.py` (`hint`, `find`, `wake`), `src/aimost/data/codex/` (the profile and the rules templates), `src/aimost/cli_wake.py` or the module of `aimost wake add` (the rule for a codex role), `README.md` (the Codex paragraph), `docs/codex.md`.
- Tests: `tests/test_codex_setup.py`, `tests/test_hooks.py` (CodexTurnSource, CodexPeerGuard, InboxHook), `tests/test_setup.py`, `tests/test_adapters.py` (CodexAdapter), `tests/test_codex_name.py`, and the probe `tests/probe/codex-hooks.sh` with `tests/test_codex_probe.py`, run only with `AIMOST_CODEX_PROBE=1`.
- Operators: a Codex role may be named with `/rename <role>` at any time; a tool that opens the session in a pane does it for them (hand-off to the session plugin); a Codex role is set up again once — `aimost setup --codex`, then `/hooks` in Codex to trust the block, then the role started with `codex -p aimost`; the hand-copied README block keeps working until it is removed.

## Out of scope

- Delivery mid-turn by steering a running Codex turn, approval by a button with the turn going on, and waking a live idle Codex session belong to the later app-server change.
