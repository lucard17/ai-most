# The owner allows one merge with `/merge`: `merge-command`

## Why

A merge from a chat-started turn needs a confirmation: the session posts a *[card](../../../docs/glossary.md#card)*, the *[owner](../../../docs/glossary.md#owner)* presses ✅, the session merges.
When the *owner* has already said "merge 230" in the thread, that is two actions for one decision, and on 10.12 it was three, because the first *card* named the merge request in a form the guard did not take.
A slash command carries the caller's user id from the chat server to the *[edge](../../../docs/glossary.md#edge)*, so it is as attested as a press on a *card*: the *owner*'s typed `/merge ai-most#230` can be the confirmation itself.

## What changes

- A new `session` command `/merge <repo>!<N>|<repo>#<N> [<role>]`: the *owner*, a *[co-owner](../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../docs/glossary.md#confirmer)* of the role allows that one merge request to be merged by the role's session.
  Without `<role>` the role is the one whose *[bot](../../../docs/glossary.md#bot)* asked in the thread where the command is typed; a command outside such a thread names the role, or is answered with the usage.
- It travels as every `session` command does: the *edge* writes a signed command post with the caller the server named, and the *owner*'s *[bridge](../../../docs/glossary.md#bridge)* checks the key and the caller's right.
- The *bridge* then writes the role's confirmation mark — `merges` the one merge request, no commands, its record the command post — and puts one `answer` event: "merge <ref> allowed by @<login> with /merge — run it with `AIMOST_CONFIRM=<id>`".
- The guard spends it as any confirmation of a merge: once, within 15 minutes, re-checked against the command post on the server (author the *[edge account](../../../docs/glossary.md#edge-account)*, the key, the caller allowed, the age, the merge request).
- A `/merge` by anyone else, or naming a merge request that is merged or closed, is refused in the ephemeral answer, and nothing is written.

## Impact

- Affected specs: `commands` (one requirement added), `authority` (one requirement added: a `/merge` command post confirms that one merge).
- Affected code: `src/aimost/commands.py` (the command), `src/aimost/link.py` (the handler), `src/aimost/confirm.py` (`verify` takes a command post as the record of a merge), `src/aimost/hooks.py` (the guard's hint names `/merge`).
- Affected tests: `tests/test_commands.py`, `tests/test_confirm.py`, `tests/test_link.py`, `tests/test_hooks.py` (ConfirmGuard).
- Deployment: a release of the plugin, the *bridge* and the *edge* restarted on each server (the *edge* registers the new command), `aimost setup` to register it.
