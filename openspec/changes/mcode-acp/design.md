# Design: `mcode-acp`

## Decisions

### D1. A worker, not `mcode exec`

`mcode` has no permission flag on `acp`: the mode of an ACP process comes from the `permissionMode` of `~/.minimax/config.yaml` and changes for that process alone with `session/set_config_option`.
A terminal window of an `mcode` role runs on Full access (the *[owner](../../../docs/glossary.md#owner)*'s configuration), so the woken run sets its own `permissionMode` to `default` (Ask) on the ACP process, and the window stays untouched.
`AIMOST_MCODE_ACP_PERMISSION` names another value for the woken run; the entry's `--permission` is not passed to `mcode acp`.

The *[adapter](../../../docs/glossary.md#adapter)*'s `wake` now returns `[<python>, -m, aimost, mcode-acp, run, <role>, --unread, <n>]` in the role's directory (with `--model <m>` after the count when the entry has a model field).
The worker reads the entry's `args` itself through `mcode.registry_roles()`: `--cwd` is the directory of the `mcode acp` process, `--no-ptc`, `--append-system-prompt-file` and `--append-system-prompt` are passed to `mcode acp`; `--model` in `args` is the model unless the command line names one.

### D2. Detached launch and the lock

An ACP turn can run longer than the 60-second launch bound of a synchronous resume; the *adapter* declares `WAKE_DETACHED = True` and the dispatcher starts the launch detached.
`adapters.Plan` carries `detached`; in the detached branch the `.woke` mode is `resume` for an *adapter* with `live`, so the 15-minute retry floor (`AIMOST_RESUME_RETRY_S`) holds while the inbox stays unread.
`adapters.feed_streak` treats such an *adapter* as fire-and-forget: the cursor verdict feeds the *[streak](../../../docs/glossary.md#streak)*.
`live(name)` answers `busy` while the worker holds the lock `<state>/adapters/mcode-acp/<role>.lock` (a non-blocking `flock` probe); with the lock free it reads the tmux window as before.
A second worker for one role finds the lock taken and exits 0 without starting a harness; the marker `<state>/adapters/mcode-acp/<role>.json` (`{"pid", "at"}`) exists while the worker runs, and its log is `<state>/adapters/mcode-acp/<role>.log`.

### D3. The protocol of the worker

`initialize` (`protocolVersion` 1, no client capabilities), then `session/load` with `{sessionId, cwd, mcpServers: []}` — a new session is never created; an error ends the run.
Then `session/set_config_option` for `permissionMode` and, when named, `model`; either error ends the run before a prompt is sent — a failed mode change must not leave the run on Full access.
Then `session/prompt` with the wake text of `dispatch.wake_prompt(role, unread)`, whose prefix makes the turn a *[wake](../../../docs/glossary.md#wake)* for the hooks of the *[bridge](../../../docs/glossary.md#bridge)* (`Stop` records usage as in any session).
`session/update` notifications are ignored; the process is terminated after the prompt's result.
A reader thread fills a queue, so the main loop can wait for an *owner*'s press without the pipe stalling.

### D4. The permission card

`session/request_permission` carries `toolCall` (`title`, `name`, `kind`, `rawInput`) and `options` (`optionId`, `name`, `kind`).
The *[card](../../../docs/glossary.md#card)* is `post.Poster.ask` with one part: title `mcode (<role>) asks: <title> — <detail>` (the `command` or `path` of the raw input, one line up to 300 characters), text with the tool, the kind and the input clipped (a `content` to 600 characters), options as `{"label", "text"}` — the label is the option's `name` (duplicates and over-long names made unique and clipped to 40 characters), the meaning says what the kind does; the first `allow_once` option is `rec`.
The question of `mcode` (the second `request_permission` of a turn with `toolCall.kind == "other"`, option ids `questionnaire:…`) is asked as that question: the title is the question, its options the buttons, no `rec`; a free-text answer matches no option and is refused.
A request with fewer than two usable options, or with an empty `optionId`, cannot be a *card*: it is answered `cancelled` with one line in the worker's log.
Addressees are `connections.confirmers(poster.conn, role)` — the *[owner](../../../docs/glossary.md#owner)*, *[co-owners](../../../docs/glossary.md#co-owner)* and *[confirmers](../../../docs/glossary.md#confirmer)* of the role's connection — as `--to`; the place is the thread of the last unread chat event that carries a connection (else `inbox.owner_at`), else the *owner*'s direct message of the role's connection.
A peer's chat post writes no `owner_at` (the mark holds the *owner*'s words only), so a request of a turn a peer started lands in the *owner*'s direct message.
`ttl` of the *card* is the timeout in hours, so the *bridge* cancels an unanswered *card* at its deadline even if the worker is gone; the worker cancels it itself at the timeout through `Poster.cancel`.

### D5. Waiting for the answer

The worker polls `box.unread(ack=False)` every `AIMOST_MCODE_ACP_POLL_S` (1 s) up to `AIMOST_MCODE_ACP_PERM_TIMEOUT_S` (900 s).
An `answer` event of the question (`answer to <q> item 1 «<title>»: <label>`, or `question <q> «<title>» declined by @…` with `declined`) is matched by the ask id and the title the worker itself asked; an event with a free-text mark, an unknown label, a decline or the end of the timeout yields `{"outcome": {"outcome": "cancelled"}}`; a known label yields `{"outcome": {"outcome": "selected", "optionId": <id>}}`.
Before the response is sent the worker consumes the answer event with `Inbox.ack_one(line, reader="mcode-acp")`: the cursor moves only when that event is the single visible unread event of the inbox; beside any other unread event the answer stays for the session's own read and no other event is passed.
A *card* that cannot be posted (no *[bot](../../../docs/glossary.md#bot)*, the *[edge](../../../docs/glossary.md#edge)* down, a question the *edge* refuses) is answered `cancelled` with one log line; the turn goes on.
A free-text answer closes the *card* in the chat as answered with the *owner*'s text while `mcode` is told `cancelled` — the text does not reach `mcode`.
The `discuss in DM` press of the *[edge](../../../docs/glossary.md#edge)* writes a `question` event into the role's inbox, which the worker does not read as an answer: the *card* keeps waiting for its timeout and the event stays for the session's own read.

### D6. What does not change

- A live `mcode` window is still told by a nudge typed into the pane; the ACP worker runs only for a closed role (no window, lock free).
- `aimost setup --mcode` keeps its hooks and skills; `mcode exec` is no longer used by the *bridge*.
- No new glossary term.
