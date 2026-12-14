# Tasks — props-prefix-mismatch

## 1. Red tests first
- [x] `tests/test_edge.py` (EdgeCards.test_a_request_under_another_prefix_is_named): a request with `aimost_card_request` to an edge with prefix `chat` is refused with both prefixes and `AIMOST_PROPS_PREFIX`, and is not marked served.
- [x] `tests/test_admin.py` (Refusals.test_an_admin_request_under_another_prefix_is_named): the same for `aimost_admin`.
- [x] `tests/test_commands.py` (Registry.test_agent_edge_is_for_bots_only): `/agent edge` answers a bot `edge <version> prefix <prefix>` and refuses a person.
- [x] `tests/test_cardreq.py` (CardRequest.test_a_refusal_is_the_edges_word): a `refused: <reason>` answer raises with "the edge refused: <reason>", the reason whole even past 200 characters; a failed command keeps "did not answer".
- [x] `tests/test_setup.py` (EdgeAccount.test_the_props_prefix_is_compared): ✓ on agreeing prefixes, ✗ with the fix on different ones, a warning on `Unknown subcommand`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k prefix -k agent_edge -k refusal_is` — the new cases fail on the current code.

## 2. The edge
- [x] `edgecards._serve` and the admin request check: the foreign key named before `serve_once`.
- [x] `edgecmds.py`: `/agent edge`, kind `edge`, open to `peer` only.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green.

## 3. The bridge
- [x] `cardreq._answer`: a refusal is "the edge refused: <reason>", uncut.
- [x] `cli_setup.check`: the props prefix line after the edge account line.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green; then on the disposable server (`tests/integration/up.sh`) a bridge with `AIMOST_PROPS_PREFIX=aimost` against an edge with `chat`: `aimost post --ask` prints the mismatch line and `aimost setup --check` prints the ✗.

## 4. Documents
- [x] `README.md` (Quick start, step 2): `AIMOST_PROPS_PREFIX` named next to the bot token — the value the server's edge uses, set where the bridge runs (a container's environment, or `<config>/props-prefix`), and `aimost setup --check` run in the same place.
- [x] `docs/admin-relay.md` (step 6): the mismatch is now named by the edge's refusal and by `aimost setup --check`.
- [x] `docs/commands.md`: `/agent edge`.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
