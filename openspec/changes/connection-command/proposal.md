# Read and change a connection without seeing its secrets: `connection-command`

## Why

A connection file holds settings a session needs — whom the *[bridge](../../../docs/glossary.md#bridge)* admits, the working hours, who may confirm — next to secrets: the button key and whatever a plugin keeps there.
A session that opens the file to read one setting prints every secret into its transcript.
Forbidding sessions to open these files is the cure, but then a session has no way to read a setting or to change one.

## What changes

- `aimost connection ls` lists the connections; `aimost connection show <name>` prints one with the values of known harmless keys and only the word `set` for every other key.
- `aimost connection set <name> <KEY>` and `unset` change one key and leave the rest of the file as it was; a hidden key takes its value from a private file or standard input, never from an argument.
- In a turn started from chat or by a schedule, `set` and `unset` need the *[owner](../../../docs/glossary.md#owner)*'s button; in a peer's turn only `ls` and `show` pass.
- Every command that changes a connection file takes one lock, and the *bridge*'s hints name the new command instead of the file.

## Out of scope

- Tokens of a *[bot](../../../docs/glossary.md#bot)*: `aimost bot` keeps writing them, and the new command prints only the names of the roles that have one.
- Refusing a session that opens the files by other means: that is the rule of the machine's own hooks.
- Creating a connection: it stays a manual step.

## Impact

- Affected specs: `connections` (new), `authority` (one requirement added).
- Affected code: `src/aimost/cli_connection.py` (new), `src/aimost/connections.py` (the shown keys, the one writer of a key), `src/aimost/botadmin.py` (admission and renames write through the same writer), `src/aimost/firstrun.py`, `src/aimost/link.py` and `src/aimost/edgecmds.py` (hints), `src/aimost/confirm.py` (a built-in pattern), `src/aimost/hooks.py` (the peer guard's rule).
- Affected tests: `tests/test_connection_command.py` (new), `tests/test_hooks.py`.
- Documents: `docs/connections.md` (new), `docs/authority.md`, `README.md`.
- Deployment: a new *bridge* release; no setting changes by itself.
