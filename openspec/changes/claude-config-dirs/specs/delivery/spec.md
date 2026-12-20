## MODIFIED Requirements

### Requirement: The bridge reads a harness's stores in one place
Everything the *bridge* reads from Claude Code's directories — the transcript path of a session id, the title, the first working directory, the session registry, the tail of a transcript, the parse of the session list — SHALL be read by one module.
That module SHALL read every Claude Code configuration directory in use: the process's own (`CLAUDE_CONFIG_DIR`, else `~/.claude`), each provider folder's own (`<config home>/providers/<provider>/claude`, existing directories) and the main `~/.claude`.

`AIMOST_CLAUDE_CONFIG_DIRS` (`os.pathsep`) replaces that list after the first.
No other module of the *[bridge](../../../../../docs/glossary.md#bridge)* locates a transcript or parses the session list.
A session id found in several configuration directories SHALL resolve to its most recently written transcript; the per-session title cache SHALL follow that copy.

The session list SHALL be `claude agents --json` asked of each configuration directory with its own `CLAUDE_CONFIG_DIR` and merged into one list; a query that does not answer SHALL leave the list unanswered.
The configuration directory of a role's live session SHALL be the one whose session registry (`sessions/*.json`) lists it; for a closed role, the root of its session's transcript.
A closed launch of a role, and a message to its live session, SHALL address the session in its own configuration directory when it is not the main `~/.claude`: the launch environment SHALL carry the session's `CLAUDE_CONFIG_DIR`, also when it keeps only listed variables; a shadowing claude *adapter* SHALL get no such variable.

Hooks SHALL read through that module and not through the *[adapter](../../../../../docs/glossary.md#adapter)* discovery finds, so that an *adapter* file cannot slow or break a hook.
The module reads the title incrementally with a cache, never the whole transcript on a tool call.

#### Scenario: one reader
- **WHEN** the *bridge*'s sources are scanned for a glob over `projects/*/<id>.jsonl` or a read of `sessions/*.json`
- **THEN** only the one module has them
Test: `tests/test_adapters.py` (Seam.test_only_one_module_reads_the_claude_stores)

#### Scenario: another config directory
- **WHEN** `CLAUDE_CONFIG_DIR` points to another directory
- **THEN** the hooks' role lookup, the dispatcher's directory lookup and the last-action reader all read it
Test: `tests/test_hooks.py` (RoleName), `tests/test_activity.py`

#### Scenario: the directory list variable replaces the provider folders
- **WHEN** `AIMOST_CLAUDE_CONFIG_DIRS` names another directory that holds a transcript, while a provider folder exists too
- **THEN** the *bridge* reads the process's own directory and that directory only, and finds the transcript there
Test: `tests/test_adapters.py` (ProviderDirs.test_the_dir_list_variable_replaces_the_provider_folders)

#### Scenario: the same session id in two config directories
- **WHEN** the same session id has a transcript in the main and in a provider's directory, and the provider's copy becomes newer with a new title
- **THEN** the transcript lookup takes the newest copy, and the cached title follows it
Test: `tests/test_adapters.py` (ProviderDirs.test_a_duplicate_session_id_resolves_to_its_newest_copy_and_the_title_follows)

#### Scenario: a role map entry written from a provider root
- **WHEN** a hook of a session in a provider's directory records its role in the role map, and the *bridge* later reads the map from the main directory
- **THEN** the entry is found among the roots' map files and the role's session is resolved to it
Test: `tests/test_adapters.py` (ProviderDirs.test_a_role_map_entry_written_in_a_provider_root_is_read_from_the_main_one)

#### Scenario: a session in a provider's config directory
- **WHEN** a session's transcript and its live-session registry entry are under `<config home>/providers/go-a/claude` while the process's environment has no `CLAUDE_CONFIG_DIR`
- **THEN** the store finds its transcript, title, newest session of the title, live start directory and configuration directory, and the *adapter*'s `find` answers its session id
Test: `tests/test_adapters.py` (ProviderDirs.test_a_session_in_a_provider_dir_is_found_without_claude_config_dir)

#### Scenario: the session list over every config directory
- **WHEN** the main `~/.claude` lists one live session and a provider's config directory lists another, and one of the directories does not answer
- **THEN** the merged list holds the rows of both directories, and a list the command did not answer for is `None`
Test: `tests/test_adapters.py` (ProviderDirs.test_the_agents_list_is_asked_of_every_config_dir_and_merged, ProviderDirs.test_a_config_dir_that_does_not_answer_gives_no_list)

#### Scenario: a closed role in a provider's config directory is resumed there
- **WHEN** a closed role's session lives in a provider's config directory and the dispatcher's own is the main one
- **THEN** the launch environment carries the session's `CLAUDE_CONFIG_DIR`, and the courier and the model messenger run with that directory; a role whose session is in the main directory gets no override
Test: `tests/test_adapters.py` (ProviderDirs.test_a_closed_role_in_a_provider_dir_is_resumed_in_its_dir, ProviderDirs.test_a_session_in_the_main_dir_needs_no_config_dir, ProviderDirs.test_the_courier_and_model_messenger_get_the_sessions_config_dir)

#### Scenario: a live session's directory is its registry's
- **WHEN** a live session of the role is listed in a provider directory's session registry while a newer leftover transcript of the role lies in the main directory, and the launch environment is listed-only
- **THEN** the role's configuration directory is the provider's, and the launch environment carries it even when it keeps only listed variables
Test: `tests/test_adapters.py` (ProviderDirs.test_a_live_sessions_registry_entry_picks_its_config_dir, ProviderDirs.test_a_listed_launch_environment_keeps_the_dispatchers_own_config_dir)

#### Scenario: a shadowing claude adapter is left alone
- **WHEN** the *adapters* directory holds its own `claude.py` and a role has a session in a provider's directory
- **THEN** the launch environment carries no `CLAUDE_CONFIG_DIR` from the *bridge*'s Claude stores
Test: `tests/test_adapters.py` (ProviderDirs.test_a_shadow_claude_adapter_gets_no_config_dir)
