## MODIFIED Requirements

### Requirement: A tool calls an allowed plugin's routes as the role's bot
`aimost api <METHOD> /plugins/<id>/<path> [--data -] [--timeout N]` SHALL make one request to the plugin route as the *bot* of the calling role, resolved as `aimost post` resolves it, with the body from standard input when `--data -` is given, and SHALL print the answer's body on standard output.
The exit code SHALL be 0 for a 2xx answer, 1 for 4xx, 2 for 5xx, a timeout or a network error, 3 for a call refused before the network, and 64 for a usage error.

The call MUST be refused before the network when the normalised path is not under `/plugins/<id>/` (a `..`
segment, an encoded slash or a full URL included), when `<id>` is not a line of the *owner* file `<config>/api-plugins` (a missing file allows no plugin), or when the role has no admitted *bot* and no read rule allows the gateway call.
The *bot*'s token MUST NOT appear in any output, and the command MUST NOT act as a person or press a post action.

#### Scenario: an allowed plugin answers
- **WHEN** `api-plugins` lists `ai-playbooks` and a session of `ops` runs `aimost api GET /plugins/ai-playbooks/playbooks`
- **THEN** the request carries `ops`'s *bot* token, the answer's body is printed, and the exit code is 0
Test: `tests/test_api.py` (Api.test_allowed_get)

#### Scenario: a path or a plugin outside the narrowing
- **WHEN** the session calls `/api/v4/users/me`, `/plugins/ai-playbooks/../../api/v4/users/me`, or `/plugins/other/x` with `other` not listed
- **THEN** each exits 3 with a reason, and no request is made
Test: `tests/test_api.py` (Api.test_refused_before_network)

#### Scenario: the server fails
- **WHEN** the plugin answers 404, then 500, then nothing within the timeout
- **THEN** the exit codes are 1, 2 and 2, and standard error names the status
Test: `tests/test_api.py` (Api.test_status_codes)

#### Scenario: an unreadable allow-list is named
- **WHEN** `<config>/api-plugins` exists and cannot be read
- **THEN** `aimost setup --check` names the file and fails, and `aimost api` calls no plugin
Test: `tests/test_setup.py` (GuardCheck.test_an_unreadable_api_plugins_is_named)

## ADDED Requirements

### Requirement: A role without a bot reads an allowed plugin route through the gateway
When the role of the calling session is admitted by the connection and has no *[bot](../../../../../docs/glossary.md#bot)* there, `aimost api GET /plugins/<id>/<path>` SHALL call the route with the connection's gateway *bot* token and the role assertion when a read rule allows the role, the plugin and the path.
The plugin id SHALL be a line of `<config>/api-plugins`, and the method MUST be `GET`; any other method is refused before the network with exit code 3. The gateway *bot* SHALL be the role named by the connection key `API_GATEWAY`, with a *bot* token of the connection like any other.
The installation key is the connection key `API_GATEWAY_KEY`, hidden from `aimost connection show`.
A connection that names no `API_GATEWAY`, has no `API_GATEWAY_KEY` or no *bot* token for that role MUST refuse a gateway call before the network with exit code 3 and a reason.

A role that has its own *bot* in the connection SHALL use that *bot* as before, and MUST NOT be sent through the gateway.
The exit codes, the body on standard output and the error text SHALL stay those of `aimost api`.

#### Scenario: an allowed read
- **WHEN** a session of `ops` without a *bot* runs `aimost api GET /plugins/ai-playbooks/api/v1/runs/run-1a2b3c4d5e6f`, `api-plugins` lists `ai-playbooks`, `api-read` has the rule `ops ai-playbooks /api/v1/runs/`, and the connection names the gateway *bot* and key
- **THEN** the request carries the gateway *bot*'s token and the three assertion headers, the body is printed and the exit code is 0
Test: NEW `tests/test_gateway.py` (Gateway.test_a_read_rule_allows_a_get)

#### Scenario: no rule, another role, another path
- **WHEN** the same session calls a path outside its rules, a plugin outside its rules, or calls as a role with no rule
- **THEN** each exits 3 with a reason and no request is made
Test: NEW `tests/test_gateway.py` (Gateway.test_refused_before_network)

#### Scenario: a write is refused even with a rule
- **WHEN** the session calls `aimost api POST /plugins/ai-playbooks/api/v1/runs/run-1/marks` with a rule for that role and path
- **THEN** it exits 3 and no request is made
Test: NEW `tests/test_gateway.py` (Gateway.test_only_get)

#### Scenario: a role with its own bot does not use the gateway
- **WHEN** the session's role has a *bot* in the connection and a rule also names it
- **THEN** the request carries the role's own *bot* token and no assertion header
Test: NEW `tests/test_gateway.py` (Gateway.test_a_role_with_a_bot_has_no_gateway)

#### Scenario: the gateway is not set up
- **WHEN** the connection has no `API_GATEWAY`, no `API_GATEWAY_KEY`, or no *bot* token for the named gateway role
- **THEN** each call exits 3 with a reason and no request is made
Test: NEW `tests/test_gateway.py` (Gateway.test_missing_gateway_settings)

### Requirement: The owner's read rules live in `api-read`
`<config>/api-read` SHALL hold the *[owner](../../../../../docs/glossary.md#owner)*'s read rules, one per line: `<role> <plugin> <path>` in any white space, with blank lines and lines starting with `#` ignored.
A rule matches when the role is the rule's role, the plugin id is the rule's plugin, and the request path without its query equals the rule's path or starts with the rule's path followed by `/`; a rule's path that ends in `/` matches every path that starts with it.
A malformed line and an unreadable file SHALL allow nothing, and `aimost setup --check` SHALL name each and fail; a missing file is an empty list, not a failure.

#### Scenario: matching a path
- **WHEN** `api-read` holds `ops ai-playbooks /api/v1/runs/` and `ops ai-playbooks /api/v1/runs`
- **THEN** `/api/v1/runs/run-1` matches, `/api/v1/runs` matches the second rule only, `/api/v1/runsX` matches neither, and a query string does not change the match
Test: NEW `tests/test_gateway.py` (ReadRules.test_matching)

#### Scenario: a broken and an unreadable file
- **WHEN** `api-read` holds the line `ops ai-playbooks` (no path), then exists and cannot be read
- **THEN** the line is named by `aimost setup --check` and allows nothing; the unreadable file fails the check and allows nothing
Test: NEW `tests/test_gateway.py` (ReadRules.test_broken_file), `tests/test_setup.py` (GuardCheck.test_a_broken_api_read_is_named)

### Requirement: A gateway call carries the signed role assertion
A gateway call SHALL carry `X-Aimost-Role` (the verified role), `X-Aimost-Ts` (unix seconds) and `X-Aimost-Sig` (lower-case hex HMAC-SHA256) over the method, the path with its query, the role, the timestamp and the hex SHA-256 of the body, as the shared contract of this change says.
The *[bridge](../../../../../docs/glossary.md#bridge)* SHALL build the headers at the moment of the request over the exact path, query and body it sends, and MUST NOT put the installation key or a *bot* token in any output.
An ordinary *bot* call MUST carry no assertion header.

#### Scenario: the signed string
- **WHEN** a gateway call is made for role `ops` over `GET /plugins/ai-playbooks/api/v1/runs/run-1?x=1`
- **THEN** the signature equals HMAC-SHA256 of the key over the method, the path with the query, the role, the timestamp and the hex SHA-256 of the empty body, joined by newlines, and the three headers are as the contract says
Test: NEW `tests/test_gateway.py` (Assertion.test_signed_string)

#### Scenario: the key never printed
- **WHEN** a gateway call fails with a refusal or a network error
- **THEN** neither the key nor a token is anywhere in the output
Test: NEW `tests/test_gateway.py` (Assertion.test_key_never_printed)

### Requirement: Gateway calls are audited
Every call that reaches the gateway code, allowed or refused, SHALL append one JSON line to `<state>/api-gateway.jsonl` (mode 0600): time, the role claimed and the verified role when there is one, the session id when known, the connection, the method, the path, and the status code or the refusal reason.
An audit line MUST NOT hold a token, the installation key or the body, and a failure to append MUST NOT change the call's outcome.

#### Scenario: one line per call
- **WHEN** a gateway call is allowed and then another is refused by the read rules
- **THEN** the audit file has two lines, the first with the status code and the second with the refusal reason
Test: NEW `tests/test_gateway.py` (Audit.test_one_line_per_call)

#### Scenario: nothing secret in the line
- **WHEN** an allowed call and a refused call are audited
- **THEN** the file holds neither the token, nor the key, nor the request body
Test: NEW `tests/test_gateway.py` (Audit.test_no_secrets)

### Requirement: A role without a bot reads a thread of its own dialogs through the gateway
`aimost thread <thread>` for a role without a *bot* SHALL read the thread with the gateway *bot* token when the *[dialog database](../../../../../docs/glossary.md#dialog-database)* holds a row for that role, connection and thread, and SHALL refuse before the network with exit code 3 otherwise or when the gateway is not set up.
The output SHALL be as for a role with a *bot*, and a role with its own *bot* SHALL read with its own token as before.

#### Scenario: an own dialog and a foreign thread
- **WHEN** a role without a *bot* runs `aimost thread` for a thread its *dialog database* record names, then for another thread
- **THEN** the first is read through the gateway *bot*, the second exits 3 with a reason, and no request is made for it
Test: NEW `tests/test_gateway.py` (Thread.test_own_dialog_and_a_foreign_thread)
