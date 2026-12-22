# Tasks — ask-to-bot-refusal

## 1. The hint names the thread and the inbox (red first)

- [x] Write failing tests first: `tests/test_textcheck.py` (`Logins`: a bot addressee with a known role, without one, another connection's handles file, mixed-case login, a broken handles file, a bot and a person together, a bot without a person, a person addressee), `tests/test_post.py` (`Asks.test_bot_addressee_and_non_member` — the hint's lines).
- [x] `src/aimost/textcheck.py`: `_bot_role` reads the link state's `*.handles.json` (the connection's own first); `_humans_only` names `mention @<login> in the thread`, `` `aimost inbox put <role>` `` when the role is known, keeps `its person: --to <owner>`, and says a card `--ask` is for people; the module docstring.
- [x] `src/aimost/cli_post.py`: the docstring names the refusal and how a bot is asked.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k Logins -v` — a hint without the thread mention, without the role's inbox, or with `inbox put` for an unknown role fails the run.

## 2. Documents

- [x] `docs/authority.md` §5: a card `--ask` is for people; a bot in `--to` is refused (code 6), and a question to a bot or a role is a post in the thread mentioning its bot or `aimost inbox put <role>`.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k OpenspecShape -k Glossary -k FirstUse -k Italics -k ProseLines -v`

## 3. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
