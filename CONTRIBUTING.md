# Contributing

Thank you for helping. The maintainer reviews every change personally; a behavior change goes through the
OpenSpec change flow first, so expectations are written down before code.

## Small fixes

A fix that does not change specified behavior (a crash, a wrong error message, a missing test) needs only the fix
and a test that would have caught it. Commit subjects follow Conventional Commits —
`<type>(<scope>): <imperative English subject>`, types `feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert`,
`!` suffix (or a `BREAKING CHANGE:` footer) for breaking changes.

## Behavior changes: propose first

A change to behavior is a folder under `openspec/changes/<name>/`, opened as a PR before the implementation:

- `proposal.md` — a title, then `## Why`, `## What changes`, `## Impact` (affected specs, code, tests). An
  "Out of scope" section is optional and names only what a reader would otherwise mistake for a hole.
- `specs/<area>/spec.md` — the delta: `## ADDED`/`## MODIFIED`/`## REMOVED Requirements`, each
  `### Requirement:` in SHALL language with `#### Scenario:` blocks (WHEN/THEN), and every requirement carries a
  `Test:` line naming the tests that keep it (`Oracle:` for a ported upstream check; `NEW` if the test must still
  be written).
- `tasks.md` — `# Tasks — <name>`, one `## N.` group per unit of work; every group names a `Verify:` command that
  fails while the group is unfinished.

`tests/test_openspec_shape.py` checks this shape; `docs/glossary.md` owns the terminology (backticks are for
things that exist in code). The maintainer merges specs and code with separate decisions; do not expect a proposal
PR to be merged with code in it.

## Running the tests

```bash
python3 -m unittest discover -s tests -t tests
```

Unit tests need nothing but Python ≥ 3.8. Integration tests run against a disposable Mattermost in CI; set
`AIMOST_IT=0` to skip them locally.
