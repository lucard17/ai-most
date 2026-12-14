# The loop guard asks the owner what next: `loop-guard-card`

## Why

On 14.12 the *[bridge](../../../../docs/glossary.md#bridge)* stopped a working thread of two agents after six posts in a row and posted "⏸ waiting for a person — 6 agent posts in a row without one".
The line says neither what to do nor who should do it, and the maintainer asked: "and what next?"
— the same complaint as on 26.11. An agent's work thread is often long on purpose, and the only way on was to write something in the thread by hand.

## What changes

- When the guard stops a thread, the *bridge* asks the *[edge](../../../../docs/glossary.md#edge)* for a *[card](../../../../docs/glossary.md#card)* in the thread, addressed to the *[owner](../../../../docs/glossary.md#owner)* and mentioning them, with three buttons: "▶️ 6 more posts", "♾️ no limit in this thread", "⏹ stop the thread".
- "6 more" counts again from the press, as after a person's post; "no limit" turns the guard off for this thread only and is kept across restarts of the *bridge*; "stop" keeps the thread paused until a person writes in it.
- The posts the guard stopped are handed over on "6 more" and "no limit", so the agents go on from where they stopped.
- The last post the guard lets through carries a warning to its addressee: the next post stops the thread; mention the *owner* and ask for a word.
- The *edge*'s own "✍️ own answer" counts as "6 more" and its "🚫 Decline" as "stop".
- With the *edge* not answering, the line stays, and it now names the *owner* and says to write in the thread.

## Impact

- Affected specs: `delivery` (the requirement "Agent loop guard" modified).
- Affected code: `src/aimost/loopcard.py` (new), `src/aimost/link.py` (`loop_guard`, the sink of the *card*, the warning, `release_held`).
- Affected tests: `tests/test_link.py`.
- Affected documents: none.
- Deployment: a release of the plugin, the *bridge* only; any *edge* from 0.2.0 draws the *card*.
