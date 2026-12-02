# Tasks — `/bot add`

## 1. The command exists
- [ ] Registry entry in `src/aimost/commands.py`: `/bot add`, kind `edge`, who `person`; help line; args spec
      (role name, purpose text). `/<command> help` lists it for a person.
- [ ] Handler `bot_add` in `src/aimost/edgecmds.py`: parse and validate (bot-name rule, name forced
      `<caller login>-<role>`, purpose required, length caps; no channel joined — membership is the owner's later
      step); bare call → help; any refusal → ephemeral text, no post created.
- [ ] Form the request in-process: build the same `REQ` props card the executor already accepts, origin = the
      callback's login, posted by the edge's bot to the admin log; ephemeral answer to the caller names the request id.
      Verify against `aimost_admin/executor.py` that `plan("bot-create", …, origin=<caller>)` passes with `*` origins
      unchanged (owner == origin by construction).
- Verify: `python3 -m unittest discover -s tests -t tests`; `tests/test_commands.py` (BotAdd): form matrix,
  login-prefix enforcement, owner-not-neighborable, help, origin passed to the executor.

## 2. The answers to the person are code
- [ ] On executed command-formed `bot-create`: DM from the edge's bot to the owner (create the DM channel, post:
      created · you are the owner · `/bot-token <name>` · one line how to add the bot to a channel (none was joined);
      no secret in the post); failure to DM is logged, not fatal.
- [ ] `/bot add status`: read the edge journal, list the caller's requests with state (recorded / confirmed /
      created / refused + reason), ephemeral.
- [ ] Refusal and expired-press branches already answer ephemerally (02.12) — confirm they reach the requester too,
      not only the log channel; add the requester DM line where missing.
- Verify: `tests/test_admin.py` — full chain recording → ✅ → execution → owner DM, with no bridge object constructed;
  a refused press leaves the person an ephemeral, journal keeps the refusal.

## 3. The dead end says what to do
- [ ] `src/aimost/cli_bot.py` / `aimost_admin/request.py` exit 2: one extra line — a person without a bot runs
      `/bot add …` in the chat; the admin path stays worded as today.
- Verify: unit asserts the hint; message change only.

## 4. The real server proves it
- [ ] Integration (disposable Mattermost): slash callback from the `colleague` account (no bot, no owner rights) →
      card in the admin log with the real asker → ✅ as `owner` → bot created, colleague is owner → owner DM arrives →
      `/bot-token` from the colleague returns a usable token; repeat as `test_edge_it`.
- [ ] The bridge never starts in that test (the code-only requirement).
- Verify: `tests/integration/up.sh` + the new case green; `test_edge_it` list updated.

## 5. Docs
- [ ] README: the person's three lines (order → key → later, connect the machine; adding the bot to a channel is the
      owner's own step); the admin flow paragraph points at `/bot add` for first bots.
- [ ] `docs/port-map.md` / decisions note: why origin moved from the client to the callback (D-entry).
- [ ] The deployment's onboarding doc (another repo) gets the three commands of the diagram as its first-bot
      section; announce before that edit ships; its owner expects ≥1 day notice (agreed).

## 6. Live rollout (each step on the maintainer's word)
- [ ] `aimost commands register` on a deployment's server creates `/bot add`; check `help` as a person.
- [ ] A real waiting applicant passes the chain end to end; every fact reaches them from code (status/DM), no
      relaying session posts anything new.
- [ ] Release with the next version; runtime update; the onboarding-doc owner gets ≥1 day notice before the new
      order is announced to people.
