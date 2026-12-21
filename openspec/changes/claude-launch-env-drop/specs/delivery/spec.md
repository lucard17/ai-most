## MODIFIED Requirements

### Requirement: A launch of an adapter starts in an environment the dispatcher chose
The dispatcher SHALL start every launch of an *[adapter](../../../../../docs/glossary.md#adapter)*, closed or detached, in one environment built by one rule, chosen by the *[owner](../../../../../docs/glossary.md#owner)* with `AIMOST_LAUNCH_ENV`:

- `all` (the default) — the dispatcher's whole environment except the provider and credential variables of the *adapters* in use, the variables the role's *adapter* names in `DROP_ENV`, and the names or prefixes the *owner* lists in `AIMOST_LAUNCH_ENV_DROP`.
- `listed` — only the *bridge*'s own variables (`PATH`, `PYTHONPATH`, `AIMOST_*`), the *owner*'s session environment, the names or prefixes the *owner* lists in `AIMOST_LAUNCH_ENV_KEEP`, and no variable the role's *adapter* names in `DROP_ENV`.
- The session environment of `listed`: `HOME`, `USER`, `LOGNAME`, `SHELL`, `LANG`, `LC_*`, `TZ`, `TMPDIR`, `XDG_*`, `SSH_AUTH_SOCK`, `DBUS_SESSION_BUS_ADDRESS`, `DISPLAY`, `WAYLAND_DISPLAY`, `XAUTHORITY` and the proxy variables `HTTP_PROXY`, `HTTPS_PROXY`, `NO_PROXY` in either case.

In both, `AIMOST_ROLE` names the role, and a provider or credential variable of an *adapter* in use is never passed, even when a keep list names it.
A name list is separated by commas or spaces, and a name ending in `*` is a prefix.

The default passes everything else because a *[harness daemon](../../../../../docs/glossary.md#harness-daemon)* that such a launch starts passes its environment on to every session it hosts later, the *owner*'s own included.
What a session needs differs between machines (an ssh agent, a proxy, a company's certificates, a temporary directory); `listed` is for an *owner* who wants nothing unlisted to pass.
`docs/adapters.md` SHALL state both rules, the default lists and examples of variables a machine may need to keep.

The provider a role's session runs on SHALL be selected by the role's settings (`--settings`, the file that `AIMOST_WAKE_SETTINGS` resolves for the role, `AIMOST_WAKE_ARGS`), never by process variables of the launch.
A harness that hosts the session in a *harness daemon* does not pass the launching process's gateway variables on to the session.
The entry's own `cmd` keeps the dispatcher's environment with the `AIMOST_WAKE_*` variables (its documented shape), and the launches of the messenger and the courier keep the environments the requirements about them give.

An *adapter* MAY name its harness's provider and credential variables (`PROVIDER_ENV`, names and prefixes; the bundled `claude` names `ANTHROPIC_*`, `CLAUDE_CODE_USE_*`, `AWS_BEARER_*` and `CLAUDE_CODE_OAUTH_TOKEN`).
When the dispatcher's own environment carries such a variable of an *adapter* in use, it SHALL log once at start the names — never the values — and that launches of *adapters* do not pass them on.

An *adapter* MAY also name variables that its launches MUST NOT receive (`DROP_ENV`, names and prefixes, matched in either case; the bundled `claude` names the proxy variables `HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY` and `NO_PROXY`).
Such a variable SHALL be dropped from the launch environment of the roles of that *adapter* alone, in both rules and even when a keep list names it, while the roles of other *adapters* still get it.
The bundled `claude` *adapter* names the proxy variables because Claude Code reaches its providers directly, while a proxy in the dispatcher's unit is kept there for another harness (`codex`).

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

#### Scenario: an adapter keeps the dispatcher's proxy away from its roles
- **WHEN** `AIMOST_LAUNCH_ENV` is not set, the dispatcher's environment carries `HTTPS_PROXY` and `SSH_AUTH_SOCK`, and the launch environments of a `claude` role and of a `codex` role are built
- **THEN** the `claude` role's environment holds no proxy variable and keeps `SSH_AUTH_SOCK`, while the `codex` role's holds the proxy and `SSH_AUTH_SOCK`
Test: `tests/test_dispatch.py` (LaunchEnv.test_the_claude_adapter_drops_the_dispatchers_proxy, LaunchEnv.test_the_drop_is_the_adapters_own_and_holds_under_a_keep_list)

#### Scenario: a keep list does not bring a dropped variable back
- **WHEN** `AIMOST_LAUNCH_ENV` is `listed`, `AIMOST_LAUNCH_ENV_KEEP` is `HTTPS_PROXY, ALL_PROXY, UNIT_ONLY_VAR`, and the dispatcher's environment carries all three, with a `claude` role and a `codex` role
- **THEN** the `claude` launch holds `UNIT_ONLY_VAR` and no proxy variable, and the `codex` launch holds all three
Test: `tests/test_dispatch.py` (LaunchEnv.test_the_drop_is_the_adapters_own_and_holds_under_a_keep_list)

#### Scenario: the two launch paths agree
- **WHEN** one role is launched by a *[liveness](../../../../../docs/glossary.md#liveness)* *adapter* and another by a fire-and-forget *adapter*
- **THEN** the two processes' environments are the same mapping except for `AIMOST_ROLE`
Test: `tests/test_dispatch.py` (LaunchEnv.test_closed_and_detached_launches_share_one_environment)

#### Scenario: an own command keeps its environment
- **WHEN** a role's entry carries a `cmd`, `AIMOST_LAUNCH_ENV` is `listed`, and the dispatcher's environment holds a variable outside the list
- **THEN** the command sees that variable and the `AIMOST_WAKE_*` variables
Test: `tests/test_dispatch.py` (LaunchEnv.test_an_own_command_keeps_the_dispatcher_environment)

### Requirement: The idle wake is sent through a local courier, not a model
The dispatcher SHALL wake a live idle session by running `claude -p` against the courier, a *[bridge](../../../../../docs/glossary.md#bridge)*-side server that stands in for the model.
It listens on the loopback interface only, in a thread of the dispatcher, on a random port written to a settings file of its own (mode 0600, one per dispatcher process, so a second process never rewrites the file of the running one) with a dummy key.
It answers one scripted turn — load the `SendMessage` tool when the tool list lacks it, send the message the dispatcher asked for to the named session, and end with `done`, or with `error: …` when the tool result's `success` is not true.

The harness process itself executes the tool, so the message carries the harness's own sender authentication.
The courier launch SHALL carry its own `--settings` only, with an environment that offers no real credential (no `ANTHROPIC_*` variable, no OAuth token, no cloud-provider switch, no proxy variable of the bundled `claude` *adapter*'s `DROP_ENV`).
The courier launch SHALL NOT read the *owner*'s user settings (`--setting-sources project`), and its settings file SHALL blank every credential and provider switch of the harness, so that nothing in the *owner*'s own settings can authenticate or redirect the call.
No prompt of a wake SHALL reach any provider.

The model messenger's `claude -p` launch SHALL drop the same proxy variables as the courier's, the `DROP_ENV` of the bundled `claude` *adapter*.
`AIMOST_WAKE_COURIER=model` SHALL restore the model messenger for every idle wake; any other value, or none, is the courier.
The dispatcher SHALL take the outcome of an idle wake from the courier's verdict, not from the exit code of `claude -p`.

#### Scenario: an idle session is woken with no model
- **WHEN** a live idle session has unread events and the dispatcher wakes it
- **THEN** the fake `claude` makes three requests to the courier (`ToolSearch`, `SendMessage`, the final text), the target receives "N new in inbox — /inbox" with the wake prefix, the log says "message", and nothing reaches a provider
Test: `tests/test_dispatch.py` (Courier.test_an_idle_wake_goes_through_the_courier)

#### Scenario: the model messenger by choice
- **WHEN** `AIMOST_WAKE_COURIER=model` is set
- **THEN** the idle launch is the model messenger with the role's flags, and the courier is not started
Test: `tests/test_dispatch.py` (Courier.test_the_model_messenger_by_choice)

#### Scenario: no credential is offered
- **WHEN** the dispatcher's environment carries `ANTHROPIC_API_KEY`, an OAuth token and a role's `--settings` resolver
- **THEN** the courier launch's environment has none of them, and its `--settings` is the courier's own file
Test: `tests/test_dispatch.py` (Courier.test_the_courier_launch_carries_no_credential_and_no_role_settings)

#### Scenario: no proxy is offered to the courier or the model messenger
- **WHEN** the dispatcher's environment carries `HTTPS_PROXY` and `NO_PROXY` and the dispatcher wakes a live idle session, once through the courier and once through the model messenger (`AIMOST_WAKE_COURIER=model`)
- **THEN** neither `claude -p` launch carries a proxy variable, and the wake is delivered as without it
Test: `tests/test_dispatch.py` (Courier.test_the_courier_and_the_model_messenger_drop_the_dispatchers_proxy), `tests/test_wakecourier.py` (Start.test_the_launch_environment_drops_the_proxy_the_claude_adapter_names)

#### Scenario: the owner's settings carry a credential or a provider switch
- **WHEN** the *owner*'s `settings.json` `env` carries a bearer token, a cloud-provider switch with a base URL, or a base URL, and a real `claude` is run at the courier with `AIMOST_LIVE_CLAUDE=1`
- **THEN** the verdict is `target`, nothing reaches the provider and the courier saw no credential other than the dummy key
Test: `tests/test_live_claude.py` (Live.test_the_owners_settings_cannot_authenticate_or_redirect_the_courier) — skipped unless `AIMOST_LIVE_CLAUDE=1`; the unit side is `tests/test_wakecourier.py` (Start.test_the_settings_blank_every_credential_and_switch_the_owners_settings_may_carry, Start.test_the_launch_does_not_read_the_owners_user_settings)

#### Scenario: a second dispatcher process
- **WHEN** a second process (`aimost dispatch once`) starts a courier on the same state directory while the service runs
- **THEN** the service's settings file still carries the service's port and key, and the second process's file is gone when it exits
Test: `tests/test_wakecourier.py` (Start.test_a_second_process_on_the_same_state_directory_leaves_the_services_settings_alone)

#### Scenario: the live harness
- **WHEN** a real `claude` is run at the courier with `AIMOST_LIVE_CLAUDE=1`, once at a real idle peer and once at a name nobody has
- **THEN** the first verdict is `ok` and the second `target`, and the courier saw no credential other than the dummy key
Test: `tests/test_live_claude.py` (Live.test_wake_a_real_peer, Live.test_a_missing_target) — skipped unless `AIMOST_LIVE_CLAUDE=1`
