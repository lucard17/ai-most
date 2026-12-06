# Codex sessions get their hooks from setup and a turn source for the guards

## In plain words

Today an owner makes Codex read the chat by pasting a paragraph of the README into Codex's settings, and Codex then runs the safety checks blind: it cannot tell who started a turn, and it does not know its file-editing tool.
After this change `aimost setup --codex` installs the hooks, each turn is told who started it, and a peer's turn can no longer patch files.
Example: a colleague's chat post wakes the Codex role `builder`, and the model asks `apply_patch` to edit `src/app.py` — today the patch goes through, after this change it is refused; when the owner then types in the terminal, the turn is the owner's and the same patch is allowed.

## Why

A Codex session reads the same inboxes as a Claude Code session, but only after the [owner](../../../docs/glossary.md#owner) copies a paragraph of the README into Codex's hooks configuration by hand.
Codex skips a hook until the owner trusts it, so a hand-copied block that was never trusted fails silently, the same half-configured first impression as a broken start.
The guards were written against Claude Code's transcript: for Codex the [bridge](../../../docs/glossary.md#bridge) cannot tell who started a turn, so the peer guard rests on marks alone — a mark set by a peer's post stays until a Stop with an empty inbox, and the owner's own prompt typed in the terminal does not clear it.
Codex edits files with `apply_patch`, a tool name the peer guard does not know, so a turn started by a peer's post can write any file today.

## What changes

- A probe on a real Codex comes first: a documented, re-runnable procedure records what the hook input carries (the session id included), what a `Stop` answer `{"decision": "block"}` does, the `apply_patch` format and hook trust; its answers are written into `design.md` before any code.
- `aimost setup --codex` writes the bridge's hooks into Codex's user hooks file `$CODEX_HOME/hooks.json`: appended after the owner's own entries, never changing or reordering them, with a backup before every write, idempotent, and removable by `aimost setup --codex --remove`.
  The hooks call a stable shim under the bridge's config directory, so a plugin update does not change the hook commands and does not ask the owner to trust them again.
  `aimost setup --check` reports the Codex block — missing, stale, or half there — and names `/hooks` in Codex as the step that trusts it; the bridge never writes hook trust and never configures `--dangerously-bypass-hook-trust`.
- The bridge's own `UserPromptSubmit` hook labels every Codex turn by its source — the owner, the owner's chat message, or a peer — keyed by the turn's `turn_id`.
  A prompt that is neither the dispatcher's wake prompt nor the bridge's own Stop continuation is the owner's: it clears the peer mark, and a peer's post is never handed into it.
  The peer guard and the confirmation guard decide on the label of the current turn and fall back on the marks only when the turn carries no label.
- The peer guard covers Codex's `apply_patch`: in a peer turn a patch that touches a file outside the scratch directories is refused.

## Impact

- Builds on the requirements the archived change `wake-adapters` put into main (the `codex` adapter, its map of role to session written by the first hook event, the session id read from the hook input) and on `session-contract`; the `codex` adapter and the inbox hook's delivery at `UserPromptSubmit` and `Stop` do not change.
- Affected specs: `delivery` (setup writes the Codex hooks), `authority` (the Codex turn source; the peer guard over `apply_patch`).
- Affected code: `src/aimost/hooks.py` (the turn label; `apply_patch` in the peer guard), `src/aimost/inbox.py` (the label next to the turn marks), new `src/aimost/codex_setup.py`, `src/aimost/cli_setup.py`, `src/aimost/firstrun.py`, `docs/codex.md`.
- Tests: `tests/test_codex_setup.py`, `tests/test_hooks.py` (CodexTurnSource, CodexPeerGuard), `tests/test_setup.py`, and the probe `tests/probe/codex-hooks.sh` with `tests/test_codex_probe.py`, run only with `AIMOST_CODEX_PROBE=1`.
- Operators: a Codex role is set up again once — `aimost setup --codex`, then `/hooks` in Codex to trust the block; the hand-copied README block keeps working until it is removed.

## Out of scope

- Delivery mid-turn by steering a running Codex turn, approval by a button with the turn going on, and waking a live idle Codex session belong to the later app-server change.
