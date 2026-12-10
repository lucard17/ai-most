# Tasks — peer-turn-hints

## 1. Red tests first
- [x] `tests/test_hooks.py` (InboxHook): in a turn the owner started, the mid-turn line says the post waits for a turn of its own; in a turn a wake started, the line says the post comes at the end of this turn and the post is handed at its Stop.
- [x] `tests/test_hooks.py` (PeerGuard): `aimost post … ; mytool x` in a peer turn is refused with a reason that names `mytool` and says that `aimost post` passes on its own.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_hooks -v` — the new tests fail on main.

## 2. The hooks
- [x] `inbox_hook`: the mid-turn note reads the turn's origin (the transcript for Claude Code, the turn label for Codex) and picks its text; an unknown origin keeps the owner's text.
- [x] `peer_guard`: the refusal of a shell command names the refused command and adds the hint about the reading commands of the chain.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; the check must catch a note that promises "after this turn" in a wake turn, and a refusal that does not name the refused command.

## 3. Documents
- [x] `docs/authority.md` section 2 (the line a turn gets about peers' posts) and section 3 (what a refusal names and that a reply passes on its own).
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
