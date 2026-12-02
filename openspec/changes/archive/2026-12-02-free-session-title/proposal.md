# A free session title is not a role: hooks pass the session by

## Why

A session title is free text: `/rename` takes spaces and any script. The bridge took the last title as the role name
and handed it to the inbox, which only accepts `NAME_RE` (`[A-Za-z0-9._-]{1,80}`). A session renamed to a title with a
space or Cyrillic letters made `inbox.valid_name` raise inside the hooks:

- `ask-guard` fails closed, so every `AskUserQuestion` of that session was blocked with `bad role name '…'` — the
  session could not ask its owner a single question, though it has no chat at all;
- `inbox` fails open, so it wrote the same error to stderr on every tool call and every Stop.

A title is not a configuration error, and the guards must not turn it into one.

## What changes

- `inbox.role_name(title)`: the title when it can name an inbox, else None.
- `hooks.role_of` returns a role only through `role_name`; the cache keeps the raw title, so a rename from a role to a
  free title does not bring the previous role back.
- The GitLab hook takes the session through the same `role_name`.

CLI commands run inside such a session (`aimost post`, `aimost confirm`, `aimost inbox`) keep the explicit
`bad role name` error: there the user asked for a chat action, and the message says what is wrong.

Out of scope: role names with spaces or non-Latin letters. A role name is a path component of the inbox and the marks,
a word of the wake list and the name of a bot, and those keep `NAME_RE`.

## Impact

- Affected specs: `delivery` (one ADDED requirement).
- Affected code: `src/aimost/inbox.py` (`role_name`), `src/aimost/hooks.py` (`role_of`), `src/aimost_gitlab/hook.py`.
- Tests: `tests/test_hooks.py` (`RoleName.test_a_free_title_is_not_a_role`), `tests/test_gitlab.py`
  (`Hook.test_a_free_session_title_is_not_a_role`).
