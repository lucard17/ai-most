# A read gateway for a role without a bot: role-without-bot

## Why

A role that has no *[bot](../../../docs/glossary.md#bot)* of its own on a connection cannot read a plugin's data: `aimost api` asks with the role's *bot* token, and the role has none.
Its only way to see an ai-playbooks case or an ai-plan question is to ask another role in chat, which costs that role a turn and a round trip for every look.
Reading is not acting: what a role may read is set by the *[owner](../../../docs/glossary.md#owner)* and by the object's own rules, and it needs no *bot* account of the role's own.

## What changes

- `aimost api GET` of a role without a *bot* calls the route with the connection's gateway *bot* and a signed role assertion made by the *[bridge](../../../docs/glossary.md#bridge)* — never by the session — when a read rule of the *owner* allows that role, plugin and path.
- The read rules live in `<config>/api-read`, one rule per line: `<role> <plugin> <path>`; a missing file allows nothing, and only `GET` is allowed.
- The role of a gateway call is that of a session the *bridge* recorded (the session id the process carries, the session's latest title and the role's entry in the session map agree); `AIMOST_ROLE` alone names no role.
- `aimost thread` reads, through the gateway *bot*, a thread the role has an entry for in the *[dialog database](../../../docs/glossary.md#dialog-database)*; any other thread is refused.
- Every gateway call, allowed or refused, appends one line to the gateway audit log.
- A plugin accepts the assertion only from the gateway *bot*, with the installation key, within 60 seconds and on `GET`; which objects a role sees stays the plugin's rule (ai-playbooks: its own change `role-without-bot`, [ai-playbooks!119](https://github.com/lucard17/ai-playbooks/pull/119/changes)).

## The role assertion — shared contract

This block is kept word for word in the ai-playbooks change `role-without-bot`.

A gateway call to a plugin carries the connection's gateway *bot* token and three headers:

| Header | Value |
| --- | --- |
| `X-Aimost-Role` | the role the *bridge* verified for the calling session |
| `X-Aimost-Ts` | unix time in seconds |
| `X-Aimost-Sig` | hex HMAC-SHA256 with the installation key over the string below |

The signed string is `METHOD`, `PATH`, `ROLE`, `TS` and the hex SHA-256 of the body joined by a newline: `METHOD + "\n" + PATH + "\n" + ROLE + "\n" + TS + "\n" + sha256hex(body)`.
`PATH` is the request path with its query as sent; `body` is the request body, empty for `GET`.

A plugin accepts the assertion only when all of these hold:
- the request carries the token of the gateway *bot* account named in the plugin's settings, not a role's *bot*;
- the plugin has the installation key set and the signature matches;
- `TS` is within 60 seconds of the plugin's clock, and no earlier call with the same `ROLE`, `TS` and `SIG` was accepted;
- the method is `GET`.

A call with a missing or wrong signature, or from another account, is not a role call: the headers grant nothing.
On a route that accepts the assertion such a call MUST answer 403; on any other route it is an ordinary call of that account.
A plugin MUST answer 403 to any other method that carries `X-Aimost-Role`.
The assertion names the role and nothing else: which objects a route shows to a role is the plugin's own rule, and an object the role is not a party to MUST answer 404, as if it did not exist.
Routes that accept the assertion in ai-playbooks: `GET /api/v1/runs` and `GET /api/v1/runs/{run}` (the role's own runs and a run the role is a party to).

Both sides keep one audit line per asserted call: the *bridge* in its gateway audit log (time, role, session id, connection, method, path, status or refusal), the plugin in its own log (role, object, decision).

## Out of scope

- Writing by a role without a *bot*: `POST`, marks and run requests are stage 2 of the proposal, in its own change.
- A *bot* for the role, the relay and the mediator: asking the *owner* in chat stays as it is (`ASK_MIRROR_VIA`, `ASK_RELAY_ROLE_<role>`).
- Rights of the *owner* or of another role: the gateway *bot* inherits none of them.
- Chat reads other than a thread of the role's own dialogs (channel lists, search, files).
- A harness without a session id the *bridge* records (Codex, `cmd` wakes): it cannot use the gateway until its *[adapter](../../../docs/glossary.md#adapter)* names the session.

## Impact

- Affected specs: `extensions` (the gateway call, the read rules, the assertion, the audit, a thread of the role's own dialogs), `authority` (only a recorded session names a role).
- Affected code: `src/aimost/cli_api.py` (the gateway branch), new `src/aimost/gateway.py` (read rules, role verification, assertion, audit), `src/aimost/cli_thread.py` (gateway read of an own dialog thread), `src/aimost/connections.py` (`API_GATEWAY`, `API_GATEWAY_KEY`), `src/aimost/cli_connection.py` (the key lists), `src/aimost/firstrun.py` (`aimost setup --check` of `api-read` and the two keys).
- Affected tests: new `tests/test_gateway.py`; `tests/test_api.py`, `tests/test_setup.py`, `tests/test_connection_command.py`.
- Documents: new `docs/gateway.md`; `docs/authority.md`, `README.md`.
- Deployment: a new *bridge* release; the *owner* creates or names the gateway *bot* (`API_GATEWAY`), sets `API_GATEWAY_KEY` from a private file, writes `api-read`, and plugins learn the same *bot* and key in their own settings.
  No setting changes by itself.
