# A role on another machine

A role whose session moved to another machine (a container reached by `ssh` and `docker exec`, say) keeps getting its events: this machine forwards them and keeps nothing.

## Mark the role remote

Create `~/.config/aimost/remote/<role>.json`:

```json
{"cmd": ["ssh", "host-a", "docker", "exec", "-i", "box", "aimost", "inbox", "put-json", "builder"],
 "timeout_s": 20, "max_bytes": 65536, "attempts": 2}
```

Only `cmd` is required.
It is a list of arguments run without a shell; the event is never part of it, only its standard input.
The far side runs `aimost inbox put-json <role>`: it writes the event into its own inbox, and the dispatcher there wakes the session.
Every write into the role's inbox goes this way: `aimost inbox put`, the chat link, reminders, plugins.

## When it fails

The sender gets a message and exit code 4, and nothing is stored here: repeat the send when the far side is back.
`<state>/forward.log` has one JSON line per send (id, role, sender, kind, result, size) and never the text.
A repeat after a lost answer is safe: the far side takes an event `id` once.
A remote config that cannot be used refuses the send; it never falls back to a local inbox.

## Trust

`put-json` takes the event as it comes, its `role` and `held` fields included: whoever can run it on the far machine can write an event of any weight into that inbox.
The boundary is the access to the far machine (the `ssh` key in `cmd`), not the command.
