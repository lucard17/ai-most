# Security policy

## Supported version

The latest release is supported; fixes land in the next one.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting for the repository.
Please do not open a public issue for something that lets one party act with another's authority.

## Threat model in short

Releases before the one that carries the change `owner-word-forgery` trusted the properties of a post that a bot can write, so a session holding its bot's token could pass for the owner in the chat (edit its own confirmation or question post, write a command post signed with a key it could read, write a confirmation record by hand).
Since that change the owner's word is accepted only when the chat server attests who gave it — a post by the owner's human account, a reaction by the owner's account, or a post by the edge account (`EDGE_ACCOUNT` in the connection, identified by id) relaying a button press — and a bot's post, edit or file is never evidence of the owner.

The rule targets an installation where the chat server is a separate host that the session's operating-system user cannot reach into; there it closes forging of the owner's "yes".
An installation where the chat server or the edge runs on the same machine under reach of the session's user (for instance the user is in the `docker` group and can read the edge container's environment) is a consciously accepted risk: the rule there protects only against injected text.
Run agents in a sandbox or inside a container; `aimost setup --check` warns when the edge container is reachable by the session's user.

Since the change `edge-cards` the cards — a confirmation or a question with buttons — are posts of the edge account too: a role's bot posts a short request and calls `/agent card`, the edge draws the card with buttons it wrote, and a press counts only on such a card, so a session cannot give a button the context of another (a "Cancel" that answers "yes") or swap the number of an option.
That rests on the server's default permissions, under which a bot cannot edit or delete another account's post; `aimost setup --check` fails when a role's bot holds `edit_others_posts` or `delete_others_posts` anywhere.
The bridge and the edge must be updated together: a new bridge with an old edge gets no card, and an old bridge with a new edge gets no press counted.
The edge must also be unreachable from the machines that run agents: it trusts a press by the callback's user id, and `aimost setup --check` warns when it answers from the machine.

Since the change `ask-mirror` two words given outside chat weigh as the owner's, as the owner typing into the session's terminal already does: the answer given in the terminal question dialog, recorded only by the bridge's hook after that dialog, and an answer given with `aimost ask answer --where panel` to any question.
For a question with a card such an answer closes the card as answered in the panel (the `answered` close of change `mirror-answered-card`): its buttons are removed, a later press is refused, and a press the edge recorded first still wins as chat's answer.
In a role session's shell `aimost ask new` and `aimost ask answer` are refused, a subagent's too, so that a session steered by injected text cannot ask and answer its own question; the command also refuses them where an agent harness marks its shell.
This is a guard against steered text, not a boundary against a process of the same operating-system user ([`docs/asks.md`](docs/asks.md)).
The existing `aimost inbox put <role> --role owner` is of the same class: a session that runs it on purpose can put an event with the owner's weight into an inbox.

The rule does not stop a command the guard's patterns do not recognise (for instance a direct call of the code host's merge API with `curl`), nor an edit of the owner's files the session can write (`peer-tools`, `peer-readonly`, `peer-state`, `confirm-patterns`, `confirm-deny`, the marks `.chat` and `.peer`).
These are not protected while the session and the bridge share an operating-system user; the remedy is OS-level isolation.

A role session is trusted but steerable: the hooks, the confirmations and the sender weights guard against its mistakes and against text it was fed, not against a session that sets out to defeat its own machine.
It runs as the same operating-system user as the bridge, so it can read the bridge's configuration, skip a hook by changing its own settings and write its own inbox.
An owner who needs more runs the bridge and its state as a separate operating-system user; the project does not provide that today.

The full statement is the "threat model" requirement of the [authority spec](openspec/specs/authority/spec.md) and [section 7 of `docs/authority.md`](docs/authority.md); the direction for isolation is in [`docs/backlog.md`](docs/backlog.md).
