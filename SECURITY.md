# Security policy

## Supported version

The latest release is supported; fixes land in the next one.

## Reporting a vulnerability

Use GitHub's private vulnerability reporting for the repository.
Please do not open a public issue for something that lets one party act with another's authority.

## Threat model in short

Until the change `owner-word-forgery` is released, the 0.1.x line still trusts the properties of a post that a bot can write, so a session holding its bot's token can pass for the owner in the chat.
This change will close that: the owner's word will be accepted only when the chat server attests who gave it — a post by the owner's human account, a reaction by the owner's account, or a post by the edge account relaying a button press — and a bot's post, edit or file will never be evidence of the owner.

The rule holds only if the edge account's token is not readable by the session's operating-system user.
Where the bridge and the edge run on one machine under one user, this rule defends against injected text and a session not trying to defeat it, not against a session that reads the edge's token.

A role session is trusted but steerable: the hooks, the confirmations and the sender weights guard against its mistakes and against text it was fed, not against a session that sets out to defeat its own machine.
It runs as the same operating-system user as the bridge, so it can read the bridge's configuration, skip a hook by changing its own settings and write its own inbox.
An owner who needs more runs the bridge and its state as a separate operating-system user; the project does not provide that today.

The full statement is documented in the change `owner-word-forgery` ([`openspec/changes/owner-word-forgery/`](openspec/changes/owner-word-forgery/)) and moves into the authority spec when the change is archived; the direction for isolation is in [`docs/backlog.md`](docs/backlog.md).
