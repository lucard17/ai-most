# A bot's post in the allowlist is not a peer turn: `peer-bots`

## Why

A *[bot](../../../docs/glossary.md#bot)* that reports into a thread — the ai-playbooks *bot* posting the status of a run — is a chat post of sender role `peer`.
Its post wakes the role it names, and the *[bridge](../../../docs/glossary.md#bridge)* set the *[peer mark](../../../docs/glossary.md#peer-mark)* for that turn: the peer guard kept the whole turn read-only, so the work the ping opened (`aipb`, `aimost api`, `ssh`) was refused.
A post of the *bridge*'s own *bots* is trusted as another session's message is: it still carries no authority of the *[owner](../../../docs/glossary.md#owner)*, and the colleague's posts stay read-only, but the turn it starts is not.

## What changes

- The chat link marks the event of a post of a *[bot](../../../docs/glossary.md#bot)* that is one of the connection's own *bots*, or whose login the *owner* lists in `<config>/peer-bots`, with `trusted_bot`.
- `inbox.is_peer` stays the delivery test (the post still waits for a turn of its own in the *owner*'s turn); `write_turn_marks` and `raise_label` use `is_peer_trigger` and neither set the *peer mark* nor raise a *[turn label](../../../docs/glossary.md#turn-label)* for such a post.
- A forwarded event keeps `trusted_bot`; a `peer-bots` file that cannot be read or is not UTF-8 names no *bot*; a person's post and any other *bot*'s post set the mark as before, and a mixed batch stays read-only.

## Impact

- Affected specs: `authority` (a peer-started turn; a Codex turn carries its source), `delivery` (urgent mid-turn, the rest at the end of the turn).
- Affected code: `src/aimost/link.py`, `src/aimost/inbox.py`, `src/aimost/hooks.py`, `src/aimost/cli_inbox.py`.
- Affected tests: `tests/test_link.py`, `tests/test_inbox.py`, `tests/test_hooks.py`, `tests/test_forward.py`, `tests/test_reminders.py`.
- Documents: `docs/authority.md` sections 2 and 3 (made with the code fix).

## Out of scope

- A separate list to distrust a *bot* of the connection: removing it means editing `<config>/peer-bots` or the connection's *bots*.
