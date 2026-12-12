# Tasks — bot-post-ttl

## 1. Red tests first
- [x] `tests/fakechat.py`: reactions (`POST /reactions`, `DELETE /users/{id}/posts/{id}/reactions/{emoji}`, `GET /posts/{id}/reactions`, `metadata.reactions` in a channel's posts), `GET /users/{id}/channels`, `scheme_admin` of a membership.
- [x] `tests/test_post_expiry.py` (Rules, Reactions, Never, Switches, Schedule): the term from `--expire`, a channel rule and `EDGE_POST_RULES_DEFAULT`; the countdown digits; ♾️ and 🗑️ and who counts; what is never deleted; `EDGE_POST_EXPIRE` and a channel off; the schedule on disk; `EDGE_POST_SCAN_DAYS`.
- [x] `tests/test_post_expiry.py` (ExpireCommand, Purge, PostFlags): `/post expire` rules, switch, dry run and pass and who may; `/post purge` card, press, refusals, list change, sweep of an unpressed card; `aimost post --kind/--expire`.
- [x] `tests/test_commands.py` (Registry.test_v1_commands): `post expire` and `post purge` registered as `edge`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -p "test_post_expiry.py"` — fails on main (no `postexpire`, no `postpurge`).

## 2. The post's kind and term
- [x] `cli_post.py`: `--kind`, `--expire`, their refusals; `post.py`: both props on every part of a post.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k PostFlags` — green.

## 3. The expiry pass
- [x] `src/aimost_admin/postexpire.py`: rules and the channel switch in `post-rules.json`, the scan, the countdown, ♾️ and 🗑️, the never-list, the report, the journal and log lines, the schedule and the clean-up after the switch goes off.
- [x] `executor.py`: the paths the pass may call (`GET /users/{id}/channels`, reactions, `DELETE /posts/{id}` for `post-expire`); the pass in `sweep_once`.
- [x] `edgecmds.py`: `/post expire rule|channel|rules|--dry-run|--now`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k Rules -k Reactions -k Never -k Switches -k Schedule -k ExpireCommand` — green.

## 4. The purge
- [x] `src/aimost_admin/postpurge.py`: who may, the list and its fingerprint, the card in the channel, the press (signature, own card, asker, window, nonce, fingerprint again), deletions with journal lines, the log line, the card deleted; the sweep deletes an unpressed card.
- [x] `executor.py`: the press of a `purge` card routed to it; `DELETE /posts/{id}` and reactions for `posts-purge`; a purge card a post of the edge that `/post delete` takes after its window.
- [x] `edgecmds.py`: `/post purge`.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -k Purge` — green.

## 4a. After the review (12.12)
- [x] `tests/test_post_expiry.py` (Rules, Never, Recheck, Reactions, ExpireCommand, PurgeChecks): red on the first version — a rule that reaches back, a term that deletes without an earlier ⏳, a channel the edge is not in, direct and group messages, a change after the scan, the replies in the journal, a failing channel, the page limit, one pass at a time, the report by DM, ♾️ over 🗑️, `EDGE_POST_TRASHERS` as ids, the purge's fingerprint with the threads, its read-again and its settings.
- [x] `postexpire.py`, `postpurge.py`, `edgecmds.py`: those changes.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests -p test_post_expiry.py` — green.

## 5. Over a real server
- [x] `tests/integration/edge-up.sh`: `EDGE_POST_EXPIRE=on`, `EDGE_POST_EXPIRE_EVERY_H=0`.
- [x] `tests/test_admin_it.py` (PostExpiry.test_the_pass_on_a_real_server, PostExpiry.test_purge_on_a_real_server), `tests/test_post.py` (Basics.test_kind_and_expire_go_into_the_props).
- Verify: `AIMOST_IT=1 python3 -m unittest tests.test_admin_it tests.test_post` — green; then `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green.

## 6. Documents
- [x] `docs/admin-relay.md`: the section "Bot posts that go by themselves" and `/post purge`; a pointer from the chat requests.
- [x] `docs/commands.md`: `/post expire` and `/post purge` in the table.
- [x] `docs/glossary.md`: *expiry pass*, *post kind*.
- [x] `README.md`: one line in the first run on bot posts that go by themselves.
- [x] `src/aimost/data/config/edge.env.example`, `src/aimost/edge.py` (settings list): the eight new settings with their defaults.
- [x] `docs/backlog.md`: the three ideas set aside (expiry after a merge, the flags with `--ask`/`--pin`/`--edit`, the bridge telling the edge).
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
