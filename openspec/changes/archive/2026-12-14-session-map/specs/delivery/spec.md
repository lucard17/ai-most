## MODIFIED Requirements

### Requirement: A role's session is the one whose latest name is the role
The session a role resolves to — for a resume, for the directory a resume runs in, and for any other lookup of a closed session by role — SHALL be the newest session whose latest name is the role.
A session that once carried the role's name and was renamed since MUST NOT be the role's session; a role with no such session is the "nobody to wake" case.
A transcript SHALL NOT be read whole to find the latest name.

**The map.** The *[bridge](../../../../../../docs/glossary.md#bridge)* SHALL keep one entry per role: the id of the session that last ran a hook of the *bridge* under that role, the directory it started in and the time.
A hook run of a session whose latest name is the role SHALL write its entry when the id differs from the stored one, and MUST NOT write otherwise.
The directory is where the session started, not the hook's current directory, which follows every change of directory a session makes; for one session it is fixed, so only a new id changes the entry.
A session that runs under the role without carrying its name, such as a child that inherited the role's variable, MUST NOT write the entry.

**A lost write.** Two sessions writing the map at once may lose one entry; that MAY cost a lookup among all transcripts, never a wrong session.

**The lookup.** A lookup SHALL read the map first and take its entry only when that session's latest name, read from the end of its transcript, is still the role, and no other session's transcript changed after the entry's time, or after that session's own transcript if it is older, has the role as its latest name.
Those transcripts are found by their modification time and checked through the index of titles, which reads only what was appended to a transcript since it last read it; one that cannot be read counts as carrying the role.
The entry's time is the time it was written.
Only a role without a valid entry SHALL be looked up among all transcripts; such a lookup MUST NOT run once per inbox in a pass of the dispatcher.

#### Scenario: a session renamed away from the role
- **WHEN** a session titled `ops` is renamed to `ops-old`, and no other session is titled `ops`
- **THEN** the role `ops` has no session: the *[owner](../../../../../../docs/glossary.md#owner)* gets the "nobody to wake" message with the start hint, and the renamed session is not resumed
Test: `tests/test_adapters.py` (ClaudeAdapter.test_a_renamed_session_is_not_the_role, Find.test_a_stale_entry_falls_back)

#### Scenario: a resumed copy
- **WHEN** a session titled `ops` was resumed into a new session that is a copy of it, and both transcripts end with the title `ops`
- **THEN** the newer of the two is the role's session
Test: `tests/test_adapters.py` (ClaudeAdapter.test_a_resumed_copy_ending_with_the_same_title_gives_the_newer, Find.test_an_older_session_of_the_role_is_not_a_rival)

#### Scenario: the directory of a renamed-away session
- **WHEN** the directory of role `ops` is looked up and only a renamed-away session carries the title `ops`
- **THEN** the lookup finds no directory and does not answer from a cache older than its lifetime
Test: `tests/test_connections.py` (SessionCwd.test_a_role_with_only_renamed_sessions_has_no_cwd, SessionCwd.test_a_renamed_away_answer_is_not_kept_past_the_cache_lifetime, SessionCwd.test_the_directory_of_a_role_comes_from_the_map)

#### Scenario: a closed role is found from the map
- **WHEN** the session of `deployer` ran a turn yesterday and was closed, and an event for `deployer` arrives today
- **THEN** the lookup reads the map and the end of that one transcript; of the other transcripts it reads only what was appended since the index of titles last read them
Test: `tests/test_adapters.py` (Find.test_a_closed_role_is_found_from_the_map, Find.test_a_corrupt_map_is_read_as_empty_and_rewritten, Find.test_a_stale_title_cache_does_not_vouch_for_the_entry), `tests/test_hooks.py` (InboxHook.test_a_role_session_writes_its_map_entry_once, InboxHook.test_a_session_without_a_role_writes_no_entry, InboxHook.test_a_session_under_aimost_role_with_another_title_writes_no_entry, InboxHook.test_a_failed_map_write_never_fails_the_hook, InboxHook.test_the_hook_never_builds_the_index_of_titles), `tests/test_dispatch.py` (SessionMap.test_a_pass_looks_each_role_up_among_all_transcripts_at_most_once)

#### Scenario: the map points to a renamed session
- **WHEN** the map's entry for `ops` names a session that was renamed to `ops-old` after its last hook run
- **THEN** the entry is not taken, and the lookup falls back to all transcripts
Test: `tests/test_adapters.py` (Find.test_a_stale_entry_falls_back)

#### Scenario: a newer session was renamed to the role
- **WHEN** the map's entry for `ops` names session A, and session B is renamed to `ops` later and has run no turn since
- **THEN** B is the role's session: its transcript changed after the entry's time and ends with `ops`
Test: `tests/test_adapters.py` (Find.test_a_newer_rename_wins_over_the_entry, Find.test_a_newer_session_of_the_role_before_the_entry_wins, Find.test_the_slack_reaches_a_transcript_just_older_than_the_entry, Find.test_an_unreadable_rival_is_taken_as_having_the_role)

#### Scenario: the map points to a deleted session
- **WHEN** the map's entry for `ops` names a session whose transcript was deleted
- **THEN** the entry is not taken, and the lookup falls back to all transcripts
Test: `tests/test_adapters.py` (Find.test_a_deleted_session_falls_back)
