# A person renames their bots from the chat: `/bot rename`

## In plain words

Today a person who wants their *[bots](../../../docs/glossary.md#bot)* under another prefix — @ivan-review to @ep-review — needs a machine with a *[bridge](../../../docs/glossary.md#bridge)* and `aimost bot rename --all`, or asks the *[edge owner](../../../docs/glossary.md#edge-owner)* to run it for them.
`/bot prefix` only names their future *bots*.
After this change the person types `/bot rename --all ivan ep` in any channel; the *[edge](../../../docs/glossary.md#edge)* forms the request itself, as it does for `/bot prefix`, and a *[confirmer](../../../docs/glossary.md#confirmer)*'s ✅ on the *[request card](../../../docs/glossary.md#request-card)* renames the *bots*.
Example: Ivan, who claimed `ep`, types `/bot rename --all ivan ep` → "recorded — request <id>, @ivan-review → @ep-review, @ivan-deploy → @ep-deploy" → an admin presses ✅ → both *bots* answer their new logins with their old ids, tokens and posts.

## Why

A person's *bots* carry the person's login until they move them, and the move is an *admin action* the *edge* already performs with a dry run, a fingerprint, a journal line and a rollback; only the way in from the chat is missing.
An *admin action* is approved by an admin: today the rename alone is pressed by the *[bot owner](../../../docs/glossary.md#bot-owner)*, so the person would have to see a *[card](../../../docs/glossary.md#card)* in the admin log channel, which they cannot.

## What changes

- A new `edge` *[command kind](../../../docs/glossary.md#command-kind)* `/bot rename` (*[trigger](../../../docs/glossary.md#trigger)* `bot`), open to `owner` and `person`, in the three forms of the command line: `--all <old prefix> <new prefix>`, `<old login> <new login>`, and `<login> --drop-prefix`; its handler forms a `bot-prefix-rename` or `bot-rename` *[admin action](../../../docs/glossary.md#admin-action)* request with the *[origin](../../../docs/glossary.md#origin)* the server's callback carried, and `/bot rename status` lists the caller's rename requests.
- The press of every action on a person's *bot* — a rename, a prefix rename, retiring and enabling, and their rollbacks — counts by a *confirmer*, as for every other action: the person's request is their consent.
  The setting `EDGE_ADMIN_BOT_PRESS` keeps the old rule within reach: `confirmer` (the default) or `owner`.
- One *bot* may take any free name — @ivan-review to @code-helper, or to @ep-review under a prefix the person holds — never a name under another person's prefix; `EDGE_ADMIN_RENAME_NAMES=any` (the default) or `prefix`, the old rule that keeps the prefix.
- The result reaches the person in their direct message with the *edge* account, with the one command that moves the local state on a machine that runs a *bridge*.

## Impact

- Affected specs: `commands` (a new requirement; "A claimed *[bot prefix](../../../docs/glossary.md#bot-prefix)* replaces the login in future *bot* names" modified: one *bot* may move), `admin` ("Renaming a *bot* keeps its account" modified: who presses and which names; "A prefix rename moves all of an *[owner](../../../docs/glossary.md#owner)*'s *bots* by one press" modified: who presses; "Retiring a *bot* revokes its tokens first" modified: who presses, for `bot-delete` and `bot-enable`).
- Affected code: `src/aimost/edgecmds.py` (the handler, its help and status), `src/aimost/commands.py` (the registry entry), `src/aimost_admin/executor.py` (the press rule and its setting, the result to the asker), `tests/test_commands.py`, `tests/test_admin.py`, `tests/test_admin_it.py`.
- Affected docs: `docs/admin-relay.md` (the ways to ask, the setting), `README.md` (the command list).
- Deployment: the *edge* of a server is updated; who may ask is the `bot-rename` and `bot-prefix-rename` entries of `EDGE_ADMIN_ORIGINS`, by default the *edge owner* only — a server that wants every person to move their own *bots* sets `*` for both.
