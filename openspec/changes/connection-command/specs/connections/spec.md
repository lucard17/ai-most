## ADDED Requirements

### Requirement: A connection is shown without its secrets
`aimost connection ls` SHALL print the name of each connection and mark the default one.
`aimost connection show <name>` SHALL print every key of that connection's file, in the file's order, and the names of the roles that have a *[bot](../../../../../docs/glossary.md#bot)* token there.

**Shown and hidden.** The value SHALL be printed only for a key in the list of shown keys the *[bridge](../../../../../docs/glossary.md#bridge)* carries in its code.
Every other key, one the *bridge* does not know included, SHALL be printed with the word `set`, or `empty` when it has no value.
`URL` and `EDGE_PUBLIC` SHALL be printed without a user name, password, query or fragment.

**JSON.** `--json` SHALL give for each key its name, whether it is hidden and whether it is set, and `value` only for a shown key.

**Never in the output.** The value of a hidden key, a *bot* token and the text of a comment MUST NOT appear in any output or error of the command, and neither may the length or a part of such a value.

An unknown connection name SHALL exit 1 and name the known ones.

#### Scenario: a file with a secret and a plugin's key
- **WHEN** the file has `OWNER=ann`, `EDGE_SECRET=s3cr3t` and `SOME_PLUGIN_KEY=abc`, and `show` runs, with `--json` and without
- **THEN** `ann` is printed, both other keys are printed as set, and neither `s3cr3t` nor `abc` is anywhere in the output
Test: NEW `tests/test_connection_command.py` (Show.test_hidden_values_never_print)

#### Scenario: an address with a password in it
- **WHEN** the file has `URL=https://ann:pw@chat.example.org/x?t=1`
- **THEN** `https://chat.example.org/x` is printed
Test: NEW `tests/test_connection_command.py` (Show.test_an_address_loses_its_credentials)

#### Scenario: every key the code calls a secret is hidden
- **WHEN** the list of shown keys is read
- **THEN** it has none of `EDGE_SECRET`, `BOT_TOKEN` and `THREAD_ROUTE`, and no key whose name contains `TOKEN`, `SECRET`, `PASSWORD` or `HOOK`
Test: NEW `tests/test_connection_command.py` (Show.test_no_secret_name_is_in_the_list)

### Requirement: One key of a connection is changed in place
`aimost connection set <name> <KEY> <value>` SHALL set one shown key, and `aimost connection unset <name> <KEY>` SHALL remove one key.
Every other line of the file, comments included, SHALL stay as it was, and so SHALL the file's mode.

**A hidden key.** Its value SHALL come only from `--from <file>` or, with `--from -`, from standard input; a shown key may use them too.
A file that others can read or write SHALL be refused.

**Refusals.** The command SHALL exit 2 and change nothing in these cases:
- a hidden key with a value argument; the refusal names the key and does not repeat the value;
- an empty value or a value of more than one line;
- a key the file does not have and the shown list does not name, unless `--new` is given;
- `NAME`, which is the file's own name, or a key that is not capital letters, digits and `_`.

**The write.** The file SHALL be read again under a lock and replaced as a whole, so a reader sees the old file or the new one; the admission of a role by `aimost bot` SHALL take the same lock.
The command SHALL NOT leave a copy of the file.

**The answer.** For a shown key the command SHALL print the old and the new value, for a hidden key only that it is set.
It SHALL say that the running *[bridge](../../../../../docs/glossary.md#bridge)* reads the change after a restart and print the restart command, and MUST NOT restart it.

#### Scenario: a shown key is changed
- **WHEN** `aimost connection set work HOURS "mon-fri 10-19"` runs on a file with comments and a secret
- **THEN** only the `HOURS` line differs, the mode is still 0600, no other file is left in the directory but the lock, and the output has the old and the new value and the restart command
Test: NEW `tests/test_connection_command.py` (Set.test_only_one_line_changes)

#### Scenario: a secret in an argument
- **WHEN** `aimost connection set work EDGE_SECRET s3cr3t` runs
- **THEN** it exits 2, the file is unchanged, and the output names `EDGE_SECRET` and `--from` and does not have `s3cr3t`
Test: NEW `tests/test_connection_command.py` (Set.test_a_hidden_value_in_an_argument_is_refused)

#### Scenario: a secret from a private file
- **WHEN** the value is given with `--from` a file of mode 0600, and then with one of mode 0644
- **THEN** the first is written and the output does not have the value; the second is refused with exit 2
Test: NEW `tests/test_connection_command.py` (Set.test_a_hidden_value_comes_from_a_private_file)

#### Scenario: a misspelt key
- **WHEN** `aimost connection set work HOUR "mon-fri 10-19"` runs and the file has no `HOUR`
- **THEN** it exits 2 and names `--new`, and does not repeat the value
Test: NEW `tests/test_connection_command.py` (Set.test_an_unknown_key_needs_new)

#### Scenario: two writers at once
- **WHEN** one process sets `HOURS` while another admits a role
- **THEN** the file has both changes
Test: NEW `tests/test_connection_command.py` (Set.test_two_writers_keep_both_changes)
