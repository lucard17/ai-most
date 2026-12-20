# Global session mode over every role: `global-session-mode`

## Why

The inbox mode is a file per role: switching every role to `chat` before leaving the desk, or back to `cli` at the terminal, means one command per role, and a role missing from the list keeps the old mode.
No value in the *[bridge](../../../docs/glossary.md#bridge)* puts every role in one mode at once; the *[owner](../../../docs/glossary.md#owner)* has to remember which roles were changed and undo them one by one.

## What changes

- A global mode file `.global-mode` in the inbox directory holds `off`, `cli`, `auto` or `chat`: `off` (the default — no file, or a missing, empty or broken file) keeps every role's own mode; `cli` puts every session in `cli`, save a session live in the background, which stays in `chat` (a live background session must not be set to `cli`); `auto` also keeps every role's own mode and is written with the time like the others; `chat` puts every session in `chat`.
- `aimost inbox global-mode [off|cli|auto|chat] [--json]` writes the value (`off` removes `.global-mode`) and prints it; while the global mode is `chat` or `cli`, `aimost inbox mode <role>` and the terminal lines of `/session-mode` and `/agent mode <role>` show the global value first and the role's own value beside it.
- Setting the global mode leaves every role's mode file untouched: the switch lies over the personal modes, and `off` and `auto` return every role to its own mode.

## Impact

- Affected specs: `delivery` (one requirement added).
- Affected code: `src/aimost/inbox.py` (`global_mode_value`, `set_global_mode`, `global_mode_line`; `mode_of`, `mode_line`), `src/aimost/cli_inbox.py` (`global-mode`; the put line passes the background fact), `src/aimost/hooks.py` (`ask_guard`, `card_guard` read the role's own mode file, never the global mode), `src/aimost/link.py` (`receipt` passes the background fact).
- Affected tests: `tests/test_inbox.py` (SessionMode), `tests/test_hooks.py` (AskGuard, AskGuardAuto).
- Deployment: none — no file means `off`, the behaviour of today; the switch in the panel of `ai-most-agents` calls `aimost inbox global-mode`.
