# No question, no answer: a turn does not end waiting for the owner without a card: wait-guard

## Why

A session sometimes ends its turn saying it waits for the *[owner](../../../docs/glossary.md#owner)*'s answer after asking for it only in prose in a thread, or not at all.
The *owner* may never see such a line, and the session sits idle for hours while work waits — on 29.12 the *owner* had to ask "where was the question asked?".
A question is a *[card](../../../docs/glossary.md#card)*: the answer can only come to a question that was asked.

## What changes

- A Stop hook `wait-guard` of the ai-most plugin: when the turn's last assistant message says in the first person that the session waits for the *owner*'s answer, word, decision or confirmation, and the role has no open question *card* to the *owner* and no live confirmation *card*, the stop is blocked once per turn.
- The block says: no question, no answer — ask with a *card* (`/ask` skill or `aimost post --ask …`) and end the turn, or do not wait.
- Quoted text and code are not read; a wait for another actor (`от ai-plan`, `from ai-plan`) or for the inbox is not a wait for the *owner*.
- An open ask record addressed to the *owner* of its connection, or an unused unwithdrawn confirmation mark within its life, counts as a *card*.
- The Stop hook is registered for Claude Code (`hooks/hooks.json`); a harness whose input carries no text of the last message and no transcript passes silently.
- The guard is silent where the *owner* sits in the terminal, where the role has no way to ask with a *card* (no *[bot](../../../docs/glossary.md#bot)* and no relay), for a subagent or a session that is no role, where the *bridge* is not set up, and at a Stop that hands unread inbox events or has just handed them.

## Out of scope

- Detecting a question written as prose in a post before the turn ends: the guard judges the end of the turn, not posts.
- A Stop-hook rule for Codex, mcode and OpenCode: their hook inputs carry no last-message text yet; the guard passes there.
- Blocking a second time in the same turn, or after the model was told once.

## Impact

- Affected specs: `authority` (a new requirement: a turn does not end waiting for the *owner*'s answer without a question *card*).
- Affected code: new `src/aimost/waitguard.py` (the phrases, the *cards*, the once-per-turn mark), `src/aimost/hooks.py` (`wait_guard`), `hooks/hooks.json` (Stop entry), `bin/aimost-hook` (the entry list).
- Affected tests: new `tests/test_waitguard.py`.
- Documents: `docs/authority.md` (one paragraph in "Where a question goes"), `docs/asks.md` (the guard beside the question rules).
- Deployment: a new *[bridge](../../../docs/glossary.md#bridge)* release; no setting changes, a role's existing *cards* count as before.
