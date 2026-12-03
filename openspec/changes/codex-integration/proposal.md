# Codex sessions get their hooks from setup, a turn source of their own, and a sandboxed default

## Why

A Codex session reads the same inboxes as a Claude Code session, but only after the [owner](../../../docs/glossary.md#owner) copies a paragraph of the README into Codex's hooks configuration by hand.
Codex skips a hook until the owner trusts it, so a hand-copied block that was never trusted fails silently, the same half-configured first impression as a broken start.
The guards were written against Claude Code's transcript: for Codex the [bridge](../../../docs/glossary.md#bridge) cannot tell who started a turn, so the peer guard rests on marks alone — a mark set by a peer's post stays until a Stop with an empty inbox, and the owner's own prompt typed in the terminal does not clear it.
Codex edits files with `apply_patch`, a tool name the peer guard does not know, so a turn started by a peer's post can write any file today.
Codex runs commands in a sandbox whose defaults block the network and writes outside the workspace, so a sandboxed role cannot answer in the chat, and nothing in the bridge says which approval and sandbox settings a role should run under.
The maintainer's plan for Codex is hooks and resume first, then the app server; this change is the first stage, on top of the `codex` wake [adapter](../../../docs/glossary.md#adapter) the `wake-adapters` change ships.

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
- `aimost setup --codex` also writes the bridge's Codex profile `$CODEX_HOME/aimost.config.toml` — `approval_policy = "never"` with `sandbox_mode = "workspace-write"`, which the guards complete — and a rules file `$CODEX_HOME/rules/aimost.rules` that lets the session's own `aimost` commands reach the chat from the sandbox.
  A role starts with `codex -p aimost`, the adapter's hint and the role's wake entry carry the profile, and the bridge never writes `danger-full-access` or the sandbox bypass anywhere; `--check` names a role whose session runs outside the sandbox.
- From the wake-adapters change this one keeps the session id taken from the hook input and the resume by `codex exec resume`; it adds only the profile in the start hint and in the entry's arguments, and the rollout-file fallback for the session id only if the probe finds a hook input without one.

## Impact

- Depends on `wake-adapters`: the `codex` adapter, its map of role to session written by the first hook event and by a resume, and `aimost wake add` land first; this change does not touch the requirements that change modifies.
- Affected specs: `delivery` (setup writes the Codex hooks; urgent events mid-turn for Codex), `authority` (the Codex turn source; the peer guard over `apply_patch`; the sandboxed default for Codex roles).
- Affected code: `src/aimost/hooks.py` (the turn label, `PostToolUse` delivery and `apply_patch` in the peer guard for Codex), `src/aimost/inbox.py` (the label next to the turn marks), new `src/aimost/codex_setup.py`, `src/aimost/cli_setup.py`, `src/aimost/firstrun.py`, `src/aimost/adapters/codex.py` (the hint), `src/aimost/data/codex/` (the profile and the rules templates), `README.md` (the Codex paragraph), `docs/codex.md`.
- Tests: `tests/test_codex_setup.py`, `tests/test_hooks.py` (CodexTurnSource, CodexPeerGuard, InboxHook), `tests/test_setup.py`, `tests/test_adapters.py` (CodexAdapter), and the probe `tests/probe/codex-hooks.sh` with `tests/test_codex_probe.py`, run only with `AIMOST_CODEX_PROBE=1`.
- Operators: a Codex role is set up again once — `aimost setup --codex`, then `/hooks` in Codex to trust the block, then the role started with `codex -p aimost`; the hand-copied README block keeps working until it is removed.

## Out of scope

- Delivery mid-turn by steering a running Codex turn, approval by a button with the turn going on, and waking a live idle Codex session belong to the later app-server change.
