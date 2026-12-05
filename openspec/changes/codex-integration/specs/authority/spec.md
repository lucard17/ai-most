## ADDED Requirements

### Requirement: A Codex turn carries its source from the bridge's own prompt hook
On a Codex `UserPromptSubmit` the inbox hook SHALL label the turn, before it hands any event, in `<marks>/<role>.turn` with the input's `turn_id`: `wake` when the prompt starts with the dispatcher's wake prefix for this role, `continuation` (keeping the turn's source) when the prompt equals the reason the hook itself returned on the session's last blocking `Stop`, and `owner` for any other prompt.
The events handed in a turn not labelled `owner` SHALL raise its label — `chat` for the [owner](../../../../../docs/glossary.md#owner)'s chat message, `peer` for a peer's post — and a label MUST NOT go down within a turn.
An `owner` turn SHALL clear the peer and chat marks set before it, and a peer's post text MUST NOT be handed into it: only the events before the first peer post and one line about the rest, the post itself waiting for a turn of its own.
For Codex the peer guard and the confirmation guard SHALL decide on the label whose `turn_id` equals the input's — `peer` read-only, `chat` chat-started — and, when no such label exists, on the marks exactly as for a turn without a label today. Test: `tests/test_hooks.py` (CodexTurnSource) — NEW

#### Scenario: the owner types after a peer's turn
- **WHEN** a Codex role's last turn was started by a peer's post, its peer mark is still set, and the owner types a prompt in the terminal
- **THEN** the turn is labelled `owner` with its `turn_id`, the peer mark is gone, and `git commit` in that turn passes the peer guard
Test: `tests/test_hooks.py` (CodexTurnSource.test_owner_prompt_clears_peer_mark) — NEW

#### Scenario: a wake with a peer's post
- **WHEN** the dispatcher resumes a Codex role with its wake prompt and the batch holds a peer's post
- **THEN** the turn is labelled `wake`, then `peer` once the post is handed, and `git push` in it is refused with the hint to `aimost confirm`
Test: `tests/test_hooks.py` (CodexTurnSource.test_wake_raised_to_peer) — NEW

#### Scenario: the bridge's own continuation
- **WHEN** the inbox hook blocked `Stop` with a batch holding a peer's post, and Codex submits that reason as the next prompt
- **THEN** the prompt is recognized as the continuation, the label stays `peer`, and the peer mark is not cleared
Test: `tests/test_hooks.py` (CodexTurnSource.test_continuation_keeps_source) — NEW

#### Scenario: no peer text in the owner's turn
- **WHEN** the owner types a prompt while the inbox holds the owner's chat message and then a peer's post
- **THEN** the turn gets the owner's message and one line naming the peer's post as waiting; the post's text is not in the turn
Test: `tests/test_hooks.py` (CodexTurnSource.test_owner_turn_gets_no_peer_text) — NEW

#### Scenario: no label for this turn
- **WHEN** the label holds another `turn_id`, or there is none, and the peer mark is set
- **THEN** the peer guard refuses a write as it does today
Test: `tests/test_hooks.py` (CodexTurnSource.test_no_label_falls_back_on_marks) — NEW

### Requirement: The peer guard reads Codex file edits
In a Codex turn the peer guard SHALL treat `apply_patch` as a file write: every path the patch adds, updates, deletes or moves to, resolved against the input's `cwd`, MUST be inside the scratch directories for the call to pass, and a patch whose paths cannot be read SHALL be refused. Test: `tests/test_hooks.py` (CodexPeerGuard) — NEW

#### Scenario: a peer's turn patches the repository
- **WHEN** a Codex turn is labelled `peer` and the session calls `apply_patch` updating `src/app.py` of its repository
- **THEN** refused with exit code 2 and the reason naming the scratch directories; the same patch into `/tmp/x.py` passes
Test: `tests/test_hooks.py` (CodexPeerGuard.test_patch_outside_scratch_refused) — NEW

#### Scenario: a move out of scratch
- **WHEN** in a peer turn a patch updates `/tmp/x.py` with `*** Move to: src/x.py`
- **THEN** refused, because the move target is outside the scratch directories
Test: `tests/test_hooks.py` (CodexPeerGuard.test_move_out_of_scratch_refused) — NEW

### Requirement: A Codex role runs sandboxed without prompts, never bypassed by the bridge
`aimost setup --codex` SHALL write the bridge's Codex profile `$CODEX_HOME/aimost.config.toml` with `approval_policy = "never"` and `sandbox_mode = "workspace-write"`, and, for every codex wake entry that pins a directory with `-C <dir>` (written by `aimost setup --codex` and by `aimost wake add` of such a role), the rules file `<dir>/.codex/rules/aimost.rules` with one rule that lets only `aimost post`, `inbox`, `thread`, `file` and `confirm` run outside the sandbox, and the trust of that directory as an appended `[projects."<dir>"]` table with `trust_level = "trusted"` in `$CODEX_HOME/config.toml`.
The profile holds approval and sandbox settings only; the bridge MUST NOT write the user's `$CODEX_HOME/rules`; the profile and the rules files are the bridge's own, rewritten after a backup when they differ from the template; `config.toml` is backed up before a write, an existing table for the directory is never changed, and a second run writes nothing.
`--remove` SHALL remove the profile, the rules files, and exactly the trust tables the bridge added, and `aimost setup --check` SHALL name a codex role whose pinned directory lacks the rule or the trust, and a codex role with no pinned directory.
The `codex` [adapter](../../../../../docs/glossary.md#adapter)'s start hint SHALL name `AIMOST_ROLE=<role> codex -p aimost` and a wake entry with `-p aimost` and `-C <dir>` in its `args`.
The [bridge](../../../../../docs/glossary.md#bridge) MUST NOT write `danger-full-access`, `--dangerously-bypass-approvals-and-sandbox`, `--yolo` or `--dangerously-bypass-hook-trust` into any file it writes or any launch it makes, and `aimost setup --check` SHALL name a codex wake entry whose `args` carry one of them, with the line that fixes it.
The guards SHALL run on the commands the rule lets out of the sandbox exactly as on any other. Test: `tests/test_codex_setup.py` (Profile, Rules, Trust), `tests/test_setup.py` (CodexCheck.test_bypass_named, CodexCheck.test_rule_and_trust_named), `tests/test_adapters.py` (CodexAdapter.test_hint_names_profile) — NEW

#### Scenario: setup writes the default
- **WHEN** the owner runs `aimost setup --codex` on a machine without the profile
- **THEN** `$CODEX_HOME/aimost.config.toml` holds `approval_policy = "never"` and `sandbox_mode = "workspace-write"` and no rule, no file and no output names a bypass
Test: `tests/test_codex_setup.py` (Profile.test_written) — NEW

#### Scenario: the rule sits in the role's directory
- **WHEN** a codex wake entry pins `-C /work/ops` and the owner runs `aimost setup --codex`
- **THEN** `/work/ops/.codex/rules/aimost.rules` holds the one `aimost` rule, `$CODEX_HOME/config.toml` gains `[projects."/work/ops"]` with `trust_level = "trusted"` after a backup, `$CODEX_HOME/rules` is untouched, and a second run writes nothing
Test: `tests/test_codex_setup.py` (Rules.test_one_rule_in_role_dir, Trust.test_table_appended_once, Rules.test_user_rules_never_written) — NEW

#### Scenario: the owner's own trust entry
- **WHEN** `config.toml` already has `[projects."/work/ops"]`, whatever its `trust_level`
- **THEN** the table is left byte-identical, and `--remove` does not remove it
Test: `tests/test_codex_setup.py` (Trust.test_owner_table_kept) — NEW

#### Scenario: removal
- **WHEN** the owner runs `aimost setup --codex --remove`
- **THEN** the profile, the rules file of each codex role directory and the trust tables the bridge added are gone, with a backup of `config.toml`, and everything else in it is unchanged
Test: `tests/test_codex_setup.py` (Trust.test_remove_only_added) — NEW

#### Scenario: a role whose directory lacks the rule
- **WHEN** a codex role's pinned directory has no rule file or no trust and the owner runs `aimost setup --check`
- **THEN** a failure line names the role and the directory, with the command that fixes it; nothing is written
Test: `tests/test_setup.py` (CodexCheck.test_rule_and_trust_named) — NEW

#### Scenario: an entry that bypasses the sandbox
- **WHEN** a codex wake entry carries `--dangerously-bypass-approvals-and-sandbox` in its `args` and the owner runs `aimost setup --check`
- **THEN** a failure line names the role and the flag, with `aimost wake add` of the entry without it; nothing is rewritten by `--check`
Test: `tests/test_setup.py` (CodexCheck.test_bypass_named) — NEW

#### Scenario: nobody to wake names the profile
- **WHEN** a closed codex role has unread events and no session in the adapter's map
- **THEN** the "nobody to wake" message carries `AIMOST_ROLE=<role> codex -p aimost` and the `aimost wake add … --args -p --args aimost --args -C --args <dir>` line
Test: `tests/test_adapters.py` (CodexAdapter.test_hint_names_profile) — NEW

#### Scenario: an installation whose default harness is Codex
- **WHEN** `AIMOST_DEFAULT_ADAPTER=codex` is set and a role not in the wake registry is closed with unread events
- **THEN** the "nobody to wake" message carries the `codex` adapter's hint with `-p aimost`, never a `claude` start command
Test: `tests/test_adapters.py` (Shadow.test_default_codex_hint_names_profile) — NEW
