# Tasks

- [ ] Registry: `/bot prefix <short>` and `/bot prefix status` in `src/aimost/commands.py`; handler `bot_prefix` in
      `src/aimost/edgecmds.py`; the in-process request card names the claimant from the callback; journal records
      claim states (recorded, confirmed, claimed, refused).
- [ ] Name resolution in `bot_add`: the caller's latest confirmed claim wins over the login; the recording answer
      echoes the full name; `/bot add status` keeps listing requests (claims are visible via `/bot prefix status`).
- [ ] Holding rule: held while the claimant owns a live bot named `<prefix>-…`; refuse a foreign claim before any
      card; a freed prefix claimable by anyone; no rename path added anywhere.
- [ ] Tests: BotPrefix (claim flow, foreign claim, freed prefix, name resolution, rebranding); the no-bridge chain
      in `tests/test_admin.py`; integration with a real slash callback and two people racing for one prefix.
- [ ] Docs: README two lines under the bot section; `docs/glossary.md` gains the term `bot prefix`; the
      `bot-setup-commands` line in `docs/backlog.md` no longer names the prefix claim.
- [ ] Rollout: `aimost commands register` on the deployed server; the maintainer claims one prefix and orders a bot
      under it as a live check. Announced together with `/bot add` (the chat-steward notice rule stands).
