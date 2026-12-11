## ADDED Requirements

### Requirement: A secret handoff holds one value for one person, in memory
A *[secret handoff](../../../../../docs/glossary.md#secret-handoff)* SHALL hold one value, named by a random id of 8 characters, for one receiver.
The *[edge](../../../../../docs/glossary.md#edge)* SHALL keep the value in its memory only and MUST NOT write it to a file, a log line, a *[journal](../../../../../docs/glossary.md#journal)* line or a post.

**Life.** A handoff SHALL be erased when it is taken, cancelled, or `EDGE_SECRET_TTL_MIN` minutes (default 15) after it was opened, whichever comes first.
A restart of the *edge* erases every open handoff; at start the *edge* SHALL write a `lost` journal line for each handoff the journal leaves open.

**Size.** A value SHALL be at most `EDGE_SECRET_MAX_BYTES` bytes (default 4096) and MAY span several lines; a longer or an empty value SHALL be refused.

Test: NEW — `tests/test_secrets.py` (Store)

#### Scenario: the term passes
- **WHEN** a handoff for Ann is filled at 16:30 and nobody takes it
- **THEN** at 16:45 the value is erased, the journal has `expired`, and Ann's `/secret take <id>` gets "no value <id> for you"
Test: NEW — `tests/test_secrets.py` (Store.test_expires)

#### Scenario: the edge restarts
- **WHEN** the *edge* restarts while a handoff is open
- **THEN** the value is gone, the journal has `lost` for that handoff, and the sender's `status` says it was lost and should be sent again
Test: NEW — `tests/test_secrets.py` (Store.test_restart_marks_lost)

### Requirement: Only named bots open a handoff, and the value travels in a dialog submission
`/secret put <login>` SHALL open a handoff only for a calling *[bot](../../../../../docs/glossary.md#bot)* whose login `EDGE_SECRET_SENDERS` lists (comma-separated, default empty: nobody).
A person, or a *bot* not listed, SHALL get a refusal naming the setting, and nothing is opened.
A refused `put` SHALL leave a `refused` *journal* line with the time, the caller, the receiver's login as typed and the reason, and no handoff id and no fingerprint.
The receiver SHALL be the login of an active person of the server; a *bot*, an unknown or a deactivated login SHALL be refused.

**The answer** to an accepted `put` SHALL be the handoff's id and a fill address on the *edge*, `/secret/fill?n=<nonce>`, and no value.
The nonce SHALL be single-use and live `EDGE_SECRET_FILL_S` seconds (default 60).

**The fill.** The *edge* SHALL take the value only from an interactive dialog submission to the fill address, as the field `value`.
It SHALL accept it only when the submission's user id, which the chat server sets, is the *bot* that opened the handoff, and the nonce is fresh and unused.
Any other fill SHALL be answered with a dialog error and leave the handoff as it was.

Test: NEW — `tests/test_secrets.py` (Put), `tests/test_secrets_it.py` (Handoff.test_put_and_fill_on_the_server)

#### Scenario: a listed role opens and fills a handoff
- **WHEN** `EDGE_SECRET_SENDERS=ops-devops`, and @ops-devops calls `/secret put ann` and submits the value to the fill address within a minute
- **THEN** the handoff is filled; Ann gets a direct message from the *[edge account](../../../../../docs/glossary.md#edge-account)* naming @ops-devops, the id, `/secret take <id>` and the deadline, without the value
Test: NEW — `tests/test_secrets.py` (Put.test_listed_bot_opens_and_fills), `tests/test_secrets_it.py` (Handoff.test_put_and_fill_on_the_server)

#### Scenario: nobody is listed
- **WHEN** `EDGE_SECRET_SENDERS` is empty and any *bot* calls `/secret put ann`
- **THEN** a refusal that names `EDGE_SECRET_SENDERS`; nothing opened, a `refused` journal line
Test: NEW — `tests/test_secrets.py` (Put.test_nobody_by_default)

#### Scenario: a fill from someone else
- **WHEN** a submission reaches the fill address with another user's id, or after the nonce was used or has expired
- **THEN** a dialog error; the handoff keeps its value or stays empty
Test: NEW — `tests/test_secrets.py` (Put.test_foreign_or_stale_fill_is_refused)

### Requirement: The receiver takes the value once, attested by the server
`/secret take <id>` SHALL answer the value only to the receiver the handoff names, as the server's callback identifies the caller; no *[confirmer](../../../../../docs/glossary.md#confirmer)* presses anything.
The value SHALL come in the command's ephemeral answer, in a code block, with the note that it is erased on the server and stays in the open windows until they reload.
The handoff SHALL be erased in the same step, and the journal SHALL get `taken` with the caller and the time.

**A refused take.** A wrong id, another person's handoff, a taken, cancelled or expired one SHALL all get the same answer, "no value <id> for you".
Each SHALL leave a `take-refused` journal line naming the caller.

Test: NEW — `tests/test_secrets.py` (Take), `tests/test_secrets_it.py` (Handoff.test_the_receiver_takes_once)

#### Scenario: Ann takes her value
- **WHEN** Ann calls `/secret take k7x2m9qa` for her filled handoff, then calls it again
- **THEN** the first answer, visible to her only, carries the value; the second is "no value k7x2m9qa for you"; no post anywhere holds the value
Test: NEW — `tests/test_secrets_it.py` (Handoff.test_the_receiver_takes_once)

#### Scenario: Bob tries Ann's id
- **WHEN** Bob calls `/secret take k7x2m9qa`
- **THEN** "no value k7x2m9qa for you", a `take-refused` line naming Bob, and Ann can still take it
Test: NEW — `tests/test_secrets.py` (Take.test_another_person_learns_nothing)

### Requirement: The sender sees states, never the value
`/secret status [<id>]` SHALL be open to the *bot* that opened the handoff and to its *[bot owner](../../../../../docs/glossary.md#bot-owner)*.
It SHALL list the handoffs of that *bot* from the journal with their states: opened, filled, taken by whom and when, expired, cancelled, lost.
A line SHALL carry the fingerprint once the handoff is filled; an opened, unfilled handoff SHALL show none, and no line SHALL show the value.
`/secret cancel <id>` SHALL be open to the same two: it SHALL erase an open handoff of that *bot* and write `cancelled`.

**The fingerprint** SHALL be the first 12 hex characters of HMAC-SHA-256 over the id and the value, keyed with `EDGE_SECRET_HASH_KEY`, in every journal line of the handoff from the fill on.
`EDGE_SECRET_HASH_KEY` SHALL be required once `EDGE_SECRET_SENDERS` names a *bot*, and SHALL differ from every other key of the *edge*; when it is missing or equals another key of the *edge*, `/secret put` SHALL answer that the handoff is not set up.

**The fill check** SHALL be the first 12 hex characters of plain SHA-256 over the id and the value, kept in memory with the value.
The first `/secret status <id>` of the sending *bot* after the fill SHALL show it once; it SHALL NOT be written to the journal, shown to the *bot owner*, or kept after the value is erased.

**The journal** SHALL be `EDGE_SECRET_JOURNAL` (default `secrets.jsonl` in the directory of `EDGE_KEYS_FILE`), 0600: one line per step with the time, the sender *bot*, its *bot owner*, the receiver, the id, the step and, from the fill on, the fingerprint.
A `refused` line of a `put` has no id and no fingerprint; it names the reason instead.

Test: NEW — `tests/test_secrets.py` (Status)

#### Scenario: an opened handoff has no fingerprint yet
- **WHEN** @ops-devops opened `k7x2m9qa` and has not filled it, and its *bot owner* calls `/secret status k7x2m9qa`
- **THEN** "k7x2m9qa → @ann: opened at 16:30, not filled", with no fingerprint
Test: NEW — `tests/test_secrets.py` (Status.test_opened_line_has_no_fingerprint)

#### Scenario: the bot owner cancels
- **WHEN** the *bot owner* of @ops-devops calls `/secret cancel k7x2m9qa` while it is open
- **THEN** the value is erased, the journal has `cancelled`, and Ann's take gets "no value k7x2m9qa for you"
Test: NEW — `tests/test_secrets.py` (Status.test_bot_owner_cancels)

#### Scenario: the role checks its handoff
- **WHEN** Ann took `k7x2m9qa` at 16:32, and @ops-devops calls `/secret status k7x2m9qa`
- **THEN** "k7x2m9qa → @ann: taken by @ann at 16:32, fingerprint 3f9c0a1b7e2d"; no value and no fill check
Test: NEW — `tests/test_secrets.py` (Status.test_taken_line)

#### Scenario: the journal does not give a short password away
- **WHEN** a reader of the journal tries every 8-character password against a fingerprint
- **THEN** no guess can be tested without `EDGE_SECRET_HASH_KEY`, and no journal line holds the fill check
Test: NEW — `tests/test_secrets.py` (Status.test_fingerprint_is_keyed)

### Requirement: `aimost secret` sends a value from a file and prints none of it
`aimost secret put <login> --file <path>` SHALL read the value from the file, or from standard input with `--file -`.
A file that its group or others may read SHALL be refused, and the value SHALL never be an argument.
The command SHALL run `/secret put` as the role's *bot* in its direct message with the *edge account*, submit the value to the fill address, and print the id, the deadline and the fingerprint — never the value.

**The check after the fill.** The command SHALL then read `/secret status <id>` and compare its fill check with its own SHA-256 over the id and the value.
On a mismatch it SHALL call `/secret cancel <id>`, say that the handoff was filled by someone else, and exit non-zero.

`aimost secret status [<id>]` and `aimost secret cancel <id>` SHALL run the commands of the same name and print their answers.

Test: NEW — `tests/test_secrets.py` (Client), `tests/test_secrets_it.py` (Handoff.test_put_and_fill_on_the_server)

#### Scenario: a readable file
- **WHEN** a role runs `aimost secret put ann --file ./pw` and `./pw` has mode 0644
- **THEN** a refusal naming `chmod 600`; nothing sent
Test: NEW — `tests/test_secrets.py` (Client.test_readable_file_is_refused)

#### Scenario: someone filled it first
- **WHEN** the fill check `status` reports differs from the client's own, or `status` shows none
- **THEN** the client cancels the handoff, says so and exits 1
Test: NEW — `tests/test_secrets.py` (Client.test_fill_check_mismatch_cancels)
