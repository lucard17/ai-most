# A person claims a short bot prefix for their bot names — `/bot prefix`

Depends on `bot-add-self-service` (merged as a spec, PR #74): this change modifies the name its `/bot add` gives, so
it lands after that one's code and close-out.

## Why

`/bot add` names the bot `<caller login>-<role>`. With a login like `maximilianstechnician` the bot posts as
`@maximilianstechnician-review` — a handle nobody wants to type or read, and the person learns this only after the
order was confirmed. On 02.12 the naming was agreed with the maintainer: the login is the default, never a sentence —
a person may claim a short [bot prefix](../../../docs/glossary.md#bot-prefix) (`ep`) once, and from then on the bots
they order are named `<prefix>-<role>`.

The claim is an identity act, not a setting: it is confirmed by an administrator exactly like a [bot order](../archive/2026-12-03-bot-add-self-service/proposal.md)
is, it is bound in the [edge](../../../docs/glossary.md#edge)'s [journal](../../../docs/glossary.md#journal), and while
it is held the prefix belongs to one person — Mattermost usernames are global, so two people cannot share `ep`.

## What changes

- `/bot prefix <short>` — an `edge` command a [person](../../../docs/glossary.md#person) may call; its only argument
  is the short token, checked to be a legal first segment of a bot name. A valid call forms the usual admin
  [request card](../../../docs/glossary.md#request-card) (same origins, [confirmer](../../../docs/glossary.md#confirmer)
  set and window as a `bot-create`), names the caller as the claimant from the callback's user id, and answers
  ephemerally that the request is recorded; `/bot prefix` alone is the help line and `/bot prefix status` lists the
  caller's claims with states (recorded, confirmed, claimed, refused) from the journal.
- A claimed bot prefix is what `/bot add` uses instead of the login: the bot is named
  `<prefix>-<role>`, where the prefix is the caller's latest confirmed claim still held; with no claim, the name
  stays `<caller login>-<role>`. The effective name is echoed in the recording answer, so the person sees it before
  the confirmation, not after.
- A bot prefix is **held** for its last confirmed claimant while that person owns any bot whose name begins with
  `<prefix>-`; while held it cannot be claimed by anyone else, and once no such bot is alive it is free again — for
  anybody, including the old holder. The reservation is derived from the journal and the bots, not from a lease.
- A claim only ever shapes future names. Renaming a live bot is impossible in Mattermost by design, and this change
  adds no rename path: a person changing their prefix claims a new one, orders
  the bots under it, moves their channels and keys, and removes the old bots. A prefix freed this way is not reissued
  while the previous holder still has a live bot carrying it.
- Everything the person sees on this path is posted by code, as on the `/bot add` path.

## Out of scope

- Channels of an existing bot and any lifecycle action on it — setup and lifecycle are named in `docs/backlog.md`.
- Releasing a prefix explicitly: while no live bot carries it the prefix is free by rule, and a claim with no bots is
  worth nothing to anyone, so no release command exists.

## Impact

`commands` (the `/bot prefix` subcommands; the name rule of `/bot add` uses a claimed bot prefix when held), `admin`
(a new request kind over the existing card flow; the journal gains claim records). Glossary gains the term
**bot prefix**. Tests: claim
flow and holding rule in `tests/test_commands.py`, the no-bridge chain in `tests/test_admin.py`, a real callback with
two people racing for one prefix in `tests/integration/`.
