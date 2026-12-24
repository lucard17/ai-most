# A file without text that would post an empty message is refused — `post-file-refusal`

## Why

`aimost post --file notes.txt` without text posted a message with empty text and the file as an attachment, and printed the usual `posted (…)`.
platform-support hit it on 24.12: four posts went into the thread of a deal empty, with a `/tmp/*.txt` attached; l17's word: only what is right, otherwise escalate.
A `.md` file without text is the post's text; any other file without text silently became an attachment with an empty post.

## What changes

- `aimost post` refuses (exit code 2) a `--file` without text that is not a single `.md` document and carries no `--attach`: the hint names the file and the ways — a single `.md` document as the post's text, the text through `-` (stdin), or `--attach` for an attachment with no text on purpose.
- `aimost post --help` (the `cli_post` docstring) and the inbox hint (`hooks` `head`) name the rule.
- Out of scope: `Poster.send` called from code (the CLI is the command surface), and the `.md` document and `--attach` behaviour (unchanged).

## Impact

- Affected specs: `text` (one requirement modified).
- Affected code: `src/aimost/cli_post.py`, `src/aimost/hooks.py` (the inbox hint).
- Affected tests: `tests/test_post.py` (`Offline.test_a_file_without_text_that_would_post_an_empty_message_is_refused`, `Files.test_a_text_file_without_text_is_refused_not_posted_empty`).
- Documents: none — the rule lives in the `text` spec and the command's `--help`.
- Deployment: none (*[bridge](../../../docs/glossary.md#bridge)* only; no *[edge](../../../docs/glossary.md#edge)* change).
