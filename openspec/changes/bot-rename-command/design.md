# Design: `/bot rename` from the chat

## Decisions

### D1. The three forms of the command line, nothing else

`/bot rename --all <old prefix> <new prefix>` forms `bot-prefix-rename` with `{"owner": <caller>, "prefix", "new_prefix"}`; `/bot rename <old login> <new login>` forms `bot-rename` with `{"username", "new_username"}`; `/bot rename <login> --drop-prefix` forms `bot-rename` with `drop_prefix`.
The caller is the *[origin](../../../docs/glossary.md#origin)* and the *[bot owner](../../../docs/glossary.md#bot-owner)* of the batch, both from the server's callback; no argument names another person, so a person moves only their own *[bots](../../../docs/glossary.md#bot)* — the batch is read from the server by the *[edge](../../../docs/glossary.md#edge)*, never from the command.
Everything the `admin` spec checks in the dry run — the batch, the target logins, the new prefix being the caller's login or a prefix they hold or their latest claim — stays where it is; the handler only forms the request and answers.
A move to a prefix the caller has not claimed is refused with the hint `/bot prefix <new>` first; the claim and the move stay two requests, as on the command line.

### D2. Who presses: a confirmer

Every other *[admin action](../../../docs/glossary.md#admin-action)* is pressed by a *[confirmer](../../../docs/glossary.md#confirmer)* on the *[request card](../../../docs/glossary.md#request-card)* in the log channel; the rename alone was pressed by the *bot owner*, because the only asker was the *[owner](../../../docs/glossary.md#owner)*'s own *bot*.
A person cannot see the log channel, and the maintainer settled it on 09.12: such actions are approved by admins, and the person's command is their consent.
`EDGE_ADMIN_BOT_PRESS=confirmer` (the default) makes a rename, a prefix rename, `bot-delete`, `bot-enable` and their rollbacks pressed by a *confirmer*, whatever way the request came; `owner` keeps the old rule (the maintainer extended it to retiring and enabling on 09.12).
A *bot owner* who is a *confirmer* presses once.

### D3. Where the answers go

The recording, a refusal, `status` and the help are ephemeral answers to the command, as for `/bot prefix`.
The result — done, partial, declined, expired — is one post of the *edge* account in its direct message with the person, naming the pairs and, for a person who runs a *[bridge](../../../docs/glossary.md#bridge)*, the one command that moves the local state (`aimost bot rename --all <old> <new> --local --apply`, or the single form).

### D4. One bot, any free name

The maintainer asked on 09.12 that one *bot* may take another name altogether, not only another tail under the same prefix.
`EDGE_ADMIN_RENAME_NAMES=any` (the default) lets `bot-rename` take any free name the server's rule allows — under the *bot owner*'s own prefix, under none, or under another prefix the *bot owner* holds — and refuses only a name under another person's login or held prefix, so no person's namespace is entered; `prefix` keeps the old rule.
The command line's single form stays as the `status` spec has it: it renames a role, builds both logins by the rule of `aimost bot add`, and keeps the prefix; a free name is the chat form's, which works on logins.

## Risks

- A *confirmer* now decides a person's rename; a *confirmer* who presses without reading can move a person's *bots* they did not mean to move — the *[card](../../../docs/glossary.md#card)* lists every pair, and a rollback within 24 h moves them back.
- A *bot* under no prefix holds a bare name others may have wanted (`helper`); the *card* shows it, and the *confirmer* decides.
- A person whose machine runs a *bridge* must run the local command after the result, or the *bridge* keeps the old logins until then; the result post names it.

## Open questions for the maintainer

None.
