# The bridge trusts only what the chat server attests, never what a bot can write

## Why

An outside contributor showed on 0.1.29 that a session holding its own bot's token can pass for the owner.
It edits its own confirmation or question post so that the recorded press names the owner's user id; it writes a command post of its own, signed with a secret it can read, whose `caller` is the owner; it writes a confirmation record into the state directory by hand.
All three have one cause: the bridge reads as proof things a bot can write — post properties, signatures made with keys in the connection's environment, files.
The owner's decision (05.12) is that bots and the owner are separated so that a bot cannot act on the owner's behalf in chat at all.

## What changes

- One rule, stated in the `authority` spec: the owner's word is accepted only when the chat server attests who gave it, as a post authored by the owner's human account, a reaction by the owner's account, or a post authored by the edge account that relays a button press.
  Post properties, signatures with secrets readable by the session, state files and the session's own inbox are never proof.
- A confirmation or an answer counts only through such an attested record; the properties the edge writes into a bot's post stay as display and as a pointer, and the bridge re-reads the record from the server.
- A command post is accepted only if its author is the edge account; a command post authored by any bot is refused with a record in the decision log.
- A confirmation mark names its attested record, and `spend` checks that record against the server; a hand-written mark has no such record and is refused.
- The authority spec also states the threat model: a role session is trusted but steerable; sharing the bridge's operating-system user it can still skip the hooks and write its own inbox, so what the rule closes is forging the owner's word through chat, not a session that sets out to defeat its own machine; real isolation by a separate operating-system user is a backlog direction.
- `SECURITY.md` (private reporting, the threat model in short), the glossary (the terms `owner` and `bot`, the bridge's secrets line) and two backlog lines.

## Impact

- Affected specs: `authority` (the rule, the threat model), `commands` (the author of a command post), `edge` (how a press is recorded), `delivery` (reasons in the decision log).
- Affected code: `src/aimost/confirm.py` (`request`, `spend`), `src/aimost/waiting.py` (answers), `src/aimost/link.py` (`on_command` and the readers of presses), `src/aimost/prefixsuggest.py`, `src/aimost/looparb.py` (readers of presses), `src/aimost/edge.py` (the press record), the connection configuration (the edge account).
- Affected docs: `SECURITY.md` (NEW), `docs/glossary.md`, `docs/backlog.md`.
- Tests: `tests/test_link.py`, `tests/test_confirm.py`, `tests/test_waiting.py`, `tests/test_edge.py` (NEW cases first, red).
