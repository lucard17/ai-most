# Glossary — the domain words of this repo

Backticks in this repo mark things that exist in code (commands, CLI names, API fields, kind values). Domain words are
plain prose and are defined here once; each entry points to the one canon file that owns its definition. A document
links a term at its first occurrence and uses plain words after that.

### bot prefix
A short name token a person claims once, so the bots they order from then on are named `<prefix>-<role>` instead of
`<login>-<role>`; it is held while they own a live bot carrying it, and it never renames a live bot.
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### bridge
The owner's own process on the owner's machine; it talks to the chat server over outbound connections only, and it is
the only place the owner's secrets live.
Defined in: [`openspec/specs/delivery/spec.md`](../openspec/specs/delivery/spec.md).

### command kind
Where a registered command is allowed to run: `edge` (at the edge, next to the server), `bridge` (answered by the
owner's bridge over its connection) or `session` (answered by an agent session).
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### confirmer
The person whose button press executes an admin request inside the window; the set of confirmers is server-side
configuration, not a claim in the request.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### edge
The ai-most HTTP endpoint that runs next to the Mattermost server (a container in its compose); it is the only thing
the chat server can call — buttons, dialogs and slash commands arrive here, signed.
Defined in: [`openspec/specs/edge/spec.md`](../openspec/specs/edge/spec.md).

### fill
What a role inside a bot is: `/bot` is the Mattermost entity and its lifecycle, `/agent` is the fill — the role that
answers behind the entity.
Defined in: [`openspec/changes/bot-add-self-service/proposal.md`](../openspec/changes/bot-add-self-service/proposal.md).

### journal
The edge's own record of requests it formed and actions it executed; `/bot add status` and refusal auditing read it,
no session involved.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### origin
Whose request an admin action is, as the edge recorded it at formation — for command-formed requests it is the
server-verified callback user, never a client-sent field.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### owner
The human whose machine, bot and permissions a bridge serves; the only person whose words count as the owner's.
Defined in: [`openspec/specs/authority/spec.md`](../openspec/specs/authority/spec.md).

### person
A plain chat account — an addressee and a caller, with no machine of its own in the system.
Defined in: [`openspec/specs/commands/spec.md`](../openspec/specs/commands/spec.md).

### request card
The post the edge puts in the admin log describing one pending admin action; the buttons on it are what the confirmer
presses.
Defined in: [`openspec/specs/admin/spec.md`](../openspec/specs/admin/spec.md).

### trigger
The slash word registered in Mattermost (`bot`, `agent`, `health`); subcommands of one trigger share its registration.
Defined in: [`src/aimost/commands.py`](../src/aimost/commands.py) (the registry).
