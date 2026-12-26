# Tasks — dialog-db

## 1. Red tests first

- [x] `tests/test_dialogs.py` (Record): an incoming event opens a dialog, a message stored once with and without a post id, reminders and peer puts not recorded, an edit updating the text, a broken database costs nothing and is named once, redaction and the 4000-character cut, the title.
- [x] `tests/test_post.py` (Why): a new channel thread needs a reason, a foreign channel thread needs it once and stores it, direct and group messages need none, a reply in a known thread and the turn's thread need none, edit/cancel/conclude/pin need none, the relay decided on its resolved target, a multi-line or long reason refused, the structural rule with the database off.
- [x] `tests/test_cli_dialog.py` (Ls, Show, Search, Log, Close, Whose, Backfill): the scenarios of the `dialogs` delta.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_*dialog*.py"` and `-p "test_post.py"` — red on the old code (no `dialogs` module, no `--why`).

## 2. The database and its writers

- [x] `src/aimost/dialogs.py`: schema and `user_version`, WAL and busy timeout, mode 0600, `record_in`, `record_out`, `has_dialog`, `close`, queries for ls/show/search/log, FTS5 with the `LIKE` fallback, the once-an-hour failure line, `AIMOST_DIALOGS=0`.
- [x] `src/aimost/inbox.py`: write a thread event on append; `src/aimost/post.py`, `src/aimost/cli_post.py`: `--why`, the refusal before any POST, the `src` mark on the link's, waiting and confirmation puts, write after the post.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_dialogs.py"` and `-p "test_post.py"` — green.

## 3. The command

- [x] `src/aimost/cli_dialog.py` (`ls`, `show`, `search`, `log`, `close`, `backfill`, `--json`, `--role`/`--all-roles` only outside a role session); `src/aimost/cli.py` registers it.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests -p "test_cli_dialog.py"` — green.

## 4. Documents

- [x] `docs/dialogs.md`: what is recorded, the reason rule with examples, the command and its JSON, backfill, the loader's cursor, `AIMOST_DIALOGS`.
- [x] `README.md`: a line and the link; `aimost post --help`: `--why`.
- [ ] At archive: the glossary's "Defined in" of *dialog database* moves to `openspec/specs/dialogs/spec.md`.
- Verify: `test -f docs/dialogs.md && grep -q 'docs/dialogs.md' README.md && AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -p "test_glossary.py"` — green.

## 5. The suite and the change gates

- [x] Run the whole offline suite and the OpenSpec shape and prose gates.
- Verify: `AIMOST_IT=0 PYTHONPATH=src python3 -m unittest discover -s tests -t tests` — green; `-p "test_openspec_shape.py"` — green.
