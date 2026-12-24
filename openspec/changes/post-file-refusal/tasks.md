# Tasks — post-file-refusal

## 1. The refusal (red first)

- [x] Write failing tests first: `tests/test_post.py` (`Offline.test_a_file_without_text_that_would_post_an_empty_message_is_refused`: exit 2, the file named, `.md`, `-`, `--attach` in the hint; a single `.md`, `--attach`, text beside the file and stdin still pass; two files without text refused; `Files.test_a_text_file_without_text_is_refused_not_posted_empty`).
- [x] `src/aimost/cli_post.py`: refuse before anything is posted; the docstring names the rule.
- [x] `src/aimost/hooks.py`: the inbox hint sends a document as `aimost post --file <doc>.md` and an attachment as `aimost post --attach --file <path>`.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k empty_message_is_refused -v` — an empty-text attachment post through `--file x.txt`, or a refusal that also blocks `.md`/`--attach`/text, fails the run.

## 2. The spec delta

- [x] `openspec/changes/post-file-refusal/specs/text/spec.md`: the document requirement adds the refusal and its scenario.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k OpenspecShape -k Glossary -k FirstUse -k Italics -k ProseLines -v`

## 3. Documents

- [x] none: the rule lives in the `text` spec; `aimost post --help` (`src/aimost/cli_post.py`) carries it for the session.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k ProseLines -v`

## 4. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
