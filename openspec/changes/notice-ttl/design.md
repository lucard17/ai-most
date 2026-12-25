# Design: owner notices that repeat by editing and leave by their term

## Decisions

### D1. One notice is one key and one post

Every service direct message the *[bridge](../../../docs/glossary.md#bridge)* sends the *[owner](../../../docs/glossary.md#owner)* names its cause in a key:

| Key | Cause | Posted by | Closed when |
| --- | --- | --- | --- |
| `waiting:<session>` | a session waits for a person | the session's *[bot](../../../docs/glossary.md#bot)*, else `WAIT_NOTIFY_AS` | the session is no longer waiting, or by its term |
| `nobody:<role>` | nobody can wake the role's events | the role's *bot*, else relay | the role lives, is woken, or its inbox is empty |
| `registry-unreadable` | the *[wake registry](../../../docs/glossary.md#wake-registry)* does not load | the relay *bot* | the registry loads, or by its term |
| `registry-unknown:<role>` | an entry has fields this *bridge* does not know | the relay *bot* | the entry or its unknown field is gone |
| `alert:<role>:<kind>` | a *[streak](../../../docs/glossary.md#streak)* of wake failures of one kind | the role's *bot*, else relay | a successful wake of that kind resets the streak |
| `ambiguous:<role>` | two live sessions carry the role's name | the role's *bot*, else relay | one session remains, the inbox is empty, or by its term |
| `gone:<role>` | the role's resumed session could not start | the role's *bot*, else relay | the role reads its inbox, a live session answers at the settle check, or its inbox is empty |
| `reminder:<role>:<key>` | an unread *[reminder](../../../docs/glossary.md#reminder)* firing | the role's *bot*, else relay | by its term |

The key is stored in `notices.json`; telling the same key again edits the post already there with `PUT /posts/{id}/patch`, and telling it with the same text is a no-op.
The repeat rhythms stay what they were — a waiting session is edited at most every `AIMOST_WAIT_NOTIFY_REPEAT_S` (1800 s), an unreadable registry is told again only when the file's content changes, a streak re-alerts after its cooldown, a new batch of events edits the orphan, ambiguous and cannot-start notices.
One cause therefore leaves one post, not a chat of copies.

### D2. The post is authored by the bot that spoke before, through its own API

The notice is created by the same *bot* that spoke before: the role's own *bot* when the connection has one for it, else the connection's relay *bot* with the signature line `from session <role> · via relay <bot>` on the first line, exactly as a relay post is signed today.
The body sets the props `agent` (and `relay` when the relay spoke), as other posts of the *bot* do.
The *bridge* opens (or reuses) the direct message with the connection's `OWNER`, posts there, and stores the post id and channel id returned by the server.
Edits and deletes use the same *bot*'s token by connection and role.

When the role's *bot* cannot speak (no connection named, or the API call fails), the relay direct message carries the notice under the same key, as before for a streak alert.
A *bot* renamed by an *owner* keeps its user id and token; `notices.json` keeps that user id, so a record whose role token moved under a new name still finds its posting *bot* among the connection's *bots* by `/users/me` and deletes or edits its own post.

### D3. State, locking and errors

`notices.json` lives in the state directory under a file lock and is replaced atomically; its mode is 0600. A record holds `post`, `channel`, `via`, `role`, `uid`, `sig`, `at`, `updated`, `sha` and, after a failed delete, `closing` and `tried`.
A changed text updates `updated` and `sha` only; `at` stays the first posting time, so editing cannot extend the term forever.
A post deleted by a person (404 on patch) is forgotten and the next tell creates a fresh one.
API errors of one notice are logged and never break a *[dispatcher pass](../../../docs/glossary.md#dispatcher-pass)* or a waiting check; the record stays for the next try.
`tell` raises `NoticeError` when no *bot* or connection can speak; callers keep their existing "did not go out" log lines and retry rules.

### D4. The term ends a notice; a standing cause is told again on its own rhythm

`AIMOST_NOTICE_TTL_H` (24 by default; a value that is not a positive number reads as 24) bounds the life of a notice.
Every *dispatcher pass* sweeps notices (`notices.sweep`), and `waiting_notify` sweeps with its clock too: a notice past its term is deleted.
A failed delete sets `closing` and `tried`; the sweep and another close retry no sooner than `RETRY_S` (600 s), so a broken chat API does not flood it with calls every few seconds.

A one-shot alert whose reason still stands but whose content is unchanged (`registry-unreadable` under the same hash, an unknown-field entry already told for this file content) is not told again after its term: the alert state remembers it was said for that content, so the stale notice simply leaves.
A cause that keeps calling on its own rhythm (a waiting session, a new batch of events, a new streak) tells again and gets a fresh post after the old one's term, keeping the chat free of copies.

### D5. Closing follows the cause where the bridge sees it

The waiting loop closes the notice of a session that is no longer in the waiting rows.
The dispatcher closes the notices of a role whose inbox is empty, that is served by a service, that is ambiguous no more, that wakes or succeeds at the settle check, and the alert of a kind whose streak a successful wake reset; an unreadable registry clears its notice when the registry loads, and an unknown-field notice closes as soon as the entry or field leaves the file.
Where only the person's act shows the cause is over (an unread *reminder* read before its term), the term is the bound.
Closing is best-effort: a failed delete stays in the state with `closing` and is retried by the sweep.

### D6. What stays out

The mechanism covers only service direct messages the *bridge* sends the *owner* on its own: the waiting notice, nobody to wake, registry alerts, wake-failure alerts, ambiguous sessions, a role that could not start and unread *reminders*.
Question discussion threads, confirmation and question *[cards](../../../docs/glossary.md#card)*, people's own messages, the waiting list's *reminders* and digests, and channel posts are not *owner* notices and keep their rules.
The *[edge](../../../docs/glossary.md#edge)*'s *[expiry pass](../../../docs/glossary.md#expiry-pass)* still never reads a direct message; an *owner* notice is deleted by the *bridge*'s own *bot*, never by the *edge*.
