---
description: Create a bot for a new role through the bridge — the request goes to the admins, the token comes back itself
argument-hint: "<role> — <what the agent does>"
---

Create a role bot through the ai-most bridge in one command: the request card goes to the admins, and when one of them
presses ✅ the command claims the bot's token and admits the role — nobody walks to a terminal.

1. Take from `$ARGUMENTS` the role before the dash and what the agent does after it. If either is missing or empty,
   stop and say what is missing — do not send an empty card.
2. Find the command: `aimost` if it is on PATH, otherwise the `bin/aimost` script of the ai-most plugin directory.
3. Run exactly:

   aimost bot add <role> --desc "<what the agent does>" --wait

   It posts the request to the admins and waits for the press. The token value never appears in the output: the command
   writes it into the token file itself — do not print, copy or store it anywhere else.
4. Report in the current chat thread when the session has one, otherwise in the terminal: the success line names the
   bot's login. Exit 1 — the admins declined, or the edge did not finish; exit 2 — the confirmation window passed:
   run the same command again once the need stands, or the owner takes the token with `/bot-token <bot>` after a press.
5. Do not invent the role name, do not retry in a loop without being asked, do not edit the connection files by hand.
