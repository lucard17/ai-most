# A new person gets their bots without copying a secret: `bot-onboarding`

Prototype branch `proto/bot-onboarding` — draft code, no spec deltas and no tests yet.

## Why

A new person today walks about ten steps by hand before their first role works: `/bot add`, the admins' ✅, `/bot-token <bot>`, copy the token into `~/.config/aimost/bots/<connection>/<role>` (0600), copy the button key from `/bot-token key` into the connection file, `aimost bot add <role> --admit`, then add the bot to channels, set the inbox mode, add the role to the wake list.
Copying secrets by hand is the main pain: on 11 December a password leaked into a channel exactly this way.
Half-configured machines are common — `aimost setup` keeps reporting a role with a bot that is not in `SESSIONS` or not in the wake list.

## What changes

- **Pairing the machine, once.**
  `aimost pair --edge <url>` makes a secret S that never leaves the machine, sends the edge only its hash, and prints a short code (6 characters, 10 minutes).
  The person types `/agent pair <code>` in the chat; the server vouches for who typed it, and the edge binds that hash to the person.
  The bridge then claims with S: the edge hashes S, finds the binding and hands over, once, the person's button key and the connection's plain values (URL, owner, team, edge account).
  A code seen by someone else is worth nothing without S.
- **`/bot add` lands by itself.**
  After the admins' ✅ the edge issues the new bot's token into the paired machine's mailbox; the bridge writes it (0600), admits the role (`SESSIONS`), puts it into the wake list and sets mode chat.
  No `/bot-token` and no `--admit` on this path; without a paired machine the old path stays.
- **The bot setup card.**
  Right after creation the person gets one card in their direct message with the edge account: the channels they are in (choices toggle), the inbox mode (chat, cli, auto), wake a closed session (yes, no); choices change until 📨 Apply.
  📨 adds the bot to the chosen channels the person is a member of; the bridge takes the mode and the wake choice on its next claim.
  `/bot setup <role>` posts the card again later.
- **Transport.**
  The bridge reaches the edge at `EDGE_PAIR_URL` for exactly two calls, `/pair/start` and `/pair/claim`; a reverse-proxy path forwards only those, the rest of the edge stays reachable from the chat server only.
  The prototype claims from a foreground `aimost pair watch`; the link service would do it in the product.
