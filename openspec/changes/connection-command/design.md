# Design — connection-command

## Context

`connections.read_env` reads `KEY=VALUE` lines; every part of the *[bridge](../../../docs/glossary.md#bridge)* takes its settings through it.
`aimost bot add` and `aimost bot rm` change `SESSIONS` in such a file, and the renames rewrite names.
None of them takes a lock around the read and the write, and admission edits the first `SESSIONS` line while the reader uses the last.
Plugins keep their own keys in the same file, and the *bridge* does not know which of them are secret.

## Decisions

### D1. A list of shown keys, not a list of secrets
The code holds the keys whose values may be printed.
A key outside the list is hidden, so a new plugin's token is hidden on the day it appears, and forgetting to update the list costs a hidden setting, not a leaked secret.
`THREAD_ROUTE` stays hidden: its value is a command line, which may carry a token.
`URL` and `EDGE_PUBLIC` are shown without a user name, password, query or fragment.

### D2. A hidden value never travels in an argument, a shown one always does
An argument lands in the transcript, in the shell's history and in the process list, so a hidden key takes its value only from `--from`.
A shown key takes it only as an argument, for two reasons.
With `--from` a token file could be written to `TEAM` and printed back as the new value, and the confirmation would show a path whose content may change after the press.
No refusal repeats an argument, because a secret typed in the wrong place is still a secret.

### D3. Any change needs the button, not only a change of a secret
`OWNER`, `CO_OWNERS`, `CONFIRMERS` and `EDGE_ACCOUNT` are not secret, but they say whose word counts; `URL` says where the *[bot](../../../docs/glossary.md#bot)* tokens are sent.
A session led by a chat text could name a new *[confirmer](../../../docs/glossary.md#confirmer)* and then be confirmed by them.
Sorting keys into powerful and harmless would need a second list that fails open, so every `set` and `unset` is one built-in dangerous pattern.
The rule is the existing confirmation guard: it acts in a turn started from chat or by a schedule, and the *[owner](../../../docs/glossary.md#owner)*'s own turn in the terminal passes.

### D4. One writer of a key
`set`, `unset` and every other command that changes an existing connection file take one lock beside the file, read it under the lock, and replace it by a rename.
Comments, order and unknown lines stay as they are.
No backup copy is made, because a copy of the file is one more place with the secrets; the output names the old value of a shown key, which is enough to go back.

### D5. The command does not restart the bridge
Commands, hooks and the dispatcher read the connections on each call, so a change acts there at once; the link service reads them at its start.
`set` and `unset` say so and print the restart command, and they do not run it, so several changes cost one restart.

### D6. The hints of the bridge name the command
Several messages tell a person or a session to open the file or to edit it with `sed`.
Where a machine forbids sessions to open these files, such a hint is a dead end, so they name `aimost connection set` or `unset` instead.
Creating a connection stays the *owner*'s manual step.

## Risks

- The guard reads command lines, so a script that hides the call is not seen; this is the known limit of the confirmation guard.
- The pattern also matches the words in a search or in a commit message, as every built-in pattern does; the document says so.
- An older version of the *bridge* has no such command; a machine that forbids reading the files needs the new version first.
