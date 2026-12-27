# Tasks — no-self-hang

Order: `ask-mirror` is archived before this change (design D6).

## 1. Red tests first

- [x] `tests/test_hooks.py` (AskGuardNoBot; AskGuardAuto: the 600 s window, 18:12 allowed, 18:18 refused, a long turn): the relay card first, the mediator only without a relay and its peer-weight line, neither setting, the owner sitting, the label `cli`, a bot on another connection; the 13-minute docstring of the reused test.
- [x] `tests/test_hooks.py` (AskGuard): label `cli` with the owner sitting and not, the dialog and the card.
- [ ] `tests/test_dispatch.py` (CliPeerWake): an answer wakes an idle live `cli` session, not a closed one; another chat event wakes nobody; the owner's words in the thread of an open question wake it.
- [ ] `tests/test_hooks.py` (PeerGuard): text a tool typed and listed does not clear the peer mark.
- [x] Existing tests that assume `cli` without typing get the owner's typing: `tests/test_mirror.py` (MirrorWorld), `tests/test_hooks.py` (AskGuard: `test_passes`, `test_a_card_to_the_owner_is_refused_in_cli`, `test_the_card_refusal_names_the_mirror`, `test_global_mode_does_not_change_where_the_question_goes`); `tests/test_dispatch.py` (`test_chat_events_wake_nobody_in_cli`) loses its `answer`.
- [x] `tests/test_turn_origin.py` (TypedAuto): a marked text does not count (string content, text parts, input queued mid-turn, trailing whitespace); another hash, another session, more than 30 s away, a broken file — counts.
- [x] `tests/test_ask_cli.py` (Place, Contract.test_place): sits after recent typing, no session, invalid role, the line without `--json`.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_hooks.py"`, `-p "test_turn_origin.py"`, `-p "test_ask_cli.py"`, `-p "test_dispatch.py"` — red on the old code.

## 2. Code

- [x] `src/aimost/inbox.py`: the default `AIMOST_ASK_TERMINAL_S` 600; `src/aimost/turn_origin.py`: `typed-auto.jsonl` read (the writer trims it).
- [x] `src/aimost/hooks.py` (`ask_guard`): a role without a bot is decided by "sits" before its label; one lookup of the role's bot over admitting connections, also in `card_guard` and `src/aimost/mirror.py`; the refusal with the mediator, the relay card or neither.
- [x] `src/aimost/hooks.py` (`ask_guard`, `card_guard`): the label `cli` holds only where the owner sits.
- [x] `src/aimost/dispatch.py`: an unread `answer` wakes a live idle `cli` session; the Stop line of `src/aimost/hooks.py` and `inbox.mode_line` say so.
- [x] `src/aimost/cli_ask.py`: `place`.
- [ ] `src/aimost/dispatch.py`: the owner's words in the thread of an open question wake a `cli` session; `src/aimost/turn_origin.py`, `src/aimost/adapters/claude.py`: listed text is not the owner's for the peer guard.
- Verify: the four test files of group 1 — green.

## 3. Documents

- [x] `docs/authority.md`: the window, the label `cli`, a role without a bot, typing marks; `docs/asks.md`: `aimost ask place` and the label `cli`; `docs/adapters.md`, `docs/trace.md`: what wakes a `cli` session; the connection settings document: `ASK_RELAY_ROLE_<role>`.
- Verify: `grep -q 'ask place' docs/asks.md && grep -q 'typed-auto' docs/authority.md && AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` — green.

## 4. Live check in a container

- [ ] On a role in a container after the update: a terminal question with nobody at the terminal is refused with the chat way, and the dispatcher's owner notice reports a silent role with unread events.
- Verify: the refusal text and the notice post, named in the PR with their times.

## 5. The suite and the change gates

- [x] Run the whole offline suite and the OpenSpec shape and prose gates.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests` — green; `-p "test_openspec_shape.py"` and `-p "test_prose_lines.py"` — green.
