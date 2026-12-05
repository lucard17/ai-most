# Tasks — Codex hooks from setup, the Codex turn source, the sandboxed default

Builds on main, where `wake-adapters` is archived (the `codex` adapter and its map of role to session) and `session-contract` is merged; group 5's hint task waits for the `session-contract` group that makes the default adapter's hint reach unlisted roles (6e).

## 0. Probe a real Codex before any code (answers design P1–P12, P14, P15)

- [ ] Write `tests/probe/codex-hooks.sh`: a throwaway git repository under `mktemp -d`, a recording hook registered only through `-c hooks.<Event>=…` session flags for `UserPromptSubmit`, `PreToolUse`, `PostToolUse` and `Stop`, one `codex exec --dangerously-bypass-hook-trust -s workspace-write` turn that edits a file, runs a shell command, and returns a context above 2500 tokens from one hook, then one `codex exec resume` of the same session; the hook writes each input to `<probe dir>/<event>-<n>.json`, blocks the first `Stop` with a marker reason and answers the first `PostToolUse` with an `additionalContext` marker; nothing is written outside the probe directory; the script prints its directory and removes it only with `--clean`.
- [ ] The script's header holds the manual checklist for P6, P8, P9, P10, P12, P14 and P15 (the interactive TUI, the `aimost` prefix rule in a scratch rules file, persisted trust through `/hooks`, `-p` and `-C` before `resume`, a changed shim target), each with the command to run and what to record.
- [ ] Write `tests/test_codex_probe.py`, skipped unless `AIMOST_CODEX_PROBE=1` and `AIMOST_CODEX_PROBE_DIR` names a probe directory: it checks P1–P5, P7 and P11 on the records.
- [ ] Probe P14 and P15 before group 5's code (maintainer's command, scratch directory, `codex exec` with `[projects."<dir>"] trust_level = "trusted"` in a scratch `CODEX_HOME`; the rule with the nested alternative list against each of the five subcommands and `aimost wake add`), record each answer with the Codex version in the design table; if P14 fails, D10's fallback applies and the group 5 tasks change before code.
- [ ] Run the probe on codex-cli 0.142.2 (a few model turns — the maintainer's command), record each answer with the Codex version in the table of `design.md`, and adjust D4–D8 where an answer differs.

Verify: `AIMOST_CODEX_PROBE=1 AIMOST_CODEX_PROBE_DIR=<dir> python3 -m unittest discover -s tests -t tests -k test_codex_probe` — the check must catch: an input without `session_id` or with one that differs from the rollout's `session_meta.id`, a blocking `Stop` that does not continue the turn, a `PostToolUse` marker the model never saw, an edit whose `tool_name` is not `apply_patch` or whose patch text is not where the parser reads it, a hook that did not inherit `AIMOST_ROLE`, and a design table row still `pending` after the run.

## 1. `aimost setup --codex` writes the hooks block (red first)

- [ ] Write the failing tests first: `tests/test_codex_setup.py` (HooksFile: empty, the owner's entries kept in place and order, twice is a no-op, stale block rewritten in place, invalid JSON refused, inline `[hooks]` in `config.toml` refused with the TOML printed, backup before every write, remove keeps the owner's entries and names the shifted ones), `tests/test_setup.py` (CodexCheck: missing, stale, partial, current, hooks feature off, no Codex on the machine).
- [ ] `src/aimost/codex_setup.py`: read `$CODEX_HOME/hooks.json`, append the bridge's groups per event after the owner's, recognize the bridge's handlers by the shim path, write by atomic replace after a `.aimost-<UTC time>.bak` copy, refuse what does not parse.
- [ ] The shim `<config>/codex/aimost-hook` (constant content) and `<config>/codex/code-root`; `aimost setup --fix` and the `units` hook rewrite `code-root`, never the shim.
- [ ] `cli_setup`: `--codex` and `--codex --remove`; the module docstring names both.
- [ ] `firstrun.check`: the Codex lines only where `codex` is on `PATH` or `$CODEX_HOME` exists — the block state with its fixing command, `features.hooks` from `codex features list`, and the `/hooks` trust line.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_codex_setup -k test_setup` — the check must catch: a changed byte or a moved position of any of the owner's groups or handlers, a second run that writes, a write without a backup, an unparseable file rewritten, a write next to an inline `[hooks]` table, a removal that drops an owner's handler, a hook command that points into the plugin cache, and a check that stays silent about a missing block on a machine with Codex.

## 2. The Codex turn source (red first)

- [ ] Write the failing tests first: `tests/test_hooks.py` (CodexTurnSource: owner prompt clears the peer mark, wake prompt, continuation keeps the source, peer post raises the label, owner turn gets no peer text, no label falls back on the marks, a label of another `turn_id` is ignored).
- [ ] `inbox_hook` on a Codex `UserPromptSubmit`: classify the prompt (`wake`, `continuation`, `owner`), write `<marks>/<role>.turn` by atomic replace, clear `.peer` and `.chat` for `owner`, and hand an `owner` turn only the events before the first peer post with the one line about the rest.
- [ ] On a blocking Codex `Stop`, record the hash of the reason in `<marks>/<role>.stop-reason`; raise the label from the events handed (`chat`, `peer`), never lower it.
- [ ] `peer_guard` and `confirm_guard`: for Codex decide on the label when its `turn_id` equals the input's, else on the marks as today.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_hooks` — the check must catch: a peer mark that survives the owner's typed prompt, a peer's post text in a turn labelled `owner`, a wake or continuation prompt labelled `owner`, a label that goes down within a turn, a guard that passes on a stale label of another turn, and a Codex turn without a label that is not guarded by the marks.

## 3. `apply_patch` in the peer guard (red first)

- [ ] Write the failing tests first: `tests/test_hooks.py` (CodexPeerGuard: patch into the scratch directory passes, patch into the repository refused, a move out of scratch refused, an unparseable patch refused, an owner turn passes) on the `tool_input` sample recorded by group 0.
- [ ] `peer_guard` takes `apply_patch`: the target paths from the patch headers, resolved against `cwd`, each inside the scratch directories; no path known is a refusal.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_hooks` — the check must catch: a patch outside scratch let through in a peer turn, a `Move to:` target ignored, and a patch the parser cannot read let through.

## 4. Urgent events mid-turn for Codex (red first)

- [ ] Write the failing tests first: `tests/test_hooks.py` (InboxHook: codex `PostToolUse` hands urgent events as `additionalContext`, a non-urgent batch waits, a `cli` session gets nothing).
- [ ] `inbox_hook`: drop the Codex pass on `PostToolUse`; the bridge's `PostToolUse` handler carries `additionalContextLimit = 0` in the block of group 1.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_hooks -k test_codex_setup` — the check must catch: an urgent event that waits for `Stop` in a Codex session, plain stdout on a Codex `PostToolUse`, and a written handler without `additionalContextLimit = 0`.

## 5. The sandboxed default for Codex roles (red first)

- [ ] Write the failing tests first: `tests/test_codex_setup.py` (Profile: written, owned file rewritten after a backup, never a bypass; Rules: the one prefix rule in the role directory, the user's `rules` never written; Trust: table appended once after a backup, an owner's table kept, remove only what was added), `tests/test_setup.py` (CodexCheck: an entry with a bypass flag or `danger-full-access` named; a role directory without the rule or the trust named; a codex role without a pinned directory named), `tests/test_adapters.py` (CodexAdapter: the hint names `-p aimost` and `-C <dir>`; Shadow: with `AIMOST_DEFAULT_ADAPTER=codex` the hint of an unlisted role names `-p aimost`).
- [ ] Templates under `src/aimost/data/codex/`: `aimost.config.toml` (`approval_policy = "never"`, `sandbox_mode = "workspace-write"`) and `aimost.rules`; `aimost setup --codex` writes the profile under `$CODEX_HOME` and, for each codex wake entry with `-C <dir>`, the rule to `<dir>/.codex/rules/aimost.rules` and the trust table to `$CODEX_HOME/config.toml` (backup first, listed in `<config>/codex/trusted-dirs`); `aimost wake add` of a codex role with `-C` writes the same; `--remove` removes the profile, the rules and the tables the bridge added; the user's `$CODEX_HOME/rules` is never written.
- [ ] The `codex` adapter's `hint` (no other function of the adapter changes): `AIMOST_ROLE=<role> codex -p aimost` and `aimost wake add <role> --adapter codex --args -p --args aimost --args -C --args <dir>`.
- [ ] `firstrun.check`: a codex wake entry whose `args` carry `--dangerously-bypass-approvals-and-sandbox`, `--dangerously-bypass-hook-trust`, `--yolo` or `-s danger-full-access` is named with the line to fix it.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_codex_setup -k test_setup -k test_adapters` — the check must catch: a profile without `never` or `workspace-write`, any bypass or `danger-full-access` written by the bridge, a rule wider than the named `aimost` subcommands, a write into `$CODEX_HOME/rules`, a trust table written twice or over an owner's, a removal that drops an owner's table, a role directory without the rule that `--check` does not name, a hint without the profile, and a bypassing entry that `--check` does not name.

## 6. A Codex session named by its role (red first)

- [ ] Write the failing tests first: `tests/test_codex_name.py` (IndexWrite: one appended line in the observed format, other lines byte-identical, a second event appends nothing, concurrent appends, `CODEX_HOME`; IndexFormat: an unknown format falls back and logs once), `tests/test_hooks.py` (CodexRoleName: the name wins over `AIMOST_ROLE`, `AIMOST_ROLE` until named), `tests/test_adapters.py` (CodexAdapter: a named session found by name and resumed by its id, wake by id, find prefers the name, the newest of two names, find after a rename away).
- [ ] `src/aimost/codex_name.py`: the last line of a session id in `$CODEX_HOME/session_index.jsonl` (cached by size and modification time), the newest session of a name, and the append (one `os.write` on an `O_APPEND` descriptor under a lock file); a format that does not match the observed one is `None` and logged once.
- [ ] `hooks.py`: the Codex role is the name when the index has one, else `AIMOST_ROLE`; the first event of an unnamed session with `AIMOST_ROLE` appends the name.
- [ ] `adapters/codex.py`: `find` looks the name up in the index (the newest line naming the role gives the id) and falls back on the map; `wake` always runs `codex exec resume <id>`, never `resume <name>`.
- [ ] The probe: `tests/probe/codex-hooks.sh` runs a `/rename` through a tmux pane and records the index line; `tests/test_codex_probe.py` (IndexLine) fails when the line lacks `id`, `thread_name` or `updated_at`.
- [ ] Hand-off to the session plugin (`ai-most-agents`, its tab of a Codex role): after the start, type `/rename <role>` into the pane (tmux `send-keys`, zellij `write-chars`); a request is sent to its session when this change is merged, nothing in the bridge waits for it.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_codex_name -k test_hooks -k test_adapters` — the check must catch: `AIMOST_ROLE` winning over a name, an appended line that rewrote or reordered another, two appends for one session, a lost line under concurrent starts, a resume by name instead of by id, the older of two sessions named alike woken, a renamed-away session woken for the old role, and an unknown index format that is not logged once.

## 7. Documentation

- [ ] `README.md`: the Codex paragraph becomes `aimost setup --codex`, `/hooks`, `codex -p aimost`; `docs/codex.md`: how a role gets its name (`/rename`), what the block holds, the profile, the rule in the role's directory with its trust entry, and why, how to remove, the probe and when to run it again (a new Codex release).
- [ ] Run `python3 -I bin/reformat-prose --check openspec docs README.md`.

Verify: `python3 -m unittest discover -s tests -t tests -k test_glossary -k test_openspec_shape -k test_prose_lines` — the check must catch: a broken link, a requirement without its test line, and prose that is not one sentence per line.
