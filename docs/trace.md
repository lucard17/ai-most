# Why was it not delivered or woken

The bridge keeps a [decision log](glossary.md#decision-log): one line for every decision it takes about a post, with the reason.
`aimost trace` reads it, together with the role's inbox files, and ends with one sentence that answers the question.
The log is on by default, lives in `~/.local/state/aimost/trace/`, holds at most about 6 MiB, and carries no message text beyond an 80-character preview with secrets and addresses removed.

## The three commands

```
aimost trace <post-id>
```

The story of one post, role by role, ending with the sentence `=> not woken: …` or `=> not delivered: …`.
Take the id from the post's link in the chat.

```
aimost trace <role> --since 2h
```

The role's present state first (mode and where it comes from, unread count, last event, last wake), then every decision about it in the period.
Without `--since` the period is the last 24 hours.

```
aimost trace <thread-id>
```

Every post of the thread and what became of each.

An argument that is both a role name and an id in the log is refused until `--as role` or `--as id` says which.
`--json` prints the matching records unchanged, `--conn <name>` keeps one connection, `--limit <N>` the newest N lines.
The command exits 0 when it found something, 1 when it found nothing (it says whether the log is off, empty or has no such id), 2 on a usage error.
It writes nothing and asks no chat server.

## What the closing sentence says

| Sentence | Meaning |
| ---- | ---- |
| `delivered and read` | A session acknowledged the event; the record names who read it. |
| `read (from the cursor)` | The inbox cursor is past the event, but no record of the read exists. |
| `read (the cursor is past it, no record)` | The post is older than the log. |
| `held until the hours open` | The role's working hours were closed; the event waits for the opening. |
| `not delivered: <code>` | The post never reached an inbox; the code below says why. |
| `not woken: <reason>` | The event is in the inbox and the dispatcher did not wake the session. |
| `woken at <time>, not read` | A wake was sent and the cursor did not move within the check window. |
| `woken at <time>, waiting for the check` | A wake was sent and the check has not run yet. |
| `waiting for the next dispatcher pass` | The event is a few seconds old. |
| `unread; the log has no wake or skip record for it (it may predate the log)` | The event is older than a dispatcher pass, unread, and the log holds no wake or skip for it: it was written before the log existed, or the dispatcher has not seen it. |

For a role in mode `cli` the `not woken` sentence names the mode's source and the command that changes it, `aimost inbox mode <role> chat`.

## Reason codes

| Code | Written by | Meaning |
| ---- | ---- | ---- |
| `routed` | the bridge | The post reached a role's inbox; the rule that matched is `mention`, `dm`, `thread`, `channel`, `representative`, `thread (follow)`, `peer` or `relay`. |
| `not-routed` | the bridge | The post named a reachable role, or stood where an agent was expected, and did not arrive; the rule is `no-rule`, `muted`, `edge-paused`, `loop-guard`, `unknown-addressee`, `command-not-from-edge` (a command post not authored by the edge account) or `press-not-attested` (a post whose properties claim a button press that the edge has no record of). |
| `excluded-role` | the bridge | Once per start: a role with a token is named in `EXCLUDE`, so its posts are never read. |
| `held` | the bridge | The post came outside the role's `HOURS`; the record names the schedule. |
| `event-written` | the inbox | The event is in the inbox at the recorded line number. |
| `released` | the inbox, the dispatcher | Held events were handed to the session once the hours opened. |
| `read` | the inbox | A session acknowledged the line range; the record names the reader (`hook`, `cli` or `service`). |
| `wake-sent` | the dispatcher | A wake was made: the kind (`message`, `resume`, `launch`, `cmd`), the adapter and the result (`ok`, `failed`, `timeout`); never the command line. In `cli` mode the wake text counts only the events that wake such a session (a local peer's message, a reminder, an `answer`, the owner's words beside an open question), while the record's line range covers all unread lines. |
| `wake-skipped` | the dispatcher | No wake was made, once per role and unread batch; the reason is `mode-cli` (with the mode's source; no local peer message, reminder, `answer` or owner's words beside an open question are unread), `cli-no-live` (a `cli` session with one of these and no live session), `busy`, `waiting`, `served`, `relaunch-off`, `relaunch-warn`, `nobody`, `adapter-error`, `silent`, `ambiguous` (two live sessions carry the role's name), `terminal-question` (the session sits in an open terminal question dialog) or `unknown-fields`. |
| `wake-verdict` | the dispatcher | The check after a wake: `read`, `not-read` or `gone` (a resume whose session was not live a settle time later) with the seconds; a `not-read` of a message wake carries the hint of the adapter that sent it (the `claude` adapter's is `crossSessionInbound`). |
| `peer-deferred` | a hook | A peer's post was kept out of the owner's turn; it waits for a turn of its own. |
| `reminder-fired` | the dispatcher | A due reminder became an event: the id, the inbox line and how many minutes late; never its text (`docs/reminders.md`). |
| `reminder-unread` | the dispatcher | A reminder's event was still unread `AIMOST_REMIND_ALERT_S` after it was written, and the owner was told; never its text. |

Posts nobody could have expected to reach a role (talk between people, a bot's post that does not mention the role) leave no record.
The dispatcher's two-minute wake floor writes nothing: every five-second pass would.

## The viewer

```
aimost web
```

Serves a read-only viewer at `http://127.0.0.1:8731/` for the owner's browser: the roles with their mode, unread count and last wake (with how it ended, or `waiting for the check`), the timeline of decisions with filters, the story of an id, and the tail of the bridge's logs.
It binds a loopback address only, answers `GET` and `HEAD` only, refuses a `Host` header that is not its own, and writes nothing.
`--port` and `--bind` (`127.0.0.1` or `::1`) change the address.
A search word is at most 200 characters, a request has 5 seconds to arrive, and at most 32 connections are served at once.
On a machine other people log in to, `--token` asks for a one-off token that the command prints in the address.

## Settings

`AIMOST_TRACE=0` turns the log off.
`AIMOST_TRACE_MAX_BYTES` bounds the current file (2 MiB by default; the two rotated files keep as much each).
`AIMOST_TRACE_PREVIEW` sets the preview length (80 by default, `0` for none).
`AIMOST_TRACE_DIR` moves the directory.
A failure to write the log never stops a delivery; the first failure of an hour is named on the writer's error stream.
