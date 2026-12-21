# Tasks — opencode-setup

## 1. The plugin and the hook changes (red first)

- [x] Write failing tests first: `tests/test_hooks.py` (`OpenCodeHookTest`: the map from a prompt, wake and owner turns, the `aimost_wake` hint, the guards' exit-2 refusals with lower-case tools, urgent mid-turn events and their repeat at Stop, session mode) and `tests/test_adapters.py` (the nudge's `metadata`).
- [x] `src/aimost/hooks.py`: `opencode` in `CODEX_FAMILY`; `WAKE_KEY = "aimost_wake"` read by `inbox_hook` into `label_prompt`.
- [x] `opencode-plugin/index.js`: the OpenCode V2 plugin — `session.hook("prompt")` (role, `aimost_wake`, inbox appended to the prompt, `/session-mode` answered in place), `session.hook("context")` (mid-turn events as a system block), `tool.hook("execute.before")` (guards thrown as errors), `tool.hook("execute.after")` (urgent inbox), `shell.hook("create.before")` (`AIMOST_ROLE`), `event.subscribe` (end of turn → follow-up prompt), only the setup of the session's own location acting.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k OpenCodeHookTest -v` — a wake prompt that hands nothing, a peer turn that lets a write through, a label of another turn that still holds, or a refusal with the wrong exit code fails the run.

## 2. `aimost setup --opencode`

- [x] `tests/test_opencode_setup.py`: the config merge and refusals (JSONC with comments untouched, `plugins` not a list), backups and atomic writes, the rendered plugin, the shim and `code-root`, the skills (remove follows the code root the skills came from), refresh and checks.
- [x] `tests/test_opencode_plugin.py`: the rendered plugin driven under Node with a mocked plugin context and a fake hook shim (skipped where Node is missing).
- [x] `src/aimost/opencode_setup.py`: `install`, `remove`, `check`, `refresh_code_root`, `render_plugin`, `write_plugin`, `read`, `merged`, `removed`, the shim and the skills; `opencode-skills/inbox/SKILL.md` and `opencode-skills/session-mode/SKILL.md`.
- [x] `src/aimost/cli_setup.py` (`--opencode`, `--opencode --remove`), `src/aimost/firstrun.py` (`check`, `fix`), `src/aimost/hooks.py` (`units_hook` refreshes the opencode plugin), `bin/aimost-hook` (the `units` gate names `opencode/code-root`), `setup.py` and `MANIFEST.in` (the template and skills in the wheel and the sdist), `tests/helpers.py` (opencode variables isolated), `tests/test_packaging.py` (installed setup and hook shim), `src/aimost/adapters/opencode.py` (`hint`, the nudge metadata).

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k test_opencode_setup -k test_opencode_plugin -k test_packaging -v` — a rewritten JSONC file, a plugin file left with a placeholder, a duplicated `plugins` entry or a wheel without the template fails the run.

## 3. Live probe of the plugin

- [x] The rendered plugin in an isolated OpenCode profile (`/tmp/ocp2`, service on a loopback port, free model): a wake prompt with a peer post hands the event and labels the turn `peer`, a shell write outside scratch is refused by the peer guard, an owner turn gets its owner event at Stop as a follow-up prompt, `/session-mode` is answered in place, the shell carries `AIMOST_ROLE`, the map is written.

Verify: read (not a test): the probe's marks, map, inbox cursor and session messages; recorded in `docs/opencode.md` (What the probe recorded).

## 4. Documents

- [x] `docs/opencode.md`: "Setup, the plugin and the skills" and the updated rows; `docs/adapters.md`: the opencode `find`, `hint`, `nudge`, `refuse` cells and "The bundled adapters"; `docs/harnesses.md`: the installer cell of the opencode column.

Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests -k "OpenspecShape or Glossary or ProseLines" -v` and `-k BundledDocs -k GuardFacts`

## 5. Whole suite

- Verify: `AIMOST_IT=0 python3 -m unittest discover -s tests -t tests` — all green.
