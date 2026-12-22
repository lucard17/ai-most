# A question to a bot or a role: the refusal's hint names the thread and the inbox — `ask-to-bot-refusal`

## Why

l17's rule (22.12): a question counts only when its addressee is named in it, and every question to a person or a *[bot](../../../docs/glossary.md#bot)* ends in something one can interact with.
A `--ask` *[card](../../../docs/glossary.md#card)* is buttons a person presses; the *[bridge](../../../docs/glossary.md#bridge)* has refused a *bot* in `--to` with exit code 6 since the port.
The hint, however, only pointed to the *bot*'s person, not to how a *bot* or a role is asked: in the thread, by mentioning its *bot*, or `aimost inbox put <role>` (asked for by the `mp-harness` session from l17's rule).

## What changes

- The hint of the *bot* addressee refusal in `src/aimost/textcheck.py` (`_humans_only`): per *bot*, `mention @<login> in the thread`, and the role's `aimost inbox put <role>` when the link state's handles files (`*.handles.json`; the connection's own first) map the *bot*'s login to a role.
  The *bot*'s person stays as `--to <owner>`, and the closing line says a *card* `--ask` is for people.
- The exit code stays 6 and nothing is posted — the refusal itself existed.
- `aimost post --help` (the `cli_post` docstring) names the refusal and how a *bot* is asked; `docs/authority.md` §5 says the same for a reader.

## Impact

- Affected specs: `questions` (one requirement added).
- Affected code: `src/aimost/textcheck.py`, `src/aimost/cli_post.py`.
- Affected tests: `tests/test_textcheck.py` (`Logins`), `tests/test_post.py` (`Asks.test_bot_addressee_and_non_member`).
- Documents: `docs/authority.md` (§5).
- Deployment: none.
