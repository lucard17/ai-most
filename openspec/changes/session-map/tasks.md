# Tasks — session-map

## 1. Red tests first
- [ ] `tests/test_adapters.py` (Find): a closed role is found from the map with no other transcript opened; a map entry for a renamed or deleted session falls back to the lookup among all transcripts; a session renamed to the role after the entry's time wins over the entry.
- [ ] `tests/test_hooks.py`: a hook run of a session with a role writes its entry once; a second run with the same id and directory writes nothing; a session with no role writes nothing.
- [ ] `tests/test_dispatch.py`: a pass over several roles with no valid entry looks among all transcripts at most once per role, not once per inbox.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_adapters tests.test_hooks tests.test_dispatch` — the new tests fail on main.

## 2. The map
- [ ] `claude_store.py`: the map (read, write atomically, a corrupt file read as empty and rewritten), and the lookup that tries it first.
- [ ] `hooks.py`: the entry written on a hook run, through `claude_store`; a failed write never fails the hook.
- [ ] `connections.py`: the directory of a role from the same lookup.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green; the check must catch a renamed-away session taken from the map.

## 3. Documents
- [ ] `docs/adapters.md`: what `find` reads first, and when it falls back to all transcripts.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
