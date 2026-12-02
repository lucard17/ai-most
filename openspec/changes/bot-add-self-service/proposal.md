# A person without a bot orders one from the chat — `/bot-add`

## Why

On 02.12 a colleague followed the published onboarding to get a first bot and dead-ended. Walk-through of their day
(mp-chat thread, 8 hours): asked in the channel — the edge refused the administrator's proxy request («a bot is
created only for the person who asks»); set up a personal connection exactly as instructed — the first
`aimost bot add` exited 2 with `no bot of the admin role`, because the request card is posted **from the applicant's
machine by the admin-role bot's token** (`aimost_admin/request.py`). The only way to pass was to hand that token to
the applicant — which erases the check that kept it: the request's origin is a field of the client's own connection
file (`OWNER=`). The person ended the day with no bot, waiting on one decision, while every status they learned came
from an LLM session relaying the thread.

The fixes of 01.12–02.12 (`admin-two-step-bot-create`, `new-bot`, `first-run-bootstrap`) repaired the execution, the
token hand-off and the machine first run — and each left the entry point untouched: every path assumed a machine that
already has a bot and an admin token. `first-run-bootstrap` even names bot creation out of scope because «the admin
relay flow already covers that» — that relay flow is the defect. The bridge advertises self-service for a person; a
person cannot get the first bot without an administrator acting by hand from someone's machine.

Two design flaws sit under it:

1. **Identity lives on the client.** The card says `asks <OWNER>`, read from `connections/<conn>.env`. The facts the
   server could vouch for — who typed the command, who pressed the button — arrive to the edge with a true user id
   and go unused by the request path.
2. **The path talks to the person through sessions.** Each step was relayed by an LLM turn. The questions on this
   path («is my request recorded?», «is the bot created?», «where is the key?») have fully determined answers and
   must not be paraphrased by a model.

## What changes

The request enters as an **edge slash command** `/bot-add`. A chat account is all the person has until the key.

```mermaid
sequenceDiagram
    participant P as Person (chat account only)
    participant M as Mattermost server
    participant E as Edge (code, no model)
    participant A as admin-log
    participant L as confirmer (l17)
    P->>M: /bot-add agent --channel review "code review help"
    M->>E: slash callback — UserID verified by the server
    E->>E: form check; name forced to p-agent (<login>-<role>); owner := caller, no argument
    E-->>P: ephemeral: request 4d9x… recorded, waiting for confirmation
    E->>A: confirmation card + buttons (signed with EDGE_ADMIN_SECRET)
    L->>M: ✅ press inside the window, same fingerprint
    M->>E: action callback — UserID verified by the server
    E->>E: execute: users → convert_to_bot → bots, team, channels; journal
    E->>P: DM: "@p-agent is created, you are its owner — the key: /bot-token p-agent"
    P->>M: /bot-token p-agent
    E-->>P: ephemeral token (owner check owns_bots; behavior unchanged)
    Note over E,P: every word the person sees on this path — accepted, refused, expired, created, status — is posted by code
```

- `/bot-add` is a registry command of kind `edge`, callable by a `person`; `aimost commands register` registers it
  like the others. Arguments: a role name (validated by the bot-name rule), repeated `--channel <public channel>`, a
  purpose text. Bare `/bot-add` → ephemeral help. `/bot-add status` → the caller's recorded requests and their
  states, read from the edge's journal — nobody has to ask a session «where is my request?».
- **No machine credential on the person's path:** no connection file, no admin token, no install — until `/bot-token`,
  which stays the only moment a secret reaches the person, and it reaches only them.
- The bot is named `<caller login>-<role>`; there is no `--owner` argument — owner and origin come from the same
  server-verified user id, so «a bot is created only for the person who asks» is enforced by construction instead of
  by a client-side field. `EDGE_ADMIN_ORIGINS`, confirmers, fingerprints and the window apply unchanged.
- `aimost bot add` stays what it is today for an explicitly named admin origin (proxy creation); its exit-2 message
  gains one line: a person without a bot uses `/bot-add`. The `hold`/`claim` channel is unchanged — it serves
  bot-sent requests, whose requester is a bot; a command-sent request is announced by the DM above.
- Sessions are nowhere between the person and the facts of their bot. The bridge does not even need to be running:
  the whole chain is edge ⇄ server.

## Out of scope

The machine-side first run (covered by `first-run-bootstrap`); private channels (the closed-channel hint stays);
Telegram as an entry for people without a Mattermost account; removing `_named` proxy creation for named admins.

## Impact

- Affected specs: `commands` (ADDED: the command and the code-only answers), `admin` (ADDED: command-formed origin,
  the creation notice to the owner).
- Affected code: `src/aimost/commands.py` (registry), `src/aimost/edgecmds.py` (handler), `src/aimost_admin/` (the
  request formed without a client card; notice on execution), `src/aimost/cli_bot.py` (exit-2 hint),
  `tests/test_commands.py`, `tests/test_admin.py`, `tests/integration/` (a real slash callback from a person with no
  bot, no bridge running).
- Live rollout: register the command on the mp chat, then the waiting applicant's request passes end to end; the
  onboarding doc (`docs/agents-start.md` §2 in the workspace harness) becomes the three commands of the diagram.
