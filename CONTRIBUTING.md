# Contributing

Thank you for helping.
The maintainer reviews every change personally; a behavior change goes through the OpenSpec change flow first, so expectations are written down before code.

## Small fixes

A fix that does not change specified behavior (a crash, a wrong error message, a missing test) needs only the fix and a test that would have caught it.
Commit subjects follow Conventional Commits — `<type>(<scope>): <imperative English subject>`, types `feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert`; a breaking change marks its type (`feat!:`) or carries a `BREAKING CHANGE:` footer.

## Behavior changes: propose first

A change to behavior is a folder under `openspec/changes/<name>/`, opened as a PR before the implementation:

- `proposal.md` — a title, then `## Why`, `## What changes`, `## Impact` (affected specs, code, tests).
  An "Out of scope" section is optional and names only what a reader would otherwise mistake for a hole.
- `specs/<area>/spec.md` — the delta: `## ADDED`/`## MODIFIED`/`## REMOVED Requirements`, each `### Requirement:` in SHALL language with `#### Scenario:` blocks (WHEN/THEN), and every requirement carries a `Test:` line naming the tests that keep it (`Oracle:` for a ported upstream check; `NEW` if the test must still be written).
- `tasks.md` — `# Tasks — <name>`, one `## N.` group per unit of work; every group names a `Verify:` command that fails while the group is unfinished.

`tests/test_openspec_shape.py` checks this shape; `docs/glossary.md` owns the terminology (backticks are for things that exist in code).
The maintainer merges specs and code with separate decisions; do not expect a proposal PR to be merged with code in it.

`docs/` and `openspec/` prose is one sentence per line — a line that breaks mid-clause is a stale wrap, a reader's formatting stored as the author's data; `bin/reformat-prose <file>` re-reflows, `tests/test_prose_lines.py` keeps the whole tree honest.

Every Mermaid diagram carries a title in its front matter (`---`, `title: <what it shows>`, `---` at the top of the block), so a reader who lands on the picture first knows what it is; `tests/test_diagrams.py` checks it, archived changes aside.
Before a diagram goes into a pull request, render it (`npx -y @mermaid-js/mermaid-cli@11 -i x.mmd -o x.png`) and look at the picture: a diagram that parses can still show the wrong story.

## Running the tests

```bash
python3 -m unittest discover -s tests -t tests
```

Unit tests need nothing but Python, version 3.8 or later.
Integration tests run against a disposable Mattermost in CI; set `AIMOST_IT=0` to skip them locally.

Run the commands from the repository root, on an up-to-date `main` (a stale checkout finds no new tests).
`python3 -m unittest` starts Python's built-in test runner; `discover -s tests -t tests` says that the tests live in `tests/` and that `tests/` is also the root for imports, which the tests rely on (`python3 -m unittest tests.test_questions` fails with an import error).
To run one test, add `-k <part of its name>` and `-v`:

```bash
AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_the_limit_is_inclusive -v
```

## Releasing

A release is a pull request titled `chore(release): X.Y.Z` that bumps the version in four places: `.claude-plugin/plugin.json`, the Status line of `README.md`, `pyproject.toml` and `src/aimost/__init__.py`.
The same pull request adds `## X.Y.Z — YYYY-MM-DD` at the top of [CHANGELOG.md](CHANGELOG.md): one line per change a user notices, each naming its pull request; `tests/test_plugin.py` wants the newest entry to be the current version.
After it merges, the maintainer publishes a GitHub release `vX.Y.Z` on the merge commit with the same notes.
Then each installation updates its plugin and restarts the bridge services (`aimost link` and `aimost dispatch`), so they run the new code.

Check after the update that wakes still land: send a live peer message to an idle session, and the dispatcher log (`dispatch.log` in the inbox directory) must show the line `wake <role> — read within N s`.
A `NOT read` line, or no wake line at all, means the update is not working and the release is not done.
