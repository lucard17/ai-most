# The bridge keeps a dialog database and a new thread needs its reason: `dialog-db`

## Why

A role talks in many chat threads, and nothing remembers why it opened each one, who took part, or whether the matter is closed.
The inbox holds events for waking, not a history to ask: "which threads of mine are still open", "what did I tell X about Y last week" are answered today by reading Mattermost thread by thread.
A role also opens new threads and writes into foreign channels without saying why, so people meet a post with no context and the *[owner](../../../docs/glossary.md#owner)* cannot tell later what it was for.
Memory layers built on top (for example a memory loader) need one place to read the dialogs from, with a cursor.

## What changes

- The *[bridge](../../../docs/glossary.md#bridge)* keeps a *[dialog database](../../../docs/glossary.md#dialog-database)*: `<state>/dialogs.sqlite` (mode 0600, WAL), shared by the roles of one state directory.
- It holds the dialogs (one per connection and thread), the role's part in each (reason, open or closed, last in and out), the members seen, and the messages in and out with full-text search.
- The inbox writes an incoming chat event that has a thread; `aimost post` and `--ask` write an outgoing post after it went out.
  A failed write to the database never costs a delivery or a post.
- A post into an open or private channel needs `--why "<reason>"` when it starts a thread or is the role's first post in that thread.
  Direct and group messages, edits, cancels, conclusions and status pins need no reason.
  Without the reason the command exits 2 and posts nothing; the reason is stored with the dialog and shown by `aimost dialog`.
- New command `aimost dialog`:
  - `ls`, `show`, `search` read the role's own dialogs, with `--json`;
  - `close` closes a dialog for the role, and a new incoming message opens it again;
  - `log --since-id N --json` gives the messages in id order for a loader;
  - `backfill` fills the database from the existing inbox files, idempotently.
- Another role's dialogs are read only with `--role <role>` or `--all-roles` in the *owner*'s own shell.

## Impact

- Affected specs: new `dialogs` (the database, the reason of a new thread, the command).
- Affected code: new `src/aimost/dialogs.py` and `src/aimost/cli_dialog.py`; `src/aimost/inbox.py` (write on append), `src/aimost/link.py`, `src/aimost/waiting.py`, `src/aimost/confirm.py` (the `src` mark); `src/aimost/post.py` and `src/aimost/cli_post.py` (`--why`, the refusal, write after a post); `src/aimost/cli.py` (the command).
- Affected tests: new `tests/test_dialogs.py`, `tests/test_cli_dialog.py`; `tests/test_post.py` (the reason refusal).
- Documents: new `docs/dialogs.md`, the glossary entry, a line in `README.md`, `--why` in the post help.
- Deployment: a new *bridge* release; no server change.
  The database is created empty on the first write; `aimost dialog backfill` fills the past once.

## Out of scope

- Mem0 and any memory layer: they read `aimost dialog log`, they are not part of the *bridge*.
- Reading Mattermost history the inbox never received: the database knows what passed through the *bridge*.
- *[Mirror cards](../../../docs/glossary.md#mirror-card)* of terminal questions and the *[edge](../../../docs/glossary.md#edge)*'s confirmation *[cards](../../../docs/glossary.md#card)* are not recorded as messages.
