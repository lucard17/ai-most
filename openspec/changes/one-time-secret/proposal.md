# One value, one person, once: `/secret`

## In plain words

Today a role that must give a person a password has one way: a post.
The value then stays in the history of the channel or the direct message, and one wrong flag puts it into a thread that many people read.
After this change the role's *[bot](../../../docs/glossary.md#bot)* hands the value to the *[edge](../../../docs/glossary.md#edge)*, which holds it in memory for one named person; the person types `/secret take <id>` and sees the value once, in an answer only they see.
No post ever holds the value.
Example: a role runs `aimost secret put ann --file ./db.pw` → Ann gets a direct message from the *[edge account](../../../docs/glossary.md#edge-account)* "a one-time value from @ops-devops: `/secret take k7x2m9qa` before 16:45" → Ann types it and sees the password → `aimost secret status k7x2m9qa` says "taken by @ann at 16:32".

## Why

A *bot*'s token already travels this way: the *edge* holds it once for the *bot* that asked, and a command answer, never a post, carries it.
A person has no such path, so roles give people credentials as posts, and a post's text lives in the server's database and in every client that loaded it.
A slip — a value posted to the wrong place — can only be fixed by changing the credential at its source.

## What changes

- A *[secret handoff](../../../docs/glossary.md#secret-handoff)*: a value the *edge* holds in memory for one named person, at most `EDGE_SECRET_TTL_MIN` minutes (15 by default), given once and then erased.
- `/secret put <login>` opens a handoff; it is open only to the *bots* named in `EDGE_SECRET_SENDERS`, by default none.
  The value then travels to the *edge* as an interactive dialog submission, not in a command's text: the server writes a command's text into its audit log, and a dialog submission into no log (design, D1).
- `/secret take <id>` gives the value to the person the handoff names, as the server attests the caller, in the command's ephemeral answer; nobody presses ✅.
- `/secret status [<id>]` and `/secret cancel <id>` for the sending *bot* and its *[bot owner](../../../docs/glossary.md#bot-owner)*: states only — opened, filled, taken by whom and when, expired, cancelled, lost.
- A *[journal](../../../docs/glossary.md#journal)* line for every step: who, to whom, when, and a 12-character fingerprint of the value keyed with an *edge* key (`EDGE_SECRET_HASH_KEY`), so a short password cannot be guessed from it; never the value.
- The client: `aimost secret put <login> --file <path>` reads the value from a file only its user can read and prints none of it; `aimost secret status` and `aimost secret cancel`.
- `aimost post` refuses a text that looks like a credential, on every connection, and names `aimost secret put` as the way.

## Impact

- Affected specs: a new `secrets` capability (the handoff on the *edge*, the client); `commands` (the `/secret` registry entry); `text` (the credential check of `aimost post`).
- Affected code: `src/aimost/secrets.py` (new: the handoff store, its sweep, the journal), `src/aimost/edgecmds.py` and `src/aimost/edge.py` (the `/secret` handler and the fill path), `src/aimost/commands.py` (the registry entry), `src/aimost/cli_secret.py` (new: `aimost secret`), `src/aimost/textcheck.py` (the credential check), `src/aimost/data/config/edge.env.example`.
- Affected tests: `tests/test_secrets.py`, `tests/test_secrets_it.py` (new), `tests/test_textcheck.py`, `tests/test_post.py`, `tests/test_commands.py`.
- Affected docs: `docs/secrets.md` (new), `docs/commands.md`, `docs/admin-relay.md` (the settings), `README.md`.
- Deployment: the *edge* of a server is updated and `/secret` registered; nothing changes until `EDGE_SECRET_SENDERS` names a *bot*.

## Out of scope

- Values for *bots*: a *bot*'s token keeps its own path (`aimost bot add --wait`).
- Where the value comes from and where its lasting copy lives: the sender's vault, not the *edge*.
