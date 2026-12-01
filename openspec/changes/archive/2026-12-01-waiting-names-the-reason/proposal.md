# The ✋ notice names the reason the bridge itself knows

## Why

The waiting notice (`waiting_notify`, status spec) wrote "✋ … is waiting for permission — `<what>`", where `what` is
the last tool call found in the session's transcript. A session whose turn came from another session's message — or
one that stopped right after asking the owner something — is usually waiting for that message to be approved/handled
or for the answer, and the transcript's last command is whatever ran before: the notice pointed at an innocent
command ("Bash: check the schedule…") and the owner looked for the problem in the wrong place (maintainer's bot on
macOS, 01.12; the transcript's word can also mis-report inside Claude Code itself).

## What changes

The reason is taken from what the **bridge itself holds**, most specific first:

1. an unconsumed `aimost confirm` record of the role within its TTL — the session waits for **the owner's approval of
   that action** (the notice names the action, not the last command);
2. the session's current turn was started by another session's message or a wake-up for the inbox — the notice says it
   **waits on a message from another session** (naming the sender when the transcript says it);
3. only then the CLI's own report: with `permission` in it — "permission" and the transcript's last tool call as a
   detail; otherwise the report's text;
4. fallback unchanged: "a person".

The hint line follows the reason (the confirmation's buttons live in the chat; the message waits in the session's
inbox). When the bridge holds nothing more specific the notice reads as before.

## Out of scope

- The bot's custom status text (`status_of`) still uses the CLI's `waitingFor` — extending it needs the same reads on
  every status sync; not paid for.
- Changing when a session counts as waiting (only the wording of the notice changes).
