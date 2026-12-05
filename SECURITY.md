# Security policy

## Supported version

The latest release is supported; fixes land in the next one.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting for the repository.
Please do not open a public issue for something that lets one party act with another's authority.

## Threat model in short

The owner's word is accepted only when the chat server attests who gave it: a post by the owner's human account, a reaction by the owner's account, or a post by the edge account relaying a button press.
A bot's post, edit or file is never evidence of the owner; post properties, signatures made with secrets the session can read, and state files are not proof.

A role session is trusted but steerable: the hooks, the confirmations and the sender weights guard against its mistakes and against text it was fed, not against a session that sets out to defeat its own machine.
It runs as the same operating-system user as the bridge, so it can read the bridge's configuration, skip a hook by changing its own settings and write its own inbox.
An owner who needs more runs the bridge and its state as a separate operating-system user; the project does not provide that today.

The full statement is in [`openspec/specs/authority/spec.md`](openspec/specs/authority/spec.md); the direction for isolation is in [`docs/backlog.md`](docs/backlog.md).
