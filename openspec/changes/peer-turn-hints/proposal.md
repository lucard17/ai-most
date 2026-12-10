# The peer guard and the inbox hook tell a session what it may still do: `peer-turn-hints`

## Why

On 10.12 a role session stopped answering colleagues' posts in chat, though each post reached it and the guard let a reply through.
Two texts of the *[bridge](../../../docs/glossary.md#bridge)* misled it.
Mid-turn the inbox hook said that the post is "not given in this turn", in a turn that a *[wake](../../../docs/glossary.md#wake)* had started for that very post, which gave the post at its end.
Then the session ran a reply in the thread chained with a command that is not on the read-only list, and the refusal of the whole chain read as "a reply is not allowed".

## What changes

- The line about posts from peers that the inbox hook adds mid-turn depends on who started the turn.
  In a turn the *[owner](../../../docs/glossary.md#owner)* started it stays as it is: the post waits for a turn of its own.
  In any other turn it says that the post comes at the end of this turn, and that the turn which reads it is read-only, yet a reply in the thread passes.
- A refusal of the peer guard for a shell command names the command of the chain that is not on the read-only list.
  It also says that the other commands of the chain that only read — a reply in the thread with `aimost post`, `aimost thread`, `git log` — pass when they are run on their own.

## Impact

- Affected specs: `delivery` (the requirement "Urgent mid-turn, the rest at the end of the turn" modified), `authority` (one requirement added).
- Affected code: `src/aimost/hooks.py` (`inbox_hook`, `peer_guard`).
- Affected tests: `tests/test_hooks.py` (InboxHook, PeerGuard).
- Deployment: a release of the plugin; nothing to set.
