## ADDED Requirements

### Requirement: Global session mode
A global session mode SHALL be one of three values, written in the inbox directory file `.global-mode`: `auto` (the default — a missing or unreadable file reads as `auto`), `chat` or `cli`.
In `auto` every session's mode SHALL be its role's own mode, derived as without the file.

In `chat` every session's effective mode SHALL be `chat` with the source `global since <day> <time>`.
In `cli` every session's effective mode SHALL be `cli` with that source, save a session live in the background, which keeps the effective mode `chat` with the source `background` (a live background session MUST NOT be set to `cli`).

The global mode SHALL be the *[owner](../../../../../docs/glossary.md#owner)*'s choice only: no hook, dispatcher or launch writes the file.
Setting it MUST leave every role's mode file untouched, so that `auto` returns each role to its own mode.

The global mode SHALL NOT decide where a question goes (authority spec).

`aimost inbox global-mode auto|chat|cli` SHALL write the value; `aimost inbox global-mode [--json]` SHALL print the line with the value first, or one JSON object with `value` and `at` (`null` when unset).
While the global mode is `chat` or `cli`, `aimost inbox mode <role>` and the terminal lines of `/session-mode` and `/agent mode <role>` SHALL show the global value first and the role's own value as `own <value>`.

#### Scenario: the global mode puts every role in chat
- **WHEN** the *owner* runs `aimost inbox global-mode chat` and the role `ops` has its own mode `cli`
- **THEN** `inbox.mode_of("ops", has_bot=lambda r: False)` is `chat` with a source starting `global since `, the role's mode file still holds `cli`, and `aimost inbox mode ops` prints a line starting `chat (global since ` with `own cli` in it
Test: `tests/test_inbox.py` (SessionMode.test_global_chat_overrides_a_roles_own_mode) — NEW

#### Scenario: a live background session stays in chat under cli
- **WHEN** the global mode is `cli` and a session named `ops` is live in the background
- **THEN** the effective mode of `ops` is `chat` with the source `background`, while a session not in the background is `cli` with a source starting `global`
Test: `tests/test_inbox.py` (SessionMode.test_global_cli_spares_a_live_background_session) — NEW

#### Scenario: auto returns every role to its own mode
- **WHEN** the global mode is set back to `auto` and the role `r` has its own mode `chat`, the role `q` none
- **THEN** `r` is `chat` with a source starting `label`, and `q` derives `cli` as without the file
Test: `tests/test_inbox.py` (SessionMode.test_global_auto_returns_every_role_to_its_own_mode) — NEW

#### Scenario: a missing file reads as auto
- **WHEN** no `.global-mode` file exists
- **THEN** `aimost inbox global-mode --json` prints `{"value": "auto", "at": null}`; after `aimost inbox global-mode chat`, `--json` prints `value` `chat` and `at` the time it was set
Test: `tests/test_inbox.py` (SessionMode.test_global_mode_json_and_missing_file) — NEW

#### Scenario: a broken global file reads as auto
- **WHEN** `.global-mode` is empty, holds an unknown value or is not text
- **THEN** the global mode is `auto` and every role derives its own mode as without the file
Test: `tests/test_inbox.py` (SessionMode.test_a_broken_global_file_reads_as_auto) — NEW

#### Scenario: the guards keep the role's own label under a global mode
- **WHEN** the global mode is `cli` and the role has its own mode `chat`, or the global mode is `chat` and the role's own mode is `cli`
- **THEN** the question guards decide where a blocking question goes and whether a *[card](../../../../../docs/glossary.md#card)* to the *owner* is refused by the role's own mode, exactly as without the global mode
Test: `tests/test_hooks.py` (AskGuard.test_global_mode_does_not_change_where_the_question_goes, AskGuardAuto.test_global_mode_leaves_the_auto_place_alone) — NEW

#### Scenario: a live background session keeps the mail receipt and the put line under a global cli
- **WHEN** the global mode is `cli` and a session named `ops` is live in the background
- **THEN** a chat post to `ops` gets the mail receipt rather than the keyboard, and `aimost inbox put ops` does not print that `ops` is in CLI mode; a session not in the background gets the keyboard receipt and that line
Test: `tests/test_inbox.py` (SessionMode.test_receipt_follows_the_background_fact_under_global_cli, SessionMode.test_put_with_global_cli_spares_a_live_background_session) — NEW
