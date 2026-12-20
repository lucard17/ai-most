# Write the session's own state in a peer turn: `peer-state`

## Why

A turn a role gets from a *[peer mark](../../../docs/glossary.md#peer-mark)* is held read-only: only reading commands and writes into the *[scratch directories](../../../docs/glossary.md#scratch-directory)* pass.
A role that wakes on a colleague's post or an inbox event cannot do the small writes that keep its work going: compress its own context, mark a step of a deploy window, set a *[reminder](../../../docs/glossary.md#reminder)*.
Those commands write the role's own state and nothing else, yet the peer guard refuses them as writing commands, so the work waits for the *[owner](../../../docs/glossary.md#owner)*'s next typed turn.

## What changes

- The *owner* names state commands in `<config>/peer-state`: one command template per line, blank lines and `#` comments ignored.
  A template is words separated by spaces; each word is a regular expression matched whole — the first against the basename of the command, the following against its arguments in order.
  Words after the template are free arguments, so an option that must not pass is matched by a template word.
  A line whose expression does not compile is skipped.
- In a peer turn a shell command matching a template SHALL pass, as a command of the read-only list does.
  A variable set before the command — an assignment, a `for`/`select` loop variable, `read`, `printf -v` — or earlier in the chain makes it no state command; a wrapper before it matches no template, and a command word with `$`, a back-tick, a glob or a brace expansion MUST NOT pass.
  A command named by a path inside a *scratch directory* at that point of the chain MUST NOT pass, and a `cd` that may not change the directory of the rest of the chain (`&&`, `||`, `|`, `|&`, `&`, an `if`/loop/group) leaves the directory unknown so a relative path does not pass.
  A command with a read rule of its own is checked by that rule, never by a template.
  A command matching `confirm-deny` MUST NOT pass on a template either — as the command itself or inside a substitution — and another command of the chain is checked as usual.
- A state template opens no file-writing tool call; files still pass only into the scratch directories.
  The templates are trusted as they stand, like those of `peer-readonly`.
  A file that cannot be read adds no template, and `aimost setup --check` says so.
- `aimost setup --check` names an unreadable `<config>/peer-state`, as it names an unreadable `peer-tools`.

## Impact

- Affected specs: `authority` ("A peer-started turn is read-only" modified).
- Affected code: `src/aimost/hooks.py` (`peer_state_templates`, `state_command`, `read_only_reason`), `src/aimost/firstrun.py` (the setup check).
- Affected tests: `tests/test_hooks.py` (PeerGuard: three tests), `tests/test_setup.py` (GuardCheck: one test).
- Affected documents: `docs/authority.md` §3, the peer guard's decision chart and §7; `SECURITY.md` (the trusted *owner* files).
- Deployment: the *[bridge](../../../docs/glossary.md#bridge)* alone; a machine with no `peer-state` file sees no change.
  Adding `CronCreate`, `CronDelete` and `ScheduleWakeup` to `<config>/peer-tools`, and a role's home to `peer-writable` when it lies outside the scratch directories, is the *owner*'s configuration.
- Out of scope: tools of the harness (`CronCreate`, `CronDelete`, `ScheduleWakeup`) — those are named in `peer-tools`; the scheduled turn's confirmation guard, which no state command matches.
