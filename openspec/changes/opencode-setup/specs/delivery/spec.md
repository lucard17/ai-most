## ADDED Requirements

### Requirement: `aimost setup --opencode` writes the plugin, its hook entry and the skills
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL install its OpenCode V2 side with `aimost setup --opencode`.
It writes the hook *[shim](../../../../../docs/glossary.md#shim)* `<config>/opencode/aimost-hook` with its `code-root` next to it.
It renders the plugin file `<config>/opencode/plugin/index.js` from `opencode-plugin/index.js`, with the *shim*'s path and the *bridge*'s config and state directories filled in.
It adds the plugin directory to `"plugins"` of OpenCode's config (`~/.config/opencode/opencode.json(c)`; `$AIMOST_OPENCODE_HOME`, else `$XDG_CONFIG_HOME/opencode`), and copies the skills `inbox`, `remind` and `session-mode` into `<config>/opencode/skills/<name>/SKILL.md`.

A config that is not plain JSON (JSONC with comments) or whose `plugins` is not a list MUST NOT be rewritten: the command SHALL refuse, print the entry to add by hand and exit non-zero.
A config that is plain JSON or an empty file SHALL be merged so the *owner*'s entries stay as they are.

Every write of the config file SHALL be preceded by a `<file>.aimost-<UTC>.bak` backup and done by atomic replace; the plugin file, the *shim* and the skills SHALL be written by atomic replace; a second run that finds everything current SHALL write nothing.

`aimost setup --opencode --remove` SHALL remove only the *bridge*'s plugin entry, plugin file, *shim* and the skill files whose text matches the shipped ones; a skill that differs SHALL be left, named, and the run SHALL exit non-zero.
The hook *shim* MUST stay silent where the code its `code-root` names is gone.

`aimost setup --check` SHALL report the opencode lines where OpenCode is on the machine.
It SHALL exit non-zero for a config without the *bridge*'s plugin entry, a plugin file that is missing or stale, a missing or broken *shim*, stale skills, or `aimost` out of a login shell's reach.
A role entry without `--cwd` or `--relaunch on` SHALL be a warning naming the fixing command.
When no role of the wake list runs on opencode and the config carries no *bridge* entry, the check SHALL pass with a note that the plugin is not needed yet.

`aimost setup --fix` and the hook `units` SHALL move the plugin's `code-root` to this code and re-render the plugin, never to an older version than the one `code-root` names.

#### Scenario: setup writes the config entry, the plugin, the shim and the skills
- **WHEN** `aimost setup --opencode` runs on a machine whose config lists another plugin and other keys
- **THEN** the config keeps the *owner*'s plugin and keys and gains the *bridge*'s directory, the plugin file carries the *shim*'s path and the *bridge*'s directories with no placeholder left, the *shim* is executable with `code-root`, and the three *bridge* skills sit in `<config>/opencode/skills`; a second run writes nothing and names the backup before every first write
Test: `tests/test_opencode_setup.py` (ConfigFile.test_empty, ConfigFile.test_owner_entries_kept_and_the_entry_appended, ConfigFile.test_twice_is_a_no_op, PluginFile.test_the_plugin_is_rendered_with_the_paths_filled_in, Shim.test_the_shim_and_its_code_root, Skills.test_setup_installs_the_bridge_skills_and_remove_takes_them_out)

#### Scenario: a JSONC config with comments is refused untouched
- **WHEN** the config is `opencode.jsonc` with comments, or the `plugins` value is not a list, or the file is not JSON
- **THEN** the command exits non-zero, prints the entry to add by hand, and leaves the file and the backups as they were; an `.jsonc` file that is plain JSON is edited in place
Test: `tests/test_opencode_setup.py` (ConfigFile.test_jsonc_with_comments_is_refused_and_never_rewritten, ConfigFile.test_jsonc_without_comments_is_edited_in_place, ConfigFile.test_invalid_json_refused, ConfigFile.test_a_plugins_value_that_is_not_a_list_is_refused)

#### Scenario: remove takes only the bridge's files
- **WHEN** `aimost setup --opencode --remove` runs over a config with the *owner*'s plugins and a skill the *owner* edited
- **THEN** the *bridge*'s entry, plugin file and matching skills go, the *owner*'s plugins and the edited skill stay, and the run names the file it left
Test: `tests/test_opencode_setup.py` (ConfigFile.test_remove_takes_only_the_bridge_entry, ConfigFile.test_remove_drops_an_empty_plugins_key, Skills.test_setup_rewrites_a_changed_skill_and_remove_leaves_it)

#### Scenario: the check names what is missing and the refresh follows the code
- **WHEN** `aimost setup --check` runs with the plugin current, with a stale or missing plugin file, with a broken *shim*, with a stale skill, or without `aimost` in a login shell, and `aimost setup --fix` runs after an update
- **THEN** the current setup passes, each gap is a failure naming `aimost setup --opencode`, a role entry without `--cwd` or `--relaunch on` is a warning, and the refresh moves `code-root` and re-renders the plugin without going back to an older version
Test: `tests/test_opencode_setup.py` (Check.test_current_entry_passes, Check.test_a_stale_plugin_file_fails, Check.test_a_broken_shim_fails, Check.test_a_changed_skill_is_stale, Check.test_aimost_not_in_a_login_shell_fails, Check.test_a_role_without_cwd_or_relaunch_is_a_warning, Refresh.test_refresh_moves_the_code_root_and_re_renders_the_plugin, Refresh.test_refresh_never_goes_back_to_an_older_version)

#### Scenario: the wheel carries the plugin and the installed setup runs its hook
- **WHEN** a wheel built from the project is installed and `aimost setup --opencode` runs from it
- **THEN** the wheel and the sdist carry `opencode-plugin/index.js` and the opencode skills, the rendered plugin names the installed *shim*, and the installed *shim* runs `aimost-hook inbox --harness opencode`, joining the session to the map
Test: `tests/test_packaging.py` (Wheel.test_wheel_carries_the_hook_entry_and_skills_setup_needs, Wheel.test_sdist_carries_the_assets_and_a_wheel_built_from_it_keeps_them, Wheel.test_an_installed_wheel_sets_up_codex_and_mcode, CheckoutRoot.test_checkout_code_root_is_the_repository_root)

### Requirement: the OpenCode plugin carries the bridge's hooks into a session
The *[bridge](../../../../../docs/glossary.md#bridge)*'s OpenCode plugin SHALL run the *bridge*'s hooks (`aimost-hook <name> --harness opencode`) for a session whose role it knows, and pass the role as `AIMOST_ROLE`, since the shared service runs a session without the role's environment.
The role is the prompt's `metadata.role`, else the session's `metadata.role`, else the session map, else the session's title when it names a role the *bridge* knows (a role of the *[wake registry](../../../../../docs/glossary.md#wake-registry)* on opencode, or one with an inbox).
The role SHALL be joined to the map by the `inbox` hook of the session's first prompt.

A user prompt SHALL be labelled through the `inbox` hook: a wake when its text starts with the role's own wake prefix `aimost dispatch → <role>:` or the prompt's metadata names `source` `wake` (the hook input key `aimost_wake` says so), else the *[owner](../../../../../docs/glossary.md#owner)*'s.
A wake turn's unread events SHALL be appended to the prompt text; an *owner*'s turn SHALL get none at its prompt, and its events come at the turn's end.
A `/session-mode …` prompt SHALL be answered in place — in a session with no role too — the prompt text becoming the hook's reason, as the prompt hook cannot block a prompt.

A tool call SHALL pass `confirm-guard` and `quote-guard` (for `shell`) and `peer-guard` (for every tool) through `execute.before`; a refusal (exit code 2) SHALL be thrown as an error carrying the hook's stderr, which cancels the call and shows the model the reason.
A hook that fails otherwise (a missing *shim*, a timeout) SHALL leave the call to the harness.
Urgent mid-turn events from `execute.after` SHALL go into the next model request as a system block, once.
The shell of a role's session SHALL get `AIMOST_ROLE`; a session known not to be a role, and a shell that names no session of a location with more than one, SHALL NOT.

The end of a turn (`session.execution.succeeded`, `…failed`, `…interrupted`) SHALL be a `Stop` of the `inbox` hook: a block reason SHALL be sent as a follow-up prompt of the same session with `metadata: {"aimost": "inbox"}`, which the plugin SHALL NOT label again.
Only the setup of the session's own location SHALL act on its end, because the event subscriptions reach every location's setup.

The *[adapter](../../../../../docs/glossary.md#adapter)*'s `nudge` SHALL post `metadata: {"role": <name>}` with the prompt.
`opencode` SHALL belong to the Codex family of hooks (`CODEX_FAMILY`): the same hook inputs and outputs, with lower-case tool names.

#### Scenario: a wake prompt hands the inbox and labels the turn
- **WHEN** a session of a role receives the dispatcher's wake prompt with a peer's post unread
- **THEN** the session joins the role's map, the turn is labelled `peer`, the event is in the prompt, the peer guard refuses a shell write outside scratch with exit code 2 and lets a read pass; an engine prompt with `metadata: {"source": "wake"}` is a wake even without the prefix, and a plain prompt is the *owner*'s
Test: `tests/test_hooks.py` (OpenCodeHookTest.test_a_prompt_joins_the_role_to_the_session_map, OpenCodeHookTest.test_a_wake_hands_the_inbox_and_a_peers_post_makes_the_turn_read_only, OpenCodeHookTest.test_an_engine_wake_prompt_without_the_prefix_is_a_wake, OpenCodeHookTest.test_the_same_prompt_without_the_wake_flag_is_the_owners_turn)

#### Scenario: the guards hold for an opencode turn
- **WHEN** the guards run with `--harness opencode`: an *owner*'s turn edits a file, a peer's turn edits, writes to scratch, calls `subagent`, runs a dangerous command from chat or quotes a backtick
- **THEN** the *owner*'s turn and the scratch write pass; the peer's edit and `subagent` are refused with exit code 2 and the reason on stderr; the dangerous command and the backtick are refused; with no `AIMOST_ROLE` the role resolves from the session map
Test: `tests/test_hooks.py` (OpenCodeHookTest.test_an_owner_turn_may_write_and_a_peer_turn_may_not, OpenCodeHookTest.test_confirm_guard_refuses_a_dangerous_command_from_chat, OpenCodeHookTest.test_quote_guard_refuses_a_backtick_in_a_double_quoted_post, OpenCodeHookTest.test_without_the_role_in_the_environment_the_map_names_it, OpenCodeHookTest.test_a_label_of_another_turn_does_not_hold_the_turn)

#### Scenario: the end of a turn hands the rest of the inbox
- **WHEN** an *owner*'s prompt leaves an *owner*'s event unread, and a wake turn gets an urgent event after a tool call
- **THEN** the prompt's hook hands nothing, `Stop` returns the event as a block reason and a second `Stop` finds nothing; the tool hook returns the urgent event as additional context and `Stop` repeats it once
Test: `tests/test_hooks.py` (OpenCodeHookTest.test_owner_prompt_gets_nothing_and_its_events_come_at_stop, OpenCodeHookTest.test_post_tool_use_hands_an_urgent_event_and_repeats_it_at_stop, OpenCodeHookTest.test_session_mode_is_answered_by_the_hook)

#### Scenario: the rendered plugin behaves over a mocked context
- **WHEN** the rendered plugin is driven under Node with a mocked plugin context and a fake hook *shim*
- **THEN** a wake prompt appends the inbox with the role and `aimost_wake` in the hook input and an *owner* prompt does not; `/session-mode` is answered in place also in a session with no role; only exit code 2 of a guard throws, a failing hook leaves the call; the urgent block is delivered once; the shell of a role's session gets `AIMOST_ROLE` and a session known not to be a role gets none; a `Stop` block reason becomes one marked follow-up prompt, deduplicated and only for the session's own location; a title is a role only when the *bridge* knows it
Test: `tests/test_opencode_plugin.py` (OpencodePluginTest.test_the_plugin_hooks_over_a_mocked_context)

#### Scenario: the nudge names the role to the plugin
- **WHEN** the *adapter* nudges a live session
- **THEN** the prompt body carries `metadata: {"role": <name>}` next to the wake text and the `queue` delivery
Test: `tests/test_adapters.py` (OpenCode.test_nudge_posts_the_wake_prompt_into_the_session)

#### Scenario: the setup is documented next to the adapter
- **WHEN** the bundled *adapters*' page is compared with the `opencode` column and `docs/opencode.md`
- **THEN** `docs/opencode.md` names the setup, the plugin, the skills and what the plugin does, and the `find`, `hint`, `nudge` and `refuse` cells name the plugin
Test: `tests/test_adapters.py` (BundledDocs, GuardFacts)
