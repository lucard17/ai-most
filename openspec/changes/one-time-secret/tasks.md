# Tasks — one-time-secret

## 1. The handoff on the edge (red first)

- [ ] Write the failing tests first: `tests/test_secrets.py` (Store: expires, restart marks lost, size; Put: nobody by default, listed bot opens and fills, foreign or stale fill refused; Take: once, another person learns nothing; Status: the taken line, an opened line without fingerprint, the bot owner cancels, the fingerprint is keyed, the fill check shown once and never journaled; Put: a person is refused with a `refused` line).
- [ ] `src/aimost/secrets.py`: the in-memory store with its sweep, the nonce, the keyed fingerprint, the fill check in memory, the journal (0600) and the `lost` lines at start.
- [ ] `edgecmds`: `/secret put|take|status|cancel|help`; `edge`: the fill path for dialog submissions; the registry entry with method `POST`.
- [ ] `edge.env.example`: `EDGE_SECRET_SENDERS`, `EDGE_SECRET_TTL_MIN`, `EDGE_SECRET_FILL_S`, `EDGE_SECRET_MAX_BYTES`, `EDGE_SECRET_JOURNAL` with their defaults, and `EDGE_SECRET_HASH_KEY` (required with senders, no default).

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_secrets tests.test_commands -v` — the check must catch: a value in a journal line, a take by another person that succeeds, a second take that succeeds, a fill with another user id that is accepted, a handoff that outlives its term.

## 2. The client (red first)

- [ ] Write the failing tests first: `tests/test_secrets.py` (Client: readable file refused, value never printed, fill check mismatch cancels).
- [ ] `src/aimost/cli_secret.py`: `aimost secret put|status|cancel`, through the role's bot in its direct message with the edge account.

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_secrets -v` — the check must catch: a 0644 file accepted, the value on stdout or in argv, a mismatch that does not cancel.

## 3. The credential check of `aimost post` (red first)

- [ ] Write the failing tests first: `tests/test_textcheck.py` (SecretGuard: key block, token prefix, password word, placeholder passes, attachment, user patterns), `tests/test_post.py` (Basics.test_secret_guard).
- [ ] `textcheck.secret_guard`: code 12 on every connection, the built-in prefixes, `AIMOST_SECRET_PATTERNS` (default `<config>/secret-patterns`).

Verify: `AIMOST_IT=0 python3 -m unittest tests.test_textcheck tests.test_post -v` — the check must catch: a password posted with `--plain`, a key in an attachment that passes, a placeholder refused.

## 4. On the disposable server

- [ ] `tests/test_secrets_it.py` (Handoff): put and fill by a listed bot, the receiver takes once, and after it the marker value is in no post, no `pg_dump` line and no server log line at `DEBUG`.

Verify: `AIMOST_IT=1 python3 -m unittest tests.test_secrets_it -v` on `tests/integration/up.sh` — the check must catch: the value in the database or the server log, a second take that succeeds.

## 5. Documents

- [ ] `docs/secrets.md` (new): how a handoff works, the settings, and an operator section — when to use it, keep the lasting copy in your vault, a wrong receiver means changing the credential at its source.
- [ ] `docs/commands.md`: `/secret` in the table.
- [ ] `docs/admin-relay.md`: the `EDGE_SECRET_*` settings next to the edge config.
- [ ] `README.md`: `aimost secret` and `/secret` in the command lists.

Verify: `PYTHONPATH=tests AIMOST_IT=0 python3 -m unittest tests.test_openspec_shape tests.test_glossary tests.test_prose_lines` — green.
