# Read and change a connection

A connection file (`<config>/connections/<name>.env`) holds settings next to secrets.
A session that opens it to read one setting prints every secret into its transcript, so `aimost connection` reads and changes the file and never prints a secret.
The behaviour is specified in `openspec/specs/connections/spec.md`.

```bash
aimost connection ls                                     # the connections, the default one marked
aimost connection show work                              # every key, the value only of a shown one
aimost connection set work HOURS "mon-fri 10-19"         # one shown key
aimost connection set work EDGE_SECRET --from ~/key.txt  # one hidden key, from a private file
aimost connection unset work HOURS                       # remove a key
```

Example: `show work` prints this for a file with a secret, a plugin's key, a comment after a value and a broken line.

```text
work (default)
URL=https://chat.example.org
OWNER=ann  (cut at the #: the bridge reads the rest of the line as part of the value)
EDGE_SECRET: set
SOME_PLUGIN_KEY: set
line 7: not a setting
bots: deployer, review
```

`ls` and `show` take `--json`.
A hidden key has `key`, `hidden` and `set` there and no `value`; so has an address that cannot be cleaned.

The action is the first word after `aimost connection`; an option before it is refused.
Creating a connection stays a manual step: copy `connection.env.example`, fill it in, mode 0600.

## Shown keys

The value of these keys is printed:

- the server and people: `URL`, `TEAM`, `OWNER`, `CO_OWNERS`, `CONFIRMERS`, `CHANNEL_OWNERS`, `BOT_OWNERS`, `BOT_SERVICE`;
- admission and routing: `SESSIONS`, `SESSIONS_CWD`, `EXCLUDE`, `BOT_SHARED`, `RELAY`, `API_GATEWAY`, `SOURCES_OWNER`, `LOOP_FREE_CHANNELS`;
- the edge: `EDGE_PUBLIC`, `EDGE_ACCOUNT`, `EDGE_KEY_ID`;
- questions and guards: `ASK_BUTTON`, `ASK_MIRROR`, `ASK_MIRROR_ROLES`, `ASK_MIRROR_VIA`, `ASK_RELAY_ROLE_<role>`, `PRIVATE_GUARD`;
- status and time: `HOURS`, `PROGRESS`, `PROGRESS_STEPS`, `WAIT_NOTIFY_AS`, `WAITING_POST`, `WAITING_REMIND_AFTER_H`, `WAITING_REMIND_REPEAT_H`, `WAITING_DIGEST_AT`, `BACKFILL_DAYS`, `BACKFILL_SNOOZE_DAYS`;
- plugins and channels: `PLUGINS`, `PLUGINS_OFF`, `GITLAB_GROUP`, `MR_CREATE_PATTERNS`, `TELEGRAM_AFTER_H`, `TELEGRAM_REPEAT_H`, `AGENTS_CHANNEL`, `ADMIN_CHANNEL`, `ADMIN_BOT`.

A key is capital letters, digits and `_`.
The one exception is `ASK_RELAY_ROLE_<role>`, whose end is a role's name: `aimost connection set work ASK_RELAY_ROLE_ops-1 ops`.

An address (`URL`, `EDGE_PUBLIC`) is printed without a user name, password, query and fragment, or as `set` when it is not plainly an address.

Any other shown value is printed as it stands, with control characters escaped, so never put a secret into a shown key: `ann#secret` in `OWNER` or a token in the path of `URL` is printed.

## Known hidden keys

Every key outside the list above is hidden: `show` prints `set` or `empty`, for a plugin's key the bridge has never heard of too.
The bridge knows these hidden keys, so they can be set for the first time:

- `EDGE_SECRET`, `BOT_TOKEN`, `THREAD_ROUTE`, `TELEGRAM_TOKEN`, `TELEGRAM_CHAT_ID`, `API_GATEWAY_KEY`.

Any other key that is not in the file yet is refused with the nearest known name, because it is usually a typing mistake; `--new` adds it.

## How a secret is set

A hidden key takes its value only from `--from`: an argument lands in the transcript, in the shell's history and in the process list.
Write the value into a file of your own with mode 0600, run the command and delete the file; `--from -` reads standard input instead.
A file of another user, or one open to group or others, is refused.
On Windows the command checks only that it is a regular file, since the user's profile protects it there.

```bash
aimost connection set work MY_PLUGIN_KEY --new --from ~/key.txt
```

In your own terminal `--from -` needs no file: paste the value, press Enter, then Ctrl-D.

A shown key takes its value only as an argument, so a confirmation shows exactly what is approved.
A refusal never repeats what was typed.

## What a change does

Only the line of that key changes, comments and order stay, and no copy of the file is left.
`aimost connection` gives up after 10 seconds when another command holds that lock, and changes nothing.
The answer names the old and the new value of a shown key, which is enough to go back.
Every command of the bridge that changes the file takes the lock `<name>.env.lock` beside it, so two changes at once both stay.
The lock file stays there and is empty.

Commands and hooks use the change at once, and the running link service after a restart.
The command prints the restart command and does not run it, so several changes cost one restart.
After a change of `OWNER` or `EDGE_ACCOUNT` run `aimost setup` as well.

## The owner's button

In a turn started from chat or by a schedule, `set` and `unset` of any key need the owner's button, and in a peer's turn only `ls` and `show` pass ([authority.md](authority.md), section 4).
The guard matches the words of a command line, as for every built-in pattern: a search for `aimost connection set` or a commit message that quotes it needs the button too.
It also knows the call by its last words when the program has another name (`$A connection set work OWNER bob`).

The known limit: a spelling that hides the words is not seen.
Such are a script, words that come through `xargs`, an action in a variable (`aimost connection $X`), a brace expansion (`{set,}`) and a backslash or quotes inside a word (`se\t`).
