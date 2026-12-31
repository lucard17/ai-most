# A session that compacts itself is handed no messages: `quiet-during-compact`

## Why

A session that compacts itself (`/self-compact`, `/self-clear`) spends a minute or more replacing its conversation with a summary.
While that runs the *[bridge](../../../docs/glossary.md#bridge)* kept delivering: the inbox hook handed new events into the turn that was ending, or into the input between the typed `/compact` and the running compaction, and the dispatcher nudged the idle session for unread events.
The nudge landed next to the typed `/wake-up` or started a turn of its own in the middle of the compaction.
The person asked that a session compacting itself receive no messages until the compaction is done.

## What changes

- The engine `aia` opens a *[quiet window](../../../docs/glossary.md#quiet-window)* around a session whose self-compaction or self-clear request it accepted: a marker `quiet/<session id>.json` in its runtime state directory, carrying the session's title (the role's name), the session id, when it opened and the action.
- The window closes when the typing is done; an interactive `/compact` keeps it open until the session's own start after the compaction (`SessionStart`, source `compact`) or its next prompt other than `/compact` and `/clear`; after `/clear` the marker follows the new session id; a stale, superseded or expired request closes it; an hour-old marker is ignored as a safety net.
- While a fresh marker of the role exists in `<aia state>/quiet/`, the inbox hook passes without delivering or acking and a *[dispatcher pass](../../../docs/glossary.md#dispatcher-pass)* does not wake, nudge or resume the role, recording `wake-skipped` with the reason `quiet`.
- The events wait in the inbox for the turn after the window; the marker of another role, a broken marker or an expired one silences nothing.

## Impact

- Affected specs: `delivery` (one requirement added).
- Affected code: new `src/aimost/quiet.py`; `src/aimost/hooks.py` (`inbox_hook`); `src/aimost/dispatch.py` (`_one`).
- Affected tests: new `tests/test_quiet.py`; `tests/test_hooks.py` (`QuietWindow`); `tests/test_dispatch.py` (`Quiet`); `tests/helpers.py` sets `AIA_STATE_DIR` for isolation.
- Documents: `docs/glossary.md` (the *quiet window* entry); the engine side is the separate repository `ai-most-agents` (`src/aia/quiet.py`, `src/aia/compact.py`, `src/aia/hooks.py`, `src/aia/session.py`).
- Deployment: a release (0.2.41) and the plugin update; no migration.

## Out of scope

- People's posts still reach the inbox with their receipts; the marker only stops the *bridge* from handing them to the session.
- A compaction a person starts by hand — typing `/compact` or `/clear` in the terminal without an engine request — has no window.
