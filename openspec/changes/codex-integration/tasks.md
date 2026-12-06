# Tasks — Codex hooks from setup and the Codex turn source

Builds on main, where `wake-adapters` is archived (the `codex` adapter and its map of role to session) and `session-contract` is merged.

## 0. Probe a real Codex before any code (answers design P1–P8)

- [ ] Write `tests/probe/codex-hooks.sh`: a throwaway git repository under `mktemp -d`, a recording hook registered only through `-c hooks.<Event>=…` session flags for `UserPromptSubmit`, `PreToolUse` and `Stop`, one `codex exec --dangerously-bypass-hook-trust -s workspace-write` turn that edits a file and runs a shell command, then one `codex exec resume` of the same session; the hook writes each input to `<probe dir>/<event>-<n>.json` and blocks the first `Stop` with a marker reason; nothing is written outside the probe directory; the script prints its directory and removes it only with `--clean`.
- [ ] The script's header holds the manual checklist for P5, P6 and P8 (the interactive TUI, persisted trust through `/hooks`, a changed shim target), each with the command to run and what to record.
- [ ] Write `tests/test_codex_probe.py`, skipped unless `AIMOST_CODEX_PROBE=1` and `AIMOST_CODEX_PROBE_DIR` names a probe directory: it checks P1–P4 and P7 on the records.
- [ ] Run the probe on codex-cli 0.142.2 (a few model turns — the maintainer's command), record each answer with the Codex version in the table of `design.md`, and adjust D4 and D5 where an answer differs.

Verify: `AIMOST_CODEX_PROBE=1 AIMOST_CODEX_PROBE_DIR=<dir> python3 -m unittest discover -s tests -t tests -k test_codex_probe` — the check must catch: an input without `session_id` or with one that differs from the rollout's `session_meta.id`, a blocking `Stop` that does not continue the turn, an edit whose `tool_name` is not `apply_patch` or whose patch text is not where the parser reads it, a hook that did not inherit `AIMOST_ROLE`, and a design table row still `pending` after the run.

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

## 4. Documentation

- [ ] `docs/codex.md`: what the block holds, the `/hooks` trust step, how the turn label and the peer guard over `apply_patch` work, how to remove, the probe and when to run it again (a new Codex release).
- [ ] Run `python3 -I bin/reformat-prose --check openspec docs README.md`.

Verify: `python3 -m unittest discover -s tests -t tests -k test_glossary -k test_openspec_shape -k test_prose_lines` — the check must catch: a broken link, a requirement without its test line, and prose that is not one sentence per line.
