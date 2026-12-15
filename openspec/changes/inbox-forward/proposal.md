# A role that lives on another machine gets its events by forwarding: `inbox-forward`

## Why

A role's session can move to another machine, such as a container reached by `ssh` and `docker exec`.
The other roles on this machine still write to it with `aimost inbox put <role>`, and the *[bridge](../../../docs/glossary.md#bridge)* and its own writers do the same through the inbox.
Those events land in a local inbox nobody reads, and are lost.

## What changes

- A role is remote when `<config>/remote/<role>.json` exists; its `cmd` is a list of arguments, run without a shell, and the event goes to its standard input as one JSON line.
- A write into a remote role's inbox, from any source, is forwarded through `cmd` and not kept here.
  A failed forward is refused to the sender with exit code 4 and noted in `forward.log` without the text.
- Every forwarded event carries an `id`; the far side takes an `id` once, so a retry after a lost answer is not stored twice.
- `aimost inbox put-json <role>` is the far side: it reads one event from standard input into the local inbox and never forwards on.
- Roles that are not remote behave exactly as before.

## Impact

- Affected specs: `delivery` (one requirement added).
- Affected code: `src/aimost/forward.py` (new), `src/aimost/inbox.py` (`put`, `append`), `src/aimost/cli_inbox.py` (`put-json`), `src/aimost/link.py` (`Link.put` notes a failed forward).
- Affected tests: `tests/test_forward.py` (new).

## Out of scope

- A queue of undelivered events and their later resend: a refused send is the sender's to repeat.
- Moving a role's existing local inbox or session to the far machine.
