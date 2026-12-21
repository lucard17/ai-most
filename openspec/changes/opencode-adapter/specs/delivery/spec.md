## ADDED Requirements

### Requirement: `opencode` is a bundled adapter over the shared service
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL bundle a fourth *[adapter](../../../../../docs/glossary.md#adapter)*, `opencode`, for OpenCode V2's shared background service.
The *adapter* SHALL resolve a role to its session only through its own map, `<state>/adapters/opencode-sessions.json`, a JSON object `{role: "ses_..."}`; the *adapter* reads the map and never picks the harness's newest session.
A session joins the map through `note_session(role, id)`: the first session to speak keeps the role and a second one naming the same role changes nothing.

The service SHALL be found through the discovery file `<state>/opencode/service.json` (`$AIMOST_OPENCODE_STATE_DIR`, else `$XDG_STATE_HOME/opencode`, else `~/.local/state/opencode`), whose `url` and `password` the *adapter* reads.
The API takes Basic auth `opencode:<password>`.
The *adapter* MUST NOT use a discovery file whose URL is not a loopback `http`/`https` URL with a password, and MUST NOT print the password.
The binary SHALL be `opencode2` by default (`$AIMOST_OPENCODE_BIN` overrides it), so V1 installed as `opencode` on `PATH` is never called.

A closed role SHALL be resumed with `<opencode> run --session <id> <entry args without --cwd> [-m <model>] <wake prompt>` from the directory pinned in the entry's `args` (`--cwd <dir>` or `--cwd=<dir>`).
The launch SHALL be detached (`WAKE_DETACHED`) and judged by the *[inbox cursor](../../../../../docs/glossary.md#inbox-cursor)*.
`wake` SHALL answer `None` without a map entry or without a pinned directory, and raise an `adapter` failure when the binary is not on `PATH`.

An entry `-m`/`--model` SHALL be kept and the entry's `model` SHALL NOT be added again.
The *[owner](../../../../../docs/glossary.md#owner)*'s global flags (`AIMOST_WAKE_ARGS`, `--settings`) SHALL NOT be applied and the first drop in a process SHALL be logged once.
The wake text SHALL be the full wake prompt, since OpenCode has no `/inbox` command.

`live(name)` SHALL answer `none` without a map entry or when the service answers 404 for the session; `waiting` while `GET /api/session/{id}/permission` or `GET /api/session/{id}/form` lists a pending item; `busy` while the id is in `GET /api/session/active`; `idle` otherwise.
It SHALL answer `None` when the discovery file is absent or unusable, or a query fails or answers HTTP other than 200. `nudge(name, text, *, fallback=False)` SHALL post `{"text": …, "delivery": "queue"}` to `POST /api/session/{id}/prompt`, rewriting the dispatcher's `/inbox` line into the wake text when it matches.
It SHALL answer `ok` on 2xx, `target` when the role has no session or the service answers 404, `fault` when the service is absent, does not answer or refuses otherwise; `fallback=True` SHALL answer `fault` and run nothing.

The *adapter* SHALL define no `sessions()` and no `held()`: the shared service offers no list of live sessions and no writer lock.
The guards' facts SHALL be `WRITE_TOOLS` = `shell` (`"shell"`), `write` and `edit` (the path in `path`), and `READ_TOOLS` = `read`, `glob`, `grep`, `webfetch`, `websearch`, `question`.
`role_of` SHALL answer `AIMOST_ROLE`, else the role whose session the hook input names in the map; `turn_origin` SHALL read the *[turn label](../../../../../docs/glossary.md#turn-label)* `<marks>/<role>.turn`; `refuse` SHALL answer the reason on stderr with exit code 2. `execute`, `subagent` and `skill` SHALL stay in neither tool list.
The *adapter* SHALL be documented in the `opencode` column of "The bundled *adapters*, exactly" and in `docs/opencode.md`; `aimost setup --opencode` and the plugin that carries the hooks are not part of this requirement.

#### Scenario: a mapped session resumes detached
- **WHEN** a role has an entry in the map and an entry in the *[wake registry](../../../../../docs/glossary.md#wake-registry)* with `--cwd` pinned
- **THEN** the launch is `opencode2 run --session <id> <args without --cwd> [-m <model>] <wake prompt>` from the pinned directory, detached; without a map entry or a pinned directory it is `nobody to wake` with the hint
Test: `tests/test_adapters.py` (OpenCode.test_wake_resumes_the_mapped_session_from_the_pinned_directory, OpenCode.test_wake_keeps_a_model_already_in_the_entry_args_and_accepts_cwd_equals, OpenCode.test_no_session_or_no_pinned_directory_is_nobody, OpenCode.test_a_missing_binary_is_a_streak_visible_adapter_failure)

#### Scenario: liveness comes from the service
- **WHEN** the role's session is asked of the fake service: present with no active execution and no pending item, then in the active list, then with a pending permission, then with an open form, then answered 404, then the service fails
- **THEN** `live` answers `idle`, `busy`, `waiting`, `waiting`, `none` and `None`; with no map entry it answers `none`, and a discovery file naming a non-loopback URL is never used
Test: `tests/test_adapters.py` (OpenCode.test_live_reads_the_service, OpenCode.test_live_no_answer_when_the_service_fails, OpenCode.test_live_none_without_a_session_or_a_service, OpenCode.test_a_service_file_outside_loopback_is_never_used)

#### Scenario: a nudge posts the wake prompt
- **WHEN** a live idle role is nudged with the dispatcher's `/inbox` line, and another with no session, a 404 answer, a 500 answer or `fallback=True`
- **THEN** the service gets `POST /api/session/{id}/prompt` with `{"text": <wake prompt>, "delivery": "queue"}`, and the verdicts are `ok`, `target`, `target`, `fault` and `fault`; without a service the verdict is `fault`
Test: `tests/test_adapters.py` (OpenCode.test_nudge_posts_the_wake_prompt_into_the_session, OpenCode.test_nudge_verdicts, OpenCode.test_nudge_fault_without_a_service)

#### Scenario: the map keeps the first session and says who the role is
- **WHEN** two sessions name one role through `note_session`, and a hook input carries a session id with no `AIMOST_ROLE`
- **THEN** the first session stays in the map, `find` answers it, `role_of` answers the role from the session id, `turn_origin` reads the *turn label* of the matching `turn_id`, and `refuse` answers stderr with exit code 2
Test: `tests/test_adapters.py` (OpenCode.test_the_map_is_the_first_session_and_role_of_reads_it_back, OpenCode.test_turn_label_and_refusal)

#### Scenario: the bundled table documents the new adapter
- **WHEN** the bundled *adapters* are compared with the `opencode` column of "The bundled *adapters*, exactly"
- **THEN** the column names exactly `wake`, `live`, `find`, `hint` and `nudge`, marks `sessions` and `held` absent, and the guard facts are named in the section
Test: `tests/test_adapters.py` (BundledDocs, GuardFacts)
