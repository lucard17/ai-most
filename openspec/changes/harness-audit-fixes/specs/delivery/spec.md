## MODIFIED Requirements

### Requirement: A role that cannot start is reported at once, by its own bot
For an *adapter* that reports *liveness*, the dispatcher SHALL ask the *adapter*'s `live` once a settle time after a resume (`AIMOST_WAKE_SETTLE_S`, 60 s by default), on its first pass after that time; an answer `none` with the *inbox cursor* not moved SHALL make the resume a failure of the role, reported at once — not after a streak.

A detached launch of an *adapter* with *liveness* (`WAKE_DETACHED`) SHALL arm that settle check the same way as a synchronous *[resume](../../../../../docs/glossary.md#resume)*; a fire-and-forget *adapter* without `live` MUST NOT be armed for it.

The report SHALL come from the role's own *bot*: a reply in the thread of every unread chat post that waits for the role, saying that the role could not start and that its *owner* is told, and one direct message to the *owner* naming the role, the post it could not answer and the *adapter*'s hint for starting the role by hand.
A repeated failure SHALL NOT repeat the report until new events arrive for the role; the retries keep their floor of the requirement "Waking an idle or closed session", and the failure counts toward the streak as before.
A role whose session is live at the settle time (idle, busy or waiting for a person), and a *liveness* query that does not answer, SHALL NOT be reported: the former is starting or working, the latter gives no verdict, and the check window judges it as today.

A role without its own *bot* reports through the relay's direct message to the *owner* only.

#### Scenario: the session is stopped at once
- **WHEN** a colleague mentions `ops`, the dispatcher resumes it, and the harness stops the session within seconds
- **THEN** about a minute after the resume the *bot* of `ops` replies in the colleague's thread that `ops` could not start and its *owner* is told, and the *owner* gets one direct message from the same *bot* with the start hint
Test: `tests/test_dispatch.py` (DeadResume.test_a_resume_that_died_is_reported_in_the_thread_and_to_the_owner)

#### Scenario: no new events, no new report
- **WHEN** the next resume of `ops` fails the same way and no new event has arrived
- **THEN** no new reply and no new direct message is sent
Test: `tests/test_dispatch.py` (DeadResume.test_a_second_failure_without_new_events_reports_nothing)

#### Scenario: the session lives but has not read yet
- **WHEN** at the settle time the *adapter* says the role is idle, busy or waiting, or the query does not answer
- **THEN** nothing is reported and the check window judges the wake as today
Test: `tests/test_dispatch.py` (DeadResume.test_a_live_session_is_not_reported)

#### Scenario: a detached resume that died at once
- **WHEN** an event waits for a role of an *adapter* that declares `WAKE_DETACHED`, the dispatcher starts it detached, and `live` answers `none` at the settle time while the cursor has not moved
- **THEN** it is a *resume* failure reported at once: the settle marker names the *adapter*, the log says the resume did not start, and no `adapter` streak is fed by the check window
Test: `tests/test_dispatch.py` (DetachedWake.test_a_detached_resume_that_died_is_caught_by_settle)

### Requirement: Setup checks and fixes the first-run chain
`aimost setup --check` SHALL verify the first-run chain of the *bridge* on this machine and print one line per failure, each naming the command that fixes it.
It SHALL verify the plugin installed and enabled in Claude Code and at its newest cache version, and each running *bridge* service started from the same code the plugin cache points at.
It SHALL verify the role admitted in `SESSIONS` and listed in the *wake registry*.
It SHALL verify the role's session settings accepting inbound messages (`crossSessionInbound`).

The Claude Code plugin requirement and the `crossSessionInbound` requirement SHALL apply only when at least one role of this machine or of the *wake registry* resolves to the bundled `claude` *adapter*.
A machine whose roles all run another *adapter* MUST NOT fail for a missing Claude Code plugin or inbound setting.
The role admitted in `SESSIONS` and listed in the *wake registry* stays checked for every machine.

`--check` SHALL also name it when the registry is written in a shape the running dispatcher cannot read (a migrated file under lagging code — exactly the state the registry requirement refuses to create at write time, which a later unit or cache rollback recreates), with `aimost setup --fix` as the repair.
The comparison has the registry requirement's reference — `install.unit_version` of the dispatch unit against `__version__` — and the shape the running dispatcher cannot read has a fixed floor.
That floor is the first release whose dispatcher reads a TOML registry, named in the check code as the constant `TOML_REGISTRY_FIRST_RELEASE` (the release that ships this change), not re-derived at run time.
Where the unit's version is unknown (no unit, launchd, a hand-run dispatcher) `--check` says it cannot tell rather than guessing.

`aimost setup --check` SHALL also say, for every bundled *adapter* and for every *adapter* a wake-registry entry names, which of the guards' harness facts it does not name — `WRITE_TOOLS`, `READ_TOOLS`, `role_of`, `turn_origin`, `refuse` — and what that leaves unguarded in plain words.
Without `WRITE_TOOLS` the peer guard is not enforced for that harness; without `role_of` no session of it is found to be a role and no guard applies.
Without `READ_TOOLS` a peer turn refuses every tool but the writing ones; without `turn_origin` the guards decide on the marks alone; without `refuse` a refusal has the Claude Code form.
It MUST NOT print a harness as guarded when its *adapter* lacks `WRITE_TOOLS` or `role_of`, and MUST exit non-zero for a harness left unguarded, as it does for any other gap.

Because hooks read those facts from bundled modules only, an *adapter* that is not bundled SHALL be reported unguarded for every fact, whatever its file defines, and the check MUST exit non-zero.

`aimost setup --fix` SHALL perform the idempotent half — rewrite a lagging service unit to the current code line and restart it, and add a missing wake-registry entry through the same write as `aimost wake add` (the registry keeps exactly one writer).
Then it SHALL print what it MUST NOT do for the person (writing Claude Code settings, the connection file, the *bot* token, server-side registration) as the exact commands to run.
It SHALL also refresh each bundled harness's *[shim](../../../../../docs/glossary.md#shim)* `code-root` (the `codex` and `mcode` ones) to the code line the plugin cache points at, without rewriting the hook commands.
The plugin's start-of-session `units` hook SHALL refresh both `code-root` files the same way.

#### Scenario: the units lag behind the plugin
- **WHEN** a service unit runs `PYTHONPATH` of an older release than the plugin cache
- **THEN** `--check` names the mismatch and `aimost setup --fix` rewrites the unit and restarts the service, once more `--check` passes
Test: `tests/test_setup.py` (a stale unit fixture)

#### Scenario: a wake word nobody ships
- **WHEN** `--check` runs on a machine without the plugin, or enabled but older than its cache
- **THEN** the failure line names the plugin install or update command
Test: `tests/test_setup.py` (a bare-install fixture)

#### Scenario: the session holds inbound messages
- **WHEN** the role's session settings leave inbound messages for a person to review
- **THEN** `--check` says so and names `crossSessionInbound` and the file to set it in; `--fix` does not write there
Test: `tests/test_setup.py` (a settings fixture)

#### Scenario: what fix refuses to do
- **WHEN** the role has no connection or no wake-registry entry
- **THEN** `--fix` adds the registry entry and prints the connection step as the exact command, touching no token and no connection file
Test: `tests/test_setup.py`

#### Scenario: a harness without the guard's facts
- **WHEN** the *wake registry* names the *adapter* `gemini`, which defines none of the five, and `--check` runs
- **THEN** it prints that the peer guard is not enforced for `gemini` sessions and that the guards there decide on the marks alone, and the exit status is non-zero, as for any other gap
Test: `tests/test_setup.py` (GuardCheck.test_an_unguarded_harness_is_named)

#### Scenario: the bundled adapters name their facts
- **WHEN** `--check` runs with the bundled `claude` and `codex` *adapters* only
- **THEN** it prints no line about unguarded harnesses
Test: `tests/test_setup.py` (GuardCheck.test_bundled_adapters_are_guarded)

#### Scenario: a mcode-only machine without the Claude plugin
- **WHEN** the machine has a role with a *bot* whose registry entry names the `mcode` *adapter*, no Claude Code plugin is installed, and the Claude settings carry no `crossSessionInbound`
- **THEN** `--check` exits 0 and prints no failure about the plugin or `crossSessionInbound`
Test: `tests/test_setup.py` (FirstRun.test_mcode_only_machine_needs_no_claude_plugin_or_inbound_gate)

#### Scenario: a codex-only machine without the Claude plugin
- **WHEN** the machine has only a `codex` role and no Claude Code plugin or `crossSessionInbound` setting
- **THEN** `--check` exits 0 and prints no failure about the plugin or `crossSessionInbound`
Test: `tests/test_setup.py` (FirstRun.test_codex_only_machine_needs_no_claude_plugin_or_inbound_gate)

#### Scenario: a claude role still needs the plugin and inbound gate
- **WHEN** a role's entry resolves to the `claude` *adapter* and the plugin is missing or `crossSessionInbound` is not `accept`
- **THEN** `--check` reports the missing plugin command or the `crossSessionInbound` setting and exits non-zero
Test: `tests/test_setup.py` (FirstRun.test_a_claude_role_keeps_the_plugin_and_inbound_gate_required)

#### Scenario: a third-party adapter is never reported guarded
- **WHEN** the registry names a non-bundled *adapter* whose file defines all five guard facts
- **THEN** `--check` reports every fact missing for it, says hooks read bundled modules only, and exits non-zero
Test: `tests/test_setup.py` (GuardCheck.test_a_third_party_adapter_with_all_the_facts_is_still_unguarded, GuardCheck.test_each_missing_fact_has_its_own_line)

#### Scenario: the mcode code-root follows a plugin update
- **WHEN** the plugin cache moves to a new code root and `aimost setup --fix` or the `units` hook runs
- **THEN** `<config>/mcode/code-root` names the new code and the hook commands and *shim* are unchanged
Test: `tests/test_mcode_setup.py` (Refresh.test_refresh_moves_the_code_root_and_keeps_hooks_and_shim, Refresh.test_firstrun_fix_moves_the_mcode_code_root, Refresh.test_units_hook_moves_the_mcode_code_root, Refresh.test_refresh_writes_nothing_where_the_block_was_never_set_up)

### Requirement: A [harness adapter](../../../../../docs/glossary.md#adapter) owns the way its sessions launch
A harness *[adapter](../../../../../docs/glossary.md#adapter)* is named knowledge of one coding-agent harness.
Given a role name it returns the command that resumes that role's session and the directory to run it in.
Only when the harness can say it, it also tells whether the session is live, which sessions of the harness are live, and how a live idle one is told to read its inbox.

**Capabilities.** The interface names what the *[bridge](../../../../../docs/glossary.md#bridge)* needs from a harness as capabilities, each one an optional function:
- the state of the role's session (`live`, `sessions`);
- delivery to a live idle session (`nudge`);
- bringing back a closed one (`wake`);
- finding which harness session the role is (`find`);
- the hint of how the *[owner](../../../../../docs/glossary.md#owner)* starts it by hand (`hint`).

A function an *adapter* does not have is a shape of its harness, never a failure.
Delivery at the end of a turn (the *bridge*'s Stop hook holding the turn while events wait) is likewise a shape: a harness whose hooks cannot hold the stop gets its events at its next turn or by `nudge`.
The dispatcher asks what an *adapter* can do and MUST NOT branch on which harness it is, by name or by any property of one harness: not for *[liveness](../../../../../docs/glossary.md#liveness)*, not for the nudge, not for the list of sessions.

**A harness with nothing.** A harness with none of state, delivery and bringing back still works.
Its own hooks read the inbox on the role's next turn, and the events are delivered fire-and-forget.
An *adapter* without `wake` answers a closed role as `None` does — "nobody to wake" with the *adapter*'s hint.

**The answers.**
- `live(name)` answers `none`, `idle`, `busy` or `waiting`, or `None` when the query did not answer.
  `idle` is the *adapter*'s word that the session may be told to read its inbox now, so an *adapter* whose harness shows a session busy after its turn ended answers `idle` for it.
  A failed or unanswered *[liveness](../../../../../docs/glossary.md#liveness)* query MUST NOT answer `none`: the `mcode` *adapter* answers `None` when its tmux query times out or fails, and `none` when tmux is absent, has no server or session, or has no matching window.
- `sessions()` answers the harness's live sessions as a list of rows, or `None` when the query did not answer.
  Each row has `name`, `status` (`idle`, `busy` or `waiting`), `waiting_for`, `cwd`, `background` (nobody reads its terminal) and `role_session` (it was started as an agent role).
  The *bridge* ignores a field it does not know.
- A harness without `sessions` has no *[bot](../../../../../docs/glossary.md#bot)* status, no waiting *[reminder](../../../../../docs/glossary.md#reminder)* and no `chat` default for its sessions, which is a shape.
- `nudge(name, text, *, fallback=False)` tells a live idle session to read its inbox.
  It answers `ok`, `target` (the session is not there) or `fault` (the way itself is broken), alone or with a one-line note for the *owner*'s alert.
- After a `fault` the dispatcher calls `nudge` again with `fallback=True` when the *adapter*'s signature accepts that; an *adapter* without `nudge` leaves a live session to its own hooks.

An *adapter* with no second way SHALL accept the `fallback` keyword, run nothing and answer `fault` with a note instead of answering `ok`.
The `mcode` *adapter* types only into a tmux window; its `nudge` answers `fault` when tmux does not answer and `target` when it has no window of that name.
The `mcode` *adapter*'s `hint` SHALL include `--relaunch on` in its `aimost wake add` command, like the `codex` hint.

**The nudge.** How a nudge travels is the *adapter*'s own: the contract names no mechanism, and the dispatcher MUST NOT start the courier, a model run or any harness's program to deliver one.
That a nudge worked is harness-neutral: the role's *[inbox cursor](../../../../../docs/glossary.md#inbox-cursor)* moved, judged by the dispatcher whatever the *adapter* answered.
The streaks, the alerts, the floors and the order of the two tries stay with the dispatcher.

**Only through the functions.** The dispatcher MUST reach a session of any harness, Claude Code included, only through these functions: it MUST NOT read a harness's session list, registry or transcripts itself.
Whatever module discovery finds under a harness's name — a file in the *adapters* directory shadowing the bundled one included — is the one whose functions the dispatcher asks.

**What the session is told.** The dispatcher hands the entry's `model` and `args` and the count of unread events to the *adapter*.
The *adapter* maps them where its harness expects them (each harness names its model flag differently) and composes what the session is told to read — its own *[wake](../../../../../docs/glossary.md#wake)* word, carried however that harness takes it.
`claude` resumes with the plugin's command by its full name, `/ai-most:inbox`: a bare `/inbox` given as the first prompt of a background resume (`claude --bg --resume`) is not resolved to the plugin's command, and the session answers "Unknown command".
The unread count rides in the words only of *adapters* whose wake word names it.

**Fire-and-forget.** An *adapter* without *liveness* is fire-and-forget: the dispatcher relies on the session reading its inbox, and absence of *liveness* is a shape of a harness, not a failure.
A fire-and-forget launch is started detached: the dispatcher starts the command and does not await it or judge its exit code.
The *inbox cursor* is the whole proof, and no launch timeout applies to it (the short timeout and its verdict stay with black-box `cmd` entries).

**Before the hand-off.** A detached launch reports only what is observable before the hand-off: the *adapter* pre-checks that its harness executable exists.
Its absence is an `adapter` wake failure of that role, named in the log, because enqueuing a transient unit whose process never starts reports success.
After the hand-off the cursor verdict is the whole judge.

**The streak.** The streak counts launch failures, and one new cursor rule:
- for a harness that reports *liveness* today's rule holds: a resume that started and never read its inbox leaves the streak alone (only a failed launch counts);
- for a harness that cannot report *liveness* the cursor is the only evidence, so a detached `adapter` wake whose cursor did not move within the check window counts toward the streak as an `adapter` failure of that role.

**The bundled *adapters*.** The *bridge* SHALL bundle an *adapter* for every harness it ships support for, as the fallback that lets it work without any plugin.
They are `claude` (the session registry and transcripts of Claude Code) and `codex` (the sessions recorded by that CLI, resumed with `codex exec resume`).
The bundled `claude` *adapter* keeps the *bridge*'s own resume, *liveness* and nudge; the nudge is its private implementation, the courier and the model messenger, which work because Claude Code has a cross-session message tool, and no other *adapter* uses them.
It takes on nothing from the life of a session — no work home, no tab, no choice of surface — which belongs to whoever installs an *adapter* of their own under that name.

**Minimal.** The bundled set is minimal and stays minimal: a launch a `cmd` entry can express is expressed by a `cmd` entry.
An *adapter* — bundled or third-party — earns its place only by the answers a `cmd` cannot give: *liveness*, resolution of the role's name, the *adapter*'s own hint.
A launch surface a person chooses (a tab manager, a remote shell) is that person's *adapter*, discovered exactly like any other — the *bridge* ships no surface preferences.

**Resolving the role.** The *adapter* resolves the role to the harness's own session only through what the *bridge* itself recorded, not through the harness's memory.

**The codex map.** The `codex` *adapter* keeps its own map of role to session under the *bridge*'s state directory, and a resume resolves through that map alone.
The map has two writers: an *adapter* resume keeps the entry it resolved through, and a codex session joins the map when it first speaks to the *bridge* through its hook — the hook names the session and the role.
A session that never spoke to the *bridge* has no entry in the map and is no session of that name for the *bridge*.

**The codex directory.** A codex session is recorded in the directory it was started in, and a resume sees it only from that directory, so a codex entry pins it in its `args` (e.g. `-C <dir>`).
A resume with no pinned directory is reported as no session of that name, not as a guess.

**No session in the map.** When the map holds no session for the role, the role is reported the way an unlisted role is — the "nobody to wake" direct message carrying the *adapter*'s hint as the start command — and resuming whatever the harness recorded last would wake somebody else's session.
A role of a fire-and-forget harness is treated as closed — its events wait for its own hooks or for the closed launch.

**Discovery and failure.** *Adapters* are discovered in order: `$AIMOST_ADAPTERS_DIR`, then `~/.config/aimost/adapters/`, then the bundled ones; a third-party *adapter* needs no base class and no version pin.
An *adapter* that fails to load or raises SHALL leave its role unwoken with a one-line reason in the dispatch log and MUST NOT stop the dispatcher or other roles.
The failure counts toward the streak that "A streak of the same wake failure alerts the *owner* once" DMs the *owner* about.

#### Scenario: a harness the bridge never heard of
- **WHEN** a wake entry names an *adapter* importable only from `$AIMOST_ADAPTERS_DIR`
- **THEN** the role is woken by that *adapter*'s command, and no *bridge* code changed for it
Test: `tests/test_adapters.py` (FixtureAdapter)

#### Scenario: a harness with no live-session list
- **WHEN** a `codex` role is closed and gets unread events
- **THEN** the dispatcher runs the resume command once and relies on the inbox read, not on a *liveness* check
Test: `tests/test_adapters.py` (CodexAdapter)

#### Scenario: the harness has a capability the bridge never anticipated
- **WHEN** an *adapter* module carries optional capabilities the dispatcher does not implement (a context budget, a sandbox placement, anything added after this requirement)
- **THEN** the dispatcher uses what it knows and the *adapter* still loads and wakes; a capability becomes dispatcher-visible only when a new requirement names it
Test: `tests/test_adapters.py` (FixtureAdapter)

#### Scenario: no codex session behind the role's name
- **WHEN** a `codex` role is closed and the *adapter*'s map of role to session holds no session for that name — it was never resumed by the *adapter* and never spoke to the *bridge* through its hook — whatever the harness itself recorded
- **THEN** the role is not woken and the *owner*'s "nobody to wake" DM carries the *adapter*'s hint; the harness's most recent session is never resumed in its place
Test: `tests/test_adapters.py` (CodexAdapter)

#### Scenario: a detached launch that started but never read
- **WHEN** a fire-and-forget *adapter*'s wake launched cleanly and the *inbox cursor* stayed put within the check window, attempt after attempt
- **THEN** each such wake is an `adapter` failure of that role toward the streak, while a NOT-read resume of a *liveness* harness (a `claude` resume included) still leaves the streak alone
Test: `tests/test_dispatch.py` (WakeAlert)

#### Scenario: an adapter file shadows the bundled claude adapter
- **WHEN** `$AIMOST_ADAPTERS_DIR` holds a `claude.py` whose `live` answers `busy` for a role while `claude agents` shows it idle
- **THEN** the dispatcher treats the role as busy; and with a `claude.py` that has no `live` the role is treated as closed and fire-and-forget
Test: `tests/test_adapters.py` (Shadow)

#### Scenario: an unlisted role
- **WHEN** a role that is not in the *[wake registry](../../../../../docs/glossary.md#wake-registry)* has unread events, and the installation names no default *adapter*
- **THEN** its *liveness* is asked of the *adapter* discovery finds under the name `claude`, as for a listed role that names no *adapter*

#### Scenario: the installation's default adapter
- **WHEN** `AIMOST_DEFAULT_ADAPTER=codex` is set, a role `foo` is not in the *wake registry* and has unread events, and a second role `bar` is listed with no *adapter* named
- **THEN** both are asked of the *adapter* discovery finds under the name `codex`, and the "nobody to wake" DM of a closed `foo` carries the `codex` hint, never `claude -n foo`; an entry naming `claude` still uses `claude`
Test: `tests/test_adapters.py` (Shadow)

#### Scenario: the installation's default relaunch
- **WHEN** `AIMOST_DEFAULT_RELAUNCH=on` is set, and unread events arrive for two listed closed roles, one entry with no `relaunch`, the other with `relaunch = "warn"`
- **THEN** the first is resumed and the second is not launched and earns the "nobody to wake" DM with the start hint; with the setting absent the first is not launched either (`warn`); an unlisted role is never launched by this setting
Test: `tests/test_dispatch.py` (Wake) Test: `tests/test_adapters.py` (Shadow)

#### Scenario: five roles, one query
- **WHEN** five roles of the bundled `claude` *adapter* have unread events in one *[dispatcher pass](../../../../../docs/glossary.md#dispatcher-pass)*
- **THEN** `claude agents --json` is run once, and the answers of `live` and `sessions` of that pass come from that one list
Test: `tests/test_dispatch.py` (Wake)

#### Scenario: the nudge verdicts
- **WHEN** an *adapter*'s `nudge` answers `target`, then `fault`
- **THEN** the first is a failure of kind `-p` and nothing else is run; the second is a failure of kind `courier`, and `nudge(..., fallback=True)` is called when the *adapter* accepts the keyword
Test: `tests/test_dispatch.py` (Courier)

#### Scenario: a harness other than Claude Code has a nudge
- **WHEN** a live idle session of an *adapter* that is not `claude` and has `nudge` has unread events
- **THEN** the dispatcher asks that *adapter*'s `nudge`, starts no courier and runs no `claude`, and judges the nudge by the *inbox cursor*
Test: `tests/test_dispatch.py` (Courier)

#### Scenario: a harness without a nudge
- **WHEN** a live idle session of an *adapter* that has `live` but no `nudge` has unread events
- **THEN** nothing is sent to it and the log says its own hooks deliver
Test: `tests/test_adapters.py` (FixtureAdapter)

#### Scenario: a closed Claude Code session is resumed with the plugin's full command name
- **WHEN** a closed role of the bundled `claude` *adapter* has unread events and its entry allows *[relaunch](../../../../../docs/glossary.md#relaunch)*
- **THEN** the launch line ends with `/ai-most:inbox`, not with a bare `/inbox`, and a turn started by it counts as a *[wake](../../../../../docs/glossary.md#wake)*
Test: NEW — `tests/test_adapters.py` (ClaudeAdapter wake line), `tests/test_turn_origin.py` (the namespaced command is a wake)

#### Scenario: mcode liveness when no tmux window can exist
- **WHEN** the `mcode` *adapter*'s `live` finds no tmux binary, no tmux server or session, or no window named like the role
- **THEN** `live` answers `none` and `nudge` answers `target`
Test: `tests/test_adapters.py` (Mcode.test_no_tmux_or_no_session_is_an_answered_no_window, Mcode.test_tmux_answering_with_no_matching_window_is_still_none, Mcode.test_no_window)

#### Scenario: mcode liveness when the tmux query fails
- **WHEN** the `mcode` *adapter*'s `live` query times out or exits with an error
- **THEN** `live` answers `None`, not `none`, and `nudge` answers `fault`
Test: `tests/test_adapters.py` (Mcode.test_tmux_not_answering_is_no_answer_not_closed)

#### Scenario: a mcode nudge asks for a fallback
- **WHEN** the dispatcher calls the `mcode` *adapter*'s `nudge` with `fallback=True` after a courier fault
- **THEN** it answers `fault` with a note naming tmux as the only way, and tmux is never called
Test: `tests/test_adapters.py` (Mcode.test_a_fallback_ask_returns_fault_and_touches_nothing)

#### Scenario: tmux fails while nudging
- **WHEN** the `mcode` *adapter*'s `nudge` runs and tmux does not answer
- **THEN** it answers `fault`, not `target`
Test: `tests/test_adapters.py` (Mcode.test_nudge_tmux_failure_is_fault)

#### Scenario: the mcode start hint registers the role resumable
- **WHEN** the `mcode` *adapter*'s `hint` prints the `aimost wake add` command
- **THEN** the command carries `--relaunch on`
Test: `tests/test_adapters.py` (Mcode.test_wake_without_session)

### Requirement: A launch of an adapter starts in an environment the dispatcher chose
The dispatcher SHALL start every launch of an *[adapter](../../../../../docs/glossary.md#adapter)*, closed or detached, in one environment built by one rule, chosen by the *owner* with `AIMOST_LAUNCH_ENV`.
With `all` (the default) that is the dispatcher's whole environment except the provider and credential variables of the *adapters* in use and the names or prefixes the *owner* lists in `AIMOST_LAUNCH_ENV_DROP`.
With `listed` it is only the *bridge*'s own variables (`PATH`, `PYTHONPATH`, `AIMOST_*`), the *owner*'s session environment and the names or prefixes in `AIMOST_LAUNCH_ENV_KEEP`.
The *owner*'s session environment is `HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG`, `LC_*`, `TZ`, `TMPDIR`, `XDG_*`, `SSH_AUTH_SOCK`, `DBUS_SESSION_BUS_ADDRESS`, `DISPLAY`, `WAYLAND_DISPLAY`, `XAUTHORITY` and the proxy variables `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` in either case.

In both, `AIMOST_ROLE` names the role, and a provider or credential variable of an *adapter* in use is never passed, even when a keep list names it.
A name list is separated by commas or spaces, and a name ending in `*` is a prefix.
The default passes everything else because a *[harness daemon](../../../../../docs/glossary.md#harness-daemon)* that such a launch starts passes its environment on to every session it hosts later, the *owner*'s own included.
What a session needs differs between machines (an ssh agent, a proxy, a company's certificates, a temporary directory); `listed` is for an *owner* who wants nothing unlisted to pass.

`docs/adapters.md` SHALL state both rules, the default lists and examples of variables a machine may need to keep.

The provider a role's session runs on SHALL be selected by the role's settings (`--settings`, the file that `AIMOST_WAKE_SETTINGS` resolves for the role, `AIMOST_WAKE_ARGS`), never by process variables of the launch: a harness that hosts the session in a *harness daemon* does not pass the launching process's gateway variables on to the session.
The entry's own `cmd` keeps the dispatcher's environment with the `AIMOST_WAKE_*` variables (its documented shape), and the launches of the messenger and the courier keep the environments the requirements about them give.

An *adapter* MAY name its harness's provider and credential variables (`PROVIDER_ENV`, names and prefixes).
The bundled `claude` names `ANTHROPIC_*`, `CLAUDE_CODE_USE_*`, `AWS_BEARER_*` and `CLAUDE_CODE_OAUTH_TOKEN`; the bundled `codex` names `OPENAI_*` and `LLM_API_KEY`; the bundled `mcode` names `MINIMAX_*`.
When the dispatcher's own environment carries such a variable of an *adapter* in use, it SHALL log once at start the names — never the values — and that launches of *adapters* do not pass them on.

#### Scenario: a gateway in the dispatcher's unit
- **WHEN** `AIMOST_LAUNCH_ENV` is not set, the dispatcher's environment carries `ANTHROPIC_BASE_URL`, `ANTHROPIC_API_KEY`, `SSH_AUTH_SOCK` and an unrelated unit variable, and a closed `claude` role is resumed
- **THEN** the process the launch starts has neither `ANTHROPIC_*` variable, holds `SSH_AUTH_SOCK`, the unrelated variable and `AIMOST_ROLE` with the role's name, and the start-up log named the two provider variables without their values (the `claude` *adapter* names them)
Test: `tests/test_dispatch.py` (LaunchEnv.test_a_closed_launch_drops_the_provider_variables_and_keeps_the_rest, LaunchEnv.test_the_start_up_line_names_provider_variables_never_values)

#### Scenario: the owner drops a variable
- **WHEN** `AIMOST_LAUNCH_ENV_DROP` is `DISPLAY, GTK_*` and the dispatcher's environment carries `DISPLAY` and `GTK_MODULES`
- **THEN** the launched process has neither
Test: `tests/test_dispatch.py` (LaunchEnv.test_the_owner_drops_a_variable)

#### Scenario: only the listed variables
- **WHEN** `AIMOST_LAUNCH_ENV` is `listed`, `AIMOST_LAUNCH_ENV_KEEP` is `NODE_EXTRA_CA_CERTS, ANTHROPIC_BASE_URL`, and the dispatcher's environment carries both, `SSH_AUTH_SOCK` and an unrelated variable
- **THEN** the launched process holds `NODE_EXTRA_CA_CERTS` and `SSH_AUTH_SOCK`, and neither the unrelated variable nor `ANTHROPIC_BASE_URL`
Test: `tests/test_dispatch.py` (LaunchEnv.test_only_the_listed_variables)

#### Scenario: the two launch paths agree
- **WHEN** one role is launched by a *liveness* *adapter* and another by a fire-and-forget *adapter*
- **THEN** the two processes' environments are the same mapping except for `AIMOST_ROLE`
Test: `tests/test_dispatch.py` (LaunchEnv.test_closed_and_detached_launches_share_one_environment)

#### Scenario: an own command keeps its environment
- **WHEN** a role's entry carries a `cmd`, `AIMOST_LAUNCH_ENV` is `listed`, and the dispatcher's environment holds a variable outside the list
- **THEN** the command sees that variable and the `AIMOST_WAKE_*` variables
Test: `tests/test_dispatch.py` (LaunchEnv.test_an_own_command_keeps_the_dispatcher_environment)

#### Scenario: codex and mcode provider variables are stripped and named
- **WHEN** the registry names `codex` and `mcode` roles, the dispatcher's environment carries `OPENAI_API_KEY`, `LLM_API_KEY`, `MINIMAX_SUB_KEY` and an unrelated variable, and a launch is built once in `all` and once in `listed` mode
- **THEN** the launch holds neither provider nor credential variable in either mode, the start-up log names each variable once without its value, and the unrelated variable is logged not at all
Test: `tests/test_dispatch.py` (LaunchEnv.test_codex_and_mcode_provider_env_are_stripped_in_both_modes, LaunchEnv.test_the_start_up_line_names_codex_and_mcode_provider_variables_once)

### Requirement: A tool can ask whether the bridge knows a role and would wake it
`aimost inbox known <role>… [--json]` SHALL answer for each named role, reading only:
- `inbox` — whether the role has an inbox;
- `in_registry` — whether the *[wake registry](../../../../../docs/glossary.md#wake-registry)* has an entry for it;
- `relaunch` — the entry's *[relaunch](../../../../../docs/glossary.md#relaunch)* with the installation's default applied, or none for a role not in the registry;
- `adapter` — the *adapter* the role would be woken through;
- `has_resume_session` — whether that *adapter* finds a session to *[resume](../../../../../docs/glossary.md#resume)*, none when the *adapter* has no `find` or did not answer;
- `live` — the *adapter*'s answer whether a session of the role is live now (`idle`, `busy`, `waiting` or `none`), none when the *adapter* has no *liveness* or did not answer;
- `wakes_closed` — true when a closed session of the role would be resumed, that is when it is in the registry with `relaunch` `on` and the *adapter* finds a session.

The exit code SHALL be 0 when every named role has `wakes_closed` true, 1 when one has not, and 2 for a usage error; `--json` SHALL print one object per role in the order given, and the text form SHALL name, for each role that would not be woken, the reason and the *owner*'s command that changes it.
The command MUST NOT write a file, change the registry, launch a session or post anything: whether a closed role is brought back stays the *owner*'s `relaunch`, and a tool that hands work to roles tells the *owner* instead of getting around it.
A *liveness* probe SHALL be read-only: a missing lock file or its state directory MUST NOT be created by reading, and an existing held lock SHALL still answer it is held.

#### Scenario: a role ready to be woken
- **WHEN** `ops` has an inbox, an entry with `relaunch = "on"`, and the `claude` *adapter* finds its session
- **THEN** `aimost inbox known ops --json` prints `inbox`, `in_registry`, `has_resume_session` and `wakes_closed` true with `relaunch` `on` and `adapter` `claude`, and the exit code is 0
Test: `tests/test_inbox.py` (InboxKnown.test_ready_role)

#### Scenario: a role the owner has not let be brought back
- **WHEN** `ops` is in the registry with `relaunch = "warn"`
- **THEN** the exit code is 1 and the text form says that a closed `ops` is not resumed and names `aimost wake add ops --relaunch on`
Test: `tests/test_inbox.py` (InboxKnown.test_warn_role_is_not_woken_and_owner_command_named)

#### Scenario: a role the bridge has never seen
- **WHEN** `nobody` has no inbox, no entry and no session
- **THEN** the exit code is 1, `inbox` and `in_registry` are false, and the text form says that the role has never been started and how to start it once
Test: `tests/test_inbox.py` (InboxKnown.test_unknown_role)

#### Scenario: it changes nothing
- **WHEN** the command is run for any roles
- **THEN** the inbox directory, the registry and the *adapter*'s sessions are as they were, and nothing was launched
Test: `tests/test_inbox.py` (InboxKnown.test_it_changes_nothing_and_launches_nothing)

#### Scenario: a live role is told apart
- **WHEN** `ops` has a live idle session and `relaunch = "warn"`
- **THEN** `aimost inbox known ops --json` prints `live` `idle` and `wakes_closed` false, and the exit code is 1: `live` does not change the answer about a closed session
Test: `tests/test_inbox.py` (InboxKnown.test_live_is_the_adapters_answer, InboxKnown.test_live_does_not_change_the_exit_code)

#### Scenario: known on an mcode role writes nothing
- **WHEN** `aimost inbox known` asks about an `mcode` role whose ACP worker lock and directory do not exist
- **THEN** the answer names the `mcode` *adapter*, and neither the lock file nor its directory is created
Test: `tests/test_inbox.py` (InboxKnown.test_mcode_live_read_creates_no_lock_or_directory), `tests/test_mcode_acp.py` (Worker.test_a_missing_lock_is_a_read_only_probe)

#### Scenario: an existing held lock still reads as held
- **WHEN** an `mcode` ACP worker holds the role's lock file
- **THEN** the read-only probe answers it is held and `live` answers `busy`
Test: `tests/test_mcode_acp.py` (Worker.test_a_running_worker_is_live), `tests/test_adapters.py` (Mcode.test_a_worker_holding_the_lock_is_busy)
