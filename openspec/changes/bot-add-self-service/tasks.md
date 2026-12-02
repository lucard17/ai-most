# Tasks — `/bot add`

## 1. The command exists
- [x] Registry entry: `/bot add`, kind `edge`, who `person`; help line; args spec (role name, purpose text).
      `/<command> help` lists it for a person. (Landed in `src/aimost/edgecmds.py` beside the other built-in edge
      commands, not in `commands.py` — that file is the registry mechanism; `/bot` is a trigger with the `add`
      subcommand, so `bot-lifecycle-commands` can join the same trigger later.)
- [x] Handler `bot_add` in `src/aimost/edgecmds.py`: parse and validate (bot-name rule, name forced
      `<caller login>-<role>`, purpose required, length caps; no channel joined — membership is the owner's later
      step); bare call → help; any refusal → ephemeral text, no post created. Without the admin plugin enabled the
      command says so ephemerally and nothing is created.
- [x] Form the request in-process: `Admin.command_request` builds the same `REQ` props card the executor already
      accepts, origin = the callback's login, posted by the edge's bot to the admin log; the ephemeral answer names
      the request id. `plan("bot-create", …, origin=<caller>)` passes with `*` origins unchanged (owner == origin
      by construction) — `command()` now shares its dry run with `_ask`, checks untouched for the relayed path.
- Verify: `python3 -m unittest discover -s tests -t tests`; `tests/test_commands.py` (BotAdd): form matrix,
  login-prefix enforcement, owner-not-neighborable, help, origin passed to the executor.

## 2. The answers to the person are code
- [x] On executed command-formed `bot-create`: DM from the edge's bot to the owner (create the DM channel, post:
      created · you are the owner · `/bot-token <name>` · one line how to add the bot to a channel (none was joined);
      no secret in the post); failure to DM is logged, not fatal.
- [x] `/bot add status`: read the edge journal, list the caller's requests with state (recorded / confirmed /
      created / refused + reason), ephemeral.
- [x] Refusal and expired-press branches already answer ephemerally (02.12) to whoever pressed; the person who
      ordered learns the state from `/bot add status` (the refusal reason rides along) — no DM to the requester is
      added for these: an expired window means the confirmer did not act, and a press refusal addresses the presser.
      The hold path is skipped for command-formed creates (`no_hold`): the DM says `/bot-token`.
- Verify: `tests/test_admin.py` — full chain recording → ✅ → execution → owner DM, with no bridge object constructed;
  a refused press leaves the person an ephemeral, journal keeps the refusal.

## 3. The dead end says what to do
- [x] `src/aimost/cli_bot.py` / `aimost_admin/request.py` exit 2: one extra line — a person without a bot runs
      `/bot add …` in the chat; the admin path stays worded as today.
- Verify: unit asserts the hint; message change only.

## 4. The real server proves it
- [x] Integration (disposable Mattermost): slash callback from the `colleague` account (no bot, no owner rights) →
      card in the admin log with the real asker → ✅ as `owner` → bot created, colleague is owner → owner DM arrives →
      `/bot-token` from the colleague returns a usable token; repeat as `test_edge_it`.
- [x] The bridge never starts in that test (the code-only requirement). The stand's edge.env gains
      `EDGE_ADMIN_ORIGINS=bot-create=*` — what a deployment must set to open ordering to people.
- Verify: `tests/integration/up.sh` + the new case green; `test_edge_it` list updated.

## 5. Docs
- [x] README: the person's three lines (order → key → later, connect the machine; adding the bot to a channel is the
      owner's own step); the admin flow paragraph points at `/bot add` for first bots.
- [x] decisions note: why origin moved from the client to the callback (D19).
- [ ] The deployment's onboarding doc (another repo) gets the three commands of the diagram as its first-bot
      section; announce before that edit ships; its owner expects ≥1 day notice (agreed).

## 6. Live rollout (each step on the maintainer's word)
- [ ] `aimost commands register` on a deployment's server creates `/bot add`; check `help` as a person.
- [ ] A real waiting applicant passes the chain end to end; every fact reaches them from code (status/DM), no
      relaying session posts anything new.
- [ ] Release with the next version; runtime update; the onboarding-doc owner gets ≥1 day notice before the new
      order is announced to people.
