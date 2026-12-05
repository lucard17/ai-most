# Closed launches of a daemon-hosted harness: an explicit environment, a verdict on a session that died, an honest memory bound

## Why

Five defects of launching background sessions were brought to the owners on 05.12; three of them have a part in this repo, and the other two (and the rest of the third) belong to the session tooling next to the bridge (hand-off note, not repo text).
The shared fact behind all of them is how Claude Code runs a `--bg` session: the `claude --bg` command is a client that hands the session to a daemon and exits with 0. The daemon is started on demand by whichever `claude --bg` comes first (the harness's own log calls its origin `transient`), exits five seconds after its last client, spawns every session itself, and takes the session's environment from its own process and from the settings files — not from the client that asked.
The dispatcher's closed launch of the `claude` adapter is such a client, and the delivery spec and the code treat it as if it were the session.

What goes wrong today:

- The provider of a role travels to a daemon-hosted session only in a settings file.
  A gateway given as process variables is not passed on, and the harness stops the session with "No LLM gateway" (the harness's daemon log carries thirteen such stops between 30.11 and 02.12).
  The dispatcher starts the `claude` adapter's launch with its whole environment (`wake_run` with no `env`), while a detached launch gets a short allowlist: two launches of one bridge, two environments, nobody chose the first.
- The dispatcher counts `claude --bg` exiting 0 as a successful resume and resets the role's failure streak at once (`wake_ok(name, "resume")`).
  A session that the daemon stops a few seconds later is invisible to the streak by design ("a resume that started and never read its inbox leaves the streak alone"), so a role that can never start is retried every fifteen minutes forever and its owner is never told.
- The launch runs inside `systemd-run --scope` with `MemoryMax=4G`, and the code comment says the cap exists so the dispatcher's own service cap would not kill the woken session.
  The scope holds the client only.
  If that client is the one that starts the daemon, the daemon and every session it spawns until it exits land in the scope (a wake scope on the owner's machine has stayed active for a week around a stray child of a session); if the daemon is already up the session is not in the scope at all.
  The cap bounds either nothing or unrelated sessions together, and the canon says nothing on it.

## What changes

- One function builds the environment of every adapter launch, closed and detached alike: the same allowlist, and a documented rule that a provider is selected by the role's settings (`--settings`, the role's `AIMOST_WAKE_SETTINGS` resolver), never by process variables.
  A black-box `cmd` entry keeps the dispatcher's environment as documented.
  The dispatcher says once at start when its own environment carries gateway or credential variables, naming them (never their values) and saying that closed launches do not pass them on.
- A resume by an adapter that reports liveness gets a verdict on the session itself: when the check window ends with the cursor not moved and the adapter's `live` saying `none`, the resume is a failure of the role (the streak counts it, the log names it), no longer "started, nothing to say".
  A query that does not answer gives no verdict.
- An adapter may declare that its launch only hands the session to a daemon (`HANDS_OFF`; `claude` does).
  The dispatcher then runs the client in its own scope without a memory cap — the isolation from the dispatcher's service cgroup stays, the cap that bounded the wrong thing goes — and the delivery spec states what the cap does and does not bound.

## Impact

- Affected spec: `delivery` (ADDED: three requirements; the sentence about the scope in "A harness adapter owns the way its sessions launch" is untouched, the new requirement narrows it for hands-off adapters).
- Affected code: `src/aimost/dispatch.py` (`wake_run`, `_detached_env`, the resume branch and `verify`), `src/aimost/adapters/__init__.py` and `claude.py` (`HANDS_OFF`), `docs/adapters.md`; tests in `tests/test_dispatch.py`.
- Behaviour a person can see: a role whose resumed session dies at once alerts its owner after the streak threshold; a gateway in the dispatcher's unit environment no longer rides into closed launches; `AIMOST_WAKE_MEM` applies to detached units and `cmd` entries only.
- Not here: the liveness check of `aia tab bg`, the terminal identity of a session, `self-compact` of a background session (the session tooling's), and the memory ceiling of the daemon itself (a harness matter) — see the hand-off in design.md, "Outside this repo".
