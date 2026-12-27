# Design — connection-command

## Context

`connections.read_env` reads `KEY=VALUE` lines; every part of the *[bridge](../../../docs/glossary.md#bridge)* takes its settings through it.
Three places write such a file today: `aimost bot add` and `aimost bot rm` change `SESSIONS`, and a rename rewrites names.
Plugins keep their own keys in the same file, and the *bridge* does not know which of them are secret.

## Decisions

### D1. A list of shown keys, not a list of secrets
The code holds the keys whose values may be printed.
A key outside the list is hidden, so a new plugin's token is hidden on the day it appears, and forgetting to update the list costs a hidden setting, not a leaked secret.
`THREAD_ROUTE` stays hidden: its value is a command line, which may carry a token.
`URL` and `EDGE_PUBLIC` are shown without a user name, password, query or fragment.

### D2. A hidden value never travels in an argument
An argument lands in the transcript, in the shell's history and in the process list.
`set` therefore refuses a hidden key with a value argument, and takes it from `--from <file>` or from standard input with `--from -`.
The refusal names the key and does not repeat the value.

### D3. Any change needs the button, not only a change of a secret
`OWNER`, `CO_OWNERS`, `CONFIRMERS` and `EDGE_ACCOUNT` are not secret, but they say whose word counts; `URL` says where the *[bot](../../../docs/glossary.md#bot)* tokens are sent.
A session led by a chat text could name a new *[confirmer](../../../docs/glossary.md#confirmer)* and then be confirmed by them.
Sorting keys into powerful and harmless would need a second list that fails open, so every `set` and `unset` is one built-in dangerous pattern.
The rule is the existing confirmation guard: it acts in a turn started from chat or by a schedule, and the *[owner](../../../docs/glossary.md#owner)*'s own turn in the terminal passes.

### D4. One writer of a key
`set`, `unset` and the admission of a role go through one function: a lock beside the file, a fresh read under it, one line changed, a temporary file, a rename.
Comments, order and unknown lines stay as they are.
No backup copy is made, because a copy of the file is one more place with the secrets; the output names the old value of a shown key, which is enough to go back.

### D5. The command does not restart the bridge
The running service reads the connections at its start.
`set` and `unset` say that a restart is needed and print the command, and they do not run it, so several changes cost one restart.

## Risks

- The guard reads command lines, so a script that hides the call is not seen; this is the known limit of the confirmation guard.
- An older version of the *bridge* has no such command; a machine that forbids reading the files needs the new version first.
