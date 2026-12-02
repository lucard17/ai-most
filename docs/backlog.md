# Backlog — deferred ideas

One dated line per idea. An idea becomes a change only through its own proposal; rejected ideas are not kept here
(git and the openspec archives remember them).

- 2026-12-02 — `/bot enable`, `/bot remove`: the existing executor actions (`bot-enable`/`bot-delete`) behind the
  `/bot add` entry point once it ships — next change, `bot-lifecycle-commands`.
- 2026-12-02 — setup after creation as its own commands (`bot-setup-commands`): the reversible parameters of an
  existing bot, channels first, filling in from what first-bot owners actually ask for (the name prefix claim left
  this line 02.12 — it became the `bot-prefix-claim` change).
- 2026-12-02 — a personal-access-token surface to drive `/bot add` from a plugin (ordering from a CLI as the person
  themselves) — set aside while the chat command needs no credential at all; revisit only on a shown need.
