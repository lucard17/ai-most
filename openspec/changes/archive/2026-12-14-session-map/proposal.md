# The bridge remembers which session is a role: `session-map`

## Why

To *[wake](../../../../docs/glossary.md#wake)* a closed session the *[bridge](../../../../docs/glossary.md#bridge)* needs its id, and the only place that ties a role's name to a session is the session's own transcript.
On 10.12 the lookup searched every transcript of the machine for the title, about 30 seconds a role over 13 GB, inside the pass that wakes everyone; the dispatcher stopped waking for an hour.
An index of titles made a repeated lookup cheap, but its first build still reads the whole tree, and it keeps one entry for every transcript ever written.
Yet every turn of a role's session already runs the *bridge*'s hooks, which know the session id, the role and the directory: the *bridge* can simply remember them.

## What changes

- The *bridge* keeps a map, one entry per role: the id of the session that last ran a hook under that role, the directory it started in and the time.
  A hook run of a session whose latest name is the role writes its entry, and only when the session id changed; the time is the time of that write.
  The start directory, not the current one: a session changes directory many times, and the current one would rewrite the map on every change and move the admission by directory.
- A lookup of a closed session by role reads the map first.
  The entry is taken only if that session's latest name is still the role, read from the end of its transcript, and no other session changed since the entry has the role as its latest name; a renamed-away, a deleted or an outdated entry falls through.
- The index of titles stays as the fallback, for a role the map has no valid entry for (a role whose session never ran a hook since this release).
- The rule of the requirement does not change: the role's session is the newest session whose latest name is the role; the map is the fast way to it.

## Impact

- Affected specs: `delivery` (the requirement "A role's session is the one whose latest name is the role" modified).
- Affected code: `src/aimost/claude_store.py` (the lookup), `src/aimost/hooks.py` (the entry written on a hook run), `src/aimost/connections.py` (the directory of a role).
- Affected tests: `tests/test_adapters.py` (Find), `tests/test_connections.py` (SessionCwd), `tests/test_hooks.py`, `tests/test_dispatch.py`.
- Deployment: a release of the plugin and a restart of the *bridge*'s services; nothing to set.
