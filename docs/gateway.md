# The read gateway: a role without a bot

A role that a connection admits but gives no *[bot](glossary.md#bot)* of its own cannot read plugin data or a thread: `aimost api` and `aimost thread` ask with the role's bot token, and there is none.
The read gateway lets such a role read through the connection's gateway bot, with a signed role assertion made by the *[bridge](glossary.md#bridge)* and only where the *[owner](glossary.md#owner)*'s read rules allow.
It is stage 1 of change `role-without-bot`: reads only — writes, marks and owner presses stay out.

## The gateway bot and its key

Two keys of the connection name the gateway:

- `API_GATEWAY=<role>` — the role whose *bot* token is the gateway *bot* (a *bot* of the connection like any other);
- `API_GATEWAY_KEY` — the installation key, hidden in `aimost connection show`, set only with `--from`.

The same gateway account and key are named in the settings of each plugin that accepts the assertion.
The *bridge* never sends the key itself: it sends an HMAC of the request, and the key is never printed.

```bash
aimost connection set work API_GATEWAY gateway
aimost connection set work API_GATEWAY_KEY --from ~/key.txt
```

A connection that names no `API_GATEWAY`, has no `API_GATEWAY_KEY` or no bot token for that role refuses every gateway call before the network (exit 3).
A role that has its own *bot* in the connection uses it as before and is never sent through the gateway.
An ordinary *bot* call still resolves the role as before (`AIMOST_ROLE` first, then the session's title); the recorded-session rule below decides the role of a gateway call only.

## The owner's read rules

`<config>/api-read` holds the read rules, one per line: `<role> <plugin> <path>`, in any white space.
Blank lines and lines starting with `#` are ignored.
The plugin id must also be a line of `<config>/api-plugins`.

```text
# role, plugin, the plugin's path
ops ai-playbooks /api/v1/runs/
ops ai-playbooks /api/v1/runs
```

The request path is compared without its query.
It matches when it equals the rule's path or starts with it followed by `/`; a rule path ending in `/` matches every path that starts with it.
A missing file allows nothing; a malformed line allows nothing and is named by `aimost setup --check`; an unreadable file fails the check and allows nothing.
Rules give `GET` only: a write method is refused before the network, with or without a rule.

## The role: only a recorded session names one

`AIMOST_ROLE` is a plain environment variable; it never names a role of a gateway call.
The role is the one the *bridge* recorded for the calling Claude Code session:

- the process carries `CLAUDE_CODE_SESSION_ID`;
- the latest title of that session's transcript is the role;
- the role's entry in the session map holds that session id.

A call that fails any of these is refused before the network (exit 3) and leaves a line in the audit log.
A harness whose *[adapter](glossary.md#adapter)* gives no session id the *bridge* records (Codex, `cmd` wakes) cannot use the gateway yet: a limit of stage 1, not a hole.

## The signed role assertion

A gateway call carries the gateway *bot* token and three headers:

| Header | Value |
| --- | --- |
| `X-Aimost-Role` | the role the *bridge* verified for the calling session |
| `X-Aimost-Ts` | unix time in seconds |
| `X-Aimost-Sig` | lower-case hex HMAC-SHA256 with the installation key |

The signed string is `METHOD`, `PATH`, `ROLE`, `TS` and the hex SHA-256 of the body joined by a newline.
In a formula — `METHOD + "\n" + PATH + "\n" + ROLE + "\n" + TS + "\n" + sha256hex(body)`.
`PATH` is the path with its query as sent; the body is empty when none is sent (a plain `GET`).
A plugin accepts the assertion only from the gateway *bot*, with the installation key, within 60 seconds and on `GET`, and refuses a repeated signature.
What an object is to a role stays the plugin's rule: an object the role is not a party to answers 404.

## Reading a thread

`aimost thread <thread>` of a role without a *bot* reads with the gateway *bot* token when the *[dialog database](glossary.md#dialog-database)* holds a row for that role, connection and thread; otherwise it refuses before the network (exit 3).
The gateway *bot* must be a member of the channel for the chat server to answer.
A role with its own *bot* reads with its own token and no assertion.

## The audit log

Every call that reaches the gateway code, allowed or refused, appends one JSON line to `<state>/api-gateway.jsonl` (mode 0600).
A line holds the time, the role claimed and the verified role, the session id, the connection, the method, the path, and the status code or the refusal reason.
It never holds a token, the installation key or the body; a failure to append does not change the call's outcome.

## What stage 1 does not do

Writes with the assertion, marks and run requests, delivery to a role without a *bot*, and an asserted role standing for a person's press are out of stage 1: each is a separate change.
