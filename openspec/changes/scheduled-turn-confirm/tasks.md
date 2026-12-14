# Tasks — scheduled-turn-confirm

## 1. A scheduled turn needs a button (red first)
- [x] `tests/test_turn_origin.py`, `tests/test_adapters.py`, `tests/test_hooks.py` (ConfirmGuard, PeerGuard, Trace): a transcript with the live shape of a scheduled record — the turn is `scheduled`, a deploy is refused without a confirmation and passes once with one, `confirm-deny` holds, the owner's next turn is the owner's, the turn is not read-only, a peer's post comes at its end.
- [x] `turn_origin.py`: a record with `turnOrigin: scheduled` starts a turn of kind `scheduled`.
- [x] `adapters/claude.py`: `turn_origin` answers `scheduled`; `hooks.py`: `ORIGINS`, the confirmation guard asks after a pattern matched and refuses in a scheduled turn, the delivery hook counts a scheduled turn as not the owner's.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k scheduled` — the new tests fail on main.

## 2. A confirmation lives its own life (red first)
- [x] `tests/test_confirm.py` (Life, RequestAttested), `tests/test_confirm_spec.py`, `tests/test_edge.py`, `tests/test_link.py`, `tests/test_hooks.py`: an hour passes after 20 minutes, the default does not; the setting and its bad values; `--ttl` and `ttl` refused when not a life; a mark given a longer life is not attested; an edge that ignores the life; the card closes at the end of its own life.
- [x] `confirm.py`: `ttl_s`, `life_of`, `expired`, the rule line and the card with the life, the life in the record and the mark, every check of age on the confirmation's own life; `merge_ttl_s` capped by `ttl_s`.
- [x] `confirm_spec.py`: the field `ttl`; `cli_confirm.py`: `--ttl`, `--timeout` defaulting to the life; `edgecards.py`: `life_s` in the request; `activity.py`: the pending confirmation's own life.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green.

## 3. Documents
- [x] `docs/authority.md`: a scheduled turn in section 4; the life of a confirmation, `AIMOST_CONFIRM_TTL_S`, `--ttl`, an older edge, `EDGE_CARD_KEEP_MIN` against a longer life.
- [x] `docs/commands.md`, `docs/admin-relay.md`: the life of a `/merge` and of a ✅ named as the setting.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
