## MODIFIED Requirements

### Requirement: A document goes as post text
A `.md` file without post text SHALL be sent as the post text without an attachment (a long one — in parts into the thread); as an attachment — only with `--attach`.
A `--file` without post text that is not a single `.md` document MUST NOT go out as an attachment with an empty message: the command SHALL refuse with exit code 2 and a hint naming the file and the ways — a single `.md` document as the text, the text through `-`, or `--attach` for an attachment with no text on purpose.
An empty or blank text argument counts as no text; a missing file keeps its own refusal ("no file").
Mermaid diagrams SHALL also be posted as an image into the thread for phones.

The same message in several copies (text, attachment, path) MUST NOT be sent: a file or path only when it holds more than the post.

#### Scenario: a report as a file
- **WHEN** `--file report.md` without text
- **THEN** one post with the text, no attachment
Test: `tests/test_post.py` (Files), `tests/test_textcheck.py` (MdChunks)

#### Scenario: a text file without text
- **WHEN** `--file notes.txt` without text, with an empty or blank text argument, or two files without text
- **THEN** exit code 2 and a hint naming the file, `.md`, `-` and `--attach`; nothing is posted; a missing file keeps its "no file" refusal
Test: `tests/test_post.py` (Offline.test_a_file_without_text_that_would_post_an_empty_message_is_refused, Files.test_a_text_file_without_text_is_refused_not_posted_empty)

#### Scenario: the ways that stay open
- **WHEN** a single `.md` file, or a file with `--attach`, or text beside the file, or text through `-`
- **THEN** the refusal is not raised: the post goes as before
Test: `tests/test_post.py` (Offline.test_a_file_without_text_that_would_post_an_empty_message_is_refused)
