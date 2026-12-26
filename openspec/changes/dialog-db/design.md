# Design: the dialog database

## Decisions

### D1. One SQLite file per state directory, written only by the bridge's own code

`<state>/dialogs.sqlite` sits next to the inbox files; Python's `sqlite3` is in the standard library, so the package stays without dependencies.
On one machine the roles share the state directory and so the file; a role in a container of its own has its own state directory and its own file, and a loader reads each place.
The schema version is `PRAGMA user_version`; a newer version than the code knows is read-only for that code.
The writers are the inbox (on append) and the poster (after a post); WAL mode lets separate processes write without a lock of ours; the inbox writes after its own lock is released, with a busy timeout of 200 ms per write.

A write to the database never costs a delivery and waits at most that timeout: like the *[decision log](../../../docs/glossary.md#decision-log)*, a failure is swallowed, named on stderr once an hour, and the event or the post goes on, and a dropped incoming event can be written later by `backfill`.
`AIMOST_DIALOGS=0` turns the database off; then `--why` is still checked by its structural part (D4).

### D2. Tables

```sql
dialogs(id INTEGER PRIMARY KEY AUTOINCREMENT, conn TEXT NOT NULL, thread TEXT NOT NULL, channel TEXT,
        channel_type TEXT, channel_name TEXT, title TEXT, created_at TEXT NOT NULL, last_at TEXT NOT NULL,
        UNIQUE(conn, thread))
role_dialogs(dialog_id INTEGER NOT NULL, role TEXT NOT NULL, why TEXT, opened_by TEXT NOT NULL,
             state TEXT NOT NULL, closed_at TEXT, close_note TEXT, last_in_at TEXT, last_out_at TEXT,
             PRIMARY KEY(dialog_id, role))
members(dialog_id INTEGER NOT NULL, who TEXT NOT NULL, kind TEXT NOT NULL, role TEXT,
        first_at TEXT, last_at TEXT, PRIMARY KEY(dialog_id, who))
messages(id INTEGER PRIMARY KEY AUTOINCREMENT, dialog_id INTEGER NOT NULL, role TEXT NOT NULL, dir TEXT NOT NULL,
         key TEXT NOT NULL, post TEXT, who TEXT, kind TEXT, at TEXT NOT NULL, text TEXT, UNIQUE(role, dir, key))
messages_fts USING fts5(text, content='messages', content_rowid='id')
```

- `opened_by`: how the role's part began:
  - `post`: the role opened it with a reason;
  - `reply`: the role's first message there was its own post without a reason (a DM, a group, the turn's thread);
  - `event`: someone wrote to the role first;
  - `backfill`: filled from the past.
- `state`: `open` or `closed`, per role: one role closing a thread does not close it for another.
- `key` of an incoming message is a digest of the event's kind, post id, sender and text, and of its time only when it has no post id (the time is when the inbox wrote it, so a post delivered again would get a new one); of an outgoing one, the id of its first post.
  The post id alone is not enough: an answer carries the *[card](../../../docs/glossary.md#card)*'s id and a reaction the id of the post reacted to, so two answers to one *card* would collide.
  A second backfill or a repeated write adds nothing.
- `AUTOINCREMENT` keeps message ids from being reused, which a loader's cursor relies on.
- Text passes `trace.redact` and is cut to 4000 characters; `title` is the first line of the root post, at most 200.
- Where FTS5 is missing in the local SQLite, `search` falls back to `LIKE`.

### D3. What is recorded

**In.** The chat events of the inbox that carry a thread and a connection (`via`): `message`, `question`, `answer`, `reaction`, `command`.
The *bridge*'s own chat paths (the link, the waiting and the confirmation answers) mark the events they put with `"src": "chat"`; only marked events are recorded.
An event from before the mark has no `src`; backfill takes it when it has a thread and `via`, so an old peer put with `--via` may land in the database once.
A *[reminder](../../../docs/glossary.md#reminder)* and a peer's `aimost inbox put` are not chat and are not recorded.
The member is the event's sender.


**Out.** One message per `aimost post` or `--ask` command: the id of its first post and the full text, also when the text went out in several parts or with image copies of diagrams.
- `--edit` updates the stored text of that post when the database has it;
- `--conclude` records its post in the source thread;
- `--cancel` and status pins (`--pin`) are not recorded.

The member of an outgoing message is the role; when the relay posted, the relay's *[bot](../../../docs/glossary.md#bot)* is not added.
*[Mirror cards](../../../docs/glossary.md#mirror-card)* that the *[bridge](../../../docs/glossary.md#bridge)*'s hook posts for terminal questions, and the *[edge](../../../docs/glossary.md#edge)*'s confirmation *cards*, are not recorded.

### D4. Open and closed

A dialog opens for a role at its first message, in or out.
`aimost dialog close` closes it for that role only and keeps a note; a new incoming message for the role opens it again, and `show` still prints the last note.
An outgoing post in a closed dialog keeps it closed: the role closed it, the role decides.

### D5. The reason of a new dialog

The rule is decided after the poster resolved where the post goes (`Poster.resolve`), before anything is posted.
Resolving may read the chat server; the refusal happens before any `POST`.

A post needs `--why "<reason>"` when it goes into an open or a private channel (type `O` or `P`) and either:
- it starts a thread: no `--thread`, and the resolved target has no thread;
- or it goes into a thread the role has no dialog in.

The channel type comes from `GET /channels/{id}` of the resolved channel; this read is part of the rule, not an extra.
The target thread is looked up in the database by any recorded post id, so `--thread` with a reply's id finds the dialog of its root.
The thread of the running turn (`turn.root` on the same connection) never needs a reason, whatever the database holds: a failed write of the turn's event must not cost the reply.

A direct message or a group message (type `D` or `G`) never needs a reason, new thread or not: the *owner*'s direct message is the role's own place (the *owner*'s decision of 26.12).
A relay post is decided the same way, on the target the relay resolved.
No reason is needed for `--edit`, `--cancel`, `--conclude` and `--pin`.

The reason is one line of at most 300 characters; a reason with a line break or longer is refused with exit 2.
A reason on a post that does not need one is stored only when the dialog has no reason yet.
Without a needed reason `aimost post` and `--ask` exit 2, name the rule and post nothing.
When the database is off or cannot be read, only the first case holds: a new thread in an open or private channel needs the reason, a post into an existing thread passes.

The reason is stored in `role_dialogs.why`; it is not added to the post's text, so people see the post as written.

### D6. Reading

The own role is `AIMOST_ROLE`, else the session's name, the same as `aimost post`.
`aimost dialog ls|show|search|log|close|backfill` act on the own role by default; with no own role and no `--role`/`--all-roles` they exit 2.
`--role <role>` and `--all-roles` are for the *[owner](../../../docs/glossary.md#owner)*: they are refused (exit 2) whenever an own role resolves (`AIMOST_ROLE` or a session name) or the process runs in an agent harness session's shell (`cli_ask.in_session`).
The *owner* runs them from a plain shell with no role.

`show` and `close` take a thread id: the root post's or any message's post id the database knows; `--conn C` chooses when two connections have the same thread, and an ambiguous id without it exits 2.
`show` reads the database only, with no Mattermost call; for the live thread there is `aimost thread`.

Every `--json` output is JSON lines, one object per dialog or message.
`log --since-id N --json` prints the messages with `id > N` in id order, with the dialog's connection, thread and role; the reader keeps N.

### D7. Backfill

`aimost dialog backfill` walks the own role's inbox file, or every role's with `--all-roles` from the *owner*'s shell, and writes the recorded event kinds (D3) as `in` messages with `opened_by` `backfill` and no reason.
Running it twice adds nothing (D2 `key`).
Outgoing posts of the past are not in the inbox and are not backfilled.
