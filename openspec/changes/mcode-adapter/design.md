# Design: the `mcode` adapter

## Decisions

### D1. `mcode` joins the Codex family, with its own switches

The hook protocol of `mcode` equals Codex's in everything the *[bridge](../../../docs/glossary.md#bridge)* reads and writes, so the hooks keep one flow for the family and branch only on the facts an *[adapter](../../../docs/glossary.md#adapter)* names.
The family is a list in the hooks module (`claude` stays apart); adding `mcode` to it is the whole change in the flow.
Everything that differs is a fact of the *adapter*: the tool names, the role, the origin of a turn, the refusal, the session map, the wake and the live state.
The *adapter* is a bundled module with the same table of methods as `codex`, and a column in the *adapters* document.

### D2. The role comes from the directory

A hook of `mcode` runs with a cleaned environment, so no variable of ours reaches it; the one thing its input does carry is the session's `cwd`.
A role's directory is therefore its identity for hooks: the *adapter* reads the *[wake registry](../../../docs/glossary.md#wake-registry)* and takes the `--cwd` argument of every entry whose *adapter* is `mcode`.
A hand-kept map `<config>/mcode-roles.json` (directory to role) may add or override a directory; a directory that names no role, and has none above it, leaves the session without one, and every guard passes it, as for any session that is not a role.
Two entries with one directory are a conflict the *adapter* does not resolve: the first in registry order wins, and `aimost setup --check` names the pair.

| working directory | answer |
| --- | --- |
| the `--cwd` of the `mcode` entry `ops` | `ops` |
| a directory in `mcode-roles.json` only | its role |
| a directory in neither | no role; the guards pass |
| `AIMOST_ROLE` set (a future `mcode`) | that value |

### D3. The shell tool is a marker, not a name

`WRITE_TOOLS` already maps a tool name to how its paths are read, with `shell` for a tool whose input carries a command.
The confirmation guard and the quote guard compare the name with `Bash`; on `mcode`, which says `bash`, they never fired.
They now ask the *adapter*: a tool is the shell when it is `Bash` or when the *adapter* marks it `shell`.
A harness whose *adapter* has no such mapping behaves as before.

### D4. How a role is woken and kept in view

A wake is the detached ACP worker `aimost mcode-acp run <role> --unread <n>` in the role's directory, which reads the entry's arguments itself and resumes the stored session over `mcode acp` (the `mcode-acp` change); the id is noted by the first hook that names the role and is never overwritten.
A role that has no noted id or no `--cwd` is not woken, and the dispatcher says which of the two is missing.
Where a window of the terminal multiplexer carries the role's name, the *adapter* reports `busy` or `idle` from the footer of the screen and hands the wake as typed input; with no window the answer is `none` and the wake goes through the ACP worker.
The entry carries `--no-ptc`: with programmatic tool calling on, a turn's commands reach the guards as one `run_code` call, and the peer guard refuses that call whole.
A live window runs on the permission mode of the *[owner](../../../docs/glossary.md#owner)*'s `mcode` configuration; the ACP worker sets its own mode (the `mcode-acp` change).

### D5. The hooks file

The file is read only with the top-level `"enabled": true`; a handler's `timeout` is at most 10 seconds.
Setup follows the Codex setup: the *bridge*'s groups after the *owner*'s, a backup before every write, an atomic replace, a file that is not valid JSON never rewritten, a second run that changes nothing, `--remove` that takes out only the *bridge*'s handlers.
There is no trust step: `mcode` runs a listed hook without asking.
The matcher of the confirmation and quote guards is `bash|run_code`, and the peer guard has none.

### D6. What does not change

- The inbox, the marks, the *[turn label](../../../docs/glossary.md#turn-label)* and the guards keep their rules; only the lookups listed above are new.
- The *wake registry* keeps its format; a name with a slash in the model field is passed through `--args`.
- A role on `mcode` is not woken when it has no entry; the existing orphan notice applies.

## Open questions for the owner

1. **Q1.** Does a role's directory identify it, or should `aimost wake add` write the map itself so the registry is the only place to edit?
   The design assumes the registry.
2. **Q2.** Which permission mode should the setup recommend for a role: the harness's own `smart` or `full`?
   Superseded by the `mcode-acp` change: a live window runs on the *owner*'s `mcode` configuration, and the ACP worker sets its own `permissionMode` (`default`, Ask).
3. **Q3.** Should `aimost setup --check` warn when an `mcode` entry lacks `--no-ptc`?
