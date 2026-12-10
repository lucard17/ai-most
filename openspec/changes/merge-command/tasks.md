# Tasks — merge-command

## 0. Probe (before any code)
- [x] On the disposable stand: whether a slash command typed in a thread carries the thread's `root_id` to the edge; if not, `<role>` is required everywhere and the proposal says so.
  Settled without a new run: the server forwards `root_id` with a slash command (`tests/test_edge_it.py` `test_session_command_becomes_a_signed_post`), and the web client fills it for a command typed in a thread.
- Verify: `AIMOST_IT=1 python3 -m unittest tests.test_edge_it -k merge -v` — the probe records what the server sends.

## 1. The command and the mark (red first)
- [x] `tests/test_commands.py` (Merge): the forms of `<ref>`, the role from the thread, the usage without a role outside a thread.
- [x] `tests/test_link.py` (MergeCommand): the owner allows one merge (one mark, one event); a colleague, a merged or closed merge request and an old command post are refused in the thread with nothing written; an old `/merge` gets no "still needed?"
  buttons.
- [x] `tests/test_commands.py` (Merge): the post goes to the thread's bot, not to the caller's freshest bot; a confirmer without bots of their own is not answered "You have no bots".
- [x] `commands.py`: `/merge` as a `bridge` command; the edge addresses its post to the named role's bot, or to the bot of the thread's root (never the caller's freshest bot), and answers the usage at once for a malformed ref or no role outside a thread.
- [x] `link.py`: the `bridge` handler checks the caller's right and that the merge request is open, writes the mark and the event, refuses in the post's thread; a `/merge` older than 15 minutes is refused without the "still needed?"
  buttons.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_commands tests.test_link` — the check must catch a mark written for a colleague's `/merge` and two events for one command post.

## 2. The guard (red first)
- [x] `tests/test_confirm.py` (MergeCommand): `verify` takes the command post as the record; a widened mark, a post by another author and an old post are not attested.
- [x] `tests/test_hooks.py` (ConfirmGuard): the merge passes once; a command under the mark is refused (already true of a mark without `commands` — the test pins it); the guard's hint for a merge names `/merge`.
- [x] `confirm.py`: `verify` for a record that is a `/merge` command post; `hooks.py`: the hint.
- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests --top-level-directory tests` — green.

## 3. Documents
- [x] `docs/authority.md` §4: `/merge` as the owner's typed confirmation of one merge, what it covers and what not.
- [x] `docs/commands.md` (or the command list the project keeps): `/merge`.
- Verify: `AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
