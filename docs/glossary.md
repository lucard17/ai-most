# Glossary — the domain words of this repo

Backticks in this repo mark things that exist in code (commands, CLI names, API fields, kind values).
Domain words are plain prose and are defined here once; each entry points to the one canon file that owns its definition.
A document links a term at its first occurrence and uses plain words after that.

### adapter
The bridge-side knowledge of one harness: how to launch a named session again and, when the harness can say it, whether that session is live; the bridge bundles adapters for the harnesses it ships support for, and anyone can add one without touching the bridge.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### bot
A chat account the server flags as a bot, or that a connection lists among its bots: a role's bot, the relay, a shared one; a bot never acts as the owner, and its posts, edits and files are never evidence of the owner's word.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### bot prefix
A short name token a person claims once, so the bots they order from then on are named `<prefix>-<role>` instead of `<login>-<role>`; it is held while they own a live bot carrying it, and it never renames a live bot.
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### bridge
The owner's own process on the owner's machine; it talks to the chat server over outbound connections only, and the owner's secrets live in its configuration, which the owner's own sessions can read.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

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

### edge
The ai-most HTTP endpoint that runs next to the Mattermost server (a container in its compose); it is the only thing the chat server can call — buttons, dialogs and slash commands arrive here, signed.
Defined in: [`openspec/specs/edge/spec.md`](../openspec/specs/edge/spec.md).

### edge account
The one service account the edge acts through on the chat server, named in the connection; it is not the owner and not a role's bot, its token lives on the chat host, and a post it authors is what the bridge accepts as a command or as a relayed button press.
Defined in: [`openspec/specs/edge/spec.md`](../openspec/specs/edge/spec.md).

### fill
What a role inside a bot is: `/bot` is the Mattermost entity and its lifecycle, `/agent` is the fill — the role that answers behind the entity.
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### journal
The edge's own record of requests it formed and actions it executed; `/bot add status` and refusal auditing read it, no session involved.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### one-time password
The generated password of an account the edge made for an invited person: it is shown once, in an answer only the confirmer who pressed sees, is in no post, journal line or log, and is replaced by a random one nobody knows when the person does not change it within the term.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### origin
Whose request an admin action is, as the edge recorded it at formation — for command-formed requests it is the server-verified callback user, never a client-sent field.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### owner
The human whose machine, bot and permissions a bridge serves, identified by the chat account id the connection remembers; the only account whose words count as the owner's, and only as the chat server attests them.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### person
A plain chat account — an addressee and a caller, with no machine of its own in the system.
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### request card
The post the edge puts in the admin log describing one pending admin action; the buttons on it are what the confirmer presses.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### trigger
The slash word registered in Mattermost (`bot`, `agent`, `health`); subcommands of one trigger share its registration.
Defined in: [`src/aimost/commands.py`](../src/aimost/commands.py) (the registry).
