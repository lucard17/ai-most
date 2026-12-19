## ADDED Requirements

### Requirement: An `mcode` turn records the token usage of its assistant messages
At the Stop of an `mcode` session whose directory names a role, the *[bridge](../../../../../docs/glossary.md#bridge)* SHALL append to the usage file `<state>/mcode-usage.jsonl` one line for every assistant message of that session that carries a usage record and is not in the file yet.
The recorder SHALL find the session's `messages.jsonl` under the `mcode` data directory by the session id of the hook input, read it only from the offset of the previous read, and keep that offset per session in `<state>/mcode-usage-offsets.json`.
A file shorter than its offset SHALL be read again from the start; a line without its closing newline SHALL wait for the next read; a message whose `message_id` is already in the usage file MUST NOT be written twice.

A line SHALL hold `at` (the message's timestamp in Unix seconds, else the time of the hook), `role`, `model`, `session`, `turn`, `message`, `fresh` (the input tokens not served from the cache), `cached`, `cache_write` and `out`.
Recording SHALL happen at every Stop of such a session, whether or not the inbox is empty, and MUST NOT raise, print, or fail the hook.
A session whose directory names no role, a missing file and a session with no usage records SHALL record nothing.

#### Scenario: a turn of a role
- **WHEN** an `mcode` turn of the role `ops` ends and its session's `messages.jsonl` holds one assistant message with `input` 14795, `cacheRead` 5248, `cacheWrite` 0, `output` 424
- **THEN** the usage file gains one line with `role` `ops`, `fresh` 14795, `cached` 5248, `cache_write` 0 and `out` 424
Test: `tests/test_mcode_usage.py` (Record.test_a_stop_records_the_new_message) — NEW

#### Scenario: only what is new
- **WHEN** a Stop of the same session finds a second assistant message appended after the first read
- **THEN** only the second message's line is added
Test: `tests/test_mcode_usage.py` (Record.test_a_second_stop_reads_only_what_is_new) — NEW

#### Scenario: a message seen twice
- **WHEN** the messages file is rewritten to fewer bytes and its messages are read again
- **THEN** the lines already in the usage file are not written twice
Test: `tests/test_mcode_usage.py` (Record.test_a_message_seen_twice_counts_once) — NEW

#### Scenario: an unfinished line
- **WHEN** the last line of the messages file has no closing newline
- **THEN** nothing is recorded for it until a later read finds the line complete
Test: `tests/test_mcode_usage.py` (Record.test_a_partial_line_waits) — NEW

#### Scenario: a session with no role
- **WHEN** a Stop arrives from a directory that names no role
- **THEN** the usage file is not written
Test: `tests/test_mcode_usage.py` (Record.test_no_role_records_nothing) — NEW

#### Scenario: an empty inbox still records
- **WHEN** the inbox of an `mcode` role is empty and its Stop hook runs
- **THEN** the turn's usage is recorded all the same
Test: `tests/test_hooks.py` (McodeUsageHook.test_stop_records_usage_with_an_empty_inbox) — NEW

### Requirement: `aimost mcode-usage` reports the spend and reads the plan's remainder
`aimost mcode-usage report [--role R] [--days N] [--json]` SHALL sum the lines of the usage file per role and model: the number of turns (distinct `turn` ids), `fresh`, `cached` and `out` tokens.
It SHALL skip a line that is unreadable or lacks a role or a numeric count; a line older than N days SHALL be left out when `--days` is given; a missing usage file SHALL give an empty report and exit 0.

`aimost mcode-usage quota [--json]` SHALL read `MINIMAX_SUB_KEY` from the file named by `AIMOST_MINIMAX_KEY_FILE` (default `~/.config/minimax/key.env`) and call `GET <AIMOST_MINIMAX_QUOTA_URL or https://api.minimax.io/v1/token_plan/remains>` with `Authorization: Bearer <key>`.
The text output SHALL name each model of `model_remains` with the remaining percent of the 5-hour window and of the week and the time left to each reset; `--json` SHALL print the `model_remains` array as JSON.
The key MUST NOT appear in any output or error; a missing file or key, a failed request or an answer without `model_remains` SHALL exit 1 with one line on stderr.

#### Scenario: the numbers per role
- **WHEN** the usage file holds two messages of the role `ops` on `DeepSeek-Flash` in one turn and one of `dev` on it
- **THEN** the report shows `ops` with one turn, the summed tokens, and `dev` with one turn of its own
Test: `tests/test_mcode_usage.py` (Report.test_sums_by_role_and_model) — NEW

#### Scenario: a broken line
- **WHEN** the usage file holds a truncated line and a line with a non-numeric count beside good ones
- **THEN** the good lines are summed and the command exits 0
Test: `tests/test_mcode_usage.py` (Report.test_a_broken_line_is_skipped) — NEW

#### Scenario: the age filter
- **WHEN** one line is older than `--days 7` and another is not
- **THEN** the older line is left out of the totals
Test: `tests/test_mcode_usage.py` (Report.test_days_leaves_old_lines_out) — NEW

#### Scenario: no file yet
- **WHEN** the usage file does not exist
- **THEN** the report is empty and the command exits 0
Test: `tests/test_mcode_usage.py` (Report.test_no_file_is_an_empty_report) — NEW

#### Scenario: the remainder of the plan
- **WHEN** the key file holds a key and the endpoint answers `model_remains` with a model of 72 % in the 5-hour window and 95 % in the week
- **THEN** the output names the model with those percents and the reset times
Test: `tests/test_mcode_usage.py` (Quota.test_reads_the_remainder) — NEW

#### Scenario: the key is never printed
- **WHEN** the key file holds `sk-cp-SECRET` and the request fails
- **THEN** neither stdout nor stderr holds the key and the command exits 1
Test: `tests/test_mcode_usage.py` (Quota.test_the_key_never_appears) — NEW

#### Scenario: no key
- **WHEN** the key file is missing or holds no `MINIMAX_SUB_KEY`
- **THEN** one line on stderr names the file and the variable, and the command exits 1
Test: `tests/test_mcode_usage.py` (Quota.test_no_key_says_so) — NEW
