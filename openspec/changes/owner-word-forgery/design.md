# Design: server-attested identity only

## Decisions

### D1. What is attested and what is writable

Attested by the chat server, because the writer's credential is not on this machine or the field is set by the server:
- the `user_id` of a post's author, and the `user_id` of a reaction;
- a post authored by the edge account, whose token lives on the chat host (the edge sees the pressing user's id from the server's callback, not from a client field).

Writable by a bot, or by a session through the files it shares with the bridge:
- the properties of a post a bot authored (`aimost_confirm`, `aimost_answers`), because a bot may patch its own posts and the server does not say who patched;
- signatures made with a key readable by the session (`EDGE_SECRET` in the connection's environment);
- files under the state directory (`marks/`, the inbox).

The bridge accepts the owner's word only from the first list.

### D2. Three ways the owner's word arrives

1. A post authored by the owner's human account: the author id is compared with the owner id the connection remembered, never with a login string.
2. A reaction by the owner's account: `on_reactions` already compares the reaction's `user_id` with the owner id; this stays.
3. A press: the edge, on a button press, posts a record in the post's thread as the edge account, carrying the pressed post, the answer, the pressing user's id and the time; the bridge counts the press only from that record and re-reads it from the server.
   The edge keeps writing the properties of the bot's post so the post still shows the choice; they are display and a pointer, no longer proof.

A bot cannot become any of the three: it holds no token of the owner's account or the edge account.

### D3. Who reads presses today

The readers of the press properties are `confirm.request` (`aimost_confirm`), `waiting.on_answers` (`aimost_answers`), `link.py` (the owner's answered posts), `prefixsuggest`, `looparb` and the command-answer path.
They move behind one helper that returns the attested presses of a post (the edge-authored records in its thread) and nothing else, so no reader keeps its own reading of the properties.

### D4. Command posts

`on_command` accepts a post only if its author is the edge account.
A refused post is marked done and leaves a `not-routed` record `command-not-from-edge`; no reply goes into the thread, so a steerable session gets no free probe.
The signature stays as a second check, not as the first.

### D5. Marks and `spend`

`confirm.request` saves the mark with the id of the attested record that granted it.
`spend` reads that record from the server and requires the edge account (or the owner's account) as its author, the pressing user among the allowed ones, the confirmation id and the 15 minutes; a mark without a record, or whose record does not check, is refused.
A server that cannot be reached refuses the spend: a confirmation is for dangerous actions, and "I could not check" is a refusal.

### D6. What stays open, plainly

The session shares the bridge's operating-system user.
It can still skip a hook that would call `spend` for an action outside the bridge, change its own settings, read the configuration, and write its own inbox.
The rule does not defend against a session that sets out to defeat its own machine; it makes forging the owner's word through the chat impossible without the owner's account or the edge's token.
Real isolation — the bridge and its state under another operating-system user — is a backlog direction.

## Questions

### Q1. How does the bridge learn the edge account's id?
Default taken 05.12, awaiting the owner: a connection setting naming the edge account, resolved to an id once by the setup command and remembered next to the owner id; a session cannot change it without the connection file (a same-user risk under D6).
"Trust the first verified post" is rejected as a default: a bot could be first.
Not verified in code: no such setting exists today (the edge has `EDGE_BOT_TOKEN`, `EDGE_OWNER`, `EDGE_ADMIN_CMD_TOKEN`; the bridge knows none of the edge's identity).

### Q2. Is the edge account a human account or a bot?
Default taken 05.12, awaiting the owner: the rule needs only "the id named in Q1", whichever kind it is, and refuses every other bot.
Not verified: the commands spec says "the edge's bot", `docs/admin-relay.md` demands a human account for the admin path, and the edge reads its token from `EDGE_BOT_TOKEN`; which one a command post is authored by on a live installation must be read from a live post (task 1).

### Q3. Can the edge post a record into any thread it must?
Default taken 05.12, awaiting the owner: yes, as a reply to the pressed post.
Not verified: a confirmation lives in the owner's direct message with the role's bot, and the edge account is not a member of that channel; whether it may post there (a system administrator may; a plain account may not) is read from the chat server, not from this repository.

### Q4. Do reactions expose the user in the API the bridge uses?
Default taken 05.12: yes.
Verified in code: `on_reactions` reads `metadata.reactions[].user_id` of a post and compares it with the owner's id.
Not verified: whether the same metadata arrives for a post read through the websocket or only through the list fetch in every path of `link.py`.

### Q5. Does a press by a co-owner or a confirmer count the same way?
Default taken 05.12, awaiting the owner: yes; the edge's record carries the pressing user's id, and the bridge applies the existing allowed set (owner, co-owners, confirmers) to it.

### Q6. What does `spend` do while the server is unreachable?
Default taken 05.12, awaiting the owner: refuses (D5), and says so in the hook's hint.
Not verified: whether the hooks have a token and a network path at the moment they call `spend`; they run in the session's environment.

### Q7. What happens to confirmations and questions already open at the upgrade?
Default taken 05.12, awaiting the owner: they expire as unanswered; the 15-minute window makes this short, and the version note says so.

### Q8. Does a plugin sink's own mark (the `done` field of an answer) stay as it is?
Default taken 05.12, awaiting the owner: no; it is a bot-writable property too, so a sink's mark counts only when it points at an attested record like any other answer.
Not verified: which bundled plugin writes that mark and through which account.
