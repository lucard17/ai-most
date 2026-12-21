# OpenCode V2: the bridge's plugin, its setup and the skills — `opencode-setup`

## Why

The `opencode` *[adapter](../../../docs/glossary.md#adapter)* (change `opencode-adapter`) gives a role wake, *[liveness](../../../docs/glossary.md#liveness)* and nudge over OpenCode V2's shared service, but the *[bridge](../../../docs/glossary.md#bridge)*'s hooks — inbox hand-over, the guards, the *[turn label](../../../docs/glossary.md#turn-label)* and the session map — never ran for an OpenCode session.
No installer wrote them, and OpenCode has no hooks file of the shape Codex and mcode have; its plugin API (probed in `opencode-probe-live-v2.md`) offers `session.hook("prompt" | "context")`, `tool.hook("execute.before" | "execute.after")`, `shell.hook("create.before")`, `event.subscribe()` and a plugin that may run commands.
So a role on OpenCode saw no inbox and ran unguarded.

## What changes

- `aimost setup --opencode` (and `--remove`) in `src/aimost/opencode_setup.py`: writes the hook *[shim](../../../docs/glossary.md#shim)* `<config>/opencode/aimost-hook` with its `code-root`, renders `opencode-plugin/index.js` into `<config>/opencode/plugin/index.js`, adds the plugin directory to `"plugins"` of OpenCode's config (`~/.config/opencode/opencode.json(c)`; a JSONC file with comments is refused, never rewritten) and copies the skills `inbox`, `remind`, `session-mode` into `<config>/opencode/skills/`.
  `aimost setup --check` prints the opencode lines where OpenCode is on the machine; `aimost setup --fix` and the `units` hook refresh `code-root` and the rendered plugin.
- `opencode-plugin/index.js`: runs `aimost-hook <name> --harness opencode` for the session's role (the session's `metadata.role`, else the map, else its title, passed as `AIMOST_ROLE`).
  A wake turn's unread events are appended to the prompt text; `confirm-guard`, `quote-guard` and `peer-guard` refuse by throwing in `execute.before`; urgent mid-turn events go into the next request's system context; `AIMOST_ROLE` is set in the role's shell; the end of a turn is an `inbox` `Stop` whose block reason is sent as a follow-up prompt of the same turn.
- `src/aimost/hooks.py`: `opencode` joins the Codex family (`CODEX_FAMILY`), and the hook input key `aimost_wake` marks a wake prompt that carries no wake prefix (the engine's prompt with `metadata: {"source": "wake"}`).
- The *adapter*'s `nudge` posts `metadata: {"role": <name>}` with the prompt; `hint` and `docs/opencode.md` name the plugin.
- Out of scope: the ask guard for OpenCode (the input shape of its `question` tool was not probed); the agent engine's side (ai-most-agents).

## Impact

- Affected specs: `delivery` (requirements added).
- Affected code: `src/aimost/opencode_setup.py` (new), `opencode-plugin/index.js` (new), `opencode-skills/*/SKILL.md` (new), `bin/aimost-hook` (the `units` gate), `src/aimost/hooks.py`, `src/aimost/cli_setup.py`, `src/aimost/firstrun.py`, `src/aimost/adapters/opencode.py`, `setup.py`, `MANIFEST.in`.
- Affected tests: `tests/test_opencode_setup.py` (new), `tests/test_opencode_plugin.py` (new — the rendered plugin under Node with a mocked context), `tests/test_hooks.py` (`OpenCodeHookTest`), `tests/test_adapters.py`, `tests/test_packaging.py`, `tests/helpers.py`.
- Documents: `docs/opencode.md`, `docs/adapters.md`, `docs/harnesses.md`.
- Deployment: `aimost setup --opencode` on a machine with OpenCode, then `opencode2 reload`.
