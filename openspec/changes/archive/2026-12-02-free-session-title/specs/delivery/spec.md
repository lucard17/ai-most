## ADDED Requirements

### Requirement: A free session title is not a role
A session whose last title cannot name an inbox (it does not match `NAME_RE`: spaces, non-Latin letters, other
punctuation) SHALL be treated as a session without a role: every hook (`inbox`, `ask-guard`, `confirm-guard`,
`peer-guard`, `quote-guard`, the GitLab hook) passes it by without output and without an error. Renaming a role session
to such a title MUST NOT keep the previous role; renaming it back to a role name makes it that role again.

#### Scenario: a session is renamed to a title with spaces and Cyrillic
- **WHEN** the bridge is installed and a session's last title is `Release notes — черновик`
- **THEN** its `AskUserQuestion` is not blocked, and the inbox and guard hooks exit 0 with no output

#### Scenario: a role session takes a free title
- **WHEN** a session titled `flags` is renamed to `Release notes — черновик`
- **THEN** it has no role (not `flags`); renamed back to `flags`, it is the `flags` role again

NEW. Test: `tests/test_hooks.py` (RoleName.test_a_free_title_is_not_a_role), `tests/test_gitlab.py`
(Hook.test_a_free_session_title_is_not_a_role)
