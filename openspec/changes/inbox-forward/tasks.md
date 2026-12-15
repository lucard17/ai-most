# Tasks — inbox-forward

## 1. Forwarding
- [x] `src/aimost/forward.py`: config, send with a timeout, size limit, attempts and the journal without text.
- [x] `Inbox.put` forwards a remote role's event; `Inbox.append` takes an `id` once; `aimost inbox put-json`; `Link.put` notes a refused forward.
- [x] `tests/test_forward.py`: success, timeout, failure, repeat, nothing local, other roles, every write point, a command line free of the event.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_forward` — fails while any group item is missing.

## 2. Documents
- [x] `docs/forwarding.md`: how to mark a role remote, the far side, failures and the journal.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
