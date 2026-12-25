# Design — ask-card-confirmers

## Who may press

The allowed pressers of a role's question *[card](../../../docs/glossary.md#card)* are its addressees and the role's *[owner](../../../docs/glossary.md#owner)*, *[co-owners](../../../docs/glossary.md#co-owner)* and *[confirmers](../../../docs/glossary.md#confirmer)*.
The addressees are logins on the *card* (`to`); the person pressing arrives as a user id, so the *[edge](../../../docs/glossary.md#edge)* compares the addressee by login and the role's people by id.
The asking *[bot](../../../docs/glossary.md#bot)*'s heartbeat carries `confirmers`: the chat ids of the role's *owner*, *co-owners* and *confirmers*, written by the *[bridge](../../../docs/glossary.md#bridge)* once a minute.
No new configuration or exchange is needed: the *edge* already reads heartbeats for `/merge`, and the *bridge* already writes them.

## The edge gate

A question *card*'s press is judged before anything is recorded, in the same place for option presses, "🚫 Decline", "💬 discuss in DM", "📨 Send answers", the "✍️ own answer" dialog and the "❓" question about the *card*.
The gate accepts the press when `to` is empty, the login is in `to`, or the user id is in the heartbeat's `confirmers`.
The heartbeat is read fresh: absent, older than `heartbeat.STALE_S`, unparseable or failing to read leaves the gate with the addressees only, as an older *bridge* would.
Confirmation *cards* are not part of the gate: their `to` is already the role's *confirmers*, and their buttons keep working as before.

## The bridge count

`waiting.py` builds the allowed id set for a question in three places: answers and declines (`on_answers`), discussions (`on_discuss`) and the "❓" question (`on_questions`).
All three add the role's *confirmers* (`connections.confirmers`) resolved to ids, next to the *owner* ids and the addressees.
A sink question keeps the owner-only set: the answer belongs to a plugin's own workflow, not to the role's people.
The sender role in events is unchanged: a *confirmer* who is not an *owner* or *co-owner* arrives as `person`.
The refusal text of the *edge* still names the addressees; a person allowed only through the heartbeat never sees it, and an outsider sees the same hint as before.
