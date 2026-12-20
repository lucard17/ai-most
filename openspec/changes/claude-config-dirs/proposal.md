# Every Claude Code configuration directory: `claude-config-dirs`

## Why

Sessions no longer live only under `~/.claude`: a provider folder gives a Claude Code account its own configuration directory (`$XDG_CONFIG_HOME/providers/<provider>/claude`, passed as `CLAUDE_CONFIG_DIR`).
The *[bridge](../../../docs/glossary.md#bridge)* reads one directory — the dispatcher's own (`CLAUDE_CONFIG_DIR`, else `~/.claude`) — so a live session in a provider's directory looks closed: the dispatcher sends the "nobody to wake" message, and with `relaunch` `on` it resumes the session in the main directory, where the other account's credentials refuse it, or starts a second session.

## What changes

- `claude_store` reads every Claude Code configuration directory in use: the process's own (`CLAUDE_CONFIG_DIR`, else `~/.claude`), each provider folder's own (`<config home>/providers/<provider>/claude`, existing directories) and the main `~/.claude`; `AIMOST_CLAUDE_CONFIG_DIRS` (`os.pathsep`) replaces the list after the first.
- A session id found in several directories resolves to its most recently written transcript, and the title cache follows the newest copy; the title index and the role map keep a file per directory, and the lookups search all of them.
- `claude agents --json` is asked of each configuration directory with its own `CLAUDE_CONFIG_DIR`, and the rows are merged; a query that does not answer leaves the list unanswered.
- A closed launch and a message to a live session carry the session's `CLAUDE_CONFIG_DIR` when the session's directory is not the main `~/.claude` — for a live role that directory is the one whose session registry (`sessions/*.json`) lists it, else the transcript's root — also when the launch environment keeps only listed variables; a shadowing claude *adapter* is left alone.

## Impact

- Affected specs: `delivery` (one requirement modified).
- Affected code: `src/aimost/claude_store.py` (`roots`, `transcript_of`, `root_of_transcript`, `session_config_dir`, `session_env`; the title index, role map, `live_cwd` and `agents_list` over several roots), `src/aimost/dispatch.py` (`launch_env` adds the session's directory for the `claude` *[adapter](../../../docs/glossary.md#adapter)*), `src/aimost/adapters/claude.py` (`_courier_nudge`, `_model_nudge`), `docs/adapters.md`.
- Affected tests: `tests/test_adapters.py` (`ProviderDirs`), `tests/helpers.py` (env isolation).
- Deployment: none — with a single directory and no provider folders the behaviour is as before.
