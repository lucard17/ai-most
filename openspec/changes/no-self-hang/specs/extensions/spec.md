## MODIFIED Requirements

### Requirement: Other tools reach the bridge through its command line only
A tool that runs beside the *[bridge](../../../../../docs/glossary.md#bridge)* — a session plugin, a launcher, a script — SHALL reach it through the `aimost` command and not through its Python modules.
The *bridge* SHALL NOT import or run such a tool except through an *[adapter](../../../../../docs/glossary.md#adapter)* file the *[owner](../../../../../docs/glossary.md#owner)* installed.
The commands such tools may rely on, with their exit codes and the first word of their output where a caller reads one (`aimost inbox mode <name>` answers the mode first):
- `aimost inbox put|count|mode|name|unread|follow`;
- `aimost post` (with `--new-thread`), `aimost confirm --spec -` and `aimost api`;
- `aimost ask new|ls|show|answer|cancel|place`, with `--json`, its fields and the exit codes of `answer`;
- the marks file `<state>/marks/typed-auto.jsonl` a tool writes for the text it types into a session's pane (`authority`).

A change to any of them is a change of this contract.
A tool MUST treat a missing `aimost` as "no *bridge*" and fall back, and the *bridge* MUST work with no such tool installed.

#### Scenario: no plugin
- **WHEN** the *bridge* runs on a machine with no session plugin
- **THEN** wake, delivery and guards work with the bundled *adapters* alone
Test: `tests/test_adapters.py` (Bundled)

#### Scenario: the documented subset
- **WHEN** the documented commands are run with their documented arguments against a test inbox
- **THEN** each answers as the contract says: `inbox mode <name>` starts with the mode word, `inbox put` exits 0 and stores the event, `inbox count` prints a number
Test: `tests/test_inbox.py` (CommandLineContract)

#### Scenario: a watchdog asks whether the owner sits
- **WHEN** a tool runs `aimost ask place <role> --json`, and on a machine without `aimost` the same call fails
- **THEN** it gets the documented fields; without the command it falls back to "does not sit"
Test: NEW `tests/test_ask_cli.py` (Contract.test_place)

#### Scenario: a panel reads the questions
- **WHEN** a local panel runs `aimost ask ls --open --json` and `aimost ask answer <q> --option 1 --where panel --json`
- **THEN** it gets the documented fields and `result`, and exit 0, 1 or 2 as `questions` says
Test: `tests/test_ask_cli.py` (Contract) — NEW
