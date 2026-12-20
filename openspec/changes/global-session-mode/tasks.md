# Tasks — global-session-mode

## 1. The global mode (red first)

- [x] Write the failing tests first: `tests/test_inbox.py` (SessionMode: global chat overrides a role's own mode and leaves its file; global cli spares a live background session; auto returns every role to its own mode; the missing file reads as off and `off` removes the file, `--json` and a bad value) and `tests/test_inbox.py` (the printed lines).
- [x] `src/aimost/inbox.py`: `GLOBAL_MODE_FILE`, `global_mode_value`, `set_global_mode`, `global_mode_line`; `mode_of` takes the global value first (a live background session stays `chat`, source `background`); `mode_line` shows the global value and `own <value>`.
- [x] `src/aimost/cli_inbox.py`: `aimost inbox global-mode [off|cli|auto|chat] [--json]`; the put line and `link.receipt` pass the background fact; `off` removes `.global-mode` so no global mode is set, and a missing, broken or unreadable file reads as `off`.
- [x] `src/aimost/hooks.py`: `ask_guard` and `card_guard` read the role's own mode file (label) instead of the effective source, so a global mode never decides where a question goes; `tests/test_hooks.py` (AskGuard, AskGuardAuto).

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k SessionMode -v` — the check must catch: a role's file rewritten by the switch, a background session put in cli, a dangling global override after `auto`, a guard moved by the global mode.

## 2. Documents

- [x] none: the behaviour is the delivery spec requirement; the CLI has no separate docs page.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k "OpenspecShape or Glossary or ProseLines" -v` — the check must catch: a requirement without its Test line, a glossary term without its link.

## 3. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
