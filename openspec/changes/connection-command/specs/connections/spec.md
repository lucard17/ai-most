## ADDED Requirements

### Requirement: A connection is shown without its secrets
`aimost connection ls` SHALL print the name of each connection and mark the default one.
`aimost connection show <name>` SHALL print every key of that connection's file, in the file's order, and the names of the roles that have a *[bot](../../../../../docs/glossary.md#bot)* token there.
Both take `--json`; an unknown connection name SHALL exit 1 and name the known ones.

**Shown keys.** The value SHALL be printed only for these keys, held as one list in the code:
- the server and people: `URL`, `TEAM`, `OWNER`, `CO_OWNERS`, `CONFIRMERS`, `CHANNEL_OWNERS`, `BOT_OWNERS`, `BOT_SERVICE`;
- admission and routing: `SESSIONS`, `SESSIONS_CWD`, `EXCLUDE`, `BOT_SHARED`, `RELAY`, `SOURCES_OWNER`, `LOOP_FREE_CHANNELS`;
- the *[edge](../../../../../docs/glossary.md#edge)*: `EDGE_PUBLIC`, `EDGE_ACCOUNT`, `EDGE_KEY_ID`;
- questions and guards: `ASK_BUTTON`, `ASK_MIRROR`, `ASK_MIRROR_ROLES`, `ASK_MIRROR_VIA`, `ASK_RELAY_ROLE_<role>`, `PRIVATE_GUARD`;
- status and time: `HOURS`, `PROGRESS`, `PROGRESS_STEPS`, `WAIT_NOTIFY_AS`, `WAITING_POST`, `WAITING_REMIND_AFTER_H`, `WAITING_REMIND_REPEAT_H`, `WAITING_DIGEST_AT`, `BACKFILL_DAYS`, `BACKFILL_SNOOZE_DAYS`;
- plugins and channels: `PLUGINS`, `PLUGINS_OFF`, `GITLAB_GROUP`, `MR_CREATE_PATTERNS`, `TELEGRAM_AFTER_H`, `TELEGRAM_REPEAT_H`, `AGENTS_CHANNEL`, `ADMIN_CHANNEL`, `ADMIN_BOT`.

**A key's form.** A key is capital letters, digits and `_`; the one exception is `ASK_RELAY_ROLE_<role>`, whose end is a role's name as the inbox accepts it.

**Hidden keys.** Every other key, one the *[bridge](../../../../../docs/glossary.md#bridge)* does not know included, SHALL be printed with the word `set`, or `empty` when it has no value.
The code also names the hidden keys it knows — `EDGE_SECRET`, `BOT_TOKEN`, `THREAD_ROUTE`, `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID` — so that they can be set for the first time.
In JSON a hidden key has its name, `hidden` and `set`, and no `value`.

**One rendering.** The text output, the JSON, and the old and new value in the answer of `set` SHALL come from one function that cleans a shown value:
- an address loses its user name, password, query and fragment; one that is not plainly `http(s)://host[:port][/path]` or `host[:port]` after that is printed as `set`;
- a value is cut at white space followed by `#`, with a note that the *bridge* reads the rest as part of the value;
- a line whose key has another form is printed as `line <N>: not a setting`, without its text;
- a key that stands on several lines is printed once, with the value the *bridge* uses (the last), and marked as repeated.

**Never in the output.** The value of a hidden key, a *bot* token and the text of a comment MUST NOT appear in any output or error of the command, and neither may the length or a part of such a value.

#### Scenario: a file with a secret and a plugin's key
- **WHEN** the file has `OWNER=ann`, `EDGE_SECRET=s3cr3t` and `SOME_PLUGIN_KEY=abc`, and `show` runs, with `--json` and without
- **THEN** `ann` is printed, both other keys are printed as set, and neither `s3cr3t` nor `abc` is anywhere in the output
Test: NEW `tests/test_connection_command.py` (Show.test_hidden_values_never_print)

#### Scenario: an address with a password in it
- **WHEN** `URL` is `https://ann:pw@chat.example.org/x?t=1`, then `https://ann:p/w@chat.example.org`, and `EDGE_PUBLIC` is `ann:pw@edge:8080`
- **THEN** the first is printed as `https://chat.example.org/x`, the others without any part of the password, or as `set`
Test: NEW `tests/test_connection_command.py` (Show.test_an_address_loses_its_credentials)

#### Scenario: a comment after a value and a broken line
- **WHEN** the file has `OWNER=ann   # hunter2` and a line `Zm9vYmFy==`
- **THEN** neither `hunter2` nor `Zm9vYmFy` is printed, and the broken line is named by its number
Test: NEW `tests/test_connection_command.py` (Show.test_comments_and_broken_lines_stay_hidden)

#### Scenario: the list in the code is the documented one
- **WHEN** the lists of shown and of known hidden keys in the code are compared with those in `docs/connections.md`
- **THEN** they are equal, and no key is in both
Test: NEW `tests/test_connection_command.py` (Show.test_the_list_is_the_documented_one)

### Requirement: One key of a connection is changed in place
`aimost connection set <name> <KEY> <value>` SHALL set one shown key, `aimost connection set <name> <KEY> --from <file>` one hidden key (`--from -` reads standard input), and `aimost connection unset <name> <KEY>` SHALL remove a key.
Every other line of the file, comments included, SHALL stay as it was, and so SHALL its mode and line endings; a file that is a symbolic link is changed where it lives.
A key that stood on several lines SHALL stand on one after `set` and on none after `unset`.

**The source of a value.** A shown key takes its value only as an argument, so that a confirmation shows what is approved and `--from` cannot print another file.
A hidden key takes it only from `--from`: a regular file of the same user with no permission for group or others (on Windows only that it is a regular file, since the user's profile protects it there), read through one opened descriptor.
One line break at the end of the input is dropped.

**Refusals.** The command SHALL change nothing and exit 2 in these cases, checked in this order:
- a key of another form, or `NAME`;
- in `set`, a key neither the code nor the file knows, unless `--new` is given; the refusal names the nearest known key;
- a value from the wrong source for its key;
- an empty value, one with a control character or any line break Python's `splitlines` knows, or one with white space followed by `#`;
- an address with a user name, a password, a query or a fragment;
- `unset` of `URL` or `OWNER`, without which the connection does not work.

An unknown connection SHALL exit 1; `unset` of a key that is not there SHALL say so and exit 0. A refusal MUST NOT repeat an argument, except a known connection name and a well-formed key.

**The write.** The file SHALL be read under a lock and replaced as a whole, so a reader sees the old file or the new one.
Every command of the *[bridge](../../../../../docs/glossary.md#bridge)* that changes an existing connection file SHALL take the same lock before it reads the file, and SHALL find a key as the reader does.
The command SHALL NOT leave a copy of the file.

**The answer.** For a shown key the command SHALL print the old and the new value, for a hidden key only that it is set.
It SHALL say that commands and hooks use the change at once and the running link service after a restart, print the restart command of this machine's service manager, and MUST NOT restart it.
After a change of `OWNER` or `EDGE_ACCOUNT` it SHALL also name `aimost setup`.

#### Scenario: a shown key is changed
- **WHEN** `aimost connection set work HOURS "mon-fri 10-19"` runs on a file with comments and a secret
- **THEN** only the `HOURS` line differs, the mode is still 0600, no other file is left in the directory but the lock, and the output has the old and the new value and the restart command
Test: NEW `tests/test_connection_command.py` (Set.test_only_one_line_changes)

#### Scenario: a secret in the arguments
- **WHEN** `set work EDGE_SECRET s3cr3t`, `set work EDGE_SECRET=s3cr3t`, `set work EDGE_SECRET --from s3cr3t` (no such file) and `set work OWNER ann s3cr3t` run
- **THEN** each exits 2, the file is unchanged, and `s3cr3t` is in no output
Test: NEW `tests/test_connection_command.py` (Set.test_no_refusal_repeats_an_argument)

#### Scenario: a secret from a private file
- **WHEN** `EDGE_SECRET` is given with `--from` a file of mode 0600, and then with one of mode 0644
- **THEN** the first is written and the output does not have the value; the second is refused with exit 2
Test: NEW `tests/test_connection_command.py` (Set.test_a_hidden_value_comes_from_a_private_file)

#### Scenario: a shown key from a file
- **WHEN** `set work TEAM --from <a private file with a token>` runs
- **THEN** it exits 2, the file is unchanged, and the token is not printed
Test: NEW `tests/test_connection_command.py` (Set.test_a_shown_key_takes_no_file)

#### Scenario: a misspelt key
- **WHEN** `set work HOUR "mon-fri 10-19"` runs and the file has no `HOUR`; then `EDGE_SECRET` is set with `--from` in a file that never had it
- **THEN** the first exits 2 and names `HOURS`; the second is written without `--new`
Test: NEW `tests/test_connection_command.py` (Set.test_an_unknown_key_needs_new)

#### Scenario: a mediator for a role
- **WHEN** `set work ASK_RELAY_ROLE_ops-1 ops` runs, and then `set work ASK_RELAY_ROLE_../x ops`
- **THEN** the first is written and `show` prints it with its value; the second exits 2
Test: NEW `tests/test_connection_command.py` (Set.test_a_mediator_key_names_a_role)

#### Scenario: a value that would be read as two settings
- **WHEN** the value of `HOURS` has a line separator such as U+0085 followed by `CONFIRMERS=ops:eve`
- **THEN** it is refused with exit 2
Test: NEW `tests/test_connection_command.py` (Set.test_a_value_stays_one_line)

#### Scenario: a repeated key
- **WHEN** the file has two `SESSIONS` lines, one of them written `SESSIONS = a,b`, and a role is admitted
- **THEN** the role is added to the value the reader uses, and no admitted role is lost
Test: NEW `tests/test_connection_command.py` (Set.test_admission_edits_the_line_the_reader_uses)

#### Scenario: two writers at once
- **WHEN** one process sets `HOURS` while another admits a role, removes one or renames a prefix
- **THEN** the file has both changes
Test: NEW `tests/test_connection_command.py` (Set.test_two_writers_keep_both_changes)
