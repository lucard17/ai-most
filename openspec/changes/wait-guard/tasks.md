# Tasks — wait-guard

## 1. Red tests first
- [x] `tests/test_waitguard.py`: the phrases (first person, owner, quotes and code, another role, inbox), the cards (open ask to the owner, answered, another addressee, live and spent confirmation), once per turn, the quiet cases, `last_assistant_message` without a transcript, unread inbox, no role.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_waitguard.py"` — red on the old code.

## 2. The guard
- [x] `src/aimost/waitguard.py`: the phrases, the last assistant text, the cards (ask records, confirmation marks), the once-per-turn mark, the message.
- [x] `src/aimost/hooks.py`: the `wait-guard` hook, in `HOOKS`; the Stop hook is silent where the bridge is not set up, for a subagent or no role, and when unread inbox events are handed at that Stop.
- [x] `hooks/hooks.json`: the Stop entry `wait-guard --harness claude`; `bin/aimost-hook`: the entry list and the marks-dir check.
- [x] Review fixes: the inbox-hook race (a cursor moved in the last 5 s skips), a role with no card way (no bot and no relay) and the owner sitting in the terminal are silent, the hint names `/ask` or the relay form, negated and third-person waits and an actor before the verb are handled, no inbox directory is created where the bridge is not set up.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_waitguard.py"` and the same with `-p "test_hooks.py"` — green.

## 3. Documents
- [x] `docs/authority.md`: the paragraph in "Where a question goes"; `docs/asks.md`: the guard beside the question rules.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary` — green.

## 4. The suite and the change gates
- [x] Run the whole offline suite and the OpenSpec shape and prose gates.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests` — green.
