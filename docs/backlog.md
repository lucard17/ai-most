# Backlog — deferred ideas

One dated line per idea. An idea becomes a change only through its own proposal; rejected ideas are not kept here
(git and the openspec archives remember them).

- 2026-12-02 — `/bot enable`, `/bot remove`: the existing executor actions (`bot-enable`/`bot-delete`) behind the
  `/bot add` entry point once it ships — next change, `bot-lifecycle-commands`.
- 2026-12-02 — setup after creation as its own commands (`bot-setup-commands`): starting with a claimed short name
  prefix (`/bot prefix <short>`, confirmed like a bot order, bound in the edge journal) so `<longlogin>-agent` can
  become `<short>-agent`; the rest fills in from what first-bot owners actually ask for.
- 2026-12-02 — a personal-access-token surface to drive `/bot add` from a plugin (ordering from a CLI as the person
  themselves) — set aside while the chat command needs no credential at all; revisit only on a shown need.
