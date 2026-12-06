# The guards' harness facts come from the harness's adapter: `guard-seam`

## In plain words

The rules of the guards are one for every harness: a peer's chat post makes a turn read-only, the [owner](../../../docs/glossary.md#owner)'s typing hands it back, a dangerous command needs the owner's button.
But three facts under those rules are Claude Code's, written into the hook code: which tools write files, who started the turn, and how a refusal looks.
After this change each harness's bundled [adapter](../../../docs/glossary.md#adapter) names those three facts, the hook reads them from it, and the rules stay in one place.
Example: Codex edits files with `apply_patch`, a name the guard does not know, so a peer's post can make Codex patch any file; with the seam, a tool the adapter did not list is refused in a peer's turn, and the Codex change only adds one line to the Codex adapter.
A harness whose adapter names none of the three is not guarded, and `aimost setup --check` says so in plain words.

## Why

The authority policy is harness-neutral by its requirements, and the code is not.
`peer_guard` in `src/aimost/hooks.py` knows four tool names (`Bash`, `Edit`, `Write`, `NotebookEdit`) and returns at once for any other, so a harness whose file tool has another name passes unchecked: Codex's `apply_patch` today.
The origin of a turn is read from a Claude Code transcript by `turn_origin` and `claude_store`; Codex has no reader, so its peer guard rests on marks alone, and a mark set by a peer's post survives the owner's typing.
A refusal is built in `deny` by testing for `turn_id` in the input, which is the one place where a second harness changed the hook.
The adapter contract covers wake, liveness, nudge, sessions and the `LIFECYCLE` constant and says nothing of guards, so each new harness (the open Codex change [#101](https://github.com/lucard17/ai-most/pull/101), `codex-integration`; opencode and pi, which can deny a tool call and see a turn start, see `docs/harnesses.md`) would add more branches to the hook.
`LIFECYCLE` already settled how a harness fact reaches a hook that runs on every tool call: a constant of the bundled adapter, read without calling a discovered one.
The guard's facts need the same road.

## What changes

- A bundled adapter MAY name three guard facts, each optional: the constant `WRITE_TOOLS` (tool name to how its written paths are read), the function `turn_origin(hook_input, since)` (`owner`, `owner_chat`, `peer` or `unknown`), and the function `refuse(reason)` (the hook output that refuses a tool call in that harness).
- The hooks read them from the bundled module of the harness whose hook asks, never from a shadowing file in the adapters directory, as `LIFECYCLE` is read.
- `peer_guard`, `confirm_guard` and the owner-typed rule keep one policy and ask the three facts instead of the Claude Code literals; `deny` calls the adapter's `refuse`.
- The bundled `claude` adapter takes today's behaviour as its facts (its four tools, the transcript reader, the `deny` JSON); the bundled `codex` adapter takes exit code 2 and answers `unknown` for the origin until a turn source exists.
- In a peer turn a tool the adapter does not list is refused, and a listed tool whose paths cannot be read is refused; this closes the unknown-tool hole for every harness at once.
- `aimost setup --check` names, per bundled adapter and per adapter the wake registry names, which of the three facts are missing and what that leaves unguarded.
- `docs/adapters.md` (the interface table and the section "The bundled adapters, exactly") and `docs/harnesses.md` (the decision next to the `LIFECYCLE` one) describe the facts.

The relationship to [#101](https://github.com/lucard17/ai-most/pull/101): this change makes the seam, and `codex-integration` fills the Codex side.
Its requirements on the turn label (`CodexTurnSource`) and on `apply_patch` (`CodexPeerGuard`) stay its own: once both are merged the label reader is the codex adapter's `turn_origin` and the patch parser is the entry `apply_patch` of its `WRITE_TOOLS`.
Which lands first does not matter to behaviour; the order that avoids rework is this change first, then #101 putting its code where the seam says (design D7).

## Impact

- Affected specs: `authority` (the peer guard, the owner's words, the confirmation button's refusal modified), `delivery` (a new requirement for the adapter's guard facts; the setup check modified).
- Affected code: `src/aimost/hooks.py` (the three literals become calls), `src/aimost/adapters/claude.py` and `codex.py` (the facts), `src/aimost/turn_origin.py` (the transcript reader stays, called from the `claude` adapter), `src/aimost/firstrun.py` (the check lines).
- Affected docs: `docs/adapters.md`, `docs/harnesses.md`.
- Tests: `tests/test_hooks.py` (GuardSeam; PeerGuard, ConfirmGuard unchanged and green), `tests/test_adapters.py` (GuardFacts; BundledDocs), `tests/test_setup.py` (GuardCheck).
- Operators: nothing to do on Claude Code; a role on a harness whose adapter names no `WRITE_TOOLS` sees the new line in `aimost setup --check`.
  A shadowing adapter file that today relies on the hook asking it nothing is unaffected, because the hook never asked it.

## Out of scope

- The Codex turn label and the `apply_patch` parser, which are the requirements of #101.
- Bundled adapters for opencode and pi; their entries in `docs/harnesses.md` say what such an adapter could name.
