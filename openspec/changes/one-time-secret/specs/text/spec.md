## ADDED Requirements

### Requirement: A credential is not posted
`aimost post` SHALL refuse a text that looks like a credential, with exit code 12 and the hint `aimost secret put <login> --file <path>`.
The check SHALL run on every connection, whatever `PRIVATE_GUARD` says, and no flag SHALL skip it.

**What is checked:** the post's text and edits, a question's context and parts, a document sent as post text, and the names and text of attachments.

**What looks like a credential:**
- a private key block (`-----BEGIN … PRIVATE KEY-----`);
- a token that starts with one of `ghp_`, `gho_`, `github_pat_`, `glpat-`, `xoxb-`, `xoxp-`, `AKIA`, `sk-`, followed by at least 16 characters of letters, digits, `_` or `-`;
- a word such as `password`, `token` or `secret`, then `:` or `=`, then a value of 8 or more characters without spaces;
- a match of a pattern in the file `AIMOST_SECRET_PATTERNS` names (default `<config>/secret-patterns`), one regular expression per line, when the file exists.

A placeholder in angle brackets or a run of `*` SHALL NOT count as a value.

Test: NEW — `tests/test_textcheck.py` (SecretGuard), `tests/test_post.py` (Basics.test_secret_guard)

#### Scenario: a password in a reply
- **WHEN** a session runs `aimost post --thread <t> "login: ann, password: Xk3!pQ9z"`
- **THEN** exit code 12, nothing posted, and the hint names `aimost secret put`
Test: NEW — `tests/test_post.py` (Basics.test_secret_guard)

#### Scenario: a placeholder in a how-to
- **WHEN** the text says `password: <your password>`
- **THEN** it is posted
Test: NEW — `tests/test_textcheck.py` (SecretGuard.test_placeholder_passes)

#### Scenario: a key in an attachment
- **WHEN** `aimost post --file ./id_ed25519` and the file holds a private key block
- **THEN** exit code 12, nothing posted
Test: NEW — `tests/test_textcheck.py` (SecretGuard.test_attachment)
