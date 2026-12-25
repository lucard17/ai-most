# Design — loop-guard-ahead

## The count

`AIMOST_LINK_LOOP_LIMIT` and `EDGE_LOOP_LIMIT` keep their names and keep overriding the default; the default becomes 20 in both (`link.LOOP_LIMIT`, `loopcard.limit`, `looparb.Arbiter.limit`).
The count in `loop_guard` stays "posts in a row without a person": a person's post, a reaction or an attested press breaks the chain, and a "▶️ N more posts" press moves `reset_at` so that posts up to it are not counted.

The stop point does not move relative to the limit: at the limit posts the thread still delivers them, and the post after the limit is stopped; the warning is attached to the post at the limit, as it was on the sixth with the old limit six.
The *[card](../../../docs/glossary.md#card)* in advance goes out at the limit minus one: with twenty that is the nineteenth *[bot](../../../docs/glossary.md#bot)* post in a row.

## The card in advance

`loop_guard` measures the tail as before, then hands the number to `loopcard`:

- tail above the limit — `trip`: the post stops and the thread pauses (as before);
- tail at the limit or one below — `ahead`: the post goes on, and the *[owner](../../../docs/glossary.md#owner)* gets the same *card* in the thread, once per chain;
- tail below the limit minus one — `lift`: whatever paused the thread or left a *card* out is over.

`ahead` is a no-op when the thread already has a *card* out (`q` kept in the state), is paused, has the guard off, or the *owner* said stop; so a repeated post event, the post at the limit and a *bridge* restart never draw a second *card* for the same chain.
Asking at the limit too (not only one below it) is deliberate: a *bridge* that first sees a thread when the tail is already at the limit still asks in advance, before the post that stops the thread.
The text of the *card* in advance says how many posts were written and how many pass before the *bridge* stops the thread (the next post stops, when it is first asked at the limit); the buttons stay "▶️ 20 more posts", "♾️ no limit in this thread", "⏹ stop the thread".

A *[bridge](../../../docs/glossary.md#bridge)* ask is one question record (`q`/`post`) shared by both *cards*; `on_answer` finds the thread by that pair, so a press on the *card* in advance works the same before and after the stop.

## Presses before the stop

The *card* in advance is the same *card*, so the three buttons keep their meaning; the only difference is the state the *card* was asked in (`ahead` is set, `paused` is not yet):

- "▶️ 20 more posts" — `paused=False`, `reset_at` at the press, the *card*'s `q`/`ahead` dropped; the thread goes on and the next chain waits for its own *card* in advance.
- "♾️ no limit in this thread" — `paused=False`, `free=True`; the *[edge](../../../docs/glossary.md#edge)*'s own buttons count the same way as before.
- "⏹ stop the thread" — the thread is **not** stopped at the press; `stop` is remembered in the state and the *bridge* stops the thread at the limit as the ordinary guard would, without a new *card*.
  Stopping immediately at the press was the alternative: it was set aside because the stop point should not depend on the button path, and the words "stop the thread" on a running thread could cut work that a person meant to finish; the limit is close enough that the *owner*'s intent is still honoured before another post passes.
- "🚫 Decline" of the *edge* — taken as "stop", same as above; the *owner*'s own answer is taken as "▶️".

## At the stop and after it

`trip` first marks `paused=True` (it is the one place that stops the thread), then:

- if the *card* is out (`q` or `ahead`) — the *card* in advance is the *card* of the stop; nothing is drawn, `q`/`post` stay so the *owner*'s later press still counts and hands the stopped posts over;
- else if `stop` is set — the *owner* said stop in advance; `stop` is dropped, nothing is drawn;
- else — as before: the *edge* is asked for a *card*, and with the *edge* not answering the "⏸ waiting for a person" line is posted.

The *bridge* only asks for the *card* in advance when the *edge* answers; when it does not, `ahead` is not set, no line is posted while the thread goes on, and the stop asks again as before (a *card* when the *edge* is back, the line otherwise).

A person's post (or a press that resets the count, or a person's reaction) drops `paused`, `ahead`, `q`, `held` and `stop`: the chain is broken and the next approach starts with a clean record.
A stopped post goes to `held` and is handed over on "▶️" and "♾️" only, as before.

The state stays in `<link state>/<connection>.loop-guard.json` per thread root with the new keys `ahead` and `stop`; a restart of the *bridge* keeps them, and the cleanup of old records keeps a record with `ahead`, `q` or `stop` while it is fresh.

## The edge's own limit

`EDGE_LOOP_LIMIT` default changes 6 to 20 for the same reason: a loop of *bots* of two people answering each other forever is the same long agent talk seen from the other side, and the *[edge](../../../docs/glossary.md#edge)* mark should come at the same length.
Its mark, lifting and renewal logic do not change.
