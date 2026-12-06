# Design: the guards' harness facts through the adapter

Facts below were read in the code of `main` at be14839: `src/aimost/hooks.py` (`deny`, `is_codex`, `peer_guard`, `confirm_guard`), `src/aimost/turn_origin.py` (`_harness_words`), `hooks/hooks.json` (the Claude Code matcher `Bash|Edit|Write|NotebookEdit`) and the archived `session-contract`.
The Codex side was read in the open change `codex-integration` (#101).

## The picture

```mermaid
---
title: A guard asks the adapter for its harness's facts
---
flowchart LR
    H["hook input<br/>tool_name, tool_input, cwd, transcript_path, turn_id"] --> W["which harness<br/>(D6)"]
    W --> A["bundled adapter module<br/>WRITE_TOOLS, turn_origin, refuse"]
    A -->|"never a discovered adapter"| P
    subgraph P["one policy in hooks.py"]
        direction TB
        P1["weight of words, peer mark,<br/>read-only list, scratch directories,<br/>confirmation button"]
    end
    P -->|"allow"| OK["tool call runs"]
    P -->|"refuse(reason)"| R["the harness's refusal<br/>claude: deny JSON, codex: exit 2"]
    A -.->|"a fact missing"| C["aimost setup --check says<br/>what is unguarded"]
```

## Decisions

### D1. The three facts are the adapter's, and only the bundled module is asked

The rule: `WRITE_TOOLS`, `turn_origin` and `refuse` are read from the bundled module of the harness whose hook asks, imported the way `turn_origin._harness_words` imports `LIFECYCLE`; a discovered adapter, a shadowing file included, is never imported by a hook.
Why: the hook runs on every tool call, a slow or broken file must not slow or break it (the requirement of the single store reader already says so), and a guard must not be turned off by a file that says "nothing writes".
Otherwise: a plugin adapter named `codex` that carries an empty list would switch the peer guard off without a word.
Alternative rejected: a registry file of tool names the owner edits — it is the `lifecycle` file again, which may only add, and a guard fact cannot be only added to.

### D2. `WRITE_TOOLS` maps a tool name to how its paths are read

```python
WRITE_TOOLS = {"Bash": "shell", "Edit": paths_of("file_path"), "Write": paths_of("file_path"),
               "NotebookEdit": paths_of("notebook_path")}
```

A value is the marker `"shell"` (the input carries a command, which the bridge's read-only list judges: shell grammar is not a harness fact) or a function `(tool_input, cwd) -> list of paths or None`; `None` means "cannot read".
Why a mapping and not a set of names: the one thing that differs between Claude's `Edit` and Codex's `apply_patch` is where the paths are, and the policy needs exactly the paths.
Why the policy stays out: "every path inside the scratch directories" is the same sentence for both.
Alternative rejected: the adapter answers allow or deny itself — then the policy is in two adapters and the owner's `PEER_WRITABLE` has two readers.

### D3. `turn_origin(hook_input, since)` answers four words and never raises

`owner` — the owner's words started the turn or were typed into it at or after `since` (the time of the peer mark, `0` when there is none); `owner_chat` — the owner's chat message started it; `peer` — a peer's post started it; `unknown` — the harness's record does not say.
For `claude` it is today's reader: the transcript's turn start and the owner's mid-turn typing, answering `owner` or `peer` and `unknown` for everything else; the chat-started turn stays on the `.chat` mark, because a Claude Code transcript does not say it, so `claude` never answers `owner_chat`.
For `codex` the turn label of #101 answers all four; until then `unknown`, which is today's behaviour.
How the policy uses the answer: `owner` passes the peer guard and clears the peer mark; `peer` holds the peer guard even if the mark is gone (the Codex case, where a mark outlives the owner's typing); `owner_chat` arms the confirmation guard; `unknown` falls back on the marks exactly as today.
Why `since` is a parameter: today's rule compares the turn start with the mark's time, and a reader that does not know it cannot tell the owner's turn after the mark from the peer's turn before it.
Otherwise (the bridge keeps `origin(path)` and asks the adapter for a transcript path): Codex has no transcript the bridge reads, and the adapter that owns the record is the one that can say what it holds.

### D4. `refuse(reason)` answers stdout, stderr and the exit code

`claude`: the `permissionDecision: deny` JSON on stdout, exit code 0; `codex`: the reason on stderr, exit code 2. `deny` calls it; the `turn_id` test leaves `hooks.py`.
A harness whose adapter has no `refuse` gets the Claude Code form, because it is the form that fails closed: a harness that does not read it ignores the hook's stdout and runs the call, which `--check` names (D5), and the exit code 2 form would be read by a harness that does not know it as a crash of the hook.
Plugin-based harnesses (opencode's `permission.ask`, pi's `tool_call` block) run no hook process; their plugin calls `aimost hook` as a subprocess and translates the answer, and `refuse` is the form that translation reads.

### D5. A harness that names none of the facts is not guarded, and the check says it

The hook for such a harness lets the call through, as `peer_guard` lets through a session that is not a role; a line printed on every tool call would be noise.
The loud place is `aimost setup --check`: per bundled adapter and per adapter the wake registry names, one line per missing fact, in plain words — "the peer guard is not enforced for gemini sessions: its adapter names no WRITE_TOOLS" — and never a "guarded" line for a harness without `WRITE_TOOLS`.
Why not refuse everything in a peer turn when `WRITE_TOOLS` is missing: a harness whose hook is not even registered would be blocked by a rule it cannot reach, and a harness whose adapter is incomplete would stop working at all instead of working unguarded and named.
Why unguarded is acceptable at all: the alternative is no support for the harness, and the owner who runs one chose it; what is not acceptable is silence, which is the whole point of the line.
`turn_origin` and `refuse` missing are lesser gaps and get their lines too: marks alone (fails closed, but a mark survives the owner's typing) and the Claude Code refusal form.

### D6. Which harness is asking

Today `turn_id` in the input means Codex and its absence Claude Code.
The seam keeps that inference as the default (`is_codex` becomes the lookup of the harness name, still by `turn_id`) and lets a registration say it outright with the environment variable `AIMOST_HARNESS=<bundled name>`, which wins when set; an unknown name means "no facts" and D5. Why: two bundled harnesses need no new setting, and a third needs a way to name itself that does not depend on a guess from the input's shape.
Open question Q2 asks whether the variable is enough or the hook command should carry the name (`aimost hook peer-guard --harness codex`).

### D7. The order with #101, and what each owns

This change owns: the interface, the three reads, the policy calling them, the `claude` facts, the `codex` `refuse`, the check and the docs.
#101 owns: how Codex's turn label is written and read, and the `apply_patch` parser; both become entries in the codex adapter (`turn_origin` and `WRITE_TOOLS["apply_patch"]`) instead of branches in `hooks.py`.
Until #101, `codex` lists `Bash` only, so `apply_patch` in a peer turn is refused as an unlisted tool: stricter than today, and the strictness is the point.
If #101 merges first, its code sits in `hooks.py`, and the first task group here moves it into the adapter with its tests unchanged.
Duplicated requirements are avoided on purpose: the delta here says nothing of patch headers or of the label's storage.

### D8. An unknown tool in a peer turn is refused

The rule: when the hook is asked about a tool the adapter does not list in `WRITE_TOOLS`, and the turn is a peer's, the call is refused with a reason naming the tool and the adapter; in any other turn it passes.
Why deny: a guard that passes what it does not know is the hole this change exists to close — `apply_patch` is the proof.
What a wrong refusal costs: a read-only tool that is registered for the hook and not listed is refused with a message that says what to add, and the fix is one line in an adapter; a wrong allowance costs a peer's words writing into a repository.
What keeps this from refusing a whole toolbox: the hook sees only the tools its registration's matcher names (the plugin's is `Bash|Edit|Write|NotebookEdit`), so the unlisted tool arrives only when someone registered the hook for it.
Alternative rejected: allow unknown tools — the cost of being wrong is the asymmetric one.
Alternative open: a second constant `READ_TOOLS` for tools known to be harmless, so a matcher of `.*` could be used; Q1.

### D9. The cost of reading an adapter on every call

`importlib.import_module` of an already imported module is a dictionary lookup, and a hook process imports once per call; the two bundled modules must import nothing heavy at module level.
A test measures the import of both modules against a ceiling (Q5 asks which), so a later import of a big library into an adapter shows up as a red test and not as a slow shell.

## Risks

- A `claude` fact that differs by a hair from today's behaviour weakens a guard quietly; the existing `PeerGuard`, `ConfirmGuard` and `turn_origin` tests are the oracle and must pass unchanged against the adapter's facts.
- The check's "which adapters" list reads the wake registry; a role whose adapter file fails to load is reported by the existing wake-failure alerts, not twice.
- A stand-in adapter in tests must go through the same bundled-module road, or the tests prove the wrong thing; D1's shadow test guards that road.

## Open questions for the maintainer

- Q1. Unknown tool in a peer turn: refuse (proposed, D8) or add a `READ_TOOLS` constant so a wide matcher is possible?
- Q2. Is `AIMOST_HARNESS` the right way for a harness to name itself, or should the hook command carry `--harness <name>`?
- Q3. The role lookup `role_of` reads the session title through `claude_store` for every harness; is that a fourth fact to move, now or in #101?
- Q4. Should `claude` ever answer `owner_chat` (reading the chat marker out of the transcript), or is the `.chat` mark the permanent source for Claude Code?
- Q5. What ceiling for the import of a bundled adapter module in a hook (milliseconds)?
- Q6. Does `setup --check` exit non-zero for an unguarded harness, or is a plain line enough (proposed: the exit status of any other gap)?
