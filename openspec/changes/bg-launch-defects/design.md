# Design — closed launches of a daemon-hosted harness

## Findings

Each item of the 05.12 plan line, to its root cause or to what was checked.
Evidence marked "read" was read in code or logs of the owner's machine; "observed" was seen in a running system; nothing was launched.

### 1. `aia tab bg` has no liveness check — session tooling's (not this repo)

Not reproducible as stated: `cmd_bg` does call `verify` (poll of `claude agents --json`, `tab.verify_timeout` 40 s) unless `--no-verify`.
The check is weak in four places, all in the session tooling: it passes on the first sight of a row, while the daemon stops a failed session within seconds; the `--resume` branch returns after "a session of this name exists" without any liveness check; the line "background <name>" is printed before the verdict; the client's exit code only covers the hand-off.
Hand-off note, not a part of this change.

### 2. The provider environment breaks a child launch with "No LLM gateway" — this repo, in part

Root cause, read: a daemon-hosted session gets its environment from the daemon and the settings files.
The harness's own message says it: "a gateway set in your shell isn't passed to a session opened from another folder" and "set your gateway's variables in the settings file's env block".
So a provider chosen by process variables of the launching process does not reach the session, and the session stops.
The bridge's launches, by their environment:

| Launch | Where | Environment today |
|---|---|---|
| closed adapter launch of a liveness adapter (`claude`) | `dispatch.py:876` `wake_run(...)` | `env=None`: the dispatcher's whole environment, every variable of its unit |
| detached adapter launch (`codex`, third-party) | `dispatch.py:891` `wake_detached` / `_detached_env` (`dispatch.py:328`) | allowlist: `PATH`, `PYTHONPATH`, `HOME`, `LANG`, `AIMOST_*`, `XDG_*`, plus `AIMOST_ROLE` |
| a `cmd` entry | `dispatch.py:823` | the dispatcher's whole environment plus `AIMOST_WAKE_*`, documented as a black box |
| the courier's `claude -p` | `wakecourier.launch_env` (`wakecourier.py:503`) | everything but `ANTHROPIC_*`, cloud switches, the OAuth token and `AIMOST_ROLE` |
| the model messenger `claude -p` | `dispatch.py:947` | `env=None`, by design: it runs on the role's provider through `--settings` (spec: "A resumed session is the same session") |
| `claude agents --json` | `dispatch.py:252` | inherited; a read, harmless |

The provider drop-in of the owner's unit carries the provider as `AIMOST_WAKE_ARGS=--settings <provider file>` (a settings file, the right carrier) and one helper variable; so the unit's variables are not the leak by themselves.
What is wrong is that the one launch that starts the harness's daemon inherits everything: the daemon takes the environment of the process that started it, and it serves every later session until it exits.
Whatever gateway variable a unit, a shell or a test ever puts into the dispatcher's environment (the owner runs with several providers, and the unit is re-pointed by hand — the drop-in on the machine was changed on 04.12) decides the provider of the daemon.
Read: nothing in the repo says which environment a closed launch gets; the canon is silent (the courier requirement scrubs credentials for the courier only).

Cannot be settled from here: which variables the daemon keeps from its own environment when it builds a session's (the harness removes some by prefix, the list is its own), and whether a gateway in the daemon's environment alone reproduces the stop.
A deterministic run needs a throwaway daemon and a live harness; Q4 asks for it.

### 3. `TERM` without `TERM_PROGRAM` — session tooling's and the workbench's (not this repo)

Not reproducible from this repo: no launch here sets either variable and the allowlist drops both.
Root cause found elsewhere, read: the workbench's launcher starts each multiplexer server as a user unit with `TERM=xterm-ghostty COLORTERM=truecolor` set by hand and no `TERM_PROGRAM`; every pane inherits that, and the harness chooses its terminal-specific behaviour (hyperlinks among it) by `TERM_PROGRAM`.
A daemon-hosted session has a pseudo-terminal of the daemon's making and no terminal emulator at all.
Hand-off note.

### 4. `self-compact` of a background session without `--bg-pty-host` — session tooling's (not this repo)

Root cause, read: the tooling decides "this session is in the background" by looking for `--bg`, `bg-spare` or `--bg-spare` in the arguments of the session's ancestors, and never for `--bg-pty-host`, which is what the daemon starts a session's pseudo-terminal host with; the daemon also puts `CLAUDE_CODE_SESSION_KIND=bg` and `CLAUDE_BG_BACKEND=daemon` into the session's environment.
A session the daemon spawned without a warm spare has no `--bg-spare` in its chain, so it is taken for an interactive one and `self-compact` ends in "not in zellij or tmux".
Which share of sessions it is: the daemon log shows 22 spawned against 317 claimed spares.
Hand-off note.

### 5. Background sessions outside the cgroup that bounds memory — this repo

Root cause, read and observed: `wake_run` (`dispatch.py:304`) wraps the client in `systemd-run --user --scope -p MemoryMax=4G`, for every closed launch.
A scope bounds the processes that are in it.
The `claude --bg` client exits at once; sessions are spawned by the daemon.
Two cases follow from where the daemon came from: the dispatcher's client started it (the daemon, all the sessions it spawns and a stray child of one of them are then inside the 4 G scope, sharing it, and an out-of-memory kill takes unrelated sessions together), or a daemon was already up from a tab or a shell (the session is in that daemon's cgroup and the scope is empty by the time the memory matters).
Observed: a wake scope for a `claude --bg` launch of 28.11 was still active on 05.12 holding one process, a helper that a session had started.
The harness's own log shows the daemon starting with origin `transient` forty-three times, so the first case is the ordinary one for the dispatcher.
The module comment ("not inside the dispatcher's service cgroup (its memory cap would kill the woken session)") is right about the service cgroup, and the dispatcher's service has a 512 MiB cap; it does not follow that a 4 G scope bounds the session.
Where the sessions of tabs sit: in the cgroup of the multiplexer's unit, which has its own ceiling (the workbench's, session tooling's concern).
The canon is silent: "A harness adapter owns the way its sessions launch" says detached launches get "the same memory cap" only in code comments.

## Decisions

### D1. One environment for adapter launches

`wake_run` takes `env` from the same builder as `wake_detached` when the launch is an adapter's; the allowlist grows by nothing.
`AIMOST_ROLE` is set in both (today only the detached path sets it; the closed claude path needs it as little as ever because the daemon does not pass the client's variables on — the adapter docs already say the role is the session's name).
A `cmd` entry keeps the whole environment: it is the owner's command, documented as a black box, and a provider of its own is one of the reasons to write one.
The model messenger and the courier stay as the canon has them.

Why an allowlist and not a denylist of provider variables: a denylist is a list of names the harness invents faster than the bridge can follow (the courier already carries three prefixes), and the allowlist is the shape the detached path chose in the previous change.
What an allowlist costs: a variable a role's settings helper needs from the environment is not passed (the owner's unit sets one for a key helper).
The helper runs in the session, which the daemon builds; the dispatcher's launch environment never reached it.
So the cost is nil for daemon-hosted sessions and real only for a third-party adapter, which gets the same `AIMOST_*` and `XDG_*` and may carry its own variables in its command (`env X=y …`).

The start-up note: the dispatcher logs one line when its own environment has a name that starts with `ANTHROPIC_`, `CLAUDE_CODE_USE_` or `AWS_BEARER_`, or is `CLAUDE_CODE_OAUTH_TOKEN` (the courier's list, one constant shared), saying closed launches do not pass them on and that the provider belongs in the role's settings.
Names only.

### D2. A resume has a verdict on the session

For an adapter with `live`, `verify` already runs at the end of the check window (300 s) for a `resume` launch.
Add to its not-read branch: ask `live(name)` once; `none` makes the resume a `resume` failure (the streak counts it, the log line says "the session is gone"), any other answer or no answer leaves it as today ("a resume that started and never read its inbox leaves the streak alone": a live session that has not read yet is a held message or a long turn, not a defect).
The kind stays `resume` so that the alert text and the cooldown already in the canon apply; the line differs.

Why not at launch plus a few seconds: the daemon's stop comes within seconds, but the dispatcher's pass is five seconds and a probe that sleeps would stall every other role; the existing window costs nothing new, and a newer launch judges the older one first (`armed` calls `verify(final=True)`), so no launch is left without a verdict.
What it costs: the owner hears of a dead role after five failed windows plus floors, about an hour and a quarter — the threshold is `AIMOST_WAKE_ALERT_N`, the same lever as for every kind.

### D3. The scope of a hands-off launch has no cap

An adapter module may define `HANDS_OFF = True`: its command only hands the session to something else and exits (the bundled `claude`).
For such a launch `wake_run` runs the command in `systemd-run --user --scope` as today but without `MemoryMax` and `MemorySwapMax`: the client leaves the dispatcher's service cgroup (the reason the scope exists) and no cap is claimed for what it does not bound.
Launches that are the session itself keep `AIMOST_WAKE_MEM`: the detached unit, a `cmd` entry, the messenger and the courier.
A third-party adapter that is hands-off without saying so keeps the cap, which is today's behaviour.

The memory bound of daemon-hosted sessions is the daemon's cgroup, which the bridge does not choose: it is whatever launched the daemon first.
Q3 asks whether the bridge should start the daemon itself in a unit with a ceiling; this change does not.

### D4. What is not changed

The relaunch policy, the 15-minute floor, the courier, the registry shape and the codex adapter's detached unit (its cap is real: the unit is the session) do not change.

## Outside this repo

The hand-off note for the session tooling's items (1, 3, 4) and for the company's tab tool is a plain-text file that the maintainer sends; it is not part of this change.
What could not be checked here by design: the company's tab tool.

## Open questions for the owners

All defaults were taken on 05.12 and await the owner.

- Q1. Does the allowlist (D1) apply to adapter launches only, with `cmd` entries and the messenger keeping the whole environment — default taken: yes — or should a `cmd` entry also lose the provider variables?
- Q2. Is a dead resume a `resume` failure judged at the end of the window (D2) — default taken: yes, no new timer — or does the owner want a short settle probe a few seconds after launch for a quicker alert at the cost of a second per-role state?
- Q3. Is dropping the cap for hands-off launches (D3) — default taken: yes — acceptable, or should the bridge start the daemon itself in a capped unit so that the sessions it wakes have a real bound?
  The second changes where the daemon lives for every session on the machine, tabs included.
- Q4. May a throwaway daemon with a gateway in its own environment be run once to settle the one open point of item 2 (which variables a daemon keeps)?
  Default taken: no, the allowlist is right either way.
- Q5. Is a start-up log line enough for the dispatcher's own gateway variables (D1) — default taken: yes — or should `aimost setup --check` also fail on them?
