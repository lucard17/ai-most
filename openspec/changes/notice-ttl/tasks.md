# Tasks — notice-ttl

## 1. Red tests first

- [x] `tests/noticeworld.py`: a fake chat with one connection, the owner, the role's bot and the relay bot, wired to `mattermost.api`.
- [x] `tests/test_notices.py` (First, Ttl, Closing): one post per key, the same text not patched again, an edit in place, the relay signature, no bot raises and writes nothing, keys and prefix close, state file 0600; the positive-hours term defaulting to 24, expiration by the clock, a fresh post after the term, a failed delete retried after the pause, 404 forgotten, a renamed bot deleting by user id.
- [x] `tests/test_activity.py` (WaitingNotice): one post per wait, edited at the repeat, deleted when the wait ends, a fresh post after the term, `WAIT_NOTIFY_AS` posting through the named bot; the integration waiting tests updated for the one-post notice.
- [x] `tests/test_dispatch.py` (`FakeNotices` in `DispatchTest`, NoWakeNotice, RegistryNotice, updated owner-message expectations): nobody to wake edited by a new batch and deleted by its term, the notice gone when the inbox is read; an unreadable registry one post edited on a content change and closed when it loads, not re-posted after its term; unknown-field notices per role closing with the entry; alert, ambiguous, gone and reminder notices keyed and closed.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_notices.py"` and the new tests of `test_activity.py` and `test_dispatch.py` — red on the old code (no `notices` module, waiting sends a new DM per repeat, dispatch cannot edit a post).

## 2. Notices module and the wiring

- [x] `src/aimost/notices.py`: `tell`, `close`, `close_prefix`, `keys`, `sweep`, `ttl_s`, state file under the state directory (0600, file lock, atomic replace), the posting bot and relay signature, the user-id fallback for a renamed bot, the retry pause, API errors logged.
- [x] `src/aimost/activity.py`: `waiting_notify` tells `waiting:<session>`, closes sessions no longer waiting and sweeps.
- [x] `src/aimost/dispatch.py`: `_dm_owner` and `_alert_owner` tell notices; registry unreadable and unknown-field notices; orphan (`nobody:<role>`), gone, ambiguous and streak alerts (one post per role and kind); closing on a successful wake, a live session, an empty inbox or a readable registry; the pass sweep.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_notices.py"` and `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_dispatch.py"` — green.

## 3. Documents

- [x] `docs/notices.md`: what an owner notice is, which messages are notices, one post and edit, the term `AIMOST_NOTICE_TTL_H`, closing, what is not covered.
- [x] `docs/glossary.md`: the *owner notice* entry; `README.md`: a line and the link to `docs/notices.md`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` — green; `python3 bin/reformat-prose --check docs/notices.md openspec/changes/notice-ttl` if supported (or its check mode).

## 4. The suite and the change gates

- [x] Run the whole offline suite and the OpenSpec shape and prose gates after the documents.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — green; `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_openspec_shape.py"` — green.
