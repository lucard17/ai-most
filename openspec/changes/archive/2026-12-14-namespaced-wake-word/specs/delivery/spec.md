## MODIFIED Requirements

### Requirement: A [harness adapter](../../../../../../docs/glossary.md#adapter) owns the way its sessions launch
A harness *[adapter](../../../../../../docs/glossary.md#adapter)* is named knowledge of one coding-agent harness.
Given a role name it returns the command that resumes that role's session and the directory to run it in.
Only when the harness can say it, it also tells whether the session is live, which sessions of the harness are live, and how a live idle one is told to read its inbox.

**Capabilities.** The interface names what the *[bridge](../../../../../../docs/glossary.md#bridge)* needs from a harness as capabilities, each one an optional function:
- the state of the role's session (`live`, `sessions`);
- delivery to a live idle session (`nudge`);
- bringing back a closed one (`wake`);
- finding which harness session the role is (`find`);
- the hint of how the *[owner](../../../../../../docs/glossary.md#owner)* starts it by hand (`hint`).

A function an *adapter* does not have is a shape of its harness, never a failure.
Delivery at the end of a turn (the *bridge*'s Stop hook holding the turn while events wait) is likewise a shape: a harness whose hooks cannot hold the stop gets its events at its next turn or by `nudge`.
The dispatcher asks what an *adapter* can do and MUST NOT branch on which harness it is, by name or by any property of one harness: not for *[liveness](../../../../../../docs/glossary.md#liveness)*, not for the nudge, not for the list of sessions.

**A harness with nothing.** A harness with none of state, delivery and bringing back still works.
Its own hooks read the inbox on the role's next turn, and the events are delivered fire-and-forget.
An *adapter* without `wake` answers a closed role as `None` does — "nobody to wake" with the *adapter*'s hint.

**The answers.**
- `live(name)` answers `none`, `idle`, `busy` or `waiting`, or `None` when the query did not answer.
  `idle` is the *adapter*'s word that the session may be told to read its inbox now, so an *adapter* whose harness shows a session busy after its turn ended answers `idle` for it.
- `sessions()` answers the harness's live sessions as a list of rows, or `None` when the query did not answer.
  Each row has `name`, `status` (`idle`, `busy` or `waiting`), `waiting_for`, `cwd`, `background` (nobody reads its terminal) and `role_session` (it was started as an agent role).
  The *bridge* ignores a field it does not know.
- A harness without `sessions` has no *[bot](../../../../../../docs/glossary.md#bot)* status, no waiting *[reminder](../../../../../../docs/glossary.md#reminder)* and no `chat` default for its sessions, which is a shape.
- `nudge(name, text, *, fallback=False)` tells a live idle session to read its inbox.
  It answers `ok`, `target` (the session is not there) or `fault` (the way itself is broken), alone or with a one-line note for the *owner*'s alert.
- After a `fault` the dispatcher calls `nudge` again with `fallback=True` when the *adapter*'s signature accepts that; an *adapter* without `nudge` leaves a live session to its own hooks.

**The nudge.** How a nudge travels is the *adapter*'s own: the contract names no mechanism, and the dispatcher MUST NOT start the courier, a model run or any harness's program to deliver one.
That a nudge worked is harness-neutral: the role's *[inbox cursor](../../../../../../docs/glossary.md#inbox-cursor)* moved, judged by the dispatcher whatever the *adapter* answered.
The streaks, the alerts, the floors and the order of the two tries stay with the dispatcher.

**Only through the functions.** The dispatcher MUST reach a session of any harness, Claude Code included, only through these functions: it MUST NOT read a harness's session list, registry or transcripts itself.
Whatever module discovery finds under a harness's name — a file in the *adapters* directory shadowing the bundled one included — is the one whose functions the dispatcher asks.

**What the session is told.** The dispatcher hands the entry's `model` and `args` and the count of unread events to the *adapter*.
The *adapter* maps them where its harness expects them (each harness names its model flag differently) and composes what the session is told to read — its own *[wake](../../../../../../docs/glossary.md#wake)* word, carried however that harness takes it.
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
- **WHEN** a role that is not in the *[wake registry](../../../../../../docs/glossary.md#wake-registry)* has unread events, and the installation names no default *adapter*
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
- **WHEN** five roles of the bundled `claude` *adapter* have unread events in one *[dispatcher pass](../../../../../../docs/glossary.md#dispatcher-pass)*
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
- **WHEN** a closed role of the bundled `claude` *adapter* has unread events and its entry allows *[relaunch](../../../../../../docs/glossary.md#relaunch)*
- **THEN** the launch line ends with `/ai-most:inbox`, not with a bare `/inbox`, and a turn started by it counts as a *[wake](../../../../../../docs/glossary.md#wake)*
Test: NEW — `tests/test_adapters.py` (ClaudeAdapter wake line), `tests/test_turn_origin.py` (the namespaced command is a wake)
