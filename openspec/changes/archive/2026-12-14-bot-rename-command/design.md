# Design: `/bot rename` from the chat

## Decisions

### D1. The three forms of the command line, nothing else

`/bot rename --all <old prefix> <new prefix>` forms `bot-prefix-rename` with `{"owner": <caller>, "prefix", "new_prefix"}`; `/bot rename <old login> <new login>` forms `bot-rename` with `{"username", "new_username"}`; `/bot rename <login> --drop-prefix` forms `bot-rename` with `drop_prefix`.
The caller is the *[origin](../../../../docs/glossary.md#origin)* and the *[bot owner](../../../../docs/glossary.md#bot-owner)* of the batch, both from the server's callback; no argument names another person, so a person moves only their own *[bots](../../../../docs/glossary.md#bot)* — the batch is read from the server by the *[edge](../../../../docs/glossary.md#edge)*, never from the command.
Everything the `admin` spec checks in the dry run — the batch, the target logins — stays where it is; the handler only forms the request and answers.
A move to a prefix the caller has not claimed is recorded with the hint `/bot prefix <new>`: the *card* says it, and the *confirmer* decides (D4).

### D2. Who presses: a confirmer

Every other *[admin action](../../../../docs/glossary.md#admin-action)* is pressed by a *[confirmer](../../../../docs/glossary.md#confirmer)* on the *[request card](../../../../docs/glossary.md#request-card)* in the log channel; the rename alone was pressed by the *bot owner*, because the only asker was the *[owner](../../../../docs/glossary.md#owner)*'s own *bot*.
A person cannot see the log channel, and the maintainer settled it on 09.12: such actions are approved by admins, and the person's command is their consent.
A rename, a prefix rename, `bot-delete` and `bot-enable` are pressed by a *confirmer*, whatever way the request came.
One exception follows the rule of `user-invite`: a person named for such an action who asks for another person's *bot* (the *[edge owner](../../../../docs/glossary.md#edge-owner)*'s) does not press that *card* themselves, even when they are a *confirmer* — another *confirmer* does, so no one approves an action on someone else's *bot* alone.
The maintainer chose on 09.12 not to keep the old rule behind a setting: "don't complicate it — an admin confirms any such action".

### D3. Where the answers go

The recording, a refusal, `status` and the help are ephemeral answers to the command, as for `/bot prefix`.
The result — done, partial, declined, expired — is one post of the *edge* account in its direct message with the person, naming the pairs and, for a person who runs a *[bridge](../../../../docs/glossary.md#bridge)*, the local step.
For a prefix rename it is `aimost bot rename --all <old> <new> --local --apply`; for one *bot* that keeps the *bot owner*'s prefix `<p>`, the single form with roles, `aimost bot rename <old role> <new role> [--prefix <p>] --local --apply`.
A *bot* moved to any other name has no CLI form: the post says to change the role's token file and `BOT_SERVICE` by hand and restart the *bridge*.

### D4. Any free name; the card is the guard

The maintainer asked on 09.12 that one *bot* may take another name altogether, not only another tail under the same prefix.
He also chose the guard: "not code, but an explanation of the intent".
So the dry run refuses only what the server or ownership forbids — a taken name, a name outside the username rule, another person's *bot*.
Everything else is the *confirmer*'s call: the *card* says in words what the person wants and what a *confirmer* should know — a name under another person's prefix, a bare name, a prefix the person does not hold.

The command line's single form stays as the `status` spec has it: it renames a role, builds both logins by the rule of `aimost bot add`, and keeps the prefix; a free name is the chat form's, which works on logins.

### D5. No rollback for bot actions

A rename, a prefix rename, retiring and enabling each have a reverse action that does the same as a rollback, with the same checks and the same press.
The maintainer chose on 09.12 to drop their rollbacks: no 24 h window, no copy kept for them, one way to undo — the reverse request, which the result post names.
The rollbacks of posts, channels, categories and `bot-create` stay: those have no reverse action.

## Risks

- A *confirmer* now decides a person's rename; a *confirmer* who presses without reading can approve a name they would have refused — the *[card](../../../../docs/glossary.md#card)* says what the person wants and every note, and the reverse request moves the *bots* back.
- A *bot* under no prefix holds a bare name others may have wanted (`helper`); the *card* notes it, and the *confirmer* decides.
- Between a rename and its reverse, another person may take the old name; the reverse is then refused as a taken name, as any rename would be.
- A person whose machine runs a *bridge* must run the local command after the result, or the *bridge* keeps the old logins until then; the result post names it.

## Open questions for the maintainer

None.
