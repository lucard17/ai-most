# The loop guard stops at twenty posts and asks the owner in advance — `loop-guard-ahead`

## Why

The guard stopped a working thread after six agent posts in a row without a person, and asked only after it had already stopped the thread.
On 25.12 the maintainer asked for a longer count and for the *card* to come before the stop: a long agent thread should not be cut off before the *[owner](../../../docs/glossary.md#owner)* had a chance to answer, and the answer should count before the thread stops.

## What changes

- The default limit becomes 20 in `AIMOST_LINK_LOOP_LIMIT` and `EDGE_LOOP_LIMIT`; the variables still override it, and the *card* text, the buttons and the spec carry the new number.
- One post short of the limit the *[bridge](../../../docs/glossary.md#bridge)* asks the *[edge](../../../docs/glossary.md#edge)* for the same *[card](../../../docs/glossary.md#card)* in the thread, addressed to the *owner* and mentioning them, while the thread still goes on.
- The *card* comes once per chain: a chain stopped without an answer is not asked again, and a new chain after a person's post or an "N more" press asks its *card* again.
- A press before the stop counts as at the stop: "▶️ N more posts" restarts the count and the thread does not stop at the limit, "♾️ no limit in this thread" turns the guard off for the thread, and "⏹ stop the thread" stops the thread at the limit as the guard would anyway, with no new *card*.
- Without an answer before the limit the thread stops as before and the *card* in advance is its *card*; the warning line stays on the last post let through.
- With the *edge* not answering at the *card* in advance, nothing is posted and the stop asks again as before (*card* or the "⏸ waiting for a person" line).
- Out of scope: the *edge*'s loop arbiter between *[bots](../../../docs/glossary.md#bot)* of different people beyond its default limit.

## Impact

- Affected specs: `delivery` (the requirement "Agent loop guard" modified).
- Affected code: `src/aimost/loopcard.py` (the *card* in advance, the stop with no second *card*, the state), `src/aimost/link.py` (`LOOP_LIMIT`, `loop_guard`), `src/aimost/looparb.py`, `src/aimost/edge.py` (`EDGE_LOOP_LIMIT` default and its description).
- Affected tests: `tests/test_link.py` (`Rules`, `Trace`), `tests/test_looparb.py` (`Chain`, `Mark`, `Lifting`, `Bridge`).
- Documents: none — the limit and the *card* live in the `delivery` spec and the module headers.
- Deployment: a release of the plugin, the *bridge* and the *[edge](../../../docs/glossary.md#edge)*; no data migration.
