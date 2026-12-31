# Glossary — the domain words of this repo

Backticks in this repo mark things that exist in code (commands, CLI names, API fields, kind values).
Domain words are plain prose and are defined here once; each entry points to the one canon file that owns its definition.
A document links a term at its first occurrence and uses plain words after that.

### adapter
The bridge-side knowledge of one harness: how to launch a named session again and, when the harness can say it, whether that session is live; the bridge bundles adapters for the harnesses it ships support for, and anyone can add one without touching the bridge.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### admin action
One of the fixed list of changes to the chat that need admin rights — deleting posts, adding channel members, creating, enabling, retiring or renaming a bot and the like; only the edge executes it, with its own account, after a confirmer's press on its request card.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### bot
A chat account the server flags as a bot, or that a connection lists among its bots: a role's bot, the relay, a shared one; a bot never acts as the owner, and its posts, edits and files are never evidence of the owner's word.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### bot owner
The person the chat server records as a bot's owner (`owner_id`); for a role's bot it is usually the owner of the bridge that runs the role, for a bot ordered for someone else (`--owner`) it is that person; only a person can be a bot owner.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### bot prefix
A short name token a person claims once, so the bots they order from then on are named `<prefix>-<role>` instead of `<login>-<role>`; it is held while they own a live bot carrying it, and it never renames a live bot.
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### bridge
The owner's own process on the owner's machine; it talks to the chat server over outbound connections only, and the owner's secrets live in its configuration, which the owner's own sessions can read.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### card
A confirmation or a question with buttons, posted by the edge account at a role's bot's request and naming that bot as its requester; a press counts only on such a card, because no bot can draw or change its buttons; not the admin log's request card.
Defined in: [`openspec/specs/edge/spec.md`](../openspec/specs/edge/spec.md).

### co-owner
A person a connection names for one role (`CO_OWNERS=<role>:<login>`): within that role their words count as the owner's, outside it they are a colleague; a co-owner is not the owner.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### command kind
Where a registered command is allowed to run: `edge` (at the edge, next to the server), `bridge` (answered by the owner's bridge over its connection) or `session` (answered by an agent session).
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### confirmer
The person whose button press executes an admin request inside the window; the set of confirmers is server-side configuration, not a claim in the request.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### courier
The local stand-in for the model that wakes an idle session: a loopback server inside the dispatcher that answers one scripted turn of `claude -p`, so the harness itself sends the wake message and no provider is called.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### decision log
The bridge's own structured record of what it decided about each chat post — routed or not and why, the inbox event written, the wake sent or skipped and why, the read — one JSON line per decision, bounded in size, redacted, and read by `aimost trace` and `aimost web`.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### dialog database
The bridge's SQLite record of a role's chat threads: why the role opened each one, who took part, the messages in and out, open or closed, the last activity; `aimost dialog` reads it, and a role's post that starts a channel thread or is its first in one needs a reason.
Defined in: [`openspec/changes/dialog-db/specs/dialogs/spec.md`](../openspec/changes/dialog-db/specs/dialogs/spec.md).

### dispatcher pass
One round of the dispatcher over the roles that have unread events: it asks each role's adapter for the session's liveness once, then nudges, resumes or leaves the role alone; a failure of one role or one harness in a pass does not abort the rest.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### edge
The ai-most HTTP endpoint that runs next to the Mattermost server (a container in its compose); it is the only thing the chat server can call — buttons, dialogs and slash commands arrive here, signed.
Defined in: [`openspec/specs/edge/spec.md`](../openspec/specs/edge/spec.md).

### edge account
The one service account the edge acts through on the chat server, named in the connection by its login and identified by the id the connection remembers, a bot or a human account; it is not the owner and not a role's bot, its token lives on the chat host, and a post it authors is what the bridge accepts as a command or as a relayed button press.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### edge owner
The person who runs an edge for a chat server (`EDGE_OWNER`); by default the only one who may ask for admin actions and confirm them, and the one confirmer who may confirm their own request; on a shared server the edge owner is often not the owner of a given bridge.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### expiry pass
The edge's pass over the channels of bots owned by people that deletes a bot's post past its term or marked 🗑️ by someone who may, and keeps the ⏳ countdown of the days left on the rest; off until the edge's admin switches it on, and never taking a person's post.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### fill
What a role inside a bot is: `/bot` is the Mattermost entity and its lifecycle, `/agent` is the fill — the role that answers behind the entity.
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### harness daemon
A background service of a harness that starts and hosts that harness's sessions itself, such as the one `claude --bg` hands a session to: the session's environment and memory bound are the daemon's, not those of the command that asked for it.
Not the bridge's own services (`aimost link`, `aimost dispatch`), which run as the owner's units.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### inbox cursor
The position up to which a role's session has read its inbox; whether it moved is the one proof that a wake landed, whatever the adapter answered.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### journal
The edge's own record of requests it formed and actions it executed; `/bot add status` and refusal auditing read it, no session involved.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### liveness
What an adapter can say about a role's session: `none` (closed), `idle` (can be told to read its inbox now), `busy` or `waiting` (for a person); a harness that cannot say it is woken fire-and-forget.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### mirror card
The question card in chat that mirrors a question a session asks in the terminal dialog: the bridge's own hook posts it before the dialog opens, in the role's chat thread or the owner's direct message, by the role's bot or the relay; one answer — in the terminal, on the card, or in a local panel — closes the question everywhere, and the first recorded answer wins.
Defined in: [`openspec/specs/questions/spec.md`](../openspec/specs/questions/spec.md).

### nudge
Telling a live idle session to read its inbox, by a message the harness delivers; it is how a live session is woken, as opposed to resuming a closed one.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### one-time password
The generated password of an account the edge made for an invited person: it is shown once, in an answer only the confirmer who pressed sees, is in no post, journal line or log, and is replaced by a random one nobody knows when the person does not change it within the term.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### origin
Whose request an admin action is, as the edge takes it from the server and never from a client-sent field: for a request a role's bot sends through `/agent admin` it is the bot owner of the calling bot, for a command-formed request the callback user.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### owner
The human whose machine and bridge a connection serves (`OWNER`), identified by the chat account id the connection remembers; their words, and within a role those of its co-owners, are the only ones that count as the owner's, and only as the chat server attests them; not the bot owner and not the edge owner, though the same person may be all three.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### owner notice
A direct message the bridge sends the owner on its own about a standing condition — a session waiting for a person, nobody to wake a role, an unreadable wake registry or unknown fields in it, a streak of wake failures, two live sessions under one name, a role that could not start, an unread reminder; one notice is one post per cause, edited on a repeat, deleted when the cause passes or by its term `AIMOST_NOTICE_TTL_H` (24 hours by default).
Defined in: [`openspec/specs/status/spec.md`](../openspec/specs/status/spec.md).

### peer mark
The file that says a turn of a role was started by a peer — a colleague or another session — so the guards let through only reading and writes into the scratch directories until the owner's own words clear it.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### person
A plain chat account — an addressee and a caller, with no machine of its own in the system.
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### post kind
What a bot says its post is when it writes it — a status line, a merge request announcement, a report or a discussion (`status`, `mr`, `report`, `discussion`; none is a discussion); a channel's rule names how long its bots' posts of each kind live.
Defined in: [`openspec/specs/text/spec.md`](../openspec/specs/text/spec.md).

### quiet window
The time while a session compacts itself through the engine `aia`: a fresh marker of the role in the engine's state directory (`<aia state>/quiet/<session id>.json`, naming the session's title) keeps the bridge from handing the role messages — the inbox hook passes without acking and the dispatcher does not wake it — until the engine closes the marker or an hour passes.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### relaunch
The policy of one wake registry entry for a role whose session is closed: `on` resumes it, `off` leaves its events waiting in silence, `warn` (the default) launches nothing and tells the owner that nobody is awake.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### reminder
A time and a text for one role, kept by the bridge and set through `aimost remind` or `/agent remind`; when it is due the dispatcher puts it into the role's inbox and wakes the role, and it weighs what the word of whoever set it weighs.
Defined in: [`openspec/specs/reminders/spec.md`](../openspec/specs/reminders/spec.md).

### request card
The post the edge puts in the private admin log describing one pending admin action, as its own account next to the request it copied there; the buttons on it are what the confirmer presses, and its id is what the edge answers the asking bot and what a claim names.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### resume
Bringing back a closed session of a role as the same session, in its own directory, under its own name and with the owner's permissions, rather than starting a new one.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### scratch directory
A directory a peer's turn may still write into: `/tmp` and the ones the owner names; everything else is refused while the turn is a peer's.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### shim
A tiny shell script whose content never changes, called by a harness's hook commands so that the commands (and a harness's trust in them) stay the same when the bridge is updated; it only passes the call on to the current code.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### streak
Consecutive failures of one kind of wake for one role with no success between; when a streak reaches the threshold, the owner gets one alert, and a successful wake of that kind ends it.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### trigger
The slash word registered in Mattermost (`bot`, `agent`, `health`); subcommands of one trigger share its registration.
Defined in: [`src/aimost/commands.py`](../src/aimost/commands.py) (the registry).

### turn label
The file the bridge writes at the start of a turn of a harness that has no transcript the bridge can read: the turn's id and who started it — the owner, the owner's chat message, a peer or a wake; the events handed in the turn raise it from a wake toward a peer, and only the owner's own typed prompt makes the rest of the turn the owner's.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### wake
Getting a session to read its inbox when events wait: a live idle session is nudged, a closed one is resumed; whether a wake worked is judged by the inbox cursor, not by the exit code.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### wake registry
The bridge's own list of roles the dispatcher may wake, one entry per role with its adapter, model, arguments, own command and relaunch policy; it is written through the bridge's CLI, not by hand.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).
