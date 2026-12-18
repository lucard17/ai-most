# Run roles on MiniMax Code (`mcode`) through a bundled adapter: `mcode-adapter`

## Why

MiniMax Code (`mcode`) is a coding agent with its own harness, reached through a subscription of the MiniMax platform that also serves other models.
A role that runs on it today has no inbox, no guards and no wake: the *bridge* knows only `claude` and `codex`.
A prototype on a disposable setup showed that `mcode` takes the *[bridge](../../../docs/glossary.md#bridge)*'s hooks almost as Codex does, so the work is a small, honest delta and not a new family.

Four facts of the harness decide the shape, all recorded live on `mcode` 0.8.8:
- Its hook input and output match Codex's (`turn_id`, `session_id`, `additionalContext`, `decision: block`, exit code 2 refuses), so the Codex flow of the hooks serves it.
- A hook runs with a scrubbed environment: no `AIMOST_*` variable reaches it, so the role cannot come from `AIMOST_ROLE`.
- Its tools are named in lower case (`bash`, `write`, `edit`, `run_code`), so a guard that compares with `Bash` never fires; the prototype showed the confirmation guard silent on a merge command.
- A turn that runs code through programmatic tool calling reaches the guards as one `run_code` call, whose commands they cannot read.

## What changes

- `mcode` becomes a bundled *[harness adapter](../../../docs/glossary.md#adapter)* in the Codex family: the hooks, the *[turn label](../../../docs/glossary.md#turn-label)*, the inbox hand-over and the guards run as for Codex, with `--harness mcode`.
- `aimost setup --mcode` writes the *bridge*'s hooks into the `mcode` hooks file with the top-level switch on, beside the *[owner](../../../docs/glossary.md#owner)*'s own, with a backup and an atomic replace; `--remove` takes only the *bridge*'s handlers out.
  It uses its own *[shim](../../../docs/glossary.md#shim)* and its own `code-root`, so a release of the plugin that rewrites the Codex ones cannot point `mcode`'s hooks at code that lacks the *adapter*.
  It also copies the *bridge*'s skills (`inbox`, `remind`, `session-mode`) into `~/.minimax/skills/<name>/SKILL.md`; `--remove` takes out one that matches the shipped file, and `--check` reports a missing or changed one.
- The role of a hook is found by the session's working directory: the `--cwd` of an `mcode` entry in the *[wake registry](../../../docs/glossary.md#wake-registry)*, then an optional hand-kept map; `AIMOST_ROLE` still wins where it arrives.
- The guards recognise the shell tool through the *adapter*'s `WRITE_TOOLS` marker `shell`, not by the name `Bash`.
- A role is woken by `mcode exec --session <id>`; where its terminal window is open, the *adapter* reports it live and hands the wake through that window as typed input.
- A role runs with programmatic tool calling off (`--no-ptc`), so the guards see every command as its own call.

## Impact

- Affected specs: `delivery` (one requirement modified, four added).
- Affected code: new `src/aimost/adapters/mcode.py` and `src/aimost/mcode_setup.py`; `src/aimost/hooks.py` (the family list, the shell test, the session note by harness); `src/aimost/cli_setup.py` (`--mcode`); `src/aimost/adapters/__init__.py` (the bundled list).
- Affected tests: new `tests/test_mcode_setup.py` and `tests/test_adapters.py` cases for the `mcode` module; `tests/test_hooks.py` (the shell test, the role by directory).
- Deployment: a machine with `mcode` runs `aimost setup --mcode` once; each `mcode` role needs a wake entry with `--cwd` and the flags of the design (D4).
- Needs the *owner*'s answers to Q1 and Q2 before group 1 starts (`design.md`).
- Out of scope: the token usage of a turn and the remainder of the subscription's plan, and the permission requests of the agent-client protocol shown as chat buttons; both stay outside the *bridge*.
