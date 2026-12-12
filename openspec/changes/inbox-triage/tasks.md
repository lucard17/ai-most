# Tasks — inbox-triage (prototype)

## 1. The wake gate
- [x] `dispatch.WAKE_GATES`, `_gate_verdict`; `_one` asks it after the wake floor; `plugins.Registrar.wake_gate`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -p test_triage.py` — green.

## 2. The plugin
- [x] `src/aimost_triage/`: rules, Jev over urllib, the stub, the batch, `aimost inbox triage` commands.
- [x] `tools/triage-demo`: twenty synthetic events, the rules and the decisions.
- Verify: `tools/triage-demo --stub` — prints the rules, the table and the wakes.

## 3. After the owner's word
- [ ] Spec deltas (`delivery`, `extensions`), answers to the open questions folded in.
- [ ] One run with a key on the synthetic events, numbers into the proposal.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green.

## 4. Documents
- [ ] `docs/commands.md` (`aimost inbox triage`), README's plugin list, a privacy note for the plugin.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
