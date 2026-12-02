# ai-most — open-source bridge Claude Code ↔ Mattermost

Port of the author's private chat bridge into a public MIT project. Where upstream lives on this machine — `.upstream`
(gitignored; read-only for this repo). Decisions — `docs/decisions.md`, file-by-file plan — `docs/port-map.md`.

**This repo will be public.** Everything here — code, docs, commit messages, tests — is written as for GitHub:
- English only (code, docs, commits); dialogue with the maintainer in Russian.
- Commits and PR titles follow Conventional Commits — `<type>(<scope>)!?: subject`, imperative, Latin (03.12, see
  CONTRIBUTING); the maintainer's harness enforces it.
- No company names, internal hostnames, channel names, people's logins, workspace paths or company-specific logic.
  Upstream may be read; copy only what passes this rule.
- Nothing from the maintainer's other paid work.

Remote: none yet (target `github.com/lucard17/ai-most`); push only on the maintainer's command.

Canon of behaviour — `openspec/specs/*/spec.md` (`Oracle:` = upstream test to match, `NEW` = needs a new test).

Proposal hygiene (02.12): a proposal's "Out of scope" names only what a reader would otherwise mistake for a
hole — no reasoning, no history, no rejected alternatives. Deferred ideas live in `docs/backlog.md` (one dated line
each); ideas set aside for good are named nowhere — git and the archives remember them.

Terminology (02.12): backticks mark only things that exist in code — commands, CLI, API fields, kind values. Domain
words stay plain prose with their definite article; the domain vocabulary and its single owning definition per term
live in `docs/glossary.md`, and a document links a term at its first occurrence (plain words after that; tasks files
and code comments are exempt). `tests/test_glossary.py` keeps links and targets honest.
