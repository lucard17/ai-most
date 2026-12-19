# Tasks — peer-guard-grant

## 1. The grant in the peer guard (red first)

- [x] Write the failing tests first: `tests/test_hooks.py` (PeerGuard: a grant lets a refused command pass, while another command of the turn and a file write stay refused, and a read-only command asks no grant; a grant does not lift `confirm-deny`; a grant that raises is no grant and the next one is asked).
- [x] `src/aimost/hooks.py` `peer_guard`: refuse a command matching `confirm-deny`, ask `confirm.GRANTS` for a command the read-only list refuses, keep the confirmation path.

Verify: `python3 -m unittest tests.test_hooks.PeerGuard -v` — the check must catch: a peer turn where no grant can pass, a deny-list command passed by a grant or a confirmation, a grant asked for a read-only command or a file write.

## 2. Documents

- [x] `docs/authority.md` §3 and the peer guard's decision chart: the grant, the deny list in a peer turn.

Verify: `python3 -m unittest tests.test_glossary tests.test_openspec_shape tests.test_prose_lines -v` — the check must catch: a term used without its link, a requirement without its test.

## 3. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — all green.
