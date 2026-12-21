---
name: session-mode
description: Show or set this session's inbox mode — cli, chat or auto (whether new events wake the session)
---

Find the command: `aimost` on PATH, else the `bin/aimost` script of the ai-most plugin directory.

Run, with the role from `AIMOST_ROLE` if set (the bridge's OpenCode plugin sets it in the shell of a role's session),
else from the wake line `aimost dispatch → <role>: …`:

    aimost inbox mode <role>                # show
    aimost inbox mode <role> chat|cli|auto  # set

`chat` — the inbox wakes this session and delivers mid-turn; `cli` — events wait for `/inbox`; `auto` — derived:
`chat` when the session is live in the background, listed in the wake list or has its own bot, else `cli`.
The printed line names the mode; for `auto` the arrow says which mode it resolved to and why.
