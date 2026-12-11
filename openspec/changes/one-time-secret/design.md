# Design: `/secret`, a value handed to one person once

## The maintainer's decisions (11.12)

- A *[secret handoff](../../../docs/glossary.md#secret-handoff)* lives 15 minutes (`EDGE_SECRET_TTL_MIN`).
- Senders are the *[bots](../../../docs/glossary.md#bot)* named in an *[edge](../../../docs/glossary.md#edge)* setting (`EDGE_SECRET_SENDERS`); by default nobody.
- No ✅ of the *[owner](../../../docs/glossary.md#owner)* per handoff: the server attests who takes it.
- The value is in no post; the receiver sees it only in an ephemeral answer; the *edge* keeps it in memory; the sender sees states, never the value.

At 17:30 the same day, on the questions of the first draft:
- The two-step path of D1 stays: `put`, a one-time address for 60 seconds, the value as a dialog submission.
- The 12-character fingerprint in the *journal* is keyed with a key of the *edge*, so that a short password cannot be guessed from the *journal* (D3).
- The credential check of `aimost post` has no flag that skips it (D5).
- The receiver is a person; a *bot* is refused (D2).

## Evidence: where a value travels unseen (probe of 11.12)

On 11.12 a disposable Mattermost 12.1 Team Edition (the stand of `tests/integration/up.sh`, PostgreSQL 17) got a throwaway slash command pointed at a small listener in the *edge*'s place.
A *bot* and a person called it through `POST /api/v4/commands/execute` with a random marker in the command's text, and the listener answered with a second marker in an ephemeral response.
After each round the marker was searched in `docker logs` of the server and the database, in the server's log file (read from its tmpfs through `/proc/<pid>/root`, and through `mmctl logs`), in its data directory, and in a full `pg_dump` of the database.

| What carried the marker | Log levels | Found |
| --- | --- | --- |
| the command's text, sent by a *bot* | the stand's: file `INFO`, console `ERROR`, `EnableWebhookDebugging` on | nowhere |
| the command's text | file `DEBUG` | nowhere: the debug line names the API path, the user and the token id |
| the command's text, the listener down | file `DEBUG` | nowhere: the error line names the command's URL, not its text |
| the ephemeral answer to a person | file `DEBUG` | nowhere; it is in the HTTP answer to the caller only |
| an ephemeral answer posted to the command's `response_url` | file `DEBUG` | nowhere |
| a dialog submission's field, sent by a *bot* to `POST /api/v4/actions/dialogs/submit` | file `DEBUG` | nowhere; the `INFO` line names the target URL with its query |

The database keeps one `commandwebhooks` row per call: ids of the command, user and channel, no text.
The `audits` table got no row for a command.
The audit log file stayed absent even with `ExperimentalAuditSettings.FileEnabled` on: without a licence the server writes no audit records.

Mattermost's source shows what a licensed server does; it was read at the tag `v12.1.0`, the version the probe ran, and says the same as `v10.11.0`.
`executeCommand` (`server/channels/api4/command.go`) adds `command_args` to its audit record, and `CommandArgs.Auditable()` (`server/public/model/command_args.go`) includes `command`, the whole command line.
So on a licensed server with audit logging on, a value in a command's text lands in the audit log.
`submitDialog` (`server/channels/api4/integration_action.go`) makes no audit record, and `SubmitInteractiveDialog` (`server/channels/app/integration_action.go`) logs at `INFO` the target URL, the user, channel and team ids, and whether the dialog was cancelled — not the submission.
These are readings of the source: the stand had no licence, so the audit log of a licensed server was not run.

## Decisions

### D1. The value travels in a dialog submission

`/secret put <login>` carries no value: it opens the handoff and answers with its id and a fill address, `/secret/fill?n=<nonce>` on the *edge*.
The sending *bot* then submits a dialog to that address through `POST /api/v4/actions/dialogs/submit`, with the value as the field `value`; the server adds the *bot*'s user id and forwards it.
A *bot* needs no trigger id for this — the probe did it.
So neither a log line nor a licensed audit record holds the value.

The fill address is in the server's `INFO` log, so the nonce is single-use, lives `EDGE_SECRET_FILL_S` seconds (60), and is accepted only with the user id of the *bot* that opened the handoff.
The *edge* port is reachable from the chat server only; whoever reaches it and reads the log inside that minute could still fill a handoff first.
The client closes that gap: it compares the fill check of the handoff with its own, and cancels on a mismatch (D3).

The simpler path — the value as the text of `/secret put` — was the first draft; it is clean on an unlicensed server and lands in the audit log of a licensed one.

### D2. Who sends, who takes

A sender is a *bot* whose login `EDGE_SECRET_SENDERS` lists; a person, or a *bot* not listed, gets a refusal naming the setting.
The registry lets every caller reach `put`, so that this refusal, not a generic "not open to you", is what a caller sees.
`status` and `cancel` belong to the sending *bot* and its *[bot owner](../../../docs/glossary.md#bot-owner)*.
The receiver is a person's login: an active, human account of the server; a *bot* is refused, because a *bot*'s token has its own path (the maintainer, 11.12).
The person who takes is whoever the server names in the command's callback; only the receiver the handoff names gets the value.

### D3. Memory only, and the journal

The value lives in the *edge*'s memory, never on its disk: a restart erases every open handoff.
The *[journal](../../../docs/glossary.md#journal)* — `secrets.jsonl` in the *edge*'s data directory (`EDGE_SECRET_JOURNAL`) — gets a line per step: opened, filled, taken, refused take, expired, cancelled.
A refused `put` gets a `refused` line: when, who called, the receiver's login as typed, and the reason; it has no handoff id and no fingerprint, because nothing was opened.
At start the *edge* writes `lost` for every handoff the journal leaves open, so `status` tells the sender to send again.

From the fill on, each line carries the 12-character fingerprint of the value; an opened, unfilled handoff has none.
The fingerprint is the first 12 hex characters of HMAC-SHA-256 over the handoff id and the value, keyed with `EDGE_SECRET_HASH_KEY`.
That key is its own, not derived from another key of the *edge*: whoever reads the *journal* and some other key still cannot test guesses against it.
It is required as soon as `EDGE_SECRET_SENDERS` names a *bot*; without it, or equal to another key of the *edge*, `/secret put` answers that the handoff is not set up.
The id salts it, so equal values do not look equal across handoffs.

The client cannot compute a keyed fingerprint, so the fill is checked another way.
At the fill the *edge* also computes a fill check — the first 12 hex characters of plain SHA-256 over the id and the value — and keeps it in memory next to the value.
The first `/secret status <id>` of the sending *bot* after the fill shows it once; it is never written to the *journal* and is erased with the value.
It tells nothing new: only the sending *bot*, which knows the value, ever sees it.
The answer to the dialog submission cannot carry it: the server reads that answer into its own fields (`error`, `errors`) and passes nothing else back.
A short or common password can still be guessed against it by whoever reads the journal; the journal is the *edge*'s file, 0600.

### D4. Where each answer goes

- The fill: a direct message from the *[edge account](../../../docs/glossary.md#edge-account)* to the receiver, naming the sender, the id, the command and the deadline — never the value.
- The take: the ephemeral answer to `/secret take`, the value in a code block, followed by "erased on the server — copy it now; this answer stays in your open windows until you reload them".
- A refused take: one answer for a wrong id, another person's handoff, a taken or an expired one — "no value <id> for you" — so a guess learns nothing.
- `status` and `cancel`: ephemeral answers to the *bot* or its *[bot owner](../../../docs/glossary.md#bot-owner)*.

### D5. The client's credential check

`aimost post` refuses a text that looks like a credential, with exit code 12 and the hint `aimost secret put <login> --file <path>`.
The check runs on every connection, unlike the private patterns, and no flag skips it (the maintainer, 11.12).
It looks at the post's text, the parts of a question, a document sent as post text, and the names and text of attachments.

Its built-in patterns: a private key block, the token prefixes `ghp_`, `gho_`, `github_pat_`, `glpat-`, `xoxb-`, `xoxp-`, `AKIA` and `sk-`, and a word such as `password`, `token` or `secret` followed by `:` or `=` and a value of 8 or more characters without spaces.
A placeholder in angle brackets or a run of `*` is not a value.
The file `AIMOST_SECRET_PATTERNS` names (default `<config>/secret-patterns`) adds the user's own; a false hit is rephrased, or quoted with the value removed.
The private patterns do not fit: they are the *owner*'s private matters, checked only with `PRIVATE_GUARD=on` and refused with code 5, while a credential is refused on every connection.

## Risks

- **The value stays in the receiver's open clients.** An ephemeral answer is in every window of the receiver that was open until it reloads, and the person may copy it anywhere; the answer says so.
- **A restart of the *edge* erases open handoffs.** The sender sees `lost` and sends again; nothing is recovered from disk, by design.
- **A wrong receiver.** The *edge* cannot take a value back from the person who saw it: the credential is changed at its source, and the operator section of `docs/secrets.md` says so.
- **The fill race of D1.** A reader of the server's log who reaches the *edge*'s port within a minute could fill the handoff with a value of their own; the client's fill check catches it and cancels.
- **The chat server sees the value in transit.** The server and its operators are trusted, as for every *bot* token today; the call from the server to the *edge* is plain HTTP inside the compose network.
