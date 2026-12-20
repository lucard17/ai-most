# Tasks — peer-state

## 1. State commands in the peer guard (red first)

- [x] Write the failing tests first: `tests/test_hooks.py` (PeerGuard: a template of `<config>/peer-state` lets the state command pass while another command, a variable before or set earlier, a wrapper, a redirect outside scratch and a `confirm-deny` hit stay refused; a broken line is skipped and an unreadable file adds nothing) and `tests/test_setup.py` (GuardCheck: an unreadable `peer-state` is named).
- [x] `src/aimost/hooks.py`: `peer_state_templates`, `state_command`, the match in `read_only_reason` before the command list.
- [x] `src/aimost/firstrun.py`: `aimost setup --check` names an unreadable `<config>/peer-state`.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_hooks.PeerGuard tests.test_setup.GuardCheck -v` — the check must catch: a state command refused in a peer turn, a non-matching command or a variable before the command passing, a deny-list command passing on a template, an unreadable `peer-state` unnamed.

## 2. Documents

- [x] `docs/authority.md` §3 (the `peer-state` file and its rules), the peer guard's decision chart and §7 (the trusted settings files); `SECURITY.md` (the trusted owner files).

Verify: `python3 -m unittest tests.test_glossary tests.test_openspec_shape tests.test_prose_lines -v` — the check must catch: a term used without its link, a requirement without its test.

## 3. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — all green.
