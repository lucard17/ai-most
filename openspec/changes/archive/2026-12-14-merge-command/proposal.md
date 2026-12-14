# The owner allows one merge with `/merge`: `merge-command`

## Why

A merge from a chat-started turn needs a confirmation: the session posts a *[card](../../../../docs/glossary.md#card)*, the *[owner](../../../../docs/glossary.md#owner)* presses ✅, the session merges.
When the *owner* has already said "merge 230" in the thread, that is two actions for one decision, and on 10.12 it was three, because the first *card* named the merge request in a form the guard did not take.
A slash command carries the caller's user id from the chat server to the *[edge](../../../../docs/glossary.md#edge)*, so it is as attested as a press on a *card*: the *owner*'s typed `/merge ai-most#230` can be the confirmation itself.

## What changes

- A new `bridge` command `/merge <repo>!<N>|<repo>#<N> [<role>]`: the *owner*, a *[co-owner](../../../../docs/glossary.md#co-owner)* or a *[confirmer](../../../../docs/glossary.md#confirmer)* of the role allows that one merge request to be merged by the role's session.
  Without `<role>` the role is the one whose *[bot](../../../../docs/glossary.md#bot)* asked where the command is typed — the thread root's *bot*, else the one role *bot* that posted in the thread, else the *bot* of a direct message — and the *edge* addresses the command post to that *bot*, not to the caller's freshest one; when none is found, the command is answered with the usage.
  With `<role>` the *edge* takes a *bot* of that role the caller may confirm for, as the role's *bridge* names them in its heartbeat.
- It travels as every `bridge` command does: the *edge* writes a signed command post with the caller the server named, and the *owner*'s *[bridge](../../../../docs/glossary.md#bridge)* checks the key, the caller's right and that the merge request is open.
- The *bridge* then writes the role's confirmation mark — `merges` the one merge request, no commands, its record the command post — and puts one `answer` event: "merge <ref> allowed by @<login> with /merge — run it with `AIMOST_CONFIRM=<id>`".
- The guard spends it as any confirmation of a merge: once, within 15 minutes, re-checked against the command post on the server (author the *[edge account](../../../../docs/glossary.md#edge-account)*, the key, the caller allowed, the age, the merge request).
- Refusals: a malformed command at once by the *edge*, in the answer only the caller sees; a caller without the right, a merged or closed merge request, or a command post older than 15 minutes by the *bridge*, in the command post's thread — never through the "still needed?"
  buttons of an old command.
  Nothing is written.

## Impact

- Affected specs: `commands` (one requirement added), `authority` (one requirement added: a `/merge` command post confirms that one merge).
- Affected code: `src/aimost/commands.py` and `src/aimost/edgecmds.py` (the command, and the *edge* addressing its post to the role's or the thread's *bot*), `src/aimost/heartbeat.py` (the role's *confirmers* for the *edge*'s routing), `src/aimost/link.py` (the handler), `src/aimost/confirm.py` (`verify` takes a command post as the record of a merge), `src/aimost/hooks.py` (the guard's hint names `/merge`).
- Affected tests: `tests/test_commands.py`, `tests/test_confirm.py`, `tests/test_link.py`, `tests/test_hooks.py` (ConfirmGuard).
- Deployment: a release of the plugin, the *bridge* and the *edge* restarted on each server (the *edge* registers the new command), `aimost setup` to register it.
