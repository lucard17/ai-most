# What a role talked about, and why

The *[bridge](glossary.md#bridge)* keeps a *[dialog database](glossary.md#dialog-database)*: one record for every chat thread a role took part in, with the reason the role opened it, the people seen there, the messages in and out, and whether the role considers it open or closed.
`aimost dialog` reads it; a memory layer follows it with a cursor.
The database knows only what passed through the *bridge*: a thread the inbox never received is not in it.

## Where it lives

The file is `dialogs.sqlite` in the state directory (`~/.local/state/aimost/` by default, `AIMOST_STATE_DIR` elsewhere), mode 0600, next to the inbox files.
The roles of one state directory share it; a role in a container of its own has its own state directory and its own file.
It is created empty on the first write, and `AIMOST_DIALOGS=0` turns it off.

A write never costs a delivery or a post: it waits for the file at most 200 ms, and a failure is named once an hour on standard error (`aimost dialogs: dialog database not written …`) while the event or the post goes on.
Every stored text passes the same redaction as the *[decision log](glossary.md#decision-log)* and is cut to 4000 characters; the title of a dialog is the first line of its root post, at most 200 characters.

## What is recorded

**In.** A chat event the *bridge* itself put into the role's inbox and that carries a thread and a connection: a message, a question about a *[card](glossary.md#card)*, an answer, a reaction or a slash command.
The member is its sender.
A *[reminder](glossary.md#reminder)* and a peer's `aimost inbox put` are not chat and are not recorded.

**Out.** One message per `aimost post` or `aimost post --ask`: the id of its first post and the full text, also when it went out in several parts.
`--edit` updates the stored text of that post; `--conclude` records the outcome in the source thread; `--cancel` and status pins (`--pin`) are not recorded.
The *[mirror cards](glossary.md#mirror-card)* of terminal questions and the *[edge](glossary.md#edge)*'s confirmation *cards* are not recorded either.

A dialog opens for a role at its first message, in or out, and stays open until the role closes it.
How it began is kept as `opened_by`: `post` (the role opened it with a reason), `reply` (its own post without a reason, in a direct message, a group or the turn's thread), `event` (someone wrote to the role first) or `backfill` (filled from the past).

## The reason of a new thread

A post into an open or a private channel names why with `--why "<reason>"` when it starts a thread or goes into a thread the role has no dialog in:

```
aimost post --channel team --new-thread --why "the owner asked for the deploy window" "Deploy window: today 21:00"
aimost post --thread <root> --why "asked by the owner to check the failed deploy" "Looking at the logs now"
```

Without the reason the command exits 2, says which rule it hit, and posts nothing.
The reason is one line of at most 300 characters; it is kept with the dialog and is not added to the post, so people read the post as written.

No reason is needed:

- in a direct message or a group message, a new thread or not — the *[owner](glossary.md#owner)*'s direct message is the role's own place;
- in a thread the role already has a dialog in (someone wrote to it there, or it posted there before), found by the root's id or any recorded post id of that thread;
- in the running turn's thread, whatever the database holds;
- for `--edit`, `--cancel`, `--conclude` and `--pin`.

The rule is decided after the *bridge* resolved where the post goes, so a relay post is judged on the *owner*'s direct message it resolves to.
With the database off or unreadable only the structural part holds: a new thread in a channel needs the reason, a post into an existing thread passes.

## Reading it

```
aimost dialog ls [--state open|closed|all] [--since 7d] [--conn C] [--json]
aimost dialog show <thread> [--conn C] [--last N] [--json]
aimost dialog search <words> [--limit N] [--json]
aimost dialog close <thread> [--conn C] [--note "<text>"]
```

`ls` lists the role's dialogs, the latest activity first, open ones by default.
`show` prints one dialog with its reason, state, close note, members and messages, from the database only; the live thread is `aimost thread`.
`search` finds the messages of the role's own dialogs that hold every word, newest first.
Where the local SQLite has full-text search (FTS5) a word matches whole words only (`deploy` does not find `deployment`); elsewhere the fallback matches substrings (`deploy` finds `deployment`).
A thread is the root post's id or any recorded message's post id; an id two connections share needs `--conn`.

`close` closes the dialog for this role only and keeps the note.
A new incoming message opens it again and `show` still prints the note; the role's own post into a closed dialog keeps it closed.

Every command acts on the role of the session (`AIMOST_ROLE`, else the session's name).
`--role <role>` and `--all-roles` are for the *owner*'s plain shell: they are refused where a role resolves or in an agent harness session's shell, so a role reads only its own dialogs.

## The JSON and a loader's cursor

`--json` prints JSON lines, one object per dialog or message.
A dialog line has `"type": "dialog"`, `role`, `conn`, `thread`, `channel`, `channel_type`, `channel_name`, `title`, `why`, `opened_by`, `state`, `closed_at`, `note`, `members`, `messages` (the count), `created_at` and `last_at`.
A message line has `"type": "message"`, `id`, `role`, `conn`, `thread`, `dir` (`in` or `out`), `post`, `who`, `kind`, `at` and `text`.

```
aimost dialog log --since-id 0 --json      # everything, in id order
aimost dialog log --since-id 4211 --json   # only what came after message 4211
```

A loader keeps the last `id` it read and asks for what is above it next time; ids are never reused, so nothing is read twice or skipped.

## Filling the past

```
aimost dialog backfill
```

Walks the role's inbox file and writes its chat events with a thread and a connection as incoming messages, with `opened_by` `backfill` and no reason; from the *owner*'s shell `--all-roles` walks every role's file.
A peer's `aimost inbox put` is not chat and is skipped, also when it came before the *bridge* marked its events.
Running it again adds nothing; when a write fails, the command says so and exits non-zero.
Outgoing posts of the past are not in the inbox and are not backfilled.
