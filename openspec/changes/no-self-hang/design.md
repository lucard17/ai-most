# Design: no-self-hang, the bridge's part

## Decisions

### D1. One answer to "the owner sits"

`inbox.ask_place` already decides where a session in `auto` asks: the terminal when the *[owner](../../../docs/glossary.md#owner)* typed into the current turn, or into an earlier one less than `AIMOST_ASK_TERMINAL_S` ago, after their latest chat word.
"Sits" becomes the typing half alone, and only its time: less than the window since the last typing.
The exception for the current turn goes: a turn can run for hours after the *owner* left, and a reader outside the session cannot tell a running turn from a crashed one.
The price is accepted: in a turn the *owner* started 12 minutes ago and still watches, the question goes to chat.
The chat word only matters for a session in `auto`.
The default window becomes 600 s by the *owner*'s decision of 26.12 23:40, which replaces the 30 minutes of 28.11. A companion project reads it through `aimost ask place` and treats a missing command or a non-zero exit as "does not sit", so a second copy of the rule is never written.

### D2. Typing that is not the owner's

The transcript marks typed input as human whoever typed it.
Lifecycle commands printed by tools are already excluded (`LIFECYCLE`, `<config>/lifecycle`, `AIMOST_LIFECYCLE`); a tool's own slash commands go into `<config>/lifecycle`.
Free text a tool types into a pane is excluded by a marks file the typing tool writes at typing time:

```
<state>/marks/typed-auto.jsonl
{"session": "<session id>", "at": <unix seconds>, "sha16": "<first 16 hex of sha256 of the typed text>"}
```

- The typed text is hashed as UTF-8 with trailing whitespace stripped (the Enter that sends it is not part of it).
- On the transcript side the text is the user record's `message.content` when it is a string, else its text parts joined with a newline, with trailing whitespace stripped; for input typed while a turn runs it is `attachment.prompt` of the `queued_command` record, whose time is the moment of typing, not of leaving the queue.
- An input record of that session whose text hash matches a line within 30 s of its `at` is not the *owner*'s typing.
- The *[bridge](../../../docs/glossary.md#bridge)* only reads the file; the writer appends one line per typing and drops lines older than a day itself, by writing a new file and renaming it over the old one.
- An unreadable file or line is ignored: the input counts as typed.

The same list keeps the peer guard: a listed text does not clear the *[peer mark](../../../docs/glossary.md#peer-mark)*, else a tool that types "go on" would lift the read-only limit of a peer's turn.
Lifecycle commands keep their present effect there, because a session that compacts itself in the middle of a turn goes on after `/wake-up`.

The format is agreed with the companion project that types into panes.

### D3. A role without a bot

A role has a *[bot](../../../docs/glossary.md#bot)* when a connection that admits it gives it one (`connections.admitted` and `connections.bot` together; `asking_name` checks neither); `ask_guard`, `card_guard` and `mirror.poster_of` use this one lookup.
Such a role keeps the rules of a session with a *bot*, and its hints name that connection with `--via`.
Today `ask_guard` passes the dialog of a role without a *bot* (after its *[mirror card](../../../docs/glossary.md#mirror-card)*).
Now "sits" alone decides for such a role: while the *owner* sits, today's pass and mirror stay; else the dialog is refused.
A later chat word does not matter: the relay's answers are chat words too, and would close the terminal to an *owner* who sits there.

The refusal names one way to ask in chat, with the question text filled in, in this order:
1. the relay of `ASK_MIRROR_VIA`, when it can post for the role (`connections.relay` gives a token for the role on that connection): `aimost post --via <connection> --to <owner> --ask "<question>" …`.
   The relay signs the post with the role's name (`from session <role> · via relay <bot>`), so the *owner* sees who asks; the press reaches the role's inbox with the *owner*'s weight.
2. else `ASK_RELAY_ROLE_<role>=<mediator>` (a key of the role's own connection, else of the default connection): `aimost inbox put <mediator> --from <role> "<question>"`.
   The refusal itself says that a mediator's answer arrives as a peer's message: information, not a permission for a merge, a deploy or production.
3. neither: the refusal says the role has no way to ask in chat and names both settings.

The refusal of a role without a *bot* does not offer `/session-config mode cli` as a way out.

### D4. The label `cli` where nobody sits

The label says "I work with this session in its terminal"; it says nothing for the hours the *owner* is away.
So `cli` is the terminal while the *owner* sits, and chat otherwise (the *owner*'s decision of 26.12 23:45).
`card_guard` mirrors it: today it refuses every *card* to the *owner* in `cli`, which together with a refused dialog would leave no way to ask.

A `cli` session is cut off from its inbox, so the *owner*'s press on that *card* would lie unread and the role would hang as before, only silently.
The dispatcher therefore treats an unread `answer` as it treats a local peer's message: it wakes a live idle session and leaves a closed one alone.
This also serves a role without a *bot* and outside the *[wake registry](../../../docs/glossary.md#wake-registry)*, whose `auto` derives to `cli`.
An answer the dialog already told the session is dropped before the count (`box._visible()`), so a *mirror card* wakes nobody.

A person often answers with words instead of a button, so the *owner*'s `message` or `question` in the thread of a question the role has open wakes the session as well; the question registry on this machine names the thread, so the pass needs no network.
Any other chat event stays asleep, else `cli` would mean nothing.

Two limits stay:
- `/inbox` hands out the whole inbox, so a colleague's unread post beside the answer makes the turn read-only, as today in `chat`; the role then acts on the answer in its next own turn or asks for a confirmation;
- `/inbox` typed by the *owner* looks in the transcript like a wake-up and does not count as typing: a question right after it goes to chat unless something else was typed.

### D5. `aimost ask place`

```
aimost ask place <role> [--transcript <path>] [--json]
{"role": "...", "sits": true, "place": "terminal", "typed_at": 1766790000, "chat_at": 1766789000, "via": "", "thread": "", "window_s": 600}
```

- Without `--transcript` the transcript is the Claude Code session of the role's name: the claude *[adapter](../../../docs/glossary.md#adapter)*'s `find(<role>)` gives the session, `claude_store.transcript_of` its file; no such file, `sits` is false.
  *[Liveness](../../../docs/glossary.md#liveness)* is not asked (it would run `claude agents`): only the time since the last typing counts, so a closed or crashed session stops "sitting" when the window ends.
- A Codex session is not read: `sits` is false for it (the question dialog is a Claude Code tool).
- Without `--json` it prints one line: `sits` or `does not sit`, with the times.
- Exit 0 with the answer; exit 2 when the role name is not valid.
- It only reads files; it is allowed in a role session's shell; it makes no network call.

### D6. Order with `ask-mirror`

`ask-mirror` is implemented and released but not archived; its deltas modify the `authority` requirement on question *[cards](../../../docs/glossary.md#card)* where the terminal is the place to ask and the `extensions` command-line contract, and add "A question asked in the terminal gets a *mirror card*" and "The `aimost ask` command" to `questions`.
This change modifies the same four on top of `ask-mirror`'s text, so `ask-mirror` is archived first.
